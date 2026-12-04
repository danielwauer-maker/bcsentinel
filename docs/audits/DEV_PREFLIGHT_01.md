# DEV-PREFLIGHT-01 – Bestandsaufnahme und Restore-Vorbereitung

Status: **NO-GO**. Diese Anleitung wurde nicht auf DEV ausgeführt. Es wurden
keine Zugangsdaten, Backups oder Restore-Artefakte erzeugt.

## Verifizierter Integrationsstand

Stand der Remote-Abfrage: `origin/staging` `8c91473`, `fix/full-category-01`
`f68c03c`, `feature/full-revision-01b-builder` `2a3b375`,
`feature/full-revision-retention-02` `eb9e058`. Staging ist Vorfahr von
Category und Builder; Builder ist Vorfahr von Retention. Category ist **kein**
Vorfahr von Builder: Der Mapping-Baustein wurde gezielt übernommen, nicht der
gesamte Category-Branch. Vor Integration erneut Remote-Heads, Diffs, offene PRs,
Abhängigkeiten und Status prüfen. Keine Branches ungeprüft zusammenführen.

Migration 0043, Workflow und Retention-Schutz sind im Retention-Branch enthalten,
nicht in diesem dokumentierten Staging-Stand. Ein künftiger Integrationskandidat
muss alle drei zusammen und deren finale Commit-SHAs durch Review und Tests
nachweisen. Bestehende parallele Lösch-/Reconciliation-Gates, historische
Provenienz, Katalogbindung, Retention und Renderer bleiben offen.

## Lesendes Preflight – nur nach unabhängiger DEV-Zielbestätigung

Ein Operator bestätigt Host, Umgebung und Datenbank unabhängig anhand der
Deployment-Inventare und liest mit einem eigens berechtigten Read-only-Account.
`PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` und Authentisierung über
`PGPASSFILE`/Secret-Manager lokal setzen; niemals URLs/Passwörter in Shell-History,
Argumenten oder Logs ausgeben. Kein PROD-Ziel verwenden.

```bash
export DEV_PREFLIGHT_TARGET_CONFIRMED=confirmed-dev-only
export DEV_BACKEND_CONTAINER='<verifizierter-dev-backend-container>'
bash scripts/dev_preflight_01_readonly.sh
```

Das Skript setzt eine Read-only-Transaktion, gibt nur aggregierte Zähler,
Schema-Metadaten, PostgreSQL- und Alembic-Version sowie gewählte Container-ID/
Image-Identität aus; es gibt keine Umgebungsvariablen oder Reportinhalte aus.
Der Operator muss anhand des verifizierten Images/Release-Inventars die laufende
Anwendungsversion separat feststellen. Die ausgegebene Datenbankadresse und die
über Libpq gewählte Verbindung sind **kein** Beweis, dass der Backend-Container
dieselbe Datenbank verwendet; diese Bindung muss ein berechtigter Operator über
die sichere Konfiguration unabhängig und ohne Secret-Ausgabe bestätigen.
Containername, DB-Name und Netzwerkadresse sind betriebliche Metadaten und nur
in geeigneter interner Evidence abzulegen. Fehlende Tabellen bedeuten nicht null;
der Operator muss die ausgelassenen Tabellen anhand des Alembic-Stands markieren.

## Backup und Restore – nur nach gesonderter Freigabe

Erst nach expliziter Bestätigung von Quelle **und** isoliertem Restore-Ziel sowie
Freigabe der folgenden Schreibaktionen. Vorher vorhandene Backup-Metadaten,
Zeitpunkt, Aufbewahrung, Zugriffsschutz und verfügbaren Speicher prüfen. Für ein
neues, verschlüsseltes, nur für den Operator zugängliches Verzeichnis einen noch
nicht existierenden Artefaktnamen auswählen; niemals ein bestehendes Backup
überschreiben. Beispiel: `BACKUP_FILE` auf einen geprüften absoluten neuen Pfad
setzen und `umask 077` verwenden. Libpq-Variablen müssen weiterhin die
bestätigte DEV-Quelle bezeichnen:

```bash
umask 077
test ! -e "$BACKUP_FILE"
set -o noclobber
pg_dump --format=custom --no-owner --no-acl "$PGDATABASE" > "$BACKUP_FILE"
set +o noclobber
pg_restore --list "$BACKUP_FILE" >/dev/null
sha256sum "$BACKUP_FILE"
```

`pg_dump` verwendet einen konsistenten PostgreSQL-Snapshot; ein fehlgeschlagener
Dump ist kein gültiges Backup. Hash, Dateigröße, Server-/Clientversion,
Quellidentität und Zeitpunkt intern dokumentieren. `pg_restore --list` belegt
keinen erfolgreichen Restore. Eventuell zusätzlich Rollen/Globals nach separat
freigegebenem, geheimnissicherem Verfahren sichern.

Ein Operator richtet anschließend eine **neue, leere, isolierte** PostgreSQL-
Testdatenbank ein, die keine DEV-/PROD-Verbindung oder produktive Zugriffsrechte
besitzt. Vor jedem Schreibbefehl Zielidentität getrennt bestätigen; keine
`--clean`- oder Drop-Option verwenden. Die Zielverbindung über dedizierte Libpq-
Umgebungsvariablen in einer separaten Shell setzen. Danach:

```bash
pg_restore --exit-on-error --no-owner --no-acl --dbname="$PGDATABASE" "$BACKUP_FILE"
```

Den Restore vollständig auf Fehler prüfen. Auf Quelle und Restore jeweils im
read-only Preflight Alembic-Stand, relevante Tabellenzahlen, FK-/Triggerstatus
und Archiv-/Grant-Varianten vergleichen; Schreibaktivität zwischen Snapshot und
Quellzählung kann Abweichungen erzeugen und muss kontrolliert erklärt werden.
Zudem Restore-Artefakt/Hash, getrennte Zielidentität und ausgewählte, nicht
personenbezogene Integritätsprüfungen dokumentieren. Quelle und Restore dürfen
nicht verwechselt werden; niemals einen Restore auf die Quelldatenbank ausführen.

Vor einer Migration 0043 ist eine separat genehmigte Rückfallstrategie mit
getesteter Wiederherstellung und Umgang mit seit dem Backup entstandenen Daten
erforderlich. Der Downgrade verweigert bei vorhandenen Revisionen; ein Code-
Rollback allein stellt weder Revisionen noch Datenbankzustand wieder her.

## Offene Gates

NO-GO bis tatsächliche DEV-Identität, laufender Image-/Schema-/Branch-Stand,
Backup und isolierter Restore samt Integritätsnachweis, alle relevanten
Parallelitätstests, Freigaben und ausführbare Rückfallstrategie belegt sind.
DEV-Migrationsfreigabe wäre weder eine Kunden- noch Produktionsfreigabe.
