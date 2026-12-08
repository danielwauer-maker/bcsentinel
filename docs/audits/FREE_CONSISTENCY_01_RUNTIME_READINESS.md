# FREE-CONSISTENCY-01 – Runtime-Nachweise

Status: BLOCKED. Der Referenzscan wurde nicht aus DEV gelesen. PR #224 ist ein Draft auf #223; #222 enthält die isolierte Revisionsprojektion.

## Vom Benutzer beobachtete BC29-UI

Der Benutzer berichtet: Free-Einmalnutzung wird deaktiviert; der Free-Report
bleibt nach Ablauf des Access Snapshots erneut öffnbar; ein zweites Unternehmen
zeigt keine fremde Historie; Modul- und Checkschalter sind im Free-Plan
deaktiviert; DH Exceptions verlangt Full oder Monitoring; Registrierung
verlangt E-Mail und Einwilligung; der DEV-Verbindungstest war erfolgreich.
Dies sind Nutzerbeobachtungen, keine unabhängig verifizierten Backend- oder
Tenant-Isolationsnachweise.

Das Manifest `bc-extension/app.json` nennt Version 1.0.2.68, Runtime 16.0,
Plattform und Application 27.0.0.0. Der Workflow
`.github/workflows/bc-extension-build-test.yml` ist gezielt per
`workflow_dispatch` ausführbar und lädt Compiler 16.2 sowie BC27-Symbole;
ein BC27-Symbolbuild ersetzt keinen BC29-Runtimenachweis. Ein erfolgreicher
Build ist für diesen Arbeitsstand noch nicht nachgewiesen (NOT_EXECUTED).

## Check- und Score-Vertrag

Der AL-Runner startet und beendet aktivierte Module; diese Fortschrittsanzeige belegt keine fachliche Nutzung. Er setzt `ChecksCount` abschließend auf `GetExpectedChecksCountForRun`: das ist die Anzahl aktivierter Start-Erwartungen, keine Ausführungszählung. Der Katalog beschreibt Verfügbarkeit, `enabled` die Aktivierung, Scope-Evidence die Anwendbarkeit und `bc-check-execution-partial-v1` nur ausdrücklich beobachtete Ausführungen. Fehlende Beobachtung ist weder PASS noch SKIPPED. FINDINGS und PASS sind bewertete Ausgänge, SKIPPED ist keine Bewertung; Vollständigkeit muss pro registriertem Check belegt werden.

Für eine unabhängige Reproduktion von 48 und 56 werden die exakten Finding-Codes, Originalkategorien, Severity und betroffenen Anzahlen sowie die zum Scan verwendeten Modulentscheidungen und Rundungsregeln benötigt. Der AL-Runner addiert Severity-Penalties (critical 10, high 6, medium 3, low 1) und Mengen-Penalties (0/1/2/4/6/8); pro Modul wird `100 - (penalty*100 div (penalty+40))` berechnet. Der Gesamtscore ist ein gerundeter gewichteter Mittelwert der aktivierten Module. Diese Formel ist Codeanalyse, kein Nachweis für den historischen Scan.

| Originalkategorie | Beispiele | Legacy AL Score | Full-Revision-Projektion | Entscheidung |
| --- | --- | --- | --- | --- |
| VENDOR | BLOCKED_VENDORS_WITH_OPEN_PURCHASE_DOCS, VENDORS_MISSING_EMAIL | Finance | Purchasing | Unterschiedlicher fachlicher Vertrag; historische Scores erhalten und fachliche Freigabe vor Vereinheitlichung einholen. |
| PURCHASE | PURCHASE_LINES_ZERO_COST, PURCHASE_ORDERS_OLD_OPEN | Purchasing | Purchasing | Übereinstimmung der Modulzuordnung; Ausführung pro Check dennoch nachweisen. |
| LEDGER | CUSTOMER_LEDGER_OVERDUE_30, VENDOR_LEDGER_OVERDUE_30 | Finance | Finance | Übereinstimmung. |

## Nicht registriertes Unternehmen

`IsRegistrationReady()` verlangt unregistrierten Status, gültige Kontakt-E-Mail, Zustimmung und API-Basis-URL. Die Aktion bleibt andernfalls deaktiviert. Verbindungsstatus verlangt URL und Token; Registrierungsstatus verlangt zusätzlich Registered und Tenant-ID. `GetFreeAssessmentDisplay` prüft nur, ob der Free-Scan bereits verbraucht wurde. „Scan möglich“ bezieht sich auf Modul-/Checkkonfiguration; die Startaktion benötigt zusätzlich eine Tenant-ID. Ohne tatsächliche Setup-Werte kann die Ursache einer deaktivierten Registrierung nicht individueller festgestellt werden. Die Formulierung kann irreführend sein; eine Text-/Vertragsänderung benötigt Produktentscheidung und Übersetzungen.

## AL-Build auf Windows / BC29

In einer eingerichteten Windows-Entwicklungsumgebung mit BC29-Symbolpaketen und AL-Compiler:

```powershell
powershell -ExecutionPolicy Bypass -File .\bc-extension\scripts\New-BCBuildWorkspace.ps1 -Profile DevCloud -SymbolSourcePath '<BC29-Symbolordner>'
& '<Pfad-zur-AL-Erweiterung>\bin\alc.exe' /project:.build\bc-extension\DevCloud /packagecachepath:.build\bc-extension\DevCloud\.alpackages /out:.build\bc-extension\DevCloud\BCSentinel.app
if ($LASTEXITCODE -ne 0) { throw 'AL-Build fehlgeschlagen' }
```

Compilerpfad und Symbolordner sind auf dem Windows-Rechner zu bestimmen; die Befehle wurden hier nicht ausgeführt. Vorhandene AppSourceCop-Baseline und Source-Uniqueness gemäß Repository-Regeln gesondert prüfen.

## DEV: Lesende Schema-Vorabprüfung

Nur nach Bestätigung von Host, Container und DEV-Zieldatenbank durch den Betreiber. Kein Kommando wurde hier auf DEV ausgeführt. Über den vorhandenen Datenbankclient als lesender Benutzer verbinden; keine URL, Passwörter oder Tokens ausgeben. Vor jeder Datenabfrage die benötigten Spalten aus `information_schema.columns` bestätigen und bei Abweichung abbrechen:

```sql
BEGIN TRANSACTION READ ONLY;
SELECT table_name, column_name, data_type FROM information_schema.columns
WHERE table_schema = 'public' AND table_name IN
('scans','scan_issues','scan_expectation_snapshots','scan_execution_evidence','assessment_scope_snapshots','assessment_scope_modules')
ORDER BY table_name, ordinal_position;
ROLLBACK;
```

Anschließend ausschließlich mit bestätigten Tabellen/Spalten und dem konkreten Scanfilter aggregierte Severity-, Kategorie-, Finding- und Modulwerte sowie gespeicherte Score- und Impactwerte lesen. Erwartungs- und Ausführungs-JSON nur lokal nach Schema parsen und aggregierte Statuszahlen ausgeben; keine vollständigen Payloads, Datensätze, Identitäten oder Check-Texte exportieren. Der Scope-Snapshot ist über Scan und Tenant zu binden. Katalog-, Aktivierungs-, Anwendbarkeits-, Ausführungs- und Bewertungszahlen getrennt berichten; unbekannte Werte nicht als Null ausgeben. Ein ausführbares versionsgeprüftes Abfrageskript und ein isolierter Test der AL-Scorefunktion stehen noch aus; die obige Schemaabfrage ersetzt sie nicht.
