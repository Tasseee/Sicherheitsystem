# Mini-SOC – Interface-Vertrag

Version: 1.4 – additive Windows-Actions für blockierte Verbindungen und geleerte Ereignisprotokolle; umgesetzt durch src/normalizer/schema.py.

## Event-Schema

**Producer:** Normalizer. **Consumer:** Storage und Detectors.

| Feld | Typ | Pflicht | Bedeutung |
|---|---|---:|---|
| id | str | Ja | UUID Version 4 |
| timestamp | str | Ja | ISO-8601 mit explizitem Zeitzonenoffset |
| source | str | Ja | Quelle, z. B. ssh |
| host | str | Ja | Hostname aus dem Log |
| action | str | Ja | Wert aus EventAction |
| raw | str | Ja | Quellzeile oder datenschutzreduzierte Quellmetadaten ohne Zeilenabschluss |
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
- process_start
- powershell_process_start
- powershell_script_block
- service_installed
- network_connection_blocked
- log_cleared
- unknown

Für Windows-Prozess-, PowerShell- und Dienst-Ereignisse enthält das Feld **raw** bewusst nur reduzierte Metadaten. CommandLine, ImagePath und ScriptBlockText werden nicht persistiert, da sie Tokens, Skriptinhalte oder personenbezogene Daten enthalten können. Für das optionale Event 5157 werden nur Programm-Basisname, Richtung, Protokoll und Endpunkte persistiert; vollständiger Programmpfad, Prozess-ID und Filterdetails bleiben außen vor. Windows-Log-Clear-Events 1102 (Security) und 104 (System) werden als `log_cleared` klassifiziert; gespeicherte Rohmetadaten enthalten nur Event-ID und Kanal, keine Benutzer-, Domänen- oder Backup-Pfadfelder.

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


## Detection-Regelvertrag (ADR-006)

YAML-Regeln verwenden stabile, eindeutige IDs; die Engine verlangt keine fest codierte Liste von Regel-IDs. Zulässige optionale Felder:

| Feld | Bedeutung |
|---|---|
| match / exclude | Feldwerte, die ein Event erfüllen bzw. ausschließen muss |
| threshold | Mindestzahl passender Events im Zeitfenster |
| window_seconds | Länge des gleitenden Zeitfensters in Sekunden |
| group_by | Gruppierung, z. B. src_ip für Brute-Force oder user für verteilte Versuche |
| distinct_by / min_distinct | Mindestanzahl unterschiedlicher Werte innerhalb desselben Fensters |
| suppress_if_matched_by | IDs vorher definierter Regeln; Events, die zu einem Finding dieser Regel beigetragen haben, werden in der nachfolgenden Regel ausgelassen |

Die Engine fasst überlappende qualifizierende Fenster innerhalb eines Gruppen-Bursts zu einem Finding zusammen. Fehlende Gruppierungswerte (z. B. src_ip=null) bilden keine gemeinsame Null-Gruppe. Events mit ungültigem Zeitstempel werden protokolliert und für die Auswertung übersprungen.

Die eingebaute Regel distributed_ssh_failures gruppiert fehlgeschlagene Logins nach Benutzer und löst bei mindestens sechs Events von mindestens drei unterschiedlichen Quell-IPs innerhalb von 300 Sekunden aus. Die Low-Baseline single_failed_login unterdrückt Events, die bereits von einem höher priorisierten Finding erfasst wurden.

Die Zusammenfassung ist auf einen evaluate-Aufruf begrenzt. Persistente Deduplizierung über mehrere Prozessläufe benötigt weiterhin einen Scheduler-/Storage-Cursor und einen stabilen Idempotenzschlüssel.


## Phase-7-Regelbestand

Die mitgelieferte `src/detectors/rules.yaml` enthält zehn Regeln. Sechs Regeln wurden in Phase 7 ergänzt:

| Regel-ID | Ereignis / Gruppe | Schwellwert | Severity |
|---|---|---:|---|
| password_spray_from_source | login_failed, Gruppierung src_ip, mindestens 5 unterschiedliche user | 8 / 300 s | high |
| repeated_failures_same_account | login_failed, Gruppierung user | 8 / 300 s | medium |
| multiple_user_accounts_created | user_added, Gruppierung host | 3 / 600 s | high |
| user_account_created | user_added, Gruppierung id | 1 | medium |
| sudo_command_burst | sudo_command, Gruppierung user | 5 / 300 s | medium |
| repeated_external_root_logins | login_success + user=root + globale src_ip | 3 / 300 s je IP | high |

Die Reihenfolge der YAML-Regeln ist fachlich relevant: `suppress_if_matched_by` darf nur zuvor definierte Regeln referenzieren. Sammel-Findings unterdrücken passende Einzel-/Baseline-Meldungen für dieselben Event-Indizes innerhalb eines `evaluate`-Aufrufs. Das ist keine persistente Deduplizierung über mehrere Läufe.


## Ergänzungen zum Detection-Regelvertrag (ADR-008)

- Ein Event muss vor der Auswertung dem vollständigen Event-Contract entsprechen. Nicht valide Events werden mit einer Warnung übersprungen; sie dürfen gültige Events im selben Batch nicht blockieren.
- Innerhalb eines evaluate-Aufrufs zählt eine Event-ID höchstens einmal. Das verhindert Mehrfachzählung desselben kanonischen Events im selben Batch. Die Deduplizierung ist nicht persistent und erkennt keine erneute Normalisierung identischer Rohzeilen mit neu erzeugter UUID.
- Bei einer Regel mit distinct_by muss jedes gezählte Event einen nicht-leeren String für dieses Feld besitzen. Events ohne diesen Wert zählen weder zur Event-Schwelle noch zur Anzahl unterschiedlicher Werte.
- group_by und distinct_by müssen verschieden sein. Dieselbe Gruppierungs- und Distinct-Dimension ist fachlich unmöglich, weil eine Gruppe dann nicht mehrere unterschiedliche Werte enthalten kann.
- suppress_if_matched_by ist für echte Detail-/Baseline-Duplikate vorgesehen. Unabhängige Erkennungsdimensionen (z. B. Password-Spray nach Quell-IP und verteilte Fehlversuche nach Konto) dürfen einander nicht pauschal unterdrücken.


### Suppression fachlich begrenzen

`suppress_if_matched_by` wirkt auf Event-ID/Index-Ebene: Alle Events, die in einem Finding einer früheren Regel abgedeckt wurden, werden der nachfolgenden Regel nicht mehr angeboten. Das ist nur für fachlich redundante Meldungen vorgesehen (z. B. Einzel-Baseline bei einem Sammel-Finding). Regeln mit eigenständigen Gruppierungsdimensionen – etwa Quell-IP-Bruteforce und Konto-weite Fehlversuche – dürfen sich nicht pauschal unterdrücken, weil ein Teilcluster sonst einen anderen qualifizierenden Vorfall verhindern kann.

Fehlende oder leere Gruppierungswerte bilden keine gemeinsame Null-Gruppe. Solche Events werden für die jeweilige gruppierte Regel ausgelassen; unabhängige Event-ID-basierte Baseline-Regeln können sie weiterhin einzeln sichtbar machen.
