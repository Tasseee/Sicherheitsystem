# Phase 8 – Spezifikation der Anomalie-Erkennung

Status: **freigabefähig mit Auflagen** – unabhängiger GRK-A-Review eingearbeitet  
Basisstand für die Implementierung: `12a37e4af57e7a67d276a666597003eb12304fc7`

## 1. Ziel und Nicht-Ziele

Phase 8 ergänzt die vorhandene regelbasierte Detection um eine **optionale Anomalie-Schicht**. Sie bewertet ungewöhnliche Aktivitätsmuster in Event-Zeitfenstern. Ein Anomaliehinweis ist weder ein Beweis für einen Angriff noch eine Angriffswahrscheinlichkeit.

Der erste Prototyp erkennt ausschließlich **Volumen- und Diversitätsabweichungen im vorhandenen Authentifizierungs-, sudo- und Konto-Event-Raum**. Er kann nicht zuverlässig zwischen legitimer Administration, Wartung, Automatisierung und bösartiger Aktivität unterscheiden, wenn diese dieselben acht Feature-Werte erzeugen.

Nicht im Scope sind Dashboard-Änderungen, automatische Modell-Neutrainings, Änderungen am Event-/Finding-Schema, neue Collector, Langzeit-Orchestrierung oder eine Behauptung vollständiger Endpoint-Erkennung.

## 2. Verbindliche Contract-Grenzen

Der bestehende `Event`-Contract in `src/normalizer/schema.py` bleibt unverändert. Es werden keine zusätzlichen Felder wie Prozessname, Kommandozeile, Betriebssystem oder Geräte-ID eingeführt.

Das bestehende `Finding`-Schema bleibt ebenfalls unverändert:
`rule_id`, `detected_at`, `severity`, `description`, `event_count`.

Der ML-Baustein darf ein eigenes Ergebnis-Datamodel verwenden. Eine optionale Konvertierung in ein kanonisches `Finding` muss ausschließlich die bestehenden Felder verwenden und darf keine Contract-Migration voraussetzen.

Aktueller Event-Vertrag in Kurzform:
- Pflichtfelder: `id`, `timestamp`, `source`, `host`, `action`, `raw`
- optionale Felder: `user`, `src_ip`
- Actions: `login_success`, `login_failed`, `sudo_command`, `user_added`, `unknown`
- `id` muss UUIDv4 sein; `timestamp` muss ISO-8601 mit explizitem Offset sein.

## 3. Ereignis-Zeitfenster

- Standardfenster: 300 Sekunden; die Dauer muss ein positiver Integer sein.
- Fenster werden anhand der UTC-Epoch-Zeit gebildet. Lokale Zeitzonen und Sommerzeit dürfen die Zuordnung nicht verändern.
- Fenster sind links geschlossen und rechts offen: `[window_start, window_end)`. Ein Event exakt auf der Endgrenze gehört in das nächste Fenster.
- Fenster werden nach Host und UTC-Fensterstart gruppiert. Events mit leerem/Whitespace-Host sind ungültig.
- Nur tatsächlich vorhandene Events erzeugen im ersten Prototyp ein Feature-Fenster. Leere Zeiträume werden **nicht** synthetisch zu Null-Vektoren ergänzt.
- **Bekannte Limitation:** Inaktive Zeiträume werden nicht bewertet. Das Modell darf weder „keine Aktivität ist ungewöhnlich“ noch „es gab in einem Zeitraum keine Ereignisse“ behaupten. Ein Folgepunkt Phase 8.1 soll optionale Null-Fenster erst dann ermöglichen, wenn ein Collector für den Zeitraum vollständige Datenerfassung bzw. einen verlässlichen Watermark bestätigen kann. Ein fehlender Collector-Heartbeat darf nicht mit echter Inaktivität verwechselt werden.
- Ungültige Events/Zeitstempel werden kontrolliert übersprungen oder als klarer Eingabefehler gemeldet; sie dürfen nicht still in ein falsches Zeitfenster einsortiert werden.
- Doppelte Event-IDs zählen innerhalb eines Feature-Build-Aufrufs nur einmal. Identische Wiederholungen werden dedupliziert. Taucht dieselbe ID mit widersprüchlichem Inhalt auf, muss die Eingabe kontrolliert abgewiesen oder als Konflikt gemeldet werden; die Auswahl darf nicht von einer zufälligen Reihenfolge abhängen.

## 4. Fester Feature-Vektor

Die Feature-Namen und ihre Reihenfolge sind verbindlich und müssen im Modul dokumentiert werden. Der erste Prototyp verwendet ausschließlich Informationen aus dem Event-Contract:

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

Für `user` und `src_ip` werden Werte vor der Distinct-Zählung mit `strip()` bereinigt; leere Ergebnisse zählen nicht. Die Unterscheidung ist anschließend case-sensitiv. `unknown`-Events tragen zu `event_count` bei, aber nicht zu den Action-Zählern. Es dürfen keine Inhalte aus `raw` als zusätzliche Features geparst werden.

## 5. Baseline-Qualität, Training und Scoring

1. **Ein Modell je Host.** Daten verschiedener Hosts werden nicht zu einer gemeinsamen Baseline vermischt.
2. Training und Scoring müssen getrennte öffentliche Operationen bzw. getrennte API-Eingaben sein. Scoring-Fenster dürfen niemals in das Training einfließen, mit dem sie bewertet werden.
3. Baseline-Fenster müssen zeitlich vor den zugehörigen Scoring-Fenstern liegen. Für denselben Host muss das Ende des letzten Trainingsfensters kleiner oder gleich dem Start des ersten Scoring-Fensters sein. Überlappende oder zeitlich rückwärts laufende Eingaben werden abgewiesen.
4. Mindestmenge: **30 gültige, nicht-leere Baseline-Fenster je Host**. Bei Unterschreitung darf kein Anomalie-Finding erzeugt werden. Der Zustand `baseline_insufficient` muss für Aufrufer erkennbar sein.
5. Die Mindestmenge 30 ist ausschließlich ein technisches Start-Gate und keine statistische Garantie. Baselines mit 30–99 Fenstern müssen als `baseline_thin` bzw. niedrige Konfidenz gekennzeichnet werden. Die Bewertung mit realistischen, kontrollierten Daten sollte später mindestens 100–200 Fenster je Host umfassen; auch diese Menge garantiert keine niedrige False-Positive-Rate.
6. **Prüfung auf zu geringe Vielfalt:** Zähle pro Host-Baseline, wie viele der acht Features mindestens zwei verschiedene endliche Werte annehmen. Sind weniger als drei Feature-Spalten variabel, wird der Status `baseline_low_diversity` gesetzt und für diesen Host kein Anomalie-Finding erzeugt. Die Modellentscheidung ist in diesem Fall nicht ausreichend belastbar. Die Anzahl variabler Feature-Spalten muss im Ergebnis bzw. Status sichtbar sein.
7. Isolation Forest muss einen festen `random_state=42` verwenden. `contamination` ist konfigurierbar, validiert und standardmäßig `0.05`. Kleinere Werte wie `0.01` oder `0.02` müssen möglich sein. Ein kleinerer Wert verschiebt die Trainings-basierte Entscheidungsschwelle typischerweise konservativer, garantiert aber keine bestimmte False-Positive-Rate auf späteren Scoring-Daten.
8. Bei scikit-learn steuert `contamination` den aus den Trainings-Scores abgeleiteten Entscheidungs-Offset (Trainings-Ausreißeranteil/Schwellenkalibrierung); der Wert ist **keine** Wahrscheinlichkeit für einen Angriff oder für die Richtigkeit eines Findings. Die Auswirkungen des gewählten Werts müssen in Tests und Dokumentation erläutert werden.
9. Feature-Reihenfolge, Fensterbildung und Scoring müssen deterministisch sein. Derselbe Input und dieselben Parameter müssen dieselben Ergebnisse liefern.
10. Ungültige Parameter (z. B. Fensterdauer <= 0, contamination außerhalb `(0, 0.5]`) müssen früh mit einer verständlichen Exception abgewiesen werden.

## 6. Resultate und Erklärbarkeit

Ein Ergebnis muss mindestens enthalten:
- Host,
- Fensterstart und Fensterende in UTC,
- Anomalie-Entscheidung,
- numerischen Isolation-Forest-Score mit dokumentierter Richtung und Entscheidungsschwelle,
- Event-Anzahl,
- die wichtigsten Feature-Werte bzw. Abweichungen zur Baseline,
- Anzahl der Trainingsfenster, Baseline-Status und Anzahl variabler Feature-Spalten,
- verwendeten `contamination`-Wert.

Der Score darf nicht als Wahrscheinlichkeit oder Angriffssicherheit bezeichnet werden. Isolation Forest liefert keine native kausale Erklärung. Feature-Abweichungen dürfen daher nur als **Hinweise auf auffällige Merkmale**, nicht als Modell-Kausalität oder Feature-Importance ausgegeben werden.

Legitime Wartung kann dieselben Feature-Werte wie ein Angriff erzeugen. Das Modul darf solche Fälle als „ungewöhnlich“ markieren, aber niemals allein daraus „Angriff erkannt“ oder „bösartig“ ableiten. Es muss einen entsprechenden synthetischen Wartungs-/Administrationsfall als mehrdeutiges Muster testen; erwartet wird eine neutrale Anomaliebeschreibung und höchstens Severity `medium`, keine garantierte Nicht-Anomalie.

Falls ein Resultat in ein `Finding` umgewandelt wird, gilt:
- stabile Regel-ID, z. B. `isolation_forest_anomaly`,
- Severity höchstens `medium`; bei `baseline_thin` höchstens `low`,
- Beschreibung nennt Host, Zeitfenster, Score und die wichtigsten beobachteten Merkmale,
- `event_count` entspricht der Anzahl gültiger Events im Scoring-Fenster,
- bei `baseline_insufficient` oder `baseline_low_diversity` darf kein Finding entstehen.

## 7. Abnahmetests

Der Prototyp muss mindestens folgende Fälle testen:

1. Feature-Zählung für alle acht Features inklusive fehlender, leerer und nur aus Whitespace bestehender `user`-/`src_ip`-Werte.
2. UTC-Zeitfenster und Event exakt auf der Fenstergrenze.
3. Doppelte Event-ID wird nur einmal gezählt; widersprüchlicher Inhalt derselben ID wird kontrolliert gemeldet.
4. Ungültige Event-Daten, fehlende Zeitstempel, naive Zeitstempel und ungültige Hosts werden kontrolliert behandelt.
5. Zu wenige Baseline-Fenster je Host führen zu `baseline_insufficient` und keinem Finding.
6. Baseline eines Hosts kann nicht das Modell eines anderen Hosts trainieren.
7. Scoring-Fenster werden nicht in die Trainingsdaten aufgenommen; rückwärts/überlappendes Training wird abgewiesen.
8. Eine Baseline mit weniger als drei variierenden Feature-Spalten führt zu `baseline_low_diversity` und keinem Finding.
9. Dünne Baseline von 30–99 Fenstern wird als niedrig-konfident markiert; ein erzeugtes Finding darf höchstens Severity `low` haben.
10. Normale synthetische Scoring-Fenster lösen bei festem Seed im definierten Negativtest keine Anomalie aus.
11. Ein moderater Spike innerhalb eines zuvor definierten normalen Wertebereichs bleibt im festgelegten Negativtest unauffällig.
12. Ein klar extremer Volumen-/Diversitätsfall (z. B. mindestens 15 fehlgeschlagene Logins und mindestens 5 unterschiedliche Quell-IPs in einem Fenster gegenüber einer ruhigen, variierenden Baseline) wird im festgelegten Positivtest als ungewöhnlich bewertet. Dieser Test prüft einen Extremfall, keine allgemeine Brute-Force-Erkennung.
13. Ein Wartungs-/Administrationsfenster (z. B. mehrere sudo- und user_added-Events) darf als ungewöhnlich bewertet werden, darf aber nicht als Angriff/bösartig beschrieben werden und keine Severity über `medium` erhalten.
14. Determinismus: identische Eingaben ergeben identische Features und Scores.
15. Konfigurations-/Sensitivitätstest: Ergebnisse für unterschiedliche gültige contamination-Werte sind reproduzierbar; Dokumentation erklärt die unterschiedliche Schwellenkalibrierung, ohne eine garantierte Fehlalarmrate zu behaupten.
16. Alle bestehenden Tests/Regeln bleiben unverändert erfolgreich.

CI muss weiterhin Python 3.11, 3.12 und 3.13 abdecken. Eine ML-Abhängigkeit darf nur ergänzt werden, wenn sie für Isolation Forest erforderlich ist, auf allen drei Versionen installierbar ist und mit einer getesteten Versionsgrenze dokumentiert wird.

## 8. Grenzen des ersten Prototyps

- Die vorhandenen Events decken aktuell überwiegend Authentifizierung, sudo und Kontoanlage ab. Die Features erkennen nur Volumen- und Diversitätsabweichungen innerhalb dieses Event-Raums.
- Legitime Wartung und bösartige Aktivität können identische Feature-Vektoren erzeugen. Das Modell klassifiziert keine Absicht.
- Leere Zeitfenster werden noch nicht bewertet. Abwesenheit von Events ist keine Modell-Aussage.
- Ein Host mit zu wenig Historie oder zu geringer Baseline-Vielfalt erhält bewusst keine Anomalieentscheidung.
- Die Snapshot-Collector liefern noch keinen kontinuierlichen Event-Strom. Eine produktive Langzeit-Baseline setzt später Collector-Tailing, persistente Cursor und einen Worker/Scheduler voraus.
- Synthetische Tests belegen technische Funktion, nicht die Qualität realer Erkennung im Heimnetz.
- Schwellen, contamination und Baseline-Repräsentativität müssen später anhand kontrollierter, anonymisierter Betriebsdaten evaluiert werden.

## 9. Lieferumfang von DS-B

- Vollständige Inhalte aller neuen/geänderten Dateien und eine kurze Design-Erklärung.
- Öffentliche API und Feature-Reihenfolge dokumentiert.
- Positive und negative Tests wie oben.
- Testergebnisse lokal und in GitHub Actions für Python 3.11–3.13.
- Keine direkten Änderungen an `main`; Lieferung als Branch/PR oder als vollständiger Patch.
