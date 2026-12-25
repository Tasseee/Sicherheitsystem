# Phase 9 – Zeitliche Korrelation, persistente Quellaufnahme und Idempotenz

<aside>
**Status: ENTWURF – NICHT ZUR IMPLEMENTIERUNG FREIGEGEBEN**

Dieser Entwurf konsolidiert den DS-A-Storage-Vorschlag, den DS-B-Korrelationsvorschlag, die GRK-A-Architekturprüfung, das GRK-B-Adversarial-Review und die unabhängige Projektbestandsaufnahme.

Geprüfte Basis: main bei 68fc3a040213bf54c4d27045c0e895eda356a349.  
Er ist kein bereits implementierter oder freigegebener Vertrag. Offene Entscheidungen in Abschnitt 11 müssen vor einer Implementierung durch Projektleitung und Reviewer geschlossen werden.
</aside>

## 1. Ziel und Umfang

Phase 9 soll zwei bislang fehlende Fähigkeiten in derselben Mini-SOC-Pipeline ergänzen:

1. **Persistente inkrementelle Aufnahme:** Logzeilen werden über stabile Quellpositionen erkannt und zusammen mit ihrem kanonischen Event und dem Cursor dauerhaft gespeichert.
2. **Zeitliche Korrelation:** Bereits gespeicherte Events können über begrenzte Event-Time-Sequenzen aus unterschiedlichen Actions korreliert werden.

Die Pipeline bleibt:

    Collector → Normalizer → Storage → Detectors/Correlator → Alerter
                                                    ↓
                                                Dashboard

Phase 9 baut keinen vollständigen Endpoint-Monitor und keinen Remote-Dienst. Ein permanenter Hintergrund-Daemon ist kein notwendiges Abnahmekriterium dieses MVP. Die Cursor-API muss aber wiederholbar und nach Neustarts sicher aufrufbar sein.

### 1.1 Nicht-Ziele

- Keine Prozess-, Netzwerk-, Datei- oder Kernel-Telemetrie; dies bleibt Phase 10.
- Keine Session-, Prozess- oder Kausalitätsbehauptung aus bloßer zeitlicher Nähe.
- Keine automatische Reaktion auf Findings.
- Kein Remote-Dashboard.
- Keine unkoordinierte Erweiterung des öffentlichen Event- oder Finding-Vertrags.
- Keine zweite Regelimplementierung für bereits durch YAML-Regeln abgedeckte Muster, ohne deren Überschneidung ausdrücklich zu prüfen.

## 2. Bestehende Verträge bleiben unverändert

### 2.1 Event

Der kanonische Event-Contract bleibt exakt:

- id: UUIDv4
- timestamp: ISO-8601 mit explizitem Zeitzonenoffset
- source
- host
- action
- raw
- user: optional
- src_ip: optional

Die Actions bleiben login_success, login_failed, sudo_command, user_added und unknown.

Neue Pflichtfelder oder Enum-Werte benötigen eine separate Contract-Version, Migration und eigene Freigabe. Dieser Entwurf setzt das nicht voraus.

### 2.2 Finding

Der kanonische Finding-Contract bleibt exakt:

- rule_id
- detected_at
- severity
- description
- event_count

Occurrence-Identität, Event-Evidenz, Cursor-Metadaten und Revisionen sind interne Storage-/Ergebnisdaten und keine neuen Pflichtfelder des Finding-JSON.

### 2.3 Fachliche Bedeutung von user

- Bei sudo_command bezeichnet user den ausführenden Benutzer.
- Bei user_added bezeichnet user das neu angelegte Konto.

Die beiden Rollen dürfen nicht als dieselbe Person interpretiert werden. Ein user_added-Event identifiziert im aktuellen Vertrag nicht den Ersteller.

## 3. Persistente Quellaufnahme

### 3.1 Snapshot und Cursor-Modus sind getrennt

- read_last_lines(path, n) bleibt für den bisherigen Snapshot-Modus erhalten.
- Der inkrementelle Modus erhält eine neue API, z. B. collect_since_cursor(source_id).
- Der inkrementelle Modus liest binär und bestimmt Byte-Offsets; der Textmodus des Snapshot-Collectors darf nicht als bytegenaue Cursorbasis verwendet werden.

### 3.2 Quellidentität und Dateigeneration

Logische source_id und physische Dateigeneration sind getrennte Identitäten.

Konzeptionell benötigt der Storage:

- log_cursors: aktueller Cursor pro logischer source_id.
- log_source_generations: erkannte Generationen mit Dateiidentität, Pfad, Startzeit, Ende und Rotations-/Truncation-Grund.
- event_sources: Zuordnung eines kanonischen Events zu Quellgeneration und Byteposition.

Ein Event-Quellschlüssel ist mindestens:

    (generation_id, start_offset)

event_sources speichert mindestens:

- event_id,
- source_id,
- generation_id,
- start_offset,
- end_offset,
- line_hash,
- ingested_at.

Die Kombination (generation_id, start_offset) ist eindeutig.

Eine Dateiidentität kann unter POSIX st_dev/st_ino verwenden. Unter Windows ist eine geeignete Volume-/File-Index-Identität zu verwenden. Fallbacks müssen ausdrücklich als weniger zuverlässig gekennzeichnet sein.

Rotation und Copytruncate beginnen eine neue Generation. Copytruncate kann den Inode erhalten; ein Inode-Wechsel allein erkennt diesen Fall daher nicht. Eine kleinere Dateigröße als der gespeicherte Offset sowie eine Prüfung der zuletzt committeten Bytes müssen berücksichtigt werden.

### 3.3 Byte-Offset- und Hash-Semantik

- byte_offset im Cursor bedeutet: nächster noch nicht committeter Byte-Offset.
- Jede vollständige Zeile hat start_offset und end_offset.
- end_offset liegt hinter dem Zeilenabschluss.
- SHA-256 wird über exakt definierte Rohbytes berechnet; die Spezifikation muss festlegen, ob LF/CRLF zum Hash gehört.
- Eine unvollständige letzte Zeile wird nicht normalisiert und nicht committet. Der Cursor bleibt an ihrem Start.
- CRLF, LF, ungültige UTF-8-Bytes und Zeilen oberhalb MAX_LOG_LINE_LENGTH müssen mit bytegenauer Offset-Berechnung getestet werden.
- Zwei inhaltlich identische Logzeilen an verschiedenen Offsets sind zwei Quellereignisse und dürfen nicht allein wegen gleichen Inhalts dedupliziert werden.

### 3.4 Event-UUIDv4 und Replay

Der Normalizer darf weiterhin bei einem erstmaligen Parse eine UUIDv4 erzeugen.

Bei Replay derselben bereits gespeicherten Quellposition wird die vorhandene event_id aus event_sources wiederverwendet. Eine neu generierte UUID aus einem wiederholten Parse darf nicht als zweites Event persistiert werden.

Verhalten:
- Quellschlüssel existiert, Hash ist identisch: vorhandenes Event wiederverwenden.
- Quellschlüssel existiert, Hash weicht ab: Integritätskonflikt; Transaktion zurückrollen und Cursor nicht fortschreiben.
- Quellschlüssel existiert nicht: neues Event und Quellzuordnung gemeinsam speichern.
- Ein Duplicate-Insert darf kein Event ohne passende event_sources-Zuordnung zurücklassen.

Ein Rohzeilen-Hash allein ist kein globaler Deduplizierungsschlüssel.

## 4. Transaktionalität und Recovery

### 4.1 Ingestion-Transaktion

Für einen Batch gilt eine atomare SQLite-Transaktion:

1. Erwarteten Cursor und generation_id lesen.
2. Batch an vollständigen Zeilen mit start/end-Offsets vorbereiten.
3. BEGIN IMMEDIATE.
4. Existierende Quellpositionen prüfen und bei identischem Hash bestehende Event-ID wiederverwenden.
5. Neue kanonische Events und event_sources-Zuordnungen einfügen.
6. Cursor nur dann aktualisieren, wenn generation_id und bisheriger byte_offset noch dem erwarteten Stand entsprechen (Compare-and-Swap).
7. COMMIT.

Bei Fehler wird vollständig zurückgerollt. Ein Commit darf nicht nur den Cursor oder nur das Event hinterlassen.

### 4.2 Detektor-/Korrelationslauf ist eine zweite Transaktionsstufe

Ein langer Detector-/Korrelatorlauf soll nicht unkontrolliert die SQLite-Schreibtransaktion der Quellaufnahme offenhalten.

Vorgesehener Recovery-Vertrag:

- Ingestion speichert Events und Cursor atomar.
- Detector/Correlator liest die dauerhaft gespeicherten Events.
- Findings, Occurrence-Zustand und Event-Evidenz werden in einer eigenen Transaktion persistiert.
- Ein Crash nach erfolgreicher Ingestion, aber vor erfolgreicher Korrelation, führt dazu, dass die Korrelation beim nächsten Aufruf erneut ausgeführt wird.
- Diese Wiederholung muss aufgrund stabiler Occurrence-Schlüssel und Evidenz-Idempotenz sicher sein.

Das ist ein expliziter at-least-once-Vertrag mit idempotenter Ergebnispersistenz, keine Behauptung einer einzigen globalen Transaktion über Dateilesen, Parsing, gesamte Korrelation und Datenbank.

### 4.3 Parallelität

Für den MVP ist höchstens ein aktiver Worker pro source_id zulässig. Zusätzlich muss der Cursor-Commit mit dem zuvor gelesenen generation_id/byte_offset compare-and-swap abgesichert werden. Ein veralteter Cursor führt zum Rollback und erneuten Lesen.

BEGIN IMMEDIATE serialisiert SQLite-Writer, ersetzt aber keinen Schutz gegen zwei Worker, die denselben alten Cursor außerhalb der Transaktion lesen.

### 4.4 Zustandsmodell

Persistente Zustände sollen Recovery ermöglichen, nicht bloß Laufzeitphasen widerspiegeln.

- idle: kein Fehler, Cursor kann gelesen werden.
- error: nicht automatisch behebbarer Integritätskonflikt; manueller Reset oder explizite neue Dateigeneration erforderlich.

reading/committing sollten nur persistiert werden, wenn Lease, Worker-Owner und Ablaufzeit definiert sind. Andernfalls bleiben sie prozesslokale Laufzeitphasen.

Transienter DB-Lock-Timeout führt zu Retry ohne Cursor-Vorlauf. Ein Hash-Mismatch ist ein Integritätsfehler und darf nicht automatisch übersprungen werden.

## 5. SQLite-Migration

- Vor der ersten Erweiterung Schema-Version über PRAGMA user_version einführen.
- Migrationen additiv, versioniert und transaktional ausführen.
- Schema-Version erst setzen, wenn alle Tabellen, Spalten und Indizes erfolgreich angelegt wurden.
- events und bestehende findings dürfen nicht gelöscht oder stillschweigend umgedeutet werden.
- Foreign-Key-Prüfung muss pro SQLite-Verbindung eingeschaltet werden; PRAGMA foreign_key_check gehört in die Tests.
- Downgrade wird für den MVP nicht unterstützt; Backup vor Migration ist erforderlich.
- Tests müssen sowohl eine leere alte DB als auch eine befüllte DB aus dem bisherigen Schema migrieren und Altbestände vergleichen.

Mögliche additive Tabellen/Spalten:
- log_cursors,
- log_source_generations,
- event_sources,
- finding_occurrences oder eine äquivalente Occurrence-Tabelle,
- finding_events,
- interner occurrence_key und/oder evidence_fingerprint.

Die konkrete SQL-Struktur ist erst nach Abgleich mit DS-A abschließend festzulegen.

## 6. Korrelations-API und Evidenz

### 6.1 API-Skizze

Ein neues Modul ist von der bestehenden Isolation-Forest-Implementierung getrennt:

    src/correlators/temporal.py

Konzeptionelle API:

    correlate_events(events, cases=None) -> CorrelationResult

CorrelationResult enthält:
- Findings im unveränderten kanonischen Finding-Contract,
- interne Finding-Kandidaten mit stabiler Occurrence-Identität,
- auslösende Event-IDs pro Kandidat,
- Zähler für übersprungene Events und ausgewertete Fälle.

Die bestehende detectors.engine.evaluate()-API bleibt kompatibel. Ein neuer evidenzreicher Aufruf muss die tatsächlichen Event-IDs jedes qualifizierenden Clusters bereitstellen. Die Finding-Evidenz darf nicht nachträglich aus event_count oder description rekonstruiert werden.

### 6.2 Gruppierung

- host ist bei allen MVP-Korrelationsfällen Pflicht und muss nach strip() nicht leer sein.
- user/src_ip werden vor Verwendung getrimmt.
- Fehlende oder whitespace-only optionale Werte bilden nie eine gemeinsame Null-Gruppe.
- Host ist Teil des Korrelationsschlüssels; gleicher Benutzername auf unterschiedlichen Hosts wird nicht zusammengeführt.
- src_ip ist Netzwerk-Metadatum, kein Nachweis einer Person oder eines Geräts.
- user-Werte aus sudo_command und user_added haben unterschiedliche Rollen und werden nicht gleichgesetzt.

## 7. Finding-Occurrence und Idempotenz

### 7.1 Regelidentität bleibt stabil

rule_id bezeichnet einen Korrelationsfall, nicht einen Host, Benutzer oder Fenster.

Beispiele:
- temporal_failed_login_then_success
- temporal_sudo_then_user_added

Dynamische Host-/User-/Fensterwerte gehören nicht in die öffentliche rule_id.

### 7.2 Zwei Identitäten unterscheiden

- occurrence_key: identifiziert einen logischen Befund für Regel + Host + typisierten Gruppierungsschlüssel + Zeitfenster bzw. Abschluss-Event.
- evidence_fingerprint: SHA-256 über die sortierte, eindeutig serialisierte Menge der tatsächlich auslösenden Event-IDs.

Diese beiden Schlüssel lösen unterschiedliche Probleme:
- Derselbe Event-Satz im selben Vorkommen muss beim Replay identisch bleiben.
- Neue verspätete Evidenz kann dasselbe Vorkommen erweitern, ohne ein zweites unabhängiges Vorkommen vorzutäuschen.

Die Datenbank muss ein Vorkommen eindeutig machen und seine Event-Evidenz separat speichern. Das genaue Verhalten bei Evidence-Updates ist eine offene Entscheidung:
- bestehendes Finding aktualisieren und event_count/Evidenz erweitern,
- oder Revisionen für ein Vorkommen speichern.

Für den MVP ist kein Incident-Lifecycle mit automatischer Kausalitätszusammenführung vorgesehen.

### 7.3 Alert-Idempotenz

Ein identisches Vorkommen darf beim Wiederholungslauf keinen zweiten Telegram-Alarm auslösen. Ob ein Evidence-Update eine neue Benachrichtigung auslöst, muss separat festgelegt werden. Default-Empfehlung: keine erneute Nachricht bei bloßer Evidenzerweiterung; der aktuelle Stand wird in Storage/Dashboard aktualisiert.

## 8. Korrelationsfälle für den MVP

Fall C des DS-B-Vorschlags wird nicht in den ersten Korrelator aufgenommen, da er stark mit der bestehenden YAML-Regel distributed_ssh_failures überlappt. Eine mögliche Host-Härtung der vorhandenen Regel wird separat behandelt.

### 8.1 Fall A – fehlgeschlagene Logins mit anschließendem Erfolg

- Actions: login_failed, login_success.
- Schlüssel: (host, user), beide nicht leer.
- Zeitfenster: gleitendes Lookback von 300 Sekunden, am login_success verankert.
- Reihenfolge: jeder berücksichtigte login_failed-Zeitstempel liegt strikt vor dem login_success-Zeitstempel.
- Mindestbedingungen: mindestens fünf login_failed-Events innerhalb des Lookbacks und ein login_success als Abschlussereignis.
- Identische Zeitstempel zwischen failure und success begründen keine Reihenfolge und lösen den Fall nicht aus.
- Fehlender/leerstring user: Event wird für diesen Fall ausgelassen; im MVP kein Fallback auf src_ip.
- Host-übergreifende Gruppierung ist ausgeschlossen.
- Severity höchstens medium.
- Beschreibung muss auf gehäufte fehlgeschlagene Loginversuche mit anschließendem erfolgreichen Login für denselben Host/Benutzer beschränkt bleiben. Keine Aussage über denselben Client, dieselbe Sitzung oder erfolgreiche Kompromittierung.

### 8.2 Fall B – sudo-Aktivität gefolgt von Kontoanlage auf demselben Host

- Actions: sudo_command, user_added.
- Schlüssel: host; nicht user.
- Zeitfenster: gleitender Lookback von 600 Sekunden, am user_added-Abschlussereignis verankert.
- Reihenfolge: sudo_command-Zeitstempel liegt strikt vor user_added.
- Mindestbedingungen: mindestens ein sudo_command und ein user_added innerhalb des Lookbacks.
- user bei sudo_command und user_added wird nicht als gleiche Identität interpretiert; die Werte sind Rollen verschiedener Art.
- Fehlender Host: Event wird ausgelassen.
- Severity im MVP höchstens low.
- Beschreibung: sudo-Aktivität und Kontoanlage wurden auf demselben Host in engem zeitlichem Abstand beobachtet. Keine Aussage, dass der sudo-Benutzer das Konto angelegt hat oder dass eine Persistenzmaßnahme vorliegt.

### 8.3 Nicht-MVP – mehrere Quell-IPs bei Loginfehlern

Die bestehende Phase-7-Regel distributed_ssh_failures prüft bereits fehlgeschlagene Logins gegen denselben Benutzer mit mehreren src_ip-Werten in 300 Sekunden. Die derzeitige Gruppierung ist nicht host-spezifisch.

Eine zweite fast identische Phase-9-Regel wird zunächst nicht hinzugefügt. Eine mögliche Host-Härtung ist eine separate Änderung der YAML-Regelbasis mit Positiv-/Negativtests, NAT-Fällen und unabhängiger Review-Freigabe.

## 9. Zeitsemantik und verspätete Events

### 9.1 Event-Time

- Alle Event-Zeitstempel werden mit explizitem Offset validiert und nach UTC normalisiert.
- Sortierung erfolgt nach Event-Time, nicht nach Einlese- oder Insert-Reihenfolge.
- Identische Zeitstempel liefern keine beweisbare Reihenfolge für sequenzielle Fälle.
- Gleiche Event-Time-Werte innerhalb derselben Action können gezählt werden.
- Die aktuelle RFC3164-Jahres-/UTC-Heuristik bleibt eine bekannte Quelle für Zeitunsicherheit.

### 9.2 Late Events

Alle vollständig eingelesenen Events werden dauerhaft gespeichert, auch wenn sie für eine bereits alte Korrelation eintreffen.

Vor Implementierung muss eine Re-Evaluation-Horizon/Wasserzeichen-Policy festgelegt werden:
- Welche Zeitbereiche werden nach einem neuen oder verspäteten Event erneut ausgewertet?
- Was passiert mit Events außerhalb dieser Horizon?
- Wie wird angezeigt/gezählt, dass ein Event gespeichert, aber nicht mehr automatisch korreliert wurde?
- Welche Uhr/Zeitbasis ist maßgeblich und wie wird die RFC3164-Zeitheuristik berücksichtigt?

Keine stillschweigende Verwerfung verspäteter Events. Keine Aussage, ein Fenster sei endgültig geschlossen, solange kein überprüfbares Wasserzeichen definiert ist.

## 10. Adversarial- und Abnahmetests

Die folgenden Tests sind Muss-Kriterien, ergänzt um konkrete DB-/Cursor-Tests aus dem DS-A-Review.

### 10.1 Korrelations-Tests

- Gleicher user auf zwei Hosts darf nicht gruppiert werden.
- Identische Events mit unterschiedlichen UTC-Offsets, aber gleichem Zeitpunkt werden korrekt normalisiert.
- Sequenz über 300-/600-Sekunden-Grenze wird entsprechend der gleitenden Lookback-Semantik bewertet.
- Gleiche Zeitstempel zwischen benötigten Actions erzeugen kein sequenzielles Finding.
- user=None, "", " " und src_ip=None, "", " " bilden keine Null-Gruppe.
- Gleiche NAT-/Proxy-IP darf nicht als eindeutige Personen-/Geräteidentität beschrieben werden.
- Routine-Admin-/Wartungssequenzen erzeugen höchstens die definierte niedrige Severity bei Fall B.
- Ein wiederholter Korrelationslauf erzeugt kein zweites Finding für dasselbe Vorkommen.
- Ein verspätetes Event innerhalb der gewählten Horizon aktualisiert das betroffene Vorkommen entsprechend der festgelegten Update-Policy.
- Ein Event außerhalb der Horizon wird gespeichert und folgt der festgelegten Late-Event-Policy.
- Die Finding-Beschreibung behauptet keine Sitzung, Ursache oder Täterschaft.

### 10.2 Cursor-/Storage-Tests

- Neustart unmittelbar vor und nach Commit.
- Replay derselben generation_id/Offset/Hash liefert dieselbe gespeicherte Event-ID.
- Zwei identische Rohzeilen an verschiedenen Offsets bleiben zwei Events.
- Gleiche Quellposition mit anderem Hash führt zu Integritätsfehler und Cursor-Rollback.
- Rotation erzeugt neue Generation und keine Unique-Kollision.
- Copytruncate bei gleichbleibendem Inode erzeugt neue Generation.
- Unvollständige letzte Zeile wird nicht verarbeitet; spätere Vervollständigung wird genau einmal verarbeitet.
- CRLF, LF, ungültiges UTF-8 und überlange Zeile bewahren korrekte Byte-Offsets.
- Zwei Worker mit gleichem erwarteten Cursor können nicht beide Fortschritt committen.
- Ein fehlgeschlagener Quellzuordnungs-Insert hinterlässt kein Event-Orphan.
- DB-Lock-Timeout rollt zurück und ist retrybar.
- Foreign-Key-Check bleibt sauber.

### 10.3 Migrations- und Contract-Tests

- Leere Datenbank aus dem alten Schema wird migriert.
- Befüllte alte Datenbank wird migriert; alle bestehenden Events und Findings bleiben inhaltlich erhalten.
- Event-JSON bleibt exakt bei den bestehenden Feldern und Actions.
- Finding-JSON bleibt exakt bei den bestehenden fünf Feldern.
- Snapshot-Collector-Verhalten und bestehende YAML-Regeln behalten ihre Regressionstests.
- CI bleibt auf Python 3.11, 3.12 und 3.13 grün, inklusive compileall und Dashboard-App-Tests.

## 11. Offene Entscheidungen – Freigabeblocker

Folgende Punkte sind nicht ausreichend durch die eingereichten Entwürfe beantwortet und müssen vor Implementierung entschieden werden:

1. **Datei-Rotation:** Alte Dateigeneration bis EOF weiterverarbeiten oder eine genau dokumentierte Verlustgrenze akzeptieren?
2. **Copytruncate-Erkennung:** Welche Kombination aus Dateiidentität, Größe, letztem Byte-Bereich und Hash löst sicher eine neue Generation aus?
3. **Ingestion-Transaktion:** Batchgröße und Fehlerbehandlung bei partiellen Zeilen-/Batchfehlern.
4. **Cursor-Parallelität:** Single-Worker-only oder Lease-Modell? MVP empfiehlt Single-Worker plus Compare-and-Swap.
5. **Late-Event-Horizon:** konkrete Dauer und Wasserzeichen-Definition.
6. **Occurrence-Update:** vorhandenes Finding aktualisieren oder Revisionen speichern?
7. **Alert-Verhalten:** nur Erstmeldung oder zusätzliche Benachrichtigung bei neuer Evidenz?
8. **Wartung/Automation:** Reicht für Fall B die Severity-Begrenzung auf low und klare Sprache, oder ist ein Maintenance-Filter vor dem MVP erforderlich?
9. **Phase-7-Regel:** Wird distributed_ssh_failures separat host-aware gehärtet oder bleibt sie unverändert?
10. **Rotation/Audit-Aufbewahrung:** Aufbewahrungsfrist für log_source_generations und finding_events.

## 12. Freigabestatus

Phase 9 bleibt **nicht freigegeben**.

Die eingereichten Entwürfe sind eine brauchbare Diskussionsgrundlage, aber die GRK-A- und GRK-B-Rückmeldungen identifizieren echte offene Architektur- und False-Positive-Risiken. Die Punkte aus Abschnitt 11 müssen entschieden und in dieser Spezifikation geschlossen werden. Danach folgt eine erneute unabhängige Review-Runde. Erst mit deren Freigabe darf die Implementierung auf Feature-Branches beginnen.


## 13. Nachtrag nach den überarbeiteten DS-A-/DS-B-Einreichungen (25.12.2026)

Die zweite Entwurfsrunde hat folgende Punkte konkretisiert:

- DS-A schlägt nun log_generations, log_cursors, event_sources, source_locks, Compare-and-Swap und eine DetectorResult-Evidenzschnittstelle vor.
- DS-B verwendet nur noch Fall A (Loginfehler → Erfolg) und Fall B (sudo → Kontoanlage), entfernt Fall C und führt occurrence_key/evidence_fingerprint getrennt ein.
- Beide Entwürfe stimmen darin überein, dass der öffentliche Event- und Finding-Vertrag unverändert bleibt und rule_id stabil sein muss.

### 13.1 Noch nicht geschlossene Punkte

**Storage / Cursor**
- event_sources braucht explizite start_offset und end_offset.
- finding_events muss die auslösenden Event-IDs dauerhaft dem Finding zuordnen.
- Copytruncate muss über den Hash des zuletzt committeten Bytebereichs geprüft werden; ein Hash „am nächsten byte_offset“ ist nicht ausreichend.
- log_generations und event_sources benötigen eine zusammengesetzte Source-/Generation-Integrität.
- cursor_events wurde als Audit-Log erwähnt, aber nicht mit Schema definiert.
- error muss nach dem Rollback in separater Transaktion protokolliert werden.
- max_line_bytes darf nicht zu einem permanent blockierten Collector durch eine einzelne überlange Zeile führen, ohne dass dieses Verhalten ausdrücklich entschieden ist.
- Lease-Schema und Worker-Recovery sind zu vervollständigen.
- DB-Lock-Timeout bleibt retrybar und ist nicht mit einem Integritätsfehler gleichzusetzen.

**Korrelation**
- occurrence_key muss die trigger_event_id enthalten, damit unterschiedliche Events mit identischem Sekunden-Zeitstempel nicht kollidieren.
- Die Evidenzmenge muss exakt definiert werden.
- Bei Fall B darf ein fehlender user-Wert nicht automatisch die host-/zeitbasierte Korrelation verhindern, da user kein Gruppierungsschlüssel ist.
- Der optionale watermark_utc-Parameter ist ohne verlässliche Event-Time-Coverage aus dem Collector nicht ausreichend begründet.
- Der Korrelator soll ausschließlich dauerhaft gespeicherte Events mit stabilen IDs auswerten, nicht wiederholt neu geparste Snapshot-Events.

**Gemeinsame Schnittstelle**
Vorgeschlagen ist eine einheitliche interne FindingCandidate-Struktur:

    finding: Finding
    occurrence_key: str
    evidence_event_ids: tuple[str, ...]
    evidence_fingerprint: str

occurrence_key basiert auf Formatversion, stabiler rule_id, Host, typisiertem Gruppierungskontext und trigger_event_id. evidence_fingerprint basiert auf rule_id und der sortierten Evidenz-ID-Menge.

Bei gleicher occurrence_key:
- gleicher Evidence-Fingerprint: No-op.
- geänderter Evidence-Fingerprint: bestehendes Finding und finding_events-Evidenz aktualisieren; detected_at bleibt unverändert.

### 13.2 Status

Die überarbeiteten Einreichungen sind gute Spezifikationsgrundlagen, aber noch nicht final abgestimmt. Die Auflagen sind in PHASE9_REVISED_SUBMISSIONS_REVIEW.md festgehalten. Phase 9 bleibt für Implementierung gesperrt. GRK-A und GRK-B erhalten den finalen gemeinsamen Stand erst nach Schließung dieser Punkte.


## 14. Nachtrag nach der dritten DS-A-/DS-B-Runde

Die dritte Runde hat die wesentlichen Schnittstellenpunkte weitgehend harmonisiert. Die Kandidatenschnittstelle lautet nun:

    FindingCandidate:
        finding: Finding
        occurrence_key: str
        evidence_event_ids: tuple[str, ...]
        evidence_fingerprint: str

DS-B liefert Kandidaten; DS-A persistiert sie. Die öffentliche Event- und Finding-Struktur bleibt unverändert.

### 14.1 Noch offene technische Korrekturen

**DS-A**
- SQL-CHECK für log_generations.final_byte_offset ist falsch herum unvollständig. Er muss aktive Generationen mit final_byte_offset NOT NULL ebenfalls verbieten.
- Überlange EOF-Zeile darf den Cursor nicht mitten in die logische Zeile verschieben. Discard-Modus bis zum nächsten LF muss persistent sein.
- Der letzte Transaktionsablauf schreibt FindingCandidates wieder in die Ingestion-TX, während der gemeinsame Entwurf zwei idempotente Stufen vorsieht. Diese Grenze muss vereinheitlicht werden.
- Lease-Erneuerung muss prüfen, dass die Lease zum Zeitpunkt der Erneuerung noch gültig ist.
- Lock-Timeout darf die Quelle nicht dauerhaft in einem manuell zu entsperrenden error-Zustand blockieren.
- Recovery einer umbenannten alten Generation über Neustarts benötigt eine konkrete Policy.

**DS-B**
- Trigger-Zeitstempel müssen zwischen evaluation_time_utc - horizon und evaluation_time_utc liegen; Zukunfts-Events dürfen nicht als Trigger dienen.
- Der Sliding-Window-Pseudocode kopiert/scannt für jedes Trigger-Event erneut group[left:right]. Die Gesamtkomplexität ist dadurch im Worst Case quadratisch bzw. proportional zur gesamten Evidenz-Ausgabemenge; die O(n log n)-Gesamtaussage ist nicht belegt.
- Event-Provenienz ist im bestehenden Event-Contract nicht erkennbar. Storage-Persistenz muss durch die Aufrufer-/Repository-Schnittstelle sichergestellt werden; Event.validate() kann das nicht feststellen.
- occurrence_key nutzt aktuell nur die ersten 16 Hex-Zeichen des SHA-256. Vollständigen Digest oder mindestens 128 Bit verwenden.
- Gesamtzahl der Kandidaten und Evidenz-Verknüpfungen pro Lauf begrenzen.
- Doppelte Event-IDs mit widersprüchlichem Inhalt explizit behandeln.

### 14.2 Status

Die Entwürfe von DS-A und DS-B sind für diese gezielte letzte Überarbeitungsrunde freigabefähig, aber noch nicht für die Implementierung oder das abschließende GRK-Review. Nach Schließen dieser Punkte werden GRK-A und GRK-B denselben gemeinsamen Spezifikations-Commit prüfen.


## 15. Nachtrag nach der vierten DS-A-/DS-B-Runde

Die vierte Runde behebt wesentliche Fehler:
- CHECK-Constraint für Generationen korrigiert.
- Discard-Modus über mehrere Läufe für überlange EOF-Zeilen ergänzt.
- Ingestion- und Correlation-TX getrennt.
- Lease-Erneuerung und DB-Lock-Timeout differenziert.
- Trigger-Horizon beidseitig geschlossen.
- vollständiger SHA-256 für occurrence_key.
- Storage-Provenienzschnittstelle und Duplicate-ID-Konflikte beschrieben.

### 15.1 Letzte offene Punkte

**DS-A**
- event_correlation_state als globaler Event-Status reicht nicht aus. Er unterscheidet keine Trigger-Verarbeitung je Korrelationsfall, markiert keine Trigger ohne Treffer und kann verspätete Events übersehen lassen, falls nur Events ohne Status an den Korrelator übergeben werden.
- Für den MVP vorzugsweise alle Trigger innerhalb der Re-Evaluation-Horizon pro Lauf deterministisch aus Storage laden und zusätzlich Lookback-Evidenz bis 600 Sekunden vor der Horizon-Grenze einbeziehen. Bereits korrelierte Events dürfen als Evidenz nicht herausgefiltert werden.
- Rotation-Recovery muss vor dem Lesen einer alten Generation die gespeicherte Dateiidentität verifizieren. Der alte file_path kann nach Rename bereits auf die neue Datei zeigen. Nicht passende Dateiidentität darf niemals als alte Generation gelesen werden.

**DS-B**
- Materialisierung scannt im Pseudocode weiterhin die ganze Gruppe pro Kandidat. Nur den Bereich [left,right) oder eine eigene sortierte Evidenzliste iterieren; tatsächliche Komplexität und zusätzliche Scan-Limits beschreiben.
- Identische Zeitstempel sollen als Batch verarbeitet werden: alle Trigger eines Zeitstempels gegen nur strikt frühere Evidenz prüfen; Evidenz dieses Zeitstempels erst danach hinzufügen.
- Trigger-Horizon und Evidenz-Ladebereich unterscheiden. Trigger: [evaluation_time-horizon, evaluation_time]. Storage muss zusätzlich bis 600 Sekunden vor die Horizon-Grenze laden.
- UTC-Vergleiche mit Mikrosekundenpräzision ausführen; ISO-8601-Contract darf nicht implizit auf Sekunden abgeschnitten werden.
- Kanonische Event-Deduplizierung einschließlich host-Normalisierung definieren.

### 15.2 Status

Die Entwürfe sind nun sehr weit fortgeschritten, aber noch nicht vollständig widerspruchsfrei. Nach Behebung dieser Punkte kann der integrierte Stand zum abschließenden GRK-Review vorgelegt werden. Phase 9 bleibt weiterhin für Implementierung gesperrt.
