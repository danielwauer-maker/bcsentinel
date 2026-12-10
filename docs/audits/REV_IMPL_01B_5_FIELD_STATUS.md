# REV-IMPL-01B.5: vorläufiger Feldabgleich

Die synthetische 95er-Fixture nutzt 94 Einzelwerte zu 600,00 EUR und einen zu
3.843,32 EUR. Sie ist keine Rekonstruktion historischer DEV-Daten. Der echte
Executive-/v6-Pfad wurde auf isoliertem PostgreSQL 15 ausgeführt.

Nachgewiesen sind Anzahl, Scope-Score, Gesamtimpact, Summe der Bereichsimpacts,
die 16 referenzierten Codes, v6-Detailcodes und Severity-Gesamtzahl sowie die
Prioritäts-Codeabdeckung für diese Fixture. Ein weiterer Test prüft ältere
Scope-Auswahl und Inventory-Ausschluss mit drei Findings.

Offen sind der vollständige feldweise Abgleich der Risiko-/Quick-Win-Listen,
der Qualitätskennzahlen und KPIs sowie gesonderte Purchasing-/Finance-Ausschlüsse
und Validation-/Monitoring-Regressionen. `headline` und `rating` stammen weiterhin
aus dem ursprünglichen Scan; sie sind nicht als scope-spezifische Aussage
verifiziert. `potential_saving_eur` wird aus dem gespeicherten ursprünglichen
Potenzial proportional zum Scope-Impact abgeleitet und ist nicht unabhängig pro
Finding belegt. Eine fachliche Entscheidung und Tests sind vor Integrationsfreigabe
nötig. Die Herkunft der historischen Findings ist weiterhin nicht nachgewiesen.
