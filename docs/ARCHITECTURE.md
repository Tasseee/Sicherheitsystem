# Mini-SOC – Architektur

## Ziel

Mini-SOC sammelt Authentifizierungsereignisse aus dem Heimnetzwerk, überführt sie in ein kanonisches Event-Schema, speichert sie und erkennt auffällige Muster. Findings werden gespeichert, im Dashboard angezeigt und optional per Telegram gemeldet.

## Die fünf Bausteine

1. **Collector** (src/collector/cursor.py, src/collector/service.py) – Liest Linux-Auth-Logdateien fortlaufend per Poll-Zyklus mit persistentem Byte-Cursor, vollständigen Zeilen, Dateiidentität, Rotation und persistentem Discard-Zustand. `src/collector/auth_log.py` bleibt als einfacher Snapshot-Collector erhalten.
2. **Normalizer** (src/normalizer/) – Parst Syslog-/SSH-, sudo- und useradd-Zeilen, erzeugt UUIDv4-IDs und bildet Rohmeldungen auf die erlaubten Action-Werte ab.
3. **Storage** (src/storage/) – Speichert Events, Quellpositionen, Dateigenerationen, Audit-Einträge und Finding-Evidenz in SQLite. Ingestion sowie Occurrence-/Evidence-Updates sind transaktional.
4. **Detectors** (src/detectors/engine.py, src/detectors/correlation.py) – Führt die zehn YAML-Regeln mit Evidenz-Identität sowie zwei zeitliche Korrelationsfälle aus. Findings werden idempotent über Occurrence-Key und Evidence-Fingerprint gespeichert.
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
- **Action:** login_success, login_failed, sudo_command, user_added, unknown.
- **Severity:** low, medium, high, critical.

## Laufzeitgrenzen

- Der Normalizer verarbeitet aktuell RFC3164-artige Syslog-Zeitstempel ohne Jahr und ordnet sie heuristisch einem Jahr zu. Das Quellformat enthält keine Zeitzone; die implementierte Normalisierung verwendet UTC.
- SQLite wird beim Poll-Start initialisiert. Das Dashboard initialisiert die Datenbank ebenfalls für die read-only Anzeige.
- Start des Collector-Dienstes: `python scripts/run_collector.py --config config/sources.yaml`. Die Oberfläche und der Collector laufen als getrennte Prozesse.
- Ein Poll-Zyklus verarbeitet alle konfigurierten Quellen in stabiler Reihenfolge. Erst bei erfolgreichem Abschluss aller Quellen wird eine gemeinsame Evaluation-Time gesetzt und korreliert.
- YAML- und Phase-9-Findings werden mit stabilen Occurrence- und Evidenz-Identitäten gespeichert; wiederholte Polls erzeugen keine zweite logische Occurrence.
- Telegram ist opt-in und best-effort; eine persistente Outbox fehlt.
- Das Dashboard ist read-only und zeigt Rohlogs standardmäßig nicht an. Remote-Betrieb bleibt ohne Authentifizierung gesperrt.
- Der Collector verarbeitet aktuell nur konfigurierte Linux-Auth-Logquellen. Prozesse, Netzwerkverbindungen, Dateiänderungen und Windows Event Logs fehlen.
