# Mini-SOC – Architektur

## Ziel

Mini-SOC sammelt Authentifizierungsereignisse aus dem Heimnetzwerk, überführt sie in ein kanonisches Event-Schema, speichert sie und erkennt auffällige Muster. Findings werden gespeichert, im Dashboard angezeigt und optional per Telegram gemeldet.

## Die fünf Bausteine

1. **Collector** (src/collector/cursor.py, src/collector/service.py, src/collector/windows_eventlog.py, src/collector/windows_service.py) – Liest Linux-Auth-Logdateien mit persistentem Byte-Cursor und Windows Security-/System-/optionale PowerShell-Kanäle mit persistentem EventRecordID-Cursor. wevtutil wird ohne Shell und mit begrenzten Abfragen aufgerufen. Prozessstarts, Dienstinstallationen und PowerShell-Script-Block-Metadaten werden ohne CommandLine, ImagePath oder Skripttext gespeichert. Security-/System-Log-Clear-Events (1102/104) werden datenschutzreduziert als eigene Ereignisse erkannt. Optional werden ausschließlich blockierte Windows-Filtering-Platform-Verbindungen (Event 5157) erfasst; erlaubte Verbindungen (5156) bleiben außen vor.
2. **Normalizer** (src/normalizer/) – Parst Syslog-/SSH-, sudo- und useradd-Zeilen, erzeugt UUIDv4-IDs und bildet Rohmeldungen auf die erlaubten Action-Werte ab.
3. **Storage** (src/storage/) – Speichert Events, Quellpositionen, Dateigenerationen, Audit-Einträge und Finding-Evidenz in SQLite. Ingestion sowie Occurrence-/Evidence-Updates sind transaktional.
4. **Detectors** (src/detectors/engine.py, src/detectors/correlation.py) – Führt die zehn Linux- und acht Windows-YAML-Regeln mit Evidenz-Identität sowie zwei zeitliche Korrelationsfälle aus. Findings werden idempotent über Occurrence-Key und Evidence-Fingerprint gespeichert.
5. **Alerter** (src/alerter/) – Formatiert neue Findings und kann nach ausdrücklicher lokaler Aktivierung per Telegram senden. Ohne Konfiguration bleibt der Netzwerkversand deaktiviert.

## Datenfluss

~~~text
+-----------+    Log-Zeilen    +-------------+   kanonische Events   +---------+
| Collector | ---------------> | Normalizer  | -------------------> | Storage |
+-----------+                  +-------------+                      +---------+
                                                                         |
                                                                         | Events laden
                                                                         v
                                                                   +-----------+
                                                                   | Detectors |
                                                                   +-----------+
                                                                         |
                                                                         | Findings
                                                                         v
                                                                   +---------+
                                                                   | Storage |
                                                                   +---------+
                                                                      |     |
                                                       Findings lesen |     | Finding senden
                                                                      v     v
                                                               +-----------+ +---------+
                                                               | Dashboard | | Alerter |
                                                               +-----------+ +---------+
                                                                                 |
                                                                                 v
                                                                        Telegram Bot API
~~~

## Gemeinsame Schnittstellen

Die verbindlichen Feldnamen, Typen, Enum-Werte, Validierungsregeln und öffentlichen Interfaces stehen in **[CONTRACTS.md](CONTRACTS.md)**.

- **Event:** id, timestamp, source, host, action, raw, optional user, optional src_ip.
- **Finding:** rule_id, detected_at, severity, description, event_count.
- **Action:** login_success, login_failed, sudo_command, user_added, process_start, powershell_process_start, powershell_script_block, service_installed, network_connection_blocked, log_cleared, unknown.
- **Severity:** low, medium, high, critical.

## Laufzeitgrenzen

- Der Normalizer verarbeitet aktuell RFC3164-artige Syslog-Zeitstempel ohne Jahr und ordnet sie heuristisch einem Jahr zu. Das Quellformat enthält keine Zeitzone; die implementierte Normalisierung verwendet UTC.
- SQLite wird beim Poll-Start initialisiert. Das Dashboard initialisiert die Datenbank ebenfalls für die read-only Anzeige.
- Start des Collector-Dienstes: `python scripts/run_collector.py --config config/sources.yaml`. Die Oberfläche und der Collector laufen als getrennte Prozesse.
- Ein Poll-Zyklus verarbeitet alle konfigurierten Quellen in stabiler Reihenfolge. Erst bei erfolgreichem Abschluss aller Quellen wird eine gemeinsame Evaluation-Time gesetzt und korreliert.
- YAML- und Phase-9-Findings werden mit stabilen Occurrence- und Evidenz-Identitäten gespeichert; wiederholte Polls erzeugen keine zweite logische Occurrence.
- Telegram ist opt-in und best-effort; eine persistente Outbox fehlt.
- Das Dashboard ist read-only und zeigt Rohlogs standardmäßig nicht an. Remote-Betrieb bleibt ohne Authentifizierung gesperrt.
- Der Linux-Collector verarbeitet konfigurierte Auth-Logdateien. Der separate Windows-Collector verarbeitet Security-/System-Eventlogs und optional PowerShell Operational. Er normalisiert 4624/4625/4720, 4688 (Prozessstart), 7045 (Dienstinstallation) sowie 4104 (PowerShell-Script-Block-Metadaten); Log-Clear-Events bleiben als unknown sichtbar. Erfolgreiche Netzwerkverbindungen und Dateiänderungen werden weiterhin nicht überwacht.
