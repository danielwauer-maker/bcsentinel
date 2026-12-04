# FULL-CATEGORY-01 – Mapping und Revisionsgrenze

## Stand

Der reine Python-Baustein `backend/app/services/full_category_projection.py`
ist eine ausdrücklich aufzurufende, flüchtige Vorschau, **kein Report, keine
Reportrevision und kein API-Endpunkt**. Er verändert keine Daten und ist nicht
an die bestehenden Free-, Full-, Validation-, Monitoring- oder Archivpfade
angeschlossen. Seine Versionskennung beschreibt die Berechnung, nicht eine
eindeutige ausgestellte Reportrevision. Das bisherige Blocker-Dokument beschreibt
die ursprüngliche Untersuchung; dieses Dokument ergänzt die Produktentscheidung.

`scan_catalog_1_0_2_57.json` enthält 199 eindeutige Check-/Kategoriekombinationen.
Der lokale Test gleicht alle 199 Paare mit der AL-Default-Registry ab. Das belegt
Registrierung, nicht Laufzeitausführung jedes Checks. Die Datei enthält die
vollständige nach Code aufgeschlüsselte Matrix; ihre Kategorie wird wie folgt
auf das fachliche Modul abgebildet:

| Originalkategorie | Anzahl | Fachliches Modul |
|---|---:|---|
| CUSTOMER | 19 | CRM |
| VENDOR | 19 | Purchasing |
| ITEM | 10 | Inventory |
| LEDGER | 2 | Finance |
| FINANCE | 16 | Finance |
| SALES | 21 | Sales |
| PURCHASE | 20 | Purchasing |
| INVENTORY | 19 | Inventory |
| CRM | 9 | CRM |
| MANUFACTURING | 17 | Manufacturing |
| SERVICE | 12 | Service |
| JOB | 10 | Jobs |
| HR | 12 | HR |
| SYSTEM | 13 | System |

Die sechs ITEM-Findings `ITEMS_MISSING_CATEGORY`,
`ITEMS_MISSING_INVENTORY_POSTING`, `ITEMS_NEGATIVE_INVENTORY`,
`ITEMS_WITHOUT_UNIT_COST`, `ITEMS_WITHOUT_UNIT_PRICE` und
`ITEMS_WITHOUT_VENDOR_NO` gehören zu Inventory. Die acht VENDOR-Findings
`VENDORS_MISSING_ADDRESS`, `VENDORS_MISSING_BANK_ACCOUNT`,
`VENDORS_MISSING_CITY`, `VENDORS_MISSING_EMAIL`,
`VENDORS_MISSING_PAYMENT_METHOD`, `VENDORS_MISSING_PAYMENT_TERMS`,
`VENDORS_MISSING_PHONE` und `VENDORS_MISSING_POST_CODE` gehören zu Purchasing.
`CUSTOMER_LEDGER_OVERDUE_30` und `VENDOR_LEDGER_OVERDUE_30` gehören zu Finance:
`RunLedgerAgingChecks` prüft offene, seit mindestens 30 Tagen fällige Debitoren-
bzw. Kreditorenposten; Sales bzw. Purchasing können betroffen sein, die
Hauptverantwortung für die Postenalterung ist Finance. Das bestehende
Scan-Ausführungsmodul ordnet LEDGER ebenfalls FINANCE zu. Die Abbildung für
VENDOR auf Purchasing folgt der fachlichen Scope-Zuordnung und unterscheidet
sich bewusst vom Ausführungsmodul FINANCE.

Die Vorschau akzeptiert nur ein exaktes Paar aus registriertem Code und
Originalkategorie; unbekannte Codes, Custom-Kategorien und Konflikte werden
ausgeschlossen. Ein gefälschtes identisches Code-/Kategoriepaar lässt sich ohne
vertrauenswürdige Herkunftsevidenz nicht von einem Standardcheck unterscheiden;
der Baustein allein beweist keine Herkunft. Doppelte Codes werden abgewiesen.
Ein nicht eingeschlossenes Modul bleibt ausgeschlossen, System muss enthalten
sein. Ein vom bestätigten Scope gelieferter Score wird unverändert übernommen;
die Vorschau selbst verifiziert keinen Scope und keine Berechtigung.

## Reportrevisionen und Kompatibilität

Archivierte Full-Reports werden unverändert aus ihrer gespeicherten Payload
ausgeliefert. Der bestehende eindeutige Archivschlüssel `(tenant, company, scan,
variant)` erlaubt keine zweite Full-Revision; eine neue Variant-Zeichenfolge
allein würde bestehende API-, Token-, Variant- und History-Verträge verändern.
Legacy-Endpunkte generieren Reports weiterhin live, ohne nachweisen zu können,
ob sie zuvor bereits ausgestellt wurden. Deshalb wurde kein Endpunkt global
umgestellt und keine neue Kunden-API eingeführt.

Für eine ausstellbare Revision fehlen eine dauerhaft eindeutige Identität,
unveränderliche revisionsspezifische Speicherung, ein expliziter autorisierter
Erzeugungs- und Abrufvertrag sowie die Einbindung in Summary, Details und v6.
Eine Freigabe für eine geeignete Persistenz-/API-Änderung ist separat nötig;
eine bestehende archivierte oder bereits ausgestellte Version darf dabei nicht
ersetzt werden. Ein historischer Scan kann mit der Vorschau rechnerisch neu
bewertet werden, jedoch wird damit kein neuer Kundenreport ausgestellt.

Der synthetische 95-Finding-Test verwendet bekannte Gesamtbeträge als künstliche
Fixture; er ist keine Rekonstruktion oder unabhängige Prüfung der historischen
95 Finding-Codes bzw. der DEV-Daten. Historische Datensätze, Score-Snapshots,
Reportpayloads und PDF-Layouts wurden nicht geändert. Die Korrektur ist nicht
runtime-abgenommen und der Sprint bleibt bis zu einer sicheren Reportrevision
und vollständigen Integrations-/Berechtigungsregression blockiert.
