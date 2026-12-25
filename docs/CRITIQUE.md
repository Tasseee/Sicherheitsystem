# Mini-SOC – Kritische Annahmen und Integrationskritik

Diese Kritik bewertet die integrierte Zielstruktur. Konkrete Codebefunde stehen in REVIEW.md, defensive Eingabeszenarien in TEST_SCENARIOS.md.

## 🎯 Schwächste Annahmen (Top 5)

### 1. Letzte N Logzeilen sind ein ausreichender Collector

**Annahme:** Ein Snapshot der letzten Logzeilen reicht für den Betrieb.  
**Warum sie falsch sein könnte:** Neue Einträge nach dem Aufruf werden nicht verfolgt; Datei-Offets, Rotation und Replay sind nicht verwaltet.  
**Auswirkung:** Ereignisse können verpasst oder nach Neustarts doppelt verarbeitet werden.  
**Vorschlag:** Separaten Tail-Worker mit gespeichertem Offset, Rotationserkennung und Replay-Semantik planen.

### 2. Das Jahr eines RFC3164-Zeitstempels ist eindeutig

**Annahme:** Das Jahr lässt sich aus dem aktuellen Monat ableiten.  
**Warum sie falsch sein könnte:** Archivierte Logs, verspätete Zustellung und mehrere Jahreswechsel widerlegen diese Heuristik. Das Quellformat enthält keine Zeitzone.  
**Auswirkung:** Events können zeitlich falsch einsortiert werden.  
**Vorschlag:** Jahr und Quellzeitzone als explizite Importparameter definieren.

### 3. Ein Detector-Aufruf ist bereits eine vollständige Pipeline

**Annahme:** Die Funktion evaluate deckt laufende Erkennung ab.  
**Warum sie falsch sein könnte:** Sie verarbeitet nur die übergebenen Events; Scheduler, Cursor und Idempotenzschlüssel fehlen.  
**Auswirkung:** Wiederholte Läufe können dieselben Findings erneut erzeugen.  
**Vorschlag:** Orchestrator mit Zeitfenster-Cursor, Deduplizierung und Replay-Regeln ergänzen.

### 4. SQLite ist ohne Writer-Regel für beliebige parallele Prozesse geeignet

**Annahme:** Busy-Timeout und WAL lösen parallele Zugriffe vollständig.  
**Warum sie falsch sein könnte:** SQLite erlaubt mehrere Leser, aber nur einen aktiven Writer.  
**Auswirkung:** Schreibprozesse können warten oder nach Timeout fehlschlagen.  
**Vorschlag:** Single-Writer-Modell oder Queue/Writer-Komponente festlegen.

### 5. Lokales Dashboard und Telegram-Ausgabe benötigen keine Zugriffspolitik

**Annahme:** Lokaler Start und escaped Telegram-Text reichen aus.  
**Warum sie falsch sein könnte:** Findings und Event-Metadaten enthalten sensible Netzwerk- und Benutzerinformationen.  
**Auswirkung:** Ein exponiertes Dashboard oder zu ausführliche Meldungen geben interne Informationen preis.  
**Vorschlag:** Remote-Betrieb bis zur Einführung von Authentifizierung und Zugriffsschutz ausschließen.

## 🧪 Edge-Cases

| Fall | Was passiert aktuell | Was sollte passieren |
|---|---|---|
| Frische DB | Dashboard initialisiert Tabellen; andere Aufrufer müssen init_db selbst ausführen. | Initialisierung in jedem Entry-Point sicherstellen. |
| Zwei Prozesse schreiben gleichzeitig | SQLite wartet bis zum Timeout; danach kann ein Lock-Fehler entstehen. | Single-Writer oder Queue/Retry festlegen. |
| Logdatei rotiert | Snapshot-Funktion verfolgt Rotation nicht. | Rotation und Offset im Tail-Worker behandeln. |
| NTP korrigiert die Uhr rückwärts | detected_at kann zeitlich vor älteren Findings liegen. | Ereigniszeit und Erkennungszeit getrennt führen. |
| Telegram-Token ungültig | send_finding liefert False; keine Zustellhistorie. | Auth-Fehler als Konfigurationsstatus sichtbar machen. |
| Event ist 10 MB groß | Collector und Normalizer begrenzen einzelne Zeilen auf 65.536 Unicode-Zeichen und markieren Kürzungen. | Grenze gilt vor dem Parser; Speicherbedarf pro physischer Zeile bleibt begrenzt. |
| User-Feld enthält Null-Byte | Der Normalizer klassifiziert die Identität nicht als gültigen Login. | Steuer-/Format-/Surrogatzeichen in User-/Host-Identitäten führen zu unknown. |
| Normalizer erhält CRLF | parse_line und read_last_lines entfernen beide Abschlusszeichen. | Gemeinsame Normalisierung beibehalten und testen. |
| YAML-Regel hat unbekannte Match-Felder | load_rules weist das Feld zurück. | Verhalten beibehalten und Fehler eindeutig melden. |
| Event hat keine src_ip | Gruppierungsregel überspringt None. | Nicht-IP-Ereignisse nicht in einer gemeinsamen Null-Gruppe sammeln. |

## 🔄 Alternative Ansätze

### 1. Queue-basierte Verarbeitung
- **Aktueller Ansatz:** Module werden direkt aufgerufen und Storage öffnet pro Operation eine SQLite-Verbindung.
- **Alternative:** Eine Queue nimmt Events an; ein einzelner Writer persistiert und ein Detector-Worker verarbeitet Batches.
- **Trade-off:** Mehr Laufzeitstruktur, dafür definierte Reihenfolge und weniger konkurrierende DB-Schreibzugriffe.

### 2. Versioniertes Regelschema
- **Aktueller Ansatz:** YAML-Dictionaries werden beim Laden durch Python-Code validiert.
- **Alternative:** Typisierte Regelmodelle oder JSON-Schema mit Versionierung.
- **Trade-off:** Zusätzliche Schema-Pflege, dafür bessere Fehlerlokalisierung und Migration.

### 3. Herkunftskennung für Replay
- **Aktueller Ansatz:** Der Normalizer erzeugt pro Verarbeitung eine UUIDv4.
- **Alternative:** Zusätzlich Dateipfad/Offset oder Journal-Cursor als Idempotenzschlüssel speichern.
- **Trade-off:** Mehr Quellenmetadaten, dafür Duplikatvermeidung bei Replay.

## 🔴 Was passiert, wenn...

- **...die DB-Datei nicht existiert?** init_db legt Verzeichnis und Tabellen an. Ohne Initialisierung vor einer Abfrage fehlen die Tabellen.
- **...zwei Prozesse gleichzeitig schreiben?** SQLite serialisiert Writer; der zweite wartet bis zum Busy-Timeout und kann danach einen OperationalError erhalten.
- **...die Log-Datei rotiert?** Der aktuelle Collector-Snapshot verfolgt die Rotation nicht; ein Tail-Worker mit Dateiidentität und Offset ist Folgearbeit.
- **...die Systemuhr springt?** Eventzeit stammt aus dem Log, detected_at von der Systemuhr; Korrekturen können die Erkennungszeitfolge ändern.
- **...der Telegram-Token ungültig ist?** Die API weist die Anfrage zurück und send_finding liefert False; Token werden nicht geloggt.
- **...ein Event 10 MB groß ist?** Der Collector liest in begrenzten Chunks, verwirft den Rest der physischen Zeile und liefert maximal 65.536 Zeichen mit Kürzungsmarker; der Normalizer wendet dieselbe Grenze an.
- **...ein User-Feld ein Null-Byte enthält?** Der Normalizer klassifiziert dieses Feld nicht als Login-Identität; das Event wird als unknown repräsentiert.
- **...der Normalizer auf CRLF trifft?** parse_line entfernt sowohl CR als auch LF.

## Fazit

Die Core-Module und Tests sind integriert. Für zuverlässigen Dauerbetrieb fehlen insbesondere kontinuierliches Log-Tailing, ein Orchestrator für wiederholbare Detector-Läufe, ein klarer SQLite-Writer-Modus und Dashboard-Authentifizierung.


## Phase-B-Auflösung der Parser-Edge-Cases

- **NUL im User-Feld:** Wird nicht mehr als gültiger Login-Benutzer klassifiziert.
- **Zero-Width-/Unicode-Formatzeichen in Identitäten:** Werden zurückgewiesen; normale Unicode-Buchstaben bleiben grundsätzlich erlaubt.
- **Ungültiger RFC3164-Zeitstempel:** Liefert ein unknown-Event statt eines Parser-Abbruchs.
- **Überlange Zeile:** Wird am Normalizer-Eingang auf maximal 65.536 Zeichen begrenzt; abgeschnittener Rohtext trägt den Marker ...[truncated].
- **Eingebetteter Zeilenumbruch:** Wird als einzelnes unbekanntes Event behandelt, nicht in mehrere Events zerlegt.

Weiterhin offen bleiben das kontinuierliche Tailen samt Rotation/Offsets, Scheduler und Deduplizierung der Detector-Läufe, ein Single-Writer-/Queue-Modell für SQLite sowie Dashboard-Authentifizierung vor Remote-Betrieb.


### Phase-B-Ergänzung: Eingabegrenze vor dem Normalizer

Die Größenbegrenzung liegt jetzt auch vor dem Parser im Collector. Eine sehr lange physische Logzeile wird nicht mehr als ein unbeschränkter String eingelesen: Der Collector verwirft den Rest chunkweise, erzeugt einen markierten gekürzten Datensatz und setzt bei der nächsten physischen Zeile fort. Das reduziert das Risiko großer temporärer String-Allokationen.


## Phase-E-Entscheidungen zur Detector-Qualität

- Die feste Dreierliste der Regel-IDs wurde entfernt, damit zusätzliche YAML-Regeln keine Engine-Änderung benötigen.
- Einzelne Login-Baseline-Findings werden unterdrückt, wenn dasselbe Event bereits von einer Brute-Force- oder Distributed-Regel erfasst wurde.
- Überlappende Trefferfenster werden im selben Auswertungslauf je Gruppe zu einem Finding zusammengeführt.
- Verteilte Fehlversuche werden gegen einen gemeinsamen Benutzernamen über verschiedene Quell-IPs korreliert (6 Events / 3 IPs / 300 Sekunden).
- Persistente Deduplizierung über Prozessläufe ist bewusst noch offen; ebenso Low-and-Slow über Zeiträume jenseits des aktuellen Fensters.


## Phase 7 – Grenzen der zehn Regeln

Das aktuelle Regelpaket deckt Authentifizierungs- und einige Konto-/sudo-Ereignisse ab. Es ist kein vollständiger Endpunkt-Schutz: Prozessstarts, Netzwerkverbindungen, Dateiänderungen, Dienste und Betriebssystem-Audit-Events liefern noch keine kanonischen Events. Die sudo-Burst-Regel misst lediglich Aktionshäufigkeit und kann nicht beurteilen, ob ein konkreter Befehl gefährlich war. Schwellen sind Startwerte, keine universellen Regeln. Nächste Schritte: echte Betriebssystem-Collector, zusätzliche Contract-Felder nur mit Migration/Tests, danach persistente Eventfenster und Idempotenz.


## Detector-Edge-Cases – Phase-E-Auflösung

- Ein Event, das gleichzeitig Teil eines Password-Spray- und eines verteilten Konto-Angriffs ist, darf beide unabhängigen Findings stützen. Die frühere pauschale Unterdrückung konnte einen dieser Befunde verlieren.
- Ein Event ohne Wert für distinct_by zählt nicht als gültiger Beitrag zu einer Regel, die unterschiedliche Quellen oder Benutzer benötigt.
- Doppelte Event-IDs in einem evaluate-Batch werden nur einmal gezählt. Dies verhindert lokale Replay-Duplikate, ersetzt aber keinen persistenten Quellen-Cursor.
- Fehlende Pflichtfelder, ungültige Actions oder nicht valide UUIDs in übergebenen Event-Dictionaries werden verworfen statt in einer Detection weiterverarbeitet.
- Eine Regel, die nach demselben Feld gruppiert und Distinct-Werte verlangt, wird bereits beim Laden zurückgewiesen.


### Detector-Suppression – Nachprüfung des GRK-B-Befunds

Der pauschale Event-Index-Mechanismus bleibt bewusst bestehen, weil er für tatsächlich redundante Einzel-/Sammelmeldungen gebraucht wird. Er darf aber nicht zwischen unabhängigen Detection-Dimensionen eingesetzt werden. Die konto-weite Regel `repeated_failures_same_account` wird deshalb nicht mehr von IP-basiertem Bruteforce oder Distributed-Erkennung unterdrückt.

Fehlende Gruppierungswerte werden nicht zu einer gemeinsamen Null-Gruppe. IP-/Benutzer-Korrelation kann dadurch entfallen; die Event-ID-Baseline soll die einzelnen gültigen Events weiterhin sichtbar halten. Content-Deduplizierung bei verschiedenen UUIDs bleibt absichtlich außerhalb des aktuellen Contracts: Zwei Logzeilen mit gleicher Nutzlast können zwei reale Vorkommnisse sein.
