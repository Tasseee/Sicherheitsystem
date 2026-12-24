# Mini-SOC – Architektur

## Ziel

Mini-SOC sammelt Authentifizierungsereignisse aus dem Heimnetzwerk, überführt sie in ein kanonisches Event-Schema, speichert sie und erkennt auffällige Muster. Findings werden gespeichert, im Dashboard angezeigt und optional per Telegram gemeldet.

## Die fünf Bausteine

1. **Collector** (src/collector/auth_log.py) – Liest die letzten N Zeilen einer konfigurierten Auth-Logdatei. Kontinuierliches Tailen und Rotationserkennung sind noch nicht enthalten.
2. **Normalizer** (src/normalizer/) – Parst Syslog-/SSH-, sudo- und useradd-Zeilen, erzeugt UUIDv4-IDs und bildet Rohmeldungen auf die erlaubten Action-Werte ab.
3. **Storage** (src/storage/) – Validiert und speichert Events und Findings in SQLite. Abfragen liefern die neuesten Datensätze mit begrenzter Ergebnismenge.
4. **Detectors** (src/detectors/) – Lädt und validiert YAML-Regeln, gruppiert passende Events und erzeugt Findings.
5. **Alerter** (src/alerter/) – Formatiert Findings und sendet sie bei vorhandenen Telegram-Zugangsdaten über die Bot-API.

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
- SQLite wird beim Start des Dashboard-Moduls initialisiert. Andere Aufrufer müssen die DB-Initialisierung vor Storage-Operationen selbst ausführen.
- Der Detector liefert Findings zurück; Persistierung und Telegram-Versand sind getrennte Aufrufe.
- Das Dashboard ist read-only und zeigt Rohlogs standardmäßig nicht an.
