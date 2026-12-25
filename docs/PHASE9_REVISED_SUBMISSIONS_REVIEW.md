# Phase 9 – Review der überarbeiteten DS-A- und DS-B-Einreichungen

**Eingegangene Dateien:** erste Upload-Datei = DS-B; zweite Upload-Datei = DS-A.  
**Codebasis:** main bei 68fc3a040213bf54c4d27045c0e895eda356a349.  
**Review-Art:** Designreview der übermittelten Texte; DS-A und DS-B geben selbst an, keinen Repository-Zugriff gehabt und keine Repository-Dateien geprüft zu haben.

## 1. Gesamturteil

Beide Überarbeitungen greifen die wesentlichen Kritikpunkte der ersten Runde auf. Die Entwürfe passen inzwischen deutlich besser zusammen:

- DS-A trennt jetzt logische Quelle, Dateigeneration und Byteposition.
- DS-A ergänzt Duplicate-Prüfung, gemeinsame Transaktion, Compare-and-Swap, Lease-Idee und additive Migration.
- DS-A stellt eine rückwärtskompatible Event-Evidenzstruktur mit occurrence_key und evidence_fingerprint in Aussicht.
- DS-B entfernt Fall C, verwendet stabile rule_id-Werte und übernimmt occurrence_key/evidence_fingerprint.
- DS-B definiert zwei gleitende Lookback-Fälle und beschreibt die Nicht-Kausalitätsgrenze explizit.

Die gemeinsame Phase-9-Spezifikation ist aber noch nicht implementierungs- oder final-reviewreif. Es gibt verbleibende Punkte, die DS-A und DS-B explizit miteinander vereinbaren müssen.

**Einzelurteile:**
- DS-A: **freigabefähig mit Auflagen** für die weitere Spezifikationsarbeit.
- DS-B: **freigabefähig mit Auflagen** für die weitere Spezifikationsarbeit.
- Integrierte Phase 9: **noch nicht für GRK-Abschlussreview bereit**, bis die folgenden Schnittstellenfragen geschlossen sind.

## 2. DS-A – positive Fortschritte

Erfüllt bzw. deutlich verbessert:

1. Trennung von source_id, generation_id und Quellposition.
2. event_sources als separate Quellzuordnung; Event-ID bleibt UUIDv4.
3. Wiederverwendung einer bestehenden event_id bei identischer Quellposition und identischem Hash.
4. Integritätsfehler bei abweichendem Hash am bereits belegten Quellschlüssel.
5. Event und Quellzuordnung in gemeinsamer Transaktion; kein pauschales INSERT OR IGNORE.
6. Binärer Cursor-Leseweg getrennt vom vorhandenen Snapshot-Collector.
7. Compare-and-Swap für Cursorfortschritt.
8. Additive Migration über PRAGMA user_version, bestehende Daten bleiben erhalten.
9. Foreign Keys pro Verbindung und Migrationstest vorgesehen.
10. DetectorResult mit Event-IDs, occurrence_key und evidence_fingerprint als Schnittstelle.

Diese Punkte adressieren die wesentlichen P1-Befunde aus dem ersten DS-A-Review.

## 3. DS-A – verbleibende Auflagen

### A1 – Ereignis-Evidenz muss auch dauerhaft gespeichert werden (P1)

DetectorResult enthält event_ids, aber das vorgeschlagene Datenbankschema hat keine Tabelle, in der diese Event-Zuordnungen dauerhaft gespeichert werden.

**Ergänzung:** Eine Tabelle finding_events (finding_id, event_id) mit Foreign Keys und eindeutiger Paarung vorsehen. Bei einer Evidenzaktualisierung für dieselbe occurrence_key müssen die Verknüpfungen in derselben Finding-Transaktion aktualisiert werden.

### A2 – event_sources braucht Start- und Endoffset (P1)

Das vorgeschlagene event_sources-Schema speichert byte_offset, aber die Bedeutung als Startoffset ist nicht explizit im Spaltennamen verankert; end_offset fehlt.

**Ergänzung:** start_offset und end_offset speichern. Eindeutigkeit über generation_id + start_offset. end_offset ist die Position direkt hinter dem Zeilenabschluss. Dadurch ist die Rohbyte-Spanne für Hash-Prüfung und spätere Audits eindeutig.

### A3 – Copytruncate-Hashprüfung ist unpräzise (P1)

Der Entwurf nennt einen Hash-Mismatch „an byte_offset“. byte_offset bezeichnet aber den nächsten noch nicht verarbeiteten Bytebereich. Um Copytruncate bei gleichbleibendem Inode zu erkennen, muss der Collector die zuletzt committete vollständige Zeile erneut aus ihrer gespeicherten [start_offset,end_offset)-Spanne lesen und deren Rohbyte-Hash mit dem gespeicherten Hash vergleichen.

Eine Truncation mit anschließendem Refill auf mindestens die vorherige Größe kann sonst unentdeckt bleiben. Wenn die neue Datei an der geprüften Stelle dieselben Bytes enthält, kann ein reiner stat-/Hash-Ansatz den Austausch nicht sicher beweisen. Diese Grenze ist explizit zu dokumentieren; keine absolute Verlustfreiheitsgarantie behaupten.

### A4 – Generation-/Quell-FK und doppelte Offset-Wahrheit (P2)

log_generations enthält source_id und generation_id, event_sources referenziert generation_id und speichert zusätzlich source_id, erzwingt deren Übereinstimmung aber nicht per zusammengesetztem Foreign Key.

Außerdem existieren last_byte_offset in log_generations und byte_offset in log_cursors parallel.

**Ergänzung:**
- UNIQUE(source_id, generation_id) auf log_generations und zusammengesetzter FK in event_sources.
- Eine eindeutige Quelle der Wahrheit für den aktuellen Cursor. Falls log_generations den finalen Offset einer geschlossenen Generation archiviert, Spalte explizit final_byte_offset nennen und nur beim Schließen setzen.

### A5 – Fehlerstatus nach Rollback (P1)

Bei Hash-Konflikt soll die Transaktion zurückrollen und state='error' gesetzt werden. Das Error-Update kann nicht Teil derselben zurückgerollten Transaktion bleiben.

**Ergänzung:** Erst Rollback, dann in einer separaten kurzen Transaktion den Integritätsfehler/Audit-Eintrag persistieren, ohne den Cursor fortzuschreiben. cursor_events wurde erwähnt, aber noch nicht als Tabelle definiert; Schema ergänzen oder die Audit-Anforderung entfernen.

### A6 – Overlong-Line-Verhalten blockiert sonst die Quelle (P1)

Der Cursor-Collector soll bei einer Zeile über max_line_bytes in error gehen und manuelle Eingriffe verlangen. Das ist strenger als der bestehende Snapshot-Collector, der überlange Zeilen begrenzt, markiert und danach weiterliest.

**Entscheidung nötig:** Entweder bewusstes Stoppen mit dokumentiertem Bedienablauf, oder bounded streaming: gesamte Rohzeile chunkweise konsumieren, Hash inkrementell berechnen, Inhalt auf die bestehende Grenze kürzen und als unknown/truncated Event darstellen. Kein unbegrenztes Puffern und kein stilles Überspringen.

### A7 – Lease-Tabelle und Laufzeitstatus unvollständig (P2)

source_locks wird als Lease-Tabelle genannt, aber kein vollständiges DDL, Ablauf-/Heartbeat- und Recovery-Verhalten beschrieben. Persistente reading/committing-Statuswerte benötigen ebenfalls Owner-/Lease-Semantik.

**Ergänzung:** vollständiges Schema mit worker_id, lease_expires_at und atomarem Erwerb/Erneuerung/Freigabe liefern. Alternativ reading/committing nicht dauerhaft speichern und nur idle/error behalten.

Ein erschöpfter DB-Lock-Retry ist transient und sollte den Cursor unverändert lassen und retrybar bleiben; er sollte nicht denselben dauerhaften error-Zustand wie ein Hash-Integritätskonflikt auslösen.

### A8 – Historie der Evidenz und Updates (P2)

Beim Update eines bestehenden Findings bleibt detected_at unverändert und event_count/evidence_fingerprint werden aktualisiert. Auch description muss aktualisiert werden, wenn sie Zählwerte enthält. Die finding_events-Zuordnungen müssen exakt die neue Evidenz widerspiegeln. severity darf durch Evidenz-Update nicht unbemerkt angehoben werden; für MVP sind feste Severity-Caps der Korrelationsfälle zu erhalten.

## 4. DS-B – positive Fortschritte

Erfüllt bzw. deutlich verbessert:

1. Beschränkt den MVP auf zwei Fälle.
2. Entfernt Fall C wegen Überschneidung mit distributed_ssh_failures.
3. Verwendet stabile rule_id-Werte ohne dynamische Host-/User-/Zeitwerte.
4. Definiert occurrence_key und evidence_fingerprint getrennt.
5. Übernimmt host-aware Gruppierung.
6. Schließt leere und Whitespace-only Schlüssel aus.
7. Verwendet gleitende Lookback-Fenster statt Epoch-Buckets.
8. Definiert strikte Reihenfolge und Behandlung identischer Zeitstempel.
9. Beschreibt Event-Time/UTC und die Kausalitätsgrenze.
10. Kennzeichnet Performance-Grenzen als nicht gemessen.

## 5. DS-B – verbleibende Auflagen

### B1 – occurrence_key kollidiert bei mehreren Triggern mit identischem Zeitstempel (P1)

Aktuell ist Fall A occurrence_key aus rule_id + host + user_hash + window_end_utc und Fall B aus rule_id + host + window_end_utc aufgebaut. window_end_utc ist der Zeitstempel des auslösenden Events.

RFC3164-Zeitstempel haben nur Sekundenauflösung. Zwei eigenständige login_success-Events desselben Benutzers bzw. zwei user_added-Events desselben Hosts können denselben Zeitstempel besitzen. Dann kollidieren zwei unterschiedliche Trigger-Vorkommen.

**Korrektur:** Trigger-Event-ID in die kanonische Occurrence-Identität aufnehmen. Vorschlag: SHA-256 über kanonisch serialisierte Werte (Formatversion, rule_id, host, ggf. typisierter user-Key, trigger_event_id). Die event_id muss aus dem persistent gespeicherten Event stammen und bei Replay stabil bleiben. Der Zeitstempel bleibt Bestandteil des Finding-/Fensterkontexts, ist aber nicht alleinige Vorkommensidentität.

### B2 – genaue Evidenzmenge muss definiert sein (P1)

DS-B beschreibt evidence_event_ids, legt aber noch nicht vollständig fest, welche Events in die Menge eingehen.

**Festlegung für den MVP:**
- Fall A: alle passenden login_failed-Events desselben (host,user) in [t_success-300s,t_success) plus genau das auslösende login_success-Event.
- Fall B: alle passenden sudo_command-Events desselben Hosts in [t_user_added-600s,t_user_added) plus genau das auslösende user_added-Event.
- event_count = Anzahl eindeutiger IDs in evidence_event_ids.
- Die Evidenzliste wird dedupliziert und deterministisch sortiert.

### B3 – User bei Fall B ist kein Gruppierungsschlüssel (P1)

Der Entwurf verlangt, dass user sowohl beim sudo_command als auch beim user_added gesetzt ist; sonst wird das Event ignoriert. Für Fall B ist jedoch nur host der Gruppierungsschlüssel. Die optionalen User-Werte sind Kontext, nicht Voraussetzung der zeitlichen Host-Korrelation.

**Korrektur:** Fehlende user-Werte dürfen die Korrelation nicht verhindern. Die Beschreibung soll „ausführender Benutzer nicht angegeben“ bzw. „Zielkonto nicht angegeben“ neutral verwenden, falls das jeweilige Feld fehlt. Es darf keine Identitätsgleichsetzung geben.

### B4 – Watermark und Re-Evaluation-Horizon sind nicht operational definiert (P1)

DS-B führt watermark_utc ein und beschreibt Events unterhalb des Wasserzeichens als vollständig; zugleich soll in [watermark-horizon,evaluation_time] reevaluiert werden. Der DS-A-Cursor liefert einen Byte-Offset, aber keinen verlässlichen Event-Time-Watermark. Logzeilen können out-of-order sein und RFC3164-Zeit ist heuristisch.

**Korrektur:** Für den MVP keinen watermark_utc-Parameter voraussetzen, bis eine belastbare Quelle für Event-Time-Coverage existiert. Eine zunächst zeitbasierte Re-Evaluation-Horizon darf verwendet werden, muss aber exakt definieren:
- welche Trigger-Events erneut ausgewertet werden,
- wie weit vor dem ältesten Trigger zusätzliche Lookback-Evidenz geladen wird,
- wie neue späte Events betroffene Vorkommen identifizieren,
- wie Events außerhalb der Horizon gespeichert und als nicht automatisch reevaluiert kenntlich gemacht werden.

Der vorgeschlagene Wert 3600 Sekunden bleibt ein Startwert, nicht ein bestätigter Betriebswert.

### B5 – Event-Stabilität muss als Eingangsvoraussetzung genannt werden (P1)

Die Korrelations-Idempotenz basiert auf Event-IDs. Bei wiederholtem direktem Parsen des bestehenden Snapshot-Pfads entstehen neue UUIDv4-IDs.

**Korrektur:** Der Phase-9-Korrelator arbeitet nur auf kanonischen Events, die bereits dauerhaft gespeichert und ihrer Quellposition zugeordnet wurden. Nicht persistente Snapshot-Neuparses sind keine idempotente Eingabequelle.

### B6 – Fall B Beschreibung und Ereignisanzahl präzisieren (P2)

Für Fall B muss klar sein, ob alle sudo_command-Events im Lookback oder nur ein einzelnes Event Evidenz sind. Der MVP-Vorschlag in B2 nimmt alle passenden sudo_command-Events auf. Die Beschreibung nennt beide User-Rollen nur, soweit vorhanden, und behauptet nicht, dass der ausführende Benutzer das Konto erstellt hat.

### B7 – Algorithmus-Komplexität (P2)

Die beschriebene Lookback-Suche pro Trigger kann bei linearer Suche O(k) pro Trigger und damit im Worst Case O(n²) erreichen. Der Entwurf nennt 100.000 Events, hat diese Grenze aber nicht gemessen.

**Korrektur:** Sliding-window/two-pointer oder indexierte Range-Abfrage verwenden. 100.000 und 10.000 bleiben unbestätigte Vorschlagsgrenzen bis zum Benchmark. Bei Überschreitung muss ein kontrollierter Fehler oder ein definierter Chunking-Modus bestehen.

## 6. Gemeinsame Schnittstelle – verbindlich zu harmonisieren

DS-A und DS-B verwenden nun kompatible Begriffe, aber sie müssen dieselbe interne Datenstruktur und Occurrence-Semantik vereinbaren.

Vorgeschlagener gemeinsamer Kandidat:

    FindingCandidate:
        finding: Finding
        occurrence_key: str
        evidence_event_ids: tuple[str, ...]
        evidence_fingerprint: str

DS-A darf diese Struktur für YAML-Detectors und Correlator-Persistenz verwenden; DS-B liefert sie aus CorrelationOccurrence. Der kanonische Finding-JSON-Vertrag bleibt unverändert.

### 6.1 Gemeinsame occurrence_key-Regel

Für jeden Korrelationskandidaten ist ein auslösendes Trigger-Event definiert:
- Fall A: das login_success-Event.
- Fall B: das user_added-Event.

occurrence_key ist ein voller SHA-256-Digest einer kanonischen Serialisierung mindestens folgender Werte:
- Formatversion,
- stabile rule_id,
- normalisierter host,
- typisierter Gruppierungsschlüssel (Fall A zusätzlich normalisierter user),
- trigger_event_id.

Die Trigger-ID verhindert Kollisionen bei zwei verschiedenen Trigger-Events mit gleichem Zeitstempel. Sie muss stabil sein, daher nur gespeicherte Events als Korrelator-Eingabe.

### 6.2 Gemeinsame evidence_fingerprint-Regel

SHA-256 aus rule_id und deterministisch sortierter, eindeutig serialisierter evidence_event_ids. Gleiche Evidenz ergibt gleiche Fingerprints. Neue verspätete Evidenz ändert den Fingerprint, nicht aber die occurrence_key des bereits bekannten Trigger-Vorkommens.

Bei gleichem occurrence_key:
- gleicher evidence_fingerprint → No-op.
- anderer evidence_fingerprint → bestehendes Vorkommen aktualisieren; event_count, description und finding_events-Evidenz aktualisieren; detected_at unverändert lassen.

Diese Update-Semantik ist die MVP-Empfehlung und bedarf abschließender Review-Freigabe.

## 7. Offene Freigabeblocker nach dieser Runde

1. DS-A muss finding_events, Start-/Endoffsets, Generation-FKs, Copytruncate-Prüfung, Error-Persistenz, Lease-DDL und Overlong-Line-Verhalten ergänzen.
2. DS-B muss Trigger-Event-ID in occurrence_key aufnehmen, Evidenzmengen exakt definieren, optionale User-Werte in Fall B zulassen und Watermark/Horizon operational klären.
3. Beide müssen die gemeinsame FindingCandidate-/Occurrence-Schnittstelle ausdrücklich bestätigen.
4. Die Re-Evaluation-Horizon und die Behandlung außerhalb der Horizon müssen von Projektleitung entschieden und mit Tests versehen werden.
5. Die überarbeitete Spezifikation muss nach diesen Korrekturen erneut von GRK-A und GRK-B geprüft werden.

## 8. Fazit

Die zweite Runde ist ein deutlicher Fortschritt; DS-A und DS-B haben fast alle grundsätzlichen Architekturkritiken aufgenommen. Es bleiben aber konkrete Kollisions-, Datenintegritäts- und Late-Event-Fragen. Deshalb ist die nächste sinnvolle Aktion eine kurze gezielte Nachbesserung bei DS-A und DS-B, nicht schon der finale GRK-Abschlussreview.
