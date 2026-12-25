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

Der persistente Collector verarbeitet derzeit Linux-Auth-/Syslog-Dateien. Er liest vollständige Zeilen binär, speichert Byte-Offsets und Dateigenerationen in SQLite und kann nach Neustarts fortsetzen. Er überwacht noch keine Prozesse, Netzwerkverbindungen oder Windows Event Logs.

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
