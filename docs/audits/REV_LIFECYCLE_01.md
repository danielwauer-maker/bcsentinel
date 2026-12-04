# REV-LIFECYCLE-01: Scan-/Scope-Lebenszyklus

Status: teilweise implementiert, Parallelitäts-Gate **FAIL/offen**, DEV-Gate
**NO-GO**. Kein DEV-/PROD-Zugriff und keine Freigabe zur Kundenlöschung.

| Scanbestand | Schutz im Löschpfad | Prüfstand |
|---|---|---|
| Ohne Scope/geschützte Evidenz | bestehende Scan-Löschung und Finding-Entfernung | ungeschützter Fall im PostgreSQL-Routertest bestanden |
| Unbestätigter Scope | 409 `SCAN_SCOPE_RETENTION_PROTECTED`; keine implizite Entfernung | PostgreSQL-Vorabprüfung bestanden |
| Bestätigter Scope | 409 `SCAN_SCOPE_RETENTION_PROTECTED`; keine implizite Entfernung | PostgreSQL-/HTTP-Regression aus vorigen Ständen; jetziger Vorabprüfungstest bestanden |
| Full-Revision | 409 `REPORT_REVISION_RETENTION_PROTECTED` | PostgreSQL-Vorabprüfungen und gemischte Reconciliation bestanden |
| Archiv, Grant, Scan-Expectation, Execution-/Record-Identity-Evidence, Exception-Snapshot oder Validation-Scope-Binding | 409 `SCAN_EVIDENCE_RETENTION_PROTECTED` | Legacy-Archiv und Guard auf PostgreSQL geprüft; jede einzelne Evidenzart noch nicht separat getestet |

Scan-Löschung und Reconciliation prüfen sämtliche Kandidaten vor der ersten
Mutation. Der Tenant-Löschpfad verwendet dieselbe Prüfung. Bestehende
Autorisierungsabhängigkeiten bleiben unverändert. Ohne genehmigte Lifecycle-
Regel werden auch automatische Scopes nicht entfernt. Keine neue Cascade,
Triggerumgehung oder Kundenlöschung wurde eingeführt.

Im migrierten PostgreSQL-Schema referenzieren `scan_issues`,
`assessment_scope_snapshots`, `validation_scope_bindings` und
`full_report_revisions` den Scan ohne `ON DELETE CASCADE`; Archiv, Grants,
Exception-Snapshots und die drei Scan-Evidenztabellen besitzen vorhandene
Cascades. `assessment_scope_modules`, `validation_scope_bindings` und
`full_report_revisions` referenzieren den Scope ohne Cascade. Diese Liste wurde
aus `pg_constraint` auf der isolierten Testdatenbank ermittelt; weitere
anwendungsseitige Referenzen ohne Fremdschlüssel benötigen gesonderten Audit.

Getestet: 35 fokussierte PostgreSQL-15-Tests auf Schema bis 0043, vier bewusst
abgewählt; 31 isolierte SQLite-Tests für Retention-HTTP, Scans, Admin und Free.
Vorhandene Tests beobachten einige Sperrreihenfolgen, führen aber nicht alle hier
geforderten vollständigen parallelen HTTP-Lösch- und Reconciliation-Commits aus.
Insbesondere A–D samt Archiv-/Grant-Invarianten und die vollständige Full-/
Validation-/Monitoring-Regression sind nicht vollständig nachgewiesen.

Vor DEV-Migration bleiben die fehlende Parallelitätsmatrix und der zielbezogene
Backup-/Restore-Nachweis offen. Gesetzliche Retention, privilegierte vollständige
Kundenlöschung, Auditierung und Backup-Löschung benötigen eigene Freigaben.
