# Mini-SOC – Architecture Decision Records

## ADR-001: SQLite als lokale Persistenz

**Status:** Angenommen

**Kontext:** Mini-SOC läuft zunächst als kleine lokale Sicherheitszentrale ohne externen Datenbankdienst.

**Entscheidung:** Events und Findings werden in SQLite gespeichert. SQL-Werte werden parametrisiert, Verbindungen pro Aufruf geschlossen und ein Busy-Timeout verwendet; WAL ist für parallele Leser aktiviert.

**Folgen:** Keine zusätzliche Serverinstallation. SQLite serialisiert Schreibzugriffe; ein Prozess mit längerem Schreib-Lock kann andere Writer verzögern oder nach Timeout einen Fehler erhalten. Mehrere Hosts bzw. hohe Schreiblast erfordern eine erneute Architekturentscheidung.

## ADR-002: JSON-Vertrag mit Python-Dataclasses und Enums

**Status:** Angenommen

**Kontext:** Collector, Normalizer, Storage, Detectors und Alerter benötigen ein gemeinsames, kleines Austauschformat.

**Entscheidung:** Event und Finding werden in normalizer/schema.py zentral modelliert. EventAction und Severity sind geschlossene String-Enums; to_dict(), from_dict() und validate() bilden die gemeinsame Modell-API.

**Folgen:** Ein zusätzliches JSON-Schema-Paket ist zunächst nicht erforderlich. JSON-Serialisierung und Laufzeitvalidierung müssen über die Dataclass-Validatoren und Contract-Tests konsistent gehalten werden.

## ADR-003: YAML für deklarative Detector-Regeln

**Status:** Angenommen

**Kontext:** Erkennungsregeln sollen ohne Änderung der Engine angepasst werden können.

**Entscheidung:** Regeln werden als YAML geladen und mit yaml.safe_load eingelesen. Anschließend validiert load_rules IDs, Regelmenge, Match-Felder, Severity, Schwellen und Zeitfenster.

**Folgen:** Regeln sind für Menschen lesbar und versionierbar. YAML-Syntaxprüfung allein reicht nicht aus; die fachliche Validierung bleibt Pflicht.

## ADR-004: Telegram ist optionaler Alerter

**Status:** Angenommen

**Kontext:** Lokale Tests und Dashboard-Betrieb sollen ohne externe Credentials funktionieren.

**Entscheidung:** Token und Chat-ID kommen ausschließlich aus Umgebungsvariablen oder expliziten Funktionsargumenten. Fehlen sie, wird False zurückgegeben und keine Verbindung aufgebaut.

**Folgen:** Der restliche Kern kann ohne Telegram getestet werden. Zustellpersistenz, Retry-Queue und garantierte Zustellung sind noch nicht Teil des aktuellen Umfangs.


## ADR-005: Defensive Parser-Eingangsgrenzen

**Status:** Angenommen

**Kontext:** Logzeilen sind externe, potenziell fehlerhafte Eingaben. Ungültige Zeitstempel durften den Parser abbrechen; Steuerzeichen in Identitätsfeldern, ungültige IP-/Port-Werte und unbegrenzte Zeilenlängen waren nicht ausreichend behandelt.

**Entscheidung:** Der Normalizer akzeptiert nur String-Eingaben, begrenzt die Zeilenlänge auf 65.536 Unicode-Zeichen, markiert abgeschnittene Rohdaten, ordnet ungültige RFC3164-Zeitwerte als unknown ein und validiert SSH-IP/Port sowie Benutzer-/Host-Identifikatoren vor der Action-Zuweisung.

**Konsequenzen:** Fehlerhafte Daten brechen den Batch nicht wegen Kalenderfehlern ab und werden nicht als authentifizierte Login-Aktion klassifiziert. Überlange Rohdaten sind bewusst nicht vollständig rekonstruierbar; die Kürzung wird markiert. Die Annahme UTC und die Jahresheuristik bleiben eine bekannte RFC3164-Einschränkung.

**Alternativen:** Eingabe komplett verwerfen (würde Zählbarkeit/Forensik erschweren), Parser-Ausnahmen an den Aufrufer geben (kann Batches abbrechen) oder einen separaten Parsing-Status ins Event-Schema aufnehmen (würde den Contract erweitern).


### ADR-005 – Ergänzung: Grenze vor dem Parser

Der Collector setzt dieselbe zentrale MAX_LOG_LINE_LENGTH-Konstante wie der Normalizer ein. Er nutzt begrenztes readline und konsumiert überlange Zeilenreste chunkweise bis zum nächsten Zeilenabschluss. Damit wird nicht erst nach vollständiger Materialisierung der Zeile im Parser gekürzt.
