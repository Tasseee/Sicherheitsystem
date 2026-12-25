# Mini-SOC – Produktstatus

Stand: 25. Dezember 2026

## Was in dieser Version funktioniert

| Bereich | Aktueller Stand |
|---|---|
| Linux-Auth-Logs | Persistenter Collector mit Cursor, Dateigenerationen, Rotation und Replay-Schutz |
| Windows Event Logs | Security/System-Collector mit EventRecordID-Cursor; ausgewählte Anmelde-, Prozess-, Dienst- und Log-Clear-Events |
| PowerShell | Optionale Script-Block-Metadaten; Quellkanäle und Logging bleiben standardmäßig deaktiviert |
| Detection | YAML-Regeln für Linux und Windows sowie zeitliche Korrelation |
| Speicherung | Lokale SQLite-Datenbank mit Transaktionen und Schema-Migrationen |
| Findings | Persistente Occurrences und Evidence-Fingerprints |
| Dashboard | Übersicht, Findings, Event-Explorer, Regeln, Systemstatus, Einrichtung/Diagnose und Datensicherung |
| Diagnose | Read-only Prüfung aktivierter Windows-Kanäle; zeigt den konkreten Kanal mit fehlender Leseberechtigung |
| Datensicherung | Geprüftes SQLite-Online-Backup und Wiederherstellung ausschließlich in eine neue Datei |
| Export | CSV-Export von Events und Findings ohne das Rohlog-Feld |
| Aktualisierung | Manuell oder automatisch alle 10, 30 bzw. 60 Sekunden; aktualisiert nur die Ansicht |
| Windows-Start | Installations-BAT und zwei getrennte Benutzer-Aufgaben für Collector und Dashboard |
| Telegram | Optional, nur mit Zugangsdaten und ausdrücklicher lokaler Aktivierung |

## Bewusste Grenzen

Dieses Projekt ist ein lokales Mini-SOC und kein vollständiger Virenschutz oder Endpoint-Detection-and-Response-Ersatz.

- Der Windows-Collector benötigt Leserechte für jeden aktivierten Event-Kanal. Security-Channel-Rechte werden nicht automatisch verändert.
- Bei einem nicht lesbaren aktivierten Kanal wird die Einrichtung gestoppt, statt stillschweigend mit unvollständiger Erkennung weiterzulaufen.
- Vollständige Netzwerkverbindungen, Dateiänderungen, Autostart- und Persistenz-Telemetrie sind nicht enthalten.
- Isolation Forest ist implementiert, aber noch nicht in den laufenden Collector integriert.
- Das Dashboard ist lokal und ohne Remote-Authentifizierung.
- Automatische Retention, Off-Host-Backups und eine persistente Telegram-Outbox fehlen.
- Die Windows-Aufgaben starten im Kontext des angemeldeten Benutzers, nicht vor der Anmeldung als Windows-Dienst.

## Was vor einem produktiven Dauereinsatz noch zu erledigen ist

1. Windows Security- und System-Leserechte auf dem konkreten Gerät diagnostizieren und mit minimalen Leserechten bereitstellen.
2. Collector-Dauerbetrieb und Neustartverhalten auf dem Zielgerät prüfen.
3. Backup-Zeitplan, Aufbewahrungsfrist und geschützte externe Kopie bewusst festlegen.
4. Eine klare Zielentscheidung für zusätzliche Datei- und Netzwerk-Telemetrie treffen, einschließlich Datenschutz und Ressourcenverbrauch.
5. Die Anomalieerkennung erst nach ausreichender echter Baseline und eigenen Tests in den Collector integrieren.

Die CI prüft die automatisierten Tests, Syntax und Dashboard-Seiten. Sie kann lokale Windows-Berechtigungen, die tatsächliche Ereignisverfügbarkeit oder die Stabilität im Dauerbetrieb auf einem einzelnen PC nicht bestätigen.
