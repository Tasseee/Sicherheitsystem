# Phase 9 – Konsolidierung der unabhängigen GRK-Prüfungen

**Geprüfter Commit:** 9ad1aa5a7ae36772fc359355e63bcdc9db8ba856  
**Branch:** docs/phase9-current-state-audit  
**Prüfungen:** GRK-A (Architekturreview) und GRK-B (adversariales Review)  
**Gesamturteil beider Reviewer:** **freigabefähig mit Auflagen**

## 1. Zusammenfassung

Beide Reviewer bestätigen, dass die früheren Self-Review-Punkte A1–A4 und B1–B5 weitgehend adressiert sind. Die Spezifikation ist tragfähig, aber noch nicht implementierungsreif. Die offenen Befunde konzentrieren sich auf vier Sicherheitsverträge:

1. durchgängige Zeitfenstersemantik und Same-Timestamp-Verarbeitung,
2. atomare Crash-Recovery bei Ingestion und Finding-Evidenz-Updates,
3. vollständige fail-closed Storage-Lesegrenzen einschließlich des älteren Lookbacks,
4. präzise Abnahmetests und Betriebsgrenzen.

## 2. GRK-A – Befunde und Entscheidungen

| Befund | Schwere | Entscheidung für die Spezifikation |
|---|---|---|
| P1-01: inklusive Korrelation vs. bestehende halb offene Fenster | hoch | Alle Korrelation- und Storage-Intervalle rechts-exklusiv als [start,end); unterer Rand inklusiv. |
| P1-02: Same-Timestamp-Sekundärsortierung fehlt | mittel | Batch ist fachlich eine Menge: kein Event sieht ein anderes desselben Zeitstempels. event_id ASC dient ausschließlich reproduzierbarer Iteration. |
| P1-03: Crash nach Ingestion vor Korrelation | hoch | Korrelation ausdrücklich at-least-once; deterministische Re-Evaluation plus Occurrence-Idempotenz; Crash-/Retry-Test. |
| P2-01: max_events unklar | mittel | Global pro Korrelationslauf über alle Hosts/Quellen; Zählung und SELECT in derselben Read-Snapshot-Sicht; Überschreitung gibt CapacityError, keine Trunkierung. |
| P2-02: bestehende Timestamp-Indizes/API | niedrig–mittel | Bestehendes String-Feld timestamp, Abfragen und Indizes bleiben erhalten; neue Korrelation nutzt timestamp_us. |
| P2-03: legitime Wartungssequenz in Fall B | niedrig | Erwartetes Low-Severity-Finding als positiver Abnahmetest; kein Actor-/Kausalitätsclaim. |

Zusätzlich wurden folgende zuvor nur implizite Entscheidungen geschlossen: ein gemeinsamer Korrelationslauf nach erfolgreichen Ingestion-Batches aller konfigurierten Quellen, eine gemeinsame Evaluation-Time, keine automatische Retention im MVP und ein expliziter Test für Zukunftszeitstempel.

## 3. GRK-B – Befunde und Entscheidungen

| Befund | Schwere | Entscheidung für die Spezifikation |
|---|---:|---|
| P0-1: möglicher Crash zwischen Event-Insert und Cursor-Commit | möglich | Ingestion schreibt Event, Quellzuordnung, Audit, Cursor und Discard in genau einer SQLite-Transaktion. Prozessabbruch vor Commit bedeutet vollständigen Rollback; verlorene Commit-Bestätigung wird über den DB-Cursor und Replay derselben Quellposition behandelt. Fault-Injection-Test. |
| P1-1: Rotations-Candidate-Discovery unvollständig | möglich | Default sind unkomprimierte Geschwister .1 bis .10; andere Rotationsschemata explizit konfigurieren. Aktiver Pfad nie als alter Candidate; Identität plus Checkpoint zwingend. |
| P1-2: Copytruncate kann bei identischer Größe/Checkpoint unentdeckbar sein | bestätigte Grenze | Nicht als lösbares Versprechen behandeln. Negativtest und sichtbare Betriebsdokumentation; keine vollständige Verlustfreiheitsbehauptung. |
| P1-3: max_events kann älteste Evidenz abschneiden | möglich | Vollständige Count-Prüfung im selben Read-Snapshot; bei Überschreitung fail-closed vor Korrelation. Keine neueste-zuerst-Trunkierung. |
| P1-4: Host/User/NAT-Grenzen | kein Spec-Bug reproduzierbar | Fall A bleibt strikt host+user; src_ip ist kein Gruppierungsschlüssel. Fall B bleibt host-basiert, Low-Severity-False-Positive bei legitimer Administration ist bewusst akzeptiert. |
| P1-5: Evidenz-Ersetzung kann teilweise sichtbar werden | möglich | DELETE alter Links, INSERT neuer Links und UPDATE von Finding-Zähler/Fingerprint in derselben Correlation-Transaktion; Fault-Injection-Rollback-Test. |
| P2-1: Same-Timestamp-Batches | bestätigt korrekt | Beibehalten, mit deterministischer interner Reihenfolge ohne gegenseitige Evidenz. |
| P2-2: Performancebehauptung | möglich | Benchmark als Muss-Kriterium; tatsächliche Materialisierung darf nicht die gesamte Eventgruppe je Trigger erneut scannen. |
| P2-3: fehlende optionale Felder | bestätigt korrekt | Bestehende Regeln beibehalten; fehlende Werte bilden keine Null-Gruppe; Fall B benötigt keinen User. |

## 4. Verbindliche Nachschärfungen

Die neue Spezifikation muss mindestens diese Punkte enthalten:

- [x] Einheitliche rechts-exklusive Zeitfenstersemantik [start,end).
- [x] Keine gegenseitige Evidenz innerhalb gleicher Zeitstempel-Batches; stabiler technischer Tie-Breaker.
- [x] At-least-once-Korrelation und deterministische Re-Evaluation.
- [x] Atomare Ingestion inklusive Cursor, Audit und Discard; Replay- und Crash-Fault-Injection.
- [x] Sichere, begrenzte Default-Rotationskandidaten und sichtbarer generation_lost-Status.
- [x] Dokumentierter Copytruncate-Negativfall.
- [x] Fail-closed max_events über vollständigen Bereich einschließlich Lookback, global pro Run.
- [x] Atomare Late-Evidence-Ersetzung mit Rollback-Test.
- [x] Erhalt bestehender Timestamp-API und Indizes.
- [x] Tests für Wartungssequenz, Zukunftszeitstempel, Multi-Source und Retention-Grenzen.

## 5. Muss-Tests aus beiden Reviews

1. Fault-Injection nach Event-Insert vor Cursor-CAS; nach Neustart nur vollständiger alter oder vollständiger neuer DB-Zustand.
2. Commit erfolgreich, Aufruferbestätigung verloren; DB-Cursor verhindert Replay-Duplikat.
3. Rename auth.log → auth.log.1, neue auth.log, Neustart; alte Datei nur bei Identitäts- und Checkpoint-Match.
4. Fehlender Rotationskandidat oder Checkpoint-Mismatch erzeugt generation_lost, niemals Öffnen der aktiven Datei als alte Generation.
5. Copytruncate mit identischem Checkpoint als expliziter, nicht zuverlässig erkennbarer Grenzfall.
6. Trigger am unteren Horizon-Rand plus Evidenz aus dem zusätzlichen 600-Sekunden-Lookback; bei max_events+1 CapacityError statt stiller Trunkierung.
7. Event exakt am Horizon-Start gehört dazu; Event exakt am rechten Ende nicht; Fall-A-/Fall-B-Lookback-Grenzen ebenso.
8. Same-Timestamp: fünf Failures plus ein Success mit identischem Timestamp ergibt kein Fall-A-Finding.
9. Fehler nach DELETE alter Evidence-Links; nach Rollback müssen alter Fingerprint, Zähler und Links vollständig erhalten sein.
10. Duplicate-ID-Widerspruch, Zukunfts-Events, leere/whitespace-only Pflichtfelder und paralleler CAS-Verlust.
11. Migration leere/befüllte DB: Event-/Finding-Bestand, String-Timestamp-Abfragen und alte Indizes erhalten; timestamp_us und Foreign Keys korrekt.
12. Fall-B-Wartungssequenz erzeugt erwartungsgemäß höchstens Severity low, ohne Actor-/Kausalitätsbehauptung.
13. Performance-Benchmark mit vielen Triggern und stark überlappenden Fenstern.

## 6. Entscheidung und nächster Gate

**Aktueller Status:** noch nicht implementierungsfreigegeben. Die GRK-B-Befunde P0-1, P1-3 und P1-5 werden nicht als ungelöste Codefehler behauptet, sondern durch explizite Transaktionsverträge und verbindliche Fault-Injection-Tests abgesichert. P1-2 bleibt eine dokumentierte technische Grenze.

Die dokumentarischen Nachschärfungen müssen von GRK-A und GRK-B erneut am selben neuen Commit geprüft werden. Erst wenn beide bestätigen, dass keine offenen P0/P1-Befunde verbleiben, entscheidet die Projektleitung über die Implementierungsfreigabe. Es wurden bei der ersten Review-Runde keine Produktivmodule oder Tests geändert und main blieb unverändert.
