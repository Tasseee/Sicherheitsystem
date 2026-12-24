# Beiträge zum Mini-SOC

## Branch-Namen

- feature/<kurzer-name> für neue Funktionen
- fix/<kurzer-name> für Fehlerbehebungen
- docs/<kurzer-name> für Dokumentation
- test/<kurzer-name> für Tests

## Commit-Konvention

Verwende Conventional Commits: feat(scope), fix(scope), test(scope), docs(scope) oder chore(scope). Die Nachricht beschreibt eine konkrete Änderung und bleibt knapp.

## Pull Requests

Auf dem aktuellen main aufbauen, nur zusammengehörige Änderungen bündeln, Contract-Änderungen in docs/CONTRACTS.md dokumentieren und pytest -v aus dem Repository-Root ausführen. Keine Tokens, Passwörter, privaten Logs oder Datenbankdateien committen.

### PR-Vorlage

Zusammenfassung: Was wurde geändert und warum?

Contract: Wurde der Event-/Finding-Vertrag verändert? Falls ja, ist docs/CONTRACTS.md aktualisiert?

Prüfung: pytest -v erfolgreich? Fehlerfälle und Null-Werte geprüft? Keine Secrets hinzugefügt?

Offene Punkte: Welche Einschränkungen oder Folgearbeiten bleiben?
