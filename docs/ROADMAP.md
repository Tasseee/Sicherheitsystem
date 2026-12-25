# Mini-SOC – Roadmap

| Phase | Ziel | Deliverable | Owner | Status |
|---:|---|---|---|---|
| 0 | Architektur und Rollen festlegen | Architekturübersicht, Roadmap und Rollenbeschreibung | Architekt | 🟢 Abgeschlossen |
| 1 | Gemeinsame Schnittstellen definieren | CONTRACTS.md, Event-/Finding-Modelle und Paketstruktur | Architekt | 🟢 Abgeschlossen |
| 2 | Auth-Logquelle anbinden | collector/auth_log.py und SSH-Log-Eingangsformat | Bauarbeiter Core | 🟢 Abgeschlossen |
| 3 | Logs normalisieren | SSH-/sudo-/useradd-Parser, UUIDv4, Action- und Zeitstempelformat | Bauarbeiter Core | 🟢 Abgeschlossen |
| 4 | Events und Findings speichern | SQLite-Schema, Inserts, begrenzte Recent-Abfragen und Storage-Tests | Bauarbeiter Core | 🟢 Abgeschlossen |
| 5 | Regeln auswerten | YAML-Regeln und Detector-Engine mit Zeitfenster-/Gruppierungstests | Bauarbeiter Features | 🟢 Abgeschlossen |
| 6 | Findings melden | Telegram-Formatter, optionale Bot-Zustellung und Tests | Bauarbeiter Features | 🟢 Abgeschlossen |
| 7 | Komponenten im Betrieb verbinden | Geprüfter Lauf vom Loginput über Storage/Detectors bis zur Dashboard-/Alert-Ausgabe | Bauleiter | 🟡 In Arbeit |
| 8 | Erkennung und Sicherheitsgrenzen prüfen | 15 Red-Team-Szenarien, Review und Regressionserweiterung | Red Teamer | 🟡 In Arbeit |
| 9 | Betrieb und Übergabe vorbereiten | Setup, ADRs, Betriebsgrenzen und Release-Checkliste | Dokumentar | 🟡 In Arbeit |

## Statusdefinition

- 🟢 Abgeschlossen: Deliverable implementiert oder dokumentiert und durch passende Tests geprüft.
- 🟡 In Arbeit: Grundstruktur vorhanden, End-to-End-Abnahme oder Betriebsdetails offen.
- ⚪ Geplant: Noch nicht begonnen.

## Offene Integrationspunkte

- Der Collector liest derzeit die letzten N Zeilen; kontinuierliches Tailen, Offset-Persistenz und Rotationserkennung fehlen.
- Der Detector wird als Funktion auf bereitgestellten Events ausgeführt; ein kontinuierlicher Scheduler/Event-Worker ist noch nicht enthalten.
- Das Dashboard initialisiert die DB und zeigt Daten an; Authentifizierung und Remote-Betrieb sind nicht umgesetzt.


## Update nach Phase-B-Normalizer-Fix

- **Phase A:** abgeschlossen; Integrationsstand und Paketstruktur geprüft.
- **Phase B:** teilweise abgeschlossen – Parser-Abbrüche, SSH-Origin-Validierung, Identitäts-Steuerzeichen und Zeilengrößenbegrenzung sind implementiert und regressionsgetestet.
- **Nächster Schritt:** Detector-Findings/Deduplizierung und Collector-Streaming bleiben getrennte Arbeitspakete; erst nach eigenem Test-first-Schritt beginnen.


### Phase B – ergänzender Collector-Fix

Die 65.536-Zeichen-Grenze wird jetzt bereits beim Dateilesen durchgesetzt. Parser und Collector nutzen dieselbe zentrale Konstante. Regressionstests decken eine extrem lange physische Zeile sowie das korrekte Weiterverarbeiten der nächsten Zeile ab.
