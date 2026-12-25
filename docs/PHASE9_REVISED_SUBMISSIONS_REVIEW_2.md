# Phase 9 – Review der dritten DS-A-/DS-B-Nachbesserung

**Zuordnung:** erste neue Datei = DS-B; zweite neue Datei = DS-A.  
**Codebasis:** main bei 68fc3a040213bf54c4d27045c0e895eda356a349.  
**Review-Art:** Designreview der eingereichten Texte. Beide Autoren erklären, dass sie keinen Repository-Zugriff hatten.

## Gesamturteil

Die dritte Runde schließt fast alle vorherigen Auflagen. Die gemeinsame FindingCandidate-Struktur, Occurrence-/Evidence-Trennung, Trigger-ID, Start-/Endoffsets, finding_events, Generation-FKs, Cursor-Audit und konkrete Recovery-Abläufe sind nun weitgehend beschrieben.

Es bleiben jedoch vier Implementierungsblocker bzw. technische Korrekturen:

1. DS-A enthält eine fehlerhafte CHECK-Constraint für final_byte_offset: Der SQL-Ausdruck erlaubt final_byte_offset bei einer aktiven Generation, obwohl der Test das Gegenteil erwartet.
2. DS-A verschiebt bei einer überlangen unvollständigen EOF-Zeile den Cursor nur um MAX_LOG_LINE_LENGTH Bytes. Damit kann der nächste Lauf mitten in derselben logischen Zeile starten und den Rest als separates Event interpretieren.
3. DS-B behauptet O(n log n), obwohl sein Pseudocode für jedes Trigger-Event erneut das gesamte Lookback-Slice filtert. Im Worst Case bleibt die Arbeit quadratisch bzw. proportional zur gesamten ausgegebenen Evidenzmenge.
4. DS-A und DS-B müssen die Transaktionsgrenze zwischen Ingestion und Korrelation angleichen. Der gemeinsame Entwurf verlangt zwei idempotente Stufen; DS-As letzter Ablauf platziert FindingCandidates wieder in die Ingestion-Transaktion.

Ein zusätzlicher Idempotenzpunkt: Ein 16-stelliger Hex-Auszug des SHA-256 liefert nur 64 Bit für occurrence_key. Für eine dauerhafte persistente Eindeutigkeit sollte der vollständige Digest oder mindestens 128 Bit verwendet werden.

**Einzelurteile:**
- DS-A: freigabefähig mit Auflagen für die weitere Spezifikation.
- DS-B: freigabefähig mit Auflagen für die weitere Spezifikation.
- Gesamtphase: noch nicht bereit für das abschließende GRK-Review und weiterhin nicht zur Implementierung freigegeben.

## 1. DS-A – erfüllte Auflagen

Die neue Einreichung ergänzt:
- log_generations mit zusammengesetztem Primärschlüssel source_id/generation_id;
- log_cursors mit zusammengesetztem Foreign Key;
- event_sources mit start_offset/end_offset und Generation-FK;
- finding_events als dauerhafte Evidenz-Zuordnung;
- cursor_audit für Rotation, Truncation, Konflikte und Worker-Zustände;
- source_locks mit Lease-Erwerb, Erneuerung und Freigabe;
- Fehlerstatus in einer eigenen Transaktion nach dem Rollback;
- gezielte Duplicate-Prüfung statt pauschalem INSERT OR IGNORE;
- aktualisierte Finding-Evidenz bei gleichbleibender occurrence_key;
- Foreign-Key-Aktivierung pro Verbindung und Migration mit user_version.

## 2. DS-A – verbleibende Befunde

### A1 – CHECK-Constraint widerspricht der behaupteten Invariante (P1)

Vorgeschlagen:

    CHECK (closed_at IS NULL OR final_byte_offset IS NOT NULL)

Dieser Ausdruck verbietet keinen final_byte_offset, wenn closed_at NULL ist: Der linke Teil ist bereits TRUE. Der beigefügte Test, der für closed_at IS NULL AND final_byte_offset NOT NULL einen Fehler erwartet, würde mit dieser Constraint nicht wie behauptet fehlschlagen.

Korrekte Invariante:

    CHECK (
      (closed_at IS NULL AND final_byte_offset IS NULL)
      OR
      (closed_at IS NOT NULL AND final_byte_offset IS NOT NULL)
    )

Alternativ getrennte CHECK-Constraints. Der Test muss beide ungültigen Kombinationen prüfen.

### A2 – Überlange unvollständige EOF-Zeile kann in Folgezeilen zerlegt werden (P1)

DS-A schlägt vor: Wenn eine Zeile am EOF noch keinen Newline besitzt und länger als MAX_LOG_LINE_LENGTH ist, wird der Cursor auf start_offset + MAX_LOG_LINE_LENGTH gesetzt und der Rest verworfen.

Das ist nicht sicher. Wenn die Datei später erweitert und der Newline angehängt wird, beginnt der nächste Lesevorgang mitten in der ursprünglichen Zeile. Der Suffix kann dann als neue eigenständige Logzeile normalisiert werden. Das verletzt die Zeilen- und Byteoffset-Semantik.

Korrektur:
- Persistiere einen Zustand, dass der Collector eine überlange Zeile ab start_offset verwirft und sich bis zum nächsten LF im Discard-Modus befindet.
- Bei EOF ohne LF bleibt dieser Discard-Zustand über Neustarts erhalten.
- Erst nach Erreichen des Newline darf der Cursor hinter die vollständige Zeile gesetzt und der Audit-Eintrag abgeschlossen werden.
- Speicherverbrauch bleibt begrenzt; der Rest wird chunkweise verworfen.
- Alternativ blockiert der Cursor bis zum Zeilenabschluss, aber er darf nicht mitten in der Zeile neu beginnen.

Der Test muss die überlange EOF-Zeile in zwei getrennten Läufen schreiben: zuerst ohne Newline, danach mit angehängtem Suffix und Newline. Es darf kein Event aus dem Suffix entstehen.

### A3 – Ingestion- und Correlation-Transaktionen widersprechen der gemeinsamen Spezifikation (P1)

Der gemeinsame Phase-9-Entwurf definiert:
1. Ingestion-Transaktion: Events + event_sources + Cursor.
2. Danach Korrelationslauf auf persistierten Events.
3. Separate Finding-Transaktion: Finding + occurrence_key/evidence_fingerprint + finding_events.

DS-A Abschnitt D platziert FindingCandidate Insert/Update/No-op innerhalb derselben Batch-Transaktion wie die Events und Cursor. Das ist eine abweichende Transaktionsgrenze und benötigt eine klare Architekturentscheidung.

Empfehlung für MVP: Zwei getrennte Transaktionen gemäß gemeinsamer Spezifikation. Dadurch blockiert ein Correlator-Lauf nicht die Quellaufnahme; ein Crash zwischen beiden Stufen wird durch erneute Korrelation und Finding-Idempotenz behandelt.

DS-A soll Ablauf D korrigieren oder eine begründete Alternative mit vollständigem Crash-/Recovery-Beweis vorlegen. Beide Stufen dürfen nicht je nach Textstelle unterschiedlich definiert sein.

### A4 – Lease-Erneuerung nach Ablauf muss verhindert werden (P2)

Vorgeschlagene Lease-Erneuerung prüft nur source_id und worker_id. Ein Worker könnte seine Lease nach Ablauf erneuern, sofern sie noch nicht durch einen anderen Worker übernommen wurde.

Korrektur:

    UPDATE source_locks
    SET lease_expires_at = :new_expiry
    WHERE source_id = :sid
      AND worker_id = :wid
      AND lease_expires_at >= :now;

Bei rowcount 0 muss der Worker den Lease-Verlust behandeln und darf keinen Cursor-Commit mehr ausführen. Die genaue Gleichheitssemantik am Ablaufzeitpunkt ist zu definieren.

### A5 – Lock-Timeout führt zu persistiertem error ohne Recovery-Policy (P2)

Der Text sagt, dass erschöpfte DB-Lock-Retries state='error' setzen, und zugleich, dass ein DB-Lock-Timeout retrybar und nicht mit einem Integritätskonflikt gleichzusetzen ist.

Ein dauerhaftes error kann die Quelle blockieren, bis ein manueller Reset erfolgt. Für einen transienten Lock-Timeout ist das zu streng.

Korrektur: Integritätskonflikte bleiben error/manueller Reset. Transiente Lock-Probleme werden in cursor_audit protokolliert, Cursor bleibt unverändert und der nächste Worker darf automatisch erneut versuchen. Falls state='error' gesetzt wird, muss ein definierter automatischer Recovery-Übergang enthalten sein.

### A6 – Rotation der alten Generation bleibt nicht vollständig operationalisiert (P2)

Der Entwurf sagt, die alte Datei werde bis EOF weiterverarbeitet, sofern sie nach Rename noch existiert; wenn sie bereits gelöscht wurde, wird Datenverlust mit Audit akzeptiert.

Das ist als Verlustgrenze vertretbar, aber über Neustarts hinweg fehlen konkrete Informationen, wie die umbenannte alte Datei wiedergefunden wird. file_path in log_generations zeigt nur den ursprünglichen Pfad.

Korrektur: Entweder ein verlässlicher Rotated-Path/File-Handle-Recovery-Mechanismus wird spezifiziert, oder der MVP akzeptiert ausdrücklich, dass nach Prozessneustart nicht mehr auffindbare rotierte Dateien verloren gehen können und dies auditierbar angezeigt wird.

## 3. DS-B – erfüllte Auflagen

Die neue Einreichung ergänzt:
- trigger_event_id in der Occurrence-Identität;
- versionierte kanonische Serialisierung;
- getrennte stabile rule_id, occurrence_key und evidence_fingerprint;
- exakte Event-Evidenzmenge für beide Fälle;
- Fall B erlaubt fehlende user-Werte;
- watermark_utc entfernt;
- Re-Evaluation-Horizon standardmäßig 3600 Sekunden, als ungemessener Startwert markiert;
- nur dauerhaft gespeicherte Events als fachliche Eingabe vorgesehen;
- Fall C aus dem MVP entfernt;
- Determinismus und Testmatrix erweitert.

## 4. DS-B – verbleibende Befunde

### B1 – Future-Trigger sind nicht ausgeschlossen (P1)

Die Horizon-Regel sagt nur, dass Trigger mit timestamp >= evaluation_time_utc - horizon erneut bewertet werden.

Es fehlt die obere Grenze. Ein Event mit Zeitstempel in der Zukunft könnte dadurch als Trigger verarbeitet werden.

Korrektur: Für die Trigger-Menge gilt:

    evaluation_time_utc - horizon <= trigger_timestamp <= evaluation_time_utc

Evidenz-Events liegen zusätzlich strikt vor dem Trigger und im jeweiligen Lookback-Fenster. Die Behandlung künftiger/quellzeitlich fehlerhafter Events muss getestet werden.

### B2 – Sliding-Window-Pseudocode ist weiterhin nicht O(n log n) insgesamt (P1)

Der Pseudocode bewegt den linken Fensterzeiger effizient, bildet dann aber für jeden Trigger:

    evidence = [e for e in group[left:right] if e.action == EVIDENCE_ACTION ...]

Das scannt und kopiert bei jedem Trigger erneut alle Events im aktuellen Fenster. Bei vielen Triggern und vielen Events je Fenster ist die Gesamtkostenmenge O(n*k) und im Worst Case O(n²), nicht O(n log n). Die 10.000-Events-pro-Gruppe-Grenze verhindert nicht, dass die Evidenzlisten sehr groß werden.

Korrektur:
- Komplexitätsaussage aufteilen in Window-Selection, Count, Evidence-Materialisierung und Persistenz.
- Für Zählung Sliding-Window-/Prefix-Count-Strukturen verwenden.
- Für exakte Evidenz ist zu berücksichtigen, dass die Summe aller ausgegebenen Evidenz-IDs selbst groß sein kann; entweder Gesamt-Evidenzlimit pro Lauf, Streaming/Batch-Persistenz oder ein anderes Evidenzspeicher-Modell definieren.
- Benchmark mit vielen Triggern innerhalb überlappender 300-/600-Sekunden-Fenster ergänzen.
- Keine O(n log n)-Gesamtgarantie behaupten, solange die Evidenzlisten pro Trigger vollständig materialisiert werden.

### B3 – Event-Provenienz kann nicht allein am Event-Objekt erkannt werden (P1)

Der Korrelator akzeptiert Iterable[Event] und sagt, er lehne wiederholt neu geparste Snapshot-Events ab. Ein Event aus parse_line() hat aber eine gültige neue UUIDv4 und ist strukturell nicht von einem bereits gespeicherten Event unterscheidbar. Der Event-Contract hat kein Provenienzfeld.

Korrektur:
- Provenienz nicht als durch Event.validate() erkennbar darstellen.
- Die Orchestrierung muss Events ausschließlich über eine Storage-Lese-API bereitstellen (z. B. iter_stored_events(...)).
- Alternativ eine interne Storage-Row-/Repository-Schnittstelle verwenden, die nicht beliebige neu geparste Event-Objekte entgegennimmt.
- Test: Orchestrierung darf den Korrelator nicht mit parse_lines()-Output füttern. Es gibt keinen verlässlichen Unit-Test, der Provenienz allein anhand des aktuellen Event-Contracts erkennen kann.

### B4 – Occurrence-Key nur mit 64 Bit gekürzt (P2)

DS-B kürzt SHA-256 auf 16 Hex-Zeichen, also 64 Bit. Das ist für langlebige, persistent eindeutige Daten unnötig knapp.

Korrektur: Vollständigen SHA-256-Digest verwenden oder mindestens 128 Bit (32 Hex-Zeichen). Bei vollem SHA-256 wird die Schlüsselbildung robuster und bleibt für SQLite problemlos speicherbar.

### B5 – Komplexitäts- und Output-Limits müssen zusammenpassen (P2)

Die 10.000-Events-pro-Gruppe-Grenze lässt im Worst Case bis zu sehr große Evidenzmengen pro Trigger zu. Mit vielen Triggern können Millionen/mehr Event-Verknüpfungen entstehen. Zusätzlich zu der Korrektur von B2 braucht es:
- maximale Kandidaten pro Lauf,
- maximale Gesamt-Evidenzverknüpfungen pro Lauf,
- kontrolliertes Abbruch-/Chunking-Verhalten,
- Benchmark und Speichergrenzen.

### B6 – Doppelte Event-IDs in Eingabe müssen festgelegt werden (P2)

Die Evidenzlisten werden sortiert und dedupliziert, aber das Verhalten bei zweimal derselben Event-ID mit widersprüchlichem Inhalt ist nicht festgelegt.

Korrektur:
- identische ID + identische kanonische Event-Felder: einmal zählen;
- identische ID + abweichende Felder: Eingabekonflikt, Lauf abbrechen oder Event isoliert quarantänisieren;
- event_count muss immer der Anzahl unterschiedlicher Evidenz-IDs entsprechen.

## 5. Gemeinsame Schnittstelle – jetzt grundsätzlich konsistent

Die beiden Einreichungen sind an diesem Punkt kompatibel:

    FindingCandidate:
        finding: Finding
        occurrence_key: str
        evidence_event_ids: tuple[str, ...]
        evidence_fingerprint: str

DS-B erzeugt die Kandidaten, DS-A persistiert sie. Der kanonische Finding-Vertrag bleibt unverändert.

Noch zu bestätigen ist, dass DS-A die vollständige occurrence_key unverändert speichert und anhand (rule_id, occurrence_key) dedupliziert; DS-B darf die dynamischen Werte nicht in rule_id kodieren.

## 6. Gezielte Abnahmetests vor GRK-Abschlussreview

Zusätzlich zu den bereits vorgelegten Testmatrizen:

1. CHECK-Constraint: aktive Generation mit final_byte_offset NOT NULL muss scheitern.
2. CHECK-Constraint: geschlossene Generation ohne final_byte_offset muss scheitern.
3. Überlange Zeile am EOF über zwei Läufe: Rest wird bis LF verworfen, kein Suffix-Event.
4. Lease-Erneuerung nach Ablauf durch ursprünglichen Worker wird abgelehnt.
5. Lock-Timeout nach ausgeschöpftem Retry kann beim nächsten Lauf ohne manuellen Reset wieder aufgenommen werden.
6. Ingestion-Commit erfolgreich, Correlation-Prozess crasht: nächster Lauf korreliert persistierte Events und schreibt ein Finding genau einmal.
7. Correlation-Update nach verspätetem Event ändert finding_events, event_count und description, aber nicht detected_at.
8. Trigger mit timestamp > evaluation_time_utc wird nicht verarbeitet.
9. Viele Trigger mit stark überlappenden Lookbacks: Benchmark misst Laufzeit, maximale Kandidaten und Gesamt-Evidenzzuordnungen.
10. Doppelte Event-ID mit widersprüchlichen Feldern führt zu einem definierten Eingabefehler.
11. Rotation, Neustart und nicht mehr auffindbare alte Generation folgen exakt der dokumentierten Verlust-/Audit-Policy.

## 7. Nächster Schritt

DS-A und DS-B sollen nur die oben genannten verbleibenden Punkte schließen. Danach wird der integrierte Spezifikationsstand erneut von Projektleitung konsolidiert.

Erst dann:
- GRK-A erhält die vollständige konkrete Spezifikationsdatei für Architekturprüfung.
- GRK-B erhält exakt denselben Commit und dieselbe Testmatrix für Adversarial Review.

Bis zu deren Freigabe bleibt Phase 9 nicht implementierungsfreigegeben.
