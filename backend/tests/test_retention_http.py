"""HTTP authorization regressions; database-trigger tests live in category_tests."""
import base64
from datetime import datetime, timezone

from sqlalchemy import select

from app.assessment_scope_models import AssessmentScopeSnapshot
from app.db import SessionLocal
from app.models import Scan, Tenant
from app.report_archive_models import FullReportRevision


def test_retention_http_authorization(client, tenant_factory, scan_factory, auth_header_factory):
    owner = tenant_factory()
    foreign = tenant_factory()
    scan_factory(tenant_id=owner["tenant_id"], scan_id="protected-http")
    scan_factory(tenant_id=owner["tenant_id"], scan_id="unprotected-http")
    now = datetime.now(timezone.utc)
    company = "11111111-2222-3333-4444-555555555555"
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == owner["tenant_id"]))
        scan = db.scalar(select(Scan).where(Scan.scan_id == "protected-http"))
        tenant.bc_company_id = scan.bc_company_id = company
        scope = AssessmentScopeSnapshot(scan_id=scan.scan_id, tenant_id=tenant.tenant_id,
            version=1, state="confirmed", source="test", score_type="confirmed", score_value=56,
            supported_modules_count=1, included_modules_count=1, unknown_modules_count=0,
            unsupported_extensions_json="[]", created_at_utc=now, confirmed_at_utc=now)
        db.add(scope)
        db.flush()
        db.add(FullReportRevision(tenant_id=tenant.tenant_id, company_id=company,
            scan_id=scan.scan_id, scope_snapshot_id=scope.id, scope_version=1,
            calculation_version="test", catalog_version="test", catalog_sha256="a"*64,
            contract_version="test", payload_json="{}", payload_sha256="b"*64,
            created_at_utc=now, created_by="test", idempotency_key="test", request_fingerprint="c"*64))
        db.commit()
    owner_headers = auth_header_factory(owner)
    path = f'/scan/{owner["tenant_id"]}/protected-http'
    denied = client.delete(path)
    assert denied.status_code in (401, 403, 422)
    foreign_response = client.delete(path, headers=auth_header_factory(foreign))
    assert foreign_response.status_code in (403, 404)
    assert "REPORT_REVISION_RETENTION_PROTECTED" not in foreign_response.text
    protected = client.delete(path, headers=owner_headers)
    assert protected.status_code == 409 and protected.json()["detail"] == "scan_deletion_disabled"
    reconcile = client.post("/scan/reconcile", headers=owner_headers,
        json={"tenant_id": owner["tenant_id"], "scan_ids": []})
    assert reconcile.status_code == 200
    assert reconcile.json()["deleted_scan_ids"] == []
    with SessionLocal() as db:
        assert db.scalar(select(Scan.id).where(Scan.scan_id == "unprotected-http")) is not None
    unprotected = client.delete(f'/scan/{owner["tenant_id"]}/unprotected-http', headers=owner_headers)
    assert unprotected.status_code == 409 and unprotected.json()["detail"] == "scan_deletion_disabled"
    with SessionLocal() as db:
        assert db.scalar(select(Scan.id).where(Scan.scan_id == "unprotected-http")) is not None
        assert db.scalar(select(Scan.id).where(Scan.scan_id == "protected-http")) is not None
        assert db.scalar(select(FullReportRevision.id).where(FullReportRevision.scan_id == "protected-http")) is not None
    admin_path = f'/admin/tenants/{owner["tenant_id"]}/delete'
    assert client.post(admin_path, follow_redirects=False).status_code in (401, 403)
    token = base64.b64encode(b"admin-test:admin-password-for-tests-123").decode("ascii")
    auth = {"Authorization": f"Basic {token}"}
    page = client.get("/admin/tenants", headers=auth)
    assert page.status_code == 200
    csrf = client.cookies.get("bcs_csrf")
    assert csrf
    protected_admin = client.post(admin_path, headers=auth, data={"csrf_token": csrf}, follow_redirects=False)
    assert protected_admin.status_code == 409 and protected_admin.json()["detail"] == "REPORT_REVISION_RETENTION_PROTECTED"
    assert protected_admin.json()["request_id"]
