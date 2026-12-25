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
| 7 | Detection-Regeln ausbauen | Zehn validierte YAML-Regeln einschließlich verteilter Authentifizierungsversuche, Account-Anlage und sudo-Bursts | Bauleiter | 🟢 Abgeschlossen |
| 8 | Anomalie-Erkennung | Optionale Isolation-Forest-Auswertung mit erklärbaren Merkmalen und Tests | DS-B | ⚪ Geplant |
| 9 | Zeitliche Korrelation | Zusammenhänge zwischen Login-, sudo-, Benutzer- und Systemereignissen | DS-A | ⚪ Geplant |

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


## Update – Detector-Qualität und verteilte Authentifizierungsversuche

- Die Engine akzeptiert jetzt erweiterbare, eindeutig benannte Regeln statt einer fixen Dreierliste.
- Überlappende Fenster eines Ereignis-Bursts erzeugen innerhalb eines evaluate-Aufrufs ein zusammengefasstes Finding.
- Die Low-Baseline unterdrückt Events, die bereits durch eine Brute-Force- oder Distributed-Detection abgedeckt sind.
- distributed_ssh_failures ist als vierte Regel implementiert: mindestens 6 fehlgeschlagene Logins gegen denselben Benutzernamen, von mindestens 3 Quell-IPs, innerhalb 300 Sekunden.
- Phase 7 bleibt in Arbeit (aktuell 4 eingebaute Regeln; Ziel mindestens 10). Phase 8 (Isolation Forest) und Phase 9 (zeitliche Korrelation) sind geplant.
- Der durchgängige Pipeline-Betrieb (Scheduler/Worker, persistente Deduplizierung, Alert-Outbox und abgesicherter Dashboard-Zugriff) bleibt als Integrationsarbeit offen.


## Phase 7 – Regelpaket abgeschlossen

Die eingebaute Regeldatei enthält jetzt zehn validierte Regeln: ssh_bruteforce, distributed_ssh_failures, password_spray_from_source, repeated_failures_same_account, multiple_user_accounts_created, user_account_created, sudo_command_burst, repeated_external_root_logins, root_login_external und single_failed_login.

Die sechs neuen Regeln wurden mit positiven und negativen Regressionstests abgedeckt. Die Engine unterstützt dafür bereits distinct_by/min_distinct und suppress_if_matched_by. Phase 8 (Isolation Forest) und Phase 9 (zeitliche Korrelation) bleiben geplant. Der produktive Dauerbetrieb ist wegen fehlendem Scheduler, Collector-Tailing und persistenter Alert-Deduplizierung weiterhin nicht abgenommen.


## Update – Phase-E-Detector-Härtung

- Unabhängige Detection-Muster werden nicht mehr gegenseitig unterdrückt, wenn sie nur unterschiedliche Dimensionen derselben Aktivität beschreiben.
- distinct_by ist jetzt eine echte Eingangsbedingung für die Event-Zählung.
- Event-Contract und Event-ID werden vor der Auswertung geprüft; doppelte IDs zählen pro Batch nur einmal.
- Der Regel-Loader weist unmögliche Gruppierungs-Konfigurationen zurück.
- Sechs zusätzliche Regressionstests decken diese Korrekturen und die inklusive Fenstergrenze ab.
- Nächste Phase: Phase 8 – Isolation-Forest-Anomalie-Erkennung; der bestehende Scheduler-/Collector-Dauerbetrieb bleibt als separate Integrationsarbeit offen.


## Dashboard-Abnahme – CI-Status

GitHub Actions startet alle sechs Dashboard-Seiten mit Streamlit AppTest auf Python 3.11, 3.12 und 3.13. Das bestätigt den grundlegenden Seitenstart ohne App-Ausnahme. Visuelle Browserprüfung, Authentifizierung/Rollen und Remote-Zugriffsschutz sind damit nicht abgenommen und bleiben vor Remote-Betrieb Pflicht.
