# Mini-SOC – Architektur

## Ziel

Mini-SOC sammelt Sicherheitsereignisse aus dem Heimnetzwerk, vereinheitlicht sie, speichert sie und erkennt daraus auffällige Muster. Erkannte Auffälligkeiten werden über definierte Kanäle gemeldet; Findings stehen zusätzlich dem Dashboard als read-only Daten zur Verfügung.

## Die fünf Bausteine

1. **Collector** – Liest Ereignisse aus konfigurierten Quellen ein und übergibt interne Collector-Events an den Normalizer. Der vorhandene SSH-Collector parst Syslog-Zeilen in `AuthEvent`-Objekte.
2. **Normalizer** – Überführt interne Collector-Events in das kanonische Event-Schema, erzeugt eine UUIDv4 und vereinheitlicht Zeitstempel, Quellbezeichnungen und Aktionen.
3. **Storage** – Speichert kanonische Events und erzeugte Findings dauerhaft und stellt gefilterte Abfragen für Detectors sowie Dashboard bereit.
4. **Detectors** – Prüfen gespeicherte Events anhand konfigurierter Regeln und erzeugen Findings gemäß dem kanonischen Finding-Schema.
5. **Alerter** – Nimmt Findings entgegen, formatiert Benachrichtigungen und leitet sie an konfigurierte Zielkanäle weiter. Zustellstatus und Fehler werden nachvollziehbar protokolliert.

## Datenfluss

```text
+-----------+    interne AuthEvent    +-------------+   kanonische Events   +---------+
| Collector | ----------------------> | Normalizer  | ---------------------> | Storage |
+-----------+                         +-------------+                        +---------+
                                                                                 |
                                                                                 | Events abfragen
                                                                                 v
                                                                           +-----------+
                                                                           | Detectors |
                                                                           +-----------+
                                                                                 |
                                                                                 | Findings
                                                           +---------------------+------------------+
                                                           |                                        |
                                                           v                                        v
                                                     +---------+                              +---------+
                                                     | Storage | ---------------------------> | Alerter |
                                                     | Findings|        Findings             +---------+
                                                     +---------+                                   |
                                                           |                                       v
                                                           |                                 Benachrichtigungs-
                                                           v                                     kanäle
                                                     +-----------+
                                                     | Dashboard |
                                                     +-----------+
```

## Gemeinsame Schnittstellen

Die verbindlichen Feldnamen, Typen, Enum-Werte, Validierungsregeln und Python-Interfaces stehen in **[docs/CONTRACTS.md](docs/CONTRACTS.md)**.

- **Event:** `id`, `timestamp`, `source`, `host`, optional `user`, optional `src_ip`, `action`, `raw`.
- **Finding:** `rule_id`, `detected_at`, `severity`, `description`, `event_count`.
- **Action:** `login_success`, `login_failed`, `sudo_command`, `user_added`, `unknown`.
- **Severity:** `low`, `medium`, `high`, `critical`.

Der Collector-interne Typ `AuthEvent` ist kein kanonisches Event. Der Normalizer bildet insbesondere das Collector-Ergebnis `invalid_user` auf die erlaubte Action `login_failed` ab.

## Fehlergrenzen

- Nicht parsebare Eingabezeilen werden durch den Collector übersprungen und können gezählt werden.
- Ungültige kanonische Events oder Findings werden bei der Vertragsvalidierung zurückgewiesen.
- Fehler eines Bausteins werden mit Baustein, Zeitpunkt und Fehlerklasse protokolliert; sensible Log-Inhalte gehören nicht in Fehlermeldungen.

## Abgrenzung

Das Dashboard ist ein read-only Verbraucher von Findings und kein sechster Pipeline-Baustein. Die fünf Kernbausteine bleiben Collector, Normalizer, Storage, Detectors und Alerter.
