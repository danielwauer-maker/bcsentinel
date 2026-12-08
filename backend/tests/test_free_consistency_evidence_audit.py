import importlib.util
from pathlib import Path
import pytest
from sqlalchemy import create_engine, text

PATH = Path(__file__).resolve().parents[2] / 'tools/audits/free_consistency_01_dev_evidence.py'
spec = importlib.util.spec_from_file_location('free_consistency_audit', PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

@pytest.fixture
def db(tmp_path):
    engine = create_engine('sqlite:///' + str(tmp_path / 'audit.sqlite'))
    with engine.begin() as conn:
        for table, columns in module.REQUIRED.items():
            conn.execute(text('CREATE TABLE ' + table + ' (' + ','.join('"' + c + '" TEXT' for c in sorted(columns)) + ')'))
        conn.execute(text("INSERT INTO tenants (tenant_id,bc_company_id) VALUES ('tenant','company')"))
        conn.execute(text("INSERT INTO scans (scan_id,tenant_id,bc_company_id,data_score,purchasing_score,checks_count,issues_count,estimated_loss_eur,lcy_code) VALUES ('scan','tenant','company','48','56','2','1','42','EUR')"))
        conn.execute(text("INSERT INTO scan_issues (scan_id,severity,category) VALUES ('scan','high','PURCHASE')"))
        conn.execute(text("INSERT INTO scan_expectation_snapshots (scan_id,tenant_id,company_id,payload_json) VALUES ('scan','tenant','company',:p)"), {'p': '{"checks":[{"enabled":true},{"enabled":true}]}'})
    yield engine
    engine.dispose()

def test_aggregation(db):
    with db.connect() as conn:
        result = module.audit(conn, 'scan', 'tenant', 'company')
    assert result['finding_count'] == 1
    assert result['checks']['expected']['enabled'] == 2
    assert result['finding_groups'][0]['category'] == 'PURCHASE'

def test_missing_observed_is_unknown(db):
    with db.connect() as conn:
        assert module.audit(conn, 'scan', 'tenant', 'company')['checks']['observed']['status'] == 'UNKNOWN'

@pytest.mark.parametrize('tenant,company', [('wrong', 'company'), ('tenant', 'wrong')])
def test_rejects_wrong_binding(db, tenant, company):
    with db.connect() as conn, pytest.raises(module.AuditError, match='binding'):
        module.audit(conn, 'scan', tenant, company)

def test_rejects_missing_schema(db):
    with db.begin() as conn:
        conn.execute(text('DROP TABLE scan_issues'))
    with db.connect() as conn, pytest.raises(module.AuditError, match='schema'):
        module.audit(conn, 'scan', 'tenant', 'company')

def test_audit_does_not_change_rows(db):
    with db.connect() as conn:
        before = conn.execute(text('SELECT * FROM scans')).all()
        module.audit(conn, 'scan', 'tenant', 'company')
        assert conn.execute(text('SELECT * FROM scans')).all() == before
