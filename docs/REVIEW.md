# Mini-SOC – Integrations- und Code-Review

## Abnahmestand

Geprüfter Repository-Stand: Commit `89c8edbe838f4f4681afe59bb6959643709e4f45` auf `main`  
Letzte Detector-Härtung: Commit `89c8edbe838f4f4681afe59bb6959643709e4f45`

**Automatisierte Abdeckung:** 80 pytest-Fälle, GitHub-Actions-Matrix für Python 3.11, 3.12 und 3.13. Die CI führt zusätzlich `compileall` und Streamlit-AppTest für alle sechs Dashboard-Seiten aus. Der Detector-Fix und alle zugehörigen Prüfungen sind auf allen drei Python-Versionen erfolgreich.

Workflow: https://github.com/Tasseee/Sicherheitsystem/actions/runs/51784483018

## Collector – `src/collector/auth_log.py`

### Behoben
- Liest die letzten N Zeilen mit `deque(maxlen=n)`.
- Einzelne physische Zeilen werden in begrenzten Chunks eingelesen.
- Zeilen oberhalb von 65.536 Unicode-Zeichen werden markiert gekürzt; der Rest wird verworfen und die folgende Zeile weitergelesen.
- Fehlende Dateien liefern eine leere Liste mit Warnung; UTF-8-Fehler werden ersetzt.

### Offen
- Nur Snapshot, kein kontinuierliches Tailen.
- Keine persistente Offset-Verwaltung, Dateiidentitätsprüfung, Rotationserkennung oder Replay-Semantik.
- `PermissionError` und andere I/O-Fehler werden nicht als eigener Collector-Status modelliert.
- Keine Metrik für gekürzte oder verworfene Zeilen.

## Normalizer – `src/normalizer/`

### Behoben
- Zentrale Event-/Finding-Dataclasses und geschlossene Action-/Severity-Werte.
- SSH-, sudo- und useradd-Grundparser mit vollständigem Zeilen-Match.
- Ungültige RFC3164-Kalender-/Uhrzeitwerte werden als `unknown` eingeordnet statt den Parser abzubrechen.
- SSH-IP und Port werden geprüft; Host-/User-Identitäten mit Kontroll-/Formatzeichen oder überschrittener Feldlänge werden nicht als gültige Identität klassifiziert.
- Eingaben und Rohlogs sind auf 65.536 Zeichen begrenzt.

### Offen
- RFC3164 enthält weder Jahr noch Zeitzone. Die Zuordnung zum Jahr und die Annahme UTC bleiben Heuristiken.
- Nicht erkannte Syslog-Formate werden zu `unknown`; Parsingfehler und fachlich unbekannte Actions haben noch keinen getrennten Status.
- Der sudo-Befehl wird im aktuellen Event-Contract nicht als eigenes normalisiertes Feld gespeichert.

## Storage – `src/storage/`

### Stärken
- SQLite mit WAL und Busy-Timeout.
- SQL-Parameter werden gebunden, Verbindungen pro Aufruf geschlossen.
- Events und Findings werden vor dem Speichern validiert.
- Recent-Abfragen und Limits sind begrenzt.

### Offen
- SQLite hat weiterhin nur einen aktiven Writer. Busy-Timeout ist kein Retry-/Queue-Modell.
- Kein persistent festgelegtes Single-Writer-Konzept.
- Aufbewahrung, Bereinigung und Backup-/Restore-Verifikation fehlen.
- Der Storage-Zugriff benötigt initialisierte Tabellen.

## Detectors – `src/detectors/`

### Behoben
- Zehn erweiterbare YAML-Regeln; Regel-IDs müssen eindeutig sein, sind nicht mehr hart codiert.
- Schema-, Schwellen-, Zeitfenster-, Severity-, Match- und Suppression-Felder werden validiert.
- Sliding Windows, `distinct_by` und `min_distinct` werden unterstützt.
- Fehlende Distinct-Werte zählen nicht zum Event-Schwellwert.
- Events werden vor Auswertung gegen den kanonischen Contract validiert; ungültige Einträge werden übersprungen.
- Dieselbe Event-ID wird pro `evaluate`-Aufruf höchstens einmal gezählt.
- Unabhängige Password-Spray- und Distributed-Muster unterdrücken einander nicht pauschal.
- Die inklusive Zeitfenstergrenze ist mit einem Regressionstest gesichert.

### Offen
- Idempotenz gilt nur innerhalb eines Aufrufs; erneute Verarbeitung in einem späteren Prozesslauf kann erneut Findings erzeugen.
- Kein Scheduler/Event-Worker.
- Schwellenwerte sind Startwerte und müssen im Zielnetz beobachtet werden.
- Die aktuelle Datenbasis besteht hauptsächlich aus Authentifizierungs-, sudo- und Account-Ereignissen; Prozess-/Datei-/Netzwerkregeln sind ohne zusätzliche Collector nicht verfügbar.
- Isolation Forest und zeitliche Langzeitkorrelation sind noch nicht integriert.

## Alerter – `src/alerter/telegram.py`

### Stärken
- Telegram ist optional.
- Token und Chat-ID kommen aus expliziten Parametern oder Umgebungsvariablen.
- Ohne Credentials erfolgt keine Netzwerkverbindung.
- Dynamische Inhalte werden escaped; HTTP-Aufruf hat ein Timeout.

### Offen
- Keine persistente Outbox, Retry-Queue, Rate-Limit-Verwaltung oder Zustellhistorie.
- Rückgabewert `False` unterscheidet Authentifizierungs-, Rate-Limit- und Netzwerkfehler nicht.
- Keine dauerhafte Alarm-Deduplizierung.

## Dashboard – `dashboard/app.py`

### Abgenommen
- Sechs Seiten: Übersicht, Findings/Alarme, Events/Log-Explorer, Detection-Regeln, Systemstatus und Einstellungen/Informationen.
- Read-only-Datenansicht mit Suche/Filtern und begrenzten Recent-Abfragen.
- Rohlogs sind nicht standardmäßig in Tabellen sichtbar und nur nach ausdrücklicher Auswahl einsehbar.
- Dynamische HTML-Texte werden escaped; reduzierte Bewegung wird respektiert.
- GitHub Actions startet alle sechs Seiten mit Streamlit AppTest auf Python 3.11, 3.12 und 3.13.

### Offen / Betriebsgrenze
- AppTest ist ein technischer Smoke-Test, keine visuelle Browser- oder Usability-Abnahme.
- Keine Authentifizierung und kein Rollenmodell.
- **Remote-Betrieb bleibt bis zur Einführung von Zugriffsschutz gesperrt.**
- Kein Live-Streaming oder automatische Aktualisierung; feste Recent-Limits und keine Pagination.
- Der Dashboard-Status bestätigt UI-/DB-Start, aber keinen Healthcheck der einzelnen Collector-/Detector-/Alerter-Laufzeitkomponenten.

## Gesamturteil

Die Phasen 0–7 sind als lokale Basis implementiert und automatisiert getestet. Die Detection-Engine wurde nachträglich gegen konkrete Zähl-, Gruppierungs- und Unterdrückungsfehler gehärtet. Phase 8 ist beauftragt, aber noch nicht integriert; Phase 9 ist geplant.

Das Projekt ist **noch kein vollständiger PC-Monitor und noch kein produktionsreifes Dauer-SOC**. Vor einem unbeaufsichtigten Dauerbetrieb fehlen insbesondere Collector-Tailing/Rotation, Worker/Scheduler, persistente Idempotenz, Alert-Outbox, Datenaufbewahrung und ein festgelegtes SQLite-Writer-Modell. Vor Remote-Betrieb ist Dashboard-Authentifizierung zwingend.


## Ergänzende Prüfung – partielle Suppression und fehlende Identitätsfelder

Ein GRK-B-Edge-Case-Review hat auf eine partielle Überlappung zwischen Quell-IP-Bruteforce und konto-weiten Fehlversuchen hingewiesen. Der Befund war in Teilen bereits überholt: Password-Spray und Distributed-Regel unterdrücken einander seit der vorherigen Härtung nicht mehr. Die verbleibende Suppression von `repeated_failures_same_account` durch `ssh_bruteforce`/ `distributed_ssh_failures` war jedoch weiterhin fehleranfällig.

**Korrektur:** Diese beiden Suppressoren wurden aus `repeated_failures_same_account` entfernt. Ein Test mit fünf Fehlversuchen von einer Quell-IP plus drei weiteren Fehlversuchen gegen dasselbe Konto von einer zweiten IP verlangt sowohl das SSH-Bruteforce- als auch das Konto-Finding.

Fehlende oder leere `src_ip`-/`user`-Werte werden absichtlich nicht zu einer gemeinsamen Null-Gruppe zusammengefasst. Sie verhindern damit die entsprechende IP-/Benutzer-Korrelation, bleiben aber über die Event-ID-basierte Low-Baseline einzeln sichtbar. Das ist ein Datenqualitäts-/Korrelationslimit und kein stilles vollständiges Verwerfen des Events.

Zusätzliche Regressionen decken fehlende bzw. leere Quell-IP und Benutzerkennung sowie die partielle Cluster-Überlappung ab. Der CI-Lauf für den neuen Commit ist maßgeblich für die Abnahme.


### CI-Abnahme – partieller Suppression-Fix

GitHub Actions für Commit `89c8edbe838f4f4681afe59bb6959643709e4f45` ist mit Erfolg abgeschlossen. Python 3.11, 3.12 und 3.13 haben jeweils pytest, compileall und den Smoke-Test aller sechs Dashboard-Seiten erfolgreich abgeschlossen. Die Testsuite umfasst 80 Fälle einschließlich Parameter-Varianten.
