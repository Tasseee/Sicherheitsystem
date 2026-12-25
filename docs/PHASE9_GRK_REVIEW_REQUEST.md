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
