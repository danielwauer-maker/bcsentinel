# REV-RETENTION-02 – DEV-Migrations-Gate

Entscheidung: **NO-GO**. Dies ist keine Deploymentfreigabe. Die Prüfung verwendete
ausschließlich isolierte Testdatenbanken, keine DEV-/PROD-Verbindung.

## Prüfergebnisse

* HTTP: Ein Test mit tatsächlichem FastAPI-Testclient, echten Tenant-Tokens,
  Admin-Basic-Auth und CSRF bestand auf isoliertem SQLite. Er prüft eigene
  ungeschützte Löschung, geschützte Löschung und Reconciliation mit 409 und
  `REPORT_REVISION_RETENTION_PROTECTED` samt `request_id`, fremden und fehlenden
  Tenant-Zugang sowie nicht autorisierten und autorisierten Admin-Zugang.
* PostgreSQL 15: Alembic von leer bis Head 0043 und 30 bestehende fokussierte
  Persistenz-/Retention-Tests bestanden. Diese beinhalten Trigger, befüllten
  Downgrade-Schutz und einen Archiv-/Grant-Vergleich in isolierten Testdaten.
  Ein weiterer Zwei-Session-Test mit eingefügter Revision vor der Scan-
  Vorabprüfung bestand; er belegt keine vollständige HTTP-Race-Matrix.
* 23 HTTP-/Scan-/Admin-Tests bestanden auf isoliertem SQLite. Die dortige
  Schemaerstellung ist kein Ersatz für PostgreSQL-Migrationsprüfungen.

## Vor einer DEV-Migration

1. **NO-GO**, bis exakt Zielsystem, Umgebung, DB-Identität, aktuelle Revision,
   freigegebener Code- und Migrations-Head sowie verantwortlicher Operator
   unabhängig festgestellt und dokumentiert sind.
2. **NO-GO**, bis vorhandene Scans, bestätigte Scope-Snapshots, Full-/Validation-/
   Monitoring-Archive und Grants inventarisiert und ihre Bindungen/Hashes
   nachvollziehbar sind. Keine Daten oder Secrets in diese Evidenzdatei kopieren.
3. **NO-GO**, bis alle geforderten konkurrierenden Reihenfolgen A–D mit echten
   separaten PostgreSQL-Transaktionen und regulären HTTP-Antworten nachgewiesen
   sind, einschließlich Löschung zuerst und Reconciliation. Der aktuelle
   Zwei-Session-Test prüft nur einen eingegrenzten Revisions-zuerst-Fall.
4. **NO-GO**, bis ein zielbezogenes Backup vorliegt und ein Restore in eine
   isolierte Umgebung mit Integritäts- und Funktionsprüfung erfolgreich geübt
   wurde. Der aktuelle Lauf enthält keinen Backup- oder Restore-Nachweis.
5. **NO-GO**, bis Upgrade und Trigger/FK-Status auf migrationsbasierten
   repräsentativen Testdaten, bestehende Archiv-/Grant-Unverändertheit,
   geschützter Downgrade und konkreter Wiederherstellungsplan überprüft sind.
   Migration 0043 verweigert Downgrade bei nichtleeren Revisionen; ein Code-
   Rollback ersetzt keine Wiederherstellung dieser Evidenz.
6. **NO-GO**, bis Scan-, Tenant-, Scope- und Reconciliation-Löschfolgen,
   Incident-/Rollback-Verantwortung und Freigabe für den konkreten DEV-Lauf
   dokumentiert sind. Keine Revision automatisch löschen oder Trigger umgehen.

Rechtmäßige vollständige Kundenlöschung, Fristen, privilegierter Löschprozess,
Auditierung, Backup-Löschung und Retention-Freigabe bleiben getrennte
Produktions-Gates. Katalog-/Scan-Provenienz sowie UI/PDF sind ebenfalls offen.
