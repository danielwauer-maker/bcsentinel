# REV-IMPL-01B.6 – Reportfeldmatrix, vorläufig

Status: nicht vollständig fachlich abgenommen. Die Testspalte nennt nur im
aktuellen Lauf nachgewiesene Prüfungen, keine Produktiv- oder BC-Runtime-Freigabe.

| ExecutiveReport-Felder | Quelle / Bedeutung | Scope und Prüfung |
|---|---|---|
| contract_version, financial_methodology, report_variant, dashboard_mode | bestehender Reportvertrag | unverändert; versionsspezifische Geltung offen |
| report_id, tenant_id, scan_id | Builder / Scan-Identität | Tenant/Scan geprüft; revisionsspezifische ID fehlt |
| language, scan_type, generated_at_utc, scan_generated_at_utc, company_label, environment_label, app_version | Tenant-/Scan-/Run-Metadaten | Company gebunden; Herkunft einzelner Metadaten gesondert offen |
| executive_summary, headline | explizit bestätigter Scope und Score | Headline aus Scope-Zusammenfassung; neuer Builder-Test PASS |
| data_health_score, score_status, rating | bestätigter Scope / bestehende Score-Skala | Score und Label aus Snapshot; neuer Builder-Test PASS |
| total_records, checks_count, checks_total | ursprüngliche Scan-Metadaten | keine Finding-Scope-Projektion; ausgeführte Coverage nicht unabhängig belegt |
| issues_count, affected_records, estimated_loss_eur | akzeptierte Findings | Scope-abhängig; Builder-Tests für Counts und Impact PASS |
| potential_saving_eur | Revisionsvertrag `executive-revision-v1` | `null`, Status `not_established`; isolierter Executive-/v6-Test PASS |
| estimated_premium_price_monthly, roi_eur | interne Scan-/Commercial-Werte, aus Serialisierung ausgeschlossen | nicht für Revision bestätigt; kein neuer Produktpreisvertrag |
| validated_improvement_eur, realized_saving_eur | bestehender optionaler Reportvertrag | keine validierte Revisionsevidenz; muss unbekannt bleiben |
| validation_baseline_eligible, validation_baseline_scan_id | Scan-ID und Verbrauch eines Validation-Credits | v6-Prüfung vorhanden; vollständiger Baseline-Nachweis offen |
| applied_exception_count, exceptions_applied, exception_count, applied_exceptions | Scan-Metadatum bzw. Exception-Snapshot | v6 verweigert nicht klassifizierte Ausnahmen; Zählerabgleich für Revision offen |
| top_risks, quick_wins, critical_findings, financial_risks | akzeptierte Findings, bestehende Prioritäts-/Listenregeln | neu berechnet; vollständige Ausschlussmatrix offen |
| data_quality, master_data_quality | Scope-Modulscores und akzeptierte Findings | neu berechnet; Vollständigkeit sämtlicher Module und Lokalisierungen offen |
| business_area_impact | akzeptierte Findings und Scope-Modulscore | Summe und v6-Reconciliation in synthetischen Tests; Cent-Rundung und Ausschlussmatrix offen |
| severity_distribution | akzeptierte Findings | neu berechnet; 95er Gesamtzahl früher getestet, alle Stufen noch offen |
| priority_matrix | akzeptierte Findings und bestehende Regeln | v6 prüft Referenzen; vollständige Randfälle offen |
| kpis | Scope-Score, akzeptierter Impact/Count | kein Einsparungs-KPI im Revisionsvertrag; isolierter Test PASS |
| recommended_actions, next_steps | bestehende allgemeine statische Texte | nicht als Finding-Nachweis behandeln; Eignung für ausgeschlossene Module offen |

Der isolierte Vertrag `executive-revision-v1` und das Viewmodel
`full-v6-revision-v1` stellen die unbelegte Einsparung als `null` und
`not_established` dar, auch in `validationBaseline.potentialEur`. Der Legacy-v6-
Vertrag bleibt unverändert. Spätere PDF-/UI-Renderer müssen diesen neuen Vertrag
explizit unterstützen und `null` als unbekannt darstellen. Historische
Provenienz und Retention bleiben zusätzliche separate Freigabepunkte. Der
vollständige feldweise und lokalisierte Konsistenznachweis bleibt offen.
