# REV-INTEGRATION-01 – Integrationsprüfung

## REV-CONCURRENCY-04 – abschließender technischer Nachweis

Basis `1b480e0463b375c1f7a6b2dd12555d3702efe2ca`. **READY FOR CONTROLLED DEV INTEGRATION REVIEW**; keine Kunden- oder Produktionsfreigabe. Frühere BLOCKED-Bewertungen unten sind historische Prüfstände. Katalogherkunft, historische Provenienz, Retention-/Löschfreigabe und UI/PDF bleiben gesonderte Freigabepunkte.

PostgreSQL 15, Alembic `0043_full_report_revisions`: zweimal `pytest -q category_tests/test_full_revision_postgres.py category_tests/test_full_revision_integrity.py --tb=short`, der zweite Lauf auf einer frisch migrierten wegwerfbaren Datenbank: jeweils **51 bestanden, 0 Fehler, 0 Skips**.

| Fall | Ergebnis |
| --- | --- |
| A | PASS: konkurrierende Löschungen eines ungeschützten Scans. |
| B | PASS: Reconciliation und Löschung in beiden getesteten Reihenfolgen. |
| C | PASS: konkurrierende Reconciliations mit überlappenden geschützten und ungeschützten Kandidaten; keine Teillöschung. |
| D | PASS: Revision vor Reconciliation mit Commit und Rollback sowie Guard zuerst. |
| E | UNSUPPORTED: Eine gültige Revision setzt einen bestätigten Scope voraus, der die Scan-Löschung verhindert. |
| F | PASS: HTTP 409 und identischer Datenbestand in unabhängiger Session; synthetische Record-Identity-Evidence besteht den vorhandenen fachlichen Verifizierer. |
| G | PASS: Guard sperrt A, B und C; konkurrierende Revision wartet nachweisbar auf PostgreSQL-Sperre; Guard verweigert und rollt zurück; Revision committet oder rollt zurück. A, B, C und die vorhandene Evidenz bleiben erhalten. |

Fall F vergleicht einzeln Scan, Findings, Scope-Snapshot und Module, Revision inklusive Payload und SHA-256, ReportArchive, ReportAccessGrant, ScanExpectationSnapshot, ScanExecutionEvidence, ScanRecordIdentityEvidence, ScanExceptionSnapshot, ScanExceptionSnapshotCapture sowie ValidationScopeBinding für Baseline- und Validation-Bezug. Scanstatus und zugehörige Scans werden ebenfalls verglichen. Alle Daten sind synthetisch; Trigger und Constraints bleiben aktiv.

## Nachtrag REV-CONCURRENCY-03

Basis `2bf9734640121794b69d55fbf0d7de99d0143de0`. Entscheidung **BLOCKED**:
Der HTTP-Antwortfehler ist behoben; eine vollständige Evidenzprüfung für alle
geschützten Beziehungstypen und weitere gemischte Race-Reihenfolgen bleiben offen.

Die zuvor reproduzierten vier Rennen meldeten jeweils doppelt eine Löschung.
Der Retention-Guard gibt nun die nach `FOR UPDATE` noch vorhandenen Scan-IDs
zurück. Die Löschendpunkte verwenden nur diese IDs. Die erste Anfrage liefert
weiterhin HTTP 200/`deleted`, die später eintreffende HTTP 200/`not_found`;
Reconciliation nennt in `deleted_scan_ids` nur tatsächlich eigene Löschungen.
Der 409-Schutz bleibt unverändert. Die Antwortstruktur und Statuscodes bleiben
erhalten, lediglich die bisher falschen Inhalte ändern sich. Die geprüften
BC-Extension-Reconciliation-Aufrufe prüfen nur den HTTP-Erfolgsstatus.

Die künstlichen Scan-IDs sind pro Test eindeutig. PostgreSQL-Sperrwartezeiten
wurden über `pg_blocking_pids` beobachtet; die Endzustände wurden aus neuen
Sessions abgefragt. Für die Guard-zuerst-Tests wird dieselbe sortierte Scan-
Zeilensperre in einem Test-Wrapper vor dem tatsächlichen Guard gehalten.

| Fall | Nachweis |
| --- | --- |
| A | PASS: Zwei HTTP-Löschungen auf einem Scan; erster Commit `deleted`, zweiter `not_found`, beide 200, Scan fehlt. |
| B | PASS: Beide Reihenfolgen Delete/Reconciliation für einen Kandidaten; erster Commit meldet die ID, zweiter nicht; beide 200, Scan fehlt. |
| C | PASS für zwei identische überlappende Mengen mit einem geschützten und zwei ungeschützten Scans: beide Anfragen erhalten 409, kein Scan entfernt, Revision und Scope erhalten. Die erste Testsession hält zuvor die sortierten Zeilensperren. |
| D | PASS für getestete Ordnungen: Revision-Insert zuerst mit Commit oder Rollback, Reconciliation wartet und antwortet 409; Guard zuerst wird wegen Scope 409 abgewiesen, danach committet die Revision. |
| E | UNSUPPORTED: Revision benötigt einen bestätigten Scope; der bestehende Schutz verhindert Löschung dieses Scans. |
| F | PARTIELL: Revision-Commit vor Delete führt zu 409; Scan, Test-Finding, Scope, Revision-Payload und -Hash, Archiv und Grant erhalten. Andere Evidenz-Beziehungstypen wurden nicht vollständig befüllt und verglichen. |
| G | PARTIELL: gemischte Kandidaten bleiben bei Revision-Commit und -Rollback sowie konkurrierenden Reconciliations erhalten. Guard-zuerst mit gemischter Menge und vollständiger Evidenzprüfung ist offen. |

Isoliertes PostgreSQL 15 / Alembic 0043: `pytest -q
category_tests/test_full_revision_postgres.py category_tests/test_full_revision_integrity.py
--tb=short` **48 bestanden, 0 fehlgeschlagen, 0 übersprungen**. Isoliertes
SQLite für `tests/test_retention_http.py tests/test_scans.py tests/test_admin.py
tests/test_executive_report.py tests/test_revision_executive_builder.py
tests/test_full_report_render_service.py tests/test_free_health_report.py
tests/test_validation_scope_v1.py tests/test_monitoring_report_mr1_mr5.py`:
**72 bestanden**. Kein DEV-/PROD-Zugriff und keine Kundenfreigabe.

## Nachtrag REV-CONCURRENCY-02

Stand: Änderungen auf Grundlage `aea7e5d5d4a55b4ff37f9042515a5fc8947334b9`;
der diese Änderungen enthaltende Git-Commit ist anhand dieses Dokuments im
Branch-Verlauf identifizierbar. **Entscheidung: BLOCKED.** Keine Kundenfreigabe.

Die zuvor nachgewiesenen Testisolationsfehler wurden im Testaufbau behoben:
committende Fixtures verwenden individuelle IDs. Der Migrationszyklus erhält
eine separate, zufällig benannte Datenbank, die regulär mit Alembic migriert
und danach entfernt wird. Die sonstigen committeten Fixtures verbleiben nur im
wegwerfbaren PostgreSQL-Container und werden mit diesem entfernt; es werden
keine Inhalte einer fremden Datenbank gelöscht.

PostgreSQL 15, Migration `0043_full_report_revisions`: Der Befehl
`pytest -q category_tests/test_full_revision_postgres.py category_tests/test_full_revision_integrity.py --tb=short`
ergab zweimal auf jeweils frisch gestarteter Datenbank **43 bestanden, 0
fehlgeschlagen, 0 übersprungen**. Derselbe Satz bestand anschließend in
umgekehrter Testreihenfolge mit 43 Tests. Die Tests benutzen den lokalen
PostgreSQL-Container, nicht DEV oder PROD. Ein zuvor gesondert berichteter
DEV-Restore/Migrationstest wurde nicht erneut ausgeführt.

| Fall | Nachweis und Grenze |
| --- | --- |
| A | PASS für zwei echte HTTP-Löschungen desselben ungeschützten Scans: die zweite Session wartet auf die erste, danach beide Commit/HTTP 200, Scan fehlt. |
| B | PASS für Reconciliation zuerst, Löschung wartet und committet anschließend; HTTP 200 für beide, Scan fehlt. Die Gegenreihenfolge ist nicht getestet. |
| C | PASS für zwei überlappende Reconciliations desselben Kandidaten: zweite wartet, beide committen mit HTTP 200, Scan fehlt. Größere Mengen und geschützte Überlappungen sind nicht getestet. |
| D | PARTIELL: offene Revisions-Transaktion gewinnt vor HTTP-Reconciliation, danach 409 und keine Teillöschung. Reconciliation zuerst und Revisions-Rollback sind nicht vollständig geprüft. |
| E | UNSUPPORTED als vollständiges Rennen: eine gültige Revision benötigt einen bestätigten Scope; der bestehende Guard schützt Scans mit Scope vor Löschung. Eine künstliche Umgehung wäre vertragswidrig. |
| F | PARTIELL: Revision committet vor HTTP-Löschung, 409; Scan, Scope, Revision und die im Test angelegten Archiv- und Grant-Zeilen bleiben erhalten. Weitere Evidenztypen wurden nicht vollständig verglichen. |
| G | PARTIELL: ein geschützter und ein ungeschützter Kandidat bleiben bei konkurrierender Revision und 409-Reconciliation erhalten. Andere Commit-/Rollback-Reihenfolgen sind offen. |

Die Tests beobachten Sperren über `pg_blocking_pids`, verwenden getrennte
Sessions und begrenzte Timeouts. Bei A–C melden beide HTTP-Aufrufe Erfolg,
obwohl der zweite Commit laut SQLAlchemy-Warnung keine Scan-Zeile mehr gelöscht
hat. Die fachliche Aussage des zweiten Erfolgs ist gesondert zu prüfen; dieser
Lauf ändert keine produktive Fehlerbehandlung. Eine vollständige Gate-Freigabe
erfordert die noch fehlenden Reihenfolgen und Evidenzvergleiche.

Nachtrag REV-CONCURRENCY-01 auf `e88f358b1dde764df3c6d07aaf6a528761b07bcd`:
Die vier früher abgewählten Tests bestanden jeweils einzeln auf isoliertem
PostgreSQL 15 / Alembic 0043. Der vollständige gemeinsame Lauf ohne Ausschlüsse
ergab 36 bestanden, einen fehlgeschlagenen Test und zwei Setup-Fehler. Bereits
committete Testrevisionen verhindern den erwarteten leeren Migrations-Downgrade;
spätere Tests kollidieren zusätzlich auf der festen Tenant-ID `test-rev`.
Die Testisolation und die Konkurrenzfälle A–G sind noch nicht vollständig
abgeschlossen. Die Reconciliation-Korrektur aus `e88f358` verlangt den Status
`backend_reconciled` beim Speichern und Lesen; die historische Bewertung unten
bezieht sich auf den vorherigen Kandidaten, nicht auf diesen aktuellen Stand.

Testumgebung: frische, wegwerfbare lokale PostgreSQL-Instanzen, PostgreSQL
15.19, reguläres Alembic-Upgrade auf `0043_full_report_revisions`. Die vier
Einzelaufrufe mit `pytest -q category_tests/test_full_revision_postgres.py::<Name>`
bestanden: `test_z_full_workflow_parallel`,
`test_z_retention_revision_insert_before_delete_guard`,
`test_z_scope_conflict_has_controlled_real_http_response` und
`test_z_real_http_delete_waits_for_revision_commit` (jeweils 1 Test). Der
uneingeschränkte gemeinsame Aufruf `pytest -q
category_tests/test_full_revision_postgres.py
category_tests/test_full_revision_integrity.py --tb=short` ergab 36 bestanden,
1 fehlgeschlagen, 2 Setup-Fehler, 0 übersprungen. Der fehlgeschlagene Test war
`test_migration_cycle_preserves_archives_and_grants`; die Setup-Fehler betrafen
`test_z_full_workflow_parallel` und
`test_z_retention_revision_insert_before_delete_guard`.

Der zusätzliche Aufruf `pytest -q
category_tests/test_full_revision_postgres.py::test_retention_waits_for_inflight_revision
category_tests/test_full_revision_postgres.py::test_retention_lock_first_blocks_revision_until_rollback
--tb=short` bestand mit 3 Tests: Revision-Commit und -Rollback vor dem Guard
sowie Guard-Sperre vor Revisions-Insert und anschließendem Rollback. Diese
Tests ersetzen keinen tatsächlich committeten Lösch- oder Reconciliation-Lauf.

| Konkurrenzfall | Nachweis in diesem Lauf |
| --- | --- |
| A: zwei Scan-Löschungen | NOT RUN |
| B: Reconciliation und Löschung | NOT RUN |
| C: zwei überlappende Reconciliations | NOT RUN |
| D: Revision und Reconciliation | NOT RUN |
| E: Löschung gewinnt vor Revision | NOT RUN; für eine gültige Revision ist ein bestätigter und damit geschützter Scope erforderlich. Ein zulässiger vollständiger Ablauf ist gesondert nachzuweisen. |
| F: Revision gewinnt vor Löschung | PARTIELL: echter HTTP-409 nach Revisions-Commit und Erhalt von Scan und Revision; kein vollständiger Vergleich sämtlicher Evidenz. |
| G: gemischte Reconciliation-Kandidaten | NOT RUN unter Konkurrenz |

Der Retention-Guard sperrt Scan-Zeilen sortiert mit `FOR UPDATE`, bevor er die
Revisionen und weitere Evidenz prüft. `commit_scan_deletions` übersetzt nur den
bekannten Scope-Fremdschlüsselkonflikt in einen 409. Diese Codeprüfung ersetzt
keinen vollständigen Nachweis aller Commit-Reihenfolgen und Deadlock-Fälle.
Keine produktive Logik wurde in REV-CONCURRENCY-01 geändert.

Nachtrag REV-INTEGRATION-02: Der zuvor dokumentierte Reconciliation-Mangel
wurde im aktuellen Arbeitsstand für Speichern und Abruf abgesichert. Auf
isoliertem PostgreSQL 15 über Alembic 0043 bestanden 35 Tests (vier abgewählt),
einschließlich 95-Finding-Persistierung, abweichender Bereichssummen, fehlendem/
unbekanntem Status und Manipulation mit neu berechnetem Hash. 49 fokussierte
Legacy-/v6-/Free-/Validation-/Monitoring-Tests bestanden auf isoliertem SQLite.
Der Bericht unten beschreibt unverändert den zuvor geprüften Kandidaten
`eb9e058`; die getrennte Lösch-Parallelitätsmatrix bleibt offen.

Entscheidung: **BLOCKED**. Kein Deployment, keine DEV-/PROD-Verbindung und kein
Merge. Kandidat `eb9e0581992ee31b82d5c1b83f612757278efe95`, Staging
`8c91473dbbdad9bace5594795a250c0cd03e8a54`.

## Branch-Bestand

Remote-Abfrage: Category `f68c03c92119489dd66afd5ffca6232970c1163d`,
Persistenz `e59036ac2505966f9b48cc34a95009a5f45ea58b`. Builder
`2a3b3752f5590164e538ffd5a522049fb4e9f8f2`, Retention `eb9e0581992ee31b82d5c1b83f612757278efe95`.
Persistenz ist Vorfahr des Builders, Builder Vorfahr des Retention-Kandidaten.
Category ist kein Vorfahr. PR #222 ist offen und Draft; seine beiden Code-/Test-
Dateien sind im Kandidaten vorhanden, die Mapping-Datei ist bytegleich. Die
beiden Audit-Dokumente des PR sind nicht im Kandidaten; ihr Informationswert
muss beim Review berücksichtigt werden. Ein Merge von PR #222 würde redundante
Änderungen und divergierende Evidence enthalten; nicht ungeprüft mergen.

Der Diff gegen Staging umfasst 28 Dateien: additive Migration, Persistenz,
Revisionsbuilder, v6-Revisionsvertrag, Mapping, Retention-/Lifecycle-Guards,
Tests und Evidence. Legacy-Reportpfade wurden nicht auf Revisionen umgestellt;
es wurde kein öffentlicher Revisionserzeugungs-Endpunkt gefunden.

## Prüfstand und offene Risiken

* Auf isoliertem PostgreSQL 15 über Alembic bis 0043: 35 fokussierte Revision-/
  Retention-/Integritätstests bestanden, vier separat verwaltete Tests abgewählt.
* Auf isoliertem SQLite: 60 Tests für Revisionsbuilder, v6, Free, Validation,
  Monitoring, Retention-HTTP, Scans und Admin sowie 12 separate Legacy-Executive-
  Tests bestanden. SQLite-Ergebnisse belegen keine PostgreSQL-Sperrsemantik.
* **Parallelitätsmatrix nicht abgeschlossen:** tatsächliche konkurrierende
  Lösch-Commits und Reconciliation-Rennen wurden in diesem Lauf nicht ausgeführt.
  Die älteren Teiltests ersetzen diesen Nachweis nicht.
* Historischer Stand `eb9e058` (durch `e88f358` korrigiert):
  `full_report_render_service.py` kennzeichnet unversöhnte Beträge als
  `backend_unreconciled`; `full_revision_workflow.py` lehnt diesen Status nicht
  explizit ab. Ein Test und eine Entscheidung zum fail-closed Revisionsvertrag
  sind vor Freigabe erforderlich.
* Der vom Aufrufer gelieferte Katalog-Hash ist nicht unabhängig mit dem
  verwendeten Katalog verbunden. Historische Finding-Provenienz, feldweise
  Vollständigkeit, Retention und UI-/PDF-Vertrag bleiben separate Gates.

Die Nutzerangabe über einen bereits separat erfolgreichen Restore und die
Migration 0042 → 0043 auf einer echten DEV-Datenkopie wird als externer Bericht
berücksichtigt. Sie wurde in diesem Lauf weder selbst ausgeführt noch anhand
konkreter Artefakte unabhängig verifiziert; sie ist kein erneuter Testnachweis.

## Tatsächlich ausgeführte Kommandos

* Auf einem frisch gestarteten isolierten PostgreSQL-15-Container mit
  `revision_test`: `alembic upgrade head`; anschließend
  `pytest -q category_tests/test_full_revision_postgres.py category_tests/test_full_revision_integrity.py -k 'not test_z_full_workflow_parallel and not test_z_retention_revision_insert_before_delete_guard and not test_z_scope_conflict_has_controlled_real_http_response and not test_z_real_http_delete_waits_for_revision_commit'`.
* Auf temporärem SQLite: `pytest -q tests/test_revision_executive_builder.py tests/test_full_report_render_service.py tests/test_free_health_report.py tests/test_validation_scope_v1.py tests/test_monitoring_report_mr1_mr5.py tests/test_retention_http.py tests/test_scans.py tests/test_admin.py`.
* Auf separatem temporärem SQLite: `pytest -q tests/test_executive_report.py`.

Erst nach Abschluss der fehlenden Tests, Review der offenen Inkonsistenz und
Abgleich des gemeldeten Restore-Nachweises mit dem konkreten Ziel kann ein
kontrolliertes DEV-Integrationsreview empfohlen werden. Keine Kundenfreigabe.
