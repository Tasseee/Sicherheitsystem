# Phase 9 – Persistente Logaufnahme, zeitliche Korrelation und Idempotenz

> **Status: ENTWURF – zur unabhängigen GRK-Prüfung, noch nicht zur Implementierung freigegeben.**
>
> Diese Fassung ersetzt die vorherigen offenen Entwurfsstände und Nachträge in diesem Dokument. Sie konsolidiert die Entscheidungen aus den DS-A-/DS-B-Runden und schließt die bei der vierten Review-Runde verbliebenen Architekturpunkte.
>
> **Geprüfte Implementierungsbasis:** main bei 68fc3a040213bf54c4d27045c0e895eda356a349.  
> **Dokumentationsbasis:** docs/phase9-current-state-audit, bisheriger Stand eb4452f2aa2eee9b15a346ad769926bfcac48553.
>
> Es wurde in dieser Änderung ausschließlich Dokumentation geändert. Es gibt noch keine Phase-9-Implementierung und keine Änderung an main.

## 1. Ziel und Abgrenzung

Phase 9 ergänzt zwei zusammenhängende Fähigkeiten:

1. **Persistente inkrementelle Aufnahme:** Logzeilen werden anhand stabiler Dateigenerationen und Bytepositionen aufgenommen. Event, Quellzuordnung und Cursorfortschritt werden atomar gespeichert.
2. **Zeitliche Korrelation:** Bereits dauerhaft gespeicherte Events werden anhand begrenzter Event-Time-Sequenzen ausgewertet. Wiederholte Läufe und verspätete Evidenz erzeugen keine doppelten logischen Vorkommen.

Die bestehende Pipeline bleibt:

    Collector → Normalizer → Storage → Detectors/Correlator → Alerter
                                                    ↓
                                                Dashboard

Phase 9 baut keinen vollständigen Endpoint-Monitor, keinen Remote-Dienst und keinen permanenten Daemon. Der Collector erhält eine aufrufbare Cursor-API, die nach Prozessneustarts sicher fortgesetzt werden kann. Die Scheduler-/Dauerbetrieb-Frage bleibt ein separater Integrationsschritt.

### 1.1 Nicht-Ziele

- Keine Prozess-, Netzwerk-, Datei- oder Kernel-Telemetrie; dies bleibt Phase 10.
- Keine Session-, Prozess-, Geräte-, Personen- oder Kausalitätsbehauptung aus bloßer zeitlicher Nähe.
- Keine automatische Reaktion auf Findings.
- Kein Remote-Dashboard.
- Keine Änderung am öffentlichen Event- oder Finding-Contract.
- Keine zweite Regel für bereits durch YAML abgedeckte Muster, ohne deren Überschneidung separat zu prüfen.
- Keine Garantie, dass Event-Time die tatsächliche Reihenfolge oder Vollständigkeit des Betriebssystem-Logs repräsentiert.
- Keine Exactly-once-Garantie für externe Telegram-Zustellung.

## 2. Bestehende öffentliche Verträge bleiben unverändert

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

Die bestehenden Actions bleiben login_success, login_failed, sudo_command, user_added und unknown. Neue Pflichtfelder oder Enum-Werte benötigen eine separate Contract-Version und Freigabe.

### 2.2 Finding

Der kanonische Finding-Contract bleibt exakt:

- rule_id
- detected_at
- severity
- description
- event_count

Occurrence-Schlüssel, Event-Evidenz, Cursorinformationen, Revisionen und Zustellstatus sind interne Storage-Daten und keine neuen Pflichtfelder des Finding-JSON.

### 2.3 Fachliche Bedeutung von user

- Bei sudo_command bezeichnet user den ausführenden Benutzer.
- Bei user_added bezeichnet user das neu angelegte Konto.

Diese Rollen dürfen nicht als dieselbe Person interpretiert werden. Ein user_added-Event identifiziert im aktuellen Vertrag nicht den Ersteller.

## 3. Persistente inkrementelle Quellaufnahme

### 3.1 Snapshot-Modus und Cursor-Modus sind getrennt

- Die bestehende read_last_lines(path, n)-API bleibt als Snapshot-Modus unverändert verfügbar.
- Der inkrementelle Modus erhält eine eigene API, konzeptionell collect_since_cursor(source_id).
- Der inkrementelle Modus liest Binärdaten. Byte-Offsets dürfen nicht aus einem Text-Stream berechnet werden.
- source_id ist eine stabile, konfigurierte logische Identität der Quelle. Sie darf nicht bei jeder Rotation aus dem gerade aktuellen Dateipfad neu generiert werden.
- Der Cursor-Modus verarbeitet nur vollständig abgeschlossene Zeilen; eine partielle EOF-Zeile wird nicht als Event ausgegeben.

### 3.2 Interne Storage-Struktur

Die konkrete SQL-Syntax kann bei der Implementierung angepasst werden; die folgenden Integritäts- und Zustandsverträge sind verbindlich.

**log_sources**
- source_id als Primary Key,
- configured_path,
- konfigurierte Rotations-Kandidaten bzw. Rotationsmuster,
- active_generation_id.

**log_source_generations**
- generation_id als UUIDv4 und Primary Key,
- source_id als Foreign Key,
- stabile Dateiidentität, soweit die Plattform sie bereitstellt,
- original_path und last_known_path,
- status: active, draining, closed oder lost,
- byte_offset: nächster noch nicht verarbeiteter Byte-Offset,
- cursor_version für Compare-and-Swap,
- persistenter Discard-Zustand für eine überlange, noch nicht abgeschlossene Zeile,
- Checkpoint-Offset und Checkpoint-Hash des zuletzt committeten Bytebereichs,
- opened_at, closed_at, close_reason und gegebenenfalls final_byte_offset.

**event_sources**
- event_id als Foreign Key,
- source_id und generation_id als zusammengesetzter Foreign Key,
- start_offset und end_offset,
- line_hash,
- ingested_at,
- UNIQUE(generation_id, start_offset).

Die Kombination (generation_id, start_offset) ist die eindeutige Quellposition. Identische Rohzeilen an unterschiedlichen Bytepositionen sind unterschiedliche Quellereignisse. Ein Hash allein ist kein globaler Deduplizierungsschlüssel.

**ingestion_audit**
- unveränderliche Audit-Einträge für generation_lost, copytruncate_detected, oversized_line_discarded und nicht automatisch behebbare Integritätskonflikte,
- source_id, generation_id, Zeitstempel und – soweit bekannt – betroffener Bytebereich,
- keine Secrets oder vollständigen sensiblen Logzeilen in Audit-Details.

Foreign Keys müssen auf jeder SQLite-Verbindung ausdrücklich aktiviert werden. Die zusammengesetzten Fremdschlüssel müssen verhindern, dass eine event_sources-Zeile eine Generation einer anderen source_id referenziert.

### 3.3 Dateigeneration, Rotation und Recovery

Eine Generation repräsentiert eine konkrete physische Dateiinstanz. generation_id ist unabhängig von Dateiname und Inode.

- POSIX: Dateiidentität mindestens über st_dev und st_ino.
- Windows: geeignete Volume-/File-Index-Identität.
- Fallbacks ohne verlässliche Dateidentität müssen als eingeschränkt gekennzeichnet sein.
- Ein Pfadname allein ist nie ein Beweis, dass es dieselbe Dateigeneration ist.

**Normale Rotation / rename:**

1. Erkennt der Collector am konfigurierten aktiven Pfad eine andere Dateiidentität, wird die bisherige Generation draining und eine neue Generation für die aktive Datei angelegt.
2. Für die alte Generation werden nur explizit konfigurierte Rotations-Kandidaten im Quellverzeichnis geprüft.
3. Ein Kandidat darf nur als alte Generation geöffnet werden, wenn seine Dateiidentität mit der gespeicherten Identität übereinstimmt und der gespeicherte Checkpoint am letzten committeten Bytebereich ebenfalls übereinstimmt.
4. Eine Datei am ursprünglichen Pfad, deren Identität abweicht, darf niemals als alte Generation weitergelesen werden.
5. Die alte Generation wird bis EOF abgearbeitet und dann closed. Danach wird die neue aktive Generation ab Offset 0 gelesen. Mehrere noch nicht abgeschlossene Rotationsgenerationen werden in ihrer erkannten Reihenfolge drainiert.

**Recovery nach Neustart:**

- Alle offenen draining-Generationen werden anhand der konfigurierten Rotations-Kandidaten gesucht.
- Nur ein eindeutiger Identitäts- und Checkpoint-Match erlaubt das Wiederaufnehmen.
- Bei keinem Treffer, mehreren mehrdeutigen Treffern oder Checkpoint-Mismatch wird die alte Generation auf lost gesetzt und ein ingestion_audit-Eintrag geschrieben.
- Danach wird die Datei am aktiven Pfad als neue Generation ab Offset 0 behandelt.
- Der aktive Pfad wird niemals allein deshalb als alte Generation geöffnet, weil der gespeicherte Pfadname noch existiert.

**Copytruncate:**

Copytruncate kann denselben Inode beibehalten. Deshalb reicht ein Identitätsvergleich nicht aus.

Eine neue Generation wird begonnen, wenn:
- die Dateigröße kleiner als der gespeicherte byte_offset ist, oder
- der gespeicherte Checkpoint über den letzten committeten Bytebereich nicht mehr übereinstimmt.

Die alte Generation wird als lost bzw. mit einer expliziten Truncation-Verlustmarkierung abgeschlossen; die neue Generation beginnt bei Offset 0. Es bleibt eine dokumentierte Grenze: Wenn eine Datei gekürzt und so schnell neu beschrieben wird, dass Größe und geprüfter Checkpoint identisch erscheinen, kann Copytruncate ohne zusätzliche Betriebssystem-Telemetrie nicht in jedem Fall sicher erkannt werden. Das darf nicht als vollständige Verlustfreiheit beworben werden.

### 3.4 Byte-Offset-, Hash- und Zeilen-Semantik

- byte_offset bezeichnet den nächsten noch nicht verarbeiteten Byte-Offset.
- Jede vollständig abgeschlossene Zeile besitzt start_offset und end_offset; end_offset liegt direkt hinter dem LF.
- SHA-256 wird über die exakten Rohbytes der gesamten Zeile einschließlich ihres Zeilenabschlusses berechnet. CRLF und LF haben daher unterschiedliche Rohzeilen-Hashes.
- Die Rohbytes werden erst nach dem Hashing decodiert. Ungültiges UTF-8 wird kontrolliert mit Ersatzzeichen decodiert; Byte-Offsets und Hash bleiben bytegenau.
- MAX_LOG_LINE_BYTES ist für den Cursor-Reader eine Byte-Grenze von 64 KiB. Sie ist unabhängig von der Anzahl Unicode-Zeichen.
- Eine unvollständige EOF-Zeile unterhalb der Grenze bleibt uncommittet; der Cursor bleibt an ihrem Start.
- Überschreitet eine unvollständige EOF-Zeile die Grenze, wird persistent in den Discard-Modus gewechselt. Der Cursor darf dann bis EOF vorrücken, während discard_start_offset gespeichert bleibt. In späteren Läufen werden die Bytes bis zum nächsten LF verworfen. Erst danach wird der Discard-Zustand aufgehoben.
- Eine abgeschlossene überlange Zeile wird vollständig verworfen und als oversized_line_discarded auditiert. Es wird kein künstlich gekürztes Event erzeugt.
- Der Discard-Zustand muss einen Prozessneustart überleben. Ein Neustart darf nicht mitten in der überlangen logischen Zeile wieder mit Parsing anfangen.

### 3.5 Event-UUID und Replay

- Beim ersten erfolgreichen Parse wird eine UUIDv4 erzeugt.
- Beim Replay derselben Quellposition wird zuerst event_sources geprüft.
- Existiert die Quellposition mit identischem line_hash, wird die gespeicherte event_id wiederverwendet; es wird kein neues Event erzeugt.
- Existiert die Quellposition mit abweichendem Hash, ist das ein Integritätskonflikt. Die gesamte Ingestion-Transaktion wird zurückgerollt und der Cursor nicht fortgeschrieben.
- Existiert die Quellposition nicht, werden Event und event_sources-Zuordnung gemeinsam eingefügt.
- Ein Insert-Fehler darf kein Event ohne passende event_sources-Zuordnung hinterlassen.
- Derselbe Rohinhalt an einem anderen Offset wird als neues Event gespeichert.

## 4. Ingestion-Transaktion, Parallelität und Migration

### 4.1 Atomare Ingestion-Transaktion

Für jeden Batch gilt:

1. Dateiidentität, Generation, erwartete cursor_version und byte_offset lesen.
2. Vollständige Zeilen, Bytebereiche, Hashes und Normalisierungsresultate vorbereiten.
3. BEGIN IMMEDIATE.
4. Generation und Cursorversion erneut prüfen.
5. Bestehende Quellpositionen prüfen; identischen Hash reusen, abweichenden Hash als Integritätsfehler abbrechen.
6. Neue Events, event_sources und ingestion_audit-Zeilen atomar einfügen.
7. Generation-Cursor und Discard-Zustand mit Compare-and-Swap aktualisieren.
8. COMMIT.

Bei jedem Fehler wird die gesamte Transaktion zurückgerollt. Ein Commit darf nicht nur Cursor oder Event persistieren.

### 4.2 Parallelität

Der MVP verwendet **einen aktiven Ingestion-Worker pro source_id**. Es gibt keine persistente Lease-Tabelle und keinen globalen Lock-Manager.

Zusätzliche Absicherung:
- BEGIN IMMEDIATE serialisiert SQLite-Writer.
- cursor_version, generation_id und bisheriger byte_offset müssen beim Commit mit dem erwarteten Stand übereinstimmen.
- Verliert ein Worker den Compare-and-Swap, wird sein Batch vollständig zurückgerollt und mit dem aktuellen Cursor neu gelesen.
- Ein DB-Lock-Timeout ist transient und retrybar. Er setzt die Quelle nicht auf einen permanenten Fehlerstatus.
- Ein Hash-Mismatch oder eine nicht auflösbare Dateiidentität ist ein Integritäts-/Recovery-Problem und wird separat auditiert.

### 4.3 SQLite-Migration

- Die bestehende Datenbank hat noch keine Schema-Version. Der Ausgangsstand gilt als user_version 0.
- Eine additive, transaktionale Migration auf user_version 1 ergänzt die Phase-9-Tabellen sowie die für genaue Zeitabfragen benötigte interne Zeitspalte timestamp_us.
- timestamp_us ist Integer-Epoch-Mikrosekunden, berechnet aus dem validierten UTC-Zeitstempel ohne Float-Rundung.
- Die Migration füllt timestamp_us für alle vorhandenen Events und erstellt einen passenden Index.
- Schema-Version wird erst nach erfolgreicher Erstellung aller Tabellen, Constraints und Indizes gesetzt.
- Bestehende events und findings bleiben inhaltlich erhalten. Die öffentlichen Event-/Finding-JSONs werden nicht erweitert.
- Foreign-Key-Prüfung und PRAGMA foreign_key_check gehören in die Tests.
- Downgrade wird im MVP nicht unterstützt; vor Migration ist ein Backup erforderlich.
- Tests migrieren sowohl eine leere alte DB als auch eine befüllte DB und vergleichen die bestehenden Event-/Finding-Datensätze vor und nach der Migration.

## 5. Korrelation: API, Datenherkunft und Event-Normalisierung

### 5.1 Storage-Lesevertrag

Der Korrelator darf ausschließlich dauerhaft gespeicherte Events mit stabilen IDs auswerten. Neu geparste Snapshot-Events sind keine zulässige Eingabe.

Die Orchestrierung liest für jeden Lauf:

- Trigger-Zeitbereich: [evaluation_time_utc - horizon, evaluation_time_utc]
- Storage-Ladebereich einschließlich Evidenz-Lookback: [evaluation_time_utc - horizon - 600 Sekunden, evaluation_time_utc]

Beide Grenzen sind inklusiv. Events außerhalb des Trigger-Zeitbereichs dürfen weiterhin Evidenz für einen Trigger innerhalb der Horizon sein.

Konzeptionelle Repository-API:

    get_events_for_correlation(start_epoch_us, end_epoch_us, max_events)
    correlate_events(events, evaluation_time_utc, horizon_seconds=3600)

Die Repository-Methode ist die Provenienzgrenze: Sie lädt aus events, nicht aus dem Snapshot-Collector oder aus einer nicht persistierten Event-Liste.

### 5.2 Event-Time und Präzision

- evaluation_time_utc muss zeitzonenbewusst sein und wird nach UTC normalisiert.
- Event-Zeitstempel müssen ISO-8601 mit explizitem Offset sein und werden nach UTC normalisiert.
- Intern wird Integer-Epoch-Mikrosekunden oder eine UTC-aware datetime verwendet. Sekundenabschneiden und Float-Epochs sind unzulässig.
- Das Event-Contract-Feld timestamp bleibt unverändert.
- timestamp_us ist nur ein internes Storage-/Indexfeld.
- Zukunfts-Events mit timestamp > evaluation_time_utc werden gespeichert, aber weder als Trigger noch als Evidenz dieses Laufs verwendet.
- Sortierung und Fenstergrenzen basieren auf Event-Time, nicht auf Einlese- oder Insert-Reihenfolge.
- Die RFC3164-Jahres-/UTC-Heuristik des bestehenden Normalizers bleibt eine bekannte Unsicherheitsquelle.

### 5.3 Normalisierung der Gruppierungsfelder

Die Korrelationslogik verwendet eine einheitliche kanonische Vergleichsfunktion:

- host: Unicode NFC, strip(), danach casefold(); leer/whitespace-only wird verworfen.
- user: Unicode NFC und strip(); leer/whitespace-only wird verworfen. Groß-/Kleinschreibung bleibt erhalten, da POSIX-Benutzernamen case-sensitiv sein können.
- src_ip: strip(); falls als IP-Adresse validierbar, in komprimierte kanonische Form überführen. src_ip ist in den beiden MVP-Fällen kein Gruppierungsschlüssel und kein Identitätsbeweis.
- timestamp: UTC normalisieren, Mikrosekunden erhalten.
- action, source und raw: für die Event-ID-Konfliktprüfung exakt vergleichen.

Ein Event ohne erforderliche Gruppierungswerte wird für den jeweiligen Fall ausgelassen und gezählt; fehlende Werte bilden niemals eine gemeinsame Null-Gruppe.

### 5.4 Doppelte Event-IDs

Vor der Korrelationsauswertung wird eine Event-ID-Tabelle aufgebaut:

- Dieselbe Event-ID mit identischem kanonischem Inhalt wird einmal berücksichtigt.
- Dieselbe Event-ID mit semantisch abweichendem Inhalt ist ein Integritätsfehler; der ganze Korrelationslauf bricht vor dem Persistieren von Kandidaten ab.
- Die Vergleichsfunktion nutzt die oben festgelegte Feldnormalisierung. Insbesondere werden host-Whitespace und Host-Schreibweise nicht in verschiedenen Prüfschritten unterschiedlich behandelt.
- Die Event-ID-Konfliktprüfung darf nicht stillschweigend einen der widersprüchlichen Datensätze auswählen.

## 6. Deterministische Re-Evaluation und Late Events

### 6.1 Verbindliche Re-Evaluation-Strategie

Der MVP führt **deterministische Vollauswertung innerhalb einer begrenzten Horizon** aus. Ein globaler event_correlation_state-Status pro Event wird nicht angelegt und nicht als Filter verwendet.

Für jeden Lauf:
1. Alle Trigger-Events im Intervall [evaluation_time - horizon, evaluation_time] laden.
2. Alle Events im Intervall [evaluation_time - horizon - 600s, evaluation_time] als mögliche Evidenz laden.
3. Bereits früher korrelierte Events werden nicht herausgefiltert.
4. Beide MVP-Fälle auf dem vollständigen Zeitbereich erneut auswerten.
5. Kandidaten über occurrence_key idempotent persistieren.

Damit werden Trigger ohne Finding nicht endlos als „unverarbeitet“ gespeichert. Ebenso kann ein bereits bekanntes Trigger-Event durch eine später eingetroffene Evidenz erneut ausgewertet werden. Ein Event kann Evidenz in Fall A und unabhängig davon Trigger/Evidenz in einem anderen Vorkommen sein.

### 6.2 Horizon- und Late-Event-Policy

- Default-Horizon: 3600 Sekunden.
- Zulässiger Konfigurationsbereich: 60 bis 86400 Sekunden.
- Maximaler Lookback der MVP-Fälle: 600 Sekunden.
- Die Trigger-Horizon begrenzt nur, welche Abschluss-Events erneut ausgewertet werden.
- Die Storage-Abfrage reicht zusätzlich um 600 Sekunden zurück, damit auch Trigger am unteren Horizon-Rand ihren vollständigen Lookback erhalten.
- Ein verspätet eingetroffenes Event wird dauerhaft gespeichert. Liegt sein Event-Time-Wert innerhalb des Evidenzbereichs eines aktiven Triggers, wird es bei der nächsten Auswertung berücksichtigt.
- Ein Event mit Event-Time außerhalb der Trigger-Horizon ist kein Trigger mehr. Es kann trotzdem Evidenz eines jüngeren Triggers sein, sofern es innerhalb dessen 300-/600-Sekunden-Lookbacks liegt.
- Liegt ein verspätetes Abschluss-Event bereits außerhalb der Trigger-Horizon, wird das alte Vorkommen im MVP nicht automatisch wieder geöffnet. Das gespeicherte Event bleibt erhalten; der Lauf zählt bzw. protokolliert solche außerhalb der automatischen Korrelationsreichweite liegenden Events.
- Es gibt kein Wasserzeichen und keine Behauptung, dass ein Zeitfenster vollständig oder endgültig geschlossen sei. Der Collector liefert derzeit keine belastbare Event-Time-Coverage-Garantie.

## 7. Korrelationsalgorithmus und Ressourcenlimits

### 7.1 Gleiche Zeitstempel ohne erfundene Reihenfolge

Events werden pro Korrelationsgruppe nach UTC-Zeitstempel sortiert und in Batches mit exakt gleichem Zeitstempel verarbeitet:

1. Lookback-Zustand anhand der vorherigen Zeitstempel aktualisieren und abgelaufene Evidenz entfernen.
2. Alle Trigger dieses Zeitstempel-Batches gegen ausschließlich strikt frühere Evidenz bewerten.
3. Erst danach die Evidenz-Events des aktuellen Zeitstempel-Batches in den Zustand aufnehmen.

Ein Event derselben Zeitstempelgruppe kann somit nicht als „vorher“ für ein anderes Event derselben Gruppe gelten. Es wird keine künstliche Reihenfolge aus Event-ID, Einlesereihenfolge oder SQL-Reihenfolge konstruiert.

### 7.2 Sliding-Window-Algorithmus

- Gruppen und Events werden einmal sortiert.
- Je Gruppe wird eine Queue/Deque der aktuell gültigen Evidenz geführt.
- Beim Fortschreiten der Event-Time werden ältere Evidenzeinträge aus der Queue entfernt.
- Ein Trigger materialisiert nur die Evidenz aus seiner aktiven Queue bzw. dem bereits bekannten gültigen Zeitbereich; die gesamte Gruppenliste wird nicht für jeden Trigger erneut gescannt.
- Die Laufzeit ist O(n log n + Σw_i), wobei n die Events des Laufs und w_i die tatsächlich ausgegebenen Evidenz-Links je Kandidat bezeichnet.
- Die Implementierung muss Benchmarks mit vielen Triggern und stark überlappenden Fenstern enthalten. Die Komplexitätsaussage darf nicht besser sein als der tatsächlich implementierte Code.

### 7.3 Harte Ressourcenlimits

MVP-Default-Limits:

- maximal 100.000 geladene Events pro Korrelationslauf,
- maximal 10.000 FindingCandidates pro Lauf,
- maximal 10.000 Evidenz-Links pro Kandidat,
- maximal 1.000.000 Evidenz-Links insgesamt pro Lauf.

Wird ein Limit überschritten:
- Korrelationslauf mit einem expliziten Capacity-Error abbrechen,
- keine teilweise Finding-/Evidence-Aktualisierung persistieren,
- Diagnosezähler und Fehlerstatus ausgeben,
- nächsten Lauf mit unveränderten gespeicherten Events erneut versuchen oder Konfiguration nach Review anpassen.

Es ist unzulässig, Evidenz stillschweigend abzuschneiden oder ein unvollständiges Finding als vollständig auszugeben.

## 8. FindingCandidate, Occurrence-Identität und Persistenz

### 8.1 Interne Kandidatenschnittstelle

    FindingCandidate:
        finding: Finding
        occurrence_key: str
        evidence_event_ids: tuple[str, ...]
        evidence_fingerprint: str

DS-Bs Korrelationslogik erzeugt FindingCandidates; die Storage-Schicht persistiert sie. Der Event- und Finding-Contract wird nicht verändert.

### 8.2 Stabile Occurrence-Identität

rule_id bleibt stabil und bezeichnet einen Korrelationsfall, niemals Host, Benutzer oder Fenster.

MVP-rule_ids:
- temporal_failed_login_then_success
- temporal_sudo_then_user_added

occurrence_key ist der volle SHA-256-Hexdigest über eine kanonische UTF-8-JSON-Serialisierung mit Formatversion 1 und:
- stabiler rule_id,
- normalisiertem host,
- typisiertem Gruppierungskontext (bei Fall A host + user, bei Fall B nur host),
- trigger_event_id.

Die trigger_event_id ist zwingend enthalten. Unterschiedliche Abschluss-Events erzeugen daher unterschiedliche Vorkommen, auch wenn ihre Event-Time identisch ist.

evidence_fingerprint ist der volle SHA-256-Hexdigest über die kanonisch serialisierte, sortierte, eindeutige Menge der tatsächlichen Evidenz-Event-IDs einschließlich des Trigger-Events.

### 8.3 Exakte Evidenzmenge

- Fall A: alle login_failed-Events desselben normalisierten (host, user), deren Event-Time strikt vor dem Trigger liegt und innerhalb des inklusiven 300-Sekunden-Lookbacks liegt, plus das auslösende login_success-Event.
- Fall B: alle sudo_command-Events desselben normalisierten host, deren Event-Time strikt vor dem Trigger liegt und innerhalb des inklusiven 600-Sekunden-Lookbacks liegt, plus das auslösende user_added-Event.
- event_count ist die Anzahl der eindeutigen Event-IDs in evidence_event_ids.
- Die Evidenzmenge wird nicht aus description oder event_count rekonstruiert.

### 8.4 Datenbank-Upsert und spät erweiterte Evidenz

Interne Tabellen:
- finding_occurrences: occurrence_key UNIQUE, Zuordnung zum kanonischen Finding, rule_id, evidence_fingerprint, first_detected_at und updated_at.
- finding_events: eindeutige Zuordnung zwischen occurrence_key bzw. Finding-ID und jedem tatsächlichen evidence_event_id.

Bei Persistierung:
- Neue occurrence_key: kanonisches Finding, Occurrence und vollständige Event-Evidenz in einer Correlation-Transaktion einfügen.
- Gleiche occurrence_key und gleicher evidence_fingerprint: No-op.
- Gleiche occurrence_key, aber geänderter evidence_fingerprint: bestehendes Vorkommen aktualisieren und die vollständige Evidenz-Linkmenge ersetzen. event_count entspricht danach der neuen Evidenzmenge.
- detected_at und first_detected_at bleiben bei Evidence-Updates unverändert.
- Widersprüchliche Rule-/Host-/Trigger-Zuordnung zur gleichen occurrence_key ist ein Integritätsfehler und rollt die Transaktion zurück.
- Es gibt im MVP keine automatische Incident-Zusammenführung und keine Löschung bereits persistierter Events.

### 8.5 Alert-Abgrenzung

Die Phase-9-Abnahme dedupliziert Finding-Vorkommen und Evidenz in Storage. Sie behauptet keine Exactly-once-Telegram-Zustellung: der vorhandene Telegram-Alerter hat derzeit keine persistente Outbox oder providerseitige Idempotency-Key-Unterstützung.

Die automatische Telegram-Outbox ist deshalb **nicht Teil dieses MVP** und bleibt ein separates Querschnittsarbeitspaket. Phase 9 darf bei einer bloßen Evidenzerweiterung keine neue Finding-Occurrence erzeugen. Eine spätere Alerter-Integration muss die unvermeidbare Crash-Lücke zwischen externer Annahme und lokalem Zustell-Commit ausdrücklich behandeln.

## 9. MVP-Korrelationsfälle

### 9.1 Fall A – fehlgeschlagene Logins mit anschließendem Erfolg

- Actions: login_failed und login_success.
- Gruppierung: normalisiertes (host, user); beide Werte müssen nicht leer sein.
- Trigger: jedes login_success innerhalb der Re-Evaluation-Horizon.
- Lookback: gleitend 300 Sekunden, inklusiver unterer Rand.
- Reihenfolge: jedes berücksichtigte login_failed muss strikt vor dem login_success liegen.
- Mindestbedingung: mindestens fünf login_failed-Events.
- Identische Zeitstempel zwischen failure und success begründen keine Reihenfolge und zählen nicht als vorheriger Fehlschlag.
- Kein Fallback auf src_ip, wenn user fehlt.
- Host-übergreifende Gruppierung ist ausgeschlossen.
- Severity höchstens medium.
- Beschreibung bleibt auf gehäufte fehlgeschlagene Loginversuche mit anschließendem erfolgreichen Login für denselben Host/Benutzer beschränkt. Keine Aussage über denselben Client, dieselbe Sitzung oder erfolgreiche Kompromittierung.

### 9.2 Fall B – sudo-Aktivität gefolgt von Kontoanlage auf demselben Host

- Actions: sudo_command und user_added.
- Gruppierung: normalisierter host; user wird ausdrücklich nicht als Gruppierungsschlüssel verwendet.
- Trigger: jedes user_added innerhalb der Re-Evaluation-Horizon.
- Lookback: gleitend 600 Sekunden, inklusiver unterer Rand.
- Reihenfolge: jedes berücksichtigte sudo_command muss strikt vor dem user_added liegen.
- Mindestbedingung: mindestens ein sudo_command.
- Fehlende user-Werte verhindern diesen Fall nicht.
- Identische Zeitstempel begründen keine Reihenfolge.
- Severity im MVP höchstens low.
- Beschreibung: sudo-Aktivität und Kontoanlage wurden auf demselben Host in engem zeitlichem Abstand beobachtet. Keine Aussage, dass der sudo-Benutzer das Konto angelegt hat oder dass eine Persistenzmaßnahme vorliegt.
- Es gibt im MVP keinen Maintenance-Filter. Der Event-Contract enthält keine ausreichende Actor-/Maintenance-Information für eine verlässliche Unterdrückung legitimer Admin-Sequenzen. Die niedrige Severity und zurückhaltende Sprache begrenzen die Aussage, verhindern aber nicht jedes False Positive.

### 9.3 Nicht-MVP – mehrere Quell-IPs bei Loginfehlern

Die bestehende Phase-7-Regel distributed_ssh_failures prüft bereits fehlgeschlagene Logins desselben Benutzers über mehrere src_ip-Werte innerhalb von 300 Sekunden. Die derzeitige Gruppierung ist nicht host-spezifisch.

Eine zweite fast identische Phase-9-Regel wird nicht hinzugefügt. Eine mögliche Host-Härtung der vorhandenen YAML-Regel ist ein separates Arbeitspaket mit NAT-Fällen, Positiv-/Negativtests und eigenständiger Review-Freigabe.

## 10. Transaktionsgrenzen und Fehlerverhalten der Korrelation

- Ingestion und Korrelation sind getrennte Transaktionsstufen.
- Ein Crash nach Ingestion, aber vor Korrelation, führt beim nächsten Lauf zur erneuten deterministischen Auswertung des gespeicherten Zeitbereichs.
- Finding, Occurrence und alle zugehörigen finding_events werden in einer einzigen Correlation-Transaktion geschrieben.
- Kein globaler event_correlation_state-Filter wird beim Laden oder Bewerten benutzt.
- Ein Capacity-Error, Event-ID-Konflikt oder DB-Fehler persistiert keine Teilmenge von Finding-Updates.
- Ein erneuter Lauf mit denselben gespeicherten Events erzeugt dieselben occurrence_keys und evidence_fingerprints.
- Das Korrelations-Ergebnis muss Diagnosezähler ausgeben: geladene Events, Trigger im Horizon, wegen fehlender Pflichtfelder übersprungene Events, Zukunfts-Events, Kandidaten, Evidenz-Links und Capacity-Errors.

## 11. Verbindliche Abnahmetests

### 11.1 Cursor, Rotation und Storage

- Migration einer leeren alten Datenbank.
- Migration einer befüllten alten Datenbank; alle bestehenden Events und Findings bleiben inhaltlich erhalten.
- Foreign Keys sind auf jeder verwendeten Verbindung aktiv; PRAGMA foreign_key_check bleibt sauber.
- Event, event_sources und Cursor werden gemeinsam committet oder gemeinsam zurückgerollt.
- Replay derselben generation_id/Offset/Hash liefert dieselbe gespeicherte Event-ID.
- Derselbe Rohtext an unterschiedlichen Offsets bleibt zwei Events.
- Dieselbe Quellposition mit anderem Hash führt zu Integritätsfehler und Cursor-Rollback.
- Zwei Worker mit derselben erwarteten cursor_version können nicht beide Fortschritt committen.
- Rotationstest: auth.log teilweise lesen, zu auth.log.1 umbenennen, neue auth.log anlegen und Prozess neu starten. Die alte Generation wird ausschließlich über Identitäts- und Checkpoint-Match geöffnet; neue auth.log startet als neue Generation bei Offset 0.
- Wenn die alte Rotationsdatei nicht gefunden oder nicht eindeutig identifiziert wird, wird generation_lost auditiert; die neue aktive Datei wird niemals als alte Generation gelesen.
- Copytruncate bei gleichbleibendem Inode wird bei kleinerer Dateigröße oder Checkpoint-Mismatch erkannt und startet neue Generation.
- Die dokumentierte Copytruncate-Grenze bei identischem Checkpoint wird als bekannte Limitierung in Tests/Docs sichtbar gehalten.
- Unvollständige letzte Zeile unterhalb des Byte-Limits wird nicht verarbeitet; spätere Vervollständigung wird genau einmal verarbeitet.
- Überlange EOF-Zeile: Discard-Zustand bleibt über Neustart erhalten; die Zeile wird bis LF verworfen; nachfolgende vollständige Zeilen werden korrekt verarbeitet.
- LF, CRLF, ungültige UTF-8-Bytes und Byte-Offsets werden korrekt getestet.
- Hash umfasst exakt Rohzeile einschließlich Zeilenabschluss.
- Ein DB-Lock-Timeout ist retrybar und lässt den Cursor unverändert.
- Fehlgeschlagener Quellzuordnungs-Insert hinterlässt kein Event-Orphan.

### 11.2 Korrelation

- Gleicher user auf zwei Hosts darf nicht gruppiert werden.
- Host-Whitespace und Host-Schreibweise werden in Gruppierung und Duplicate-ID-Prüfung gleich normalisiert.
- User wird getrimmt, aber nicht casefolded.
- Identische UTC-Zeitpunkte mit unterschiedlichen ISO-Offsets werden als derselbe Zeitstempel behandelt.
- Mikrosekunden bleiben bei Sortierung, Boundaries und Duplicate-ID-Prüfung erhalten.
- Case-A-Lookback-Grenze bei exakt 300 Sekunden ist inklusiv; knapp außerhalb zählt nicht.
- Case-B-Lookback-Grenze bei exakt 600 Sekunden ist inklusiv; knapp außerhalb zählt nicht.
- Gleichzeitige failure/success- bzw. sudo/user_added-Zeitstempel erzeugen keine Sequenz.
- Alle Trigger desselben Zeitstempel-Batches sehen dieselbe Evidenzmenge aus strikt früheren Zeitstempeln.
- Fehlende, leere und whitespace-only Host-/User-Werte bilden keine Null-Gruppe.
- Fall B funktioniert auch bei fehlendem user.
- Ein Event außerhalb der Trigger-Horizon wird nicht als Trigger ausgewertet, kann aber Evidenz für einen jüngeren Trigger sein, wenn es im Lookback liegt.
- Ein Event außerhalb des gesamten Ladebereichs bleibt gespeichert und wird nicht als automatisch korreliert dargestellt.
- Ein verspätetes Event innerhalb des Evidenz-Lookbacks aktualisiert denselben occurrence_key und dessen Evidenzmenge.
- Gleiche Event-ID mit identischem normalisiertem Inhalt zählt einmal; gleiche ID mit abweichendem Inhalt bricht den Lauf ab.
- Der vollständige SHA-256-Digest wird für occurrence_key und evidence_fingerprint verwendet.
- evidence_event_ids enthält exakt die in Abschnitt 8.3 definierte Menge; event_count ist deren Anzahl.
- Derselbe Lauf zweimal erzeugt beim zweiten Lauf keine neue Occurrence und keinen Evidence-Write.
- Capacity-Limits brechen den Lauf ohne teilweise Persistierung ab.
- Starke Überlappung vieler Trigger wird mit Benchmark getestet; Implementierung scannt nicht die vollständige Gruppe für jeden Trigger erneut.
- Fall-B-Text behauptet keine Täterschaft/Kausalität und Severity überschreitet nie low.
- Finding-/Event-JSON bleiben exakt auf ihren bestehenden Contracts.

### 11.3 Regression und CI

- Alle bestehenden Phase-0–8-Tests bleiben grün.
- Python 3.11, 3.12 und 3.13.
- pytest, compileall und Streamlit AppTest für alle sechs Dashboard-Seiten.
- Snapshot-Collector und bestehende YAML-Regeln behalten ihre bisherigen Regressionstests.

## 12. Bewusste Grenzen und getrennte Folgearbeiten

1. **Collector-Coverage:** Der bestehende Collector ist derzeit Snapshot-only. Phase 9 ergänzt eine Cursor-API, aber noch keinen permanenten Daemon und keine vollständige PC-Telemetrie.
2. **Copytruncate:** Identische Dateiidentität, Größe und geprüfter Checkpoint können einen sehr schnellen truncate-and-rewrite-Fall ununterscheidbar machen. Diese Grenze bleibt dokumentiert.
3. **Event-Time:** RFC3164-Zeitstempel enthalten kein Jahr/keine Zone; die bestehende Heuristik bleibt eine Unsicherheitsquelle.
4. **Maintenance/Intent:** Fall B kann legitime Administration erfassen; niedrige Severity und zurückhaltende Beschreibung sind keine perfekte False-Positive-Vermeidung.
5. **Alert-Outbox:** Exactly-once-Telegram-Zustellung ist ohne persistente Outbox und providerseitige Idempotenz nicht gewährleistet. Outbox bleibt separat.
6. **Retention/Backup:** Aufbewahrungsfristen, Bereinigung und getesteter Backup-/Restore-Ablauf bleiben separate Betriebsentscheidungen.
7. **Dauerbetrieb:** Scheduler/Daemon und End-to-End-Betrieb werden erst nach Freigabe der API-/Storage-Bausteine separat geplant.

## 13. Freigabestatus und Implementierungs-Gates

Phase 9 ist weiterhin **nicht zur Implementierung freigegeben**.

Reihenfolge:
1. GRK-A prüft Architektur, Datenmodell, Transaktionen, Migration, Cursor-/Rotation-Recovery und Contract-Kompatibilität.
2. GRK-B prüft adversarial False Positives, Host-/User-Grenzen, Zeitsemantik, Late Events, Replay, Ressourcenlimits und Race-/Recovery-Fälle.
3. Beide Reviewer prüfen exakt denselben Commit und liefern konkrete P0/P1/P2-Befunde mit Tests oder Gegenbeispielen.
4. Projektleitung konsolidiert die Befunde und entscheidet über die Freigabe.
5. Erst danach dürfen getrennte Implementierungs-PRs für Cursor/Storage, Correlator und Integration beginnen.

Die früheren DS-A-/DS-B-Review-Dokumente bleiben als Historie erhalten. Für die abschließende Prüfung ist ausschließlich diese Fassung maßgeblich; ältere offene Formulierungen gelten als superseded, soweit sie diesem Vertrag widersprechen.


## 14. Verbindlicher Nachtrag aus den unabhängigen GRK-Prüfungen

**Normativer Status:** Dieser Abschnitt setzt widersprüchliche Zeit-, Transaktions-, Ressourcen- und Abnahmetestformulierungen in den vorherigen Abschnitten außer Kraft. Bei Konflikten gilt Abschnitt 14. Die erste GRK-Runde bewertete die Spezifikation übereinstimmend als freigabefähig mit Auflagen; dieser Nachtrag schließt die Auflagen dokumentationsseitig. Er ist selbst noch keine Implementierungsfreigabe.

### 14.1 Einheitliche halboffene Zeitsemantik (GRK-A P1-01)

Alle Zeitbereiche in Phase 9 sind links inklusiv und rechts exklusiv: [start, end). Das entspricht der bestehenden Zeitfenstersemantik der Detector-Engine.

- Trigger-Bereich: [evaluation_time_utc - horizon, evaluation_time_utc).
- Vollständiger Storage-Ladebereich einschließlich Evidenz-Lookback: [evaluation_time_utc - horizon - 600 Sekunden, evaluation_time_utc).
- Fall-A-Evidenz: [trigger_time - 300 Sekunden, trigger_time).
- Fall-B-Evidenz: [trigger_time - 600 Sekunden, trigger_time).

Damit gehört ein Event exakt am unteren Horizon- bzw. Lookback-Rand zum Bereich. Ein Event exakt am rechten Rand gehört nicht dazu. Ein Trigger mit Timestamp exakt evaluation_time_utc wird in diesem Lauf noch nicht ausgewertet; bei einem späteren Evaluation-Zeitpunkt kann er berücksichtigt werden, sofern er dann innerhalb der Horizon liegt. Storage-API-Parameter start_epoch_us sind inklusiv und end_epoch_us exklusiv. Der Text in §§5.1, 6.1, 8.3, 9.1 und 9.2 ist entsprechend auszulegen.

### 14.2 Same-Timestamp-Batches (GRK-A P1-02, GRK-B P2-1)

Alle Events mit exakt gleichem normalisiertem timestamp_us bilden einen Batch. Trigger des Batches sehen nur Evidenz aus strikt früheren Zeitstempel-Batches. Kein Event darf Evidenz für ein anderes Event desselben Batches sein, unabhängig von action oder ID.

Innerhalb des Batches wird event_id aufsteigend sortiert, ausschließlich um Iteration, Kandidatenerzeugung und Evidenzserialisierung reproduzierbar zu machen. Diese Sortierung ist keine zeitliche Reihenfolge und darf keine gegenseitige Evidenz freischalten. Alle Trigger eines Batches sehen exakt denselben vorherigen Evidenzzustand.

### 14.3 Ingestion-Crash-Konsistenz und Replay (GRK-B P0-1)

Ein Ingestion-Batch muss vollständig innerhalb einer SQLite-Transaktion auf derselben Datenbankverbindung liegen. Atomar eingeschlossen sind:
- Event-Datensätze,
- event_sources-Zuordnungen,
- ingestion_audit-Einträge,
- Generationscursor einschließlich byte_offset und cursor_version,
- der vollständige persistente Discard-Zustand.

Ein Prozessabbruch vor erfolgreichem COMMIT muss nach SQLite-Recovery den vollständigen alten Zustand ergeben. Wenn COMMIT erfolgreich war, müssen alle oben genannten Änderungen gemeinsam sichtbar sein. Ein teilweise sichtbarer Batch ist unzulässig.

Nach Neustart ist ausschließlich der persistierte DB-Cursor maßgeblich; ein in-memory Offset ist nicht autoritativ. Geht die Commit-Bestätigung beim Aufrufer verloren, liest der nächste Lauf den bereits fortgeschriebenen Cursor. Wird dieselbe Quellposition erneut angeboten, wird bei identischem line_hash die vorhandene event_id wiederverwendet; ein abweichender Hash führt zum Rollback. Der Replay-Pfad darf niemals eine zweite logische Quellpositionszuordnung erzeugen.

Verbindlicher Fault-Injection-Test: Abbruch nach Event-Insert, aber vor Cursor-CAS. Nach Datenbank-Recovery müssen entweder Event, Quellenlink, Audit, Cursor und Discard gemeinsam zurückgerollt oder gemeinsam committet sein. Der Neustart darf weder ein Event ohne Quellenlink noch einen Cursor ohne Event hinterlassen. Zusätzlich wird ein erfolgreicher Commit mit verlorener Aufruferbestätigung getestet.

### 14.4 Rotations-Candidate-Discovery (GRK-B P1-1)

Für einen konfigurierten aktiven Pfad wie /var/log/auth.log sind die Default-Rotationskandidaten ausschließlich die unkomprimierten Geschwisterpfade /var/log/auth.log.1 bis /var/log/auth.log.10 im selben Verzeichnis. Mehrere offene nummerierte Generationen werden in der Reihenfolge .10 bis .1 (alt nach neu) abgearbeitet.

Komprimierte Dateien wie .gz oder .xz, datumsbasierte Namen und beliebige rekursive Directory-Scans sind keine Default-Kandidaten. Andere Rotationsschemata müssen vom Operator explizit und begrenzt konfiguriert werden. Der aktive Pfad selbst ist niemals Recovery-Kandidat einer draining-Generation.

Auch bei konfigurierten Kandidaten ist Wiederaufnahme nur erlaubt, wenn Dateiidentität und Checkpoint übereinstimmen. Fehlt der Kandidat, ist die Identität mehrdeutig oder stimmt der Checkpoint nicht, wird die Generation als lost auditiert. Es wird niemals auf Verdacht eine Datei geöffnet.

### 14.5 Copytruncate als explizite Verlustgrenze (GRK-B P1-2)

Der bereits beschriebene Grenzfall bleibt bewusst ungelöst: Wenn Copytruncate dieselbe Dateiidentität, dieselbe beobachtete Dateigröße und denselben geprüften Checkpoint hinterlässt, kann der Cursor-Collector die Truncation nicht zuverlässig erkennen. Die Spezifikation behauptet keine vollständige Verlustfreiheit.

Verbindlicher Negativtest: Truncation und Rewrite mit identischer Größe und identischem geprüften Checkpoint müssen als nicht zuverlässig unterscheidbarer Fall dokumentiert sein. Der Test darf keine nicht vorhandene Erkennung behaupten. Diese Grenze muss auch in der späteren Betriebsdokumentation sichtbar bleiben.

### 14.6 max_events ohne stilles Abschneiden (GRK-A P2-01, GRK-B P1-3)

Das Default-Limit von 100.000 Events gilt global pro vollständigem Korrelationslauf über alle Hosts und alle konfigurierten Quellen. Es gilt nicht separat pro Host oder source_id.

Das Repository prüft die vollständige Anzahl der Events im angeforderten halboffenen Ladebereich innerhalb derselben konsistenten SQLite-Read-Snapshot-Sicht, die für den anschließenden SELECT verwendet wird:
- Bei Anzahl kleiner oder gleich max_events werden alle Datensätze geladen.
- Bei Anzahl größer als max_events wird vor der Korrelationsauswertung CapacityError zurückgegeben.
- Es ist verboten, per LIMIT max_events stillschweigend nur die neuesten oder einen beliebigen Teil der Events zu laden.
- Ein CapacityError wird als strukturierter correlation_capacity_error mit Zeitbereich, Anzahl und Limit protokolliert. Keine Finding-, Occurrence- oder Evidence-Teilaktualisierung dieses Laufs wird persistiert.

Insbesondere muss ältere Evidenz aus dem zusätzlichen 600-Sekunden-Lookback vollständig geladen sein. Wird das globale Limit überschritten, darf weder die älteste Evidenz entfernt noch ein unvollständiges Finding ausgegeben werden.

### 14.7 Atomare Late-Evidence-Ersetzung (GRK-B P1-5)

Bei gleicher occurrence_key und verändertem evidence_fingerprint werden alle Änderungen gemeinsam in genau einer Correlation-Transaktion ausgeführt:
1. alte finding_events-Links löschen,
2. vollständige neue finding_events-Linkmenge einfügen,
3. evidence_fingerprint und event_count aktualisieren,
4. updated_at aktualisieren.

Finding, Occurrence und Links werden gemeinsam zwischen BEGIN IMMEDIATE und COMMIT geschrieben. Ein Fehler nach dem DELETE, aber vor vollständigem INSERT, rollt alle Änderungen zurück. Nach Rollback müssen alter Fingerprint, alter Zähler und die vollständige alte Linkmenge bestehen bleiben. detected_at und first_detected_at werden bei Evidence-Updates nicht verändert.

Verbindlicher Fault-Injection-Test: Fehler unmittelbar nach dem Löschen der alten Links; anschließend muss die alte vollständige Occurrence unverändert lesbar sein.

### 14.8 Korrelation ist at-least-once (GRK-A P1-03)

Die Ingestion-Transaktion und die Correlation-Transaktion bleiben getrennt. Korrelation ist bewusst at-least-once: nach einem Crash zwischen erfolgreichem Ingestion-COMMIT und Correlation-COMMIT wird derselbe gespeicherte Zeitbereich beim nächsten Poll-Zyklus erneut ausgewertet.

Die deterministische Vollauswertung plus occurrence_key verhindert eine zweite logische Occurrence. Ein unveränderter evidence_fingerprint ist ein No-op; geänderte Evidenz aktualisiert dieselbe Occurrence. Ein Crash während der Correlation-Transaktion lässt nach SQLite-Recovery den vollständigen alten oder vollständigen neuen Zustand zurück, niemals eine teilweise Finding-/Evidence-Menge. Dies ist keine Exactly-once-Garantie für Telegram oder andere externe Zustellung.

### 14.9 Migration, Orchestrierung, Multi-Source und Retention (GRK-A offene Entscheidungen)

- Bestehendes String-Feld events.timestamp, vorhandene Indizes und bestehende Timestamp-Abfragen bleiben erhalten. Neue Phase-9-Korrelationsabfragen verwenden timestamp_us und dessen Index; die alte Abfrage-API wird nicht ersetzt.
- Ein Poll-Zyklus ingestiert jede konfigurierte source_id in stabiler Reihenfolge. Erst wenn jede Quelle erfolgreich einen Batch committet oder „keine neuen vollständigen Zeilen“ gemeldet hat, wird eine gemeinsame evaluation_time_utc erfasst und ein Korrelationslauf gestartet. Bei einem nicht behebbaren Ingestion-Fehler wird die Korrelation dieses Zyklus ausgelassen; bereits committete Events bleiben erhalten und werden im nächsten erfolgreichen Zyklus erneut berücksichtigt.
- Ein Korrelationslauf umfasst alle gespeicherten Events aller konfigurierten Quellen in einer konsistenten DB-Read-Snapshot-Sicht und verwendet eine gemeinsame evaluation_time_utc. source_id ist kein Gruppierungsschlüssel; Host-/User-Gruppierung bleibt maßgeblich.
- Phase 9 führt keine automatische Retention oder Bereinigung für events, event_sources, log_source_generations, finding_occurrences und finding_events ein. Diese Daten bleiben im MVP erhalten. Retention, sichere Lösch-/Cascade-Regeln und Backup/Restore müssen vor längerem Dauerbetrieb separat festgelegt werden.
- Events mit timestamp größer als evaluation_time_utc sind weder Trigger noch Evidenz dieses Laufs. Ein Event exakt evaluation_time_utc ist aufgrund der rechts-exklusiven Endgrenze ebenfalls ausgeschlossen und kann ab dem nächsten späteren Evaluation-Zeitpunkt berücksichtigt werden.

### 14.10 Zusätzliche verbindliche Abnahmetests

Neben der bisherigen Testliste sind mindestens erforderlich:
1. Crash/Fault-Injection nach Event-Insert vor Cursor-CAS; nach Neustart nur vollständiger alter oder vollständiger neuer Zustand.
2. Commit mit verlorener Aufruferbestätigung; DB-Cursor und Event werden nicht doppelt fortgeschrieben.
3. Rename auth.log → auth.log.1, neue auth.log, Restart; Recovery nur über Identitäts- und Checkpoint-Match auf einem zulässigen Kandidaten.
4. Fehlender Kandidat, falsche Identität und Checkpoint-Mismatch führen zu generation_lost, niemals zum Lesen der neuen aktiven Datei als alte Generation.
5. Copytruncate mit identischer Dateiidentität, Größe und Checkpoint als explizit nicht zuverlässig erkennbarer Grenzfall.
6. Horizon-Untergrenze und Fall-A-/Fall-B-Lookback-Untergrenzen sind inklusiv; rechte Grenzen sind exklusiv.
7. Fünf login_failed und ein login_success mit identischem timestamp_us erzeugen kein Fall-A-Finding.
8. Trigger am unteren Horizon-Rand benötigt Lookback-Evidenz außerhalb der Trigger-Horizon; bei max_events+1 muss CapacityError entstehen, statt Evidenz still abzuschneiden.
9. Fehler nach DELETE alter finding_events-Links; Rollback stellt alte Linkmenge, Fingerprint und event_count vollständig wieder her.
10. Gleiche Event-ID mit abweichendem Inhalt bricht ab; Zukunfts-Events und Events exakt evaluation_time_utc sind im aktuellen Lauf ausgeschlossen.
11. Leere/whitespace-only Pflichtfelder werden ausgelassen; paralleler zweiter Worker verliert CAS und rollt vollständig zurück.
12. Migration einer leeren und befüllten DB erhält Event-/Finding-Daten, bestehende String-Timestamp-Abfragen und alte Indizes; timestamp_us und Foreign Keys sind korrekt.
13. Legitime Fall-B-Wartungssequenz darf ein Low-Severity-Finding auslösen. Dies ist erwartetes MVP-Verhalten und kein Fehltest; es darf keine Actor-/Kausalitätsbehauptung entstehen.
14. Benchmark mit vielen Triggern und stark überlappenden Fenstern belegt, dass nicht pro Trigger erneut die gesamte Eventgruppe gescannt wird.
15. Multi-Source-Lauf verwendet eine gemeinsame Evaluation-Time; Cross-Host-Korrelation bleibt ausgeschlossen.

