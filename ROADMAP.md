# Mini-SOC – Roadmap

| Phase | Ziel | Deliverable | Owner | Status |
|---:|---|---|---|---|
| 0 | Architektur und Projektrollen festlegen | `ARCHITECTURE.md`, `ROADMAP.md`, `AGENT_ROLES.md` | Architekt | 🟢 Abgeschlossen |
| 1 | Projektgerüst und gemeinsame Verträge definieren | Collector-Grundlage, `docs/CONTRACTS.md`, verbindliche Event-/Finding-Interfaces und Architekturverweis | Architekt | 🟢 Abgeschlossen |
| 2 | Ereignisquellen anbinden | Collector-Spezifikation und weitere Eingangsadapter | Bauarbeiter Core | ⚪ Geplant |
| 3 | Einheitliches Ereignisformat anwenden | Normalizer, Action-Mapping und Validierungsregeln gemäß `docs/CONTRACTS.md` | Bauarbeiter Core | ⚪ Geplant |
| 4 | Ereignisse und Findings zuverlässig speichern und abfragen | Storage-Implementierung für Events und Findings | Bauarbeiter Core | ⚪ Geplant |
| 5 | Erkennungsregeln modellieren | Detector-Implementierung, Regelmodell und erste defensive Erkennungsfälle | Bauarbeiter Features | ⚪ Geplant |
| 6 | Befunde zustellen | Alerter-Implementierung, Benachrichtigungsformat und Zustellstatus | Bauarbeiter Features | ⚪ Geplant |
| 7 | Komponenten integrieren | Durchgängiger Ereignis-zu-Finding-zu-Benachrichtigung-Ablauf | Bauleiter | ⚪ Geplant |
| 8 | Verhalten und Grenzen prüfen | Testbericht, Red-Team-Befunde und priorisierte Korrekturen | Red Teamer | ⚪ Geplant |
| 9 | Betrieb und Übergabe vorbereiten | Betriebsdokumentation, Beispielkonfiguration und Release-Checkliste | Dokumentar | ⚪ Geplant |

## Statusdefinitionen

- **🟢 Abgeschlossen:** Deliverables der Phase sind erstellt und geprüft.
- **🟡 In Arbeit:** Umsetzung läuft.
- **⚪ Geplant:** Noch nicht begonnen.

## Rollen

Owner sind die verantwortlichen Projektrollen aus [AGENT_ROLES.md](AGENT_ROLES.md). Architektur- und Vertragsänderungen werden mit dem Architekt abgestimmt; die Terminierung und Phasenabnahme koordiniert der Bauleiter.
