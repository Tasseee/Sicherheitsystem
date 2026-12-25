Mini-SOC sammelt Authentifizierungsereignisse aus einem Heimnetzwerk und normalisiert sie in ein gemeinsames Event-Schema.
Regelbasierte Detectors erkennen auffällige Muster und erzeugen standardisierte Findings.
SQLite speichert Events und Findings; ein Streamlit-Dashboard und ein optionaler Telegram-Alerter stellen sie dar bzw. melden sie.

# Mini-SOC

## Schnellstart

~~~bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest -v
~~~

### Windows: Installation per Doppelklick

Im Repository-Ordner **START_MINISOC.bat doppelklicken**. Die BAT startet den automatischen Bootstrap. Wenn kein getestetes Python 3.11-3.13 verfügbar ist, lädt sie den offiziellen Python Install Manager und anschließend Python 3.13 herunter. Danach richtet sie die virtuelle Umgebung ein, installiert Abhängigkeiten, führt Tests und Compilation aus, prüft die Eventlog-Leserechte, macht einen echten einmaligen Collector-Lauf und aktiviert den Autostart für dein Windows-Konto.

Das Dashboard wird nach erfolgreicher Einrichtung unter http://127.0.0.1:8501 geöffnet. Python 3.13 wird bewusst verwendet, weil diese Version in der Projekt-CI getestet ist; neuere Python-Versionen werden nicht ungeprüft vorausgesetzt.

### Dashboard bedienen

- **Übersicht:** Momentaufnahme der zuletzt gespeicherten Events und Findings. Über „Automatische Aktualisierung“ kann die Anzeige alle 10, 30 oder 60 Sekunden neu aus der Datenbank geladen werden. Das startet keinen Collector; der Collector bleibt ein separater Prozess.
- **Einrichtung & Diagnose:** Prüft lokale Dateien und zeigt auf Windows für jeden aktivierten Event-Kanal getrennt, ob der aktuelle Benutzer ihn lesen kann. Der Check liest maximal einen Datensatz pro Kanal, speichert keine Daten und verändert keine Berechtigungen. Wird ein Kanal eindeutig mit „Access is denied“ blockiert, kann der Installer nach ausdrücklicher Bestätigung in einem eingeschränkten Modus fortfahren; die vorherige Konfiguration wird gesichert und die fehlenden Erkennungen werden ausdrücklich angezeigt.
- **Alarmzentrale / Event-Explorer:** Findings und Events lassen sich filtern und als CSV exportieren. Rohlogs werden nicht in den CSV-Export aufgenommen; im Explorer bleiben sie separat und bewusst aufklappbar.
- **Systemstatus:** Unterscheidet vorhandene Module von protokolliertem Collector-Betrieb. Eine vorhandene Komponente wird nicht automatisch als laufender Prozess dargestellt.
- **Backup & Wiederherstellung:** Erstellt ein geprüftes SQLite-Online-Backup. Die Wiederherstellung wird immer in eine neue Datei geschrieben und ersetzt niemals automatisch die aktive Datenbank.

Das Dashboard bleibt lokal. Automatische Datenbereinigung, externe Backup-Aufbewahrung, Isolation-Forest-Auswertung im Collector und vollständige Datei-/Netzwerk-Telemetrie sind noch nicht Bestandteil dieser Version.

**Steuerung:**

~~~powershell
# Mini-SOC stoppen
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop_mini_soc.ps1

# Autostart entfernen und Mini-SOC stoppen (Datenbank bleibt erhalten)
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall_windows.ps1
~~~

Die Installation benötigt normalen Netzwerkzugriff für pip. Sie fordert keine pauschalen Administratorrechte an, ändert keine Firewall-Regeln und aktiviert keine optionalen Audit-Richtlinien. Wenn Windows das Lesen des Security-Kanals verweigert, bricht der Installer vor der Autostart-Einrichtung ab und zeigt den betroffenen Kanal. Der einmalige Collector-Lauf kann beim ersten Start bis zu 100 aktuelle Events pro Kanal in data/soc.db speichern. Die beiden Aufgaben werden separat durch den Windows-Aufgabenplaner verwaltet. Logs liegen unter %LOCALAPPDATA%\MiniSOC\Runtime.

Die automatische Aufgabe läuft im Kontext deines Benutzers und startet nach der Anmeldung, nicht vor der Windows-Anmeldung. Der CI-Test prüft die PowerShell-Syntax und die Windows-Collector-Tests; die Berechtigungen und tatsächliche Ereignisverfügbarkeit auf deinem PC werden erst durch den Installationslauf geprüft.

### Echte Logquelle einrichten (Linux)

1. Konfiguration kopieren und Pfad anpassen:

~~~bash
cp config/sources.example.yaml config/sources.yaml
nano config/sources.yaml
~~~

Debian/Ubuntu verwendet normalerweise `/var/log/auth.log`; Fedora/RHEL normalerweise `/var/log/secure`. Die Rotation `.1` bis `.10` wird standardmäßig erkannt. Nur lesbare Logdateien eintragen.

2. Prüfen, ob der Collector einmal lesen und korrelieren kann:

~~~bash
python scripts/run_collector.py --config config/sources.yaml --once
~~~

3. Den Collector-Dienst in einem Terminal dauerhaft starten:

~~~bash
python scripts/run_collector.py --config config/sources.yaml
~~~

4. Das Dashboard in einem zweiten Terminal starten:

~~~bash
streamlit run dashboard/app.py
~~~

Die Oberfläche zeigt nur tatsächlich gespeicherte Events, Findings und Collector-Aktivitäten. Sie enthält keinen Demo-Modus. Der Collector-Dienst muss separat laufen; das Dashboard startet ihn nicht selbst.

**Dateirechte:** Unter Debian/Ubuntu ist `/var/log/auth.log` häufig für die Gruppe `adm` lesbar. Prüfe zuerst die Dateirechte. Falls nötig, kann ein Administrator den lokalen Benutzer der passenden Log-Lesegruppe hinzufügen; danach neu anmelden. Starte nicht pauschal das gesamte Mini-SOC als root.

Der Telegram-Versand ist standardmäßig deaktiviert. Für optionale Benachrichtigungen müssen `TELEGRAM_BOT_TOKEN` und `TELEGRAM_CHAT_ID` in der Umgebung gesetzt und `telegram_alerts: true` in der lokalen `config/sources.yaml` aktiviert werden. Ohne diese bewusste Aktivierung wird keine Nachricht versendet.

Dokumentation: docs/SETUP.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md, docs/ROADMAP.md, docs/AGENT_ROLES.md, docs/DECISIONS.md, docs/TEST_SCENARIOS.md, docs/CRITIQUE.md und docs/REVIEW.md.


## Eingebaute Detection-Regeln

Die aktuelle YAML-Regeldatei enthält zehn Linux- und acht Windows-Regeln:

| Regel | Erkennung | Standardfenster / Schwelle |
|---|---|---|
| ssh_bruteforce | Viele SSH-Fehlversuche von derselben IP | 5 in 60 Sekunden |
| distributed_ssh_failures | Fehlversuche gegen dasselbe Konto aus mehreren Quellen | 6 aus mindestens 3 IPs in 300 Sekunden |
| password_spray_from_source | Eine Quelle probiert viele Benutzernamen | 8 gegen mindestens 5 Benutzer in 300 Sekunden |
| repeated_failures_same_account | Wiederholte Fehlversuche gegen ein Konto | 8 in 300 Sekunden |
| multiple_user_accounts_created | Mehrere neue Konten auf einem Host | 3 in 600 Sekunden |
| user_account_created | Einzelne Benutzeranlage | jedes Event |
| sudo_command_burst | Häufige sudo-Aktionen desselben Benutzers | 5 in 300 Sekunden |
| repeated_external_root_logins | Wiederholte externe Root-Logins derselben IP | 3 in 300 Sekunden |
| root_login_external | Einzelner externer Root-Login | jedes Event |
| single_failed_login | Low-Severity-Baseline für nicht anderweitig abgedeckte Fehlversuche | jedes verbleibende Event |
| windows_service_installed | Neuer Windows-Dienst registriert | jedes Event |
| windows_powershell_script_block_burst | Hohe Rate von PowerShell-Script-Block-Fragmenten | 30 in 60 Sekunden |
| windows_blocked_connection_burst | Häufung blockierter Netzwerkverbindungen auf einem Host (Low Severity) | 30 in 60 Sekunden |
| windows_security_log_cleared | Security-Protokoll geleert | jedes Event (High) |
| windows_system_log_cleared | System-Protokoll geleert | jedes Event (Medium) |

Die Schwellen sind konfigurierbare Startwerte für ein Heimnetz und keine universellen Grenzwerte. Die Erkennung nutzt nur Felder, die im aktuellen Event-Vertrag vorhanden sind; sie interpretiert beispielsweise noch keine einzelnen sudo-Befehle. Die Regeln ersetzen keine vollständige Endpoint-Erkennung.


## SQLite-Backup und Wiederherstellung

Die Datenbank läuft im WAL-Modus. Für konsistente Sicherungen wird deshalb die SQLite-Online-Backup-API verwendet und nicht nur die Datei `data/soc.db` kopiert.

~~~bash
# Datenbank sichern (Standardziel: backups/soc-<UTC-Zeitstempel>.sqlite3)
python scripts/manage_db.py backup

# Backup prüfen
python scripts/manage_db.py verify backups/soc-<zeitstempel>.sqlite3

# In einen neuen Pfad wiederherstellen (vorhandene Dateien werden nie überschrieben)
python scripts/manage_db.py restore backups/soc-<zeitstempel>.sqlite3 --target data/soc-restored.db
~~~

Die Wiederherstellung erstellt absichtlich nur eine geprüfte Kopie an einem neuen Zielpfad. Sie ersetzt nicht automatisch die aktive Datenbank. Backups enthalten sensible Authentifizierungs- und Kontometadaten: Das Verzeichnis `backups/` ist deshalb von Git ausgeschlossen und sollte zusätzlich durch passende Dateisystemrechte und eine getrennte, geschützte Sicherung geschützt werden. Automatische Zeitplanung, Aufbewahrung und Off-Host-Backups sind nicht enthalten.


## Windows Event Log Collector (erste Phase-10-Stufe)

In PowerShell:

~~~powershell
Copy-Item config/windows-sources.example.yaml config/windows-sources.yaml
python scripts/run_windows_collector.py --config config/windows-sources.yaml --once
python scripts/run_windows_collector.py --config config/windows-sources.yaml
~~~

Das liest die Windows-Kanäle Security und System. Normalisiert werden 4624/4625 (Anmeldungen), 4720 (neue Konten), 4688 (Prozessstarts) und 7045 (Dienstinstallationen). PowerShell 4104 ist über die optionalen, standardmäßig deaktivierten Quellen Microsoft-Windows-PowerShell/Operational oder PowerShellCore/Operational verfügbar. Optional lassen sich blockierte Netzwerkverbindungen (Event 5157) mit `collect_blocked_network_events: true` erfassen; diese Option ist standardmäßig deaktiviert und liest keine erlaubten Verbindungen (5156). Der erste Start liest maximal die neuesten max_batch_records pro Kanal; nachfolgende Polls verwenden einen persistenten Record-ID-Cursor. Das Dashboard läuft separat mit streamlit run dashboard/app.py.

CommandLine, ImagePath und ScriptBlockText werden aus Datenschutzgründen nicht in SQLite gespeichert. Script-Block-Logging muss bewusst separat aktiviert werden und kann sensible Skriptinhalte im Windows-eigenen Event Log ablegen; die Beispielquellen bleiben deshalb deaktiviert. Die Netzwerkoption verarbeitet nur blockierte Verbindungen und speichert keinen vollständigen Programmpfad oder Prozess-ID.

Der Zugriff auf den Security-Kanal kann besondere Leserechte erfordern. Die Einrichtung ist noch kein vollständiger Endpoint-Monitor: Prozess-, Netzwerk- und Datei-Telemetrie fehlen. Auf dem echten Ziel-PC muss der Collector noch separat validiert werden.
