# Mini-SOC – Interface-Vertrag

Version: 1.0  
Status: verbindliche gemeinsame Schnittstelle für Normalizer, Storage, Detectors, Alerter und Dashboard.

Dieser Vertrag definiert die kanonischen JSON-Datenstrukturen. Änderungen an Feldnamen, Pflichtfeldern oder Enum-Werten erfordern eine versionierte Vertragsänderung.

## 1. Event-Schema

**Producer:** Normalizer  
**Consumer:** Storage und Detectors

Ein Event besitzt exakt die unten definierten Felder. `user` und `src_ip` sind optional; sie dürfen fehlen oder den JSON-Wert `null` enthalten. Zusätzliche Felder gehören nicht zum kanonischen Event.

| Feld | Typ | Pflicht | Bedeutung |
|---|---|---:|---|
| `id` | `string` | Ja | Eindeutige UUID Version 4 |
| `timestamp` | `string` | Ja | ISO-8601-Zeitstempel mit Zeitzonenoffset |
| `source` | `string` | Ja | Herkunft, z. B. `ssh` |
| `host` | `string` | Ja | Hostname des Systems, von dem das Ereignis stammt |
| `user` | `string \| null` | Nein | Betroffener Benutzer, sofern bekannt |
| `src_ip` | `string \| null` | Nein | Quell-IP-Adresse, sofern vorhanden |
| `action` | `Action` | Ja | Einer der unten definierten Enum-Werte |
| `raw` | `string` | Ja | Originale Log-Zeile ohne abschließenden Zeilenumbruch |

### Kanonisches Beispiel

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "timestamp": "2025-12-25T14:03:22+00:00",
  "source": "ssh",
  "host": "mein-pc",
  "user": "root",
  "src_ip": "1.2.3.4",
  "action": "login_failed",
  "raw": "<original log line>"
}
```

### Event-Regeln

- `id` wird beim Normalisieren als UUIDv4 erzeugt.
- `timestamp` muss ein gültiger ISO-8601-Zeitstempel mit Offset sein. Naive Zeitstempel ohne Zeitzone sind ungültig.
- `source` bezeichnet den fachlichen Eingangsweg; für den vorhandenen SSH-Collector lautet der Wert `ssh`.
- Nicht verfügbare optionale Werte werden weggelassen oder als `null` serialisiert.
- `raw` enthält die ursprüngliche Eingabezeile; Parser-Metadaten wie PID oder Quellport werden nicht als zusätzliche Event-Felder ergänzt.

## 2. Action-Enum

Zulässige Werte für `action`:

| Wert | Bedeutung |
|---|---|
| `login_success` | Erfolgreiche Anmeldung |
| `login_failed` | Fehlgeschlagene Anmeldung |
| `sudo_command` | Ausführung eines sudo-Befehls |
| `user_added` | Benutzerkonto wurde hinzugefügt |
| `unknown` | Ereignis konnte keiner unterstützten Aktion zugeordnet werden |

Andere Werte sind ungültig. Insbesondere ist `invalid_user` kein kanonischer Action-Wert.

### Mapping des vorhandenen SSH-Collectors

Der Collector liefert intern ein `AuthEvent`, nicht direkt das kanonische Event. Der Normalizer übernimmt folgende Zuordnung:

| Collector-`event_type` | Event-`action` |
|---|---|
| `login_success` | `login_success` |
| `login_failed` | `login_failed` |
| `invalid_user` | `login_failed` |
| `unknown` | `unknown` |

Damit bleibt das Action-Enum geschlossen. Weitere Quellen können `sudo_command` und `user_added` erzeugen.

## 3. Finding-Schema

**Producer:** Detectors  
**Consumer:** Storage, Alerter und Dashboard

Ein Finding besitzt exakt die folgenden fünf Felder. Zusätzliche Felder sind in Version 1.0 nicht Teil des Vertrags.

| Feld | Typ | Pflicht | Bedeutung |
|---|---|---:|---|
| `rule_id` | `string` | Ja | Stabile Kennung der auslösenden Erkennungsregel |
| `detected_at` | `string` | Ja | ISO-8601-Zeitpunkt mit Zeitzonenoffset |
| `severity` | `Severity` | Ja | Einer der unten definierten Enum-Werte |
| `description` | `string` | Ja | Menschlich lesbare Beschreibung des Befunds |
| `event_count` | `integer` | Ja | Anzahl der zur Erkennung gehörenden Events; mindestens 1 |

### Kanonisches Beispiel

```json
{
  "rule_id": "ssh_bruteforce",
  "detected_at": "2025-12-25T14:04:00+00:00",
  "severity": "high",
  "description": "Mehrere fehlgeschlagene SSH-Anmeldungen erkannt.",
  "event_count": 5
}
```

### Finding-Regeln

- `rule_id` bleibt für dieselbe Erkennungsregel stabil.
- `detected_at` muss ein gültiger ISO-8601-Zeitstempel mit Offset sein.
- `event_count` ist eine positive Ganzzahl.
- Die fünf Felder oben bilden das vollständige Finding-Schema. Event-IDs oder weitere Metadaten werden in Version 1.0 nicht angehängt.

## 4. Severity-Enum

Zulässige Werte für `severity`:

| Wert | Bedeutung |
|---|---|
| `low` | Geringe Relevanz |
| `medium` | Mittlere Relevanz |
| `high` | Hohe Relevanz |
| `critical` | Kritische Relevanz |

Andere Werte sind ungültig.

## 5. Validierung und Zeitformat

- Producer erzeugen ausschließlich Objekte gemäß den oben genannten Schemas.
- Consumer dürfen keine unbekannten Enum-Werte voraussetzen oder stillschweigend in andere Werte umwandeln.
- Vertragsvalidierung schlägt bei fehlenden Pflichtfeldern, ungültigen Typen, ungültigen Enum-Werten, zusätzlichen Feldern oder Zeitstempeln ohne Offset mit einem Validierungsfehler fehl.
- Bei optionalen Event-Feldern werden sowohl fehlende Schlüssel als auch `null` akzeptiert.
- Der Zeitstempel wird als ISO-8601-String mit explizitem Offset serialisiert, z. B. `2025-12-25T14:03:22+00:00`.

## 6. Modul-Verantwortlichkeiten und Dateibesitz

Die folgenden Pfade sind die vereinbarten Modulziele. Bereits vorhandene Dateien sind als solche gekennzeichnet; die übrigen werden in den jeweiligen Implementierungsphasen angelegt.

| Datei | Modul / Verantwortung | Owner |
|---|---|---|
| `src/mini_soc/contracts.py` | Kanonische Typen `Event`, `Finding`, `Action`, `Severity` und Schema-Validierung | Architekt |
| `src/mini_soc/collector/auth.py` | Syslog-/SSH-Zeilen einlesen und in interne `AuthEvent`-Objekte parsen; **existiert bereits** | Bauarbeiter Core |
| `src/mini_soc/normalizer/auth.py` | `AuthEvent` in das kanonische Event-Schema überführen, UUIDv4 erzeugen und Zeitstempel vervollständigen | Bauarbeiter Core |
| `src/mini_soc/storage/repository.py` | Events und Findings speichern und gefiltert abfragen | Bauarbeiter Core |
| `src/mini_soc/detectors/ssh_bruteforce.py` | SSH-Ereignisse nach Brute-Force-Regeln auswerten und Findings erzeugen | Bauarbeiter Features |
| `src/mini_soc/alerter/dispatcher.py` | Findings an konfigurierte Benachrichtigungskanäle weiterleiten | Bauarbeiter Features |
| `src/mini_soc/dashboard/queries.py` | Read-only-Abfragen für Findings im Dashboard bereitstellen | Bauarbeiter Features |
| `docs/CONTRACTS.md` | Verbindliche Daten- und Interface-Verträge pflegen | Architekt |
| `ARCHITECTURE.md` | Komponenten und Datenfluss dokumentieren | Architekt |
| `ROADMAP.md` | Phasen, Deliverables und Status nachhalten | Bauleiter |

## 7. Öffentliche Python-Interfaces

Die folgenden Signaturen sind die Modulverträge. Sie beschreiben die öffentliche API; sie sind keine Aussage, dass alle genannten Module bereits implementiert sind.

### 7.1 Kanonische Verträge – `contracts.py`

```python
class Action(str, Enum):
    LOGIN_SUCCESS = "login_success"
    LOGIN_FAILED = "login_failed"
    SUDO_COMMAND = "sudo_command"
    USER_ADDED = "user_added"
    UNKNOWN = "unknown"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Event(TypedDict):
    id: str
    timestamp: str
    source: str
    host: str
    user: NotRequired[str | None]
    src_ip: NotRequired[str | None]
    action: Action
    raw: str


class Finding(TypedDict):
    rule_id: str
    detected_at: str
    severity: Severity
    description: str
    event_count: int


def validate_event(payload: Mapping[str, object]) -> Event: ...
def validate_finding(payload: Mapping[str, object]) -> Finding: ...
```

**Ein-/Ausgabe:** Die Validatoren nehmen ein dekodiertes JSON-Objekt entgegen und geben ein typisiertes, vertragskonformes Objekt zurück. Bei Schema-Verstößen lösen sie `ValueError` aus.

### 7.2 Collector – `collector/auth.py`

```python
def parse_syslog_line(line: str) -> Optional[dict]: ...
def classify_ssh_message(message: str) -> dict: ...
def parse_line(line: str) -> Optional[AuthEvent]: ...
def collect_from_lines(lines: Iterator[str]) -> Iterator[AuthEvent]: ...
def collect_from_file(path: Path) -> Iterator[AuthEvent]: ...
def count_unparseable(lines: Iterator[str]) -> int: ...
```

**Ein-/Ausgabe:** Die Parser nehmen Log-Zeilen entgegen. `parse_line` liefert ein internes `AuthEvent` oder `None`; die Collector-Funktionen liefern Events iterativ. `count_unparseable` zählt nicht-leere, nicht parsebare Zeilen und verbraucht den übergebenen Iterator.

### 7.3 Normalizer – `normalizer/auth.py`

```python
def normalize_auth_event(
    event: AuthEvent, *, year: int, timezone: tzinfo
) -> Event: ...

def normalize_auth_lines(
    lines: Iterable[str], *, year: int, timezone: tzinfo
) -> Iterator[Event]: ...
```

**Ein-/Ausgabe:** Der Normalizer nimmt interne Collector-Events bzw. Log-Zeilen entgegen und liefert kanonische Events. Das fehlende Jahr und die Zeitzone des Syslog-Zeitstempels werden explizit übergeben; der Normalizer erzeugt `id` als UUIDv4.

### 7.4 Storage – `storage/repository.py`

```python
def save_event(event: Event) -> None: ...

def query_events(
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    actions: Collection[Action] | None = None,
    limit: int = 1000,
) -> list[Event]: ...

def save_finding(finding: Finding) -> None: ...

def query_findings(
    *,
    since: datetime | None = None,
    severities: Collection[Severity] | None = None,
    limit: int = 100,
) -> list[Finding]: ...
```

**Ein-/Ausgabe:** Storage nimmt validierte Events und Findings zur Persistierung entgegen. Abfragen liefern typisierte Listen; `since` ist inklusive, `until` exklusiv, und Zeitfilter müssen zeitzonenbewusst sein.

### 7.5 Detector – `detectors/ssh_bruteforce.py`

```python
def detect_ssh_bruteforce(
    events: Sequence[Event],
    *,
    threshold: int,
    window: timedelta,
) -> list[Finding]: ...
```

**Ein-/Ausgabe:** Der Detector nimmt kanonische Events sowie die explizit konfigurierte Schwelle und das Zeitfenster entgegen. Er liefert null oder mehrere Findings mit `rule_id="ssh_bruteforce"`; die konkrete Schwelle und Schweregrad-Zuordnung sind Regelkonfiguration und keine Änderung des Finding-Schemas.

### 7.6 Alerter – `alerter/dispatcher.py`

```python
def dispatch_finding(finding: Finding) -> None: ...
```

**Ein-/Ausgabe:** Der Alerter nimmt ein validiertes Finding entgegen und leitet es an konfigurierte Kanäle weiter. Zustellfehler werden als Fehler des Alerter-Moduls gemeldet und protokolliert.

### 7.7 Dashboard – `dashboard/queries.py`

```python
def list_findings(
    *,
    since: datetime | None = None,
    severities: Collection[Severity] | None = None,
    limit: int = 100,
) -> list[Finding]: ...
```

**Ein-/Ausgabe:** Die Dashboard-Abfrage liefert Findings read-only aus Storage; sie verändert weder Events noch Findings.

## 8. Änderung des Vertrags

Feldnamen, Pflichtfelder oder Enum-Werte dürfen nicht einseitig geändert werden. Eine Änderung wird zuerst in dieser Datei versioniert und anschließend in Architecture, Tests und allen betroffenen Producer-/Consumer-Modulen nachvollzogen.
