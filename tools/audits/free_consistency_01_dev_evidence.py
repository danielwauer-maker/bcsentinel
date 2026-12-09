#!/usr/bin/env python3
"""Read-only aggregate audit. Set AUDIT_DATABASE_URL to a read-only PostgreSQL role."""
import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from sqlalchemy import create_engine, inspect, text

REQUIRED = {
    'scans': {'scan_id', 'tenant_id', 'bc_company_id', 'data_score', 'purchasing_score', 'checks_count', 'issues_count', 'estimated_loss_eur', 'lcy_code'},
    'tenants': {'tenant_id', 'bc_company_id'},
    'scan_issues': {'scan_id', 'severity', 'category'},
    'scan_expectation_snapshots': {'scan_id', 'tenant_id', 'company_id', 'payload_json', 'payload_sha256'},
    'scan_execution_evidence': {'scan_id', 'tenant_id', 'company_id', 'payload_json', 'payload_sha256'},
    'assessment_scope_snapshots': {'id', 'scan_id', 'tenant_id', 'version', 'state'},
    'assessment_scope_modules': {'snapshot_id', 'module_code', 'detection_status', 'decision', 'included_in_score', 'module_score'},
}
MODULE_SCORES = ('system_score', 'finance_score', 'sales_score', 'purchasing_score', 'inventory_score', 'crm_score', 'manufacturing_score', 'service_score', 'jobs_score', 'hr_score')
REQUIRED['scans'].update(MODULE_SCORES)

class AuditError(Exception):
    pass

def audit(conn, scan_id, tenant_id, company_id):
    inspector = inspect(conn)
    for table, expected in REQUIRED.items():
        if not inspector.has_table(table):
            raise AuditError('Incompatible schema: missing table ' + table)
        missing = expected - {c['name'] for c in inspector.get_columns(table)}
        if missing:
            raise AuditError('Incompatible schema: missing columns in ' + table)
    args = {'scan': scan_id, 'tenant': tenant_id, 'company': company_id}
    columns = ', '.join('s.' + name for name in MODULE_SCORES)
    rows = conn.execute(text('SELECT s.data_score, s.checks_count, s.issues_count, s.estimated_loss_eur, s.lcy_code, ' + columns + ' FROM scans s JOIN tenants t ON t.tenant_id=s.tenant_id WHERE s.scan_id=:scan AND s.tenant_id=:tenant AND s.bc_company_id=:company AND t.bc_company_id=:company'), args).mappings().all()
    if len(rows) != 1:
        raise AuditError('Scan, tenant and company binding not uniquely verified')
    scan = dict(rows[0])
    issue_rows = conn.execute(text('SELECT severity, category, count(*) AS n FROM scan_issues WHERE scan_id=:scan GROUP BY severity, category ORDER BY severity, category'), args).mappings().all()
    categories = {'SYSTEM', 'FINANCE', 'CUSTOMER', 'VENDOR', 'LEDGER', 'PURCHASE', 'SALES', 'ITEM', 'INVENTORY', 'CRM', 'MANUFACTURING', 'SERVICE', 'JOB', 'HR'}
    combined = Counter()
    for row in issue_rows:
        severity = str(row['severity'] or '').lower()
        category = str(row['category'] or '').upper()
        combined[(severity if severity in {'critical', 'high', 'medium', 'low'} else 'UNKNOWN', category if category in categories else 'UNKNOWN')] += row['n']
    findings = [{'severity': s, 'category': c, 'count': n} for (s, c), n in sorted(combined.items())]
    scopes = conn.execute(text('SELECT s.version, s.state, m.module_code, m.detection_status, m.decision, m.included_in_score, m.module_score FROM assessment_scope_snapshots s JOIN assessment_scope_modules m ON m.snapshot_id=s.id WHERE s.scan_id=:scan AND s.tenant_id=:tenant ORDER BY s.version,m.module_code'), args).mappings().all()
    counts = {}
    for label, table in [('expected', 'scan_expectation_snapshots'), ('observed', 'scan_execution_evidence')]:
        evidence = conn.execute(text(f'SELECT payload_json, payload_sha256 FROM {table} WHERE scan_id=:scan AND tenant_id=:tenant AND company_id=:company'), args).one_or_none()
        if evidence is None or len(evidence.payload_json) > 2_000_000:
            counts[label] = {'status': 'UNKNOWN'}
            continue
        payload = evidence.payload_json
        if hashlib.sha256(payload.encode('utf-8')).hexdigest() != evidence.payload_sha256:
            counts[label] = {'status': 'FAIL', 'reason': 'Payload SHA-256 mismatch'}
            continue
        try:
            items = json.loads(payload)['checks']
            if not isinstance(items, list): raise ValueError()
            if label == 'expected':
                counts[label] = {'status': 'UNKNOWN', 'enabled': sum(x.get('enabled') is True for x in items), 'catalog_entries': len(items), 'reason': 'Payload integrity and catalog provenance not independently verified'}
            else:
                valid = {'PASS', 'FINDINGS', 'SKIPPED', 'FAILED', 'STARTED'}
                c = Counter(x.get('status') if x.get('status') in valid else 'UNKNOWN' for x in items)
                counts[label] = {'status': 'UNKNOWN', 'statuses': dict(c), 'observations': len(items), 'reason': 'Partial evidence; integrity and completeness not independently verified'}
        except (ValueError, KeyError, TypeError, AttributeError):
            counts[label] = {'status': 'UNKNOWN'}
    return {'scan': scan, 'finding_groups': findings, 'finding_count': sum(x['count'] for x in findings), 'checks': counts,
            'scope': {'status': 'UNKNOWN', 'snapshot_module_count': len(scopes), 'detection_counts': dict(Counter(x['detection_status'] if x['detection_status'] in {'active', 'unknown', 'not_detected'} else 'UNKNOWN' for x in scopes)), 'decision_counts': dict(Counter(x['decision'] if x['decision'] in {'include', 'exclude', 'inherit'} else 'UNKNOWN' for x in scopes))},
            'score_reproduction': {'status': 'UNKNOWN'}, 'financial_provenance': {'status': 'UNKNOWN', 'currency_evidence': 'PRESENT' if scan['lcy_code'] else 'UNKNOWN'}}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scan-id', required=True)
    parser.add_argument('--tenant-id', required=True)
    parser.add_argument('--company-id', required=True)
    args = parser.parse_args()
    url = os.environ.get('AUDIT_DATABASE_URL', '')
    if not url.startswith(('postgresql://', 'postgresql+psycopg://')):
        parser.error('AUDIT_DATABASE_URL must be a PostgreSQL connection for a read-only role')
    engine = None
    try:
        engine = create_engine(url, connect_args={'options': '-c default_transaction_read_only=on -c statement_timeout=5000'}, hide_parameters=True)
        with engine.connect() as conn:
            if conn.execute(text('SHOW transaction_read_only')).scalar_one() != 'on':
                raise AuditError('Database transaction is not read-only')
            result = audit(conn, args.scan_id, args.tenant_id, args.company_id)
        print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
    except Exception as exc:
        print(str(exc) if isinstance(exc, AuditError) else 'Audit failed; check connectivity and database permissions', file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()
    return 0

if __name__ == '__main__':
    sys.exit(main())
