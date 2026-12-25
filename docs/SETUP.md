# Mini-SOC – Setup

## Voraussetzungen

- Python 3.11 oder neuer
- pip und venv
- Optional: Telegram-Bot-Token und Chat-ID für Benachrichtigungen

## Installation

Im Repository-Root:

~~~bash
python --version
python -m venv .venv
~~~

Linux/macOS:

~~~bash
source .venv/bin/activate
~~~

Windows PowerShell:

~~~powershell
.venv\Scripts\Activate.ps1
~~~

Abhängigkeiten installieren und Tests ausführen:

~~~bash
pip install -r requirements.txt
pytest -v
~~~

## Telegram-Konfiguration

Der Alerter liest folgende Umgebungsvariablen:

~~~text
TELEGRAM_BOT_TOKEN=<bot-token>
TELEGRAM_CHAT_ID=<chat-id>
~~~

Die Werte nicht committen. Bei lokaler Entwicklung können sie in einer nicht versionierten .env-Datei abgelegt und vor dem Start in die Shell-Umgebung geladen werden. Die Anwendung lädt .env nicht automatisch.

Linux/macOS-Beispiel:

~~~bash
set -a
. ./.env
set +a
~~~

PowerShell-Beispiel:

~~~powershell
$env:TELEGRAM_BOT_TOKEN = "<bot-token>"
$env:TELEGRAM_CHAT_ID = "<chat-id>"
~~~

Ohne Credentials liefert send_finding False und sendet nichts.

## Datenbank

Standardpfad: data/soc.db. Die Datei und die SQLite-WAL-Dateien sind in .gitignore eingetragen. storage.db.init_db() legt Verzeichnis und Tabellen an; das Dashboard führt die Initialisierung beim Start aus.

## Dashboard

~~~bash
streamlit run dashboard/app.py
~~~

Das Dashboard ist aktuell eine lokale read-only Ansicht. Vor Remote-Betrieb muss eine geeignete Authentifizierung und Zugriffsbeschränkung ergänzt werden.


## Echter Collector-Dienst (Phase 9)

Der Linux-Collector verarbeitet Auth-/Syslog-Dateien. Er liest vollständige Zeilen binär, speichert Byte-Offsets und Dateigenerationen in SQLite und kann nach Neustarts fortsetzen. Der separate Windows-Collector ist im folgenden Abschnitt beschrieben.

Konfiguration anlegen:

~~~bash
cp config/sources.example.yaml config/sources.yaml
~~~

In `config/sources.yaml` mindestens `source_id` und `path` anpassen. Debian/Ubuntu nutzt typischerweise `/var/log/auth.log`, Fedora/RHEL typischerweise `/var/log/secure`. Nicht vorhandene, nicht lesbare oder nicht reguläre Dateien führen zu einem sichtbaren Poll-Fehler; in diesem Fall wird die Korrelation des gesamten Zyklus ausgelassen.

Ein einzelner Testlauf:

~~~bash
python scripts/run_collector.py --config config/sources.yaml --once
~~~

Dauerbetrieb:

~~~bash
python scripts/run_collector.py --config config/sources.yaml
~~~

Das Dashboard separat starten:

~~~bash
streamlit run dashboard/app.py
~~~

Die Dashboard-Seite „Systemstatus“ zeigt registrierte Quellen, zuletzt protokollierte Poll-Ergebnisse, Dateigenerationen und Cursor-Offsets. Die Oberfläche bleibt read-only und startet den Collector nicht selbst.

`config/sources.yaml` ist in `.gitignore` eingetragen und soll lokale Dateipfade nicht ins Repository schreiben. Das Beispiel `config/sources.example.yaml` enthält keine Zugangsdaten.

### Telegram

Telegram ist standardmäßig deaktiviert. Für einen bewusst aktivierten Best-Effort-Versand:
- `TELEGRAM_BOT_TOKEN` und `TELEGRAM_CHAT_ID` sicher als Umgebungsvariablen setzen.
- `telegram_alerts: true` in `config/sources.yaml` setzen.

Die Zustellung besitzt noch keine persistente Outbox und ist daher nicht Exactly-once. Ein Datenbank-Commit und ein externer Telegram-Versand können nicht atomar gekoppelt werden.


## SQLite-Backup, Prüfung und Wiederherstellung

Die SQLite-Datenbank verwendet WAL. Erstelle Backups daher mit der Online-Backup-API des Projekts, nicht mit einer einfachen Dateikopie:

~~~bash
python scripts/manage_db.py backup
python scripts/manage_db.py verify backups/soc-<zeitstempel>.sqlite3
python scripts/manage_db.py restore backups/soc-<zeitstempel>.sqlite3 --target data/soc-restored.db
~~~

Ohne `--output` legt `backup` ein zeitgestempeltes Backup unter `backups/` ab. `verify` kontrolliert SQLite-Integrität, Fremdschlüssel und die Kern-Tabellen. `restore` prüft das Backup erneut und erstellt eine konsistente Kopie ausschließlich an einem neuen, noch nicht existierenden Zielpfad. Bestehende Datenbankdateien werden nie überschrieben.

Die Wiederherstellung aktiviert die Kopie nicht automatisch. Vor einer späteren manuellen Umstellung müssen Collector und Dashboard beendet und der gewünschte Datenbankwechsel bewusst geplant werden. Backups enthalten sensible Sicherheitsereignisse und müssen entsprechend geschützt werden. Automatische Retention, Backup-Zeitplanung und eine externe Off-Host-Kopie sind weiterhin nicht implementiert.


## Windows Event Log Collector (erste Phase-10-Stufe)

Der Windows-Collector liest die lokalen Kanäle Security und System mit dem Windows-Bordmittel wevtutil.exe. Er normalisiert 4624/4625 (Anmeldungen), 4720 (Benutzerkonto), 4688 (Prozessstart), 7045 (Dienstinstallation) sowie 1102/104 als eigene `log_cleared`-Events. Ein geleertes Security-Protokoll erzeugt einen High-Severity-Hinweis; ein geleertes System-Protokoll einen Medium-Severity-Hinweis. Gespeichert werden bei diesen Ereignissen nur Event-ID und Kanal, keine Benutzer-/Domänen- oder Backup-Pfadwerte. Optional können PowerShell-Operational-Kanäle für Event 4104 ergänzt werden. CommandLine, ImagePath und ScriptBlockText werden absichtlich nicht in SQLite gespeichert; es bleiben nur reduzierte Metadaten erhalten.

### Automatische Windows-Installation per BAT

Im Repository-Ordner **START_MINISOC.bat doppelklicken**. Die BAT startet scripts/bootstrap_windows.ps1. Der Bootstrap prüft zunächst, ob Python 3.11, 3.12 oder 3.13 bereits verfügbar ist. Falls nicht, installiert er den offiziellen Python Install Manager über WinGet (Fallback: Python.org-AppInstaller) und lädt explizit Python 3.13 herunter. Danach startet er scripts/setup_windows.ps1.

Der Setup-Schritt erstellt oder aktualisiert .venv, installiert alle Abhängigkeiten, führt pytest -q über das gesamte Projekt aus und kompiliert alle Python-Module. Danach prüft er den Lesezugriff auf jeden aktivierten Windows-Kanal und führt einen echten Collector-Lauf mit --once aus. Bei einem Fehler bricht die Einrichtung ab und richtet keinen Autostart ein.

WinGet und der AppInstaller beziehen den Python Install Manager aus offiziellen Windows-/Python-Quellen. Der Installer braucht Internetzugriff. Die Python-Runtime-Version 3.13 ist absichtlich gewählt, weil sie in der Projekt-CI getestet ist.

Bei Erfolg wird eine Windows-Aufgabe namens MiniSOC-Start für das aktuell angemeldete Benutzerkonto registriert. Sie startet Collector und Dashboard bei der nächsten Anmeldung sowie unmittelbar nach der Installation. Die Aufgabe läuft mit normalen Benutzerrechten. Das Dashboard bindet ausschließlich an 127.0.0.1:8501.

Steuerung:

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop_mini_soc.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall_windows.ps1
~~~

Collector und Dashboard werden als getrennte, lang laufende Aufgaben MiniSOC-Collector und MiniSOC-Dashboard verwaltet. stop_mini_soc.ps1 stoppt beide Aufgaben. uninstall_windows.ps1 entfernt die Aufgaben und stoppt sie, lässt Repository und Datenbank aber bestehen. Laufzeitprotokolle liegen unter %LOCALAPPDATA%\MiniSOC\Runtime und werden je Komponente auf die letzten zehn Dateien begrenzt.

Der Installer fordert keine Administratorrechte an, ändert keine Firewall-Regeln und aktiviert keine Audit-Unterkategorien. Sind die Security/System-Leserechte nicht vorhanden, muss die Berechtigung gezielt eingerichtet werden; der Installer bricht zuvor ab. Der einmalige Testlauf speichert beim Erststart bis zu max_batch_records aktuelle Ereignisse pro aktiviertem Kanal in der lokalen SQLite-Datenbank. Optionale PowerShell- und Netzwerkereignisse bleiben standardmäßig deaktiviert.

Die Aufgabe startet nach der interaktiven Windows-Anmeldung dieses Benutzers. Ein echter Windows-Dienst vor der Anmeldung ist nicht Bestandteil dieser Version.

Der Collector nutzt einen persistenten Record-ID-Cursor pro Kanal. Beim ersten Start werden höchstens die neuesten konfigurierten `max_batch_records` gelesen; ältere Historie wird nicht vollständig nachgeladen. Später werden nur neuere Record IDs abgefragt. Wenn die erste noch verfügbare Record ID eine Lücke zum gespeicherten Cursor zeigt, wird eine Aufbewahrungslücke protokolliert. Ein beobachteter Rücksprung der Record ID startet eine neue Generation. Ein Log-Clear, bei dem sich die Record-ID nicht erkennbar zurücksetzt, kann mit dieser Cursor-Methode allein nicht in jedem Fall erkannt werden.

**Berechtigungen:** Der Windows-Benutzer muss die konfigurierten Kanäle lesen dürfen. Insbesondere der Kanal `Security` kann strengere lokale Berechtigungen verlangen. Falls ein Zugriff verweigert wird, den Collector nicht pauschal als Administrator betreiben; zuerst die Leseberechtigung für den benötigten Kanal prüfen. Ein fehlgeschlagener Kanalpoll verschiebt die Detection des gesamten Poll-Zyklus.

**Zusätzliche Prozess- und PowerShell-Ereignisse:** Für Event 4688 muss unter secpol.msc die Richtlinie **Erweiterte Überwachungsrichtlinie → Systemüberwachungsrichtlinien → Detaillierte Nachverfolgung → Prozesserstellung überwachen (Erfolg)** aktiviert sein. Die Erfassung der Kommandozeile ist nicht erforderlich und wird vom Collector nicht gespeichert. Event 7045 wird im System-Kanal protokolliert.

PowerShell Event 4104 ist optional und standardmäßig deaktiviert. Zum Aktivieren der Script-Block-Protokollierung kann ein Administrator in der Gruppenrichtlinie unter **Computerkonfiguration → Administrative Vorlagen → Windows-Komponenten → Windows PowerShell → Turn on PowerShell Script Block Logging** die Richtlinie aktivieren. Microsoft weist darauf hin, dass diese Protokollierung den Inhalt aller verarbeiteten Script-Blöcke in das Windows-Ereignisprotokoll schreibt und empfiehlt für nicht nur diagnostische Nutzung Protected Event Logging. Aktiviere sie daher nur bewusst auf einem eigenen/verwalteten Gerät und beachte, dass sensible Skriptinhalte im Windows-Log selbst vorhanden sein können. Mini-SOC speichert davon nur ScriptBlockId, Fragmentzähler und Textlänge.

Die optionale Quelle Microsoft-Windows-PowerShell/Operational deckt Windows PowerShell 5.1 ab; PowerShellCore/Operational ist für PowerShell 7 vorgesehen, sofern der Event-Provider registriert ist. Beide Quellen sind in der Beispielkonfiguration deaktiviert.

**Optional: blockierte Netzwerkverbindungen (Event 5157).** In Windows muss unter `secpol.msc` die erweiterte Überwachungsrichtlinie **Sicherheitsrichtlinien → Erweiterte Überwachungsrichtlinienkonfiguration → Systemüberwachungsrichtlinien → Objektzugriff → Verbindungsplattform überwachen (Fehler)** aktiviert sein (die genaue deutsche Beschriftung kann je nach Windows-Version leicht abweichen; englisch: *Audit Filtering Platform Connection – Failure*). Danach kann in `config/windows-sources.yaml` `collect_blocked_network_events: true` gesetzt werden. Diese Option erfasst ausschließlich blockierte Verbindungen aus dem Security-Kanal. Erlaubte Verbindungen (Event 5156) werden bewusst nicht gesammelt, da die Erfolgsprotokollierung sehr viele Ereignisse erzeugen kann. Mini-SOC speichert nur Programm-Basisname, Richtung, Protokoll und Endpunkte; vollständiger Programmpfad, Prozess-ID und Filterdetails werden verworfen. Die Option wirkt ab neu eintreffenden Ereignissen; bereits vom Cursor übersprungene Einträge werden nicht nachträglich eingelesen. Eine einzelne blockierte Verbindung erzeugt keinen Alarm. Erst 30 blockierte Verbindungen innerhalb von 60 Sekunden auf demselben Host lösen einen Low-Severity-Hinweis aus; auch dieser kann durch normale, wiederholte Firewall-Blocks entstehen und ist manuell einzuordnen. Aktiviere Audit-Einstellungen nur auf einem eigenen oder entsprechend verwalteten Gerät und nur, wenn du diese zusätzliche Protokollmenge möchtest. Siehe die Microsoft-Dokumentation zu [Event 5157](https://learn.microsoft.com/en-us/windows/security/threat-protection/auditing/event-5157) und zur [Audit Filtering Platform Connection](https://learn.microsoft.com/en-us/windows/security/threat-protection/auditing/audit-filtering-platform-connection).

Erfolgreiche Netzwerkverbindungen, Dateiänderungen und geplante Aufgaben fehlen weiterhin. Der Collector läuft derzeit als normaler Prozess im geöffneten Terminal, nicht als installierter Windows-Dienst. Der Vorab-Check und die CI ersetzen keinen Test auf deinem echten PC.

### Geführte Diagnose im Dashboard

Nach dem Start findest du unter **Einrichtung & Diagnose** einen lokalen Check:
- Die Datenbank, virtuelle Python-Umgebung und lokale Quellkonfiguration werden angezeigt.
- Auf Windows wird jeder aktivierte Event-Kanal einzeln mit einer read-only Abfrage geprüft. Maximal ein aktueller Datensatz je Kanal wird gelesen; es werden keine Events gespeichert und keine Cursor verändert.
- Bei fehlendem Zugriff steht der konkrete Kanal (z. B. `Security`) in der Tabelle. Der Installer ändert keine Windows-Berechtigungen und startet den Collector nicht pauschal als Administrator.
- Wenn ein Kanal eindeutig mit „Access is denied“ blockiert ist, bietet der Installer nach dem ersten Abbruch ausdrücklich einen eingeschränkten Modus an. Nur nach Eingabe von „j“ werden genau diese blockierten Kanäle deaktiviert. Die vorige Konfiguration wird vorher als zeitgestempeltes Backup gesichert. Andere Fehler und der Fall, dass kein Kanal lesbar bleibt, führen weiterhin zum Abbruch.
- Ohne den Security-Kanal fehlen Windows-Login-, Konto- und Security-Log-Erkennungen. Das ist kein vollwertiger Windows-Überwachungsmodus. Sobald die Leseberechtigung funktioniert, kann Security in `config/windows-sources.yaml` wieder mit `enabled: true` aktiviert werden.

### Dashboard-Aktualisierung und Datensicherung

Das Dashboard kann die Anzeige alle 10, 30 oder 60 Sekunden neu aus der SQLite-Datenbank laden. Das ist nur eine Aktualisierung der Ansicht und startet keinen Collector. Der Collector muss weiterhin als eigener Prozess bzw. Windows-Aufgabe laufen.

Im Bereich **Backup & Wiederherstellung** kann ein konsistentes SQLite-Online-Backup erstellt und geprüft werden. Eine Wiederherstellung erzeugt ausschließlich eine neue Datei unter `restores/`; die aktive Datenbank wird niemals automatisch ersetzt. Backups und wiederhergestellte Kopien enthalten sensible Sicherheitsereignisse und sind lokal zu schützen. Automatische Retention oder externe Sicherungsplanung sind nicht enthalten.
