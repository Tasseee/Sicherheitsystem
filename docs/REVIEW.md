# Mini-SOC – Initial Code Review

Stand: 25.12.2026  
Geprüfter Branch: `main`  
Geprüfter Basis-Commit: `be6d2be21176a495e3e7e81a898e811b76fae0d1`  
Collector-Datei: `src/mini_soc/collector/auth.py`

## 1. Umfang und Ergebnis

Das Repository wurde rekursiv geprüft. Zum Prüfzeitpunkt enthält es:

| Datei / Bereich | Status |
|---|---|
| `src/mini_soc/collector/auth.py` | vorhanden und inhaltlich geprüft |
| `docs/CONTRACTS.md` | vorhanden und inhaltlich geprüft |
| `ARCHITECTURE.md` | vorhanden und inhaltlich geprüft |
| `ROADMAP.md` | vorhanden und inhaltlich geprüft |
| `AGENT_ROLES.md` | vorhanden und inhaltlich geprüft |
| Normalizer | keine Implementierung vorhanden |
| Storage / `db.py` | keine Implementierung vorhanden |
| Detectors | keine Implementierung vorhanden |
| Alerter | keine Implementierung vorhanden |
| Dashboard | keine Implementierung vorhanden |
| YAML-Konfigurationen | keine vorhanden |
| Tests / CI / Paketmetadaten | keine vorhanden |

Es wurden damit alle zum Prüfzeitpunkt vorhandenen `.py`- und `.md`-Dateien gelesen. Im Repository gibt es keine `.yaml`- oder `.yml`-Dateien.

**Gesamturteil:** Der Collector hat einen bestätigten Blocker (Regex-Log-Injection). Die übrigen Komponenten sind nicht implementiert und können daher nicht als sicher oder fehlerfrei freigegeben werden. Die dort aufgeführten Punkte sind Abnahmekriterien, keine behaupteten Codefehler.

**SQL-Injection:** ausdrücklich nicht geprüft. Es gibt weder `db.py` noch Storage-Code, an dem SQL-Aufbau oder Query-Parameter untersucht werden könnten.

## 2. Prüfungen und Reproduktionen

Die aktuellen Regex- und Parser-Muster wurden isoliert mit repräsentativen Eingaben geprüft:

| Eingabe / Fall | Ergebnis |
|---|---|
| Klassische Syslog-Zeile mit SSH-Fehlanmeldung | wird geparst |
| ISO-8601-Zeitstempel am Zeilenanfang | wird vom aktuellen Syslog-Regex abgewiesen |
| Unmöglicher Monat-/Tag-/Zeitwert, z. B. `Foo 99 99:99:99` | wird strukturell akzeptiert |
| SSH-Nachricht mit eingebettetem `Accepted password` innerhalb eines `Invalid user`-Textes | wird als `login_success` fehlklassifiziert |
| Portwert mit mehreren tausend Ziffern | Integer-Konvertierung kann mit `ValueError` abbrechen |

Dies waren gezielte Reproduktionen mit den aus dem Repository gelesenen Mustern, keine Ausführung einer vorhandenen Test-Suite. Eine Test-Suite oder Projekt-Testkonfiguration existiert im Repository nicht.

---

# 3. Modul-Review

## 3.1 Collector – `src/mini_soc/collector/auth.py`

### 🚨 BLOCKER

**C-B1 – SSH-Ereignisse können durch nicht verankerte Regex-Suche gefälscht werden**  
Betroffene Stellen: Zeilen 15–23 und 51–58.

Die Muster für `Failed password`, `Accepted` und `Invalid user` werden mit `pattern.search(message)` gesucht. Die Suche verlangt nicht, dass die gesamte Nachricht dem erwarteten SSH-Format entspricht. Ein Angreifer-kontrollierter Teil des Benutzernamens kann dadurch wie ein neues SSH-Ereignis aussehen.

Reproduziertes Beispiel:

```text
Invalid user Accepted password for root from 6.6.6.6 port 1 from 1.2.3.4 port 5555
```

Der aktuelle Parser findet darin den eingebetteten Teil `Accepted password for root from 6.6.6.6 port 1` und klassifiziert die Zeile als `login_success` mit der IP `6.6.6.6`, obwohl die äußere Meldung `Invalid user` lautet.

**Risiko:** Gefälschte Login-Erfolge und falsche Quell-IP-Zuordnung verfälschen Erkennungen und Dashboard-Daten.

Fix-Vorschlag:

```python
match = pattern.fullmatch(message)
```

Die Regex-Muster müssen dafür den vollständigen, tatsächlich unterstützten Nachrichtenaufbau abdecken. Bekannte legitime SSH-Suffixe (z. B. `[preauth]` oder `ssh2`) sind explizit zu berücksichtigen; nicht wieder auf eine ungeankerte Teilsuche zurückfallen. Für den Fix sind Positiv- und Negativtests mit eingebetteten Mustern erforderlich.

### ⚠️ WARNUNG

**C-W1 – Zeitstempel werden nicht kalendarisch validiert**  
Betroffene Stellen: Zeilen 10–13 und 81.

Das Muster prüft nur die Form `Monat Tag HH:MM:SS`. Es akzeptiert z. B. `Foo 99 99:99:99`; die Werte werden anschließend als Text übernommen. Ein späterer Normalizer müsste ungültige Daten erkennen, bevor sie als kanonisches Event gespeichert werden.

Frage: Soll der Collector ungültige Kalenderwerte bereits zurückweisen, oder ist diese Validierung ausdrücklich Aufgabe des Normalizers?

**C-W2 – ISO-8601-/RFC3339-Syslogzeilen werden nicht erkannt**  
Betroffene Stelle: Zeile 10.

Das aktuelle Muster erwartet ausschließlich einen dreibuchstabigen Monatsnamen. Eine Zeile wie `2025-12-25T14:03:22.123456+00:00 mein-pc sshd[1]: ...` wird mit `None` zurückgewiesen.

Frage: Gehören ISO-8601-/RFC3339-Zeitstempel oder journald-exportierte Zeilen zu den unterstützten Eingabeformaten? Falls ja, braucht der Collector einen zweiten expliziten Parserpfad und Tests für beide Formate.

**C-W3 – IP-Adresse und Port werden nicht semantisch validiert**  
Betroffene Stellen: Zeilen 15–23 und 57–65.

Die Regex akzeptiert beliebige nicht-leere IP-Tokens und eine unbegrenzte Ziffernfolge als Port. Werte wie `banana` oder Port `999999` gelangen in das Event. Bei extrem langen Ziffernfolgen kann `int(port)` auf aktuellen Python-Versionen mit Integer-Konvertierungslimit außerdem `ValueError` auslösen und die Verarbeitung abbrechen.

Fix-Vorschlag:

```python
ipaddress.ip_address(raw_ip)  # ValueError kontrolliert behandeln
port = int(raw_port)
if not 1 <= port <= 65535:
    ...  # Eingabe als ungültig erfassen
```

**C-W4 – Unbegrenzte Zeilenlänge**  
Betroffene Stelle: Zeile 106.

`collect_from_file` iteriert über die Datei ohne maximale Zeilenlänge. Eine einzelne extrem große Log-Zeile wird vollständig eingelesen, in Regexen verarbeitet und in `raw` sowie `message` gespeichert.

Fix-Vorschlag: Eine dokumentierte Maximalgröße pro Log-Zeile definieren, überlange Zeilen kontrolliert verwerfen und einen Zähler für diese Fälle bereitstellen.

**C-W5 – Programmfilter ist zu breit**  
Betroffene Stelle: Zeile 78.

`'ssh' in program.lower()` akzeptiert auch Programme wie `myssh-tool` oder `ssh-agent`. Damit kann eine Nicht-`sshd`-Quelle SSH-Loginereignisse erzeugen, wenn ihre Nachricht zufällig dem Muster entspricht.

Fix-Vorschlag:

```python
if program in {"sshd", "sshd-session"}:
    ...
```

Die tatsächlich unterstützten Programmnamen sollten konfiguriert oder als Konstante dokumentiert werden. Auch ein enger Programmfilter beweist allerdings nicht die Echtheit einer Log-Zeile; lokale Prozesse können Syslog-Tags nachahmen.

**C-W6 – Zusammengefasste Wiederholungsmeldungen unterschätzen Ereigniszahlen**  
Die Form `message repeated N times: [...]` wird nicht aufgelöst. Mehrere identische Fehlanmeldungen können damit als eine einzige Zeile eingehen; Brute-Force-Zähler bleiben zu niedrig.

Frage: Sollen zusammengefasste Syslog-Wiederholungen in `N` Einzelereignisse expandiert werden? Falls ja, muss `N` begrenzt und die expandierte Anzahl separat messbar sein.

**C-W7 – Nicht parsebare Zeilen verschwinden aus dem normalen Collector-Datenfluss**  
Betroffene Stellen: Zeilen 91–111.

`collect_from_lines` überspringt nicht parsebare Zeilen ohne Ergebnis oder Zähler. `count_unparseable` ist ein separater Durchlauf und verbraucht seinen Iterator; es liefert keine integrierte Statistik aus demselben Collect-Lauf. Dadurch kann der Betreiber nicht ohne zusätzlichen Durchlauf erkennen, wie viele Zeilen verworfen wurden.

Fix-Vorschlag: Parse-Ergebnis und Zähler im selben Durchlauf erfassen (z. B. über ein Ergebnisobjekt oder einen expliziten Statistik-Callback). Rohzeilen nicht in Fehlermeldungen ausgeben.

**C-W8 – Standard-`repr` kann Rohdaten offenlegen**  
Betroffene Stelle: `AuthEvent` ab Zeile 25.

Die Dataclass verwendet den Standard-`repr`. Damit können `raw`, `message` und `user` beim Debuggen oder versehentlichen Loggen eines `AuthEvent` offengelegt werden. Es gibt aktuell keine Logger-Aufrufe; das Risiko entsteht durch spätere Verwendung des Objekts in Logs oder Exceptions.

Fix-Vorschlag: Sensible Felder mit `field(repr=False)` vom Standard-`repr` ausschließen und für Diagnosemeldungen nur nicht-sensitive Metadaten ausgeben.

**C-W9 – CRLF-Zeilen behalten ein abschließendes `\r`**  
Betroffene Stellen: Zeilen 45 und 87.

`rstrip('\n')` entfernt bei einem direkt übergebenen CRLF-String das `\r` nicht. Die Nachricht kann dadurch ein unsichtbares Steuerzeichen behalten und `raw` ist nicht wie im Contract beschrieben ohne Zeilenabschluss.

Fix-Vorschlag:

```python
line_without_ending = line.rstrip("\r\n")
```

### 💡 VORSCHLAG

- **C-V1:** Regressionstests für eingebettete `Accepted`-/`Failed`-Muster, gültige und ungültige SSH-Nachrichten sowie bekannte SSH-Suffixe ergänzen.
- **C-V2:** Testfälle für IPv4, IPv6, ungültige IPs, Portgrenzen 0/1/65535/65536 und extrem lange Portwerte ergänzen.
- **C-V3:** Den unterstützten Syslog-Formatausschnitt (RFC3164, RFC5424/RFC3339 oder konkrete Exportformate) dokumentieren.
- **C-V4:** `Iterable[str]` statt `Iterator[str]` verwenden, wenn die API jedes iterable Objekt akzeptieren soll.
- **C-V5:** `event_type` durch einen internen Enum oder Literal-Typ einschränken.
- **C-V6:** `pyproject.toml`, Paketinitialisierung und Testkonfiguration ergänzen, sobald das Projekt installierbar und automatisiert testbar werden soll.
- **C-V7:** `sudo_command` und `user_added` nicht stillschweigend in diesen SSH-Collector hineinmischen. Falls diese Ereignisse benötigt werden, separate Collector-Adapter mit eigenen Eingabeformaten definieren.

### ✅ WAS GUT IST

- Die Verantwortlichkeit des Moduls ist eng umrissen: Syslog-/SSH-Zeilen werden in interne `AuthEvent`-Objekte überführt.
- Die Dataclass ist mit `frozen=True` unveränderlich.
- Generatoren vermeiden das vollständige Einlesen der Datei in eine Liste.
- `errors="replace"` verhindert Abbrüche bei ungültigen Bytes in der Log-Datei.
- Leere Zeilen werden erkannt und übersprungen.
- Die Funktionen sind klein, haben Docstrings und grundlegende Type Hints.
- Das Dateihandle wird über einen Kontextmanager geschlossen.

---

## 3.2 Normalizer – vorgesehener Pfad `src/mini_soc/normalizer/auth.py`

**Status: keine Implementierung vorhanden**

### 🚨 BLOCKER

**N-B0 – Normalizer ist nicht implementiert und kann nicht geprüft werden.**  
Der Contract beschreibt `normalize_auth_event` und `normalize_auth_lines`, aber die Dateien fehlen. Damit ist der verbindliche Event-Producer noch nicht vorhanden; die End-to-End-Pipeline kann derzeit keine kanonischen Events erzeugen.

### ⚠️ WARNUNG – Abnahmekriterien, keine bestätigten Codefehler

- **N-W1:** Das ausgegebene Event muss exakt die Contract-Felder enthalten: `id`, `timestamp`, `source`, `host`, optional `user`, optional `src_ip`, `action`, `raw`.
- **N-W2:** `id` muss eine gültige UUID Version 4 sein; fehlende oder ungültige Eingabedaten dürfen keine scheinbar gültigen IDs erzeugen.
- **N-W3:** Der partielle Syslog-Zeitstempel muss mit explizitem Jahr und konfigurierter Zeitzone in ISO-8601 mit Offset überführt werden. Jahreswechsel, Schaltjahr, Sommerzeitwechsel und ungültige Kalenderwerte benötigen Tests.
- **N-W4:** Das Mapping muss die geschlossenen Action-Werte einhalten. Insbesondere muss internes `invalid_user` bewusst behandelt werden; es darf nicht unverändert als `action` ausgegeben werden.
- **N-W5:** Es ist zu klären, ob `Invalid user` und ein zusätzliches `Failed password for invalid user` zwei verschiedene Events oder zwei Meldungen desselben Loginversuchs sind. Das Mapping beider Zeilen auf `login_failed` kann Detectors doppelt zählen.
- **N-W6:** Fehlende optionale Werte müssen einheitlich als fehlender Schlüssel oder `null` ausgegeben werden; leere Strings dürfen nicht als Ersatz verwendet werden.
- **N-W7:** `source` muss stabil und gemäß Contract gesetzt werden (für den bestehenden SSH-Adapter beispielsweise `ssh`).
- **N-W8:** Fehlerhafte Eingaben müssen gezählt oder als strukturierte Parsingfehler gemeldet werden; vollständige Rohzeilen, Tokens oder Secrets gehören nicht in Fehlermeldungen.
- **N-W9:** Der Umgang mit erneut gelesenen Logzeilen muss festgelegt werden. UUIDv4 pro Verarbeitung verhindert keine Duplikate nach Neustart oder Log-Rotation.

### 💡 VORSCHLAG

- Eine kleine Tabelle mit Eingabezeile, internem `AuthEvent` und erwartetem kanonischem Event als Contract-Regressionstest pflegen.
- Zeitzone, aktuelles Jahr und Zeitquelle explizit injizieren, damit Tests deterministisch bleiben.
- Metriken für verarbeitete, unbekannte und verworfene Events getrennt erfassen.

### ✅ WAS GUT IST

- Der Contract legt den Normalizer als einzigen Producer des kanonischen Event-Schemas fest.
- Die Signaturen machen Jahr und Zeitzone als explizite Eingaben sichtbar.
- UUIDv4 und erlaubte Actions sind im Contract benannt.
- Die optionalen Felder `user` und `src_ip` sind dokumentiert.
- Die Trennung zwischen internem `AuthEvent` und kanonischem Event verhindert, dass Collector-interne Felder ungeprüft in Storage gelangen.

---

## 3.3 Storage – vorgesehener Pfad `src/mini_soc/storage/repository.py`

**Status: keine Implementierung vorhanden**

### 🚨 BLOCKER

**S-B0 – Storage und `db.py` fehlen; SQL-Injection ist nicht prüfbar.**  
Es gibt keinen SQL-Code, keine DB-Verbindung und keine Storage-Implementierung. Daher ist weder eine SQL-Injection-Sicherheitsfreigabe noch eine Aussage über Transaktionen, Schema oder Dateirechte möglich. Das ist ein Freigabeblocker für die spätere Storage-Komponente, kein behaupteter SQL-Injection-Bug in nicht vorhandenem Code.

### ⚠️ WARNUNG – Abnahmekriterien, keine bestätigten Codefehler

- **S-W1:** Alle Datenwerte müssen über parametrisierte Queries gebunden werden, niemals durch String-Konkatenation in SQL.
- **S-W2:** Tabellen- und Spaltennamen können nicht als gewöhnliche SQL-Parameter gebunden werden. Dynamische Identifier müssen aus einer festen Allowlist stammen.
- **S-W3:** `user` und `src_ip` müssen nullable gespeichert und mit `IS NULL` statt `= NULL` abgefragt werden.
- **S-W4:** Events benötigen eine eindeutige ID (UUIDv4) mit passender Unique-/Primary-Key-Constraint; Wiederholungsversuche müssen definierte Duplikatsemantik haben.
- **S-W5:** Event- und Finding-Eingaben müssen vor dem Speichern gegen den Contract geprüft werden; unbekannte Felder und Enum-Werte dürfen nicht stillschweigend übernommen werden.
- **S-W6:** Schreibvorgänge brauchen klare Transaktionsgrenzen. DB-Locks, volle Datenträger, Verbindungsfehler und Rollbacks müssen kontrolliert behandelt werden.
- **S-W7:** Zeitstempel mit Offset müssen konsistent gespeichert und bei Bereichsabfragen korrekt verglichen werden.
- **S-W8:** Aufbewahrungsfrist, Dateiberechtigungen, Backup und Umgang mit sensiblen `raw`-Daten müssen festgelegt werden.
- **S-W9:** Fehler- und Debug-Logs dürfen keine vollständigen SQL-Parameter, Rohlogs oder Secrets ausgeben.

### 💡 VORSCHLAG

- Indizes für häufige Filter wie `timestamp`, `action`, `src_ip` und `severity` erst anhand der tatsächlichen Abfragen festlegen.
- Schema-Migrationen versionieren und für leere sowie bestehende Datenbanken testen.
- SQL-Injection-Tests mit Apostrophen, Unicode, Nullwerten und absichtlich manipulierten Werten in jedem dynamischen Filter ergänzen.

### ✅ WAS GUT IST

- Der Contract sieht getrennte Speicher- und Abfragefunktionen für Events und Findings vor.
- Die Filterparameter sind als Werte modelliert und können als gebundene Parameter umgesetzt werden.
- Zeitbereiche und Ergebnislimits sind in den geplanten Signaturen explizit.
- Die nullable Event-Felder sind im Contract erkennbar.
- Der Contract legt fest, dass nur kanonische Event- und Finding-Schemas gespeichert werden sollen.

---

## 3.4 Detectors – vorgesehener Pfad `src/mini_soc/detectors/ssh_bruteforce.py`

**Status: keine Implementierung vorhanden**

### 🚨 BLOCKER

**D-B0 – Es gibt keine Detector-Implementierung.**  
Es kann daher keine Aussage über Erkennungsqualität, Fehlalarme, Zeitfenster oder Befund-Deduplizierung getroffen werden. Die geplante Schnittstelle allein ist kein ausführbarer Detector.

### ⚠️ WARNUNG – Abnahmekriterien, keine bestätigten Codefehler

- **D-W1:** Brute-Force-Zeitfenster müssen anhand des Event-`timestamp` berechnet werden, nicht anhand des späteren `detected_at`.
- **D-W2:** Events ohne `src_ip` dürfen nicht alle in einer gemeinsamen „unbekannte IP“-Gruppe landen; sonst können voneinander unabhängige Ereignisse zusammengezählt werden.
- **D-W3:** Schwelle und Zeitfenster müssen auf zulässige Werte geprüft werden. Grenzfälle direkt unter, genau auf und direkt über der Schwelle sind zu testen.
- **D-W4:** Zeitzonenbewusste Zeitstempel müssen konsistent verglichen werden; naive und aware `datetime`-Werte dürfen nicht ungeprüft vermischt werden.
- **D-W5:** Wiederholte Auswertung desselben Event-Fensters darf nicht unkontrolliert identische Findings erzeugen. Deduplizierungssemantik und Zeitfenster-Schlüssel sind festzulegen.
- **D-W6:** Für SSH-Brute-Force darf nur die passende Action (`login_failed`) gezählt werden; `login_success`, `unknown` und andere Actions dürfen nicht versehentlich als Fehlversuche einfließen.
- **D-W7:** `event_count` muss die tatsächlich gezählten Events beschreiben. Das Verhalten bei doppelten Logzeilen und zusammengefassten Syslog-Meldungen ist zu definieren.
- **D-W8:** Das Finding-Schema enthält bewusst nur fünf Felder und keine Event-IDs. Frage: Benötigt das Dashboard für die Untersuchung eines Findings einen Drill-down auf die auslösenden Events? Falls ja, braucht der Contract dafür eine versionierte Erweiterung oder eine separate Relation.
- **D-W9:** Severity-Zuordnung muss für jede Regel explizit und testbar sein; Werte außerhalb `low`, `medium`, `high`, `critical` sind unzulässig.

### 💡 VORSCHLAG

- Detector-Regeln als Konfiguration mit stabiler `rule_id` beschreiben.
- Reproduzierbare Datensätze für Fehlalarme, Grenzwerte und Zeitzonenwechsel pflegen.
- Erkennungsmetriken getrennt von Alerter-Zustellmetriken halten.

### ✅ WAS GUT IST

- Der Contract gibt dem Detector ein kanonisches Event als Eingabe.
- Die geplante Funktion macht Schwelle und Zeitfenster explizit.
- `rule_id` ist als stabile Regelkennung vorgesehen.
- Das Finding-Schema ist klein und für nachgelagerte Komponenten eindeutig.
- Der Severity-Enum ist geschlossen und dokumentiert.

---

## 3.5 Alerter – vorgesehener Pfad `src/mini_soc/alerter/dispatcher.py`

**Status: keine Implementierung vorhanden**

### 🚨 BLOCKER

**A-B0 – Es gibt keinen Alerter und keinen Zustellpfad.**  
Es ist nicht möglich, Benachrichtigungsformat, Zustellverhalten, Secret-Speicherung oder Fehlerbehandlung anhand von Code zu prüfen.

### ⚠️ WARNUNG – Abnahmekriterien, keine bestätigten Codefehler

- **A-W1:** API-Tokens, Passwörter und Webhook-URLs dürfen weder im Repository noch in Klartext-Logs oder Fehlermeldungen auftauchen.
- **A-W2:** `description` und alle aus Events übernommenen Inhalte müssen passend zum Zielkanal escaped werden, damit Log-Text keine fremde Formatierung oder Links einschleust.
- **A-W3:** Netzwerkaufrufe brauchen Timeouts. Retries müssen begrenzt sein und dürfen keine unbegrenzte Warteschlange erzeugen.
- **A-W4:** Wiederholte Findings müssen anhand einer definierten Deduplizierungs- oder Idempotenzstrategie behandelt werden, damit Neustarts keine Alarmflut auslösen.
- **A-W5:** Rate-Limits und Backpressure müssen verhindern, dass viele Findings einen Benachrichtigungskanal dauerhaft blockieren.
- **A-W6:** Ein Fehler eines Zielkanals darf die restliche Verarbeitung nicht unkontrolliert stoppen; Zustellfehler und Status müssen nachvollziehbar sein.
- **A-W7:** Severity-Routing muss alle vier gültigen Enum-Werte behandeln und bei unbekannten Werten kontrolliert abbrechen.
- **A-W8:** Logs müssen Zustellstatus und Fehlerklasse dokumentieren, nicht aber vollständige Finding-Payloads oder Secrets.

### 💡 VORSCHLAG

- Kanäle als austauschbare Adapter mit gemeinsamer Versand-Schnittstelle modellieren.
- Testadapter für Timeout, HTTP-Fehler, Rate-Limit und temporäre Nichtverfügbarkeit bereitstellen.
- Vor dem Versand sensible Event-Felder grundsätzlich minimieren.

### ✅ WAS GUT IST

- Der Contract definiert Findings als einzigen Eingang des Alerters.
- Die geplante Schnittstelle ist klein und klar abgegrenzt.
- Severity ist durch ein geschlossenes Enum begrenzt.
- Die Architektur weist dem Alerter die Zustellung und Fehlerprotokollierung zu.
- Die Roadmap führt Benachrichtigungsformat und Zustellstatus als eigenes Deliverable.

---

## 3.6 Dashboard – vorgesehener Pfad `src/mini_soc/dashboard/queries.py`

**Status: keine Implementierung vorhanden**

### 🚨 BLOCKER

**UI/D-B0 – Es gibt weder Dashboard-Code noch eine Web- oder API-Schicht.**  
Authentifizierung, Zugriffsschutz, XSS-Schutz, Abfragegrenzen und Fehlerausgaben können nicht anhand einer Implementierung geprüft werden.

### ⚠️ WARNUNG – Abnahmekriterien, keine bestätigten Codefehler

- **UI/D-W1:** Alle Werte aus `raw`, `user`, `host`, `description` und anderen Event-/Finding-Feldern müssen kontextgerecht escaped werden. Keine ungeprüfte HTML-Ausgabe und kein unsicheres `safe`-Rendering.
- **UI/D-W2:** Das Dashboard muss authentifiziert sein. Für den lokalen Erstbetrieb sollte es standardmäßig nur an `127.0.0.1` gebunden werden, sofern kein explizit abgesicherter Remote-Betrieb konfiguriert ist.
- **UI/D-W3:** Schreibende Aktionen benötigen CSRF-Schutz. Falls das Dashboard ausschließlich read-only bleibt, muss diese Grenze technisch durchgesetzt werden.
- **UI/D-W4:** Abfragen brauchen Pagination, feste Maximal-Limits und serverseitige Filtervalidierung.
- **UI/D-W5:** Rohlogs können sensible Informationen enthalten. `raw` sollte standardmäßig nicht in Übersichtslisten angezeigt werden und nur bei Bedarf mit geeigneter Zugriffskontrolle abrufbar sein.
- **UI/D-W6:** Stacktraces, Konfigurationspfade, SQL-Fehler und interne Details dürfen nicht an Browser oder API-Clients ausgegeben werden.
- **UI/D-W7:** Zeitstempel müssen mit Offset korrekt dargestellt werden; Filter nach Zeitraum dürfen nicht stillschweigend die Zeitzone wechseln.
- **UI/D-W8:** Dashboard-Abfragen müssen read-only bleiben und die Storage-Grenzen nutzen, statt ungefiltert alle Datensätze zu laden.

### 💡 VORSCHLAG

- Ein Rollenmodell für Anzeige, Export und administrative Funktionen festlegen, bevor schreibende Funktionen ergänzt werden.
- Security-Tests für XSS, Zugriff ohne Login, CSRF, Pagination-Grenzen und Fehlermeldungen vorsehen.
- Rohdaten-Export separat protokollieren und standardmäßig deaktiviert halten.

### ✅ WAS GUT IST

- Der Contract sieht das Dashboard als Verbraucher von Findings vor.
- Die Architektur grenzt es ausdrücklich als read-only Verbraucher ab, nicht als sechsten Pipeline-Baustein.
- Der geplante Query-Pfad trennt Dashboard-Abfragen von der Anzeige.
- Severity-Filter sind im geplanten Interface vorgesehen.
- Die Begrenzung über einen `limit`-Parameter ist bereits im Contract angelegt.

---

# 4. Projektweite Hinweise

### ⚠️ WARNUNG

- **P-W1 – Keine automatisierten Tests:** Das Repository enthält keine Tests und keine Testkonfiguration. Der bestätigte Regex-Blocker ist damit derzeit nicht durch eine Regression-Suite abgesichert.
- **P-W2 – Keine Dependency-/Build-Konfiguration:** Es gibt kein `pyproject.toml` oder vergleichbares Paketmanifest. Unterstützte Python-Version und Laufzeitabhängigkeiten sind nicht festgelegt.
- **P-W3 – Kein CI-Workflow:** Es gibt keine YAML-Dateien und damit keine sichtbare Pipeline für Tests, Linting oder statische Prüfungen.
- **P-W4 – Roadmap-Status ist nur teilweise durch Code belegt:** Phase 0 und die Contract-Dokumentation sind vorhanden. Mehrere in `docs/CONTRACTS.md` definierte Module sind jedoch noch nicht implementiert. „Abgeschlossen“ für Phase 1 sollte daher als Abschluss der Spezifikations-/Dokumentationsarbeit verstanden werden, nicht als fertiges ausführbares Projektgerüst.
- **P-W5 – Architekturfehlergrenze und Collector-Verhalten:** `ARCHITECTURE.md` beschreibt nachvollziehbare Fehlerprotokollierung. Der Collector protokolliert aktuell keine Fehler und liefert für übersprungene Zeilen keine integrierte Statistik.
- **P-W6 – Finding-Provenienz:** Der Contract verbietet zusätzliche Finding-Felder und enthält keine Event-IDs. Frage: Reicht `event_count` für die Analyse aus, oder müssen auslösende Events separat referenzierbar sein?

### 💡 VORSCHLAG

- Einen verpflichtenden PR-Check für Unit-Tests, Typprüfung und statische Analyse ergänzen.
- Pro Modul mindestens einen Contract-Test definieren, der Producer- und Consumer-Schema gemeinsam prüft.
- Sicherheitsrelevante Änderungen an Parsing, SQL, Logging und Web-Ausgabe müssen jeweils Regressionstests enthalten.

### ✅ WAS GUT IST

- Die Architektur trennt Collector, Normalizer, Storage, Detectors und Alerter klar.
- `docs/CONTRACTS.md` legt Event- und Finding-Feldnamen verbindlich fest.
- Action- und Severity-Werte sind als geschlossene Enums dokumentiert.
- Die Trennung zwischen internem Collector-`AuthEvent` und kanonischem Event ist ausdrücklich festgehalten.
- Die Rollen und Owner sind in `AGENT_ROLES.md` und `ROADMAP.md` nachvollziehbar dokumentiert.

---

# 5. Top 3 Prioritäten

1. **C-B1 – Regex-Log-Injection schließen.** Die SSH-Nachrichten müssen vollständig und eindeutig klassifiziert werden. Regressionstests müssen eingebettete `Accepted`-/`Failed`-Texte abdecken.
2. **Collector-/Normalizer-Grenze absichern.** Kalenderwerte, IP/Port, Zeilenlänge und unterstützte Zeitstempelformate festlegen; anschließend ISO-8601-Normalisierung, Action-Mapping und mögliche Doppelzählung testen.
3. **Storage erst nach sicherem SQL-Design freigeben.** Storage/`db.py` fehlt vollständig. Parametrisierte Queries, Identifier-Allowlist, Nullable-Felder, Transaktionen und SQL-Injection-Tests müssen Bestandteil des Storage-PRs sein.

## 6. Freigabestatus

- **Collector:** nicht freigegeben – ein bestätigter Blocker (C-B1) und mehrere Robustheitswarnungen.
- **Normalizer, Storage, Detectors, Alerter, Dashboard:** nicht bewertbar – Implementierungen fehlen.
- **SQL-Injection:** nicht geprüft – kein SQL-/DB-Code vorhanden.
- **Gesamtsystem:** keine Sicherheitsfreigabe möglich, solange Kernmodule fehlen und der Collector-Blocker offen ist.

Dieses Dokument ist ein Review des geprüften Repository-Stands, keine Behauptung, dass nicht vorhandene Module implementiert oder getestet wurden.
