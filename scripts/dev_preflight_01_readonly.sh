#!/usr/bin/env bash
# Explicit operator execution only. No connection string or environment dump.
set -euo pipefail
if [[ ${DEV_PREFLIGHT_TARGET_CONFIRMED:-} != 'confirmed-dev-only' ]]; then
  printf '%s\n' 'Refusing: independently confirm the DEV target first.' >&2
  exit 2
fi
if [[ -z ${PGDATABASE:-} || -z ${PGHOST:-} || -z ${PGUSER:-} ]]; then
  printf '%s\n' 'Set PGHOST, PGDATABASE and PGUSER for the verified DEV target.' >&2
  exit 2
fi
command -v psql >/dev/null
printf 'preflight_utc=%s\n' "$(date -u +%FT%TZ)"
if [[ -n ${DEV_BACKEND_CONTAINER:-} ]]; then
  docker inspect --format 'backend_name={{.Name}} image_id={{.Image}} status={{.State.Status}}' "$DEV_BACKEND_CONTAINER"
else
  printf '%s\n' 'backend_container=NOT_SUPPLIED'
fi
printf '%s\n' 'connection=operator-supplied-libpq-settings; verify backend-to-database binding independently'
# -X prevents user psqlrc commands; no echo, no password in argv. PGOPTIONS is
# fixed, not inherited, to avoid accidental startup commands. gexec emits SELECTs only.
PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=15000' \
  psql -X -w -v ON_ERROR_STOP=1 <<'SQL'
BEGIN READ ONLY;
SELECT 'database_type=PostgreSQL', current_setting('server_version') AS postgres_version,
       current_database() AS database_name, inet_server_addr() AS server_address,
       inet_server_port() AS server_port, current_setting('transaction_read_only') AS read_only;
SELECT CASE WHEN to_regclass('public.alembic_version') IS NULL THEN 'SELECT ''alembic=NOT_PRESENT''' ELSE 'SELECT version_num AS alembic_version FROM public.alembic_version' END \gexec
SELECT t AS table_name, to_regclass(format('public.%I', t)) IS NOT NULL AS present
FROM unnest(ARRAY['scans','assessment_scope_snapshots','full_report_revisions','report_archives','report_access_grants','validation_scope_bindings','scan_execution_evidence','scan_expectation_snapshots','scan_record_identity_evidence']) AS t;
SELECT format('SELECT %L AS table_name, count(*) AS row_count FROM public.%I', t, t)
FROM unnest(ARRAY['scans','assessment_scope_snapshots','full_report_revisions','report_archives','report_access_grants','validation_scope_bindings','scan_execution_evidence','scan_expectation_snapshots','scan_record_identity_evidence']) AS t
WHERE to_regclass(format('public.%I', t)) IS NOT NULL \gexec
SELECT CASE WHEN to_regclass('public.report_archives') IS NULL THEN 'SELECT ''archives=NOT_PRESENT''' ELSE 'SELECT variant, count(*) FROM public.report_archives GROUP BY variant ORDER BY variant' END \gexec
SELECT conrelid::regclass AS referencing_table, conname, confrelid::regclass AS referenced_table, confdeltype
FROM pg_constraint WHERE contype='f' AND confrelid IN (to_regclass('public.scans'), to_regclass('public.assessment_scope_snapshots'), to_regclass('public.tenants')) ORDER BY 1,2;
SELECT c.relname AS table_name, t.tgname, t.tgenabled FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
WHERE NOT t.tgisinternal AND c.relname IN ('scans','assessment_scope_snapshots','full_report_revisions','report_archives') ORDER BY 1,2;
COMMIT;
SQL
