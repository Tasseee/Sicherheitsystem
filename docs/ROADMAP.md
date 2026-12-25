# Mini-SOC – Roadmap

## Zielbild

Ein lokales Security Operations Center für den eigenen PC bzw. das Heimnetz. Die bestehende Pipeline bleibt erhalten:

```text
Collector → Normalizer → Storage → Detectors → Alerter
                                      ↓
                                  Dashboard
```

Der aktuelle Stand verarbeitet vor allem Authentifizierungsereignisse. Eine vollständige Überwachung von Prozessen, Netzwerk, Dateien und Betriebssystemereignissen ist noch nicht implementiert.

## Phasen

| Phase | Ziel | Ergebnis / Abnahmekriterium | Owner | Status |
|---:|---|---|---|---|
| 0 | Architektur und Rollen | Architektur, Rollen und Zielpipeline dokumentiert | Projektleitung | 🟢 Abgeschlossen |
| 1 | Gemeinsame Schnittstellen | Event-/Finding-Contract, Paketstruktur und Importregeln | Projektleitung | 🟢 Abgeschlossen |
| 2 | Auth-Logquelle | Snapshot-Collector für Auth-Logs mit begrenztem Zeilenpuffer | DS-A | 🟢 Abgeschlossen |
| 3 | Normalisierung | SSH-, sudo- und useradd-Parsing; UTC-ISO-Zeitstempel; Eingabegrenzen | DS-B | 🟢 Abgeschlossen |
| 4 | Persistenz | SQLite-Schema, validierte Inserts, begrenzte Abfragen | DS-A | 🟢 Abgeschlossen |
| 5 | Detection-Engine | YAML-Loader, Zeitfenster, Gruppierung und Finding-Erzeugung | DS-B | 🟢 Abgeschlossen |
| 6 | Alarmierung | Optionaler Telegram-Alerter mit Secret-sicherer Fehlerbehandlung | DS-B | 🟢 Abgeschlossen |
| 7 | Regelpaket | Zehn defensive Regeln mit positiven und negativen Regressionstests | Projektleitung | 🟢 Abgeschlossen |
| 8 | Anomalie-Erkennung | Host-spezifischer Isolation Forest mit getrennter Baseline, Qualitäts-Gates und erklärbaren Scores (siehe [PHASE8_SPEC.md](PHASE8_SPEC.md)) | DS-B | 🟢 Abgeschlossen |
| 9 | Zeitliche Korrelation | Zusammenhänge zwischen Login-, sudo-, Konto- und späteren Systemereignissen | DS-A | ⚪ Geplant |
| 10 | PC-/Endpoint-Telemetrie | Zusätzliche OS-Collector für Prozesse, Netzwerk, Dateien, Dienste und Systemereignisse | Projektleitung + DS-A | ⚪ Geplant |

## Aktueller Abnahmestand

- Phase 0–8 sind implementiert und durch Tests bzw. CI abgedeckt.
- Die Detection-Engine enthält zehn YAML-Regeln.
- Detector-Eingaben werden gegen den Event-Contract validiert; doppelte Event-IDs zählen innerhalb eines `evaluate`-Aufrufs höchstens einmal.
- `distinct_by` zählt nur Events mit einem nicht-leeren Wert; unmögliche `group_by == distinct_by`-Regeln werden abgewiesen.
- Überlappende qualifizierende Fenster werden innerhalb eines Aufrufs zusammengeführt.
- Phase 8 ergänzt acht feste Features in UTC-basierten 5-Minuten-Fenstern und trainiert ein getrenntes Modell je Host; Trainings- und Scoring-Daten bleiben getrennt.
- Die Baseline benötigt mindestens 30 Fenster und mindestens drei variable Features. 30–99 Fenster gelten als `baseline_thin`, ab 100 Fenstern als `baseline_ready`; Findings aus dünnen Baselines bleiben auf Severity `low` begrenzt.
- Leere Zeitfenster werden noch nicht bewertet. Der Prototyp leitet keine Angriffsabsicht aus einem Anomaliescore ab.
- Die Phase-8-PR-CI war vor dem Merge auf Python 3.11, 3.12 und 3.13 mit jeweils 120 Tests erfolgreich; compileall und Streamlit-App-Smoke-Tests für alle sechs Dashboard-Seiten waren ebenfalls erfolgreich.
- GitHub Actions führt pytest, compileall und Streamlit-App-Smoke-Tests auf Python 3.11, 3.12 und 3.13 aus.
- Die sechs Dashboard-Seiten werden in CI mit Streamlit AppTest gestartet.

## Querschnittsarbeit vor Dauerbetrieb

Diese Punkte sind nicht durch die abgeschlossenen Modulphasen automatisch erledigt:

1. **Collector-Dauerbetrieb:** Der Collector liest derzeit einen Snapshot der letzten N Zeilen. Kontinuierliches Tailen, persistente Offsets, Rotationserkennung und Replay fehlen.
2. **Orchestrierung:** Es gibt noch keinen permanenten Worker/Scheduler, der Collector, Storage, Detectors und Alerter als dauerhafte Pipeline ausführt.
3. **Persistente Idempotenz:** Detector-Deduplizierung gilt nur innerhalb eines Aufrufs. Ein stabiler Quell-Cursor und ein persistenter Finding-Idempotenzschlüssel fehlen.
4. **SQLite-Schreibstrategie:** WAL und Busy-Timeout helfen bei Konkurrenz, ersetzen aber kein definiertes Single-Writer-/Queue-/Retry-Modell.
5. **Alert-Outbox:** Telegram-Zustellungen haben noch keine persistente Outbox, Retry-Queue oder Zustellhistorie.
6. **Dashboard-Zugriff:** Das Dashboard ist lokal und read-only. Remote-Betrieb bleibt bis zur Authentifizierung und Zugriffsbeschränkung ausdrücklich gesperrt.
7. **Datenaufbewahrung:** Aufbewahrungsfrist, Bereinigung und getesteter Backup-/Restore-Ablauf sind noch festzulegen.

## PC-weite Überwachung – geplante Erweiterung

Die Erweiterung bleibt Teil dieses Projekts und verwendet dieselbe Pipeline; es wird kein zweites Programm begonnen.

- **Prozesse:** Prozessstarts, Eltern-Kind-Beziehungen und relevante Prozessmetadaten.
- **Netzwerk:** Verbindungsmetadaten, lokale/entfernte Endpunkte und ungewöhnliche Verbindungsraten.
- **Dateien:** Änderungen an ausgewählten sicherheitsrelevanten Konfigurations- und Autostart-Orten.
- **Systemzustand:** Benutzer, Gruppen, Dienste, geplante Aufgaben und Berechtigungsänderungen.
- **Betriebssystemquellen:** Windows Event Log, Linux journald/auditd und macOS Unified Logging.

Vor Umsetzung werden pro Betriebssystem Berechtigungen, Datenschutz, Speicherbedarf und Event-Mapping festgelegt. Die erste Zielplattform ist noch nicht festgelegt. Bis die passenden Collector existieren, darf das Produkt nicht als vollständiger PC-Monitor bezeichnet werden.

## Statusdefinition

- 🟢 **Abgeschlossen:** Implementiert und durch passende Tests/CI geprüft.
- 🟡 **Beauftragt / in Arbeit:** Aufgabe hat einen Owner; die Integration und Abnahme stehen noch aus.
- ⚪ **Geplant:** Noch nicht begonnen.

## Nächste Schritte

1. Phase 8.1 vormerken: optionale Null-Fenster nur mit verlässlichem Collector-Coverage-/Watermark-Signal.
2. Danach Phase 9 planen: Ereigniszeit, Fenster, Cursor und Idempotenz sauber definieren.
3. Parallel als separates Arbeitspaket den Collector-Dauerbetrieb konzipieren, ohne das Event-Schema unkoordiniert zu ändern.

## Detector-Suppression – Follow-up

Ein partieller Überlappungsfall zwischen IP-basiertem Bruteforce und konto-weiten Fehlversuchen wurde durch Entfernen der Suppressoren von `repeated_failures_same_account` behoben. Beide Detection-Dimensionen können nun parallel Findings erzeugen. Fehlende Gruppierungswerte verhindern weiterhin die jeweilige Korrelation, bleiben aber in der Event-ID-Baseline sichtbar. Neue Regressionstests decken diese Verträge ab.
