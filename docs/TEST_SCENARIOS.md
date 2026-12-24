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
