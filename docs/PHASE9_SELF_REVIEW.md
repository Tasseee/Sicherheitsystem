# Phase 9 – Selbstreview und Auflagen-Abschluss

**Datum:** 25.12.2026  
**Geprüfter main-Stand:** 68fc3a040213bf54c4d27045c0e895eda356a349  
**Dokumentations-Branch vor dieser Änderung:** docs/phase9-current-state-audit, eb4452f2aa2eee9b15a346ad769926bfcac48553  
**Ergebnis:** Die bisher offenen Befunde A1–A4 und B1–B5 sind in der neuen PHASE9_SPEC_DRAFT.md durch explizite Vertragsentscheidungen adressiert. Das ist ein Selbstreview, keine unabhängige Freigabe.

## 1. Entscheidungen zu den letzten DS-A-Befunden

| Befund | Entscheidung in der neuen Spezifikation |
|---|---|
| A1: globaler event_correlation_state verliert Late-Event-Reevaluation | Vollständig verworfen. Deterministische Vollauswertung aller Trigger innerhalb Horizon; ältere Evidenz aus zusätzlichem Lookback wird immer mitgeladen. |
| A2: alter file_path kann nach Rotation auf neue aktive Datei zeigen | Pfadname allein ist nie Identität. Nur konfigurierte Rotations-Kandidaten mit passender Dateiidentität und Checkpoint dürfen als alte Generation geöffnet werden. Sonst generation_lost auditieren und neue aktive Generation bei Offset 0 starten. |
| A3: Trigger ohne Treffer werden wiederholt als unverarbeitet geladen | Es gibt keinen per-Event-„unverarbeitet“-Status. Jeder Trigger im begrenzten Zeitbereich wird deterministisch erneut bewertet; Occurrence-Schlüssel sichern Idempotenz. |
| A4: State-Markierung und Finding-Commit müssen atomar sein | Kein globaler Event-State. Finding, Occurrence und vollständige finding_events-Evidenz werden in einer Correlation-Transaktion atomar gespeichert. |

Zusätzlich wurde die Worker-Komplexität vereinfacht: Single-Worker pro source_id plus DB-CAS statt einer persistenten Lease-/Lock-Tabelle. DB-Lock-Timeout bleibt retrybar.

## 2. Entscheidungen zu den letzten DS-B-Befunden

| Befund | Entscheidung in der neuen Spezifikation |
|---|---|
| B1: Materialisierung scannt ganze Gruppe je Kandidat | Sliding-Window-Queue/Deque; nur aktive Evidenz des aktuellen Fensters wird materialisiert. Keine erneute Vollsuche der Gruppenliste pro Trigger. |
| B2: same-timestamp helper nicht definiert | Gleichzeitige UTC-Zeitstempel werden in Batches verarbeitet. Alle Trigger des Batches sehen nur strikt frühere Evidenz; erst danach werden Events des Batches als Evidenz hinzugefügt. |
| B3: Horizon und Evidenz-Ladebereich widersprüchlich | Trigger: [evaluation-horizon, evaluation]. Storage-Laden: [evaluation-horizon-600s, evaluation]. Ältere Events dürfen Evidenz für aktive Trigger sein. |
| B4: Zeitstempel auf Sekunden abgeschnitten | Integer-Epoch-Mikrosekunden bzw. UTC-aware datetime; interne timestamp_us-Spalte und Index; keine Float-Rundung. |
| B5: Host-Normalisierung uneinheitlich | Eine zentrale kanonische Vergleichsfunktion: host NFC/strip/casefold; user NFC/strip mit erhaltener Groß-/Kleinschreibung; UTC-Zeit präzise; optionale Werte konsistent. |

## 3. Weitere offene Designentscheidungen geschlossen

- Re-Evaluation-Horizon: 3600 Sekunden Default, zulässig 60–86400 Sekunden.
- Maximaler Event-Lookback: 600 Sekunden.
- Storage enthält keine globale event_correlation_state-Tabelle.
- Occurrence-Schlüssel enthält Formatversion, stabile Regel-ID, normalisierte Gruppe und trigger_event_id; vollständiger SHA-256.
- Evidence-Fingerprint nutzt den vollständigen SHA-256 über die sortierte eindeutige Evidenz-ID-Menge.
- Late Evidence aktualisiert dasselbe Occurrence; event_count und vollständige Links werden ersetzt; detected_at bleibt unverändert.
- Rotation: identitäts- und checkpointgebundene Wiederaufnahme; unauffindbare alte Generation wird sichtbar als lost markiert.
- Überlange EOF-Zeile: persistenter Discard-Modus bis LF; keine abgeschnittenen synthetischen Events.
- Keine persistente Lease-Tabelle im MVP; Single-Worker pro Quelle plus Cursor-CAS.
- Keine Telegram-Exactly-once-Behauptung. Alert-Outbox bleibt separater Scope.
- Fall B bleibt low severity ohne Maintenance-Filter; keine Actor-/Kausalitätsbehauptung.

## 4. Bewusst verbleibende Grenzen

Diese Punkte sind keine stillen offenen Fragen, sondern dokumentierte Scope-Grenzen:
- Copytruncate kann bei identischer Dateiidentität, Dateigröße und Checkpoint-Inhalten im Grenzfall unentdeckbar sein.
- RFC3164-Jahres-/UTC-Heuristik ist zeitlich unsicher.
- Korrelation bewertet Event-Time, nicht beweisbare Kausalität.
- Events außerhalb der Trigger-Horizon werden nicht automatisch als Trigger wieder geöffnet.
- Telegram-Zustellung ist ohne Outbox/providerseitige Idempotenz nicht Exactly-once.
- Dauerbetrieb, Retention und Backup/Restore bleiben getrennte Aufgaben.

## 5. Ergebnis und Review-Anforderung

Die neue Spezifikation ist intern konsistent genug für ein unabhängiges GRK-Abschlussreview. Sie ist **nicht** durch dieses Selbstreview freigegeben.

GRK-A und GRK-B müssen dieselbe Version prüfen. Erwartet werden konkrete P0/P1/P2-Befunde, jeweils mit verletztem Abschnitt, realistischem Gegenbeispiel und notwendiger Spezifikations- oder Teständerung. Ein pauschales „sieht gut aus“ reicht nicht; beide Reviewer sollen ausdrücklich bestätigen, wenn keine P0/P1-Befunde verbleiben.

Es wurden keine Produktivmodule, Tests, Roadmap-Status oder main geändert.


## 6. Ergebnis der unabhängigen GRK-Prüfungen

Zwei unabhängige Abschlussprüfungen zum Commit 9ad1aa5a7ae36772fc359355e63bcdc9db8ba856 kamen übereinstimmend zu **freigabefähig mit Auflagen**. Dieses Ergebnis ist keine Implementierungsfreigabe. Die Befunde und Entscheidungen stehen in docs/PHASE9_GRK_REVIEW_SYNTHESIS.md.

Die dokumentarischen Nachschärfungen werden im folgenden Commit festgehalten: rechts-exklusive Zeitintervalle, deterministische Same-Timestamp-Batches ohne gegenseitige Evidenz, at-least-once-Korrelation, atomare Ingestion inklusive Cursor/Audit/Discard, begrenzte Rotationskandidaten, fail-closed max_events über den vollständigen Lookback, atomare Evidenzersetzung mit Rollback-Test sowie Erhalt der alten Timestamp-API.

Die Prüfung identifizierte außerdem bewusst akzeptierte Grenzen: Copytruncate kann bei identischer Dateiidentität, Größe und Checkpoint unentdeckbar sein; Fall B kann legitime Administration als Finding mit Severity low erfassen; Telegram-Zustellung bleibt ohne Outbox nicht Exactly-once.

**Noch offen:** GRK-A und GRK-B müssen den aktualisierten gemeinsamen Commit erneut prüfen. Erst wenn beide bestätigen, dass keine offenen P0/P1-Befunde verbleiben, entscheidet die Projektleitung über eine Implementierungsfreigabe. Es wurden keine Produktivmodule, Tests, Roadmap-Status oder main geändert.
