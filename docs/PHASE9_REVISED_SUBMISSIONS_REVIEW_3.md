# Phase 9 – Review der vierten DS-A-/DS-B-Einreichung

**Zuordnung:** erste neue Datei = DS-A; zweite neue Datei = DS-B.  
**Codebasis:** main bei 68fc3a040213bf54c4d27045c0e895eda356a349.  
**Review-Art:** Designreview der übermittelten Texte; keine Repository-Implementierung wurde von den Autoren vorgenommen.

## Gesamturteil

Die vierte Runde hat mehrere wesentliche Probleme sauber behoben:

- DS-A korrigiert die CHECK-Constraint für geschlossene Generationen, ergänzt einen persistenten Discard-Modus über mehrere Läufe, trennt Ingestion- und Correlation-Transaktion, härtet Lease-Erneuerung und unterscheidet Lock-Timeout von Integritätskonflikten.
- DS-B schließt den Trigger-Zeitfilter beidseitig, verwendet den vollständigen SHA-256-Digest, definiert eine Storage-Lese-Schnittstelle und ergänzt widersprüchliche Event-ID-Tests. Die Komplexitätsaussage ist nun ehrlicher und nennt die Materialisierungskosten.

Die Beiträge sind sehr nah an einer konsistenten Spezifikation. Es bestehen jedoch noch konkrete P1-Punkte, die vor dem abschließenden GRK-Review geschlossen werden müssen.

**Einzelurteile:**
- DS-A: freigabefähig mit Auflagen für die weitere Spezifikation.
- DS-B: freigabefähig mit Auflagen für die weitere Spezifikation.
- Gesamtphase: noch nicht implementierungsfreigegeben; gezielte letzte Korrekturen erforderlich.

## 1. DS-A – erfüllte Auflagen

1. CHECK-Constraint für final_byte_offset ist nun korrekt symmetrisch.
2. Persistenter Discard-Modus verhindert, dass eine überlange unvollständige EOF-Zeile bei einem späteren Lauf mitten im Datensatz neu beginnt.
3. Ingestion-TX und Correlation-TX sind ausdrücklich getrennt.
4. event_correlation_state soll Crash-Recovery zwischen Ingestion und Korrelation ermöglichen.
5. Lease-Erneuerung prüft die noch gültige Lease.
6. Cursor-CAS prüft Lease-Inhaberschaft und Cursorversion.
7. Lock-Timeout bleibt retrybar, state bleibt idle.
8. Rotation nach Neustart und Verlust der alten Generation haben eine sichtbare Audit-Policy.
9. Migration und neue Regressionstests wurden konkretisiert.

## 2. DS-A – verbleibende Befunde

### A1 – event_correlation_state bildet weder verarbeitete Trigger noch Late-Event-Reevaluation korrekt ab (P1)

Vorgeschlagen ist eine Tabelle mit event_id als Primary Key. Nach dem Korrelationslauf werden event_correlation_state-Einträge für evidence_event_ids aller FindingCandidates angelegt. Beim nächsten Lauf werden neue Events über ein Anti-Join geladen:

    SELECT event_id FROM events
    WHERE id NOT IN (SELECT event_id FROM event_correlation_state)

Das ist fachlich nicht ausreichend:

- Trigger-Events, die keinen FindingCandidate erzeugen, werden nie markiert und bei jedem Lauf erneut als „neu“ ausgewählt.
- Ein Ereignis, das als Evidenz in einem Finding markiert wurde, ist damit nicht automatisch als Trigger für einen anderen Fall verarbeitet.
- Ein globaler event_id-Status ist nicht case-spezifisch. Ein Event kann Evidenz in Fall A, Trigger in Fall B oder Evidenz für mehrere unabhängige Vorkommen sein.
- Vor allem kann ein verspätetes Event eine bereits bekannte frühere Trigger-Sequenz ergänzen. Wenn der frühere Trigger nicht erneut aus der Storage-Abfrage in die Korrelationsauswertung geladen wird, wird der bestehende FindingCandidate nicht aktualisiert.
- Wenn der Korrelator nur die „neuen“ Events erhält, fehlen ihm bereits korrelierte ältere Evidenz-Events aus dem Lookback.

**Korrektur:**

Die Spezifikation muss Trigger-Verarbeitung und Evidenz-Lesen trennen.

Empfehlung für den MVP:
1. Pro Lauf Trigger-Events im Intervall [evaluation_time - horizon, evaluation_time] aus Storage laden.
2. Zusätzlich Evidenz-Events ab evaluation_time - horizon - max_lookback laden (max_lookback = 600s), damit Trigger an der unteren Horizon-Grenze ihr vollständiges Lookback erhalten.
3. Fall A/B gegen diesen vollständigen Storage-Zeitbereich auswerten. Bereits bekannte Evidenz-Events dürfen nicht global ausgeschlossen werden.
4. occurrence_key/evidence_fingerprint machen den wiederholten Lauf idempotent.
5. event_correlation_state entweder entfernen oder als case-/trigger-spezifischen Laufstatus definieren (zum Beispiel rule_id + trigger_event_id + evaluated_at/evidence_fingerprint). Er darf nicht als globaler Filter für Evidenz-Events dienen.
6. Falls ein inkrementeller Dirty-Window-Mechanismus bevorzugt wird, muss er für jedes neu eingetroffene Event alle potenziell betroffenen Trigger im Lookback-Bereich markieren und alle zwei Korrelationsfälle getrennt berücksichtigen.

Es muss außerdem festgelegt werden, wie Trigger ohne Kandidat als geprüft gelten, ohne künftige Late-Event-Reevaluation zu verhindern.

### A2 – Rotation-Recovery darf die neue Datei nicht als alte Generation lesen (P1)

Der Entwurf sagt bei Neustart:
- offene alte Generation suchen,
- gespeicherten file_path öffnen,
- falls gefunden, bis EOF lesen.

Nach klassischer Logrotation wird /var/log/auth.log jedoch häufig zu auth.log.1 umbenannt und am Originalpfad wird eine neue Datei angelegt. Der gespeicherte file_path (/var/log/auth.log) existiert weiterhin, verweist dann aber auf die neue Generation. Ein bloßes „Datei gefunden“ reicht nicht.

**Korrektur:**
- Beim Wiederöffnen muss die aktuelle Dateiidentität gegen die gespeicherte file_identity der Generation geprüft werden.
- Stimmen sie nicht überein, darf der Pfad nicht als alte Generation gelesen werden.
- Es braucht einen definierten Weg, um die umbenannte alte Datei wiederzufinden (z. B. konfigurierte Rotationsmuster/Directory-Scan mit Identitätsprüfung), oder es gilt die dokumentierte generation_lost-Verlustgrenze.
- Neue aktive Datei und alte Generation dürfen nie denselben Dateipfad-Handle mit falscher Generation teilen.
- Test: auth.log wird nach Lesen eines Präfixes zu auth.log.1 umbenannt; neue auth.log wird angelegt; Prozess startet neu. Erwartung: alte Generation wird nur gelesen, wenn die Dateiidentität übereinstimmt; neue Generation beginnt bei Offset 0.

### A3 – Correlation-TX muss nicht gefundene Trigger ebenfalls als geprüft behandeln (P1)

Selbst wenn A1 gelöst wird, muss der Korrelations-Worker verhindern, dass Trigger ohne Treffer endlos erneut als „unverarbeitet“ ausgewählt werden. Gleichzeitig müssen Trigger innerhalb der Re-Evaluation-Horizon erneut bewertet werden können.

**Korrektur:** Die Spezifikation soll sich zwischen zwei sauberen Varianten entscheiden:
- deterministische Wiederbewertung aller Trigger innerhalb Horizon bei jedem Lauf (kein per-event global state erforderlich; mehr Rechenaufwand, begrenzt durch Horizon/Batch); oder
- case-/trigger-spezifischer Status mit eindeutiger Regel für Dirty-Markierung bei neu eintreffender Evidenz.

Mischen der beiden Modelle ist zu vermeiden.

### A4 – Transaktionale Markierung aller Eventzustände präzisieren (P2)

Wenn event_correlation_state beibehalten wird, muss dessen Update in derselben Correlation-TX wie FindingCandidate und finding_events committen. Es muss klar sein, dass bei einem Crash kein Trigger als verarbeitet markiert wird, ohne dass sein Finding/No-Finding-Auswertungsergebnis dauerhaft repräsentiert ist.

## 3. DS-B – erfüllte Auflagen

1. Trigger-Zeitfilter hat jetzt untere und obere inklusive Grenze.
2. Vollständiger SHA-256-Digest wird verwendet.
3. Storage-Lese-Schnittstelle wird als Provenienz-Verantwortung der Orchestrierung festgelegt.
4. Doppelte Event-IDs mit widersprüchlichen Inhalten werden als Fehler definiert.
5. Die Performanceaussage erkennt Materialisierung als O(Σ w_i) an.
6. Kandidaten- und Evidenz-Link-Obergrenzen sind vorgesehen.
7. Die Testmatrix wurde um Trigger-Grenzen, starke Überlappung und Duplicate-IDs erweitert.

## 4. DS-B – verbleibende Befunde

### B1 – Materialisierung scannt immer noch die ganze Gruppe je Kandidat (P1)

Der aktuelle Pseudocode (Materialisierungsphase) lautet sinngemäß:

    for trigger in candidates:
        for ev in group_events:
            if ev.timestamp < trigger.timestamp and
               ev.timestamp >= trigger.timestamp - lookback:
                evidence_ids.append(ev.id)

Dies scannt für jeden akzeptierten Trigger erneut alle n Events der Gruppe. Die behauptete Materialisierungskomplexität O(Σ w_i) ist für diesen Pseudocode nicht korrekt; tatsächlich entstehen O(n × Anzahl_Kandidaten) Prüfungen, selbst wenn jedes Lookback-Fenster klein ist.

**Korrektur:**
- In der Materialisierungsphase nur den bereits ermittelten Bereich [left,right) iterieren, nicht die gesamte group_events-Liste; oder eine nach Zeit sortierte Liste nur der Evidenz-Events verwenden und die Range-Grenzen mit zwei Zeigern/bisect bestimmen.
- Den maximalen Scan-Bereich zusätzlich zum max_evidence_links-Limit begrenzen, da ein Fenster viele nicht-evidenzfähige Events enthalten kann.
- Performance-Behauptung an den tatsächlichen Algorithmus anpassen und Benchmark ergänzen.

### B2 – Zählung bei identischen Zeitstempeln ist weiterhin nicht konkret implementierbar (P1)

Der Pseudocode verwendet same_timestamp_evidence_count(...), implementiert diese Funktion aber nicht. Die Alternative beschreibt „Evidenz mit gleichem Zeitstempel nicht in den Zähler aufnehmen“, erläutert aber, dass dafür der Zähler über alle Trigger desselben Zeitstempels eingefroren werden muss.

**Korrektur (empfohlen):** Events gruppenweise nach identischem UTC-Zeitstempel in Batches verarbeiten:
1. Fenster aus vorherigen Zeitstempeln aktualisieren und veraltete Evidenz entfernen.
2. Alle Trigger desselben Zeitstempels gegen denselben Evidenzzähler aus strikt früheren Zeitstempeln bewerten.
3. Erst danach die Evidenz-Events dieses Zeitstempels in den Zähler aufnehmen.

Damit werden identische Timestamps bei Trigger/Evidenz eindeutig ausgeschlossen, ohne Event-ID-Sortierung als zeitliche Reihenfolge zu missbrauchen. Die Evidenzmaterialisierung nutzt denselben strikt früheren Zeitbereich.

### B3 – Horizon und Evidenz-Ladebereich widersprechen sich (P1)

DS-B sagt zunächst korrekt, dass Horizon nur Trigger begrenzt und der Lookback unabhängig davon geladen werden muss. Später steht in der Kurzfassung, dass Evidenz außerhalb der Horizon nicht neu geladen wird.

Das ist widersprüchlich. Ein Trigger am unteren Horizon-Rand benötigt bis zu 300 bzw. 600 Sekunden ältere Evidenz, also Events außerhalb der Trigger-Horizon.

**Korrektur:**
- Trigger-Zeitbereich: [evaluation_time - horizon, evaluation_time].
- Storage-Abfragebereich für Evidenz und Trigger: mindestens [evaluation_time - horizon - 600s, evaluation_time].
- Trigger werden nur innerhalb der Horizon ausgelöst/erneut bewertet.
- Evidenz darf älter als die Horizon sein, sofern sie innerhalb des Lookback-Fensters eines gültigen Triggers liegt.
- Ein Event außerhalb der Trigger-Horizon kann trotzdem Evidenz für einen Trigger innerhalb der Horizon sein.

### B4 – Zeitstempelpräzision muss dem Event-Contract entsprechen (P2)

Der aktuelle Entwurf rechnet mit Unix-Epoch-Sekunden. Event.timestamp erlaubt ISO-8601 und kann prinzipiell Mikrosekunden enthalten. Die bestehende RFC3164-Normalisierung erzeugt oft Sekundenauflösung, aber der Contract beschränkt andere Produzenten nicht darauf.

**Korrektur:** Intern UTC-aware datetime oder Integer-Epoch-Mikrosekunden verwenden. Die Fensterdauer bleibt Sekunden, wird aber ohne Abschneiden der Event-Zeit verglichen. Identische Zeitstempel bedeuten exakt gleiche normalisierte Zeitwerte.

### B5 – Event-Deduplizierung muss Host und optionale Felder konsistent normalisieren (P2)

Der Duplicate-Check vergleicht timestamp normalisiert und user/src_ip getrimmt. Der Entwurf sollte festlegen, ob host ebenfalls getrimmt verglichen wird. Für Korrelationsschlüssel wird host getrimmt; widersprüchliche Event-Objekte mit gleicher ID und nur unterschiedlichem Host-Whitespace sollten nicht je nach Prüfschritt anders behandelt werden.

**Korrektur:** Eine einheitliche kanonische Vergleichsfunktion für alle Events definieren, mit festgelegter Normalisierung je Feld. Bei gleicher UUID und semantisch abweichendem Event muss der Lauf abbrechen.

## 5. Gemeinsame Schnittstelle

FindingCandidate ist zwischen den Entwürfen jetzt grundsätzlich abgestimmt:

    FindingCandidate:
        finding: Finding
        occurrence_key: str
        evidence_event_ids: tuple[str, ...]
        evidence_fingerprint: str

DS-B erzeugt Kandidaten, DS-A persistiert sie. Der Finding-JSON-Vertrag bleibt unverändert.

Der wichtigste verbleibende Abstimmungsbedarf liegt bei der Storage-Lese- und Wiederbewertungsstrategie. DS-Bs Horizon-Modell erwartet die Trigger innerhalb Horizon plus ältere Lookback-Evidenz; DS-As event_correlation_state darf diese älteren Event-Evidenzen nicht herausfiltern.

## 6. Urteil und nächste Schritte

- DS-A: **freigabefähig mit Auflagen**.
- DS-B: **freigabefähig mit Auflagen**.
- Phase 9 insgesamt: **noch nicht bereit für GRK-Abschlussreview**.

Vor dem Abschlussreview müssen insbesondere A1–A3 und B1–B3 geschlossen werden. Danach kann die Projektleitung die integrierte Spezifikation konsolidieren und GRK-A/GRK-B exakt denselben Commit prüfen lassen.

Bis dahin keine Implementierung und keine Änderung an main.
