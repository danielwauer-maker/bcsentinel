from sqlalchemy import select

from app.db import SessionLocal
from app.models import Scan, Tenant, ScanIssueRecord, ScanRunStatus
from app.services.assessment_scope_service import confirm_scope
from app.services.executive_report_v2_service import build_revision_executive_report
from app.services.full_report_render_service import build_full_render_vm_from_report


def test_revision_builder_passes_v6(tenant_factory, scan_factory):
    info = tenant_factory()
    scan_factory(tenant_id=info["tenant_id"], scan_id="revision-builder-test")
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == info["tenant_id"]))
        scan = db.scalar(select(Scan).where(Scan.scan_id == "revision-builder-test"))
        tenant.bc_company_id = scan.bc_company_id = "11111111-2222-3333-4444-555555555555"
        scan.lcy_code = "EUR"
        db.add(ScanRunStatus(run_id=scan.scan_id, tenant_id=tenant.tenant_id, company_name="Fixture", environment_name="Test", status="completed", updated_at_utc=scan.generated_at_utc))
        db.add(ScanIssueRecord(scan_id=scan.scan_id, code="ITEMS_MISSING_CATEGORY", category="ITEM", title="Missing category", severity="high", affected_count=3, premium_only=False, recommendation_preview="Review", estimated_impact_eur=20.0))
        db.add(ScanIssueRecord(scan_id=scan.scan_id, code="VENDORS_MISSING_ADDRESS", category="VENDOR", title="Missing address", severity="medium", affected_count=2, premium_only=False, recommendation_preview="Review", estimated_impact_eur=10.0))
        db.add(ScanIssueRecord(scan_id=scan.scan_id, code="CUSTOMER_LEDGER_OVERDUE_30", category="LEDGER", title="Overdue", severity="high", affected_count=4, premium_only=False, recommendation_preview="Review", estimated_impact_eur=30.0))
        db.flush()
        scope = confirm_scope(db, scan, {"inventory": "include", "purchasing": "include", "finance": "include"})
        excluded = confirm_scope(db, scan, {"inventory": "exclude", "purchasing": "include", "finance": "include"})
        report = build_revision_executive_report(db, tenant, scan.scan_id, scope.id)
        vm = build_full_render_vm_from_report(db, tenant, scan, scope, report)
        assert report.issues_count == 3
        assert {f.category for f in report.all_findings} == {"Inventory", "Purchasing", "Finance"}
        assert report.estimated_loss_eur == 60.0
        assert sum(a.estimated_impact_eur for a in report.business_area_impact) == 60.0
        assert set.union(*(set(p.finding_codes) for p in report.priority_matrix)) == {f.code for f in report.all_findings}
        assert vm["scope"]["findingCount"] == 3
        assert vm["score"]["value"] == scope.score_value
        other = build_revision_executive_report(db, tenant, scan.scan_id, excluded.id)
        assert {f.category for f in other.all_findings} == {"Purchasing", "Finance"}
        assert other.issues_count == 2 and other.estimated_loss_eur == 40.0
        assert other.data_health_score == excluded.score_value
