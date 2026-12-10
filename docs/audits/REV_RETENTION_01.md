# REV-RETENTION-01: Schutz vorhandener Revisionen

Die Scan-Löschung und der Scan-Abgleich in `backend/app/routers/scans.py` sowie
die administrative Tenant-Löschung in `backend/app/routers/admin.py` prüfen vor
jeder Löschmutation auf referenzierende Full-Revisionen. Der Abgleich prüft alle
zu entfernenden Scans vor der ersten Änderung. Bei geschützter Evidenz wird
`409 REPORT_REVISION_RETENTION_PROTECTED` zurückgegeben. Bestehende
Authentifizierungs- und Admin-Abhängigkeiten bleiben vor der Prüfung wirksam.

Die Prüfung sperrt die zu löschenden Elternzeilen in PostgreSQL mit `FOR UPDATE`,
damit FK-Prüfungen einer konkurrierenden Revisionserstellung nicht unbeobachtet
zwischen Vorabprüfung und Löschung laufen. Die bestehenden Foreign Keys und der
unveränderliche Revisionstrigger bleiben als letzte Schutzschicht erhalten.

Eine öffentliche Scope-Löschroute wurde nicht gefunden. Für zukünftige explizite
Scope-Löschpfade existiert `protect_scope_deletion`; sie muss dort vor jeder
Mutation aufgerufen werden. Der FK verhindert derzeit die direkte Löschung eines
referenzierten Scopes. Die Schutzfunktionen sind keine Authentifizierung.

Auf einer isolierten, bis 0043 migrierten PostgreSQL-15-Instanz bestanden 30
fokussierte Persistenz-/Retention-Tests; geschützt wurden insbesondere Scan,
Reconciliation, Tenant und Scope geprüft. 22 bestehende Scan-/Admin-Tests
bestanden separat auf isoliertem SQLite. Die direkten Routertests ersetzen
keinen vollständigen HTTP-/Admin-Authentifizierungs- oder Parallelitätstest.

Es gibt keinen privilegierten Löschpfad, keine automatischen Cascades und keine
festgelegte Frist. Vor Produktivfreigabe sind Rechtsgrundlage und Aufbewahrungs-
fristen, vollständig autorisierte und protokollierte Kundenlöschung, Umgang mit
Backups, Zugriff während der Aufbewahrung und sicherer Betriebsprozess gesondert
zu entscheiden und zu testen. Eine DEV-Migration erfordert darüber hinaus die
Freigabe und Prüfung aller Migrations-/Rollback-Gates; dieser Test ist keine
Deployment- oder Produktionsfreigabe.
