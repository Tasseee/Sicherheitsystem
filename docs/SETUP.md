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
