# Mini-SOC – Red-Team-Test-Szenarien

Diese Szenarien sind defensive Testdaten für Parser und Erkennungsregeln.

| # | Szenario | Beispiel-Logzeile / Eingabe | Erwartetes Verhalten | Typische Lücke |
|---:|---|---|---|---|
| 01 | Klassischer SSH-Bruteforce | Fünf Failed-password-Zeilen von 1.2.3.4 innerhalb 60 Sekunden | Fünf login_failed-Events; ssh_bruteforce mit high | Fehlende Gruppierung oder falsches Zeitfenster |
| 02 | Username-Enumeration | Invalid user guest from 1.2.3.5 port 22 | login_failed; Wiederholungen zählen | Invalid user wird verworfen |
| 03 | Erfolg nach mehreren Fehlern | Failed password, danach Accepted password for alice | Fehler und login_success getrennt erhalten | Nur Fehlversuche werden gespeichert |
| 04 | Root-Login von globaler IP | Accepted publickey for root from 9.9.9.9 port 22 ssh2 | root_login_external, medium | Private IPs werden fälschlich als extern gewertet |
| 05 | Login um 03:00 | Accepted password für einen Benutzer um 03:00 | Eventzeit korrekt speichern; Anomalie-Regel separat bewerten | Uhrzeit wird mit Erkennungszeit verwechselt |
| 06 | Neue User-Anlage | useradd: new user: name=backup, UID=1001 | user_added, user=backup, src_ip=null | Nullable IP wird nicht unterstützt |
| 07 | Sudo-Aktion | sudo: alice : TTY=pts/0 ; USER=root ; COMMAND=/usr/bin/id | sudo_command, user=alice | Syslog-Programmtag wird doppelt erwartet |
| 08 | Verbindungs-Flood ohne Auth-Ergebnis | Mehrere Connection-closed-Meldungen | Keinen Login-Erfolg konstruieren | Jede SSH-Zeile wird als Login gewertet |
| 09 | Verteilte Fehlversuche | Wenige Fehler von vielen unterschiedlichen IPs | Kein einzelner IP-Bruteforce-Befund | Nur eine Gruppierungsdimension |
| 10 | Low-and-Slow | Ein Fehlversuch pro IP in langen Abständen | 60-Sekunden-Regel löst nicht aus | Kurzes Zeitfenster wird als vollständige Abdeckung missverstanden |
| 11 | Leerer Benutzer | Failed password for  from 1.2.3.4 port 22 | Nicht als gültiger Benutzer-Login klassifizieren | Leerer Name wird als legitimes Event übernommen |
| 12 | Unicode und Zero-Width | User-Feld enthält Unicode oder unsichtbare Formatzeichen | Rohwert kontrolliert erhalten und Ausgabe escapen | Visuell ähnliche Namen werden falsch angezeigt |
| 13 | Ungültiger Zeitstempel | Foo 99 99:99:99 host sshd: Failed password ... | Kein gültiges Event mit erfundenem Datum speichern | Regex-Form wird mit Kalender-Validierung verwechselt |
| 14 | Steuerzeichen in Rohdaten | Logtext enthält eingebettete Steuerzeichen/Zeilenumbrüche | Nicht als zweite Logzeile behandeln; Anzeige escapen | Log-Injection in Ausgabe |
| 15 | Extrem lange Zeile | Ungewöhnlich große einzelne Log-Zeile | Eingangsgrenze und kontrollierte Verwerfung/Messung | Unbegrenzter Speicherverbrauch |

## Abnahme

- Parser-Tests prüfen Actions und optionale Felder.
- Detector-Tests prüfen Schwellen, Zeitfenster und Gruppierung.
- Vor Dauerbetrieb sind Regressionstests für Steuerzeichen und Größenlimits erforderlich.


## Auswertung nach Phase-B-Normalizer-Fix

| # | Ergebnis nach Fix | Regressionstest |
|---:|---|---|
| 11 | Leerer Username wird durch das vollständige Nachrichtenformat nicht als Login klassifiziert. | Vorhandener test_parse_invalid_user prüft den Invalid-User-Pfad; zusätzliche Leerstring-Absicherung bleibt sinnvoll. |
| 12 | Unicode-Buchstaben bleiben möglich; Zero-Width-/Formatzeichen in User-Identitäten ergeben unknown. | test_zero_width_username_is_not_classified_as_login |
| 13 | Ungültiger Monat, unmöglicher Tag und ungültige Uhrzeit ergeben unknown, ohne Parser-Abbruch. | test_invalid_timestamp_is_unknown_not_exception |
| 14 | Steuerzeichen in User-Identitäten und eingebettete Zeilenumbrüche ergeben kein klassifiziertes Login; die Zeile wird nicht aufgesplittet. | test_control_character_username_is_not_classified_as_login, test_embedded_newline_is_not_split_into_extra_event |
| 15 | Überlange Zeilen ergeben unknown; gespeicherter Rohtext ist auf 65.536 Zeichen begrenzt und markiert. | test_oversized_line_is_bounded_and_marked |

Hinweis: Ein unknown-Event erhält weiterhin einen ingestion-nahen UTC-Zeitstempel, wenn die Logzeit nicht parsebar ist. Für revisionssichere Zeitquellen müssen Quelljahr/-zeitzone später explizit konfigurierbar werden.


### Szenario 15 – Collector-Eingangsgrenze

Zusätzlich zum Normalizer-Test wird eine physische Logzeile mit dem 20-fachen der erlaubten Länge durch read_last_lines gelesen. Erwartung: Die gelieferte Zeile hat höchstens 65.536 Zeichen, endet mit ...[truncated], der Rest wird verworfen und die folgende normale Zeile bleibt verfügbar. Abgedeckt durch test_read_last_lines_bounds_single_huge_line_and_continues und test_read_last_lines_keeps_exact_maximum_length.


### Szenarien 11 und 12 – zusätzliche Identitäts-Regressionen

- Szenario 11: Eine leere Username-Position wird als unknown klassifiziert. Test: test_empty_username_is_not_classified_as_login.
- Szenario 12: Ein legitimer Unicode-Buchstabe im Benutzernamen bleibt zulässig, während unsichtbare Formatzeichen abgewiesen werden. Test: test_unicode_letter_username_is_preserved plus test_zero_width_username_is_not_classified_as_login.
