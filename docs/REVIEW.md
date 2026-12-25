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

## Phase 8 – Isolation Forest (PR #6, technische CI-Abnahme)

**Kandidat:** Commit `a1216ec9eb2676eca30f7a0985d9e4b26ace2760`  
**Pull Request:** https://github.com/Tasseee/Sicherheitsystem/pull/6  
**Workflow:** https://github.com/Tasseee/Sicherheitsystem/actions/runs/51790693047

### Implementierter Umfang
- Eigenständiges optionales Modul `src/detectors/anomaly.py`; bestehender Event-/Finding-Contract und YAML-Regeln bleiben unverändert.
- Acht fest definierte Merkmale, UTC-Epoch-Fenster `[start, end)`, getrennt nach Host.
- Event-Validierung über den bestehenden `Event`-Contract, UUIDv4-Prüfung, kontrolliertes Überspringen ungültiger Events und Deduplizierung identischer IDs; Konflikte bei unterschiedlichem Inhalt werden abgewiesen.
- Strikt getrennte Funktionen zum Feature-Building, Baseline-Training und Scoring. Pro Host ein Modell; Scoring-Zeiträume müssen nach dem Baseline-Zeitraum liegen.
- Qualitäts-Gates: mindestens 30 Baseline-Fenster, mindestens drei variable Features; 30–99 Fenster werden als `baseline_thin` markiert.
- Isolation Forest mit 100 Estimators, `random_state=42`, konfigurierbarem `contamination` (Standard 0.05).
- Ergebnis enthält Score-Richtung/-Schwelle, Baseline-Status und Median/MAD-basierte Feature-Abweichungshinweise. Diese sind keine kausalen Feature-Importances.
- Optionale Konvertierung in das unveränderte Finding-Schema; dünne Baseline höchstens Severity `low`, sonst höchstens `medium`.

### Abhängigkeit
`scikit-learn>=1.8,<1.9` ist ergänzt. Der Versionsbereich ist gewählt, weil scikit-learn 1.8 Python 3.11–3.14 unterstützt; neuere 1.10.x-Releases unterstützen Python 3.12–3.15 und würden damit die bestehende Python-3.11-Matrix verlassen. Siehe offizielle Installations-/Versionshinweise: https://scikit-learn.org/stable/install.html.

### Verifikation
- GRK-A-Nacharbeiten: Score-Richtung/contamination-Offset in Dataclass- und Funktions-Docstring präzisiert; moderater Negativtest auf einen neuen Vektor mit ca. 2,02 robusten MAD-Abständen umgestellt; `baseline_thin`-Severity über echten `score_windows` → `to_findings`-Pfad geprüft.
- Distinct-Zähler `distinct_user_count` und `distinct_src_ip_count` explizit gegen `event_count` validiert und mit Negativtests abgesichert. Negative Unix-Epochs bleiben erlaubt und sind mit einem Test dokumentiert.
- PR-CI: **120 pytest-Fälle bestanden auf Python 3.11, 3.12 und 3.13**.
- In allen drei Matrix-Jobs zusätzlich `compileall` und Streamlit-AppTest für alle sechs Dashboard-Seiten erfolgreich.

### Noch nicht abgenommen
PR #6 ist ein Integrationskandidat und nicht mit einem produktionsreifen ML-Detector gleichzusetzen. Die Testdaten sind synthetisch; reale False-Positive-/False-Negative-Raten sind nicht gemessen. Leere Zeitfenster werden nicht bewertet. Ein ungewöhnliches Muster kann legitime Wartung sein; das Modell bestimmt keine Absicht. Die erste GRK-A-Codeprüfung ergab „freigabefähig mit Auflagen“; die genannten Test-/Dokumentations-/Validierungsauflagen wurden im aktuellen Kandidaten umgesetzt. Eine gezielte unabhängige Nachprüfung dieser Nacharbeiten und die bewusste PR-Merge-Entscheidung stehen noch aus.


---

## Aktueller Stand – Phase 9 Implementierungskandidat (PR #12)

**Branch:** `feat/phase9-live-service`  
**Geprüfter Kandidat:** `c0e1f8c118639f9abd7e8e7d06676afff6316a4a`  
**Pull Request:** https://github.com/Tasseee/Sicherheitsystem/pull/12  
**Status:** PR #12 wurde gemergt und ist in `main` integriert. Merge-Commit: `c535c0b1dc31f3c3c974328f6890bde782c68772`.

### Neue echte Laufzeitpipeline

- `src/collector/cursor.py` liest konfigurierte Linux-Auth-Logs binär, verwendet persistente Byte-Offsets und Dateigenerationen, prüft Dateiidentität/Checkpoint, verarbeitet Rotation und speichert überlange EOF-Discard-Zustände.
- `src/collector/service.py` bietet einen echten Poll-Dienst und CLI mit Einzelzyklus (`--once`) sowie Dauerbetrieb. Alle konfigurierten Quellen werden stabil sortiert ingestiert; bei einem Quellenfehler wird die Korrelation des gesamten Zyklus ausgelassen.
- Poll-Ergebniszähler und Audit berücksichtigen Events aus aktiven und draining/rotierten Dateigenerationen gemeinsam; der aktive Byte-Offset bleibt separat ausgewiesen.
- Nach erfolgreicher Quellverarbeitung wird eine gemeinsame UTC-Evaluation-Time aufgenommen. Sowohl die zehn YAML-Regeln als auch die zwei freigegebenen zeitlichen Korrelationsfälle verwenden diesen Zeitpunkt.
- `src/storage/phase9.py` speichert Events, Quellpositionen, Audit, Cursor und Discard-Zustand atomar. Identischer Replay nutzt dieselbe Event-ID; Hashkonflikte und CAS-Verlust rollen den ganzen Batch zurück.
- `src/storage/correlation.py` lädt den gesamten globalen Event-/Lookback-Bereich in einer konsistenten Read-Snapshot-Sicht. Überschrittene Event-, Kandidaten- oder Evidence-Limits führen fail-closed zu einem Capacity-Fehler.
- Occurrence-Key und Evidence-Fingerprint sind getrennt. Wiederholte Polls legen keine zweite logische Occurrence an; neue Evidenz aktualisiert dieselbe Occurrence und ihre vollständigen Evidence-Links atomar.
- Telegram bleibt standardmäßig deaktiviert und ist nur mit lokalen Zugangsdaten **und** `telegram_alerts: true` explizit aktiviert. Ohne persistente Outbox gibt es keine Exactly-once-Zustellung.
- Das Dashboard enthält keinen Demo-Modus mehr. Es zeigt gespeicherte Events/Findings und tatsächliche Collector-Registrierungen/Auditdaten; es startet den Collector nicht selbst.

### Zusätzliche Tests und CI

Der aktuelle Kandidat deckt unter anderem Migration, Foreign Keys, atomare Ingestion, Replay, Hashkonflikt, Crash-Rollback, CAS-Verlust, partielle EOF-Zeilen, persistentes Oversize-Discard, Rotation, Copytruncate-Grenzfall, fehlende/falsche Rotationskandidaten, Zeitfenster- und Same-Timestamp-Grenzen, Cross-Host-Isolation, Fall-B-Wartungssequenzen, Late-Evidence-Updates, atomare Evidence-Rollbacks und globale Kapazitätsgrenzen ab.

**CI für den Kandidaten `c0e1f8c118639f9abd7e8e7d06676afff6316a4a`:**
- Python 3.11: **170 passed**
- Python 3.12: **170 passed**
- Python 3.13: **170 passed**
- `compileall`: erfolgreich auf allen drei Versionen.
- Streamlit-AppTest: alle sechs Seiten erfolgreich auf allen drei Versionen.

Das ist eine automatisierte Testabnahme auf temporären Test-Logdateien und SQLite-Datenbanken. Sie ersetzt nicht den ersten Lauf gegen die tatsächliche, lokal konfigurierte Auth-Logdatei des Zielsystems.

### Bekannte Grenzen – weiterhin ausdrücklich offen

- Nur konfigurierte Linux-Auth-/Syslog-Quellen; keine Windows-/macOS-Events, Prozesse, Netzwerk-Flows oder Datei-Integritätsüberwachung.
- Collector muss als separater Prozess gestartet werden; ein systemd-/Windows-Service-Installer fehlt.
- Copytruncate mit identischer Dateiidentität, Dateigröße und Checkpoint kann unentdeckt bleiben.
- Isolation Forest ist vorhanden, aber noch nicht in den Poll-Dienst integriert.
- Telegram hat keine persistente Outbox/Retry-Queue und bleibt best-effort.
- Keine automatische Retention/Backup-Routine.
- Dashboard bleibt lokal und read-only; Remote-Betrieb bleibt ohne Authentifizierung gesperrt.

**Review-Entscheidung:** Die PR- und Nach-Merge-CI sind grün. Phase 9 ist technisch integriert; der erste Lauf gegen die tatsächliche lokale Linux-Auth-Logdatei des Zielsystems steht noch aus. Der Kandidat ist ein lokaler Linux-Auth-SOC-Prototyp und kein vollständiger oder produktionsreifer Endpoint-Schutz.
