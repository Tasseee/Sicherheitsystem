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

Dashboard: streamlit run dashboard/app.py

Dokumentation: docs/SETUP.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md, docs/ROADMAP.md, docs/AGENT_ROLES.md, docs/DECISIONS.md, docs/TEST_SCENARIOS.md, docs/CRITIQUE.md und docs/REVIEW.md.

Der Telegram-Alerter liest TELEGRAM_BOT_TOKEN und TELEGRAM_CHAT_ID aus der Umgebung. Ohne diese Werte sendet er keine Nachrichten.
