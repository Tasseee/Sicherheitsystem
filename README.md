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


## Eingebaute Detection-Regeln

Die aktuelle YAML-Regeldatei enthält zehn validierte Regeln:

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

Die Schwellen sind konfigurierbare Startwerte für ein Heimnetz und keine universellen Grenzwerte. Die Erkennung nutzt nur Felder, die im aktuellen Event-Vertrag vorhanden sind; sie interpretiert beispielsweise noch keine einzelnen sudo-Befehle. Die Regeln ersetzen keine vollständige Endpoint-Erkennung.
