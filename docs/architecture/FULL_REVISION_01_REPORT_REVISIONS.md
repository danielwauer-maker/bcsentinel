# FULL-REVISION-01: unveränderliche Full-Reportrevisionen

Status: Architekturvorschlag, keine Implementierungs- oder Deploymentfreigabe.
Stand: `staging` 8c91473; Analyse der Mapping-Vorschau aus Draft-PR #222,
Commit f68c03c. PR #222 ist nicht Bestandteil dieses Branches und nicht integriert.

## Empfehlung

Eine additive, ausschließlich für neue Full-Revisionen verwendete Tabelle
einführen. `report_archives` und sein bestehender eindeutiger Schlüssel bleiben
unangetastet. Eine explizite, autorisierte POST-Aktion erstellt eine neue,
zufällig identifizierte Revision und speichert eine vollständig validierte
Report- und v6-Viewmodel-Payload unveränderlich. Neue revisionsgebundene
Abrufpfade und Tokens beziehen sich immer auf diese ID. Vorhandene URLs, Grants,
Tokens, History und Validation-/Monitoring-Archive bleiben auf ihrem alten Pfad.
Ein GET erzeugt nichts und wählt niemals implizit die neueste Revision aus.

Der Mapping-Baustein aus #222 ist nur eine interne Vorschau: Er erstellt weder
ein vollständiges `ExecutiveReport` noch ein v6-Viewmodel oder eine persistierte
Revision. Seine Übernahme erfordert Review, Herkunftsprüfung, vollständige
Aggregation und Integrationstests. Der Produktivvertrag darf nicht die bloße
Vorschauversionsnummer als hinreichenden Reproduzierbarkeitsnachweis behandeln.

## Belegter Ist-Zustand

| Bereich | Befund / Fundstelle | Konsequenz |
|---|---|---|
| Archiv | `backend/app/report_archive_models.py`, Migration 0036: UNIQUE `(tenant_id, company_id, scan_id, variant)`; JSON, SHA-256, Zeit, `contract_version` | Nur eine Full-Payload je Scan; existierende Identität nicht umdeuten. |
| Ausgabe | `report_archive_service.archive_full_report` erstellt bei erstem berechtigten Link ein Archiv und gibt ein vorhandenes zurück; `report_render_data.py` überprüft den Hash | Archivierte Payload beibehalten; heutiges Verhalten ist nicht durch einen DB-Update-Schutz garantiert. |
| Live/Legacy | `routers/reports.py`, `report_legacy_family.py` und nicht scoped `report_render_data.py` bauen live neu | Ein bereits auf diesen Pfaden ausgestellter Report kann ohne gespeicherte Payload nicht als ursprüngliches Dokument reproduziert werden. |
| v6 | `full_report_render_service.build_full_render_vm` baut selbst einen Report und liest den neuesten bestätigten Scope; prüft u. a. Score, Codes, Prioritäten, Bereiche und Impact | Künftiger Revisionsbuilder muss einmal dieselbe projizierte Evidenz sowie denselben explizit gebundenen Scope für Report und VM verwenden. |
| Zugang | `issue_full_link`, `redeem_code`, `verify_scoped_session`: kurzlebiger Einmalcode, gehashter Grant, kurzlebiger Bearer mit Tenant/Company/Scan/Variant, aber ohne Revisions-ID | Alte Grants unverändert lassen; neue Claims mit Revision-ID und getrenntem Scope benötigen. |
| Isolation | `require_report_company`, `_require_company_scan`, `has_paid_full_access`, `enforce_tenant_is_active`; `report_native_access.py` bietet History | Dieselben Prüfungen bei Erzeugung, Einlösung und jedem Abruf erneut; keine ID als Autorisierung behandeln. |
| Navigation | `DHReportLinkMgt.Codeunit.al` öffnet `/reports/executive/{scan}/v6-link`; BC-Scan-History ist scanorientiert | Alter Link bleibt auf dem Altarchiv; Revisionen benötigen opt-in-Auswahl und eigene Links. |
| PDF | Legacy-Routen in `reports.py` und `report_legacy_family.py` rendern live; `executive_report_service.py` und `executive_report_pdf_service.py` enthalten getrennte Renderer | Bestehende PDF-URLs nicht auf Revisionen umlenken; identische JSON-Daten garantieren keine byte-identische PDF-Ausgabe. |
| Rollback | 0036 entfernt Archivtabellen beim Downgrade; 0039/0040 verweigern Downgrade bei nichtleerem Evidenzbestand | Für neue Evidenz Schutz nach 0039/0040; bestehende 0036 nicht als sicheren produktiven Rollback betrachten. |

Die SHA-256-Prüfung bestehender Payloads erkennt Änderungen nur, solange der
gespeicherte Hash vertrauenswürdig ist; sie ist keine Signatur und belegt weder
Ausstellungszeitpunkt noch Authentizität gegen einen Akteur mit Schreibzugriff
auf Payload **und** Hash.

## Datenmodell und Migration

Nach Bestätigung des tatsächlichen Alembic-Heads eine additive Migration nach
dem dann aktuellen Head (bei dieser Basis 0042) planen; keine Änderung von 0036.
Neue Tabelle `full_report_revisions`:

* `revision_id` UUID, globaler Primärschlüssel; zufällig, undurchsichtig, keine
  Berechtigung und keine zeitliche Reihenfolge. Foreign Keys und verbindliche
  Validierung für `tenant_id`, kanonische `company_id`, `scan_id`; Full-only
  statt eines frei wählbaren Variant-Felds. Indizes für Tenant/Company/Scan/Zeit.
* `scope_snapshot_id` und `scope_version` sowie zum Zeitpunkt der Erstellung
  fixierte Scope-Daten/Score in der Payload; referenzierte Scope-Zeile muss zum
  selben Tenant und Scan gehören und bestätigt sein. Kein nachträgliches
  Aktualisieren bei späteren Scope-Änderungen.
* `calculation_version`, `catalog_version` und Katalog-Hash,
  `render_contract_version`, Software-/Artefaktversion, Currency-Provenienz,
  explizite Klassifikations-/Provenienzentscheidung und gegebenenfalls weitere
  Eingabe-Fingerprints. Keine erfundenen Versionen für historische Daten.
* kanonische `payload_json`-Bytes, `payload_sha256`, `created_at_utc`,
  `created_by` bzw. geprüfte technische Principal-ID und Herkunft des Auftrags.
  Hash-Algorithmus und Serialisierungsversion festlegen; Hash beim Abruf vor
  Deserialisierung prüfen. Keine Secrets oder Tokens speichern.
* tenant-/scan-gebundener `idempotency_key` mit eindeutiger Constraint und
  Request-Fingerprint; gleicher Key und gleiche Anfrage liefern dieselbe ID,
  abweichender Request mit gleichem Key ergibt 409. Verschiedene Schlüssel
  dürfen bewusst getrennte Revisionen erzeugen. Unique-/FK-Checks plus
  Transaktion und Konfliktbehandlung sichern parallele Wiederholungen.

Revisionen insert-only ausgeben; Datenbankrechte und PostgreSQL-Trigger gegen
UPDATE/DELETE nach dem Muster 0039/0040, mit explizit geprüften Ausnahmen für
autorisierte Tenant-/Scan-Löschung und geltende Retention. Datenbankbindung
Tenant/Company/Scan/Scope ebenfalls erzwingen, nicht nur in Python prüfen.
Die Tests müssen Trigger, Cascade und Rollback auf PostgreSQL nachweisen.

Alte Archive werden nicht umgeschrieben oder automatisch kopiert. Für neue
History-Antworten können sie als typisierte Referenz `legacy-archive:{id}`
angezeigt werden; ein solches Tag bleibt klar von `revision:{uuid}` getrennt.
Vorhandene History-Antworten bleiben unverändert. Kein Claim, dass nicht
archivierte Legacy-Ausgaben existiert haben oder rekonstruierbar seien.

## Konkrete API- und Berechtigungsverträge

Vorgeschlagene neue, separat versionierte Pfade; Namen sind vor Implementierung
mit Frontend/BC abzustimmen:

1. `POST /reports/full/{scan_id}/revisions` mit kanonischer Company, expliziter
   `calculation_version`, bestätigter `scope_snapshot_id` und `Idempotency-Key`.
   Nach erfolgreicher Prüfung und Commit `201` mit `revision_id`, Version, Zeit,
   Hash und unveränderlichem Ressourcenlink; Wiederholung `200` mit derselben ID.
   Kein impliziter Aufruf aus Link, History, GET oder Scan-Abschluss.
2. `GET /reports/full/{scan_id}/revisions/{revision_id}` liefert genau die
   verifizierte Payload dieser Revision; keine Fallback-Suche nach Altarchiv und
   kein automatischer Neuaufbau bei fehlender oder beschädigter Payload. Falsche
   Bindungen nicht unterscheidbar als 404, Integritätsfehler als 409 ohne Details.
3. `GET /reports/full/{scan_id}/revisions` gibt paginiert revisionierte Metadaten
   aus; `POST .../{revision_id}/link` erstellt gezielt einen kurzlebigen Link.
   Die neue History-Ansicht darf Altarchive separat referenzieren, ohne das
   Format des bisherigen `/reports/access/history` zu verändern.

Schreibende Erzeugung erfordert aktiven Tenant, bestehenden Tenant-/Company-
gebundenen Scan, autorisierten Benutzer oder BC-Principal mit entsprechendem
Recht und aktivem Full-Entitlement, bestätigten Scope, gültige Währung und die
bisherigen Full-Baseline-/Preflight-Prüfungen. Nicht allein BC-Tenant-Token als
Beweis für eine bestimmte menschliche Rolle ausgeben. Die konkrete zulässige
Rolle/BC-Berechtigung ist vor Implementierung festzulegen. Für Browser-POSTs
gelten bestehende CSRF-/Session-Regeln. Bei Abruf, Code-Einlösung und Link-
Erzeugung Tenant-Aktivität, Company-Bindung und aktuellen Produktzugriff erneut
prüfen; History darf keine Premium-Metadaten an Free-Nutzer ausgeben.

Neuer Grant-Typ oder nullable, explizit geprüftes Revisionsfeld in einer
separaten Grant-Tabelle; bevorzugt separat, um bestehende Grants unverändert zu
lassen. Der gehashte Einmalcode bindet `tenant`, `company`, `scan`, `full`,
`revision_id`, Zweck und Ablauf. Der daraus erzeugte kurzlebige Bearer trägt
dieselben Claims und einen neuen revisionsspezifischen Scope/Typ. Ein altes
Token ohne Revision darf nur den bisherigen Endpunkt bedienen; ein neues Token
darf weder eine andere Revision noch einen alten Endpoint autorisieren.
Redeem bleibt atomar und einmalig; kein Token in Logs, Referrer oder Cache.
Testen, dass wiederholte oder manipulierte Context-Parameter fehlschlagen.

## Erstellung, v6 und Integrität

In einer konsistenten DB-Transaktion Scope-ID, Scope-Score, Rohfindings,
erforderliche Texte und belegte Scan-/Company-/Currency-Metadaten fixieren.
Bei veränderlichen Eingaben konsistente Isolation/Locks und ggf. gespeicherte
Eingabe-Fingerprints vorsehen; erst nach vollständiger Validierung atomar die
Revision einfügen. Bestehende ScanIssueRecord-, Scan- und Scope-Zeilen niemals
ändern. Scope-Score exakt übernehmen, nicht aus Findings berechnen.

Nach Freigabe den zentralen Mapping-Kern aus #222 nur in einem neuen Builder
verwenden. Vor Einsatz muss das Problem identischer gefälschter Code-/Kategorie-
Paare geklärt sein: wo belastbare Katalog-/Scan-Herkunft nicht nachweisbar ist,
fail-closed oder gesondert ausdrücklich gekennzeichnete Produktentscheidung;
kein Custom-Check allein wegen seines Namens freischalten. Originalkategorie
behalten und eine separate kanonische Bereichszuordnung verwenden. Aus genau
derselben akzeptierten Finding-Menge Count, betroffene Datensätze, Impact,
Bereiche, Top-Listen und Prioritäten aggregieren; doppelte Codes ablehnen.

`build_full_render_vm` so entkoppeln, dass der neue Pfad genau **ein** bereits
erzeugtes Reportobjekt und den exakt gebundenen Scope erhält. Legacy-Aufruf
behält seine bisherige Semantik. Vor Persistenz müssen v6-Validierung und
Summary-/Detail-/Bereichs-Reconciliation für die neue Revision bestehen;
ein nicht reconcilter Wert ist kein erfolgreicher Abschluss. Report und VM
zusammen als versioniertes Envelope speichern, nicht nachträglich live ergänzen.
95 / 60.243,32 EUR / 56 nur mit belegten synthetischen Inputs testen; sie sind
keine Anweisung zum Überschreiben des DEV-Scans.

Abrufreproduzierbarkeit bedeutet gespeicherte validierte Bytes plus Hash, nicht
Zusicherung, dass spätere Neuberechnung identische Ergebnisse liefert. Vollständig
reproduzierbare Neuberechnung benötigt auch unveränderliche Versionen sämtlicher
Texte, Regeln, Scope- und Inputdaten; fehlende historische Provenienz ausdrücklich
als nicht nachweisbar markieren. Für bytegenau reproduzierbare ausgestellte PDFs
die tatsächlich ausgegebenen PDF-Bytes mit eigenem SHA-256 revisionsgebunden
archivieren und wieder ausliefern; nur ein JSON-Snapshot und ein neuer Renderer
garantieren das nicht. Ob sofort bei Erzeugung ein PDF ausgestellt wird oder
erst eine separat autorisierte Ausgabe erfolgt, ist eine Produktentscheidung.
Bis dahin keine Garantie bytegleicher PDF-Neurenderings behaupten.

## Legacy und Navigation

Bestehende archivierte Payloads und deren URLs/Tokenauflösung bleiben stabil.
Für vor Einführung archivierte Exemplare gilt die gespeicherte Payload als
belegtes Archiv; sie wird nicht nachträglich mit neuer Logik überschrieben.
Für frühere live erzeugte HTML-/PDF-Reports ohne belastbar gespeicherte Payload
und Ausgabezeit gilt **historisch nicht reproduzierbar**. Eine neue Revision ist
eine neue Bewertung, niemals eine als Original bezeichnete Rekonstruktion.
Legacy-Live-URLs bleiben technisch live und revisionslos; ihre frühere Ausgabe
ist nicht stabilisierbar, ohne einen neuen Vertrag einzuführen. Auch künftig
darf keine neue Mapping-Logik über sie stillschweigend aktiviert werden. Welche
Übergangskennzeichnung oder Abschaltung für solche URLs zulässig ist, bedarf
einer Produktentscheidung.

Für BC und Viewer separate History mit explizit angezeigter Revisions-ID,
Erstellzeit, Berechnungsversion, Status und Auswahl; kein automatischer Wechsel
auf die neueste Revision. Neuer Link muss die ID bis Exchange und Renderdaten
durchreichen. Alte BC-Scan-History und `v6-link` bleiben unverändert. Konkrete
Anpassung des externen Report-Viewers ist separat zu inventarisieren; ein
Backend-only-Plan belegt keinen vollständigen Navigations- oder PDF-Vertrag.

## Test- und Freigabematrix

| Bereich | Erforderliche Nachweise |
|---|---|
| Migration | isoliertes PostgreSQL: Upgrade/Downgrade/Upgrade leer; gemischte alte Full/Validation/Monitoring-Archive byte- und hashgleich; Constraints, Bindungen, Trigger und Cascade; Downgrade bei Revisionen verweigert. |
| Historie | alte URLs, alte Tokens, existierendes Archiv, ursprüngliche History und alte PDF-Pfade vor/nach unverändert; nicht archivierte Legacy-Ausgabe als nicht reproduzierbar gekennzeichnet. |
| Revision | zwei explizite Aktionen erzeugen unterschiedliche IDs; GET erzeugt nichts; Idempotenz, konkurrierende POSTs, crash/rollback, unveränderbare Payload und Hashmanipulation; kein automatischer Backfill. |
| Security | andere Tenants/Companies/Scans/Revisionen, nicht autorisierte Rollen, Free, abgelaufene Rechte und deaktivierter Tenant; Cross-revision-token, Einmalcode-Replay, CSRF, falscher Variant und fehlende Revision fail-closed. |
| Mapping/Scope | alle 199 Katalogpaare, 16 bekannte Codes, Item/Vendor/Ledger, include/exclude/inherit, Modulexklusionen, unbekannte/Custom-/gefälschte Herkunft, fehlende/mehrdeutige Definitionen, Duplikate. |
| v6/Score | künstliche 95/60.243,32/56-Fixture, Score aus bestätigtem Snapshot, alle Detail-/Bereichs-/Impact- und Prioritätsinvarianten, ausschließende Scopes; Report und VM aus demselben Objekt. |
| PDF/Navigation | gewählte Revision explizit; gespeicherte PDF-Bytes/Hash sofern versprochen; Viewer-/BC-Vertrag, Entitlement nach Ablauf, reales Chromium, Sprache, Layout und visuelle Regression. |
| Andere Produkte | Free-Vertrag und Grenzen, Validation-/Monitoring-Archivierung, History, Token, Berechtigungen und unveränderte Ergebnisse; alte und neue Pfade gemeinsam testen. |

## Rollout, Rollback und offene Entscheidungen

Erst Migration und Code in isolierter Testumgebung mit Backup-/Restore-Nachweis;
neuen Pfad feature-gated und standardmäßig aus. Altpfade laufen unverändert.
Kein Deployment ist durch diesen Plan autorisiert. Eine Abschaltung des neuen
Features darf keine bereits ausgestellten Revisionen unzugänglich machen: Lese-
und Verifikationspfad für bestehende IDs muss erhalten bleiben oder vor Rollback
mit gleichwertiger Version wiederhergestellt werden. Alter Code ignoriert die
neue Tabelle, kann aber neue Revisionen nicht abrufen; ein reiner Code-Rollback
ist daher nach Ausstellung kein vollständiger funktionaler Rollback.

Migration-Downgrade nur bei leerer Revisionstabelle und ohne neue Grants;
andernfalls fail-closed wie 0039/0040. Kein automatisches Löschen oder Verwerfen.
Bei erforderlicher Wiederherstellung: getesteten Backup-/Restore- und
Kompatibilitätsplan mit Erhalt seit Backup entstandener Revisionen/Grants
vorab gesondert freigeben. PostgreSQL-Backup allein ist kein Restore-Nachweis.

Vor Implementierung zu entscheiden: wer darf revidieren; Herkunftsbeweis und
Verhalten bei unbelegten historischen Codes; Scope-Auswahl und Currency-/Text-
Versionierung; PDF-Bytegarantie und Aufbewahrung; UI-/Viewer-Repository und
Legacy-URL-Kennzeichnung; Retention und Löschrecht; Schlüsselrotation/signierte
Integrität; Feature-Gate-Semantik nach Ausstellung. Die Korrektur aus #222 ist
erst nach Review und Integration freigegeben, nicht durch diesen Plan.

## Voraussichtlich betroffene Dateien

* `backend/app/report_archive_models.py` und neue Alembic-Migration: additive
  Revisionen/Grants, Constraints, Trigger und geschützter Downgrade.
* `backend/app/services/report_archive_service.py` und neuer/erweiterter
  Revisionsservice: Autorisierung, Idempotenz, Speicherung, Hash, Einmalgrants.
* `backend/app/services/executive_report_v2_service.py`,
  `full_report_render_service.py` und Mapping aus #222: expliziter Scope,
  einmalige Projektion und v6-Verifikation ohne Änderung des Altpfads.
* `backend/app/routers/report_native_access.py`, `report_render_data.py`, neue
  Revisionsrouten/Schemas: separate API und revisionsgebundene Tokens; bestehende
  Verträge beibehalten. `reports.py` / `report_legacy_family.py` primär auf
  unverändertes Verhalten testen, nicht pauschal umstellen.
* `bc-extension/app/src/codeunits/DHReportLinkMgt.Codeunit.al`,
  `pages/DHDeepScanRuns.Page.al`, Übersetzungen und externer Viewer: explizite
  Revision-Auswahl nach eigener Freigabe; PDF-Routen nur für neuen Vertrag.
* `backend/tests/test_native_full_access.py`,
  `test_full_report_render_service.py`, `test_full_render_standard_scope.py`,
  `test_v2_variant_archive_access.py`, Migrations- und neue Revisions-/Security-
  Tests; PostgreSQL und reale Viewer-/BC-Runtime gesondert nachweisen.
