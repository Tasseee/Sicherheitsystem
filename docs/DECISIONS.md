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


## ADR-006: Erweiterbare Detector-Regeln und überlappungsfreie Findings

**Status:** Angenommen

**Kontext:** Die Engine war auf exakt drei Regel-IDs festgelegt. Überlappende Fenster konnten mehrere Findings für denselben Ereignis-Burst erzeugen; zusätzlich erzeugte die Low-Baseline weitere Findings für Events, die bereits in einem Brute-Force-Finding steckten. Eine Gruppierung nur nach Quell-IP deckte verteilte Versuche gegen denselben Account nicht ab.

**Entscheidung:** Regel-IDs werden eindeutig, aber nicht mehr fest vorgegeben. Die Engine unterstützt gleitende Fenster, optionale distinct_by/min_distinct-Bedingungen und suppress_if_matched_by auf vorher definierte Regeln. Überlappende qualifizierende Fenster werden pro Gruppe innerhalb eines evaluate-Aufrufs zusammengeführt. Eine neue Regel distributed_ssh_failures erkennt mindestens sechs fehlgeschlagene Anmeldungen gegen denselben Benutzer von mindestens drei unterschiedlichen Quell-IPs in 300 Sekunden. Die Low-Baseline wird für Events unterdrückt, die bereits in einem Brute-Force- oder verteilten Finding enthalten sind.

**Konsequenzen:** Die Regelmenge kann ohne Engine-Änderung erweitert werden. Fehlende src_ip-Werte werden weiterhin nicht als gemeinsame Gruppe gezählt. Zeitstempel, die nicht ISO-8601 mit Offset sind, führen nicht zum Abbruch der gesamten Auswertung, sondern werden mit Warnung übersprungen. Deduplizierung gilt nur innerhalb eines Aufrufs; persistente Idempotenz bleibt eine spätere Scheduler-/Storage-Aufgabe. Die Schwellenwerte sind ein vorsichtiger Startpunkt und müssen mit synthetischen Testdaten und später realitätsnahen, anonymisierten Testdaten überprüft werden.

**Alternativen:** Weiterhin feste IDs (verhindert Erweiterung), bloße Schwellenanhebung der Einzel-IP-Regel (erkennt verteilte Quellen nicht), oder ein separates Correlation-Modul (größerer Umbau und zusätzliche Laufzeitkomplexität).


## ADR-007: Zehn defensive Basisregeln für Phase 7

**Status:** Angenommen

**Kontext:** Die ursprünglichen vier Regeln deckten vor allem Login-Fehler und externe Root-Logins ab. Neue Benutzerkonten, sudo-Aktivität und mehrere verwandte Login-Muster brauchten eigene Detection-Regeln, ohne das Event-Schema zu erweitern.

**Entscheidung:** Sechs YAML-Regeln ergänzen den Bestand auf zehn: Passwort-Spraying von einer Quelle, wiederholte Fehler gegen dasselbe Konto, mehrere Benutzeranlagen auf einem Host, einzelne Benutzeranlage, sudo-Aktions-Burst und wiederholte externe Root-Logins. Wo ein höher priorisiertes Sammel-Finding dieselben Events enthält, unterdrückt die nachfolgende Einzel-/Baseline-Regel ihre redundante Meldung.

**Konsequenzen:** Die Erkennung nutzt nur die vorhandenen Actions und Event-Felder. Die sudo-Regel erkennt Häufigkeit, nicht den Inhalt eines Befehls, weil der bestehende Event-Vertrag kein normalisiertes command-Feld enthält. Schwellenwerte sind Startwerte und müssen im jeweiligen Heimnetz beobachtet und angepasst werden. Die Regeln arbeiten auf dem jeweils übergebenen Batch; ein permanenter Scheduler und dauerhafte Deduplizierung fehlen weiterhin.

**Alternativen:** Das Event-Schema um Kommando-/Prozessdetails erweitern (separates Contract-/Migrationsthema), ausschließlich Einzelereignisse melden (mehr Alarmrauschen) oder einen externen SIEM-Regelsatz verwenden (größere Abhängigkeit).


## ADR-008: Korrekte Zählung und unabhängige Detection-Dimensionen

**Status:** Angenommen

**Kontext:** Die Phase-7-Engine konnte dieselbe Event-ID mehrfach zählen, Events ohne distinct_by-Wert zur Mindestanzahl beitragen lassen und eine eigenständige Password-Spray-Regel durch eine Distributed-Regel unterdrücken. Außerdem akzeptierte der Regel-Loader eine unmögliche Konfiguration, in der group_by und distinct_by dasselbe Feld waren.

**Entscheidung:** evaluate validiert jedes Event gegen den kanonischen Event-Contract, überspringt ungültige Einträge mit knapper Warnung und zählt eine Event-ID pro Auswertung höchstens einmal. Regeln mit distinct_by zählen nur Events mit einem nicht-leeren String in diesem Feld. Der Loader weist group_by == distinct_by zurück. Password-Spray und Distributed-SSH-Findings bleiben unabhängige Erkennungen; die Regel-Unterdrückung bleibt für echte Sammel-/Detail- bzw. Baseline-Duplikate erhalten.

**Konsequenzen:** Fehlerhafte oder doppelt übergebene Event-Objekte blähen Schwellwerte nicht auf. Eine einzelne Aktivität kann mehrere Findings erzeugen, wenn sie unabhängige Muster erfüllt. Die Deduplizierung gilt nur innerhalb eines evaluate-Aufrufs; erneutes Einlesen derselben Rohzeile mit einer neuen UUID benötigt weiterhin stabile Collector-Cursor/Quell-Offsets.

**Alternativen:** Globale Unterdrückung aller Events nach einem High-Finding (verliert unabhängige Muster), nur die Distinct-Anzahl ohne Event-Contract-Prüfung zählen (lässt ungültige Events in der Schwelle) oder Deduplizierung ausschließlich im Storage vornehmen (zu spät, wenn evaluate vor dem Insert läuft).


## ADR-009: Suppression nur für fachlich redundante Findings

**Status:** Angenommen

**Kontext:** Die Detection-Engine unterdrückt Event-Indizes einer früheren Regel in nachfolgenden Regeln. Bei `repeated_failures_same_account` konnte ein SSH-Bruteforce-Cluster einen Teil der Events abdecken; die verbleibenden Events reichten dann nicht mehr für das konto-weite Schwellwert-Finding. Dadurch ging eine eigenständige Erkennungsdimension verloren.

**Entscheidung:** `repeated_failures_same_account` unterdrückt nicht länger Events aus `ssh_bruteforce` oder `distributed_ssh_failures`. Die Regel kann parallel zu den quellen-/verteilungsbezogenen Findings feuern. Suppression bleibt bei fachlich redundanten Einzel-/Sammel-Paaren erhalten: `single_failed_login` gegenüber qualifizierenden Sammelregeln, `user_account_created` gegenüber dem Benutzeranlagen-Burst und `root_login_external` gegenüber wiederholten externen Root-Logins derselben IP.

**Konsequenzen:** Ein Incident kann mehrere Findings mit unterschiedlichen Blickwinkeln erzeugen. Das ist bewusst einer möglichen False-Negative-Unterdrückung vorzuziehen. Die spätere Alarm-Outbox kann Findings gruppiert darstellen, ohne die Detection-Evidenz zu verwerfen.

**Alternativen:** Partielle Cluster-Überlappung per Index weiter unterdrücken (verliert unabhängige Signale), nur vollständige Gleichheit der Event-Mengen unterdrücken (erfordert neue Matching-Semantik) oder Suppression ganz entfernen (erzeugt mehr redundante Baseline-Meldungen).
