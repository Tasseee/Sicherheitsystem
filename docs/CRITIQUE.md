# Mini-SOC – Kritische Annahmen und Edge-Cases

Prüfstand: 25.12.2026  
Basis: Repository-Stand `main` bei `be6d2be21176a495e3e7e81a898e811b76fae0d1` sowie die im Projektbeitrag gelieferten Implementierungsvorschläge.

## Prüfgrenze

Die zuletzt gelieferten Dateien für `normalizer`, `storage`, `detectors`, `alerter`, `dashboard` und die zugehörigen Tests sind zum Prüfzeitpunkt **noch nicht auf `main` vorhanden**. Die folgenden Punkte bewerten diese Snippets als Integrationsvorschlag, nicht als bereits deployten Code.

Der bestehende Collector-Review und der gemeldete Katalog mit 15 Detection-/Angriffsszenarien werden hier nicht erneut aufgelistet. Dieses Dokument konzentriert sich auf Modulgrenzen, Laufzeitverhalten, Persistenz, Konfigurationssemantik und Betriebsfehler.

---

## 🎯 Schwächste Annahmen (Top 5)

### 1. Annahme: Es gibt bereits ein einziges gemeinsames Event- und Finding-Modell.

**Warum sie falsch sein könnte:** Der Contract definiert `Event` und `Finding` zentral, der Vorschlag legt diese Modelle aber mehrfach an: einmal in `normalizer/schema.py` und erneut in `storage/models.py`. Zusätzlich nennt der Contract den Namespace `src/mini_soc`, während die Vorschläge `src/normalizer`, `src/storage`, `src/detectors`, `src/alerter` und ein separates `dashboard/` verwenden. Tests mischen Importe wie `normalizer.schema` und `src.storage`.

**Auswirkung:** Abweichende Dataclasses können trotz gleicher Namen unterschiedliche Validierungs- und Serialisierungsregeln besitzen. Ein Import kann lokal mit `conftest.py` funktionieren und beim Start des Dashboards oder bei einer Paketinstallation scheitern.

**Vorschlag:** Ein kanonischer Paketpfad und ein einziger Ort für Event-/Finding-Typen. Alle Module importieren genau diese Definitionen; keine zweite Kopie der Contract-Modelle. Tests sollen das Paket so importieren, wie es auch im Betrieb installiert wird.

### 2. Annahme: Ein unbekanntes Logformat lässt sich sicher als normales Event mit `action="unknown"` ablegen.

**Warum sie falsch sein könnte:** `parse_line` erzeugt bei einer nicht parsebaren Zeile ein vollständiges Event mit `host="unknown"` und dem aktuellen Zeitpunkt. Das vermischt zwei verschiedene Zustände: eine syntaktisch gültige, aber fachlich unbekannte Nachricht und eine Eingabe, die überhaupt nicht zuverlässig gelesen werden konnte.

**Auswirkung:** Fehlerhafte oder abgeschnittene Eingaben erscheinen als echte Ereignisse. Der Zeitstempel beschreibt dann den Parserlauf statt den Zeitpunkt des Logereignisses. Das erschwert Fehlersuche, Zählung und spätere Korrelation.

**Vorschlag:** Parsing-Ergebnis und kanonisches Event trennen. Nur strukturell gültige Logzeilen werden zu Events; nicht parsebare Zeilen erhalten einen eigenen Fehler-/Zählerpfad. `unknown` bleibt einer gültigen Zeile vorbehalten, deren Aktion nicht unterstützt wird.

### 3. Annahme: Der aktuelle Monat reicht aus, um Jahr und Zeit eines Syslog-Ereignisses zu rekonstruieren.

**Warum sie falsch sein könnte:** `_parse_timestamp` setzt das Jahr anhand von `month > now.month` und verwendet UTC als feste Zeitzone. Das funktioniert höchstens für einen begrenzten, aktuellen Logausschnitt. Archivierte Logs, verspätete Zustellung, lokale Zeitzonen, Sommerzeitwechsel und NTP-Sprünge können die Annahme widerlegen. Die Detector-Engine interpretiert Zeitstempel ohne Offset außerdem stillschweigend als UTC, obwohl der Contract einen expliziten Offset verlangt.

**Auswirkung:** Ereignisse können im falschen Jahr oder mit falschem Zeitpunkt gespeichert werden. Zeitfenster-Regeln können dadurch falsche Findings erzeugen oder relevante Ereignisse übersehen.

**Vorschlag:** Jahr und Quellzeitzone als explizite Eingaben aus der Collector-Konfiguration bzw. Log-Metadaten beziehen. Zeitstempel ohne belastbare Zeitzoneninformation nicht stillschweigend als UTC interpretieren. Die Bedeutung von `detected_at` als tatsächlicher Erkennungszeitpunkt festlegen.

### 4. Annahme: Die SQLite-Hilfsfunktionen sind bereits eine belastbare Storage-Schicht.

**Warum sie falsch sein könnte:** `with _get_conn() as conn` verwaltet bei `sqlite3` die Transaktion, schließt die Verbindung aber nicht automatisch. Die Implementierung legt zwar den Datenbankpfad an, ruft `init_db()` aber im Dashboard nicht auf. Außerdem sind Schreibkonkurrenz, negative Limits und Sortierung von ISO-Zeitstempeln mit unterschiedlichen Offsets nicht geregelt.

**Auswirkung:** Verbindungen können offen bleiben, mehrere Prozesse können auf `database is locked` laufen, ein frisches Dashboard kann an fehlenden Tabellen scheitern und Abfragen können falsche Reihenfolgen oder unbeschränkt viele Datensätze liefern.

**Vorschlag:** Verbindungslifecycle explizit schließen, Initialisierung/Migration beim Programmstart sicherstellen, Lock-/Timeout-Verhalten definieren, Limits validieren und Zeitwerte in einer einheitlichen Zeitzone speichern bzw. chronologisch vergleichen.

### 5. Annahme: YAML-Regeln und Findings sind nach dem Parsen vertrauenswürdig.

**Warum sie falsch sein könnte:** `yaml.safe_load` verhindert unsichere Python-Objektkonstruktion, validiert aber nicht das fachliche Regelschema. Fehlende IDs, negative Schwellen oder Zeitfenster können später zu Fehlern oder unerwartetem Verhalten führen; ungültige Severity-Werte werden still übersprungen. Der Telegram-Alerter setzt Finding-Felder ungeescaped in Markdown ein und fängt alle Ausnahmen ohne Diagnose ab. Das Dashboard zeigt Rohdaten an und enthält im Vorschlag keine Zugriffskontrolle.

**Auswirkung:** Fehlkonfigurierte Regeln verschwinden still oder brechen eine Auswertung ab. Unvertrauenswürdige Logtexte können die Benachrichtigungsformatierung verändern. Zustellfehler bleiben unsichtbar und sensible Eventdaten können unnötig breit sichtbar werden.

**Vorschlag:** Regeln beim Laden vollständig gegen ein Schema validieren und ungültige Regeln mit Pfad/Regel-ID, aber ohne Secrets oder Rohdaten, ablehnen. Ausgabe für Telegram kontextgerecht escapen, Fehlerklassen unterscheidbar zurückgeben und Dashboard-Zugriff sowie Rohdatenanzeige ausdrücklich absichern.

---

## 🧪 Edge-Cases (mindestens 10)

Die zehn Fälle sind in fünf Prüfpakete gruppiert. Jeder Einzelfall benötigt einen eigenen Regressionstest.

### Prüfpaket 1 – Paketgrenzen und Event-Modelle

| Fall | Was passiert aktuell im Vorschlag | Was sollte passieren |
|---|---|---|
| **E01 – Import aus Projekt-Root statt pytest** | `conftest.py` ergänzt `src` für Tests; das Dashboard nutzt einen eigenen `sys.path`-Eingriff. Die Importpfade sind nicht einheitlich. | Ein installierbares Paket mit einem Import-Namespace verwenden; Tests und Dashboard ohne manuelle Pfadmanipulation starten. |
| **E02 – Event/Finding aus dem jeweils anderen Modul** | Normalizer und Storage besitzen getrennte Dataclass-Definitionen. Es ist nicht garantiert, dass beide Seiten dieselbe Validierung und dieselben Felder verwenden. | Ein kanonisches Modell nutzen und an jeder Modulgrenze den Contract validieren. |

### Prüfpaket 2 – Parser und Konfiguration

| Fall | Was passiert aktuell im Vorschlag | Was sollte passieren |
|---|---|---|
| **E03 – Sudo-Zeile mit Programmtag `sudo:`** | Der Syslog-Parser trennt `sudo` als Programmnamen ab; die Message beginnt danach mit dem Benutzernamen. `_SUDO_RE` erwartet aber erneut `sudo:` am Anfang der Message. Der vorgeschlagene Test `test_parse_sudo` dürfte deshalb fehlschlagen. | Den Parser auf den tatsächlichen Message-Anteil abstimmen und den Beispieltest wirklich ausführen. |
| **E04 – Separater SSH-Text `Invalid user bob from ...`** | `_FAILED_RE` erkennt `Invalid password/publickey for ...`, aber nicht das separate OpenSSH-Format `Invalid user ...`. | Das Format explizit behandeln und die Abbildung auf `login_failed` oder `unknown` fachlich festlegen. |
| **E05 – YAML-Regel ohne ID oder mit negativem Zeitfenster** | `safe_load` akzeptiert syntaktisch gültiges YAML. Die fehlende ID kann später einen `KeyError` auslösen; negative oder null Schwellen/Zeitfenster werden nicht vollständig validiert. Ungültige Severity wird still übersprungen. | Beim Laden jede Regel vollständig validieren und bei Fehlern mit genauer Regelposition abbrechen, statt eine Regel unbemerkt zu ignorieren. |

### Prüfpaket 3 – Detector-Semantik

| Fall | Was passiert aktuell im Vorschlag | Was sollte passieren |
|---|---|---|
| **E06 – Private IP bei Regel `root_login_external`** | Die Regel schließt nur `127.0.0.1` und `::1` aus. Eine private Adresse wie `192.168.1.20` wird damit als „external“ behandelt. | „Extern“ anhand einer klaren Netzdefinition bestimmen, z. B. über `ipaddress.ip_address(...).is_global`, und Sonderbereiche ausdrücklich testen. |
| **E07 – Derselbe Event-Bestand wird mehrfach ausgewertet** | `evaluate` erzeugt Findings bei jedem Aufruf erneut; eine Deduplizierung oder ein persistenter Auswertungs-Cursor fehlt. Die Baseline-Regel mit Schwelle 1 kann zusätzlich zu einer Brute-Force-Regel Findings für dieselben Ereignisse erzeugen. | Wiederholte Läufe idempotent gestalten und festlegen, ob Baseline-Findings bei einem höher priorisierten Finding unterdrückt oder zusammengefasst werden. |

### Prüfpaket 4 – Storage und Zeit

| Fall | Was passiert aktuell im Vorschlag | Was sollte passieren |
|---|---|---|
| **E08 – `limit=-1` bei einer Recent-Abfrage** | SQLite interpretiert `LIMIT -1` als keine Begrenzung. Die Funktion kann dadurch alle Events/Findings laden. | Limits als positive Ganzzahlen in einem festgelegten Maximalbereich validieren. |
| **E09 – Zeitstempel mit unterschiedlichen Offsets** | `ORDER BY timestamp` sortiert Textwerte lexikografisch. ISO-8601-Strings mit unterschiedlichen Offsets sind dadurch nicht zwingend chronologisch sortiert. | Zeitstempel normalisiert speichern oder für Sortierung/Filter in echte zeitzonenbewusste Zeitwerte überführen. |

### Prüfpaket 5 – Benachrichtigung und Datenintegrität

| Fall | Was passiert aktuell im Vorschlag | Was sollte passieren |
|---|---|---|
| **E10 – Telegram-API antwortet mit Fehler oder ungültigen Credentials** | HTTP-Fehler und andere Ausnahmen werden pauschal abgefangen; der Aufrufer erhält nur `False` und keine unterscheidbare Fehlerursache. | Authentifizierungsfehler, Rate-Limits, temporäre Netzwerkfehler und Programmfehler getrennt melden; keine Token oder vollständigen Request-URLs protokollieren. |

---

## 🔄 Alternative Ansätze (mindestens 3)

### 1. Ein gemeinsames Mini-SOC-Paket statt paralleler Modulwurzeln

- **Aktueller Ansatz:** Mehrere Top-Level-Pakete unter `src/` sowie ein separates Dashboard; Event-/Finding-Dataclasses werden an mehr als einer Stelle definiert.
- **Alternative:** Eine einzige Paketwurzel `mini_soc` mit Unterpaketen für Collector, Normalizer, Storage, Detectors, Alerter und Dashboard. Event, Finding und Enums liegen zentral an einer Stelle.
- **Trade-off:** Die Strukturänderung kostet anfangs etwas Migrationsarbeit. Dafür werden Importe, Typidentität und Contract-Änderungen deutlich leichter kontrollierbar.

### 2. Expliziter Storage-Lifecycle statt kurzlebiger Hilfsfunktionen

- **Aktueller Ansatz:** Jede Funktion öffnet selbst eine SQLite-Verbindung und schließt sie nicht explizit; Initialisierung ist ein separater manueller Aufruf.
- **Alternative:** Ein Repository-/Connection-Kontext mit explizitem Schließen, zentraler DB-Initialisierung, Migrationen, konfiguriertem Busy-Timeout und dokumentierter WAL-Strategie.
- **Trade-off:** Mehr Struktur und etwas mehr Setup. Dafür werden Transaktionen, parallele Leser/Schreiber und Fehlerbehandlung an einer Stelle geregelt. WAL verbessert die Leser-/Schreiber-Konkurrenz, hebt SQLite's einzelne gleichzeitige Schreibtransaktion aber nicht auf.

### 3. Validierte Regeldefinitionen statt lose YAML-Dictionaries

- **Aktueller Ansatz:** Regeln sind freie Dictionaries; ihre Felder werden erst während der Auswertung gelesen und teilweise mit `int(...)` umgewandelt.
- **Alternative:** Regeln beim Laden in typisierte Objekte überführen, Pflichtfelder, erlaubte Event-Felder, Severity, Schwellen und Zeitfenster vorab validieren.
- **Trade-off:** Ein Schema und eine Validierungsstufe müssen gepflegt werden. Dafür scheitert eine fehlerhafte Konfiguration früh und nachvollziehbar statt mitten in der Event-Auswertung.

### 4. Zustell-Outbox statt synchronem Telegram-Aufruf

- **Aktueller Ansatz:** Der Alerter sendet unmittelbar per HTTP und liefert lediglich `True` oder `False`.
- **Alternative:** Findings zunächst mit Zustellstatus in einer Outbox speichern; ein separater Dispatcher versendet mit Timeout, begrenzten Retries und idempotenter Kennung.
- **Trade-off:** Mehr Komponenten und Persistenzlogik. Dafür blockiert ein Telegram-Ausfall nicht die Erkennung und Zustellversuche gehen bei einem Prozessneustart nicht still verloren.

---

## 🔴 Was passiert, wenn...

| Situation | Verhalten anhand des Vorschlags | Erwartete Behandlung |
|---|---|---|
| **Die DB-Datei nicht existiert** | `sqlite3.connect` legt eine neue Datei an und der Parent-Pfad wird erstellt. Das Dashboard ruft aber `init_db()` nicht auf; die Abfrage kann deshalb mit „no such table“ scheitern. | Initialisierung/Migration beim Start ausführen und einen verständlichen Zustand für eine leere DB anzeigen. |
| **Zwei Prozesse gleichzeitig schreiben** | SQLite serialisiert Schreibzugriffe. Mit dem Standard-Timeout kann ein Prozess bei längerem Lock mit `database is locked` scheitern. Der Connection-Context schließt die Verbindung außerdem nicht. | Connection-Lifecycle, Busy-Timeout, WAL, Transaktionsgrenzen und Retry-Regeln explizit festlegen. |
| **Die Log-Datei rotiert (logrotate)** | `read_last_lines` liest beim Aufruf nur das aktuell unter dem Pfad erreichbare Ende. Es verfolgt weder Dateioffset noch Inode und verarbeitet rotierte Dateien nicht kontinuierlich. | Rotation/Truncation erkennen, alte und neue Datei kontrolliert abarbeiten und den letzten verarbeiteten Offset persistieren. |
| **Die Systemuhr springt (NTP)** | Die Jahresheuristik des Normalizers hängt von `datetime.now()` ab. Detector-Zeitstempel und lexikografische DB-Sortierung können zusätzlich inkonsistente Zeitfolgen erzeugen. | Ereigniszeit aus Logquelle und Erkennungszeit getrennt halten; Zeitzonen explizit führen und für Laufzeitmessungen monotone Zeit verwenden. |
| **Der Telegram-Token ist ungültig** | Telegram weist die Anfrage zurück; `send_finding` fängt die Ausnahme und liefert nur `False`. Der Grund bleibt für den Aufrufer unklar. | Auth-Fehler als Konfigurationsfehler sichtbar machen, Token geheim halten und keine endlosen Retries auf 401 ausführen. |
| **Ein Event ist 10 MB groß** | Es gibt keine Größenbegrenzung. Die komplette Zeile kann gelesen, per Regex verarbeitet, im `raw`-Feld gehalten und in SQLite gespeichert werden. | Maximalgröße an der Eingangsgrenze definieren; übergroße Events kontrolliert zurückweisen oder Rohdaten separat referenzieren. Nicht stillschweigend abschneiden. |
| **Ein User-Feld enthält ein Null-Byte** | Die gezeigten Modelle prüfen den Inhalt von `user` nicht. SQLite kann Text mit eingebettetem NUL speichern; nachgelagerte Werkzeuge und Anzeige können den Wert uneinheitlich verarbeiten. | Steuerzeichen in normalisierten Feldern validieren/escapen, den Fall sichtbar zählen und die Originalzeile nur als begrenzte Rohdatenreferenz behandeln. |
| **Der Normalizer trifft auf eine Zeile mit `\r\n`** | `normalizer/ssh.py` entfernt mit `rstrip("\r\n")` beide Zeilenabschlusszeichen. `collector/auth_log.py` entfernt zunächst nur `\\n`; bei direkter Übergabe bleibt `\\r` bis zum Parser erhalten. Die Pfade normalisieren also an unterschiedlichen Stellen. | Einen zentralen Zeilenabschluss-Schritt am Collector-Eingang definieren und für Datei-, Iterator- und direkte Parser-Aufrufe dieselbe Semantik testen. Der bestehende Collector-Befund dazu ist in `docs/REVIEW.md` separat dokumentiert. |

---

## Abschluss

Die vorgeschlagenen Module bringen eine erkennbare Grundstruktur mit, sind aber noch kein konsistentes, integriertes System. Vor dem Zusammenführen sollte zuerst die Paket- und Modellidentität geklärt werden; danach müssen Parser-/Regelvalidierung sowie DB- und Alert-Lifecycle mit den genannten Betriebsfällen abgesichert werden.

Diese Kritik bewertet die gelieferten Vorschläge und den sichtbaren Repository-Stand. Sie behauptet nicht, dass die noch nicht auf `main` vorhandenen Module bereits integriert oder produktiv getestet wurden.
