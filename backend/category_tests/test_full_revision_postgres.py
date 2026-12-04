"""Run only against an explicitly supplied disposable PostgreSQL database."""
import os
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.engine import make_url

from app.models import Scan, Tenant
from app.assessment_scope_models import AssessmentScopeSnapshot
from app.report_archive_models import FullReportRevision


@pytest.fixture
def db():
    url = os.environ.get("REVISION_DISPOSABLE_DATABASE_URL", "")
    if not url.startswith("postgresql+"):
        pytest.skip("explicit disposable PostgreSQL URL required")
    target = make_url(url)
    if target.host not in {"127.0.0.1", "localhost"} or target.database != "revision_test":
        raise RuntimeError("Refusing non-local or non-disposable database")
    engine = create_engine(url)
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    yield session
    session.close()
    transaction.rollback()
    connection.close()
    engine.dispose()


@pytest.fixture
def data(db):
    now = datetime.now(timezone.utc)
    company = "11111111-2222-3333-4444-555555555555"
    tenant = Tenant(tenant_id="test-rev", environment_name="test", app_version="test", created_at_utc=now, bc_company_id=company)
    db.add(tenant)
    db.flush()
    scan = Scan(scan_id="test-scan", tenant_id=tenant.tenant_id, scan_type="deep", generated_at_utc=now, data_score=56, checks_count=1, issues_count=0, summary_headline="test", summary_rating="test", bc_company_id=company)
    db.add(scan)
    db.flush()
    scope = AssessmentScopeSnapshot(scan_id=scan.scan_id, tenant_id=tenant.tenant_id, version=1, state="confirmed", source="test", score_type="confirmed", score_value=56, supported_modules_count=1, included_modules_count=1, unknown_modules_count=0, unsupported_extensions_json="[]", created_at_utc=now, confirmed_at_utc=now)
    db.add(scope)
    db.flush()
    return dict(revision_id=str(uuid4()), tenant_id=tenant.tenant_id, company_id=company, scan_id=scan.scan_id, scope_snapshot_id=scope.id, scope_version=1, calculation_version="test", catalog_version="test", catalog_sha256="a"*64, contract_version="test", payload_json="{}", payload_sha256="b"*64, created_at_utc=now, created_by="test", idempotency_key="key", request_fingerprint="c"*64)


def insert(db, values):
    db.add(FullReportRevision(**values))
    db.flush()


def test_valid_insert_and_duplicate_guards(db, data):
    insert(db, data)
    for changed in ({"idempotency_key": "other"}, {"revision_id": str(uuid4())}):
        with pytest.raises(DBAPIError), db.begin_nested():
            insert(db, {**data, **changed})


@pytest.mark.parametrize("change", [
    {"tenant_id": "wrong"}, {"company_id": "wrong"}, {"scan_id": "wrong"},
    {"scope_snapshot_id": -1}, {"scope_version": 2},
])
def test_wrong_binding_rejected(db, data, change):
    with pytest.raises(DBAPIError), db.begin_nested():
        insert(db, {**data, **change})


def test_unconfirmed_scope_rejected(db, data):
    db.execute(text("UPDATE assessment_scope_snapshots SET state='auto' WHERE id=:id"), {"id": data["scope_snapshot_id"]})
    with pytest.raises(DBAPIError), db.begin_nested():
        insert(db, data)


@pytest.mark.parametrize("sql", [
    "UPDATE full_report_revisions SET payload_json='x'",
    "DELETE FROM full_report_revisions",
    "DELETE FROM scans WHERE scan_id='test-scan'",
    "DELETE FROM tenants WHERE tenant_id='test-rev'",
    "DELETE FROM assessment_scope_snapshots WHERE id=:scope",
])
def test_immutable_and_retention_guards(db, data, sql):
    insert(db, data)
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(text(sql), {"scope": data["scope_snapshot_id"]})
