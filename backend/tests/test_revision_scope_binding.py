from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.assessment_scope_models import AssessmentScopeSnapshot
from app.db import SessionLocal
from app.models import Scan, Tenant
from app.services.full_revision_scope import load_revision_scope


def test_loads_exact_confirmed_snapshot_not_latest(tenant_factory, scan_factory):
    info = tenant_factory()
    scan_factory(tenant_id=info["tenant_id"], scan_id="revision-scope-test")
    company = "11111111-2222-3333-4444-555555555555"
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == info["tenant_id"]))
        scan = db.scalar(select(Scan).where(Scan.scan_id == "revision-scope-test"))
        tenant.bc_company_id = company
        scan.bc_company_id = company
        for version in (1, 2):
            db.add(AssessmentScopeSnapshot(scan_id=scan.scan_id, tenant_id=tenant.tenant_id,
                version=version, state="confirmed", source="test", score_type="confirmed",
                score_value=55 + version, supported_modules_count=1, included_modules_count=1,
                unknown_modules_count=0, unsupported_extensions_json="[]", created_at_utc=now,
                confirmed_at_utc=now))
        db.flush()
        original = db.scalar(select(AssessmentScopeSnapshot).where(
            AssessmentScopeSnapshot.scan_id == scan.scan_id, AssessmentScopeSnapshot.version == 1))
        loaded_scan, scope = load_revision_scope(db, tenant, scan.scan_id, original.id)
        assert loaded_scan.scan_id == scan.scan_id
        assert scope.version == 1 and scope.score_value == 56
        original.state = "auto"
        db.flush()
        with pytest.raises(ValueError, match="Confirmed scope"):
            load_revision_scope(db, tenant, scan.scan_id, original.id)
