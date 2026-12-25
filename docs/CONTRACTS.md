# Mini-SOC – Interface-Vertrag

Version: 1.1 – umgesetzt durch die Datamodelle in src/normalizer/schema.py.

## Event-Schema

**Producer:** Normalizer. **Consumer:** Storage und Detectors.

| Feld | Typ | Pflicht | Bedeutung |
|---|---|---:|---|
| id | str | Ja | UUID Version 4 |
| timestamp | str | Ja | ISO-8601 mit explizitem Zeitzonenoffset |
| source | str | Ja | Quelle, z. B. ssh |
| host | str | Ja | Hostname aus dem Log |
| action | str | Ja | Wert aus EventAction |
| raw | str | Ja | Ursprüngliche Logzeile ohne Zeilenabschluss |
| user | Optional[str] | Nein | Betroffener Benutzer oder null |
| src_ip | Optional[str] | Nein | Quell-IP oder null |

Beispiel:

~~~json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "timestamp": "2025-12-25T14:03:22+00:00",
  "source": "ssh",
  "host": "mein-pc",
  "action": "login_failed",
  "raw": "Failed password for root from 1.2.3.4 port 22 ssh2",
  "user": "root",
  "src_ip": "1.2.3.4"
}
~~~

user und src_ip dürfen fehlen oder null sein. id muss UUIDv4 sein. timestamp muss parsebar und zeitzonenbewusst sein.

### Action-Enum

EventAction erlaubt exakt:

- login_success
- login_failed
- sudo_command
- user_added
- unknown

Interne Parserergebnisse werden vor der Ausgabe auf diese Werte abgebildet. invalid_user ist kein kanonischer Action-Wert.

## Finding-Schema

**Producer:** Detectors. **Consumer:** Storage, Alerter und Dashboard.

| Feld | Typ | Pflicht | Bedeutung |
|---|---|---:|---|
| rule_id | str | Ja | Stabile Regelkennung |
| detected_at | str | Ja | ISO-8601 mit Offset |
| severity | str | Ja | Wert aus Severity |
| description | str | Ja | Menschlich lesbare Beschreibung |
| event_count | int | Ja | Positive Anzahl auslösender Events |

Beispiel:

~~~json
{
  "rule_id": "ssh_bruteforce",
  "detected_at": "2025-12-25T14:04:00+00:00",
  "severity": "high",
  "description": "Mehrere fehlgeschlagene SSH-Anmeldungen erkannt.",
  "event_count": 5
}
~~~

### Severity-Enum

Severity erlaubt exakt low, medium, high und critical.

## Modulverantwortlichkeiten und öffentliche Interfaces

| Modul / Datei | Verantwortung | Öffentliche Funktionen / Typen |
|---|---|---|
| collector/auth_log.py | Letzte Logzeilen lesen | read_last_lines(path: str, n: int) -> list[str] |
| normalizer/schema.py | Kanonische Modelle und Enums | Event, Finding, EventAction, Severity; to_dict(), from_dict(), validate() |
| normalizer/ssh.py | Syslog-/SSH-/sudo-/useradd-Parsing | parse_line(line, source="ssh"), parse_lines(lines, source="ssh"), SYSLOG_RE |
| storage/models.py | SQLite-Tabellendefinitionen | SCHEMA_STATEMENTS |
| storage/db.py | Persistenz | init_db(), insert_event(), insert_finding(), get_recent_events(), get_recent_findings() |
| detectors/engine.py | Regeln laden und auswerten | load_rules(path), evaluate(events, rules), _matches(event, match, exclude) |
| alerter/telegram.py | Telegram-Ausgabe | format_finding(finding), send_finding(finding, token=None, chat_id=None, timeout=10) |
| dashboard/app.py | Read-only Anzeige | Streamlit-App mit Event-/Finding-Tabellen und Severity-Filter |

## Fehlerverhalten

- Ungültige Event-/Finding-Felder führen bei validate() zu ValueError.
- Unbekannte oder nicht parsebare Logzeilen werden als action="unknown" repräsentiert.
- Storage bindet SQL-Werte parametrisiert und validiert Action, Severity und Zeitstempel vor dem Speichern.
- send_finding liefert False, wenn Credentials fehlen oder die Zustellung fehlschlägt. Secrets werden nicht in Logs ausgegeben.


## Parser-Eingangsgrenzen (ADR-005)

- parse_line akzeptiert ausschließlich Strings; parse_lines weist nicht-string Eingaben mit TypeError zurück.
- Einzelne Logzeilen werden auf 65.536 Unicode-Zeichen begrenzt. Überschreitungen ergeben action="unknown"; das Feld raw wird mit ...[truncated] auf dieselbe Grenze begrenzt.
- Ungültige RFC3164-Kalender-/Uhrzeitwerte werden als unknown abgebildet und dürfen keinen Parser-Abbruch auslösen.
- SSH-Quelladressen müssen gültige IPv4-/IPv6-Adressen sein; Ports müssen im Bereich 1–65535 liegen.
- Hostnamen und Benutzernamen mit Unicode-Steuer-/Format-/Surrogatzeichen oder über der Feldlänge werden nicht als authentifizierte Identität klassifiziert.
- Eingebettete Zeilenumbrüche erfüllen nicht das einzelne Syslog-Zeilenformat und werden als unknown behandelt.
- RFC3164-Jahr und -Zeitzone bleiben heuristisch: Der aktuelle Parser nimmt UTC an und kann das Jahr nicht aus dem Log selbst beweisen.


### Collector-Eingangsgrenze

Der Collector verwendet dieselbe Konstante MAX_LOG_LINE_LENGTH (65.536 Unicode-Zeichen) wie der Normalizer. Er liest eine Zeile in begrenzten Chunks, verwirft den Rest einer überlangen Zeile und liefert einen gekürzten Rohtext mit dem Marker ...[truncated]. Die nächste Logzeile wird anschließend normal gelesen.
