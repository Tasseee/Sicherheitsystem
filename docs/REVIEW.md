# Mini-SOC – Integrations- und Code-Review

Stand: Phase-7-Regelpaket mit zehn integrierten Regeln. Die Detector-Änderung wird über Regressionstests und GitHub Actions auf Python 3.11, 3.12 und 3.13 abgenommen.

## Collector – src/collector/auth_log.py

### 🚨 BLOCKER
- Keine Blocker für read_last_lines im getesteten Umfang festgestellt.

### ⚠️ WARNUNG
- Die Funktion liest nur die letzten N Zeilen; kontinuierliches Tailen fehlt.
- Datei-Rotation, Truncation und persistente Offsets sind nicht implementiert.
- PermissionError wird nicht abgefangen.
- Collector und Normalizer wenden eine zentrale Grenze von 65.536 Unicode-Zeichen an; kontinuierliches Tailen fehlt weiterhin.

### 💡 VORSCHLAG
- Separaten Tail-Worker mit Offset und Rotationserkennung ergänzen.
- Zähler für verworfene bzw. gekürzte Zeilen ergänzen.

### ✅ WAS GUT IST
- deque(maxlen=n) begrenzt den Speicher.
- n <= 0 liefert eine leere Liste.
- UTF-8-Fehler brechen das Lesen nicht ab.
- CRLF und LF werden entfernt.
- Fehlende Dateien werden mit einer Pfadwarnung behandelt.

## Normalizer – src/normalizer/

### 🚨 BLOCKER
- Keine Blocker im aktuellen Unit-Test-Umfang festgestellt.

### ⚠️ WARNUNG
- Das Jahr eines RFC3164-Zeitstempels wird heuristisch aus dem aktuellen Monat abgeleitet.
- RFC3164 enthält keine Zeitzone; die Implementierung interpretiert die Werte als UTC.
- Unparsebare Zeilen werden als unknown-Event mit Host unknown und aktueller Zeit repräsentiert.
- SSH-IP/Port werden auf gültige IPv4-/IPv6-Adressen bzw. den Bereich 1–65535 geprüft.
- Benutzernamen mit Leerzeichen werden nicht unterstützt.

### 💡 VORSCHLAG
- Quelljahr und Quellzeitzone als explizite Parserparameter anbieten.
- Parsingfehler getrennt von fachlich unbekannten Actions erfassen.

### ✅ WAS GUT IST
- Event und Finding sind zentral definiert.
- Action- und Severity-Werte sind geschlossene String-Enums.
- Event.validate prüft UUIDv4 und zeitzonenbewusste Zeitstempel.
- Finding.validate prüft Severity und positive Event-Anzahl.
- SSH-Nachrichten werden mit fullmatch statt ungeankerter Teilsuche geprüft.

## Storage – src/storage/

### 🚨 BLOCKER
- Keine SQL-Injection-Stelle in den geprüften CRUD-Queries festgestellt; Werte werden parametrisiert gebunden.

### ⚠️ WARNUNG
- SQLite erlaubt nur einen aktiven Writer; Busy-Timeout ersetzt keine Retry-Queue.
- init_db muss vor Storage-Zugriffen aufgerufen werden.
- insert_event ergänzt fehlende ID und Zeitstempel, obwohl beide Felder im kanonischen Event Pflichtfelder sind.
- Eine Aufbewahrungs-/Löschroutine fehlt.
- Zeitstempel werden beim Speichern nach UTC normalisiert.

### 💡 VORSCHLAG
- Single-Writer-Betrieb oder Queue/Retry dokumentieren.
- Aufbewahrungsfrist und Backup festlegen.
- Indizes anhand realer Abfrageprofile ergänzen.

### ✅ WAS GUT IST
- SQL-Werte in INSERT- und LIMIT-Queries sind parametrisiert.
- Verbindungen werden auch bei Fehlern geschlossen.
- Busy-Timeout und WAL sind gesetzt.
- Events und Findings werden vor dem Speichern validiert.
- Abfragelimits sind nach oben begrenzt.

## Detectors – src/detectors/

### 🚨 BLOCKER
- Keine Blocker in den zehn eingebauten Regeln und dem aktuellen automatisierten Testumfang festgestellt.

### ⚠️ WARNUNG
- Regel-IDs sind jetzt erweiterbar und müssen nur eindeutig sein; das Regelschema wird feldweise validiert.
- Findings können über mehrere evaluate-Aufrufe erneut entstehen; persistente Deduplizierung fehlt weiterhin.
- Innerhalb eines evaluate-Aufrufs werden niedrig priorisierte Findings unterdrückt, wenn die zugehörigen Events bereits in höher priorisierten Brute-Force-, Distributed-, Password-Spray-, Account- oder Root-Login-Findings enthalten sind.
- detected_at stammt von der aktuellen Systemuhr.
- Ein Scheduler oder Event-Worker ist nicht vorhanden; die neue Distributed-Regel wertet nur den jeweils übergebenen Batch aus.

### 💡 VORSCHLAG
- Idempotenzschlüssel für Regel und Eventfenster definieren.
- Deduplizierung über mehrere evaluate-Aufrufe persistent implementieren.

### ✅ WAS GUT IST
- YAML wird mit safe_load geladen und fachlich validiert.
- Regel-IDs, Severity, Match-Felder und Zeitfenster werden geprüft.
- Events ohne Gruppierungswert werden übersprungen.
- Zeitstempel müssen einen Offset besitzen und werden zum Vergleich nach UTC überführt.
- root_login_external verlangt eine global erreichbare IP.

## Alerter – src/alerter/telegram.py

### 🚨 BLOCKER
- Keine Blocker in Formatierung und Credential-Leerfalltest festgestellt.

### ⚠️ WARNUNG
- Outbox und Retry-Queue fehlen.
- False unterscheidet Auth-, Rate-Limit- und Netzwerkfehler nicht.
- Zustellhistorie und Rate-Limit-Verwaltung fehlen.
- Die Finding-Beschreibung wird an Telegram übermittelt; Datenminimierung liegt beim Detector.

### 💡 VORSCHLAG
- Zustellstatus persistent speichern und begrenzte Retries ergänzen.
- Fehlgeschlagene Zustellungen separat überwachen.

### ✅ WAS GUT IST
- Token und Chat-ID kommen aus Umgebungsvariablen oder Argumenten.
- Ohne Credentials wird keine Netzwerkverbindung aufgebaut.
- Dynamische Textfelder werden HTML-escaped.
- Der HTTP-Aufruf besitzt ein Timeout.
- Fehlerlogs enthalten weder Token noch vollständige Request-URL.

## Dashboard – dashboard/app.py

### 🚨 BLOCKER
- Kein Blocker für die getestete lokale Read-only-Nutzung festgestellt. **Remote-Betrieb bleibt bis zur Einführung von Authentifizierung und Zugriffsschutz gesperrt.**

### ⚠️ WARNUNG
- Authentifizierung und Rollenmodell sind nicht implementiert.
- Remote-Betrieb ist vor Einführung von Zugriffsschutz nicht freigegeben.
- Tabellen nutzen feste Recent-Limits; Pagination und ein persistenter Refresh-/Live-Modus fehlen.
- Der CI-Smoke-Test prüft, dass alle sechs Seiten ohne Streamlit-App-Ausnahme starten. Er ersetzt keine visuelle Browserprüfung, keinen Berechtigungstest und keinen Integrationstest gegen echte Betriebssystem-Collector.

### 💡 VORSCHLAG
- Authentifizierung und Zugriffsschutz vor Remote-Betrieb ergänzen.
- Pagination und ein kontrolliertes Refresh-Intervall bei wachsendem Datenvolumen einführen.
- Browserbasierte UX-Prüfung ergänzen, sobald das Dashboard stärker interaktiv wird.

### ✅ WAS GUT IST
- Sechs Seiten: Übersicht, Findings/Alarme, Events/Log-Explorer, Detection-Regeln, Systemstatus und Einstellungen/Informationen.
- Kennzahlen und verständliche Regelbezeichnungen sind vorhanden.
- Events und Findings werden getrennt angezeigt; Such-/Filterfunktionen sind vorhanden.
- Rohlogs sind nicht standardmäßig im Event-Explorer sichtbar.
- Dynamische HTML-Texte werden escaped; reduzierte Bewegung wird respektiert.
- Datenbankinitialisierung wird beim Start aufgerufen; Stacktraces werden nicht an Dashboard-Nutzer ausgegeben.
- GitHub Actions startet alle sechs Seiten per Streamlit AppTest auf Python 3.11, 3.12 und 3.13.

## Gesamturteil

Die vorgegebene Zielstruktur ist implementiert und die automatisierte Testsuite ist grün. Vor Dauer- oder Remote-Betrieb bleiben insbesondere kontinuierliches Log-Tailing, Zeitquellen-/Jahreszuordnung, Detector-Idempotenz, SQLite-Writer-Strategie und Dashboard-Authentifizierung offen.


## Phase-B-Nachprüfung – Normalizer-Eingangsgrenzen

Die folgenden Punkte aus Critique/Test-Szenarien wurden nach dem ursprünglichen Review behoben:

- **Zeitstempel:** Unbekannter Monat, unmögliches Kalenderdatum und ungültige Uhrzeit werden als unknown behandelt statt KeyError/ValueError nach außen zu werfen.
- **IP/Port:** SSH-Login-Aktionen werden nur bei parsebarer IPv4-/IPv6-Adresse und Port 1–65535 vergeben.
- **Identitätsfelder:** Unicode-Steuer-/Format-/Surrogatzeichen und überlange Benutzer-/Hostwerte führen zu unknown, nicht zu einer klassifizierten Login-Aktion.
- **Zeilengröße:** Einzelzeilen sind auf 65.536 Unicode-Zeichen begrenzt; raw wird bei Überschreitung markiert gekürzt.
- **Zeileninjektion:** Eine eingebettete zweite Zeile wird nicht als zweites Event aus einer einzelnen Parser-Eingabe interpretiert.

Regressionsteststand nach dieser Änderung: **40 Tests bestanden** (31 vorherige Tests plus 9 neue Parser-Regressionstests). Der lokale Testlauf erfolgte in einem rekonstruierten Arbeitsverzeichnis aus dem zum Commit gehörenden GitHub-Dateistand; ein direktes git clone war in der Umgebung wegen DNS nicht verfügbar. Das Dashboard wurde nicht interaktiv gestartet.


### Collector-Nachprüfung – maximale Zeilenlänge

Die frühere Warnung zur fehlenden maximalen Zeilenlänge ist für den Snapshot-Collector adressiert: read_last_lines liest nun mit begrenzten Chunks, gibt überlange Zeilen markiert und gekürzt zurück und verarbeitet die Folgezeile weiter. Datei-Rotation, persistente Offsets und kontinuierliches Tailen bleiben offen.


### Abschließender Phase-B-Teststand

Nach den zusätzlichen Szenarien 11 und 12 umfasst die lokal ausgeführte Regressionstestsuite **44 bestandene Tests**: 31 bisherige Tests, 9 Parser-Regressionen, 2 Collector-Grenztests und 2 Identitäts-Edge-Cases. compileall war ebenfalls erfolgreich.


### Phase-E-Nachprüfung – Detector-Engine

- Feste Liste von drei IDs entfernt; Regel-IDs dürfen erweitert werden, bleiben eindeutig und werden weiterhin streng validiert.
- Sliding windows fassen überlappende qualifizierende Fenster je Gruppe zu einem Finding zusammen.
- distinct_by/min_distinct ermöglicht Mehrquellen-Erkennung; die neue Distributed-Regel sucht nach mindestens sechs SSH-Fehlversuchen gegen denselben Benutzer aus mindestens drei IPs in fünf Minuten.
- suppress_if_matched_by reduziert redundante Low-Baseline-Findings für Events, die bereits von einer früheren Regel abgedeckt wurden.
- Ungültige Event-Zeitstempel werden mit einer gekürzten ID protokolliert und übersprungen, statt die gesamte Auswertung abzubrechen.
- Die Deduplizierung ist in-memory und gilt nur pro evaluate-Aufruf. Wiederholte Prozessläufe können weiterhin identische Findings erzeugen; dafür braucht es später einen persistierten Idempotenzschlüssel.
- Der Bestand umfasst zehn eingebaute Regeln. Weitere Prozess-, Datei- und Netzwerkregeln benötigen zusätzliche Collector-Quellen und sind nicht durch die aktuellen Auth-Events abgedeckt.


## Phase-7-Nachprüfung – zehn eingebaute Regeln

- Sechs zusätzliche YAML-Regeln decken Passwort-Spraying, wiederholte Konto-Fehler, neue Benutzer, Benutzeranlage-Bursts, sudo-Bursts und wiederholte externe Root-Logins ab.
- Die Regeldatei enthält jetzt zehn eindeutige IDs; load_rules akzeptiert die erweiterbare Menge und validiert die verwendeten Felder, Schwellen, distinct-Bedingungen und Suppressions-Reihenfolge.
- Regressionstests prüfen sowohl Treffer als auch negative Fälle (zu wenige Benutzer, private IP, verschiedene Hosts und Baseline-Unterdrückung).
- Grenzen: sudo_command_burst misst nur die Häufigkeit von sudo-Events; das aktuelle Event-Schema enthält keinen separaten normalisierten Befehlsinhalt.
- Die Erkennung ist batch-basiert. Scheduler, persistente Deduplizierung und weitere Prozess-/Datei-/Netzwerk-Collector sind weiterhin offen.


## Detector-Nachprüfung – Phase-E-Härtung

Die nachträgliche Prüfung hat folgende konkrete Fehlstellen geschlossen:

- **Unabhängige Muster:** Password-Spray wird nicht mehr durch eine Distributed-SSH-Regel unterdrückt. Beide Findings können bei gleichzeitig erfüllten Bedingungen erscheinen.
- **Distinct-Werte:** Events ohne nicht-leeren String für distinct_by werden vor der Zeitfensterzählung ausgeschlossen und können den Event-Schwellwert nicht auffüllen.
- **Doppelte Event-IDs:** Eine Event-ID wird pro evaluate-Aufruf höchstens einmal gezählt.
- **Event-Contract:** Dictionaries und Event-Objekte werden vor Auswertung zu einem Event normalisiert und validiert. Ungültige Einträge werden protokolliert übersprungen.
- **Unmögliche YAML-Regel:** group_by und distinct_by dürfen nicht dasselbe Feld sein.
- **Zeitfenstergrenze:** Ein Event genau am Ende des Fensters bleibt eingeschlossen; die vorhandene Vergleichslogik verwendet weiterhin eine inklusive Grenze.

Sechs neue Regressionstests decken diese Fälle ab. Die endgültige Abnahme erfolgt über den GitHub-Actions-Lauf auf dem neuen main-Commit.
