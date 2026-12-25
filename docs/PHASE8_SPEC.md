# Phase 8 – Spezifikation der Anomalie-Erkennung

Status: Abnahmespezifikation für den ersten Isolation-Forest-Prototyp  
Basis-Commit bei Erstellung: `c42ea63cdd2857f146f35a90d9dd45c42c6802a8`

## Ziel und Nicht-Ziele

Phase 8 ergänzt die vorhandene regelbasierte Detection um eine **optionale, erklärbare Anomalie-Schicht**. Sie bewertet ungewöhnliches Verhalten in Event-Zeitfenstern. Ein Anomaliehinweis ist kein Beweis für einen Angriff.

Im Scope sind:
- feste UTC-Zeitfenster je Host,
- numerische Merkmale aus dem bestehenden Event-Contract,
- explizit getrenntes Baseline-Training und Scoring,
- host-spezifische Isolation-Forest-Modelle,
- nachvollziehbare Resultate und Regressionstests.

Nicht im Scope sind Dashboard-Änderungen, automatische Modell-Neutrainings, Änderungen am Event-/Finding-Schema, neue Collector, Langzeit-Orchestrierung oder eine Behauptung vollständiger Endpoint-Erkennung.

## Verbindliche Contract-Grenzen

Der bestehende `Event`-Contract in `src/normalizer/schema.py` bleibt unverändert. Insbesondere werden keine zusätzlichen Felder wie Prozessname, Kommandozeile, Betriebssystem oder Geräte-ID eingeführt.

Das bestehende `Finding`-Schema bleibt ebenfalls unverändert:
`rule_id`, `detected_at`, `severity`, `description`, `event_count`.

Der ML-Baustein darf ein eigenes Ergebnis-Datamodel verwenden. Eine optionale Konvertierung in ein kanonisches `Finding` muss ausschließlich die bestehenden Felder verwenden und darf keine Contract-Migration voraussetzen.

## Ereignis-Zeitfenster

- Standardfenster: 300 Sekunden; die Dauer muss ein positiver Integer sein.
- Fenster sind UTC-basiert, nicht von lokaler Zeitzone oder Sommerzeit abhängig.
- Ein Ereignis gehört zu genau einem Fenster je Host.
- Fenster sind links geschlossen und rechts offen: `[window_start, window_end)`. Ein Event exakt auf der Endgrenze gehört in das nächste Fenster.
- Fenster werden nach Host und UTC-Fensterstart gruppiert.
- Nur tatsächlich vorhandene Events erzeugen ein Feature-Fenster. Leere Zeiträume ohne Events werden im ersten Prototyp nicht synthetisch ergänzt.
- Ungültige Events/Zeitstempel werden kontrolliert übersprungen oder als klarer Eingabefehler gemeldet; sie dürfen nicht still in ein falsches Zeitfenster einsortiert werden.
- Doppelte Event-IDs dürfen innerhalb eines Feature-Build-Aufrufs nur einmal zählen.

## Feature-Vektor

Die Feature-Namen und ihre Reihenfolge müssen fest und dokumentiert sein. Der erste Prototyp verwendet ausschließlich Informationen aus dem Event-Contract:

| Feature | Definition |
|---|---|
| `event_count` | Anzahl gültiger Events im Fenster |
| `login_failed_count` | Anzahl `login_failed` |
| `login_success_count` | Anzahl `login_success` |
| `sudo_count` | Anzahl `sudo_command` |
| `user_added_count` | Anzahl `user_added` |
| `distinct_user_count` | Anzahl unterschiedlicher nicht-leerer Benutzerwerte |
| `distinct_src_ip_count` | Anzahl unterschiedlicher nicht-leerer Quell-IP-Werte |
| `login_failure_ratio` | `login_failed / (login_failed + login_success)`; bei null Login-Events exakt 0.0 |

Es dürfen keine Inhalte aus `raw` als zusätzliche Features geparst werden. Das würde eine zweite, nicht versionierte Normalisierungsschicht erzeugen. `unknown`-Events tragen zu `event_count` bei, aber nicht zu den Action-Zählern.

## Baseline- und Scoring-Regeln

1. **Ein Modell je Host.** Daten verschiedener Hosts werden nicht zu einer gemeinsamen Baseline vermischt.
2. Training und Scoring sind getrennte öffentliche Operationen bzw. getrennte API-Eingaben. Ein Scoring-Fenster darf niemals in das Training einfließen, mit dem es bewertet wird.
3. Baseline-Fenster müssen zeitlich vor den zugehörigen Scoring-Fenstern liegen. Überlappende oder zeitlich rückwärts laufende Eingaben sind abzulehnen.
4. Mindestmenge: **30 gültige, nicht-leere Baseline-Fenster je Host**. Bei Unterschreitung darf für diesen Host kein Anomalie-Finding erzeugt werden. Der Zustand „Baseline unzureichend“ soll für Aufrufer erkennbar sein.
5. Mindestmenge ist nur ein Sicherheits-Gate, keine statistische Garantie für eine repräsentative Baseline.
6. Isolation Forest muss einen festen `random_state=42` verwenden. Ein optionaler `contamination`-Parameter muss validiert und dokumentiert sein; Startwert ist `0.05`. Bei scikit-learn steuert `contamination` den aus den Trainings-Scores abgeleiteten Entscheidungs-Offset (erwarteter Ausreißeranteil in der Trainings-Baseline); der Wert ist **keine** Wahrscheinlichkeit für einen Angriff oder für die Richtigkeit eines Findings.
7. Feature-Reihenfolge, Fensterbildung und Scoring müssen deterministisch sein. Derselbe Input und dieselben Parameter müssen dieselben Ergebnisse liefern.
8. Ungültige Parameter (z. B. Fensterdauer <= 0, contamination außerhalb `(0, 0.5]`) müssen früh mit einer verständlichen Exception abgewiesen werden.

## Resultate und Erklärbarkeit

Ein Ergebnis muss mindestens enthalten:
- Host,
- Fensterstart und Fensterende in UTC,
- Anomalie-Entscheidung,
- numerischen Isolation-Forest-Score mit dokumentierter Richtung und Schwelle,
- Event-Anzahl,
- die wichtigsten Feature-Werte bzw. Abweichungen zur Baseline.

Der Score darf nicht als Wahrscheinlichkeit oder Angriffssicherheit bezeichnet werden. Isolation Forest liefert keine native kausale Erklärung. Feature-Abweichungen dürfen daher als **Hinweise auf auffällige Merkmale**, nicht als Modell-Kausalität oder Feature-Importance ausgegeben werden.

Falls ein Resultat in ein `Finding` umgewandelt wird, gilt:
- stabile Regel-ID, z. B. `isolation_forest_anomaly`,
- Severity höchstens `medium` im ersten Prototyp,
- Beschreibung nennt Host, Zeitfenster, Score und die wichtigsten beobachteten Merkmale,
- `event_count` entspricht der Anzahl gültiger Events im Scoring-Fenster.

## Abnahmetests

Der Prototyp muss mindestens folgende Fälle testen:

1. Feature-Zählung für alle acht Features inklusive leerer/fehlender user- und src_ip-Werte.
2. UTC-Zeitfenster und exakte Fenstergrenze.
3. Doppelte Event-ID wird nur einmal gezählt.
4. Ungültige Event-Daten und ungültige Zeitstempel werden kontrolliert behandelt.
5. Zu wenige Baseline-Fenster je Host führen zu keinem Anomalie-Finding.
6. Baseline eines Hosts kann nicht das Modell eines anderen Hosts trainieren.
7. Scoring-Fenster werden nicht in die Trainingsdaten aufgenommen; rückwärts/überlappendes Training wird abgewiesen.
8. Normale synthetische Scoring-Fenster lösen bei festem Seed keine unerwartete Anomalie im definierten Negativtest aus.
9. Ein deutlich auffälliges synthetisches Fenster wird im Positivtest erkannt.
10. Determinismus: identische Eingaben ergeben identische Features und Scores.
11. Ungültige Parameter werden abgewiesen.
12. Alle bestehenden Tests/Regeln bleiben unverändert erfolgreich.

CI muss weiterhin Python 3.11, 3.12 und 3.13 abdecken. Eine ML-Abhängigkeit darf nur ergänzt werden, wenn sie für Isolation Forest tatsächlich erforderlich ist und mit allen drei Python-Versionen installierbar ist.

## Grenzen des ersten Prototyps

- Die vorhandenen Events decken aktuell überwiegend Authentifizierung, sudo und Kontoanlage ab.
- Die Snapshot-Collector liefern noch keinen kontinuierlichen Event-Strom. Eine produktive Langzeit-Baseline setzt später Collector-Tailing, persistente Cursor und einen Worker/Scheduler voraus.
- Ein Host mit zu wenig Historie erhält bewusst keine ML-Anomalieentscheidung.
- Synthetische Tests belegen technische Funktion, nicht die Qualität realer Erkennung im Heimnetz.
- Schwellen, contamination und Baseline-Repräsentativität müssen später anhand kontrollierter, anonymisierter Betriebsdaten evaluiert werden.

## Lieferumfang von DS-B

- Vollständige Inhalte aller neuen/geänderten Dateien und eine kurze Design-Erklärung.
- Öffentliche API und Feature-Reihenfolge dokumentiert.
- Positive und negative Tests wie oben.
- Testergebnisse lokal und in GitHub Actions für Python 3.11–3.13.
- Keine direkten Änderungen an `main`; Lieferung als Branch/PR oder als vollständiger Patch.
