"""The report preflight must be read-only and tenant authenticated."""
from app.db import SessionLocal
from app.models import Scan
from app.assessment_scope_models import AssessmentScopeSnapshot


def test_report_preflight_returns_missing_evidence_without_creating_scope(
    client, tenant_factory, scan_factory, auth_header_factory,
):
    tenant = tenant_factory(plan="free", license_status="active")
    scan_factory(tenant_id=tenant["tenant_id"], scan_id="preflight-missing")
    response = client.get(
        "/scans/preflight-missing/report-preflight",
        headers=auth_header_factory(tenant),
    )
    assert response.status_code == 200, response.text
    info = response.json()
    assert info["preflight_only"] is True
    assert info["full_report_preflight_ready"] is False
    assert info["full_report_reason"] is not None
    assert info["scope_state"] == "missing"
    assert info["confirmed_scope_version"] is None
    assert info["company_bound"] is False
    assert info["validation_comparison"] is None
    assert "scope_snapshot_missing" in info["missing_prerequisites"]
    with SessionLocal() as db:
        assert db.query(AssessmentScopeSnapshot).filter_by(scan_id="preflight-missing").count() == 0


def test_report_preflight_denies_foreign_tenant(
    client, tenant_factory, scan_factory, auth_header_factory,
):
    owner = tenant_factory()
    other = tenant_factory()
    scan_factory(tenant_id=owner["tenant_id"], scan_id="preflight-foreign")
    response = client.get(
        "/scans/preflight-foreign/report-preflight",
        headers=auth_header_factory(other),
    )
    assert response.status_code == 403


def test_v2_preflight_requires_original_completed_free_scan(
    client, tenant_factory, scan_factory, auth_header_factory, monkeypatch,
):
    from app.core.settings import settings
    monkeypatch.setattr(settings, "ACCESS_MODEL_V2_ENABLED", True)
    tenant = tenant_factory(plan="free", license_status="active")
    scan_factory(tenant_id=tenant["tenant_id"], scan_id="preflight-unverified-free")
    response = client.get(
        "/scans/preflight-unverified-free/report-preflight",
        headers=auth_header_factory(tenant),
    )
    assert response.status_code == 200, response.text
    info = response.json()
    assert info["original_free_scan"] is False
    assert info["full_report_preflight_ready"] is False
    assert info["full_report_reason"] is not None
    assert "original_completed_free_scan_missing" in info["missing_prerequisites"]


def test_preflight_returns_canonical_company_guid_only_to_scan_owner(
    client, tenant_factory, scan_factory, auth_header_factory,
):
    tenant = tenant_factory()
    scan_factory(tenant_id=tenant["tenant_id"], scan_id="preflight-guid")
    with SessionLocal() as db:
        scan = db.query(Scan).filter_by(scan_id="preflight-guid").one()
        scan.bc_company_id = "{AAAAAAAA-2222-3333-4444-555555555555}"
        db.commit()
    response = client.get(
        "/scans/preflight-guid/report-preflight",
        headers=auth_header_factory(tenant),
    )
    assert response.status_code == 200, response.text
    assert response.json()["company_bound"] is True
    assert response.json()["company_id"] == "aaaaaaaa-2222-3333-4444-555555555555"


def test_preflight_rejects_malformed_stored_company_guid(
    client, tenant_factory, scan_factory, auth_header_factory,
):
    tenant = tenant_factory()
    scan_factory(tenant_id=tenant["tenant_id"], scan_id="preflight-invalid-guid")
    with SessionLocal() as db:
        scan = db.query(Scan).filter_by(scan_id="preflight-invalid-guid").one()
        scan.bc_company_id = "invalid-guid"
        db.commit()
    response = client.get(
        "/scans/preflight-invalid-guid/report-preflight",
        headers=auth_header_factory(tenant),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["company_bound"] is False
    assert body["full_report_preflight_ready"] is False
    assert body["full_report_reason"] is not None
    assert body["company_id"] is None
    assert "verified_company_missing" in body["missing_prerequisites"]



def test_full_findings_requires_authentication_and_scan_ownership(
    client, tenant_factory, scan_factory, auth_header_factory, monkeypatch,
):
    from app.core.settings import settings
    monkeypatch.setattr(settings, "ACCESS_MODEL_V2_ENABLED", True)
    owner = tenant_factory()
    other = tenant_factory()
    scan_factory(tenant_id=owner["tenant_id"], scan_id="full-findings-owner")
    url = "/scans/full-findings-owner/full-findings"
    assert client.get(url).status_code == 401
    assert client.get(url, headers=auth_header_factory(other)).status_code == 403


def test_full_findings_denies_free_access(
    client, tenant_factory, scan_factory, auth_header_factory, monkeypatch,
):
    from app.core.settings import settings
    monkeypatch.setattr(settings, "ACCESS_MODEL_V2_ENABLED", True)
    owner = tenant_factory(plan="free", license_status="active")
    scan_factory(tenant_id=owner["tenant_id"], scan_id="full-findings-free")
    url = "/scans/full-findings-free/full-findings"
    response = client.get(url, headers=auth_header_factory(owner))
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "FULL_ACCESS_INACTIVE"


def test_full_findings_archive_projection_and_integrity(
    client, tenant_factory, scan_factory, auth_header_factory, monkeypatch,
):
    """Isolate archive projection; entitlement and baseline checks have separate tests."""
    import hashlib
    import json
    from datetime import datetime, timezone
    from app.core.settings import settings
    from app.report_archive_models import ReportArchive
    from app.services import report_archive_service

    monkeypatch.setattr(settings, "ACCESS_MODEL_V2_ENABLED", True)
    monkeypatch.setattr(report_archive_service, "has_paid_full_access", lambda db, tenant: True)
    monkeypatch.setattr(report_archive_service, "full_scan_blocker", lambda db, tenant, scan: None)
    owner = tenant_factory()
    scan_id = "full-findings-archive"
    company_id = "aaaaaaaa-2222-3333-4444-555555555555"
    scan_factory(tenant_id=owner["tenant_id"], scan_id=scan_id)
    url = f"/scans/{scan_id}/full-findings"
    headers = auth_header_factory(owner)
    from app.models import Tenant
    with SessionLocal() as db:
        tenant = db.query(Tenant).filter_by(tenant_id=owner["tenant_id"]).one()
        tenant.bc_company_id = company_id
        scan = db.query(Scan).filter_by(scan_id=scan_id).one()
        scan.bc_company_id = company_id
        scan.lcy_code = "EUR"
        db.commit()
    assert client.get(url, headers=headers).status_code == 409
    findings = [{"code": "SYNTHETIC_TEST", "estimated_impact_eur": 72}]
    payload = json.dumps({"tenant_id": owner["tenant_id"], "company_id": company_id,
                          "scan_id": scan_id, "variant": "full",
                          "report": {"all_findings": findings}})
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    with SessionLocal() as db:
        db.add(ReportArchive(tenant_id=owner["tenant_id"], company_id=company_id,
                             scan_id=scan_id, variant="full", contract_version="test",
                             payload_json=payload, sha256=digest,
                             created_at_utc=datetime.now(timezone.utc)))
        db.commit()
    response = client.get(url, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["findings"] == findings
    assert response.json()["archive_sha256"] == digest
    with SessionLocal() as db:
        archive = db.query(ReportArchive).filter_by(scan_id=scan_id).one()
        archive.payload_json += " "
        db.commit()
    assert client.get(url, headers=headers).status_code == 409
