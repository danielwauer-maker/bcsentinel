# REV-INTEGRATION-01 – Integrationsprüfung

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
* `full_report_render_service.py` kennzeichnet unversöhnte Beträge als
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
