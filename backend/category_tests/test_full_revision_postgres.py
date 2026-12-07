"""Run only against an explicitly supplied disposable PostgreSQL database."""
import os
import importlib.util
import subprocess
import sys
from pathlib import Path
import threading
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.engine import make_url

from app.models import Scan, Tenant
from app.assessment_scope_models import AssessmentScopeSnapshot
from app.report_archive_models import FullReportRevision, ReportArchive, ReportAccessGrant
from app.services.full_revision_persistence import create_revision, read_revision, RevisionConflict
from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_migration_backed_full_revision_95(db, data, monkeypatch):
    from app.models import ScanIssueRecord, ScanRunStatus
    from app.assessment_scope_models import AssessmentScopeModule
    from app.services.assessment_scope_service import SUPPORTED_STANDARD_MODULES
    from app.services.full_category_projection import standard_checks
    from app.services.full_revision_workflow import create_full_revision, read_full_revision
    from app.services.full_revision_integrity import canonical_payload
    from app.services.full_revision_persistence import RevisionConflict
    from app.services import full_revision_workflow as workflow
    scan = db.scalar(select(Scan).where(Scan.scan_id == data["scan_id"]))
    tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == data["tenant_id"]))
    scope = db.get(AssessmentScopeSnapshot, data["scope_snapshot_id"])
    scan.lcy_code = "EUR"
    scope.included_modules_count = len(SUPPORTED_STANDARD_MODULES)
    scope.score_value = 56
    for code, (label, _) in SUPPORTED_STANDARD_MODULES.items():
        db.add(AssessmentScopeModule(snapshot_id=scope.id, module_code=code, display_name=label,
            support_status="supported", detection_status="active", decision="include", included_in_score=1,
            confidence=1.0, detection_reason="synthetic", module_score=56))
    db.add(ScanRunStatus(run_id=scan.scan_id, tenant_id=tenant.tenant_id, company_name="Synthetic",
        environment_name="Test", status="completed", updated_at_utc=scan.generated_at_utc))
    catalog = standard_checks()
    required = {"ITEMS_MISSING_CATEGORY", "ITEMS_MISSING_INVENTORY_POSTING", "ITEMS_NEGATIVE_INVENTORY", "ITEMS_WITHOUT_UNIT_COST", "ITEMS_WITHOUT_UNIT_PRICE", "ITEMS_WITHOUT_VENDOR_NO", "VENDORS_MISSING_ADDRESS", "VENDORS_MISSING_BANK_ACCOUNT", "VENDORS_MISSING_CITY", "VENDORS_MISSING_EMAIL", "VENDORS_MISSING_PAYMENT_METHOD", "VENDORS_MISSING_PAYMENT_TERMS", "VENDORS_MISSING_PHONE", "VENDORS_MISSING_POST_CODE", "CUSTOMER_LEDGER_OVERDUE_30", "VENDOR_LEDGER_OVERDUE_30"}
    codes = sorted(required) + [code for code in sorted(catalog) if code not in required][:79]
    for index, code in enumerate(codes):
        db.add(ScanIssueRecord(scan_id=scan.scan_id, code=code, category=catalog[code][0],
            title=code, severity="medium", affected_count=1, premium_only=False,
            recommendation_preview="Review", estimated_impact_eur=3843.32 if index == 94 else 600.0))
    db.flush()
    triggers = db.execute(text("SELECT tgname FROM pg_trigger WHERE tgrelid='full_report_revisions'::regclass AND tgenabled='O' AND NOT tgisinternal")).scalars().all()
    assert {"full_revision_binding", "full_revision_immutable"} <= set(triggers)
    args = dict(tenant=tenant, scan_id=scan.scan_id, scope_id=scope.id,
        catalog_version="bc-check-catalog-1.0.2.57", catalog_sha256="a"*64,
        created_by="test", idempotency_key="workflow-95")
    original_vm_builder = workflow.build_full_render_vm_from_report
    def mismatched_vm(db_arg, tenant_arg, scan_arg, scope_arg, report_arg):
        areas = list(report_arg.business_area_impact)
        areas[0] = areas[0].model_copy(update={"estimated_impact_eur": areas[0].estimated_impact_eur + 5})
        mismatched = report_arg.model_copy(update={"business_area_impact": areas})
        result = original_vm_builder(db_arg, tenant_arg, scan_arg, scope_arg, mismatched)
        assert result["impactModel"]["reconciliationStatus"] == "backend_unreconciled"
        return result
    monkeypatch.setattr(workflow, "build_full_render_vm_from_report", mismatched_vm)
    with pytest.raises(workflow.RevisionReconciliationError):
        create_full_revision(db, **{**args, "idempotency_key": "bad-areas"})
    assert db.scalar(select(FullReportRevision.revision_id).where(
        FullReportRevision.tenant_id == tenant.tenant_id,
        FullReportRevision.idempotency_key == "bad-areas")) is None
    for bad_status in ("backend_unreconciled", "unknown", None):
        def altered_vm(*positional, **kwargs):
            vm = original_vm_builder(*positional, **kwargs)
            if bad_status is None:
                vm["impactModel"].pop("reconciliationStatus")
            else:
                vm["impactModel"]["reconciliationStatus"] = bad_status
            return vm
        monkeypatch.setattr(workflow, "build_full_render_vm_from_report", altered_vm)
        with pytest.raises(workflow.RevisionReconciliationError):
            create_full_revision(db, **{**args, "idempotency_key": "bad-status"})
        assert db.scalar(select(FullReportRevision.revision_id).where(
            FullReportRevision.tenant_id == tenant.tenant_id,
            FullReportRevision.idempotency_key == "bad-status")) is None
    monkeypatch.setattr(workflow, "build_full_render_vm_from_report", original_vm_builder)
    reference = []
    original_create = workflow.create_revision
    def capture(*positional, **kwargs):
        reference.append(canonical_payload(kwargs["payload"]))
        return original_create(*positional, **kwargs)
    monkeypatch.setattr(workflow, "create_revision", capture)
    revision_id = create_full_revision(db, **args)
    row = db.get(FullReportRevision, revision_id)
    payload = read_full_revision(db, tenant_id=tenant.tenant_id, company_id=scan.bc_company_id,
                                 scan_id=scan.scan_id, revision_id=revision_id)
    assert payload["scope_id"] == scope.id and payload["scope_version"] == scope.version
    assert payload["executive"]["issues_count"] == 95
    assert payload["executive"]["estimated_loss_eur"] == 60243.32
    assert payload["executive"]["data_health_score"] == 56
    assert payload["executive"]["potential_saving_eur"] is None
    assert payload["viewmodel"]["improvementPotentialEur"] is None
    assert payload["contract_version"] == "full-revision-envelope-v1"
    assert payload["executive"]["contract_version"] == "executive-revision-v1"
    assert payload["viewmodel"]["contractVersion"] == "full-v6-revision-v1"
    assert {f["code"] for f in payload["executive"]["all_findings"]} == set(codes)
    assert {f["code"] for f in payload["viewmodel"]["topFindings"] + payload["viewmodel"]["appendix"]} == set(codes)
    assert canonical_payload(payload) == (row.payload_json, row.payload_sha256)
    assert reference == [(row.payload_json, row.payload_sha256)]
    assert required <= {f["code"] for f in payload["executive"]["all_findings"]}
    timestamp = row.created_at_utc
    assert create_full_revision(db, **args) == revision_id
    assert len(reference) == 1
    assert row.created_at_utc == timestamp
    with pytest.raises(RevisionConflict):
        create_full_revision(db, **{**args, "catalog_sha256": "b"*64})
    nested = db.begin_nested()
    rolled_back_id = create_full_revision(db, **{**args, "idempotency_key": "rollback"})
    nested.rollback()
    assert read_full_revision(db, tenant_id=data["tenant_id"], company_id=data["company_id"],
                              scan_id=data["scan_id"], revision_id=rolled_back_id) is None
    import copy
    cases = []
    broken = copy.deepcopy(payload)
    broken["contract_version"] = "wrong"
    cases.append(canonical_payload(broken))
    broken = copy.deepcopy(payload)
    broken["scope_id"] = scope.id + 100
    cases.append(canonical_payload(broken))
    cases.extend([(row.payload_json + " ", row.payload_sha256), (row.payload_json, "0" * 64)])
    broken = copy.deepcopy(payload)
    broken["viewmodel"]["impactModel"]["reconciliationStatus"] = "backend_unreconciled"
    cases.append(canonical_payload(broken))
    for bad_text, bad_hash in cases:
        nested = db.begin_nested()
        db.execute(text("ALTER TABLE full_report_revisions DISABLE TRIGGER full_revision_immutable"))
        db.execute(text("UPDATE full_report_revisions SET payload_json=:payload, payload_sha256=:hash WHERE revision_id=:id"), {"payload": bad_text, "hash": bad_hash, "id": revision_id})
        db.expire_all()
        with pytest.raises(ValueError):
            read_full_revision(db, tenant_id=data["tenant_id"], company_id=data["company_id"], scan_id=data["scan_id"], revision_id=revision_id)
        nested.rollback()
        db.expire_all()
    triggers = db.execute(text("SELECT tgname FROM pg_trigger WHERE tgrelid='full_report_revisions'::regclass AND tgenabled='O' AND NOT tgisinternal")).scalars().all()
    assert {"full_revision_binding", "full_revision_immutable"} <= set(triggers)


@pytest.fixture
def db(request):
    url = os.environ.get("REVISION_DISPOSABLE_DATABASE_URL", "")
    if not url.startswith("postgresql+"):
        pytest.skip("explicit disposable PostgreSQL URL required")
    target = make_url(url)
    if target.host not in {"127.0.0.1", "localhost"} or target.database != "revision_test":
        raise RuntimeError("Refusing non-local or non-disposable database")
    isolated_name = None
    admin_engine = None
    if request.node.name == "test_migration_cycle_preserves_archives_and_grants":
        # The downgrade contract requires a truly empty revision table. Other
        # concurrency tests intentionally commit, so use a separate database.
        isolated_name = "revision_test_migration_" + uuid4().hex
        admin_engine = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
        with admin_engine.connect() as admin:
            admin.execute(text(f'CREATE DATABASE "{isolated_name}"'))
        isolated_url = target.set(database=isolated_name).render_as_string(hide_password=False)
        env = dict(os.environ, DATABASE_URL=isolated_url)
        try:
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                           cwd=Path(__file__).resolve().parents[1], env=env,
                           check=True, capture_output=True, text=True)
        except BaseException:
            with admin_engine.connect() as admin:
                admin.execute(text(f'DROP DATABASE "{isolated_name}"'))
            admin_engine.dispose()
            raise
        url = isolated_url
    engine = create_engine(url)
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    yield session
    session.close()
    if transaction.is_active:
        transaction.rollback()
    connection.close()
    engine.dispose()
    if isolated_name is not None:
        with admin_engine.connect() as admin:
            admin.execute(text(f'DROP DATABASE "{isolated_name}"'))
        admin_engine.dispose()


@pytest.fixture
def data(db, request):
    now = datetime.now(timezone.utc)
    company = "11111111-2222-3333-4444-555555555555"
    suffix = "-" + uuid4().hex if request.node.name.startswith(("test_retention_waits_for_inflight_revision", "test_retention_lock_first", "test_z_scope_conflict_has_controlled_real_http_response", "test_z_real_http_delete_waits_for_revision_commit", "test_parallel_requests", "test_z_full_workflow_parallel", "test_z_retention_revision_insert_before_delete_guard", "test_concurrent_unprotected_deletes", "test_mixed_reconcile", "test_reconcile_guard_first", "test_full_evidence_http", "test_mixed_guard_first")) else ""
    tenant = Tenant(tenant_id="test-rev" + suffix, environment_name="test", app_version="test", created_at_utc=now, bc_company_id=company)
    db.add(tenant)
    db.flush()
    scan = Scan(scan_id="test-scan" + suffix, tenant_id=tenant.tenant_id, scan_type="deep", generated_at_utc=now, data_score=56, checks_count=1, issues_count=0, summary_headline="test", summary_rating="test", bc_company_id=company)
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


def test_retention_preflights_and_scope_guard(db, data):
    from fastapi import HTTPException
    from app.services.revision_retention_service import protect_scan_deletion, protect_tenant_deletion, protect_scope_deletion
    for action in (lambda: protect_scan_deletion(db, data["tenant_id"], [data["scan_id"]]),
                   lambda: protect_tenant_deletion(db, data["tenant_id"])):
        with pytest.raises(HTTPException) as exc:
            action()
        assert exc.value.detail == "SCAN_SCOPE_RETENTION_PROTECTED"
    protect_scope_deletion(db, data["tenant_id"], data["scope_snapshot_id"])
    insert(db, data)
    for action in (lambda: protect_scan_deletion(db, data["tenant_id"], [data["scan_id"]]),
                   lambda: protect_tenant_deletion(db, data["tenant_id"]),
                   lambda: protect_scope_deletion(db, data["tenant_id"], data["scope_snapshot_id"])):
        with pytest.raises(HTTPException) as exc:
            action()
        assert exc.value.status_code == 409 and exc.value.detail == "REPORT_REVISION_RETENTION_PROTECTED"
    assert db.get(FullReportRevision, data["revision_id"]).payload_json == data["payload_json"]


def test_unconfirmed_scope_and_archive_are_protected(db, data):
    from fastapi import HTTPException
    from app.services.revision_retention_service import protect_scan_deletion
    scope = db.get(AssessmentScopeSnapshot, data["scope_snapshot_id"])
    scope.state, scope.confirmed_at_utc = "auto", None
    db.flush()
    with pytest.raises(HTTPException) as exc:
        protect_scan_deletion(db, data["tenant_id"], [data["scan_id"]])
    assert exc.value.detail == "SCAN_SCOPE_RETENTION_PROTECTED"
    db.add(Scan(scan_id="archived-scan", tenant_id=data["tenant_id"], scan_type="deep",
                generated_at_utc=data["created_at_utc"], data_score=56, checks_count=0,
                issues_count=0, summary_headline="test", summary_rating="test"))
    db.flush()
    db.add(ReportArchive(tenant_id=data["tenant_id"], company_id=data["company_id"],
        scan_id="archived-scan", variant="full", contract_version="test", payload_json="{}",
        sha256="a"*64, created_at_utc=data["created_at_utc"]))
    db.flush()
    with pytest.raises(HTTPException) as exc:
        protect_scan_deletion(db, data["tenant_id"], ["archived-scan"])
    assert exc.value.detail == "SCAN_EVIDENCE_RETENTION_PROTECTED"


def test_delete_and_reconcile_preflight_before_mutation(db, data, monkeypatch):
    from contextlib import nullcontext
    from fastapi import HTTPException
    from app.routers import scans
    from app.models import ScanIssueRecord
    monkeypatch.setattr(scans, "SessionLocal", lambda: nullcontext(db))
    monkeypatch.setattr(scans, "load_authenticated_tenant", lambda *args: None)
    db.add(ScanIssueRecord(scan_id=data["scan_id"], code="retention-test", title="test",
                           severity="low", affected_count=1, premium_only=False,
                           recommendation_preview="test"))
    db.add(Scan(scan_id="unprotected-reconcile", tenant_id=data["tenant_id"], scan_type="deep",
                generated_at_utc=data["created_at_utc"], data_score=56, checks_count=0,
                issues_count=0, summary_headline="test", summary_rating="test"))
    db.flush()
    insert(db, data)
    with pytest.raises(HTTPException) as exc:
        scans.delete_scan(data["tenant_id"], data["scan_id"], (data["tenant_id"], "token"))
    assert exc.value.status_code == 409 and exc.value.detail == "REPORT_REVISION_RETENTION_PROTECTED"
    with pytest.raises(HTTPException) as exc:
        scans.reconcile_scans(scans.ScanReconcilePayload(tenant_id=data["tenant_id"], scan_ids=[]), (data["tenant_id"], "token"))
    assert exc.value.status_code == 409
    assert db.scalar(select(ScanIssueRecord.id).where(ScanIssueRecord.scan_id == data["scan_id"])) is not None
    assert db.get(FullReportRevision, data["revision_id"]) is not None
    assert db.get(AssessmentScopeSnapshot, data["scope_snapshot_id"]) is not None
    assert db.scalar(select(Scan.id).where(Scan.scan_id == "unprotected-reconcile")) is not None
    with pytest.raises(HTTPException) as denied:
        scans.delete_scan(data["tenant_id"], data["scan_id"], ("wrong-tenant", "token"))
    assert denied.value.status_code == 403


def test_admin_tenant_delete_with_revision_denied(db, data, monkeypatch):
    from contextlib import nullcontext
    from fastapi import HTTPException
    from app.routers import admin
    insert(db, data)
    monkeypatch.setattr(admin, "SessionLocal", lambda: nullcontext(db))
    with pytest.raises(HTTPException) as exc:
        admin.delete_tenant(data["tenant_id"], admin_username="test-admin")
    assert exc.value.status_code == 409 and exc.value.detail == "REPORT_REVISION_RETENTION_PROTECTED"
    assert db.scalar(select(Tenant.id).where(Tenant.tenant_id == data["tenant_id"])) is not None
    assert db.get(FullReportRevision, data["revision_id"]) is not None


def test_unprotected_scan_delete_remains_available(db, data, monkeypatch):
    from contextlib import nullcontext
    from app.routers import scans
    monkeypatch.setattr(scans, "SessionLocal", lambda: nullcontext(db))
    monkeypatch.setattr(scans, "load_authenticated_tenant", lambda *args: None)
    db.add(Scan(scan_id="unprotected", tenant_id=data["tenant_id"], scan_type="deep",
                generated_at_utc=data["created_at_utc"], data_score=56, checks_count=0,
                issues_count=0, summary_headline="test", summary_rating="test"))
    db.flush()
    result = scans.delete_scan(data["tenant_id"], "unprotected", (data["tenant_id"], "token"))
    assert result.status_code == 200
    assert db.scalar(select(Scan.id).where(Scan.scan_id == "unprotected")) is None


def test_scan_delete_with_confirmed_scope_without_revision(db, data, monkeypatch):
    """The migrated schema's pre-existing scope FK currently blocks deletion."""
    from contextlib import nullcontext
    from fastapi import HTTPException
    from app.routers import scans
    monkeypatch.setattr(scans, "SessionLocal", lambda: nullcontext(db))
    monkeypatch.setattr(scans, "load_authenticated_tenant", lambda *args: None)
    with pytest.raises(HTTPException) as exc:
        scans.delete_scan(data["tenant_id"], data["scan_id"], (data["tenant_id"], "token"))
    assert exc.value.status_code == 409
    assert exc.value.detail == "SCAN_SCOPE_RETENTION_PROTECTED"


@pytest.mark.parametrize("operations", [("delete", "delete"), ("reconcile", "delete"), ("delete", "reconcile"), ("reconcile", "reconcile")])
def test_concurrent_unprotected_deletes(db, data, monkeypatch, operations):
    import time
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security.token_hash import hash_api_token
    from app.services import revision_retention_service as retention
    tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == data["tenant_id"]))
    token = "race-" + uuid4().hex
    tenant.api_token = token
    tenant.api_token_hash = hash_api_token(token)
    scan_id = "unprotected-" + uuid4().hex
    db.add(Scan(scan_id=scan_id, tenant_id=data["tenant_id"], scan_type="deep",
        generated_at_utc=data["created_at_utc"], data_score=56, checks_count=0,
        issues_count=0, summary_headline="test", summary_rating="test", bc_company_id=data["company_id"]))
    db.flush()
    db.connection().get_transaction().commit()
    locked, release = threading.Event(), threading.Event()
    first_pid = []
    original = retention.protect_scan_deletion
    def held_guard(session, tenant_id, scan_ids):
        session.execute(text("SET LOCAL statement_timeout = '10s'"))
        session.execute(text("SET LOCAL lock_timeout = '8s'"))
        result = original(session, tenant_id, scan_ids)
        if not locked.is_set():
            first_pid.append(session.scalar(text("SELECT pg_backend_pid()")))
            locked.set()
            assert release.wait(7)
        return result
    monkeypatch.setattr(retention, "protect_scan_deletion", held_guard)
    engine = create_engine(os.environ["REVISION_DISPOSABLE_DATABASE_URL"])
    def invoke(client, operation):
        headers = {"X-Tenant-Id": data["tenant_id"], "X-Api-Token": token}
        if operation == "reconcile":
            return client.post('/scan/reconcile', json={"tenant_id": data["tenant_id"], "scan_ids": [data["scan_id"]]}, headers=headers)
        return client.delete(f'/scan/{data["tenant_id"]}/{scan_id}', headers=headers)
    try:
        with TestClient(app, headers={"X-Forwarded-Proto": "https"}) as client:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(invoke, client, operations[0])
                assert locked.wait(5)
                second = pool.submit(invoke, client, operations[1])
                try:
                    deadline = time.monotonic() + 5
                    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
                        while time.monotonic() < deadline:
                            observer.execute(text("SELECT pg_stat_clear_snapshot()"))
                            if observer.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND :pid = ANY(pg_blocking_pids(pid))"), {"pid": first_pid[0]}):
                                break
                        else:
                            raise AssertionError("second delete did not wait for the first")
                finally:
                    release.set()
                responses = [first.result(timeout=12), second.result(timeout=12)]
        assert [response.status_code for response in responses] == [200, 200]
        for index, (response, operation) in enumerate(zip(responses, operations)):
            if operation == "delete":
                assert response.json()["status"] == ("deleted" if index == 0 else "not_found")
            else:
                assert response.json()["deleted_scan_ids"] == ([scan_id] if index == 0 else [])
        with Session(engine) as session:
            assert session.scalar(select(Scan.id).where(Scan.scan_id == scan_id)) is None
            assert session.scalar(select(Scan.id).where(Scan.scan_id == data["scan_id"])) is not None
    finally:
        release.set()
        engine.dispose()


def test_full_evidence_http_delete_preserves_all_relations(db, data):
    import json
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security.token_hash import hash_api_token
    from app.models import ScanIssueRecord, ScanExpectationSnapshot, ScanExecutionEvidence, ScanRecordIdentityEvidence, ScanRunStatus
    from app.exception_snapshot_models import ScanExceptionSnapshot, ScanExceptionSnapshotCapture
    from app.assessment_scope_models import AssessmentScopeModule, ValidationScopeBinding
    from app.services.source_record_evidence_contract import SourceRecordEvidenceV1, canonical_record_evidence
    from app.services.verified_record_evidence_reader import read_verified_record_membership

    tenant_id, scan_id, company, now = (data[k] for k in ("tenant_id", "scan_id", "company_id", "created_at_utc"))
    token = "race-" + uuid4().hex
    tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == tenant_id))
    tenant.api_token, tenant.api_token_hash = token, hash_api_token(token)
    db.scalar(select(Scan).where(Scan.scan_id == scan_id)).lcy_code = "EUR"
    expectation = json.dumps({"schema_version": "bc-scan-expectation-v2", "scan_id": scan_id,
        "tenant_id": tenant_id, "company_id": company, "environment": "test", "currency": "EUR",
        "exception_scope": [], "checks": [{"code": "CUSTOMERS_DUPLICATE_VAT", "enabled": True, "module": "CUSTOMER"}]})
    execution = json.dumps({"schema_version": "bc-check-execution-partial-v1", "checks": [
        {"code": "CUSTOMERS_DUPLICATE_VAT", "status": "FINDINGS", "finding_count": 1, "observed_at_utc": now.isoformat()}]})
    record_payload, record_hash = canonical_record_evidence(SourceRecordEvidenceV1.model_validate({
        "schema_version": "bc-record-evidence-v1", "tenant_id": tenant_id, "scan_id": scan_id,
        "company_id": company, "check_code": "CUSTOMERS_DUPLICATE_VAT", "observed_at_utc": now.isoformat(),
        "completed": True, "affected_records_count": 2,
        "records": [{"table_id": 18, "record_system_id": str(uuid4())} for _ in range(2)]}))
    validation_id = "validation-" + uuid4().hex
    baseline_id = "baseline-" + uuid4().hex
    for related_id in (validation_id, baseline_id):
        db.add(Scan(scan_id=related_id, tenant_id=tenant_id, scan_type="deep", generated_at_utc=now,
            data_score=56, checks_count=0, issues_count=0, summary_headline="test", summary_rating="test", bc_company_id=company))
    db.flush()
    other_scope = AssessmentScopeSnapshot(scan_id=baseline_id, tenant_id=tenant_id, version=1,
        state="confirmed", source="test", score_type="confirmed", score_value=56,
        supported_modules_count=1, included_modules_count=1, unknown_modules_count=0,
        unsupported_extensions_json="[]", created_at_utc=now, confirmed_at_utc=now)
    db.add(other_scope)
    db.flush()
    db.add_all([
        AssessmentScopeModule(snapshot_id=data["scope_snapshot_id"], module_code="finance", display_name="Finance",
            support_status="supported", detection_status="active", decision="include", included_in_score=1,
            confidence=1.0, detection_reason="synthetic", module_score=56),
        ValidationScopeBinding(tenant_id=tenant_id, baseline_scan_id=scan_id, validation_scan_id=validation_id,
            scope_snapshot_id=data["scope_snapshot_id"], scope_version=1, bound_at_utc=now),
        ValidationScopeBinding(tenant_id=tenant_id, baseline_scan_id=baseline_id, validation_scan_id=scan_id,
            scope_snapshot_id=other_scope.id, scope_version=1, bound_at_utc=now),
        ScanIssueRecord(scan_id=scan_id, code="CUSTOMERS_DUPLICATE_VAT", category="CUSTOMER",
            title="synthetic", severity="medium", affected_count=2, premium_only=False,
            recommendation_preview="review", estimated_impact_eur=42),
        ScanExpectationSnapshot(scan_id=scan_id, tenant_id=tenant_id, company_id=company,
            payload_json=expectation, payload_sha256=sha256(expectation.encode()).hexdigest(), created_at_utc=now),
        ScanExecutionEvidence(scan_id=scan_id, tenant_id=tenant_id, company_id=company,
            schema_version="bc-check-execution-partial-v1", payload_json=execution, payload_sha256=sha256(execution.encode()).hexdigest(),
            sync_sha256=sha256(b"sync").hexdigest(), created_at_utc=now),
        ScanRunStatus(run_id=scan_id, tenant_id=tenant_id, status="completed", created_at_utc=now,
            updated_at_utc=now, started_at_utc=now, result_persisted_at_utc=now, completed_at_utc=now),
        ScanExceptionSnapshotCapture(scan_id=scan_id, tenant_id=tenant_id, company_id=company,
            exception_count=1, captured_at_utc=now),
        ScanExceptionSnapshot(scan_id=scan_id, tenant_id=tenant_id, company_id=company,
            source_exception_entry_no=1, table_id=18, issue_code="CUSTOMERS_DUPLICATE_VAT",
            reason="synthetic", captured_at_utc=now),
        ReportArchive(tenant_id=tenant_id, company_id=company, scan_id=scan_id, variant="full",
            contract_version="test", payload_json="{}", sha256=sha256(b"{}").hexdigest(), created_at_utc=now),
        ReportAccessGrant(token_hash=sha256(uuid4().bytes).hexdigest(), tenant_id=tenant_id,
            company_id=company, scan_id=scan_id, variant="full", created_at_utc=now, expires_at_utc=now),
    ])
    db.flush()
    db.add(ScanRecordIdentityEvidence(scan_id=scan_id, tenant_id=tenant_id, company_id=company,
        check_code="CUSTOMERS_DUPLICATE_VAT", schema_version="bc-record-evidence-v1",
        payload_json=record_payload, payload_sha256=record_hash, created_at_utc=now))
    data["payload_sha256"] = sha256(data["payload_json"].encode()).hexdigest()
    insert(db, data)
    db.flush()
    assert read_verified_record_membership(db, tenant_id, scan_id) is not None
    tables = ("scans", "scan_run_statuses", "assessment_scope_snapshots", "full_report_revisions", "report_archives",
        "report_access_grants", "scan_expectation_snapshots", "scan_execution_evidence",
        "scan_record_identity_evidence", "scan_exception_snapshots", "scan_exception_snapshot_captures",
        "validation_scope_bindings")
    def snapshot(session):
        result = {table: session.execute(text(f"SELECT * FROM {table} WHERE tenant_id=:tenant ORDER BY 1"), {"tenant": tenant_id}).all() for table in tables}
        result["scan_issues"] = session.execute(text("SELECT * FROM scan_issues WHERE scan_id=:scan ORDER BY id"), {"scan": scan_id}).all()
        result["assessment_scope_modules"] = session.execute(text("SELECT m.* FROM assessment_scope_modules m JOIN assessment_scope_snapshots s ON s.id=m.snapshot_id WHERE s.tenant_id=:tenant ORDER BY m.id"), {"tenant": tenant_id}).all()
        return result
    before = snapshot(db)
    assert all(before.values())
    assert len(before["validation_scope_bindings"]) == 2
    db.connection().get_transaction().commit()
    with TestClient(app, headers={"X-Forwarded-Proto": "https"}) as client:
        response = client.delete(f"/scan/{tenant_id}/{scan_id}", headers={"X-Tenant-Id": tenant_id, "X-Api-Token": token})
    assert (response.status_code, response.json()["detail"]) == (409, "REPORT_REVISION_RETENTION_PROTECTED")
    engine = create_engine(os.environ["REVISION_DISPOSABLE_DATABASE_URL"])
    try:
        with Session(engine) as session:
            assert snapshot(session) == before
            assert read_verified_record_membership(session, tenant_id, scan_id) is not None
            row = session.get(FullReportRevision, data["revision_id"])
            assert row.payload_sha256 == sha256(row.payload_json.encode()).hexdigest() == data["payload_sha256"]
    finally:
        engine.dispose()


@pytest.mark.parametrize("writer_finish", ["commit", "rollback"])
def test_mixed_guard_first_with_concurrent_revision(db, data, monkeypatch, writer_finish):
    import time
    from fastapi.testclient import TestClient
    from app.models import ScanIssueRecord
    from app.assessment_scope_models import AssessmentScopeModule
    from app.main import app
    from app.security.token_hash import hash_api_token
    from app.services import revision_retention_service as retention

    tenant_id, scan_id, company, now = (data[k] for k in ("tenant_id", "scan_id", "company_id", "created_at_utc"))
    token = "race-" + uuid4().hex
    tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == tenant_id))
    tenant.api_token, tenant.api_token_hash = token, hash_api_token(token)
    candidate_ids = ["candidate-" + uuid4().hex for _ in range(2)]
    for candidate in candidate_ids:
        db.add(Scan(scan_id=candidate, tenant_id=tenant_id, scan_type="deep", generated_at_utc=now,
            data_score=56, checks_count=0, issues_count=0, summary_headline="test", summary_rating="test", bc_company_id=company))
    db.add_all([
        ScanIssueRecord(scan_id=scan_id, code="protected-evidence", category="ITEM", title="synthetic",
            severity="medium", affected_count=1, premium_only=False, recommendation_preview="review", estimated_impact_eur=42),
        AssessmentScopeModule(snapshot_id=data["scope_snapshot_id"], module_code="finance", display_name="Finance",
            support_status="supported", detection_status="active", decision="include", included_in_score=1,
            confidence=1.0, detection_reason="synthetic", module_score=56),
        ReportArchive(tenant_id=tenant_id, company_id=company, scan_id=scan_id, variant="full", contract_version="test",
            payload_json="{}", sha256=sha256(b"{}").hexdigest(), created_at_utc=now),
        ReportAccessGrant(token_hash=sha256(uuid4().bytes).hexdigest(), tenant_id=tenant_id, company_id=company,
            scan_id=scan_id, variant="full", created_at_utc=now, expires_at_utc=now),
    ])
    data["payload_sha256"] = sha256(data["payload_json"].encode()).hexdigest()
    insert(db, data)
    db.flush()
    def snapshot(session):
        result = {table: session.execute(text(f"SELECT * FROM {table} WHERE tenant_id=:tenant ORDER BY 1"), {"tenant": tenant_id}).all()
                  for table in ("scans", "assessment_scope_snapshots", "full_report_revisions", "report_archives", "report_access_grants")}
        result["scan_issues"] = session.execute(text("SELECT * FROM scan_issues WHERE scan_id=:scan ORDER BY id"), {"scan": scan_id}).all()
        result["assessment_scope_modules"] = session.execute(text("SELECT m.* FROM assessment_scope_modules m JOIN assessment_scope_snapshots s ON s.id=m.snapshot_id WHERE s.tenant_id=:tenant ORDER BY m.id"), {"tenant": tenant_id}).all()
        return result
    before = snapshot(db)
    db.connection().get_transaction().commit()
    waiting, release = threading.Event(), threading.Event()
    first_pid = []
    original_guard = retention.protect_scan_deletion
    def instrumented_guard(session, guard_tenant, scan_ids):
        session.execute(text("SET LOCAL statement_timeout = '10s'"))
        session.execute(text("SET LOCAL lock_timeout = '8s'"))
        original_scalars = session.scalars
        def instrumented_scalars(statement, *args, **kwargs):
            result = original_scalars(statement, *args, **kwargs)
            if not waiting.is_set() and "FOR UPDATE" in str(statement):
                first_pid.append(session.scalar(text("SELECT pg_backend_pid()")))
                waiting.set()
                assert release.wait(7)
            return result
        session.scalars = instrumented_scalars
        try:
            return original_guard(session, guard_tenant, scan_ids)
        finally:
            session.scalars = original_scalars
    monkeypatch.setattr(retention, "protect_scan_deletion", instrumented_guard)
    engine = create_engine(os.environ["REVISION_DISPOSABLE_DATABASE_URL"], pool_size=4)
    new_revision = {**data, "revision_id": str(uuid4()), "idempotency_key": "second-key"}
    def reconcile(client):
        return client.post("/scan/reconcile", json={"tenant_id": tenant_id, "scan_ids": []},
            headers={"X-Tenant-Id": tenant_id, "X-Api-Token": token})
    def writer():
        with Session(engine) as session:
            session.execute(text("SET LOCAL statement_timeout = '10s'"))
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            insert(session, new_revision)
            if writer_finish == "commit":
                session.commit()
            else:
                session.rollback()
    try:
        with TestClient(app, headers={"X-Forwarded-Proto": "https"}) as client:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(reconcile, client)
                assert waiting.wait(5)
                second = pool.submit(writer)
                try:
                    deadline = time.monotonic() + 5
                    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
                        while time.monotonic() < deadline:
                            observer.execute(text("SELECT pg_stat_clear_snapshot()"))
                            if observer.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND :pid = ANY(pg_blocking_pids(pid))"), {"pid": first_pid[0]}):
                                break
                        else:
                            raise AssertionError("revision insert did not wait for reconciliation's guard lock")
                finally:
                    release.set()
                response = first.result(timeout=12)
                second.result(timeout=12)
        assert (response.status_code, response.json()["detail"]) == (409, "REPORT_REVISION_RETENTION_PROTECTED")
        with Session(engine) as session:
            after = snapshot(session)
            assert after["scans"] == before["scans"]
            assert after["assessment_scope_snapshots"] == before["assessment_scope_snapshots"]
            for table in ("report_archives", "report_access_grants", "scan_issues", "assessment_scope_modules"):
                assert before[table] and after[table] == before[table]
            assert set(candidate_ids + [scan_id]) == set(session.scalars(select(Scan.scan_id).where(Scan.tenant_id == tenant_id)))
            row = session.get(FullReportRevision, data["revision_id"])
            assert (row.payload_json, row.payload_sha256) == (data["payload_json"], data["payload_sha256"])
            assert (session.get(FullReportRevision, new_revision["revision_id"]) is not None) == (writer_finish == "commit")
            assert len(after["full_report_revisions"]) == 1 + (writer_finish == "commit")
            assert all(original in after["full_report_revisions"] for original in before["full_report_revisions"])
            assert session.scalar(text("SELECT count(*) FROM full_report_revisions r LEFT JOIN scans s ON s.scan_id=r.scan_id WHERE s.scan_id IS NULL")) == 0
            assert session.scalar(text("SELECT count(*) FROM pg_trigger WHERE tgrelid='full_report_revisions'::regclass AND tgname IN ('full_revision_binding','full_revision_immutable') AND tgenabled='O'")) == 2
    finally:
        release.set()
        engine.dispose()


def test_mixed_reconcile_competition_preserves_all_candidates(db, data, monkeypatch):
    import time
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security.token_hash import hash_api_token
    from app.services import revision_retention_service as retention
    token = "race-" + uuid4().hex
    tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == data["tenant_id"]))
    tenant.api_token, tenant.api_token_hash = token, hash_api_token(token)
    candidate_ids = ["candidate-" + uuid4().hex for _ in range(2)]
    for candidate in candidate_ids:
        db.add(Scan(scan_id=candidate, tenant_id=data["tenant_id"], scan_type="deep",
            generated_at_utc=data["created_at_utc"], data_score=56, checks_count=0,
            issues_count=0, summary_headline="test", summary_rating="test", bc_company_id=data["company_id"]))
    insert(db, data)
    db.flush()
    db.connection().get_transaction().commit()
    locked, release = threading.Event(), threading.Event()
    first_pid = []
    original = retention.protect_scan_deletion
    def held_guard(session, tenant_id, scan_ids):
        session.execute(text("SET LOCAL statement_timeout = '10s'"))
        session.execute(text("SET LOCAL lock_timeout = '8s'"))
        if not locked.is_set():
            session.scalars(select(Scan).where(Scan.tenant_id == tenant_id, Scan.scan_id.in_(sorted(scan_ids))).order_by(Scan.scan_id).with_for_update()).all()
            first_pid.append(session.scalar(text("SELECT pg_backend_pid()")))
            locked.set()
            assert release.wait(7)
        return original(session, tenant_id, scan_ids)
    monkeypatch.setattr(retention, "protect_scan_deletion", held_guard)
    engine = create_engine(os.environ["REVISION_DISPOSABLE_DATABASE_URL"])
    def reconcile(client):
        return client.post("/scan/reconcile", json={"tenant_id": data["tenant_id"], "scan_ids": []},
            headers={"X-Tenant-Id": data["tenant_id"], "X-Api-Token": token})
    try:
        with TestClient(app, headers={"X-Forwarded-Proto": "https"}) as client:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(reconcile, client)
                assert locked.wait(5)
                second = pool.submit(reconcile, client)
                try:
                    deadline = time.monotonic() + 5
                    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
                        while time.monotonic() < deadline:
                            observer.execute(text("SELECT pg_stat_clear_snapshot()"))
                            if observer.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND :pid = ANY(pg_blocking_pids(pid))"), {"pid": first_pid[0]}):
                                break
                        else:
                            raise AssertionError("second reconciliation did not wait")
                finally:
                    release.set()
                responses = [first.result(timeout=12), second.result(timeout=12)]
        assert [(r.status_code, r.json()["detail"]) for r in responses] == [(409, "REPORT_REVISION_RETENTION_PROTECTED")] * 2
        with Session(engine) as session:
            assert set(session.scalars(select(Scan.scan_id).where(Scan.tenant_id == data["tenant_id"]))) == set(candidate_ids + [data["scan_id"]])
            row = session.get(FullReportRevision, data["revision_id"])
            assert (row.payload_json, row.payload_sha256) == (data["payload_json"], data["payload_sha256"])
            assert session.get(AssessmentScopeSnapshot, data["scope_snapshot_id"]) is not None
    finally:
        release.set()
        engine.dispose()


def test_reconcile_guard_first_then_revision_commit(db, data, monkeypatch):
    import time
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security.token_hash import hash_api_token
    from app.services import revision_retention_service as retention
    token = "race-" + uuid4().hex
    tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == data["tenant_id"]))
    tenant.api_token, tenant.api_token_hash = token, hash_api_token(token)
    db.flush()
    db.connection().get_transaction().commit()
    locked, release = threading.Event(), threading.Event()
    first_pid = []
    original = retention.protect_scan_deletion
    def held_guard(session, tenant_id, scan_ids):
        session.execute(text("SET LOCAL statement_timeout = '10s'"))
        session.execute(text("SET LOCAL lock_timeout = '8s'"))
        session.scalars(select(Scan).where(Scan.tenant_id == tenant_id, Scan.scan_id.in_(sorted(scan_ids))).order_by(Scan.scan_id).with_for_update()).all()
        first_pid.append(session.scalar(text("SELECT pg_backend_pid()")))
        locked.set()
        assert release.wait(7)
        return original(session, tenant_id, scan_ids)
    monkeypatch.setattr(retention, "protect_scan_deletion", held_guard)
    engine = create_engine(os.environ["REVISION_DISPOSABLE_DATABASE_URL"], pool_size=4)
    def reconcile(client):
        return client.post("/scan/reconcile", json={"tenant_id": data["tenant_id"], "scan_ids": []},
            headers={"X-Tenant-Id": data["tenant_id"], "X-Api-Token": token})
    def writer():
        with Session(engine) as session:
            session.execute(text("SET LOCAL statement_timeout = '10s'"))
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            insert(session, data)
            session.commit()
    try:
        with TestClient(app, headers={"X-Forwarded-Proto": "https"}) as client:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(reconcile, client)
                assert locked.wait(5)
                second = pool.submit(writer)
                try:
                    deadline = time.monotonic() + 5
                    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
                        while time.monotonic() < deadline:
                            observer.execute(text("SELECT pg_stat_clear_snapshot()"))
                            if observer.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND :pid = ANY(pg_blocking_pids(pid))"), {"pid": first_pid[0]}):
                                break
                        else:
                            raise AssertionError("revision insert did not wait for reconciliation")
                finally:
                    release.set()
                response = first.result(timeout=12)
                second.result(timeout=12)
        assert (response.status_code, response.json()["detail"]) == (409, "SCAN_SCOPE_RETENTION_PROTECTED")
        with Session(engine) as session:
            assert session.scalar(select(Scan.id).where(Scan.scan_id == data["scan_id"])) is not None
            row = session.get(FullReportRevision, data["revision_id"])
            assert (row.payload_json, row.payload_sha256) == (data["payload_json"], data["payload_sha256"])
    finally:
        release.set()
        engine.dispose()


def test_z_scope_conflict_has_controlled_real_http_response(db, data):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security.token_hash import hash_api_token
    tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == data["tenant_id"]))
    token = "retention-test-" + uuid4().hex
    tenant.api_token = token
    tenant.api_token_hash = hash_api_token(token)
    db.flush()
    db.connection().get_transaction().commit()
    with TestClient(app, headers={"X-Forwarded-Proto": "https"}) as client:
        response = client.delete(f'/scan/{data["tenant_id"]}/{data["scan_id"]}',
            headers={"X-Tenant-Id": data["tenant_id"], "X-Api-Token": token})
    assert response.status_code == 409
    assert response.json()["detail"] == "SCAN_SCOPE_RETENTION_PROTECTED"


@pytest.mark.parametrize("operation", ["delete", "reconcile"])
@pytest.mark.parametrize("writer_finish", ["commit", "rollback"])
def test_z_real_http_delete_waits_for_revision_commit(db, data, operation, writer_finish):
    import time
    from fastapi.testclient import TestClient
    from app.models import ScanIssueRecord
    from app.main import app
    from app.security.token_hash import hash_api_token
    tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == data["tenant_id"]))
    token = "retention-race-" + uuid4().hex
    tenant.api_token = token
    tenant.api_token_hash = hash_api_token(token)
    unprotected_id = "candidate-" + uuid4().hex
    db.add(Scan(scan_id=unprotected_id, tenant_id=data["tenant_id"], scan_type="deep",
        generated_at_utc=data["created_at_utc"], data_score=56, checks_count=0,
        issues_count=0, summary_headline="test", summary_rating="test", bc_company_id=data["company_id"]))
    db.add(ReportArchive(tenant_id=data["tenant_id"], company_id=data["company_id"],
        scan_id=data["scan_id"], variant="full", contract_version="test",
        payload_json='{"evidence":true}', sha256=sha256(b'{"evidence":true}').hexdigest(),
        created_at_utc=data["created_at_utc"]))
    db.add(ReportAccessGrant(token_hash=sha256(uuid4().bytes).hexdigest(),
        tenant_id=data["tenant_id"], company_id=data["company_id"], scan_id=data["scan_id"],
        variant="full", created_at_utc=data["created_at_utc"], expires_at_utc=data["created_at_utc"]))
    db.add(ScanIssueRecord(scan_id=data["scan_id"], code="protected-evidence", category="ITEM",
        title="protected evidence", severity="medium", affected_count=1, premium_only=False,
        recommendation_preview="review", estimated_impact_eur=42))
    db.flush()
    def evidence(session):
        return {table: session.execute(text(f"SELECT * FROM {table} WHERE scan_id=:scan ORDER BY id"),
                {"scan": data["scan_id"]}).all() for table in
                ("scans", "scan_issues", "assessment_scope_snapshots", "report_archives", "report_access_grants")}
    before = evidence(db)
    db.connection().get_transaction().commit()
    engine = create_engine(os.environ["REVISION_DISPOSABLE_DATABASE_URL"], pool_size=4)
    inserted, release = threading.Event(), threading.Event()
    writer_pids = []
    def writer():
        with Session(engine) as session:
            session.execute(text("SET LOCAL statement_timeout = '10s'"))
            writer_pids.append(session.scalar(text("SELECT pg_backend_pid()")))
            insert(session, data)
            inserted.set()
            assert release.wait(7)
            if writer_finish == "commit":
                session.commit()
            else:
                session.rollback()
    def delete(client):
        headers = {"X-Tenant-Id": data["tenant_id"], "X-Api-Token": token}
        if operation == "reconcile":
            return client.post('/scan/reconcile', json={"tenant_id": data["tenant_id"], "scan_ids": []}, headers=headers)
        return client.delete(f'/scan/{data["tenant_id"]}/{data["scan_id"]}', headers=headers)
    try:
        with TestClient(app, headers={"X-Forwarded-Proto": "https"}) as client:
            with ThreadPoolExecutor(max_workers=2) as pool:
                fw = pool.submit(writer)
                assert inserted.wait(5)
                fd = pool.submit(delete, client)
                try:
                    deadline = time.monotonic() + 5
                    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
                        while time.monotonic() < deadline:
                            observer.execute(text("SELECT pg_stat_clear_snapshot()"))
                            waiting = observer.execute(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND :pid = ANY(pg_blocking_pids(pid))"), {"pid": writer_pids[0]}).scalar_one()
                            if waiting:
                                break
                        else:
                            raise AssertionError("HTTP delete did not wait for revision lock")
                finally:
                    release.set()
                fw.result(timeout=12)
                response = fd.result(timeout=12)
        assert response.status_code == 409
        assert response.json()["detail"] == ("REPORT_REVISION_RETENTION_PROTECTED" if writer_finish == "commit" else "SCAN_SCOPE_RETENTION_PROTECTED")
        with Session(engine) as session:
            revision = session.get(FullReportRevision, data["revision_id"])
            assert (revision is not None) == (writer_finish == "commit")
            if revision is not None:
                assert (revision.payload_json, revision.payload_sha256) == (data["payload_json"], data["payload_sha256"])
            assert session.scalar(select(Scan.id).where(Scan.scan_id == data["scan_id"])) is not None
            assert session.scalar(select(Scan.id).where(Scan.scan_id == unprotected_id)) is not None
            assert evidence(session) == before
    finally:
        engine.dispose()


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


def test_existing_foreign_scope_rejected(db, data):
    db.execute(text("INSERT INTO scans (scan_id, tenant_id, scan_type, generated_at_utc, data_score, checks_count, issues_count, summary_headline, summary_rating, bc_company_id) SELECT 'other-scan', tenant_id, scan_type, generated_at_utc, data_score, checks_count, issues_count, summary_headline, summary_rating, bc_company_id FROM scans WHERE scan_id='test-scan'"))
    other = db.execute(text("INSERT INTO assessment_scope_snapshots (scan_id, tenant_id, version, state, source, score_type, score_value, supported_modules_count, included_modules_count, unknown_modules_count, unsupported_extensions_json, created_at_utc, confirmed_at_utc) SELECT 'other-scan', tenant_id, version, state, source, score_type, score_value, supported_modules_count, included_modules_count, unknown_modules_count, unsupported_extensions_json, created_at_utc, confirmed_at_utc FROM assessment_scope_snapshots WHERE id=:id RETURNING id"), {"id": data["scope_snapshot_id"]}).scalar_one()
    with pytest.raises(DBAPIError, match="full revision binding mismatch"), db.begin_nested():
        insert(db, {**data, "scope_snapshot_id": other})


def test_service_idempotence_and_read(db, data):
    args = {k: v for k, v in data.items() if k not in {"revision_id", "created_at_utc", "request_fingerprint", "payload_sha256", "payload_json"}}
    row, created = create_revision(db, **args, payload={"score": 56})
    assert created
    repeated, created = create_revision(db, **args, payload={"score": 56})
    assert not created and repeated.revision_id == row.revision_id
    assert read_revision(db, tenant_id=data["tenant_id"], company_id=data["company_id"], scan_id=data["scan_id"], revision_id=row.revision_id) == {"score": 56}
    with pytest.raises(RevisionConflict):
        create_revision(db, **args, payload={"score": 55})
    second, created = create_revision(db, **{**args, "idempotency_key": "second"}, payload={"score": 56})
    assert created and second.revision_id != row.revision_id


def test_corrupt_stored_payload_fails_closed(db, data):
    insert(db, data)
    with pytest.raises(ValueError, match="integrity"):
        read_revision(db, tenant_id=data["tenant_id"], company_id=data["company_id"], scan_id=data["scan_id"], revision_id=data["revision_id"])


def test_service_transaction_rollback(db, data):
    args = {k: v for k, v in data.items() if k not in {"revision_id", "created_at_utc", "request_fingerprint", "payload_sha256", "payload_json"}}
    nested = db.begin_nested()
    row, _ = create_revision(db, **args, payload={"score": 56})
    revision_id = row.revision_id
    nested.rollback()
    assert read_revision(db, tenant_id=data["tenant_id"], company_id=data["company_id"], scan_id=data["scan_id"], revision_id=revision_id) is None


def migration_ops(db, monkeypatch):
    spec = importlib.util.spec_from_file_location("revision_0043", Path(__file__).resolve().parents[1] / "alembic/versions/0043_full_report_revisions.py")
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(db.connection())))
    return migration


def test_downgrade_refuses_nonempty_and_preserves_revision(db, data, monkeypatch):
    insert(db, data)
    migration = migration_ops(db, monkeypatch)
    with pytest.raises(RuntimeError, match="Refusing to drop"):
        migration.downgrade()
    row = db.get(FullReportRevision, data["revision_id"])
    assert row.payload_json == data["payload_json"] and row.payload_sha256 == data["payload_sha256"]
    assert db.execute(text("SELECT 1")).scalar_one() == 1


def test_migration_cycle_preserves_archives_and_grants(db, data, monkeypatch):
    migration = migration_ops(db, monkeypatch)
    migration.downgrade()
    for variant in ("full", "validation", "monitoring"):
        payload = '{"variant":"' + variant + '","text":"ä"}'
        db.add(ReportArchive(tenant_id=data["tenant_id"], company_id=data["company_id"], scan_id=data["scan_id"], variant=variant, contract_version="test", payload_json=payload, sha256=sha256(payload.encode()).hexdigest(), created_at_utc=data["created_at_utc"]))
    db.add(ReportAccessGrant(token_hash="e"*64, tenant_id=data["tenant_id"], company_id=data["company_id"], scan_id=data["scan_id"], variant="full", created_at_utc=data["created_at_utc"], expires_at_utc=data["created_at_utc"]))
    db.flush()
    before = db.execute(text("SELECT * FROM report_archives ORDER BY variant")).all()
    grants = db.execute(text("SELECT * FROM report_access_grants ORDER BY id")).all()
    migration.upgrade()
    assert db.execute(text("SELECT * FROM report_archives ORDER BY variant")).all() == before
    assert db.execute(text("SELECT * FROM report_access_grants ORDER BY id")).all() == grants
    assert db.execute(text("SELECT count(*) FROM full_report_revisions")).scalar_one() == 0
    workflow_savepoint = db.begin_nested()
    test_migration_backed_full_revision_95(db, data, monkeypatch)
    assert db.execute(text("SELECT * FROM report_archives ORDER BY variant")).all() == before
    assert db.execute(text("SELECT * FROM report_access_grants ORDER BY id")).all() == grants
    workflow_savepoint.rollback()
    migration.downgrade()
    migration.upgrade()
    assert db.execute(text("SELECT * FROM report_archives ORDER BY variant")).all() == before


def test_parallel_requests(db, data):
    # Commit the isolated fixture so two genuinely independent connections see it.
    db.flush()
    db.connection().get_transaction().commit()
    url = os.environ["REVISION_DISPOSABLE_DATABASE_URL"]
    engine = create_engine(url, pool_size=3)
    barrier = threading.Barrier(2, timeout=5)
    args = {k: v for k, v in data.items() if k not in {"revision_id", "created_at_utc", "request_fingerprint", "payload_sha256", "payload_json"}}
    def worker(number):
        with Session(engine) as session:
            session.execute(text("SET LOCAL statement_timeout = '5s'"))
            barrier.wait()
            try:
                row, created = create_revision(session, **args, payload={"score": 55 if different and number else 56})
                result = (row.revision_id, created)
                session.commit()
                return result
            except RevisionConflict:
                session.rollback()
                return "conflict"
    try:
        for different in (False, True):
            args["idempotency_key"] = "different" if different else "identical"
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(worker, n) for n in range(2)]
                results = [f.result(timeout=10) for f in futures]
            with engine.connect() as conn:
                rows = conn.execute(text("SELECT revision_id FROM full_report_revisions WHERE tenant_id=:tenant AND scan_id=:scan AND idempotency_key=:key"), {"tenant": data["tenant_id"], "scan": data["scan_id"], "key": args["idempotency_key"]}).scalars().all()
            assert len(rows) == 1
            if different:
                assert results.count("conflict") == 1
                assert next(x for x in results if x != "conflict")[0] == rows[0]
            else:
                assert {x[0] for x in results} == {rows[0]}
                assert sorted(x[1] for x in results) == [False, True]
    finally:
        engine.dispose()


def test_z_full_workflow_parallel(db, data, monkeypatch):
    from app.services import full_revision_workflow as workflow
    # Populate the actual 95-finding workflow fixture before committing it.
    test_migration_backed_full_revision_95(db, data, monkeypatch)
    db.flush()
    db.connection().get_transaction().commit()
    engine = create_engine(os.environ["REVISION_DISPOSABLE_DATABASE_URL"], pool_size=4)
    original_builder = workflow.build_revision_executive_report
    calls = []
    call_lock = threading.Lock()
    def counted(*args, **kwargs):
        with call_lock:
            calls.append(1)
        return original_builder(*args, **kwargs)
    monkeypatch.setattr(workflow, "build_revision_executive_report", counted)
    try:
        for scenario in ("same", "conflict", "different"):
            barrier = threading.Barrier(2, timeout=5)
            def worker(index):
                with Session(engine) as session:
                    session.execute(text("SET LOCAL statement_timeout = '10s'"))
                    session.execute(text("SET LOCAL lock_timeout = '8s'"))
                    tenant = session.scalar(select(Tenant).where(Tenant.tenant_id == data["tenant_id"]))
                    barrier.wait()
                    try:
                        revision_id = workflow.create_full_revision(session, tenant=tenant,
                            scan_id=data["scan_id"], scope_id=data["scope_snapshot_id"],
                            catalog_version="bc-check-catalog-1.0.2.57",
                            catalog_sha256=("b" if scenario == "conflict" and index else "a") * 64,
                            created_by="test", idempotency_key=scenario + (str(index) if scenario == "different" else ""))
                        session.commit()
                        return revision_id
                    except RevisionConflict:
                        session.rollback()
                        return "conflict"
            before = len(calls)
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = [f.result(timeout=15) for f in [pool.submit(worker, 0), pool.submit(worker, 1)]]
            if scenario == "same":
                assert results[0] == results[1] and len(calls) - before == 1
                with Session(engine) as session:
                    saved = session.get(FullReportRevision, results[0])
                    snapshot = (saved.payload_json, saved.payload_sha256, saved.created_at_utc)
                    tenant = session.scalar(select(Tenant).where(Tenant.tenant_id == data["tenant_id"]))
                    assert workflow.create_full_revision(session, tenant=tenant,
                        scan_id=data["scan_id"], scope_id=data["scope_snapshot_id"],
                        catalog_version="bc-check-catalog-1.0.2.57", catalog_sha256="a" * 64,
                        created_by="test", idempotency_key="same") == results[0]
                    session.refresh(saved)
                    assert (saved.payload_json, saved.payload_sha256, saved.created_at_utc) == snapshot
                    assert len(calls) - before == 1
            elif scenario == "conflict":
                assert results.count("conflict") == 1 and len(calls) - before == 1
            else:
                assert results[0] != results[1] and len(calls) - before == 2
            with engine.connect() as conn:
                count = conn.execute(text("SELECT count(*) FROM full_report_revisions WHERE tenant_id=:tenant AND idempotency_key LIKE :key"), {"tenant": data["tenant_id"], "key": scenario + "%"}).scalar_one()
                assert count == (2 if scenario == "different" else 1)
    finally:
        engine.dispose()


def test_z_retention_revision_insert_before_delete_guard(db, data):
    from fastapi import HTTPException
    from app.services.revision_retention_service import protect_scan_deletion
    db.flush()
    db.connection().get_transaction().commit()
    engine = create_engine(os.environ["REVISION_DISPOSABLE_DATABASE_URL"], pool_size=3)
    inserted = threading.Event()
    checking = threading.Event()
    def writer():
        with Session(engine) as session:
            session.execute(text("SET LOCAL statement_timeout = '8s'"))
            insert(session, data)
            inserted.set()
            assert checking.wait(5)
            session.commit()
    def deleter():
        assert inserted.wait(5)
        with Session(engine) as session:
            session.execute(text("SET LOCAL lock_timeout = '6s'"))
            session.execute(text("SET LOCAL statement_timeout = '8s'"))
            checking.set()
            try:
                protect_scan_deletion(session, data["tenant_id"], [data["scan_id"]])
            except HTTPException as exc:
                assert exc.status_code == 409 and exc.detail == "REPORT_REVISION_RETENTION_PROTECTED"
                session.rollback()
                return "protected"
            raise AssertionError("committed revision must prevent deletion")
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            writing = pool.submit(writer)
            deleting = pool.submit(deleter)
            writing.result(timeout=12)
            assert deleting.result(timeout=12) == "protected"
        with Session(engine) as session:
            assert session.get(FullReportRevision, data["revision_id"]) is not None
            assert session.scalar(select(Scan.id).where(Scan.scan_id == data["scan_id"])) is not None
    finally:
        engine.dispose()


@pytest.mark.parametrize("finish", ["commit", "rollback"])
def test_retention_waits_for_inflight_revision(db, data, finish):
    """Prove the row lock wait before releasing the competing transaction."""
    import time
    from fastapi import HTTPException
    from app.services.revision_retention_service import protect_scan_deletion
    db.flush()
    db.connection().get_transaction().commit()
    engine = create_engine(os.environ["REVISION_DISPOSABLE_DATABASE_URL"], pool_size=4)
    ready, release, checking = threading.Event(), threading.Event(), threading.Event()
    pids = []
    def writer():
        with Session(engine) as session:
            session.execute(text("SET LOCAL statement_timeout = '10s'"))
            insert(session, data)
            ready.set()
            assert release.wait(7)
            session.commit() if finish == "commit" else session.rollback()
    def deleter():
        assert ready.wait(5)
        with Session(engine) as session:
            session.execute(text("SET LOCAL statement_timeout = '10s'"))
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            pids.append(session.scalar(text("SELECT pg_backend_pid()")))
            checking.set()
            try:
                protect_scan_deletion(session, data["tenant_id"], [data["scan_id"]])
                return "allowed"
            except HTTPException as exc:
                assert exc.status_code == 409
                return exc.detail
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            fw, fd = pool.submit(writer), pool.submit(deleter)
            try:
                assert checking.wait(5)
                deadline = time.monotonic() + 5
                with engine.connect() as observer:
                    while time.monotonic() < deadline:
                        if observer.execute(text("SELECT cardinality(pg_blocking_pids(:pid))"), {"pid": pids[0]}).scalar_one() > 0:
                            break
                    else:
                        raise AssertionError("delete preflight did not wait for revision transaction")
            finally:
                release.set()
            fw.result(timeout=12)
            assert fd.result(timeout=12) == ("REPORT_REVISION_RETENTION_PROTECTED" if finish == "commit" else "SCAN_SCOPE_RETENTION_PROTECTED")
        with Session(engine) as session:
            assert session.scalar(select(Scan.id).where(Scan.scan_id == data["scan_id"])) is not None
            assert (session.get(FullReportRevision, data["revision_id"]) is not None) == (finish == "commit")
    finally:
        engine.dispose()


def test_retention_lock_first_blocks_revision_until_rollback(db, data):
    import time
    from fastapi import HTTPException
    from app.services.revision_retention_service import protect_scan_deletion
    db.flush()
    db.connection().get_transaction().commit()
    engine = create_engine(os.environ["REVISION_DISPOSABLE_DATABASE_URL"], pool_size=4)
    ready = threading.Event()
    pids = []
    def writer():
        with Session(engine) as session:
            session.execute(text("SET LOCAL statement_timeout = '10s'"))
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            pids.append(session.scalar(text("SELECT pg_backend_pid()")))
            ready.set()
            insert(session, data)
            session.commit()
    try:
        with Session(engine) as deletion:
            deletion.execute(text("SET LOCAL statement_timeout = '10s'"))
            with pytest.raises(HTTPException) as exc:
                protect_scan_deletion(deletion, data["tenant_id"], [data["scan_id"]])
            assert exc.value.detail == "SCAN_SCOPE_RETENTION_PROTECTED"
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(writer)
                try:
                    assert ready.wait(5)
                    deadline = time.monotonic() + 5
                    with engine.connect() as observer:
                        while time.monotonic() < deadline:
                            if observer.execute(text("SELECT cardinality(pg_blocking_pids(:pid))"), {"pid": pids[0]}).scalar_one() > 0:
                                break
                        else:
                            raise AssertionError("revision insert did not wait for scan lock")
                finally:
                    deletion.rollback()
                future.result(timeout=12)
        with Session(engine) as session:
            assert session.get(FullReportRevision, data["revision_id"]) is not None
            assert session.scalar(select(Scan.id).where(Scan.scan_id == data["scan_id"])) is not None
    finally:
        engine.dispose()
