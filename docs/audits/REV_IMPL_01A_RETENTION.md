# REV-IMPL-01A: Retention und offener Prüfstand

Revisionen besitzen keine automatischen Lösch-Cascades. Ihre Fremdschlüssel
verweigern das Löschen referenzierter Scans, Tenants und Scope-Snapshots. Davon
betroffen sind insbesondere `backend/app/routers/scans.py` (Scan-Löschung und
Abgleich) und `backend/app/routers/admin.py` (Tenant-Löschung). Ein legaler,
ausdrücklich autorisierter Löschprozess und die Aufbewahrungsregeln müssen vor
Produktionsfreigabe gesondert entschieden und implementiert werden. Diese
Änderung führt keinen privilegierten Löschpfad ein.

Der interne Service ist nicht autorisiert und darf nicht als Kunden-API verwendet
werden. Der Aufrufer muss Authentifizierung, Rollen und Berechtigungen prüfen und
Transaktionen committen beziehungsweise zurückrollen. PostgreSQL-15-Tests für
Konkurrenz, gefüllten Downgrade und Archiv-Erhalt bestanden isoliert. Die
Persistenzschicht ist bereit für Integrationsreview; dies ist keine Runtime-
oder Produktionsfreigabe.
