# Mini-SOC – Roadmap

## Zielbild

Ein lokales Security Operations Center für den eigenen PC bzw. das Heimnetz. Die Pipeline bleibt modular:

```text
Collector → Normalizer → Storage → Detectors → Alerter
                                      ↓
                                  Dashboard
```

Der produktive Datenpfad verarbeitet konfigurierte Linux-Auth-/Syslog-Dateien und Windows Security-/System-Ereignisprotokolle, erkennt geleerte Security-/System-Protokolle (1102/104) und unterstützt optional PowerShell Operational sowie blockierte Netzwerkverbindungen über Event 5157 mit einer vorsichtigen Low-Severity-Burst-Regel. Erfolgreiche Verbindungen und Datei-Telemetrie fehlen weiterhin. Das Projekt ist noch kein vollständiger PC-/Endpoint-Monitor.

## Phasen

| Phase | Ziel | Ergebnis / Abnahmekriterium | Owner | Status |
|---:|---|---|---|---|
| 0 | Architektur und Rollen | Architektur, Rollen und Zielpipeline dokumentiert | Projektleitung | 🟢 Abgeschlossen |
| 1 | Gemeinsame Schnittstellen | Event-/Finding-Contract, Paketstruktur und Importregeln | Projektleitung | 🟢 Abgeschlossen |
| 2 | Auth-Logquelle | Snapshot-Collector für Auth-Logs mit begrenztem Zeilenpuffer | DS-A | 🟢 Abgeschlossen |
| 3 | Normalisierung | SSH-, sudo- und useradd-Parsing; UTC-ISO-Zeitstempel; Eingabegrenzen | DS-B | 🟢 Abgeschlossen |
| 4 | Persistenz | SQLite-Schema, validierte Inserts, begrenzte Abfragen | DS-A | 🟢 Abgeschlossen |
| 5 | Detection-Engine | YAML-Loader, Zeitfenster, Gruppierung und Finding-Erzeugung | DS-B | 🟢 Abgeschlossen |
| 6 | Alarmierung | Optionaler Telegram-Alerter mit Secret-sicherer Fehlerbehandlung | DS-B | 🟢 Abgeschlossen |
| 7 | Regelpaket | Zehn defensive Regeln mit positiven und negativen Regressionstests | Projektleitung | 🟢 Abgeschlossen |
| 8 | Anomalie-Erkennung | Host-spezifischer Isolation Forest mit getrennter Baseline, Qualitäts-Gates und erklärbaren Scores | DS-B | 🟢 Abgeschlossen |
| 9 | Dauerhafte Linux-Auth-Pipeline und zeitliche Korrelation | Persistenter Cursor, Rotation/Replay, Multi-Source-Polling, YAML- und Zeitkorrelation, idempotente Finding-Evidenz | Projektleitung | 🟢 Abgeschlossen |
| 10 | PC-/Endpoint-Telemetrie | Windows Security-/System-Eventlog mit Prozessstarts, Dienstinstallationen, Log-Clear-Detection, optionalen PowerShell-Metadaten und opt-in blockierten Verbindungen; anschließend vollständige Netzwerk- und Datei-Telemetrie | Projektleitung + DS-A | 🟡 In Arbeit |

## Aktueller Abnahmestand

- Phasen 0–8 sind in `main` integriert.
- Die zehn Linux-YAML-Detection-Regeln bleiben erhalten. Acht Windows-Regeln decken fehlgeschlagene Anmeldungen nach Quell-IP/Konto, Kontoanlagen, neue Dienste, eine hohe PowerShell-Script-Block-Rate, Häufungen blockierter Verbindungen sowie geleerte Security-/System-Protokolle ab.
- Phase 8 enthält acht feste Features in UTC-basierten 5-Minuten-Fenstern, getrennte Baselines pro Host und Qualitäts-Gates. Der Isolation Forest ist derzeit noch **nicht** in den neuen Poll-Dienst integriert.
- Phase 9 ist in [PR #12](https://github.com/Tasseee/Sicherheitsystem/pull/12) integriert; Merge-Commit auf `main`: `c535c0b1dc31f3c3c974328f6890bde782c68772`. Die Spezifikation wurde zuvor unabhängig von GRK-A und GRK-B freigegeben.
- PR #12 ergänzt den echten Linux-Auth-Collector mit persistentem Byte-Cursor, Dateigenerationen, Rotation, Replay-Schutz, überlangen Zeilen mit persistentem Discard-Zustand und atomaren Ingestion-Transaktionen.
- Der Poll-Dienst verarbeitet konfigurierte Quellen in stabiler Reihenfolge. Erst wenn alle Quellen erfolgreich abgearbeitet sind, verwendet er eine gemeinsame UTC-Evaluation-Time für YAML- und zeitliche Detectors.
- Die beiden zeitlichen Phase-9-Fälle sind: mindestens fünf fehlgeschlagene Logins mit anschließendem Erfolg für denselben Host/Benutzer innerhalb von 300 Sekunden; sowie sudo-Aktivität mit anschließender Kontoanlage auf demselben Host innerhalb von 600 Sekunden. Severity für Fall B bleibt bewusst auf `low` begrenzt.
- Findings werden über Occurrence-Key und Evidence-Fingerprint idempotent gespeichert. Geänderte Evidenz ersetzt die vollständigen Evidence-Links in einer SQLite-Transaktion.
- Ressourcenlimits gelten fail-closed über Event-Menge, Kandidaten und Evidence-Links. Ein Limitfehler führt nicht zu Teil-Findings.
- Der Demo-Modus wurde aus dem Dashboard entfernt. Die Oberfläche zeigt echte gespeicherte Events, Findings und Collector-Auditdaten; sie erzeugt keine erfundenen Beispielereignisse.
- Das Dashboard hat zusätzlich eine geführte Einrichtungs-/Diagnoseseite. Windows-Kanäle werden dort einzeln, read-only und ohne Cursor- oder Datenbankänderungen geprüft; fehlende Berechtigungen werden kanalgenau ausgewiesen.
- Die Oberfläche kann Events und Findings als CSV exportieren (ohne Rohlog-Feld), die Anzeige optional automatisch aktualisieren und geprüfte SQLite-Backups erstellen. Wiederherstellungen gehen ausschließlich in eine neue Datei; die aktive Datenbank wird nicht überschrieben.
- Die Statusseite unterscheidet nun explizit zwischen vorhandenen Modulen und nachweislich protokolliertem Collector-Betrieb. Isolation Forest wird weiterhin nicht als aktive Pipeline ausgegeben.
- **CI für den aktuellen PR-Head `c0e1f8c118639f9abd7e8e7d06676afff6316a4a`: 170 Tests auf Python 3.11, 3.12 und 3.13 erfolgreich; compileall und Streamlit-Smoke-Test aller sechs Seiten ebenfalls erfolgreich.** Neuere Änderungen können eine neue CI-Abnahme erfordern.
- GitHub Actions führt pytest, compileall und Streamlit-AppTest für die sechs Dashboard-Seiten in der Python-Matrix aus.

## Querschnittsarbeit und Betriebsgrenzen

1. **Collector-Dauerbetrieb:** Der neue Poll-Dienst kann Linux-Auth-Logs fortlaufend per Polling verarbeiten. Er muss als separater Prozess gestartet werden; das Dashboard startet ihn nicht. Ein systemd-/Windows-Service-Paket ist noch nicht enthalten.
2. **Unterstützte Quellen:** Der Linux-Dienst liest konfigurierte Auth-/Syslog-Dateien. Der separate Windows-Dienst liest `Security` und `System` über `wevtutil`, mit persistentem `EventRecordID`-Cursor. Windows-Prozessstarts und opt-in blockierte Verbindungen sind teilweise integriert; vollständige Netzwerk- und Datei-Telemetrie, macOS Unified Logging sowie journald/auditd sind noch nicht integriert.
3. **Copytruncate:** Ein Copytruncate-Fall, der Dateiidentität, Größe und geprüften Checkpoint unverändert erscheinen lässt, bleibt technisch nicht zuverlässig erkennbar. Diese Grenze ist dokumentiert.
4. **SQLite-Parallelität:** Der MVP erwartet einen aktiven Ingestion-Worker pro `source_id`. Cursor-CAS und `BEGIN IMMEDIATE` verhindern partielle/konkurrierende Cursor-Commits; es gibt aber keinen globalen verteilten Worker-Lease-Manager.
5. **Alert-Outbox:** Telegram ist explizit opt-in und best-effort. Ohne persistente Outbox gibt es keine Exactly-once-Zustellung und bei einem Prozessabbruch zwischen DB-Commit und Versand kann eine Benachrichtigung verloren gehen.
6. **Dashboard-Zugriff:** Das Dashboard ist lokal und read-only. Remote-Betrieb bleibt bis zur Authentifizierung und Zugriffsbeschränkung ausdrücklich gesperrt.
7. **Datenaufbewahrung und Backup:** Automatische Retention/Bereinigung ist weiterhin nicht implementiert. `scripts/manage_db.py` und das Dashboard bieten SQLite-Online-Backup, Integritätsprüfung und nicht-destruktive Wiederherstellung in einen neuen Zielpfad. Regelmäßige, externe Off-Host-Sicherung und ein geplanter Wiederanlauf bleiben Aufgabe des Betreibers.
8. **Anomalieerkennung:** Isolation Forest ist als Modul vorhanden, wird aber noch nicht vom Poll-Dienst trainiert oder gescort. Eine spätere Integration braucht eine echte Baseline- und Coverage-Strategie, statt leere Zeitfenster zu erfinden.

## PC-weite Überwachung – geplante Erweiterung

Die Erweiterung bleibt Teil dieses Projekts und verwendet dieselbe Pipeline; es wird kein zweites Programm begonnen.

- **Prozesse:** Prozessstarts, Eltern-Kind-Beziehungen und relevante Prozessmetadaten.
- **Netzwerk:** Verbindungsmetadaten, lokale/entfernte Endpunkte und ungewöhnliche Verbindungsraten.
- **Dateien:** Änderungen an ausgewählten sicherheitsrelevanten Konfigurations- und Autostart-Orten.
- **Systemzustand:** Benutzer, Gruppen, Dienste, geplante Aufgaben und Berechtigungsänderungen.
- **Betriebssystemquellen:** Windows Event Log, Linux journald/auditd und macOS Unified Logging.

Vor Umsetzung werden pro Betriebssystem Berechtigungen, Datenschutz, Speicherbedarf und Event-Mapping festgelegt. Die erste Zielplattform ist noch nicht festgelegt. Bis die passenden Collector existieren, darf das Produkt nicht als vollständiger PC-Monitor bezeichnet werden.

## Statusdefinition

- 🟢 **Abgeschlossen:** Implementiert, integriert und durch passende Tests/CI geprüft.
- 🟡 **In Arbeit / Review:** Implementierung oder Integration läuft; Merge/Abnahme steht noch aus.
- ⚪ **Geplant:** Noch nicht begonnen.

## Nächste Schritte

1. Den Windows-Collector auf dem echten Ziel-PC testen: Security-Lesezugriff, Systemkanal, Record-ID-Cursor und Eventlog-Lösch-/Aufbewahrungsfälle prüfen.
2. Erfolgreiche Windows-Netzwerkverbindungen und Dateiänderungen mit klaren Datenschutz- und Ressourcenlimits ergänzen.
3. Einen sicheren lokalen Service- und Stop-Prozess für Windows und Linux paketieren; bis dahin läuft der Windows-Collector im Vordergrund-Terminal.
4. Die Isolation-Forest-Baseline kontrolliert in die persistenten Poll-Zyklen integrieren.

## Detector-Suppression – abgeschlossener Follow-up

Ein partieller Überlappungsfall zwischen IP-basiertem Bruteforce und konto-weiten Fehlversuchen wurde durch Entfernen der Suppressoren von `repeated_failures_same_account` behoben. Beide Detection-Dimensionen können parallel Findings erzeugen. Fehlende Gruppierungswerte verhindern weiterhin die jeweilige Korrelation, bleiben aber in der Event-ID-Baseline sichtbar. Regressionstests decken diese Verträge ab.
