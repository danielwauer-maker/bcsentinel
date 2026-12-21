from __future__ import annotations

from datetime import datetime, timezone

from app.db import SessionLocal
from app.models import Scan, ScanIssueRecord, ScanRunStatus


def test_free_health_report_json_html_pdf_are_available_without_paid_access(
    client, tenant_factory, auth_header_factory, scan_factory
):
    tenant = tenant_factory(plan="free", license_status="active")
    scan_factory(tenant_id=tenant["tenant_id"], scan_id="scan_free_report_1")
    with SessionLocal() as db:
        scan = db.query(Scan).filter(Scan.scan_id == "scan_free_report_1").one()
        scan.data_score = 68
        scan.checks_count = 199
        scan.issues_count = 4
        scan.total_records = 2500
        scan.estimated_loss_eur = 42000.0
        scan.potential_saving_eur = 21000.0
        scan.finance_score = 58
        scan.crm_score = 66
        scan.service_score = 92
        scan.enabled_modules = "System,Finance,CRM,Service"
        db.query(ScanIssueRecord).filter(ScanIssueRecord.scan_id == "scan_free_report_1").delete(synchronize_session=False)
        db.add(
            ScanRunStatus(
                run_id="scan_free_report_1",
                tenant_id=tenant["tenant_id"],
                company_name="Contoso GmbH",
                environment_name="PROD",
                scan_mode="deep",
                status="completed",
                progress_percent=100,
                total_modules=4,
                completed_modules=4,
                failed_modules=0,
                updated_at_utc=datetime.now(timezone.utc),
            )
        )
        db.add(
            ScanIssueRecord(
                scan_id="scan_free_report_1",
                code="CUSTOMERS_DUPLICATE",
                category="CRM",
                title="Duplicate customers",
                severity="critical",
                affected_count=24,
                premium_only=False,
                recommendation_preview="Review duplicate customer records.",
                estimated_impact_eur=10000.0,
            )
        )
        db.add(
            ScanIssueRecord(
                scan_id="scan_free_report_1",
                code="CUSTOMERS_MISSING_EMAIL",
                category="CRM",
                title="Customers missing email",
                severity="high",
                affected_count=120,
                premium_only=False,
                recommendation_preview="Complete customer communication data.",
                estimated_impact_eur=18000.0,
            )
        )
        db.add(
            ScanIssueRecord(
                scan_id="scan_free_report_1",
                code="GL_LEDGER_SETUP_GAP",
                category="Finance",
                title="Ledger setup gap",
                severity="medium",
                affected_count=15,
                premium_only=False,
                recommendation_preview="Review posting setup before month-end.",
                estimated_impact_eur=14000.0,
            )
        )
        db.add(
            ScanIssueRecord(
                scan_id="scan_free_report_1",
                code="SERVICE_INFORMATIONAL",
                category="Service",
                title="Service informational signal",
                severity="info",
                affected_count=3,
                premium_only=False,
                recommendation_preview="Review when convenient.",
                estimated_impact_eur=0.0,
            )
        )
        db.commit()

    response = client.get("/reports/free-health/scan_free_report_1", headers=auth_header_factory(tenant))
    assert response.status_code == 200
    payload = response.json()
    assert payload["contract_version"] == "free-health-report-v1"
    assert payload["report_variant"] == "free_health"
    assert payload["company_label"] == "Contoso GmbH"
    assert payload["data_health_score"] == 68
    assert payload["checks_count"] == 199
    assert payload["modules_analyzed"] == 4
    assert payload["impact_band"] == "High"
    assert payload["severity"] == {
        "critical": 1,
        "high": 1,
        "medium": 1,
        "low": 0,
        "info": 1,
    }
    crm_area = next(area for area in payload["risk_areas"] if area["name"] == "CRM")
    assert crm_area["highest_severity"] == "critical"

    serialized = response.text.lower()
    for forbidden in (
        "duplicate customers",
        "customers missing email",
        "ledger setup gap",
        "service informational signal",
        "customers_duplicate",
        "customers_missing_email",
        "gl_ledger_setup_gap",
        "service_informational",
        "10000",
        "18000",
        "14000",
        "42000",
        "21000",
        "recommendation_preview",
        "estimated_loss_eur",
        "potential_saving_eur",
        "top_risks",
        "critical_findings",
    ):
        assert forbidden not in serialized

    html = client.get("/reports/free-health/scan_free_report_1/html", headers=auth_header_factory(tenant))
    assert html.status_code == 200
    assert "Free Health Report" in html.text
    assert "CUSTOMERS_DUPLICATE" not in html.text
    assert "Duplicate customers" not in html.text
    assert "42,000" not in html.text
    assert "42000" not in html.text

    pdf = client.get("/reports/free-health/scan_free_report_1/pdf", headers=auth_header_factory(tenant))
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF-1.4")



def test_free_preliminary_uses_full_scan_score_and_findings_even_when_auto_scope_is_narrow(
    tenant_factory, scan_factory
):
    """Free mirrors the BC preliminary scan; auto-detected usage is not a Free filter."""
    from app.models import Tenant
    from app.services.assessment_scope_service import get_or_create_auto_scope
    from app.services.free_health_report_service import build_free_health_report

    # Reproduce the random-ID collision that previously caused a false failure.
    tenant_info = tenant_factory(plan="free", license_status="active", tenant_id="ten_40009000")
    scan_id = "scan_free_all_standard_modules"
    scan_factory(tenant_id=tenant_info["tenant_id"], scan_id=scan_id)

    with SessionLocal() as db:
        scan = db.query(Scan).filter(Scan.scan_id == scan_id).one()
        scan.data_score = 46
        scan.checks_count = 199
        scan.total_records = 6878
        scan.issues_count = 2
        scan.enabled_modules = "System,Finance,Sales,Purchasing,Inventory,CRM,Manufacturing,Service,Jobs,HR"
        scan.gl_entries_count = 10
        scan.customers_count = 10
        scan.vendors_count = 10
        scan.items_count = 10
        scan.finance_score = 30
        scan.sales_score = 40
        scan.purchasing_score = 40
        scan.inventory_score = 40
        scan.system_score = 40
        scan.crm_score = 20
        db.query(ScanIssueRecord).filter(ScanIssueRecord.scan_id == scan_id).delete(synchronize_session=False)
        db.add_all([
            ScanIssueRecord(
                scan_id=scan_id, code="GL_STANDARD_FINDING", category="Finance",
                title="Finance finding", severity="high", affected_count=3,
                estimated_impact_eur=4000,
            ),
            ScanIssueRecord(
                scan_id=scan_id, code="CUSTOMERS_STANDARD_FINDING", category="CRM",
                title="CRM finding", severity="critical", affected_count=7,
                estimated_impact_eur=9000,
            ),
        ])
        db.commit()
        scope = get_or_create_auto_scope(db, scan)
        assert scope.score_value == 38
        assert scope.included_modules_count == 5
        tenant = db.query(Tenant).filter(Tenant.tenant_id == tenant_info["tenant_id"]).one()
        report = build_free_health_report(db, tenant, scan_id)

    assert report.data_health_score == 46
    assert report.issues_count == 2
    assert report.checks_count == 199
    assert report.modules_analyzed == 10
    assert report.total_records == 6878
    assert report.severity.critical == 1
    assert report.severity.high == 1
    assert report.impact_band == "Moderate"
    assert len(report.risk_areas) <= 5
    assert {area.name for area in report.risk_areas} >= {"Finance", "CRM"}
    assert sum(area.issue_count for area in report.risk_areas) == 2
    payload = report.model_dump(mode="json")
    assert payload["tenant_id"] == tenant_info["tenant_id"]
    assert payload["company_label"] == tenant_info["tenant_id"]
    # Only exempt the two verified identity fields from monetary substring checks.
    # Finding titles and forbidden field names remain prohibited everywhere.
    output = report.model_dump_json().lower()
    for forbidden in ("finance finding", "crm finding", "estimated_impact_eur"):
        assert forbidden not in output
    import json
    del payload["tenant_id"]
    del payload["company_label"]
    content = json.dumps(payload).lower()
    for forbidden in ("4000", "9000"):
        assert forbidden not in content


def test_free_live_impact_bridge_normalizes_localized_bands_without_exposing_amounts():
    from types import SimpleNamespace
    from app.routers.report_render_data import _free_live_report_payload

    for localized, expected in (
        ("Niedrig", "low"), ("Low", "low"),
        ("Moderat", "medium"), ("Moderate", "medium"),
        ("Hoch", "high"), ("High", "high"),
        ("Sehr hoch", "very_high"), ("Very high", "very_high"),
    ):
        report = SimpleNamespace(model_dump=lambda mode: {
            "contract_version": "free-health-report-v1",
            "impact_band": localized,
            "issues_count": 95,
        })
        payload = _free_live_report_payload(report)
        assert payload["impact_band"] == expected
        assert payload["issues_count"] == 95
        assert set(payload) == {"contract_version", "impact_band", "issues_count"}


def test_free_health_report_uses_run_module_count_as_legacy_fallback(
    client, tenant_factory, auth_header_factory, scan_factory
):
    tenant = tenant_factory(plan="free", license_status="active")
    scan_factory(tenant_id=tenant["tenant_id"], scan_id="scan_free_modules_fallback")
    with SessionLocal() as db:
        scan = db.query(Scan).filter(Scan.scan_id == "scan_free_modules_fallback").one()
        scan.enabled_modules = None
        db.add(
            ScanRunStatus(
                run_id="scan_free_modules_fallback",
                tenant_id=tenant["tenant_id"],
                company_name="Fallback Company GmbH",
                scan_mode="deep",
                status="completed",
                progress_percent=100,
                total_modules=10,
                completed_modules=10,
                failed_modules=0,
                updated_at_utc=datetime.now(timezone.utc),
            )
        )
        db.commit()

    response = client.get(
        "/reports/free-health/scan_free_modules_fallback",
        headers=auth_header_factory(tenant),
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["company_label"] == "Fallback Company GmbH"
    assert payload["modules_analyzed"] == 10


def test_free_health_report_share_link_is_available_to_free_tenant(
    client, tenant_factory, auth_header_factory, scan_factory, settings_state
):
    settings_state(APP_BASE_URL="https://app.bcsentinel.com")
    tenant = tenant_factory(plan="free", license_status="active")
    scan_factory(tenant_id=tenant["tenant_id"], scan_id="scan_free_shared")

    link = client.post(
        "/reports/free-health/scan_free_shared/share-link",
        headers=auth_header_factory(tenant),
        json={"report_type": "html"},
    )
    assert link.status_code == 200
    url = link.json()["url"]
    assert url.startswith("https://app.bcsentinel.com/reports/free-health/")
    assert "api_token" not in url.lower()
    assert "X-Api-Token" not in url

    shared = client.get(url)
    assert shared.status_code == 200
    assert "Free Health Report" in shared.text


def test_free_health_report_enforces_tenant_isolation(
    client, tenant_factory, auth_header_factory, scan_factory
):
    owner = tenant_factory(plan="free", license_status="active")
    other = tenant_factory(plan="free", license_status="active")
    scan_factory(tenant_id=owner["tenant_id"], scan_id="scan_free_private")

    response = client.get("/reports/free-health/scan_free_private", headers=auth_header_factory(other))
    assert response.status_code == 404
    assert response.json()["detail"] == "Report not found."


def test_paid_executive_report_remains_locked_for_free_tenant(
    client, tenant_factory, auth_header_factory, scan_factory
):
    tenant = tenant_factory(plan="free", license_status="active")
    scan_factory(tenant_id=tenant["tenant_id"], scan_id="scan_free_locked_exec")

    free_response = client.get(
        "/reports/free-health/scan_free_locked_exec",
        headers=auth_header_factory(tenant),
    )
    paid_response = client.get(
        "/reports/executive/scan_free_locked_exec",
        headers=auth_header_factory(tenant),
    )
    assert free_response.status_code == 200
    assert paid_response.status_code == 403


def test_free_health_response_schema_is_an_explicit_aggregate_only_allowlist():
    """Issue #33: future schema additions must not silently reveal premium data.

    Existing sample-payload tests forbid known finding values. This whitelist
    additionally prevents new fields from entering Free JSON/HTML/PDF by
    accident, even when an added field is empty in the test fixture.
    """
    from app.schemas.free_health_report import (
        FreeHealthReport,
        FreeRiskArea,
        FreeSeveritySummary,
    )

    assert set(FreeHealthReport.model_fields) == {
        "contract_version", "report_variant", "report_id", "tenant_id",
        "language", "scan_id", "generated_at_utc", "scan_generated_at_utc",
        "company_label", "environment_label", "data_health_score",
        "score_status", "checks_count", "modules_analyzed", "issues_count",
        "affected_records", "total_records", "severity", "risk_areas",
        "impact_band", "summary", "upgrade_message",
    }
    assert set(FreeRiskArea.model_fields) == {
        "name", "score", "status", "issue_count", "affected_records",
        "highest_severity",
    }
    assert set(FreeSeveritySummary.model_fields) == {
        "critical", "high", "medium", "low", "info",
    }
