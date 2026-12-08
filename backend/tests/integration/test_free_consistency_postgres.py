"""Run only against a fresh local disposable database named revision_test."""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from app.models import Tenant, Scan, ScanIssueRecord

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / 'tools/audits/free_consistency_01_dev_evidence.py'

def test_postgres_cli_readonly_gate():
    raw = os.environ.get('REVISION_DISPOSABLE_DATABASE_URL', '')
    url = make_url(raw)
    if url.host not in {'localhost', '127.0.0.1'} or url.database != 'revision_test':
        raise RuntimeError('A local disposable revision_test database is required')
    engine = create_engine(url)
    with engine.begin() as conn:
        assert conn.scalar(text('SHOW server_version_num'))[:2] == '15'
        assert conn.scalar(text('SELECT version_num FROM alembic_version')) == '0043_full_report_revisions'
        conn.execute(text("CREATE ROLE audit_test LOGIN PASSWORD 'test-only-password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS"))
        conn.execute(text('REVOKE CREATE ON SCHEMA public FROM PUBLIC'))
        conn.execute(text('REVOKE TEMP ON DATABASE revision_test FROM PUBLIC'))
        conn.execute(text('REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC'))
        conn.execute(text('GRANT USAGE ON SCHEMA public TO audit_test'))
        conn.execute(text('GRANT SELECT ON alembic_version,scans,tenants,scan_issues,scan_expectation_snapshots,scan_execution_evidence,assessment_scope_snapshots,assessment_scope_modules TO audit_test'))
    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        session.add(Tenant(tenant_id='audit-test', environment_name='test', app_version='test', created_at_utc=now, bc_company_id='company'))
        session.flush()
        session.add(Scan(scan_id='audit-test-scan', tenant_id='audit-test', scan_type='deep', generated_at_utc=now, data_score=48, checks_count=1, issues_count=1, summary_headline='test', summary_rating='test', bc_company_id='company'))
        session.flush()
        session.add(ScanIssueRecord(scan_id='audit-test-scan', code='TEST', category='PURCHASE', title='test', severity='high', affected_count=1, premium_only=False))
        session.flush()
        session.execute(text("INSERT INTO scan_expectation_snapshots(scan_id,tenant_id,company_id,payload_json,payload_sha256,created_at_utc) VALUES ('audit-test-scan','audit-test','company','{}',repeat('0',64),:now)"), {'now':now})
        session.commit()
    # Test-only RLS policy is evaluated by PostgreSQL in the actual CLI
    # connection. A successful lookup proves both user and transaction mode.
    with engine.begin() as conn:
        conn.execute(text('ALTER TABLE scans ENABLE ROW LEVEL SECURITY'))
        conn.execute(text("CREATE POLICY audit_observation ON scans FOR SELECT TO audit_test USING (current_user = 'audit_test' AND current_setting('transaction_read_only') = 'on')"))
    restricted_url = url.set(username='audit_test', password='test-only-password')
    restricted = create_engine(restricted_url, connect_args={'options':'-c default_transaction_read_only=on -c statement_timeout=5000'})
    unrestricted_transaction = create_engine(restricted_url)
    with unrestricted_transaction.connect() as conn:
        assert conn.scalar(text('SHOW transaction_read_only')) == 'off'
        assert conn.scalar(text('SELECT count(*) FROM scans')) == 0
    unrestricted_transaction.dispose()
    with restricted.connect() as conn:
        assert conn.scalar(text('SHOW transaction_read_only')) == 'on'
        assert conn.scalar(text('SHOW statement_timeout')) == '5s'
        assert conn.scalar(text('SELECT count(*) FROM scans')) == 1
        assert conn.execute(text("SELECT rolsuper,rolcreatedb,rolcreaterole,rolbypassrls FROM pg_roles WHERE rolname=current_user")).one() == (False,False,False,False)
        assert conn.scalar(text("SELECT count(*) FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user)")) == 0
        assert not conn.scalar(text("SELECT has_schema_privilege(current_user,'public','CREATE')"))
        assert not conn.scalar(text("SELECT has_database_privilege(current_user,current_database(),'TEMP')"))
        assert conn.scalar(text("SELECT count(*) FROM information_schema.role_usage_grants WHERE grantee=current_user AND object_type='SEQUENCE'")) == 0
        assert conn.scalar(text("SELECT count(*) FROM pg_roles WHERE rolname LIKE 'pg_%' AND pg_has_role(current_user, oid, 'MEMBER')")) == 0
        assert conn.scalar(text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m') AND (has_table_privilege(current_user,c.oid,'INSERT') OR has_table_privilege(current_user,c.oid,'UPDATE') OR has_table_privilege(current_user,c.oid,'DELETE'))")) == 0
        assert conn.scalar(text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind='S' AND (has_sequence_privilege(current_user,c.oid,'USAGE') OR has_sequence_privilege(current_user,c.oid,'UPDATE'))")) == 0
    for sql in ('INSERT INTO scans DEFAULT VALUES', 'UPDATE scans SET data_score=0', 'DELETE FROM scans', 'CREATE TABLE denied(id int)'):
        with restricted.connect() as conn, pytest.raises(DBAPIError):
            conn.execute(text(sql))
    def cli(tenant='audit-test', company='company'):
        env = dict(os.environ, AUDIT_DATABASE_URL=restricted_url.render_as_string(hide_password=False))
        return subprocess.run([sys.executable, str(SCRIPT), '--scan-id','audit-test-scan','--tenant-id',tenant,'--company-id',company], env=env, capture_output=True, text=True, timeout=15)
    tables = ('scans', 'tenants', 'scan_issues', 'scan_expectation_snapshots', 'scan_execution_evidence', 'assessment_scope_snapshots', 'assessment_scope_modules')
    def snapshot(conn):
        return {table: conn.execute(text('SELECT * FROM ' + table + ' ORDER BY 1')).all() for table in tables}
    with engine.connect() as conn:
        before = snapshot(conn)
    result = cli()
    assert result.returncode == 0
    env = dict(os.environ, AUDIT_DATABASE_URL=restricted_url.render_as_string(hide_password=False))
    preflight = subprocess.run([sys.executable, str(SCRIPT.with_name('free_consistency_01_preflight.py')), '--database','revision_test', '--scan-id','audit-test-scan','--tenant-id','audit-test','--company-id','company'], env=env, capture_output=True, text=True, timeout=15)
    assert preflight.returncode == 0, preflight.stderr
    bad_preflight = subprocess.run([sys.executable, str(SCRIPT.with_name('free_consistency_01_preflight.py')), '--database','revision_test', '--scan-id','audit-test-scan','--tenant-id','audit-test','--company-id','wrong'], env=env, capture_output=True, text=True, timeout=15)
    assert bad_preflight.returncode == 1 and not bad_preflight.stdout
    data = json.loads(result.stdout)
    assert data['finding_count'] == 1 and data['checks']['expected']['status'] == 'FAIL'
    assert data['checks']['observed']['status'] == 'UNKNOWN' and data['scope']['status'] == 'UNKNOWN'
    assert cli(tenant='wrong').returncode == 1 and cli(company='wrong').returncode == 1
    with engine.connect() as conn:
        assert before == snapshot(conn)
    with engine.begin() as conn:
        conn.execute(text('REVOKE SELECT ON scan_issues FROM audit_test'))
    denied = cli()
    assert denied.returncode == 1 and not denied.stdout
    restricted.dispose()
    engine.dispose()
