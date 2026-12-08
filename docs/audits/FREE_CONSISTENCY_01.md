# FREE-CONSISTENCY-01 – vorläufiger Prüfstand

Status: BLOCKED. Referenzscan und BC29-Runtime wurden nicht eingesehen. Keine
Änderung historischer Daten; die folgenden Befunde beruhen auf Quelltext.

| Bereich | Befund | Offen |
| --- | --- | --- |
| Einkauf | Die Modulübersicht filterte `PURCHASING`, der AL-Katalog registriert 20 Checks unter `PURCHASE`; Zählung und Drilldown verwenden nun `PURCHASE`. | AL-Build, Runtime und tatsächliche Ausführung aller 20 Checks. |
| Kategorie | AL-Scoring ordnet `VENDOR` Finance zu; der separate Revisionspfad aus PR #222 ordnet `VENDOR` Purchasing zu. `PURCHASE` ist in beiden Purchasing. | Fachliche Entscheidung über diese unterschiedliche Semantik und Auswirkungen auf Legacy; keine globale Umstellung. |
| Checkzahl | `GetExpectedChecksCountForRun` zählt aktivierte Einträge der Start-Erwartung; der Runner überschreibt damit seinen laufenden Zähler. Die Anzeige belegt keine Ausführung sämtlicher Checks. | Anwendbarkeit, Skips und vollständige Ausführung benötigen belastbare Evidence und einen kompatiblen Anzeigevertrag. |
| Scope | Backend-Nutzungserkennung nutzt positive Profilzahlen für Finance, Sales, Purchasing und Inventory; andere Bereiche können `unknown` sein. Einzelne positive Alt-/Testdaten gelten dabei bereits als Aktivität. | Fachlicher Vertrag zur Unterscheidung früherer Nutzung und zu unzureichender Datenbasis; Free-Darstellung und tatsächlicher Referenzscope nicht verifiziert. |
| Score | AL summiert Finding-Strafen je Kategorie, normalisiert mit `100 - (Penalty * 100 div (Penalty + 40))` und gewichtet aktivierte Module. | Score 48 und Purchasing 56 ohne tatsächliche Finding-Einzelwerte nicht reproduzierbar; 100 ohne Findings belegt keine ausreichende Datenbasis. |
| Finanzen | Free-Report bildet aus `estimated_loss_eur` ein qualitatives Band; BC-Seiten zeigen einen Betrag. | Herkunft und Währungsbindung des konkreten Betrags sowie bestehender Anzeigevertrag nicht anhand des Referenzscans belegt. |

Fokussierte Backend-Regression auf isoliertem SQLite: `pytest -q tests/test_free_health_report.py tests/test_validation_scope_v1.py tests/test_executive_report.py tests/test_revision_executive_builder.py --tb=short`: 25 bestanden. AL-Compiler `alc` und der im Repository vorgeschriebene Windows-Interpreter sind in dieser Linux-Umgebung nicht vorhanden; ein AL-Build und BC29-Runtime-Test sind nicht ausgeführt. Die Backendtests validieren die AL-Änderung nicht. Keine DEV-/PROD-Verbindung, Migration oder Deployment.
