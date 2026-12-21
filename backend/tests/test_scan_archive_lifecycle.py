from datetime import datetime, timezone

import pytest

from app.db import SessionLocal
from app.models import AdminAuditEvent, Scan, ScanRunStatus, Tenant
from app.services.scan_archive_service import ScanArchiveError, set_scan_archived

COMPANY = "11111111-2222-3333-4444-555555555555"
SCAN_ID = "archive-lifecycle-test"


def seed(tenant_factory, scan_factory, status="completed"):
    tenant = tenant_factory(plan="free", license_status="active")
    scan_factory(tenant_id=tenant["tenant_id"], scan_id=SCAN_ID)
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        scan = db.query(Scan).filter_by(scan_id=SCAN_ID).one()
        scan.bc_company_id = COMPANY
        db.add(ScanRunStatus(run_id=SCAN_ID, tenant_id=tenant["tenant_id"],
                            status=status, updated_at_utc=now,
                            result_persisted_at_utc=now if status == "completed" else None))
        db.commit()
    return tenant["tenant_id"]


def change(db, tenant_id, archived=True, company_id=COMPANY):
    return set_scan_archived(db, tenant_id=tenant_id, company_id=company_id,
                             scan_id=SCAN_ID, archived=archived,
                             actor="test-owner", reason="Lifecycle test")


def test_archive_restore_preserves_scan_and_is_idempotent(tenant_factory, scan_factory):
    tenant_id = seed(tenant_factory, scan_factory)
    with SessionLocal() as db:
        scan = db.query(Scan).filter_by(scan_id=SCAN_ID).one()
        original = (scan.id, scan.data_score, scan.issues_count, scan.checks_count)
        archived = change(db, tenant_id)
        timestamp = archived.archived_at_utc
        assert timestamp is not None
        assert change(db, tenant_id).archived_at_utc == timestamp
        db.commit()
        assert db.query(AdminAuditEvent).filter_by(target_id=SCAN_ID, action="scan_archived").count() == 1
        restored = change(db, tenant_id, archived=False)
        assert restored.archived_at_utc is None
        assert restored.archived_by is None
        assert restored.archive_reason is None
        assert (restored.id, restored.data_score, restored.issues_count, restored.checks_count) == original
        db.commit()
        assert db.query(AdminAuditEvent).filter_by(target_id=SCAN_ID, action="scan_restored").count() == 1


def test_wrong_company_rejected(tenant_factory, scan_factory):
    tenant_id = seed(tenant_factory, scan_factory)
    with SessionLocal() as db:
        with pytest.raises(ScanArchiveError, match="scan_not_found"):
            change(db, tenant_id, company_id="aaaaaaaa-2222-3333-4444-555555555555")
        assert db.query(Scan).filter_by(scan_id=SCAN_ID).one().archived_at_utc is None


def test_running_scan_cannot_be_archived(tenant_factory, scan_factory):
    tenant_id = seed(tenant_factory, scan_factory, status="running")
    with SessionLocal() as db:
        with pytest.raises(ScanArchiveError, match="scan_terminal_state_unverified"):
            change(db, tenant_id)


def test_dashboard_archive_requires_explicit_personal_session(client):
    response = client.post("/dashboard/scans/unknown/archive",
                           json={"tenant_id": "unknown", "archived": True, "reason": "test"})
    assert response.status_code == 401


def test_archive_state_rejects_other_tenant_credentials(client, tenant_factory, scan_factory):
    tenant_id = seed(tenant_factory, scan_factory)
    with SessionLocal() as db:
        tenant = db.query(Tenant).filter_by(tenant_id=tenant_id).one()
        tenant.bc_company_id = COMPANY
        db.commit()
    # Use the fixture's original API credential, not a stored hash.
    # The second tenant is used to verify path/header binding separately.
    other = tenant_factory(plan="free", license_status="active")
    response = client.get(f"/scan/{tenant_id}/archive-state",
                          headers={"X-Tenant-Id": other["tenant_id"], "X-Api-Token": other["api_token"]})
    assert response.status_code in {401, 403}


def test_archive_state_returns_explicit_active_and_archived_values(client, tenant_factory, scan_factory):
    tenant = tenant_factory(plan="free", license_status="active")
    tenant_id = tenant["tenant_id"]
    scan_factory(tenant_id=tenant_id, scan_id=SCAN_ID)
    with SessionLocal() as db:
        db.query(Tenant).filter_by(tenant_id=tenant_id).one().bc_company_id = COMPANY
        scan = db.query(Scan).filter_by(scan_id=SCAN_ID).one()
        scan.bc_company_id = COMPANY
        db.commit()
    headers = {"X-Tenant-Id": tenant_id, "X-Api-Token": tenant["api_token"]}
    url = f"/scan/{tenant_id}/archive-state"
    response = client.get(url, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["archive_state_version"] == 2
    assert response.json()["scan_states"] == [
        {"scan_id": SCAN_ID, "archived": False, "archived_at_utc": None}
    ]
    with SessionLocal() as db:
        db.query(Scan).filter_by(scan_id=SCAN_ID).one().archived_at_utc = datetime.now(timezone.utc)
        db.commit()
    response = client.get(url, headers=headers)
    assert response.status_code == 200, response.text
    row = response.json()["scan_states"][0]
    assert row["scan_id"] == SCAN_ID
    assert row["archived"] is True
    assert row["archived_at_utc"] is not None
    assert set(row) == {"scan_id", "archived", "archived_at_utc"}


def test_machine_credential_cannot_archive_or_restore(client, tenant_factory, scan_factory):
    tenant = tenant_factory(plan="free", license_status="active")
    tenant_id = tenant["tenant_id"]
    scan_factory(tenant_id=tenant_id, scan_id=SCAN_ID)
    headers = {"X-Tenant-Id": tenant_id, "X-Api-Token": tenant["api_token"]}
    for archived in (True, False):
        response = client.post(f"/scan/{tenant_id}/{SCAN_ID}/archive",
                               headers=headers, json={"archived": archived, "reason": "test"})
        assert response.status_code == 403, response.text
        assert response.json()["detail"] == "tenant_admin_session_required"
    with SessionLocal() as db:
        assert db.query(Scan).filter_by(scan_id=SCAN_ID).one().archived_at_utc is None
        assert db.query(AdminAuditEvent).filter_by(target_id=SCAN_ID, action="scan_archived").count() == 0
