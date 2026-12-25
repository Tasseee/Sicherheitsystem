# Mini-SOC – Red-Team-Test-Szenarien

Diese Szenarien sind defensive Testdaten für Parser und Erkennungsregeln.

| # | Szenario | Beispiel-Logzeile / Eingabe | Erwartetes Verhalten | Typische Lücke |
|---:|---|---|---|---|
| 01 | Klassischer SSH-Bruteforce | Fünf Failed-password-Zeilen von 1.2.3.4 innerhalb 60 Sekunden | Fünf login_failed-Events; ssh_bruteforce mit high | Fehlende Gruppierung oder falsches Zeitfenster |
| 02 | Username-Enumeration | Invalid user guest from 1.2.3.5 port 22 | login_failed; Wiederholungen zählen | Invalid user wird verworfen |
| 03 | Erfolg nach mehreren Fehlern | Failed password, danach Accepted password for alice | Fehler und login_success getrennt erhalten | Nur Fehlversuche werden gespeichert |
| 04 | Root-Login von globaler IP | Accepted publickey for root from 9.9.9.9 port 22 ssh2 | root_login_external, medium | Private IPs werden fälschlich als extern gewertet |
| 05 | Login um 03:00 | Accepted password für einen Benutzer um 03:00 | Eventzeit korrekt speichern; Anomalie-Regel separat bewerten | Uhrzeit wird mit Erkennungszeit verwechselt |
| 06 | Neue User-Anlage | useradd: new user: name=backup, UID=1001 | user_added sowie user_account_created (medium); ab 3 Anlagen auf demselben Host in 600 Sekunden multiple_user_accounts_created (high) | Nullable IP wird nicht unterstützt |
| 07 | Sudo-Aktion | sudo: alice : TTY=pts/0 ; USER=root ; COMMAND=/usr/bin/id | sudo_command, user=alice; ab 5 Aktionen desselben Benutzers in 300 Sekunden sudo_command_burst (medium) | Syslog-Programmtag wird doppelt erwartet |
| 08 | Verbindungs-Flood ohne Auth-Ergebnis | Mehrere Connection-closed-Meldungen | Keinen Login-Erfolg konstruieren | Jede SSH-Zeile wird als Login gewertet |
| 09 | Verteilte Fehlversuche | Mindestens sechs fehlgeschlagene Logins gegen denselben Benutzer von mindestens drei Quell-IPs in 300 Sekunden | distributed_ssh_failures, high; kein einzelner IP-Bruteforce muss auslösen | Fehlende distinct_by-/Mehrquellen-Korrelation |
| 10 | Low-and-Slow | Einzelne Fehlversuche liegen weit mehr als 300 Sekunden auseinander | Keine der aktuellen Burst-Regeln löst aus; Langzeitkorrelation bleibt offen | Kurzes Zeitfenster wird als vollständige Abdeckung missverstanden |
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


## Detector-Auswertung nach Phase E

| Szenario | Aktueller Engine-Status | Automatisierte Abdeckung |
|---:|---|---|
| 01 | Erkannt: ssh_bruteforce ab 5 Events einer IP in 60 Sekunden | test_bruteforce_triggers |
| 02 | Parser erzeugt login_failed; Wiederholungen derselben IP zählen in ssh_bruteforce | test_bruteforce_triggers |
| 03 | Beide Event-Arten bleiben getrennt; eine zeitliche Erfolg-nach-Fehler-Korrelation ist noch nicht implementiert | bestehende Parser-Tests; Korrelation offen |
| 04 | Erkannt: root_login_external bei globaler IP | test_root_external_login |
| 05 | Noch keine Uhrzeit-/Verhaltensanomalie-Regel | geplant für Phase 8 |
| 06 | Erkannt: einzelne Anlage via user_account_created; 3 Anlagen/Host/600s werden zu multiple_user_accounts_created aggregiert | test_single_account_creation_is_alerted, test_account_creation_burst_aggregates_and_suppresses_single_alerts |
| 07 | Erkannt: 5 sudo-Events desselben Benutzers innerhalb 300s via sudo_command_burst | test_sudo_burst_detects_repeated_sudo_activity_by_one_user |
| 08 | Unbekannte Connection-Meldungen werden nicht als Login klassifiziert | Parser-Unknown-Verhalten |
| 09 | Erkannt: mindestens 6 Fehler, 3 Quellen, gleicher Benutzer, 300 Sekunden | test_distributed_failed_logins_trigger_for_same_user |
| 10 | Nicht erkannt bei Abständen oberhalb 300 Sekunden; erwartete Grenze der aktuellen Burst-Regeln | test_distributed_rule_enforces_time_window |
| 11 | Leere Identität wird als unknown klassifiziert | test_empty_username_is_not_classified_as_login |
| 12 | Normale Unicode-Buchstaben bleiben; Format-/Zero-Width-Zeichen werden abgewiesen | Unicode-/Zero-Width-Parser-Tests |
| 13 | Ungültiger Zeitstempel wird als unknown behandelt | test_invalid_timestamp_is_unknown_not_exception |
| 14 | Steuerzeichen-/Zeileninjektionsfälle werden nicht als gültige Login-Identität/Event klassifiziert | Parser-Regressionstests |
| 15 | Überlange Zeile wird begrenzt und markiert | Collector- und Normalizer-Grenztests |

Die neue Distributed-Regel ist eine gezielte Burst-Erkennung, keine allgemeine Erkennung aller verteilten oder lang laufenden Muster. Insbesondere Szenario 10 bleibt bewusst offen und wird nicht als erkannt ausgewiesen.


## Phase-7-Regeltests – sechs zusätzliche Detection-Fälle

| Regel-ID | Erkennungslogik | Regressionstests |
|---|---|---|
| password_spray_from_source | 8 fehlgeschlagene Logins von einer Quell-IP gegen mindestens 5 Benutzer innerhalb 300 Sekunden | test_password_spray_detects_many_users_from_one_source, test_password_spray_requires_five_distinct_users |
| repeated_failures_same_account | 8 fehlgeschlagene Logins gegen dasselbe Konto innerhalb 300 Sekunden | test_repeated_failures_same_account_detects_slow_single_source_attempts |
| multiple_user_accounts_created | 3 Benutzeranlagen auf demselben Host innerhalb 600 Sekunden | test_account_creation_burst_aggregates_and_suppresses_single_alerts, test_account_creation_burst_is_separated_by_host |
| user_account_created | einzelnes user_added-Event | test_single_account_creation_is_alerted |
| sudo_command_burst | 5 sudo_command-Events desselben Benutzers innerhalb 300 Sekunden | test_sudo_burst_detects_repeated_sudo_activity_by_one_user |
| repeated_external_root_logins | 3 erfolgreiche Root-Logins derselben globalen IP innerhalb 300 Sekunden | test_repeated_external_root_logins_are_aggregated, test_repeated_root_logins_from_private_source_do_not_trigger_external_rule |

Die Schwellen bewerten Häufigkeit und Gruppierung, nicht die Legitimität einer Aktion. Insbesondere bedeutet ein sudo-Burst allein nicht, dass ein Befehl schädlich war; die aktuelle Event-Struktur speichert den Befehl noch nicht als eigenes normalisiertes Feld.


## Zusätzliche Detection-Engine-Regressionen (Phase E)

Die ursprünglichen 15 Szenarien bleiben unverändert. Zusätzlich sichern diese Engine-Verträge die korrekte Zählung:

| Testfall | Erwartetes Ergebnis | Regressionstest |
|---|---|---|
| Password-Spray und verteilte Versuche treten gleichzeitig auf | Beide unabhängigen Findings bleiben sichtbar | test_password_spray_and_distributed_incidents_can_both_trigger |
| distinct_by fehlt bei einem Teil der Events | Fehlende Werte zählen nicht zum Event-Schwellwert | test_missing_distinct_values_do_not_inflate_event_threshold |
| Dieselbe Event-ID liegt mehrfach im Batch vor | Die ID wird nur einmal gezählt | test_duplicate_event_id_is_only_counted_once |
| Event liegt genau auf der Fenstergrenze | Der Treffer wird eingeschlossen | test_window_boundary_is_inclusive |
| group_by entspricht distinct_by | YAML-Regel wird beim Laden abgewiesen | test_group_by_and_distinct_by_cannot_be_the_same_field |
| Event-Dictionary verletzt den Contract | Ungültiger Eintrag wird übersprungen, gültige Events werden weiter ausgewertet | test_malformed_event_dict_is_skipped_without_aborting_valid_detection |


## GRK-B-Follow-up – partielle Suppression und fehlende Gruppierungswerte

| Fall | Erwartetes Ergebnis | Regressionstest |
|---|---|---|
| 5 Fehlversuche von IP A und 3 weitere gegen dasselbe Konto von IP B innerhalb 300 s | ssh_bruteforce und repeated_failures_same_account feuern beide; Baseline bleibt unterdrückt | test_bruteforce_does_not_suppress_account_wide_failure_cluster |
| src_ip ist null oder leer | Kein IP-Bruteforce; einzelne Events bleiben als Baseline sichtbar | test_missing_source_ip_skips_source_group_but_keeps_baseline |
| user ist null oder leer | Keine Benutzer-/Distributed-Korrelation; einzelne Events bleiben als Baseline sichtbar | test_missing_username_skips_account_group_but_keeps_baseline |

Gleiche Nutzlast mit unterschiedlichen UUIDs wird weiterhin als unterschiedliche Events gezählt. Der Event-Contract definiert Event-ID als Deduplizierungsschlüssel; eine Content-Hash- oder Rohlog-Deduplizierung ist nicht implementiert.


## Windows-Eventlog-Abnahme

| Szenario | Eingabe | Erwartetes Verhalten |
|---|---|---|
| Security-Protokoll geleert | Security Event 1102 | `log_cleared`, gespeicherte Metadaten nur `EventID=1102; Channel=Security`, High-Severity-Finding |
| System-Protokoll geleert | System Event 104 | `log_cleared`, gespeicherte Metadaten nur `EventID=104; Channel=System`, Medium-Severity-Finding |
| Unbekannte Event-ID | Nicht gemappte ID | Record-ID wird konsumiert, kein Event persistiert |
| Kanalzugriff verweigert | wevtutil liefert Zugriff verweigert | Poll-Zyklus meldet Fehler; kein Cursor-Fortschritt für den fehlgeschlagenen Poll |
