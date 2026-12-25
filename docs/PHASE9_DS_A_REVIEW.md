# Phase 9 – Review des DS-A-Entwurfs (Storage, Cursor, Idempotenz)

**Geprüfter Entwurf:** DS-A-Beitrag aus der Projektkoordination  
**Codebasis:** main bei 68fc3a040213bf54c4d27045c0e895eda356a349  
**Review-Status:** freigabefähig mit Auflagen für die weitere Spezifikationsarbeit; keine Implementierungsfreigabe.

## Gesamtbewertung

Die Grundarchitektur ist richtig: persistenter Cursor, separate Quellidentität statt Deduplizierung über die UUIDv4, gemeinsame SQLite-Transaktion für Event und Cursor sowie ein stabiler Finding-Fingerprint sind passende Bausteine.

Der Entwurf ist aber in vier zentralen Punkten noch nicht implementierungsreif:

1. Die Event-Quell-Deduplizierung berücksichtigt keine Dateigeneration. Rotation und Truncation können deshalb mit alten Quellpositionen kollidieren.
2. Der vorgeschlagene Duplicate-Pfad kann ein verwaistes Event hinterlassen, wenn das Event vor dem event_sources-Insert gespeichert wird und danach nur der UNIQUE-Fehler abgefangen wird.
3. Der vorhandene Detector liefert keine auslösenden Event-IDs an den Storage. Der vorgeschlagene Finding-Fingerprint kann mit der aktuellen API nicht berechnet werden.
4. Der bestehende Collector liest Text-Snapshots, keine bytegenauen Cursor-Bereiche. Ein separater, begrenzter Binär-Leseweg ist erforderlich.

Dazu kommen wichtige Präzisierungen bei parallelen Workern, Foreign Keys, Migration und Late-Event-Semantik.

## Befunde

### P1 – Dateigeneration fehlt im Deduplizierungsschlüssel

Vorgeschlagen ist:

    UNIQUE(source_id, byte_offset)

Das funktioniert nur innerhalb genau einer unveränderlichen Dateigeneration. Bei Rotation beginnt die neue Datei typischerweise wieder bei Byte-Offset 0. Bei Copytruncate kann dieselbe Dateiidentität (gleicher Inode) erhalten bleiben und der Cursor ebenfalls auf 0 zurückgesetzt werden. In beiden Fällen kollidieren neue Zeilen mit alten event_sources-Einträgen derselben source_id.

Die Tabelle event_sources enthält außerdem selbst weder file_identity noch eine Generation-ID. Die Aussage, alte Identitäten blieben für Audit-Zwecke erhalten, ist mit dem vorgelegten Schema nicht erfüllt: log_cursors enthält nur den aktuellen Zustand einer source_id.

**Korrektur:**

- Eine stabile logische source_id von konkreten Dateigenerationen trennen.
- Eine neue generation_id bei erkannter Rotation und Truncation erzeugen.
- Quellpositionen mit UNIQUE(generation_id, start_offset) schützen.
- event_sources speichert mindestens source_id, generation_id, start_offset, end_offset und line_hash.
- Falls die Audit-Historie explizit benötigt wird, eine log_source_generations-Tabelle mit Beginn/Ende und Grund des Generationwechsels vorsehen.

Für Copytruncate reicht nur file_identity=(st_dev, st_ino) nicht, weil der Inode gleich bleiben kann. Die Spezifikation muss mindestens Dateigröße kleiner als Cursor und die Prüfung der zuletzt committeten Bytes berücksichtigen. Hierfür sollten Start-/End-Offset und Hash der zuletzt committeten vollständigen Zeile gemeinsam gespeichert werden.

### P1 – Duplicate-Pfad muss Event-Orphans verhindern

Der Ablauf beschreibt zuerst:

    INSERT INTO events

und danach:

    INSERT INTO event_sources

Wenn der zweite Insert wegen UNIQUE(source_id, byte_offset) fehlschlägt und nur dieser Fehler behandelt wird, bleibt das vorher eingefügte Event in der laufenden Transaktion bestehen. Wird danach der Cursor aktualisiert und committed, entsteht ein verwaistes Event ohne gültige Quellzuordnung.

**Korrektur:**

Innerhalb der durch BEGIN IMMEDIATE geschützten Transaktion zuerst nach dem Quellschlüssel suchen:

- Existiert der Schlüssel mit identischem line_hash, vorhandene event_id wiederverwenden und kein neues Event anlegen.
- Existiert der Schlüssel mit anderem Hash, als Integritätskonflikt behandeln, Transaktion zurückrollen und Cursor nicht fortschreiben.
- Existiert der Schlüssel nicht, Event und Quellzuordnung gemeinsam einfügen.

Zusätzlich sollte der Event-/Quellzuordnungs-Insert pro Zeile durch einen SAVEPOINT geschützt werden, oder die gesamte Batch-Transaktion wird bei jedem unerwarteten Insert-Fehler zurückgerollt. Ein breites INSERT OR IGNORE ist ungeeignet, weil es auch andere Constraint-Probleme verbergen kann.

Wichtig: Bei einem echten Crash vor dem Commit rollt SQLite die gesamte gemeinsame Transaktion zurück. Der Replay erzeugt dann zwar erneut eine UUIDv4 im Prozessspeicher, aber nur das nachfolgend erfolgreich committete Event bleibt bestehen. Die UNIQUE-Quellzuordnung ist zusätzliche Replay-Sicherung, nicht der Ersatz für die Atomizität.

### P1 – Der aktuelle Detector liefert keine Event-Evidenz

Der Entwurf setzt voraus: „Der Detektor kennt die auslösenden Event-IDs“. Das ist im aktuellen Repository nicht der Fall.

detectors.engine.evaluate(events, rules) liefert ausschließlich list[Finding]. Das kanonische Finding enthält nur rule_id, detected_at, severity, description und event_count. Die Engine hat intern zwar die Cluster-Events, gibt deren IDs aber nicht an den Aufrufer zurück.

**Korrektur:**

Eine interne Ergebnisstruktur ergänzen, zum Beispiel FindingCandidate(finding, event_ids) oder EvaluationResult(findings, evidence). Die bestehende öffentliche evaluate()-Funktion kann aus Kompatibilitätsgründen weiterhin nur die bisherigen Findings zurückgeben; ein neuer evidenzreicher Aufruf kann von der Orchestrierung genutzt werden.

Der Fingerprint wird dann außerhalb des kanonischen Finding-Vertrags aus rule_id und einer sortierten, eindeutig serialisierten Event-ID-Liste berechnet. Die IDs müssen aus dem tatsächlich qualifizierenden Cluster stammen, nicht aus allen Events des Batches.

Als zusätzliche Persistenz ist eine Evidence-Tabelle wie finding_events(finding_id, event_id) sinnvoll, damit ein Finding später auf seine auslösenden Events zurückgeführt werden kann. Der öffentliche Finding-JSON-Vertrag muss dafür nicht erweitert werden.

### P1 – Byte-Cursor verlangt einen eigenen Binär-Leseweg

Der bestehende read_last_lines()-Collector verwendet Textmodus und gibt einen Snapshot der letzten N Zeilen zurück. Er liefert keine stabilen Byte-Offsets und kein vollständiges Cursor-Verhalten. parse_lines() akzeptiert Strings und erzeugt neue Event-UUIDs.

Die Formulierung, auth_log.py arbeite bereits zeilenweise, belegt deshalb noch keine Eignung für einen bytegenauen Cursor.

**Korrektur:**

Eine separate Funktion für den kontinuierlichen Modus vorsehen, die die Datei binär liest und pro vollständiger Zeile die Byte-Start- und Byte-End-Offsets kennt. Der vorhandene Snapshot-Pfad bleibt unverändert.

Der Vertrag muss festlegen:

- byte_offset bedeutet den nächsten noch nicht gelesenen Byte-Offset.
- Jede vollständige Zeile hat start_offset und end_offset; end_offset liegt hinter dem Zeilenabschluss.
- Der Hash wird aus exakt definierten Rohbytes gebildet (einschließlich oder ohne Zeilenabschluss, aber eindeutig festgelegt).
- CRLF, LF, ungültige UTF-8-Sequenzen und die bestehende MAX_LOG_LINE_LENGTH-Grenze sind getestet.
- Eine unvollständige letzte Zeile wird nicht geparst und der Cursor nicht über ihren Beginn hinausgeschoben.

### P1 – Parallele Worker und veraltete Cursorstände

Ein Zustand reading/committing allein verhindert nicht, dass zwei Worker dieselbe Cursorposition gleichzeitig lesen und später nacheinander committen. BEGIN IMMEDIATE serialisiert die Schreibtransaktionen, aber die Worker können zuvor denselben alten Cursor gelesen haben.

**Korrektur:**

Entweder die Spezifikation erklärt verbindlich einen einzelnen Worker pro source_id, oder der Commit muss compare-and-swap-artig abgesichert sein:

    UPDATE log_cursors ... WHERE source_id=? AND generation_id=? AND byte_offset=?

Nur wenn genau eine Zeile aktualisiert wurde, darf committed werden. Bei null aktualisierten Zeilen ist der Cursor veraltet; die gesamte Transaktion muss zurückgerollt und der Batch neu gelesen werden.

Transienter DB-Lock-Timeout sollte Retry bedeuten und nicht denselben manuellen Reset erfordern wie ein nachgewiesener Datenintegritätskonflikt. Persistente reading/committing-Statuswerte sind nur sinnvoll, wenn Lease/Owner/Timeout-Semantik definiert ist.

### P2 – Foreign-Key-Prüfung muss eingeschaltet sein

Das vorgeschlagene Schema nutzt REFERENCES events(id). SQLite erzwingt Foreign Keys nicht automatisch in jeder Verbindung. Der aktuelle _get_conn()-Code aktiviert PRAGMA foreign_keys=ON nicht.

**Korrektur:** Foreign-Key-Prüfung pro SQLite-Verbindung aktivieren und mit PRAGMA foreign_key_check sowie Negativtests absichern. Andernfalls schützt die deklarierte Referenz die Datenintegrität nicht.

### P2 – Finding-Fingerprint löst nur exakte Wiederholung

SHA-256(rule_id + sorted(event_ids)) ist als Schlüssel gegen exakt identische Event-Mengen geeignet, sofern Event-Evidenz tatsächlich vom Detector geliefert wird. Ein spätes Event ändert die Menge und führt damit absichtlich zu einem neuen Fingerprint.

Das erzeugt aber einen neuen Finding-Datensatz, nicht die Aktualisierung eines bestehenden Incidents. Überlappende, aber nicht identische Event-Mengen bleiben ebenfalls mehrere Findings. Das kann bei Telegram einen weiteren Alarm erzeugen.

**Korrektur:** In der Spezifikation explizit zwischen folgenden Zielen unterscheiden:

- Exakte Replay-Idempotenz (gleiche Regel, gleiche Event-Menge → gleicher Fingerprint).
- Incident-/Korrelationsidentität (gleicher Vorfall, später erweiterte Evidenz → gleiche Incident-ID mit neuer Revision oder bewusst neuer Finding-Datensatz).

Für die erste Implementierungsstufe darf „neue Evidenzmenge = neues Finding“ akzeptiert werden, muss aber als bewusstes Verhalten einschließlich Alarmwiederholung dokumentiert und getestet werden. Ein Incident-Lifecycle ist dann ein separates Folgefeature.

### P2 – Rotation muss Verhalten für alte Dateiinstanz festlegen

Ein Austausch von /var/log/auth.log durch eine neue Datei kann dazu führen, dass die alte Datei noch unvollständig gelesene Zeilen enthält. Ein Collector, der beim nächsten Lauf nur den Pfad erneut öffnet und sofort auf die neue Inode-Identität umstellt, kann den Rest der alten Datei verlieren.

**Korrektur:** Entweder alte Dateiinstanzen bis EOF auslesen (mit gespeicherter Dateireferenz/Generation), oder die bewusst akzeptierte Verlustgrenze klar dokumentieren. Eine Rotationserkennung allein ist keine Garantie für verlustfreie Verarbeitung.

### P2 – Migration und Transaktionsrahmen präzisieren

PRAGMA user_version ist ein geeigneter SQLite-Mechanismus. Die Migration muss aber in einer einzigen kontrollierten Transaktion laufen: Tabellen/Spalten/Indizes anlegen und Schema-Version erst danach setzen. Ein bestehender DB-Bestand muss vor und nach Migration inhaltlich verglichen werden.

ALTER TABLE ... ADD COLUMN fingerprint TEXT ist bei einem alten Schema sinnvoll; der Unique-Index über (rule_id, fingerprint) lässt mehrere NULL-Werte zu. Beim Insert sollte gezielt ON CONFLICT(rule_id, fingerprint) DO NOTHING verwendet werden, nicht pauschal jede Constraint-Verletzung ignoriert werden.

## Empfohlenes Zielmodell (konzeptionell)

Noch kein freigegebenes SQL; nur zur Verdeutlichung der fehlenden Schlüssel:

- log_cursors: ein aktueller Cursor pro logischer source_id; enthält generation_id, nächsten Byte-Offset und Prüfdaten zur letzten vollständigen Zeile.
- log_source_generations: unveränderliche Historie der erkannten Datei-Generationen.
- event_sources: Zuordnung des Events zu source_id, generation_id, start_offset, end_offset, line_hash; Unique-Schlüssel (generation_id, start_offset).
- finding_events: persistente Evidenzzuordnung eines Finding zu den auslösenden Events.
- findings.fingerprint: nullable, mit gezieltem Unique-Index für exakte Event-Mengen.

Die genauen Tabellennamen, Datentypen und Indizes müssen mit DS-Bs Korrelationsentwurf abgestimmt werden.

## Abnahmekriterien, die DS-A ergänzen sollte

Zusätzlich zu den bereits vorgeschlagenen Tests:

1. Nach Rotation beginnt die neue Generation mit Byte-Offset 0, ohne Unique-Kollision mit der alten Generation.
2. Copytruncate bei gleichbleibendem Inode erzeugt eine neue Generation.
3. Zwei identische Rohzeilen an unterschiedlichen Offsets derselben Generation werden als zwei Events gespeichert.
4. Dieselbe Generation/Position und derselbe Hash liefern keine neue Event-Zeile.
5. Dieselbe Generation/Position mit abweichendem Hash erzeugt einen Integritätsfehler und bewegt den Cursor nicht.
6. Ein Quell-Insert-Konflikt hinterlässt kein Event ohne event_sources-Zuordnung.
7. Zwei parallele Batches mit demselben erwarteten Cursor können nicht beide denselben Cursorfortschritt committen.
8. Ungültiges UTF-8, CRLF/LF und eine unvollständige letzte Zeile bewahren die Byte-Offsets.
9. Die Detector-Evidenz enthält genau die Event-IDs der qualifizierenden Fenster/Cluster.
10. Dasselbe Finding-Evidenzset wird nicht zweimal gespeichert; ein erweitertes Evidenzset folgt der ausdrücklich entschiedenen Update- oder Neu-Finding-Politik.
11. PRAGMA foreign_key_check liefert nach Migration und Testdurchlauf keine Fehler.
12. Eine bestehende Datenbank mit Events und Findings wird migriert, ohne Altzeilen zu verlieren.

## Urteil

**Freigabefähig mit Auflagen für die weitere Spezifikationsarbeit.**

DS-A hat die richtige Grundrichtung und wesentliche Failure-Modes erkannt. Vor einer Implementierungsfreigabe müssen insbesondere die Dateigeneration im Quellschlüssel, der Duplicate-/Orphan-Pfad, die Event-Evidenzschnittstelle des Detectors und der echte Binär-Cursor geklärt sein. GRK-A und GRK-B sollten diese Korrekturen anschließend gegen den gemeinsamen Phase-9-Entwurf prüfen.
