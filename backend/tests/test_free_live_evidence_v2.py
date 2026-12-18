"""Synthetic HTTP and read-side evidence contract tests."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import event, select

from app.core.settings import settings
from app.db import SessionLocal, engine
from app.models import (
    Scan, ScanExecutionEvidence, ScanExpectationSnapshot, ScanIssueRecord, ScanRunStatus, ScanStartRequest, Tenant,
)
from app.schemas.free_live_evidence import FreeLiveEvidence
from app.security.token import create_token
from app.services.assessment_scope_service import confirm_scope
from app.services.free_live_evidence_validation import load_bound_scan_evidence
from app.services.report_archive_service import REPORT_TOKEN_TYPE, REPORT_VARIANT_SCOPES, issue_free_link
from app.services.scan_catalog_contract import catalog_1_0_2_57
from app.services.scan_comparability_service import catalog_fingerprint

SCAN = "FREE_EVIDENCE_SYNTHETIC"
COMPANY = "6f1c2a3b-4d5e-6f70-8192-a3b4c5d6e7f8"
FOREIGN = "11111111-2222-4333-8444-555555555555"
METHOD = "bc-deep-scan-1.0.2.58"
PATH = f"/account/reports/free/{SCAN}/evidence/v2"
V1_PATH = f"/account/reports/free/{SCAN}"
FINDING_CODE, PASS_CODE, SKIP_CODE = sorted(code for code, module in catalog_1_0_2_57()[2] if module == "FINANCE")[:3]
PRIVATE_TEXT = "synthetic restricted finding title"


def _dump(body):
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _digest(payload):
    return sha256(payload.encode()).hexdigest()


def _token(tenant, *, company=COMPANY, scan=SCAN, variant="free", lifetime=timedelta(minutes=2)):
    return create_token({
        "type": REPORT_TOKEN_TYPE, "scope": REPORT_VARIANT_SCOPES[variant], "tenant_id": tenant,
        "company_id": company, "scan_id": scan, "variant": variant,
    }, lifetime)


def _get(client, token=None, *, company=COMPANY, path=PATH):
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    return client.get(path, params={"company_id": company}, headers=headers)


@pytest.fixture
def seed(tenant_factory, monkeypatch):
    monkeypatch.setattr(settings, "ACCESS_MODEL_V2_ENABLED", True)
    tenant_id = tenant_factory()["tenant_id"]

    def build(*, sealed=True, observed=True, partial=False, finding=True, status="completed",
              mutate_expectation=None, mutate_execution=None, mutate_rows=None, score=0, impact=6000.0, auto=False,
              legacy_scope=False, eligible=True, expectation_version="bc-scan-expectation-v2", start_at_sync=False):
        now = datetime.now(timezone.utc)
        started = now - timedelta(minutes=3)
        accepted = started - timedelta(minutes=1)
        observed_at = (started + timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
        completed = status in {"completed", "completed_with_warnings"}
        catalog_version, _, catalog = catalog_1_0_2_57()
        expected = {
            "schema_version": expectation_version, "catalog_version": catalog_version,
            "methodology_version": METHOD, "catalog_fingerprint": catalog_fingerprint(catalog_version, METHOD, tuple(catalog)),
            "tenant_id": tenant_id, "company_id": COMPANY, "scan_id": SCAN, "currency": "EUR",
            "environment": "test", "modules": ["FINANCE"],
            "checks": [{"code": code, "module": module, "enabled": code in {PASS_CODE, FINDING_CODE}}
                       for code, module in sorted(catalog)],
        }
        if expectation_version.endswith("v2"):
            expected["exception_scope"] = []
        checks = [
            {"code": FINDING_CODE, "status": "FINDINGS" if finding else "PASS",
             "finding_count": int(finding), "observed_at_utc": observed_at},
            {"code": SKIP_CODE, "status": "SKIPPED", "finding_count": 0, "observed_at_utc": observed_at},
        ]
        if not partial:
            checks.append({"code": PASS_CODE, "status": "PASS", "finding_count": 0, "observed_at_utc": observed_at})
        schema = "bc-check-execution-partial-v1"
        if status == "failed":
            schema = "bc-check-failure-partial-v1"
            checks[0].update(status="FAILED", finding_count=0)
            checks[-1].update(status="NOT_EXECUTED")
        executed = {"schema_version": schema, "checks": sorted(checks, key=lambda item: item["code"])}
        if mutate_expectation:
            mutate_expectation(expected)
        if mutate_execution:
            mutate_execution(executed)
        with SessionLocal() as db:
            tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == tenant_id))
            tenant.bc_company_id = COMPANY
            scan = Scan(
                scan_id=SCAN, tenant_id=tenant_id, bc_company_id=COMPANY, lcy_code="EUR", scan_type="data_health_score",
                generated_at_utc=accepted, data_score=score, checks_count=199, issues_count=int(finding),
                enabled_modules="Finance", total_records=17 if auto else 0, gl_entries_count=17 if auto else 0,
                finance_score=score, system_score=score, summary_headline="", summary_rating="",
            )
            db.add(scan)
            db.add(ScanRunStatus(
                run_id=SCAN, tenant_id=tenant_id, scan_mode="data_health_score", status=status,
                company_name="Synthetic company", environment_name="test", created_at_utc=accepted,
                updated_at_utc=now, started_at_utc=now - timedelta(seconds=2) if start_at_sync else started,
                progress_percent=100 if completed else 25,
                result_persisted_at_utc=now - timedelta(seconds=1) if completed else None,
                completed_at_utc=now if completed else None, failed_at_utc=now if status == "failed" else None,
            ))
            if eligible:
                db.add(ScanStartRequest(
                    tenant_id=tenant_id, client_request_id="eddf1f6e-2177-4bb1-a0d4-f90ad59cc10c",
                    payload_hash="a" * 64, scan_id=SCAN, requested_scan_mode="data_health_score",
                    resolved_product_code="data_health_score", free_scan_slot="data_health_score", status="accepted",
                    created_at_utc=accepted, updated_at_utc=now,
                ))
            db.flush()
            if finding:
                db.add(ScanIssueRecord(
                    scan_id=SCAN, code=FINDING_CODE, category="FINANCE", title=PRIVATE_TEXT, severity="high",
                    affected_count=3, premium_only=True, recommendation_preview=PRIVATE_TEXT, estimated_impact_eur=impact,
                ))
            expected_json, executed_json = _dump(expected), _dump(executed)
            expectation = ScanExpectationSnapshot(
                scan_id=SCAN, tenant_id=tenant_id, company_id=COMPANY, payload_json=expected_json,
                payload_sha256=_digest(expected_json), created_at_utc=accepted,
            ) if sealed else None
            execution = ScanExecutionEvidence(
                scan_id=SCAN, tenant_id=tenant_id, company_id=COMPANY, payload_json=executed_json,
                payload_sha256=_digest(executed_json), sync_sha256="b" * 64, schema_version=schema,
                created_at_utc=now + timedelta(seconds=1),
            ) if observed else None
            if mutate_rows:
                mutate_rows(expectation, execution, scan)
            db.add_all([row for row in (expectation, execution) if row is not None])
            db.commit()
            if auto or legacy_scope:
                confirmed = confirm_scope(db, scan, {"finance": "exclude"})
                assert confirmed.state == "confirmed"
        return tenant_id, _token(tenant_id)

    return build


def test_valid_report_exchange_and_aggregate_allowlist(client, seed):
    tenant, _ = seed(auto=True)
    with SessionLocal() as db:
        url = issue_free_link(
            db, db.scalar(select(Tenant).where(Tenant.tenant_id == tenant)),
            db.scalar(select(Scan).where(Scan.scan_id == SCAN)), "https://viewer.example",
        )
    code = parse_qs(urlparse(url).query)["code"][0]
    body = {"code": code, "scan_id": SCAN, "company_id": COMPANY, "report_variant": "free"}
    exchange = client.post("/reports/access/exchange", json=body)
    assert exchange.status_code == 200
    assert client.post("/reports/access/exchange", json=body).status_code == 403
    response = _get(client, exchange.json()["access_token"])
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    report = FreeLiveEvidence.model_validate(response.json())
    assert report.contract_version == "free-live-evidence-v2"
    assert report.identity.model_dump() == {"tenant_id": tenant, "company_id": COMPANY, "scan_id": SCAN}
    assert report.evidence.status == "complete"
    assert report.checks.model_dump() == dict(
        catalog_count=199, selected_count=2, started_count=None, completed_count=2, successful_count=2,
        skipped_count=1, failed_count=0, not_executed_count=0, not_applicable_count=None, unknown_count=0,
    )
    assert report.metrics.finding_count.value == 1
    assert report.metrics.severity.value.high == 1
    assert report.metrics.records_profiled.value == 17
    assert report.metrics.affected_occurrences.value == 3
    assert report.metrics.risk_areas.value[0].area == "finance"
    assert report.metrics.impact_band.value == "medium"
    assert report.test_data.status == "unknown"
    for private in (PRIVATE_TEXT, FINDING_CODE, PASS_CODE, SKIP_CODE, code, exchange.json()["access_token"]):
        assert private not in response.text
    assert response.json()["metrics"]["impact_band"] == {
        "value": "medium", "quality": "derived", "source": "scan_issues.estimated_impact_eur",
        "calculation_version": "free-live-evidence-v2",
    }

    def assert_no_restricted_fields(value):
        if isinstance(value, dict):
            forbidden = {"estimated_impact_eur", "amount", "impact_eur", "finding_id", "title",
                         "recommendation_preview", "affected_records", "exception_scope", "payload_sha256",
                         "access_token", "token", "check_code", "finding_code"}
            assert forbidden.isdisjoint(value)
            for child in value.values():
                assert_no_restricted_fields(child)
        elif isinstance(value, list):
            for child in value:
                assert_no_restricted_fields(child)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            assert value != 6000.0  # Synthetic per-finding monetary amount.
            assert not isinstance(value, float)

    assert_no_restricted_fields(response.json())


def test_nested_metric_types_survive_response_serialization(client, seed):
    _, token = seed(auto=True, score=0)
    response = _get(client, token)
    assert response.status_code == 200
    report = FreeLiveEvidence.model_validate_json(response.text)
    finance = next(module for module in report.scope.modules if module.code == "finance")
    assert finance.enabled_for_scan.value is True
    assert finance.usage.value == "active"
    assert finance.included_in_auto_score.value is True
    assert report.metrics.data_health_score.value == 0
    assert report.metrics.severity.value.high == 1
    assert report.metrics.risk_areas.value[0].area == "finance"
    assert report.metrics.impact_band.value == "medium"
    assert FreeLiveEvidence.model_validate_json(report.model_dump_json()) == report


def test_evidence_from_existing_authenticated_start_and_sync(client, tenant_factory, auth_header_factory, monkeypatch):
    from test_product_licensing_p0 import _deep_scan_payload
    from test_scan_expectation_start import CHECK_A, COMPANY as ingest_company, _bind, _request

    monkeypatch.setattr(settings, "ACCESS_MODEL_V2_ENABLED", True)
    tenant = tenant_factory(plan="free", license_status="active")
    _bind(tenant)
    headers = auth_header_factory(tenant)
    start = _request(tenant)
    created = client.post("/scan/start", json=start, headers=headers)
    assert created.status_code == 200
    scan_id = start["run_id"]
    upload = _deep_scan_payload(tenant["tenant_id"], scan_id)
    upload.update(
        scan_type="data_health_score", bc_company_id=ingest_company, lcy_code="EUR", enabled_modules=["Finance"],
        execution_token=created.json()["execution_token"], worker_id=start["client_request_id"],
        check_execution_evidence={"schema_version": "bc-check-execution-partial-v1", "checks": [{
            "code": CHECK_A, "status": "FINDINGS", "finding_count": 1,
            "observed_at_utc": datetime.now(timezone.utc).isoformat(),
        }]},
    )
    upload["issues"][0]["code"] = CHECK_A
    assert client.post("/scan/sync", json=upload, headers=headers).status_code == 200
    response = _get(
        client, _token(tenant["tenant_id"], company=ingest_company, scan=scan_id),
        company=ingest_company, path=f"/account/reports/free/{scan_id}/evidence/v2",
    )
    assert response.status_code == 200
    assert response.json()["evidence"]["status"] == "complete"
    assert response.json()["checks"]["successful_count"] == 1


@pytest.mark.parametrize(("sealed", "observed", "partial", "coverage", "selected", "success", "unknown"), [
    (True, True, True, "partial", 2, 1, 1),
    (True, False, False, "partial", 2, None, None),
    (False, True, False, "partial", None, 2, None),
    (False, False, False, "unavailable", None, None, None),
])
def test_evidence_combinations(client, seed, sealed, observed, partial, coverage, selected, success, unknown):
    _, token = seed(sealed=sealed, observed=observed, partial=partial)
    response = _get(client, token)
    assert response.status_code == 200
    body = response.json()
    assert body["evidence"]["status"] == coverage
    assert body["evidence"]["integrity"] == ("verified" if sealed or observed else "not_checked")
    assert body["checks"]["selected_count"] == selected
    assert body["checks"]["successful_count"] == success
    assert body["checks"]["unknown_count"] == unknown
    assert body["checks"]["failed_count"] is None
    assert body["metrics"]["finding_count"]["value"] is None


def test_original_expectation_v1_remains_supported(client, seed):
    _, token = seed(expectation_version="bc-scan-expectation-v1")
    assert _get(client, token).json()["evidence"]["expectation_schema"] == "bc-scan-expectation-v1"


def test_observation_can_precede_server_start_when_claimed_at_final_sync(client, seed):
    _, token = seed(start_at_sync=True)
    assert _get(client, token).json()["evidence"]["status"] == "complete"


@pytest.mark.parametrize("status", ["failed", "cancelled", "expired"])
def test_failed_or_aborted_scans_are_ineligible(client, seed, status):
    tenant, token = seed(status=status, observed=status == "failed", finding=False)
    assert _get(client, token).status_code == 404
    if status == "failed":
        with SessionLocal() as db:
            scan = db.scalar(select(Scan).where(Scan.scan_id == SCAN))
            evidence = load_bound_scan_evidence(db, scan, tenant_id=tenant, company_id=COMPANY)
            assert evidence.evidence.status == "partial"
            assert evidence.checks.failed_count == evidence.checks.not_executed_count == 1
            assert evidence.checks.successful_count is None


@pytest.mark.parametrize("change", [
    lambda body: body["checks"].append(body["checks"][0]),
    lambda body: body["checks"][0].update(code="CHECK_DOES_NOT_EXIST"),
    lambda body: body["checks"][0].update(status="NOT_EXECUTED"),
    lambda body: body["checks"][0].update(observed_at_utc="2001-01-01T00:00:00Z"),
    lambda body: body["checks"][0].update(observed_at_utc="2099-01-01T00:00:00Z"),
    lambda body: body["checks"][0].update(status="FINDINGS", finding_count=20),
    lambda body: body["checks"].reverse(),
    lambda body: body.update(schema_version="unexpected"),
])
def test_invalid_observations_fail_closed(client, seed, change):
    _, token = seed(mutate_execution=change)
    response = _get(client, token)
    assert response.status_code == 409
    assert response.json()["detail"] == "FREE_REPORT_EVIDENCE_INVALID"
    assert set(response.json()) == {"detail", "request_id"}
    assert response.json()["request_id"]
    assert response.json()["request_id"] == response.headers["X-Request-Id"]


@pytest.mark.parametrize("change", [
    lambda body: body.update(tenant_id="other-tenant"),
    lambda body: body.update(company_id=FOREIGN),
    lambda body: body.update(scan_id="different-scan"),
    lambda body: body.update(catalog_version="unknown"),
    lambda body: body.update(methodology_version="unknown"),
    lambda body: body.update(catalog_fingerprint="a" * 64),
    lambda body: body["checks"].append(body["checks"][0]),
    lambda body: body["checks"].pop(),
    lambda body: body.update(modules=["SALES"]),
])
def test_invalid_expectations_fail_closed(client, seed, change):
    _, token = seed(mutate_expectation=change)
    assert _get(client, token).status_code == 409


@pytest.mark.parametrize(("row", "field", "value"), [
    (0, "payload_sha256", "a" * 64),
    (1, "payload_sha256", "a" * 64),
    (1, "company_id", FOREIGN),
    (1, "schema_version", "unknown"),
    (2, "issues_count", 8),
])
def test_storage_and_result_validation(client, seed, row, field, value):
    _, token = seed(mutate_rows=lambda *rows: setattr(rows[row], field, value))
    assert _get(client, token).status_code == 409


def test_noncanonical_payload_rejected_even_with_matching_hash(client, seed):
    def reformat(expectation, execution, scan):
        execution.payload_json += " "
        execution.payload_sha256 = _digest(execution.payload_json)

    _, token = seed(mutate_rows=reformat)
    assert _get(client, token).status_code == 409


def test_wrong_tenant_company_scan_variant_and_expired_bearer(client, seed, tenant_factory):
    tenant, token = seed()
    other = tenant_factory()["tenant_id"]
    assert _get(client, _token(other)).status_code == 404
    assert _get(client, token, company=FOREIGN).status_code == 401
    assert _get(client, _token(tenant, company=FOREIGN), company=FOREIGN).status_code == 404
    assert _get(client, _token(tenant, scan="SOME_OTHER_SCAN")).status_code == 401
    for variant in ("full", "validation", "monitoring"):
        assert _get(client, _token(tenant, variant=variant)).status_code == 401
    assert _get(client, _token(tenant, lifetime=timedelta(minutes=-1))).status_code == 401
    assert _get(client).status_code == 401


def test_original_free_eligibility_and_feature_gate(client, seed, monkeypatch):
    _, token = seed(eligible=False)
    assert _get(client, token).status_code == 404
    monkeypatch.setattr(settings, "ACCESS_MODEL_V2_ENABLED", False)
    assert _get(client, token).status_code == 404


def test_suspended_tenant_is_denied_even_with_matching_grant(client, seed):
    from app.services.tenant_access_service import set_tenant_status
    tenant, token = seed()
    with SessionLocal() as db:
        set_tenant_status(db, tenant_id=tenant, status="suspended")
        db.commit()
    assert _get(client, token).status_code == 403


@pytest.mark.parametrize("score", [0, 100])
def test_zero_is_measured_only_where_supported_and_auto_scope_wins_over_confirmed(client, seed, score):
    _, token = seed(finding=False, score=score, auto=True)
    report = _get(client, token).json()
    assert report["metrics"]["data_health_score"]["value"] == score
    assert report["metrics"]["auto_scope_score"]["value"] == score
    assert report["scope"]["snapshot_version"] == 1
    assert report["scope"]["kind"] == "auto"
    modules = {item["code"]: item for item in report["scope"]["modules"]}
    assert modules["finance"]["enabled_for_scan"]["value"] is True
    assert modules["finance"]["usage"]["value"] == "active"
    assert modules["system"]["enabled_for_scan"]["value"] is False
    assert modules["system"]["usage"]["value"] == "active"
    assert modules["crm"]["usage"]["value"] == "unknown"
    assert report["metrics"]["finding_count"]["value"] == 0
    assert report["metrics"]["affected_occurrences"]["value"] == 0
    assert report["metrics"]["risk_areas"]["value"] == []


def test_different_original_auto_and_confirmed_scores(client, seed):
    _, token = seed(auto=True, score=60)
    from app.assessment_scope_models import AssessmentScopeSnapshot
    with SessionLocal() as db:
        auto, confirmed = db.scalars(select(AssessmentScopeSnapshot).order_by(AssessmentScopeSnapshot.version)).all()
        confirmed.score_value = 95
        auto.score_value = 30
        for module in auto.modules:
            if module.module_code == "finance":
                module.module_score = 0
        db.commit()
    report = _get(client, token).json()
    assert report["metrics"]["data_health_score"]["value"] == 60
    assert report["metrics"]["auto_scope_score"]["value"] == 30
    assert report["scope"]["snapshot_version"] == 1


def test_legacy_defaults_and_missing_required_fields(client, seed):
    _, token = seed(sealed=False, observed=False, legacy_scope=True, score=100)
    report = _get(client, token).json()
    assert report["metrics"]["records_profiled"]["value"] is None
    assert report["metrics"]["records_profiled"]["quality"] == "legacy_default"
    assert report["metrics"]["auto_scope_score"]["value"] is None
    assert all(item["usage"]["value"] is None for item in report["scope"]["modules"])
    assert report["metrics"]["finding_count"]["value"] is None
    report["checks"].pop("successful_count")
    with pytest.raises(ValueError):
        FreeLiveEvidence.model_validate(report)


def test_corrupt_auto_scope_is_not_replaced_by_confirmed_scope(client, seed):
    from app.assessment_scope_models import AssessmentScopeSnapshot
    _, token = seed(auto=True)
    with SessionLocal() as db:
        scope = db.scalar(select(AssessmentScopeSnapshot).where(AssessmentScopeSnapshot.state == "auto"))
        scope.included_modules_count += 1
        db.commit()
    assert _get(client, token).status_code == 409


@pytest.mark.parametrize(("impact", "band", "quality"), [
    (0, None, "legacy_default"), (4999, "low", "derived"), (5000, "medium", "derived"),
    (25000, "high", "derived"), (100000, "very_high", "derived"),
])
def test_modeled_impact_is_only_a_band(client, seed, impact, band, quality):
    _, token = seed(impact=impact)
    metric = _get(client, token).json()["metrics"]["impact_band"]
    assert metric["value"] == band
    assert metric["quality"] == quality


def test_get_has_no_writes_and_v1_payload_is_unchanged(client, seed):
    _, token = seed()
    before = _get(client, token, path=V1_PATH)
    assert before.status_code == 200
    statements = []

    def capture(connection, cursor, statement, params, context, executemany):
        statements.append(statement.strip().split()[0].upper())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        assert _get(client, token).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert statements and set(statements) == {"SELECT"}
    after = _get(client, token, path=V1_PATH)
    assert after.status_code == 200
    first, second = before.json(), after.json()
    first["report"].pop("generated_at_utc")
    second["report"].pop("generated_at_utc")
    assert first == second
    assert second["contract_version"] == "bcsentinel-render-bridge-v1"
    assert second["report"]["contract_version"] == "free-health-report-v1"
    assert second["report"]["checks_count"] == 199
