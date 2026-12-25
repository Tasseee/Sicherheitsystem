# Phase 9 – Bestandsaufnahme und Integrationsleitplanken

**Status:** Arbeitsdokument, keine freigegebene Spezifikation  
**Geprüfter Stand:** `main` bei `68fc3a040213bf54c4d27045c0e895eda356a349`  
**Zweck:** Unabhängige Bestandsaufnahme der vorhandenen Schnittstellen als Ergänzung zu den Entwürfen von DS-A und DS-B.

Dieses Dokument legt keine endgültigen Phase-9-Entscheidungen fest. Es hält den tatsächlich vorhandenen Codezustand, daraus folgende technische Grenzen und notwendige Abnahmepunkte fest. Die Entwürfe von DS-A/DS-B und die Reviews von GRK-A/GRK-B haben Vorrang bei der Ausarbeitung der gemeinsamen Spezifikation.

## 1. Geprüfte Implementierung

Untersuchte Dateien:

- `src/collector/auth_log.py`
- `src/normalizer/ssh.py`
- `src/normalizer/schema.py`
- `src/storage/db.py`
- `src/storage/models.py`
- `src/detectors/engine.py`
- `docs/CONTRACTS.md`
- `docs/DECISIONS.md`
- `docs/ROADMAP.md`
- zugehörige Collector-, Normalizer- und Storage-Tests

## 2. Tatsächlicher Ist-Zustand

### 2.1 Collector

`read_last_lines(path, n)` öffnet die Datei im Textmodus und gibt nur die letzten `n` Zeilen zurück. Es gibt aktuell:

- keinen persistenten Byte-Offset,
- keine Identität einer Datei-Generation,
- keine Rotation- oder Copytruncate-Erkennung,
- keinen Zustand für eine unvollständige letzte Zeile,
- keinen garantierten Zusammenhang zwischen dem gelesenen Snapshot und einem späteren Datenbank-Commit.

Die Längenbegrenzung schützt den Speicherverbrauch pro Zeile. Für einen späteren persistenten Cursor reicht ein Text-Stream allein nicht aus: Dateipositionen müssen in Bytes definiert werden, während UTF-8-Decodierung und die bestehende Zeichenlängenbegrenzung weiterhin kontrolliert behandelt werden müssen.

### 2.2 Normalizer und Event-Identität

`parse_line()` erzeugt für jedes Parsergebnis – einschließlich `unknown` – eine neue UUIDv4. Das erfüllt den aktuellen Event-Vertrag. Es ist aber keine stabile Identität einer Quelldatei-Zeile.

Folgerung: Die dauerhafte Wiedererkennung einer bereits verarbeiteten Zeile darf nicht von der beim Parsen neu erzeugten Event-ID abhängen. Die Quell-Identität muss separat erfasst werden; die UUIDv4 bleibt die kanonische Event-ID des einmal gespeicherten Events.

Der RFC3164-Zeitstempel wird derzeit mit einer UTC-/Jahresheuristik in einen ISO-Zeitstempel umgewandelt. Das Quellformat liefert weder Jahr noch Zeitzone vollständig. Event-Time ist daher nicht gleichbedeutend mit einem präzisen Ingest-Zeitpunkt.

### 2.3 Event- und Finding-Verträge

Der Event-Vertrag ist bewusst auf acht Felder begrenzt:

`id`, `timestamp`, `source`, `host`, `action`, `raw`, `user`, `src_ip`.

Die kanonischen Actions sind `login_success`, `login_failed`, `sudo_command`, `user_added` und `unknown`.

Das Finding-Schema enthält nur:

`rule_id`, `detected_at`, `severity`, `description`, `event_count`.

Es enthält keine Event-IDs, keinen Host, keinen Gruppierungsschlüssel und keine stabile Vorkommens-ID. Die Contracts-Dokumentation ist Version 1.1. Diese Bestandsaufnahme empfiehlt keine spontane Erweiterung des öffentlichen Event- oder Finding-Schemas.

### 2.4 SQLite-Storage

Das bestehende Schema enthält:

- `events`: Event-ID als Primary Key und die acht kanonischen Event-Felder,
- `findings`: autoincrementale Datenbank-ID plus fünf kanonische Finding-Felder.

`insert_event()` und `insert_finding()` führen jeweils eine eigene Transaktion aus. `init_db()` erstellt Tabellen mit `CREATE TABLE IF NOT EXISTS`; eine explizite Schema-Version bzw. Migrationshistorie ist noch nicht vorhanden.

Es gibt derzeit keine Tabellen für:

- Quell-Dateien und Cursor,
- verarbeitete Quellpositionen oder Rohzeilen-Fingerprints,
- persistente Detektor-/Korrelationsläufe,
- Finding-Idempotenzschlüssel,
- Event-Evidenz-Zuordnungen zu Findings.

WAL und Busy-Timeout lösen keine atomare Kopplung von Event-Inserts und Cursor-Fortschritt.

### 2.5 Detection Engine

`evaluate(events, rules)` ist eine zustandslose Batch-Auswertung. Sie validiert Events, ignoriert doppelte Event-IDs innerhalb desselben Aufrufs, ordnet Events nach Event-Zeit und fasst passende gleitende Fenster pro Regelgruppe zusammen.

Die Deduplizierung endet beim Funktionsaufruf. Ein erneuter Aufruf kann dieselben Events erneut melden. `detected_at` wird bei jeder Finding-Erzeugung auf die aktuelle UTC-Zeit gesetzt und ist somit kein stabiler Idempotenzschlüssel.

Die Gruppierung erfolgt anhand des in der Regel konfigurierten `group_by`-Felds. Die Engine ergänzt `host` nicht automatisch als Gruppierungsdimension. Neue Phase-9-Korrelationslogik muss daher die Host-Grenze ausdrücklich behandeln und darf nicht stillschweigend Benutzernamen oder IP-Adressen über mehrere Hosts zusammenwerfen.

## 3. Fachliche Semantik, die Phase 9 bewahren muss

### 3.1 Bedeutung von `user`

Das Feld hat je nach Action unterschiedliche Semantik:

- `sudo_command`: Benutzer, der sudo ausführt.
- `user_added`: neu angelegtes Zielkonto.

Ein `user_added`-Event identifiziert im aktuellen Vertrag nicht den Benutzer, der die Kontoanlage ausgelöst hat. Es darf deshalb nicht als Nachweis interpretiert werden, dass derselbe Benutzer zuvor den korrelierten sudo-Befehl ausgeführt hat.

### 3.2 Host, Quell-IP und fehlende Session-ID

- Host ist standardmäßig Teil des Korrelationskontexts.
- Eine Quell-IP kann durch NAT, VPN oder Proxy von mehreren Personen/Systemen geteilt werden.
- Ein Benutzername ist nicht notwendigerweise hostübergreifend eindeutig.
- Fehlende oder leere optionale Felder dürfen nicht zu einer gemeinsamen Null-Gruppe werden.
- Es gibt keine Session-ID und keine belastbare Kausalitätsinformation im bestehenden Event-Vertrag.

Eine zeitliche Folge darf als beobachtete Korrelation beschrieben werden, nicht als bewiesene gemeinsame Sitzung oder Angriffsabsicht.

### 3.3 Event-Time und Ingest-Time

Das Event-Feld `timestamp` beschreibt die geparste Quellzeit. Es gibt kein öffentliches `observed_at`-Feld. Ein robustes Late-Event-Verhalten benötigt deshalb getrennte technische Metadaten für den tatsächlichen Einlesezeitpunkt bzw. den Cursor-Fortschritt, ohne den Event-Contract unkoordiniert zu erweitern.

Events müssen in der Korrelation nach UTC-Event-Time ausgewertet werden. Bei identischen Zeitstempeln braucht die Implementierung einen deterministischen Tie-Breaker (z. B. stabile Quellposition oder Event-ID), ohne daraus eine fachliche Reihenfolge abzuleiten.

## 4. Vorläufige Integrationsleitplanken

Diese Punkte sind Empfehlungen für die gemeinsame Spezifikation, keine bereits beschlossenen Implementierungsdetails.

### 4.1 Quellidentität getrennt von Event-ID halten

Eine verarbeitete Logzeile sollte durch eine stabile Quellposition identifizierbar sein, zum Beispiel über:

- konfigurierte Quell-ID,
- Datei-Generation,
- Start- und End-Byte-Offset.

Ein Hash der Rohbytes kann Integritätsprüfung und Debugging unterstützen. Er sollte nicht allein als globale Deduplizierungs-ID verwendet werden: Zwei identische Logzeilen an verschiedenen Positionen können zwei echte, getrennte Ereignisse darstellen.

Rotation und Copytruncate müssen eine neue Datei-Generation erkennbar machen. Ein unvollständiger letzter Datensatz darf den Cursor nicht über sein Start-Byte hinaus fortschreiben.

### 4.2 Event und Cursor gemeinsam committen

Für jede vollständig abgegrenzte Quellzeile muss ein atomarer Datenbankablauf möglich sein:

1. Quellposition und vollständige Zeile lesen.
2. Prüfen, ob diese Quellposition bereits persistiert ist.
3. Event einmal normalisieren und validieren.
4. Quellposition, kanonisches Event und neuen Cursor in derselben SQLite-Transaktion persistieren.
5. Erst nach Commit gilt die Position als verarbeitet.

Bei Abbruch vor dem Commit muss ein Replay sicher sein. Eine bereits persistierte Quellposition muss beim Replay auf das bereits gespeicherte Event verweisen und darf kein neues Event mit neuer UUIDv4 erzeugen.

### 4.3 Finding-Idempotenz in zwei Ebenen definieren

Die Spezifikation muss mindestens zwei verschiedene Probleme unterscheiden:

1. **Exakter Replay:** Derselbe Detektorinput mit derselben Evidenz darf nicht wiederholt einen identischen Finding-Datensatz anlegen.
2. **Überlappende oder wachsende Korrelation:** Ein später eintreffendes Event kann eine bereits gemeldete Sequenz erweitern. Dafür braucht es eine explizite Vorkommens-/Incident- und Aktualisierungssemantik. Ein Hash der aktuellen Event-Menge allein verhindert diese Art von Alarmwiederholung nicht automatisch.

Da der aktuelle Finding-Contract keine Evidenzfelder enthält, kann eine separate Storage-Zuordnung (Finding-Identität und Finding-Event-Beziehungen) die Nachvollziehbarkeit ermöglichen, ohne den öffentlichen Finding-Vertrag sofort zu ändern. Die genaue Tabellen- und Update-Strategie muss DS-A mit DS-B abstimmen.

### 4.4 Migrationsstrategie

Vor der ersten Schema-Erweiterung sollte ein expliziter Schema-Versionierungsmechanismus festgelegt werden, z. B. über `PRAGMA user_version` und additive, transaktionale Migrationen. Die Migration muss mit einer bestehenden Datenbank aus dem aktuellen Schema getestet werden; ein frisches Datenbankfile allein reicht als Test nicht aus.

Bestehende Events und Findings dürfen bei einer Migration weder gelöscht noch stillschweigend umgedeutet werden.

## 5. Empfohlene Implementierungsreihenfolge

1. **Persistente Quellaufnahme:** Datei-Generation, Byte-Cursor, vollständige Zeilen, Rotation/Copytruncate und atomare Speicherung testen.
2. **Stabile Event-Wiederverwendung:** Replay derselben Quellposition liefert dieselbe gespeicherte Event-ID; gleiche Rohtexte an anderen Positionen bleiben getrennte Einträge.
3. **Finding-Evidenz und Idempotenz:** Exakten Replay von Finding-Erzeugung trennen; Aktualisierung einer durch Late Events erweiterten Korrelation ausdrücklich definieren.
4. **Korrelationsmodul:** Erst auf der stabilen, persistierten Eventbasis aufbauen; bestehende YAML-Engine zunächst nicht unnötig umbauen.
5. **Orchestrierung:** Einen expliziten, einzeln laufenden Worker/Scheduler samt Fehler- und Retry-Verhalten definieren. Keine implizite Dauerverarbeitung durch Dashboard-Aufrufe.

## 6. Mindest-Abnahmetests für die gemeinsame Phase-9-Spezifikation

### Collector / Cursor / Storage

- Erstverarbeitung einer vollständigen Zeile.
- Neustart unmittelbar vor und unmittelbar nach dem Commit.
- Replay einer bereits committeten Quellposition.
- Zwei identische Rohzeilen an unterschiedlichen Byte-Offsets.
- Unvollständige letzte Zeile, die später vervollständigt wird.
- Rotation auf neue Datei-Inode/Generation.
- Copytruncate bei gleichbleibendem Pfad.
- Überlange Zeile mit begrenztem Speicherverbrauch und korrekt fortgesetztem Byte-Cursor.
- Datenbank-Lock/Commit-Fehler ohne Cursor-Vorlauf.
- Migration einer bestehenden Datenbank mit vorhandenen Events und Findings.

### Korrelation / Zeitverhalten

- Gleiche Benutzernamen auf unterschiedlichen Hosts bleiben getrennt.
- Gleiche Quell-IP auf mehreren Hosts wird nicht automatisch als dieselbe Person interpretiert.
- Fehlende `user`-/`src_ip`-Werte bilden keine Null-Gruppe.
- Identische Zeitstempel haben deterministisches, aber nicht kausal interpretiertes Ordering.
- Verspätete Events führen zu einer dokumentierten Re-Evaluation der betroffenen Zeitbereiche.
- Exakter Replay erzeugt keine erneute identische Finding-Instanz.
- Erweiterte Evidenz einer bereits offenen Korrelation folgt einer ausdrücklich festgelegten Update-/Incident-Strategie.
- Legitime Wartungs-/Administrationsaktivität wird als mögliche Mehrdeutigkeit dokumentiert.

## 7. Offene Entscheidungen für die gemeinsame Spezifikation

Diese Punkte sollen anhand der DS-A-/DS-B-Entwürfe und der GRK-Reviews entschieden werden:

- Unterstützte Quelltypen und Scope der ersten Cursor-Implementierung.
- Dateigenerationserkennung einschließlich Rotation und Copytruncate.
- Umgang mit ungültigen UTF-8-Bytes und Zeilen ohne abschließenden Zeilenumbruch.
- Batchgröße und Transaktionsgrenzen.
- Late-Event-Grace-Period bzw. Watermark-Strategie.
- Exakte Finding-Identität gegenüber einer fortlaufend aktualisierten Incident-Identität.
- Aufbewahrung und Bereinigung von Rohquell-Metadaten und Evidenz-Verknüpfungen.
- Retry-/Single-Writer- und Worker-Lifecycle-Strategie.

## 8. Nicht-Ziele

- Keine Änderung am Event- oder Finding-Vertrag ohne eigenen Review und Migration.
- Keine automatische Behauptung gemeinsamer SSH-Sessions oder Kausalität.
- Keine hostübergreifende Identitätsauflösung allein anhand von Benutzername oder IP-Adresse.
- Keine Prozess-, Netzwerk-, Datei- oder sonstige Endpoint-Telemetrie vor deren eigener Collector-Phase.
- Kein Remote-Dashboard und keine automatische Reaktion auf erkannte Findings.

---

**Arbeitsstatus:** Bestandsaufnahme abgeschlossen. Die Phase-9-Spezifikation und Implementierungsfreigabe bleiben offen, bis DS-A/DS-B ihre Entwürfe geliefert und GRK-A/GRK-B diese geprüft haben.
