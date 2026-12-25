# Phase 9 – Review-Synthese und Freigabeentscheidung

**Geprüfte Codebasis:** main @ 68fc3a040213bf54c4d27045c0e895eda356a349  
**Branch:** docs/phase9-current-state-audit  
**Zweck:** Konsolidierte Bewertung aller übermittelten Phase-9-Beiträge und Reviews.

## 1. Eingegangene Beiträge

- DS-A: Storage, Cursor, Quell-Deduplizierung, Finding-Fingerprint, additive Migration.
- DS-B: drei zeitliche Korrelationsfälle, API-Skizze und Testmatrix.
- GRK-A: Architektur-Review mit Urteil nicht freigabefähig, weil keine integrierte prüfbare Phase-9-Spezifikation vorlag.
- GRK-B: Adversarial Review mit Urteil, Phase 9 dürfe bis zur Klärung von Cursor/Replay, Host-Scope, NAT, Out-of-order und Kausalitätsgrenze nicht implementiert werden.
- Projektleitung: unabhängige Code-Bestandsaufnahme und Einzelreviews von DS-A und DS-B.

## 2. Konsolidiertes Urteil

**Phase 9: nicht freigegeben für Implementierung.**

Das Urteil von GRK-A und GRK-B ist für die Gesamtphase maßgeblich. Die Einzelentwürfe von DS-A und DS-B sind für die weitere Spezifikationsarbeit brauchbar, aber kein Ersatz für eine integrierte, abgestimmte und unabhängig geprüfte Spezifikation.

Die individuellen Reviews:
- DS-A: freigabefähig mit Auflagen für die weitere Spezifikationsarbeit.
- DS-B: freigabefähig mit Auflagen für die weitere Spezifikationsarbeit.
- Gesamtphase: nicht freigegeben.

Das ist kein Widerspruch: Die Entwürfe können als Diskussionsgrundlage geeignet sein, während die Gesamtarchitektur noch nicht implementierungsreif ist.

## 3. Abgleich der zentralen Risiken

| Thema | DS-A | DS-B | GRK-A | GRK-B | Konsolidierte Entscheidung |
|---|---|---|---|---|---|
| Event-Replay | source + offset | setzt vollständige Events voraus | stabile Quelle gefordert | Cursor/Replay kritisch | eigene Dateigeneration + Quellposition |
| Event-Identität | UUID bleibt UUIDv4 | korreliert bestehende Event-IDs | Vertrag bewahren | Replay kann Thresholds aufblasen | Quellposition separat, UUIDv4 unverändert |
| Finding-Idempotenz | Hash aus Event-IDs | dynamische rule_id | persistenter Schlüssel gefordert | Wiederholungsfenster verhindern | stabile rule_id + occurrence_key + event evidence |
| Late Events | nicht abschließend | zustandslos, an Aufrufer delegiert | Policy fehlt | Wasserzeichen gefordert | Re-Evaluation-Horizon muss entschieden werden |
| Host-Scope | Cursor ist sourcebezogen | host in Korrelationsgruppen | composite keys gefordert | gleiches user über Hosts trennen | host immer Teil der MVP-Gruppe |
| NAT/IP | line hash nicht gleich IP | src_ip als Distinct-Merkmal | Schlüssel validieren | NAT/Proxy False Positives | IP nur Metadatum, keine Personenidentität |
| Kausalität | nicht Hauptthema | erkennt Grenze | explizit gefordert | P0-Risiko | alle Findings ausdrücklich nicht-kausal |
| Migration | user_version vorgeschlagen | nicht vertieft | versionierte Migration gefordert | Testmigration gefordert | additive transaktionale Migration |
| Maintenance | nicht behandelt | Fall B betroffen | nicht vertieft | expliziter FP-Fall | Fall B max low, weitere Policy offen |

## 4. Kritische Architekturkorrekturen

1. **Cursor-Deduplizierung muss Dateigeneration enthalten.** UNIQUE(source_id, byte_offset) ist nach Rotation/Copytruncate nicht ausreichend.
2. **Event und Quellzuordnung müssen zusammen atomar persistiert werden.** Ein Duplicate-Insert darf kein verwaistes Event hinterlassen.
3. **Detector muss tatsächliche Event-Evidenz bereitstellen.** Der aktuelle evaluate()-Aufruf liefert nur Finding-Objekte, nicht die Event-IDs qualifizierender Cluster.
4. **Bytegenauer Collector ist neu zu entwickeln.** read_last_lines() ist ein Text-Snapshot und kein Cursor-Reader.
5. **rule_id bleibt stabile Regelkennung.** DS-Bs Vorschlag, Host/User/Fenster in rule_id zu kodieren, ist nicht zu übernehmen.
6. **Finding-Vorkommen und Evidenzversion sind verschiedene Identitäten.** Ein Occurrence-Key verhindert doppeltes Anlegen; eine Evidence-ID-Liste erlaubt Updates bei verspäteten Events.
7. **Korrelationsfälle müssen Host-aware und fehlende-Werte-sicher sein.**
8. **Zeitliche Korrelation darf keine Session- oder Kausalitätsaussage enthalten.**

## 5. Korrelationsumfang

Empfohlener MVP:
- fehlgeschlagene Logins gefolgt von erfolgreichem Login für denselben (host,user)-Schlüssel innerhalb eines gleitenden 300-Sekunden-Lookbacks;
- sudo_command gefolgt von user_added auf demselben Host innerhalb eines gleitenden 600-Sekunden-Lookbacks, ohne user-Gleichsetzung und mit Severity-Cap low.

Nicht in den ersten Korrelator aufnehmen:
- DS-B-Fall C, weil er bestehende distributed_ssh_failures-Regel überlappt. Eine Host-Härtung der bestehenden YAML-Regel wird separat entschieden.

## 6. Repository- und Branch-Grenzen

Alle bisherigen eigenen Arbeitsergebnisse liegen nur auf docs/phase9-current-state-audit. main bleibt bei 68fc3a040213bf54c4d27045c0e895eda356a349 und wurde nicht geändert.

Dokumente:
- PHASE9_DISCOVERY.md – Ist-Zustand und Leitplanken.
- PHASE9_DS_A_REVIEW.md – Review des Storage-/Cursor-Entwurfs.
- PHASE9_DS_B_REVIEW.md – Review des Korrelationsentwurfs.
- PHASE9_SPEC_DRAFT.md – konsolidierter, nicht freigegebener Entwurf.
- PHASE9_REVIEW_SYNTHESIS.md – diese Freigabe-Synthese.

## 7. Nächste Freigabeschritte

1. DS-A prüft und bestätigt/korrigiert Dateigeneration, Duplicate-/Orphan-Sicherheit, Byte-Cursor und Finding-Evidence-Schnittstelle.
2. DS-B bestätigt/korrigiert Fall A/B, Rolling-Window-Semantik, Case-C-Abgrenzung und interne Occurrence-Identität.
3. Projektleitung schließt alle offenen Entscheidungen in PHASE9_SPEC_DRAFT.md.
4. GRK-A führt ein vollständiges Architektur-Review der konkreten Datei aus.
5. GRK-B führt ein adversariales Review der konkreten Datei und Testmatrix aus.
6. Erst bei freigabefähigem Endurteil beider Reviewer wird die Spezifikation als PHASE9_SPEC.md übernommen und Implementierung beauftragt.

Bis dahin keine Codeänderung, keine Roadmap-Statusänderung und kein Merge.
