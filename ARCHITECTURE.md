# Mini-SOC – Architektur

## Ziel

Mini-SOC sammelt Sicherheitsereignisse aus dem Heimnetzwerk, vereinheitlicht sie, speichert sie und erkennt daraus auffällige Muster. Erkannte Auffälligkeiten werden über definierte Kanäle gemeldet.

## Die fünf Bausteine

1. **Collector** – Liest Ereignisse aus konfigurierten Quellen ein, versieht sie mit Empfangsmetadaten und übergibt sie an den Normalizer. Quellen und Abrufintervalle werden konfiguriert.
2. **Normalizer** – Überführt unterschiedliche Eingabeformate in ein gemeinsames Ereignisschema. Er vereinheitlicht Zeitstempel, Quellbezeichnungen und relevante Felder und kennzeichnet nicht verarbeitbare Eingaben.
3. **Storage** – Speichert normalisierte Ereignisse dauerhaft und stellt Abfragen für Detectors sowie Diagnosezwecke bereit. Aufbewahrungsdauer und Speicherziel sind konfigurierbar.
4. **Detectors** – Prüfen gespeicherte Ereignisse anhand konfigurierter Regeln und erzeugen bei Treffern standardisierte Befunde. Jeder Befund verweist auf die auslösenden Ereignisse und enthält Regel-ID sowie Schweregrad.
5. **Alerter** – Nimmt Befunde entgegen, formatiert Benachrichtigungen und leitet sie an konfigurierte Zielkanäle weiter. Zustellstatus und Fehler werden nachvollziehbar protokolliert.

## Datenfluss

```text
+-----------+     Rohereignisse     +-------------+   normalisierte   +---------+
| Collector | --------------------> | Normalizer  | ---- Ereignisse -> | Storage |
+-----------+                       +-------------+                    +---------+
                                                                          |
                                                                          | Abfragen
                                                                          v
                                                                    +-----------+
                                                                    | Detectors |
                                                                    +-----------+
                                                                          |
                                                                    Befunde |
                                                                          v
                                                                    +---------+
                                                                    | Alerter |
                                                                    +---------+
                                                                          |
                                                                    Meldungen
                                                                          v
                                                               Konfigurierte Kanäle
```

## Gemeinsame Übergabepunkte

- **Ereignis:** Zeitstempel, Quelle, Ereignistyp, normalisierte Nutzdaten und optionale Rohdatenreferenz.
- **Befund:** Regel-ID, Erkennungszeitpunkt, Schweregrad, Beschreibung und Referenzen auf auslösende Ereignisse.
- **Fehler:** Baustein, Zeitpunkt, Fehlerklasse und verständliche Meldung; sensible Nutzdaten gehören nicht in Fehlermeldungen.

Die konkreten Feldtypen, Pflichtfelder und Python-Interfaces werden in den Folgephasen als versionierte Verträge festgelegt.
