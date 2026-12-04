from sqlalchemy import select

from app.db import SessionLocal
from app.models import Scan, Tenant, ScanIssueRecord, ScanRunStatus
from app.services.assessment_scope_service import confirm_scope
from app.services.executive_report_v2_service import build_revision_executive_report
from app.services.full_report_render_service import build_full_render_vm_from_report
from app.services.full_category_projection import standard_checks


def test_synthetic_95_findings_full_v6(tenant_factory, scan_factory):
    info = tenant_factory()
    scan_factory(tenant_id=info["tenant_id"], scan_id="synthetic-95")
    required = {"ITEMS_MISSING_CATEGORY", "ITEMS_MISSING_INVENTORY_POSTING", "ITEMS_NEGATIVE_INVENTORY", "ITEMS_WITHOUT_UNIT_COST", "ITEMS_WITHOUT_UNIT_PRICE", "ITEMS_WITHOUT_VENDOR_NO", "VENDORS_MISSING_ADDRESS", "VENDORS_MISSING_BANK_ACCOUNT", "VENDORS_MISSING_CITY", "VENDORS_MISSING_EMAIL", "VENDORS_MISSING_PAYMENT_METHOD", "VENDORS_MISSING_PAYMENT_TERMS", "VENDORS_MISSING_PHONE", "VENDORS_MISSING_POST_CODE", "CUSTOMER_LEDGER_OVERDUE_30", "VENDOR_LEDGER_OVERDUE_30"}
    catalog = standard_checks()
    codes = sorted(required) + [c for c in sorted(catalog) if c not in required][:79]
    # Explicit synthetic amounts: 94 findings at EUR 600.00, one at EUR 3843.32.
    amounts = [600.00] * 94 + [3843.32]
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == info["tenant_id"]))
        scan = db.scalar(select(Scan).where(Scan.scan_id == "synthetic-95"))
        tenant.bc_company_id = scan.bc_company_id = "11111111-2222-3333-4444-555555555555"
        scan.lcy_code = "EUR"
        db.add(ScanRunStatus(run_id=scan.scan_id, tenant_id=tenant.tenant_id, company_name="Synthetic fixture", environment_name="Test", status="completed", updated_at_utc=scan.generated_at_utc))
        for code, amount in zip(codes, amounts):
            db.add(ScanIssueRecord(scan_id=scan.scan_id, code=code, category=catalog[code][0], title=code, severity="medium", affected_count=1, premium_only=False, recommendation_preview="Review", estimated_impact_eur=amount))
        db.flush()
        scope = confirm_scope(db, scan, {x: "include" for x in ("system", "finance", "sales", "purchasing", "inventory", "crm", "manufacturing", "service", "jobs", "hr")})
        scope.score_value = 56
        db.flush()
        report = build_revision_executive_report(db, tenant, scan.scan_id, scope.id)
        vm = build_full_render_vm_from_report(db, tenant, scan, scope, report)
        assert report.contract_version == "executive-revision-v1"
        assert report.potential_saving_eur is None and report.savings_status == "not_established"
        assert vm["contractVersion"] == "full-v6-revision-v1"
        assert vm["improvementPotentialEur"] is None
        assert vm["validationBaseline"]["potentialEur"] is None
        assert not any("Saving" in k.label or "Einsparung" in k.label for k in report.kpis)
        assert report.issues_count == 95 and report.data_health_score == 56
        assert report.estimated_loss_eur == 60243.32
        assert sum(a.estimated_impact_eur for a in report.business_area_impact) == 60243.32
        assert required <= {f.code for f in report.all_findings}
        assert vm["scope"]["findingCount"] == 95
        assert vm["totalImpactEur"] == 60243.32
        assert {f["code"] for f in vm["topFindings"] + vm["appendix"]} == set(codes)
        assert sum(vm["severity"].values()) == 95
        assert sum(row.count for row in report.severity_distribution) == 95
        assert {c for p in report.priority_matrix for c in p.finding_codes} == set(codes)
        if db.bind.dialect.name == "postgresql":
            from app.services.full_revision_workflow import create_full_revision, read_full_revision
            from app.services.full_revision_persistence import RevisionConflict
            import pytest
            args = dict(tenant=tenant, scan_id=scan.scan_id, scope_id=scope.id,
                        catalog_version="bc-check-catalog-1.0.2.57", catalog_sha256="a" * 64,
                        created_by="test", idempotency_key="fixture-95")
            revision_id = create_full_revision(db, **args)
            assert create_full_revision(db, **args) == revision_id
            with pytest.raises(RevisionConflict):
                create_full_revision(db, **{**args, "catalog_sha256": "b" * 64})
            payload = read_full_revision(db, tenant_id=tenant.tenant_id, company_id=scan.bc_company_id,
                                         scan_id=scan.scan_id, revision_id=revision_id)
            assert payload["executive"]["issues_count"] == 95
            assert payload["viewmodel"]["scope"]["findingCount"] == 95
            assert payload["executive"]["potential_saving_eur"] is None
            assert payload["viewmodel"]["improvementPotentialEur"] is None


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
        assert report.headline == report.executive_summary
        assert report.rating == report.score_status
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
        for excluded_codes in ({"purchasing"}, {"finance"}, {"finance", "purchasing"}):
            decisions = {"inventory": "include", "purchasing": "include", "finance": "include"}
            decisions.update({key: "exclude" for key in excluded_codes})
            candidate_scope = confirm_scope(db, scan, decisions)
            candidate = build_revision_executive_report(db, tenant, scan.scan_id, candidate_scope.id)
            candidate_vm = build_full_render_vm_from_report(db, tenant, scan, candidate_scope, candidate)
            expected = {"Inventory", "Purchasing", "Finance"} - {x.title() for x in excluded_codes}
            assert {f.category for f in candidate.all_findings} == expected
            assert candidate_vm["scope"]["findingCount"] == len(expected)
            assert candidate_vm["improvementPotentialEur"] is None
            assert candidate.estimated_loss_eur == sum(f.estimated_impact_eur for f in candidate.all_findings)
