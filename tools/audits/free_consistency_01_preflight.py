#!/usr/bin/env python3
"""Fail-closed PostgreSQL audit preflight; does not establish host identity."""
import argparse
import os
import sys
from sqlalchemy import create_engine, inspect, text
from free_consistency_01_dev_evidence import REQUIRED

def main():
    p = argparse.ArgumentParser()
    for name in ('database', 'scan-id', 'tenant-id', 'company-id'):
        p.add_argument('--' + name, required=True)
    a = p.parse_args()
    url = os.environ.get('AUDIT_DATABASE_URL', '')
    if not url.startswith(('postgresql://', 'postgresql+psycopg://')):
        p.error('AUDIT_DATABASE_URL must use PostgreSQL')
    engine = None
    try:
        engine = create_engine(url, connect_args={'options': '-c default_transaction_read_only=on -c statement_timeout=5000'}, hide_parameters=True)
        with engine.connect() as c:
            def require(condition, reason):
                if not condition: raise ValueError(reason)
            require(c.scalar(text('SELECT current_database()')) == a.database, 'database mismatch')
            require(int(c.scalar(text('SHOW server_version_num'))) // 10000 == 15, 'PostgreSQL 15 required')
            require(c.scalar(text('SHOW transaction_read_only')) == 'on', 'transaction is writable')
            require(c.scalar(text('SHOW statement_timeout')) == '5s', 'statement timeout mismatch')
            flags = c.execute(text('SELECT rolsuper,rolcreatedb,rolcreaterole,rolbypassrls FROM pg_roles WHERE rolname=current_user')).one()
            require(not any(flags), 'privileged role')
            require(c.scalar(text("SELECT count(*) FROM pg_roles WHERE oid <> (SELECT oid FROM pg_roles WHERE rolname=current_user) AND pg_has_role(current_user,oid,'MEMBER')")) == 0, 'role membership not permitted')
            require(not c.scalar(text("SELECT has_database_privilege(current_user,current_database(),'CREATE') OR has_database_privilege(current_user,current_database(),'TEMP')")), 'database CREATE or TEMP privilege')
            require(c.scalar(text("SELECT count(*) FROM pg_namespace WHERE nspname NOT LIKE 'pg_%' AND nspname <> 'information_schema' AND has_schema_privilege(current_user,oid,'CREATE')")) == 0, 'schema CREATE privilege')
            require(c.scalar(text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m') AND (has_table_privilege(current_user,c.oid,'INSERT') OR has_table_privilege(current_user,c.oid,'UPDATE') OR has_table_privilege(current_user,c.oid,'DELETE') OR has_table_privilege(current_user,c.oid,'TRUNCATE') OR has_table_privilege(current_user,c.oid,'TRIGGER'))")) == 0, 'table write privilege')
            require(c.scalar(text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind='S' AND (has_sequence_privilege(current_user,c.oid,'USAGE') OR has_sequence_privilege(current_user,c.oid,'UPDATE'))")) == 0, 'sequence write privilege')
            require(c.scalar(text("SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND has_function_privilege(current_user,p.oid,'EXECUTE')")) == 0, 'public-schema function execution privilege')
            inspector = inspect(c)
            for table, columns in {**REQUIRED, 'alembic_version': {'version_num'}}.items():
                require(inspector.has_table(table), 'missing table ' + table)
                require(columns <= {x['name'] for x in inspector.get_columns(table)}, 'missing columns in ' + table)
            require(c.scalar(text('SELECT version_num FROM alembic_version')) == '0043_full_report_revisions', 'Alembic version mismatch')
            count = c.scalar(text('SELECT count(*) FROM scans s JOIN tenants t ON t.tenant_id=s.tenant_id WHERE s.scan_id=:scan AND s.tenant_id=:tenant AND s.bc_company_id=:company AND t.bc_company_id=:company'), {'scan':a.scan_id,'tenant':a.tenant_id,'company':a.company_id})
            require(count == 1, 'scan binding mismatch')
            print('PASS database, PostgreSQL version, restricted role, schema and scan binding; current_user=' + c.scalar(text('SELECT current_user')))
        return 0
    except Exception as exc:
        print('Preflight failed: ' + (str(exc) if isinstance(exc, ValueError) else 'connection, schema or permission error'), file=sys.stderr)
        return 1
    finally:
        if engine is not None: engine.dispose()

if __name__ == '__main__':
    sys.exit(main())
