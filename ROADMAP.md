# Mini-SOC – Roadmap

| Phase | Ziel | Deliverable | Owner | Status |
|---:|---|---|---|---|
| 0 | Architektur und Projektrollen festlegen | `ARCHITECTURE.md`, `ROADMAP.md`, `AGENT_ROLES.md` | Architekt | Abgeschlossen |
| 1 | Projektgerüst und gemeinsame Verträge definieren | Paketstruktur, Konfigurationskonzept und erste Interface-Spezifikationen | Bauleiter | Geplant |
| 2 | Ereignisquellen anbinden | Collector-Spezifikation und erste Eingangsadapter | Bauarbeiter Core | Geplant |
| 3 | Einheitliches Ereignisformat festlegen und anwenden | Normalizer-Spezifikation, Feldmapping und Validierungsregeln | Bauarbeiter Core | Geplant |
| 4 | Ereignisse zuverlässig speichern und abfragen | Storage-Schnittstelle, Schema und Aufbewahrungskonzept | Bauarbeiter Core | Geplant |
| 5 | Erkennungsregeln modellieren | Detector-Schnittstelle, Regelmodell und erste defensive Erkennungsfälle | Bauarbeiter Features | Geplant |
| 6 | Befunde zustellen | Alerter-Schnittstelle, Benachrichtigungsformat und Zustellstatus | Bauarbeiter Features | Geplant |
| 7 | Komponenten integrieren | Durchgängiger Ereignis-zu-Benachrichtigung-Ablauf | Bauleiter | Geplant |
| 8 | Verhalten und Grenzen prüfen | Testbericht, Red-Team-Befunde und priorisierte Korrekturen | Red Teamer | Geplant |
| 9 | Betrieb und Übergabe vorbereiten | Betriebsdokumentation, Beispielkonfiguration und Release-Checkliste | Dokumentar | Geplant |

## Statusdefinitionen

- **Geplant:** Noch nicht begonnen.
- **In Arbeit:** Umsetzung läuft.
- **Abgeschlossen:** Deliverables der Phase sind erstellt und geprüft.
