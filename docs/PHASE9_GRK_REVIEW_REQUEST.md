# Phase 9 – GRK-Abschlussreview-Aufträge

**Prüf-Commit:** wird nach Erstellung dieses Dokuments im Branch docs/phase9-current-state-audit verlinkt.  
**Maßgebliche Spezifikation:** docs/PHASE9_SPEC_DRAFT.md.  
**Wichtig:** Beide Reviewer müssen exakt denselben Commit prüfen. Frühere DS-A-/DS-B-Entwürfe und historische Review-Dokumente sind nicht maßgeblich, sofern sie der neuen Spezifikation widersprechen.

## Auftrag GRK-A – Architektur- und Implementierbarkeitsreview

Du bist unabhängiger Architektur-Reviewer. Prüfe die gesamte PHASE9_SPEC_DRAFT.md gegen den aktuellen main-Code und die in der Spezifikation genannte Main-SHA.

Prüfschwerpunkte:
1. Stimmen Datenmodell, Foreign Keys, Migration user_version 0→1 und timestamp_us mit dem bestehenden SQLite-Code zusammen?
2. Ist die Ingestion-Transaktion vollständig atomar (Event, event_sources, Audit, Cursor, Discard-Zustand)?
3. Ist Single-Worker plus cursor_version/Compare-and-Swap ohne persistente Lease-Tabelle korrekt und ausreichend?
4. Ist die Rotations-Recovery belastbar? Insbesondere darf ein nach rename neu angelegtes auth.log nie irrtümlich als alte Generation gelesen werden. Prüfe Candidate Discovery, Dateiidentität, Checkpoint, draining/lost und Neustart.
5. Sind Copytruncate, überlange EOF-Zeilen, CRLF/LF, ungültiges UTF-8 und Byte-Offets widerspruchsfrei spezifiziert?
6. Sind Storage-Ladebereich, Trigger-Horizon und deterministische Vollauswertung technisch umsetzbar?
7. Sind Occurrence-Upsert, Evidence-Update und Transaktionsgrenzen vollständig/idempotent?
8. Werden bestehende Event-/Finding-Contracts und Phase-0–8-Verhalten erhalten?
9. Sind Ressourcenlimits, Indizes und Sliding-Window-Komplexität realistisch?

Ergebnisformat:
- Gesamturteil: freigabefähig / freigabefähig mit Auflagen / nicht freigabefähig.
- Befunde P0/P1/P2 jeweils mit Abschnitt, präzisem Problem, minimalem Gegenbeispiel und konkreter Korrektur.
- Fehlende Muss-Tests.
- Explizite Bestätigung, ob P0/P1 vollständig geschlossen sind.
- Keine Implementierung und keine Änderung am Repository.

## Auftrag GRK-B – adversariales/False-Positive-Review

Du bist unabhängiger adversarial Reviewer. Versuche die Spezifikation mit realistischen Log-, Zeit-, Identitäts-, Replay- und Lastfällen zu brechen. Prüfe denselben Commit und dieselbe PHASE9_SPEC_DRAFT.md wie GRK-A.

Prüfschwerpunkte:
1. False Positives bei gleicher Benutzerkennung auf mehreren Hosts, NAT/Proxy, fehlenden Feldern, Host-Aliasen und case-sensitiven Usernamen.
2. Fall A: fünf Fehlschläge und späterer Erfolg, exakte 300s-Grenze, gleiche Zeitstempel, mehrere Erfolge, verspätete Evidenz, Event-Time außerhalb Horizon.
3. Fall B: legitime Wartung/Admin-Sequenz, fehlendes user, mehrere sudo-Events, mehrere Kontoanlagen, exakte 600s-Grenze und gleiche Zeitstempel.
4. Kausalitäts-/Actor-Fehlschlüsse: beschreibt ein Finding irgendwo eine Person, Session, IP-Identität, Ursache oder Kompromittierung, die nicht belegt ist?
5. Horizon-/Lookback-Ränder, Zukunfts-Events, Mikrosekunden und unterschiedliche UTC-Offsets.
6. Duplicate Event IDs: identische normalisierte Events gegen semantisch widersprüchliche Events.
7. Replay und Late Evidence: gleicher occurrence_key, geänderter evidence_fingerprint, keine zweite logische Occurrence.
8. Rotations-/Copytruncate-Race, Dateipfad-Reuse, Inode-Reuse, fehlender Rotationskandidat und Crash zwischen Commit-Stufen.
9. Ressourcen-DoS durch viele Events, viele Trigger und stark überlappende Evidenzfenster. Sind die Limits wirksam und fail-closed?
10. Welche legitimen oder adversarialen Logfolgen sind mit dem bestehenden Event-Contract nicht unterscheidbar?

Ergebnisformat:
- Gesamturteil: freigabefähig / freigabefähig mit Auflagen / nicht freigabefähig.
- Konkrete P0/P1/P2-Befunde mit Event-Sequenz bzw. Reproduktionsfall, Abschnitt und Korrektur.
- Fehlende Negativtests.
- Explizite Bestätigung, ob P0/P1 vollständig geschlossen sind.
- Keine Implementierung und keine Änderung am Repository.

## Gemeinsame Reviewer-Regel

- Prüft denselben Commit; Commit-SHA in der Antwort nennen.
- Nicht nur zusammenfassen: Gegenbeispiele und Tests liefern.
- Unklare Spezifikationsformulierungen als Befund melden statt stillschweigend eigene Annahmen einzusetzen.
- Keine Implementierung beginnen.


## Nachprüfung nach den ersten GRK-Befunden

Die erste GRK-Runde endete für beide Reviews mit **freigabefähig mit Auflagen**. Die Projektleitung hat die Auflagen in Abschnitt 14 der PHASE9_SPEC_DRAFT.md dokumentationsseitig nachgeschärft. Beide Reviewer prüfen nun erneut exakt denselben neuen Branch-Head; die Projektleitung übermittelt beiden die identische SHA.

### GRK-A – gezielte Nachprüfung

1. Zeitintervalle sind überall rechts-exklusiv [start,end): Trigger-Horizon, Storage-Ladebereich und Fall-Lookbacks. Prüfe Start-/Endgrenzen und Konsistenz mit der bestehenden Detector-Engine.
2. Same-Timestamp-Batches haben keine gegenseitige Evidenz; event_id ASC ist nur deterministische Iterationsreihenfolge.
3. Ingestion-Batch, Quellzuordnung, Audit, Cursor und Discard-Zustand liegen in einer SQLite-Transaktion. Prüfe Crash vor Cursor-CAS und verlorene Commit-Bestätigung.
4. Default-Rotationskandidaten sind konkret festgelegt und der aktive Pfad wird nie als alte Generation verwendet.
5. max_events wird global, vollständig und in derselben Read-Snapshot-Sicht geprüft; kein stilles Abschneiden des erweiterten Lookback-Bereichs.
6. Evidence-Links, Fingerprint, Zähler und Finding werden bei Late-Event-Updates in einer Transaktion ersetzt.
7. Bestehende String-Timestamp-Abfragen und Indizes bleiben erhalten.
8. Orchestrierung, gemeinsame Evaluation-Time über mehrere Quellen und Retention-Verhalten sind explizit festgelegt.

### GRK-B – gezielte adversariale Nachprüfung

1. Simuliere den Crash nach Event-Insert und vor Cursor-CAS sowie einen erfolgreichen Commit mit verlorener Bestätigung. Es darf kein partiell sichtbarer Batch und keine doppelte logische Quellposition entstehen.
2. Prüfe Rename/Rotation mit neuer Datei unter altem Pfad, Default-Kandidaten, fehlendem Kandidaten und Checkpoint-Mismatch.
3. Prüfe den Copytruncate-Grenzfall mit identischer Größe und Checkpoint als dokumentierte Nicht-Erkennung.
4. Prüfe einen Trigger am unteren Horizon-Rand, dessen ältere Lookback-Evidenz nur bei vollständigem Laden sichtbar ist, bei Überschreitung von max_events.
5. Injiziere einen Fehler nach dem Löschen alter finding_events-Links; der vollständige alte Zustand muss nach Rollback bestehen bleiben.
6. Prüfe gleiche Zeitstempel, rechte Exklusivität, Zukunfts-Events und Mikrosekunden.
7. Prüfe Wartungssequenzen in Fall B als bewusstes Low-Severity-False-Positive und die Grenzen von User-/Host-/NAT-Gruppierung.
8. Prüfe den Performance-Benchmark gegen naive O(n × Kandidaten)-Materialisierung.

Keine Implementierung, keine Commits und keine Änderungen an main. Ergebnis mit konkreten P0/P1/P2-Befunden und Testnachweisen.
