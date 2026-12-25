# Phase 9 – Review des DS-B-Entwurfs (zeitliche Korrelation)

**Codebasis:** main bei 68fc3a040213bf54c4d27045c0e895eda356a349  
**Grundlage:** DS-B-Entwurf als übermittelter Text, nicht als Repository-Datei  
**Review-Status:** freigabefähig mit Auflagen für die weitere Spezifikationsarbeit; keine Implementierungsfreigabe.

## Gesamturteil

DS-B liefert drei konkrete Korrelationsideen, eine API-Skizze und eine umfangreiche Positiv-/Negativ-/Mehrdeutigkeits-Testmatrix. Die fachliche Grenze, dass zeitliche Nähe keine gemeinsame Sitzung oder Ursache beweist, wird grundsätzlich erkannt. Auch die unterschiedlichen Rollen des Feldes user bei sudo_command und user_added werden im Fall B ausdrücklich berücksichtigt.

Der Entwurf ist dennoch nicht implementierungsreif. Besonders die Finding-Deduplizierung über dynamische rule_id-Werte ist mit dem aktuellen Storage nicht umgesetzt und vermischt Regelidentität mit Vorkommensidentität. Zusätzlich sind Fenstergrenzen, Late-Event-Verhalten, Host-Scope und die Überschneidung mit bestehenden Phase-7-Regeln zu präzisieren.

## Befunde

### P1 – Dynamische rule_id ist kein belastbarer Idempotenzvertrag

DS-B schlägt vor, Host, Benutzer-Hash und Fensterstart in rule_id einzubauen und anschließend im Storage mit ON CONFLICT(rule_id) DO NOTHING zu deduplizieren.

Das ist im aktuellen SQLite-Schema nicht implementiert: findings.rule_id besitzt keinen UNIQUE-Constraint. Die Tabelle hat nur eine separate AUTOINCREMENT-ID. Ein INSERT ... ON CONFLICT(rule_id) ist daher ohne zusätzliche Schemaänderung nicht zulässig.

Außerdem ist rule_id im Finding-Vertrag die Regelkennung. Werden Host, Nutzergruppe und Fenster in dieses Feld kodiert, wird aus einer Regel-ID eine Vorkommens-ID. Das erschwert Dashboard-Anzeige, Regelstatistik, Filterung und spätere Regelversionierung. Ein UNIQUE-Constraint nur auf rule_id würde zudem höchstens ein Finding pro dynamischer ID zulassen, aber keine aktualisierbare Evidenzsemantik bereitstellen.

**Korrektur:**

- rule_id bleibt stabil und bezeichnet den Korrelationsfall, z. B. temporal_failed_login_then_success.
- Eine separate interne occurrence_key identifiziert Host/Gruppe/Fenster.
- Ein separater Evidence-Fingerprint identifiziert den aktuellen Satz auslösender Event-IDs.
- Persistenz über eine eindeutige Vorkommensspalte oder eine Hilfstabelle; zusätzlich Evidence-Zuordnung (finding_events).
- Wiederholung desselben Vorkommens darf kein zweites Finding erzeugen. Neue Evidenz für dasselbe Vorkommen muss ausdrücklich aktualisiert oder als Revision behandelt werden.

Das ist mit DS-A zu vereinheitlichen. DS-A's Fingerprint nur über Event-IDs und DS-B's dynamische rule_id lösen unterschiedliche Identitätsprobleme; keiner der beiden Entwürfe allein definiert die vollständige Occurrence-/Revision-Semantik.

### P1 – Tumbling-Fenster und zeitliche Reihenfolge sind nicht ausreichend definiert

DS-B definiert Unix-epoch-ausgerichtete Fenster [start,end), verlangt aber zugleich, dass beide Actions im selben Fenster auftreten. Das kann eine fachlich passende Sequenz künstlich trennen, wenn sie über eine Bucket-Grenze läuft. Beispiel: fehlgeschlagene Logins kurz vor Ende eines 300-Sekunden-Buckets und der erfolgreiche Login kurz danach.

Für geordnete Sequenzen ist ein am Abschluss-Event verankertes gleitendes Lookback-Fenster klarer:
- Fall A: zu einem login_success werden vorherige login_failed desselben Hosts/Benutzers innerhalb der letzten 300 Sekunden betrachtet.
- Fall B: zu einem user_added werden vorherige sudo_command-Events desselben Hosts innerhalb der letzten 600 Sekunden betrachtet.

Das Intervall ist halboffen und die Reihenfolge strikt: früherer Zeitstempel < Abschluss-Zeitstempel. Bei identischen Zeitstempeln gibt es keine beweisbare Reihenfolge; die Sequenz wird nicht ausgelöst.

Falls DS-B stattdessen feste Epoch-Buckets beibehalten will, müssen Bucket-Grenzfälle ausdrücklich als beabsichtigte Erkennungslücke dokumentiert werden.

### P1 – Late Events bleiben ungelöst

DS-B erklärt den Korrelator zustandslos und schiebt die Verantwortung für vollständige Event-Mengen an Collector/Storage. Es steht aber nicht fest, wann ein Fenster vollständig ist, wie lange alte Bereiche erneut ausgewertet werden und was passiert, wenn Events nach der ersten Auswertung eintreffen.

Die deterministische rule_id-Idee verhindert höchstens die erneute Anlage einer bereits identisch benannten Meldung, sofern Storage entsprechend geändert wird. Sie beantwortet nicht, wie sich event_count und Evidence ändern, wenn ein weiteres Event zum selben Vorkommen gehört.

**Korrektur:**

Gemeinsame Phase-9-Spezifikation muss festlegen:
- alle Events werden zuerst dauerhaft gespeichert;
- Korrelation erfolgt auf Event-Time in UTC;
- ein verspätetes Event löst die erneute Bewertung des betroffenen Zeitbereichs aus, solange dieser innerhalb einer festgelegten Re-Evaluation-Horizon liegt;
- für dasselbe Vorkommen wird Evidenz aktualisiert, nicht unkontrolliert ein zweites Finding angelegt;
- Events außerhalb der Horizon bleiben gespeichert und werden als zu spät für automatische Korrelation erfasst; sie werden nicht stillschweigend verworfen.

Horizon und Wasserzeichen bleiben vor Implementierung zu entscheiden und adversarial zu testen.

### P1 – Fall C überlappt mit bestehender Phase-7-Regel

Fall C erkennt fehlgeschlagene Logins für (host,user) mit mindestens drei unterschiedlichen src_ip-Werten. Die bestehende YAML-Regel distributed_ssh_failures erkennt bereits fehlgeschlagene Logins für einen Benutzer von mindestens drei unterschiedlichen src_ip-Werten innerhalb von 300 Sekunden (aktuell ohne host im Gruppierungsschlüssel).

Damit ist Fall C kein neuer mehrstufiger Zusammenhang, sondern eine weitgehende Überschneidung mit einer vorhandenen Regel. Eine zweite parallele Regel würde zusätzliche Findings erzeugen und das Host-Scope-Problem möglicherweise nur teilweise überdecken.

**Korrektur:**

Fall C nicht als neue Phase-9-Regel implementieren. Als separaten Phase-7-Härtungspunkt prüfen, ob distributed_ssh_failures hostbewusst werden soll; das muss mit eigenen Regressionstests und Review erfolgen. Phase 9 konzentriert sich zunächst auf echte Action-Sequenzen über unterschiedliche Actions.

### P1 – Fallback von user auf src_ip muss typisiert und konsistent sein

In Fall A gruppiert DS-B normalerweise nach (host,user), wechselt bei fehlendem user aber zu (host,src_ip). Ein solches Fallback darf nicht unmarkiert in denselben Schlüsselraum fallen. Auch können ein Event mit user und ein Event ohne user, aber gleicher Quell-IP, dann unterschiedlichen Gruppen angehören.

**Korrektur für den ersten MVP:**

- Für Fall A nicht-leeren host und user verlangen.
- Events ohne user oder mit whitespace-only user werden für diesen Korrelationsfall ausgelassen und in skipped_events/statistics gezählt.
- Falls ein späterer Fallback eingeführt wird, muss der Schlüsseltyp explizit enthalten sein, z. B. (host, "user", value) oder (host, "src_ip", value); verschiedene Identitätsarten dürfen niemals zusammenfallen.
- Optionale Werte vor Gruppierung strippen; fehlende Werte bilden keine Null-Gruppe.

### P2 – Fall B ist nur host- und zeitbezogene Beobachtung

DS-B vermeidet korrekt die Gleichsetzung von sudo_command.user (ausführender Benutzer) und user_added.user (neu angelegtes Konto). Folglich bleibt als gemeinsamer Schlüssel nur host plus Zeitfolge. Das ist absichtlich schwache Evidenz: Auf einem Host können unabhängige Admin-Aktionen nahe beieinander auftreten.

**Korrektur:**

- Beschreibung darf nur sagen, dass sudo-Aktivität und Kontoanlage auf demselben Host zeitlich aufeinander folgten.
- Keine Formulierung, die den sudo-Benutzer als Ersteller des Kontos darstellt.
- Severity für den ersten MVP auf low begrenzen.
- Keine automatische Aktion und kein automatisches Zusammenführen mit einem anderen Incident allein durch Host+Zeit.
- Wartung/Automation als ausdrückliche False-Positive-Testfälle aufnehmen.

### P2 – NAT-/Proxy- und IP-Bedeutung sind nicht ausreichend eingeschränkt

Fall C behandelt unterschiedliche IP-Werte als unterschiedliche Quellen. Das ist ein beobachtbares Merkmal, keine Identität von Personen oder Geräten. Umgekehrt können viele legitime Benutzer hinter derselben NAT-/Proxy-IP erscheinen und in src_ip-gruppierten Regeln aggregiert werden.

**Korrektur:**

- IP ausschließlich als Netzwerk-Metadatum verwenden, nicht als Personen-/Geräteidentität.
- Case C aus dem MVP nehmen, bis Überschneidung und NAT-Auswirkung separat entschieden sind.
- Keine Beschreibung wie „Botnet“ oder „Angreifer“ aus IP-Diversität ableiten.

### P2 – Umfang der Testmatrix und Komplexitätsgrenzen

Die vorhandenen Tests decken mehrere wichtige Fälle ab. Es fehlen insbesondere:
- Sequenzen exakt über 300-/600-Sekunden-Grenzen,
- gleiche Gruppenwerte über verschiedene Hosts,
- Whitespace-only host/user/src_ip,
- identische Rohzeilen an verschiedenen Quellpositionen,
- wiederholte Auswertung und aktualisierte Evidenz,
- Maintenance-/Automation-Fälle,
- Out-of-order-Events innerhalb und außerhalb der festzulegenden Re-Evaluation-Horizon.

Die Grenzen 100.000 Events/10.000 Fenster sind Vorschläge ohne Messnachweis. Sie dürfen nicht als bestätigte Performance-Garantien dokumentiert werden. Als vorläufige Eingangsgrenze sind sie nur mit explizitem Verhalten (Chunking oder kontrollierter Fehler) und Tests geeignet.

## Abgleich mit bestehender YAML-Regelbasis

Die aktuelle rules.yaml enthält bereits:
- ssh_bruteforce,
- distributed_ssh_failures,
- password_spray_from_source,
- repeated_failures_same_account,
- multiple_user_accounts_created,
- user_account_created,
- sudo_command_burst,
- repeated_external_root_logins,
- root_login_external,
- single_failed_login.

Besonders distributed_ssh_failures überschneidet sich direkt mit DS-B-Fall C. Die vorhandenen gruppierten Regeln beziehen host derzeit nicht automatisch in alle Schlüssel ein. Das ist ein separater Härtungsbefund, aber kein Grund, eine zweite fast identische Regel unkoordiniert hinzuzufügen.

## Empfohlener Umfang für Phase-9-MVP

1. **Fall A:** Mindestens fünf login_failed und danach ein login_success für denselben nicht-leeren (host,user)-Schlüssel innerhalb eines gleitenden 300-Sekunden-Lookbacks. Strikte Event-Time-Reihenfolge. Keine Behauptung, dass Fehlschläge und Erfolg durch dieselbe Quelle oder Sitzung verursacht wurden.
2. **Fall B:** Mindestens ein sudo_command und danach ein user_added auf demselben Host innerhalb eines gleitenden 600-Sekunden-Lookbacks. user-Werte werden nicht als gleiche Person interpretiert. Finding maximal low severity und ausdrücklich als zeitliche Koexistenz formuliert.
3. **Fall C:** Nicht Teil des MVP; Überschneidung mit distributed_ssh_failures separat prüfen.

Für beide Fälle:
- host ist verpflichtend und wird getrimmt;
- fehlende/Whitespace-only Schlüsselwerte werden nicht gruppiert;
- UTC und Event-Time sind maßgeblich;
- gleiche Zeitstempel begründen keine Reihenfolge;
- Finding-IDs/Occurrence-Keys bleiben interne Storage-Metadaten; rule_id bleibt stabil.

## Urteil

**Freigabefähig mit Auflagen für die weitere Spezifikationsarbeit.**

Der DS-B-Entwurf ist eine brauchbare fachliche Grundlage. Vor Implementierung müssen Occurrence-Idempotenz und Evidence-Updates mit DS-A vereinheitlicht, die Fenstersemantik festgelegt, Late-Event-Verhalten entschieden und Fall C gegen die vorhandene YAML-Regelbasis abgegrenzt werden. GRK-A und GRK-B sollten anschließend die integrierte Spezifikation prüfen.
