"""Project validated scan evidence into the Free aggregate allowlist."""

from collections import Counter, defaultdict
from datetime import datetime
import math
from typing import Any, TypeVar

from app.schemas.free_live_evidence import (
    AutoScopeEvidence, EvidenceIdentity, FreeLiveEvidence, FreeMetrics, ImpactBand,
    ModuleEvidence, Quality, RiskArea, SeverityCounts, TestDataEvidence,
)
from app.services.assessment_scope_service import ISSUE_AREA_ALIASES, SUPPORTED_STANDARD_MODULES
from app.services.free_live_evidence_validation import BoundScanEvidence, COMPLETED, utc

T = TypeVar("T")
PROJECTION_VERSION = "free-live-evidence-v2"
SEVERITY_ORDER = ("info", "low", "medium", "high", "critical")
PROFILE_COLUMNS = (
    "customers_count", "vendors_count", "items_count", "customer_ledger_entries_count",
    "vendor_ledger_entries_count", "item_ledger_entries_count", "sales_headers_count",
    "sales_lines_count", "purchase_headers_count", "purchase_lines_count", "gl_entries_count",
    "value_entries_count", "warehouse_entries_count",
)


def _metric(value: T | None, quality: Quality, source: str | None = None, version: str | None = None) -> dict[str, Any]:
    # Let the containing schema construct its own parametrized Metric type.
    return {"value": value, "quality": quality, "source": source, "calculation_version": version}


def _derived(value: T, source: str) -> dict[str, Any]:
    return _metric(value, "derived", source, PROJECTION_VERSION)


def _scope(bound: BoundScanEvidence) -> tuple[AutoScopeEvidence, dict[str, Any]]:
    snapshot = bound.auto_scope
    if snapshot is None and bound.expectation is None:
        return AutoScopeEvidence(
            kind="unknown", snapshot_id=None, snapshot_version=None, source=None, modules=None,
        ), _metric(None, "unavailable")

    enabled = {item.lower() for item in bound.expectation.modules} if bound.expectation else None
    detected = {item.module_code: item for item in snapshot.modules} if snapshot else {}
    modules = []
    for code in sorted(SUPPORTED_STANDARD_MODULES):
        row = detected.get(code)
        usage = _metric(None, "unavailable")
        inclusion = _metric(None, "unavailable")
        if row is not None:
            if snapshot.source == "usage_detection":
                usage = _metric(row.detection_status, "derived", "assessment_scope_modules.detection_status")
                inclusion = _metric(bool(row.included_in_score), "authoritative", "assessment_scope_modules.included_in_score")
            else:
                usage = _metric(None, "legacy_default", "assessment_scope_modules.detection_status")
                inclusion = _metric(None, "legacy_default", "assessment_scope_modules.included_in_score")
        modules.append(ModuleEvidence(
            code=code,
            enabled_for_scan=_metric(code in enabled, "authoritative", "scan_expectation_snapshots.modules")
            if enabled is not None else _metric(None, "unavailable"),
            usage=usage, included_in_auto_score=inclusion,
        ))

    scope = AutoScopeEvidence(
        kind="auto" if snapshot else "unknown", snapshot_id=snapshot.id if snapshot else None,
        snapshot_version=snapshot.version if snapshot else None, source=snapshot.source if snapshot else None,
        modules=modules,
    )
    if snapshot is None:
        score = _metric(None, "unavailable")
    elif snapshot.source == "legacy_scan_contract" or not snapshot.included_modules_count:
        score = _metric(None, "legacy_default", "assessment_scope_snapshots.score_value")
    else:
        # This is the stored auto-scope score. The source module scores may
        # themselves include legacy defaults and cannot be reattested here.
        score = _metric(snapshot.score_value, "derived", "assessment_scope_snapshots.score_value")
    return scope, score


def _profile(bound: BoundScanEvidence) -> dict[str, Any]:
    scan = bound.scan
    counts = [getattr(scan, column) for column in PROFILE_COLUMNS]
    source = "scans.total_records+profile_columns"
    if scan.total_records == 0:
        return _metric(None, "legacy_default", source)
    if any(value is None or value < 0 for value in counts) or scan.total_records != sum(counts):
        return _metric(None, "ambiguous", source)
    return _derived(scan.total_records, source)


def _aggregate_findings(bound: BoundScanEvidence):
    issues = bound.issues
    if bound.evidence.status != "complete":
        # A nonempty persisted subset proves that rows exist, not the total
        # for the assessed scan. An empty subset does not prove a true zero.
        missing = _metric(None, "unavailable", "scan_issues")
        return missing, missing, missing, missing, missing

    finding_count = _derived(len(issues), "scan_issues.row_count")
    severities = Counter(issue.severity for issue in issues)
    valid_severity = set(severities) <= set(SEVERITY_ORDER)
    severity = (
        _derived(SeverityCounts(**{key: severities[key] for key in SEVERITY_ORDER}), "scan_issues.severity")
        if valid_severity else _metric(None, "ambiguous", "scan_issues.severity")
    )

    valid_counts = all(issue.affected_count is not None and issue.affected_count >= 0 for issue in issues)
    occurrences = (
        _derived(sum(issue.affected_count for issue in issues), "scan_issues.affected_count")
        if valid_counts else _metric(None, "ambiguous", "scan_issues.affected_count")
    )
    by_area = defaultdict(list)
    for issue in issues:
        area = ISSUE_AREA_ALIASES.get((issue.category or "").strip().lower())
        if area is None:
            break
        by_area[area].append(issue)
    else:
        if valid_severity and valid_counts:
            areas = [RiskArea(
                area=area,
                finding_count=len(rows),
                highest_severity=max((row.severity for row in rows), key=SEVERITY_ORDER.index),
                affected_occurrences=sum(row.affected_count for row in rows),
            ) for area, rows in by_area.items()]
            areas.sort(key=lambda item: (-SEVERITY_ORDER.index(item.highest_severity), -item.finding_count, item.area))
            return finding_count, severity, occurrences, _derived(areas[:5], "scan_issues.category"), _impact_band(bound)
    return finding_count, severity, occurrences, _metric(None, "ambiguous", "scan_issues.category"), _impact_band(bound)


def _impact_band(bound: BoundScanEvidence) -> dict[str, Any]:
    return classify_free_impact([issue.estimated_impact_eur for issue in bound.issues])


def classify_free_impact(values: list[float | None]) -> dict[str, Any]:
    """Shared qualitative impact projection; never expose monetary values."""
    source = "scan_issues.estimated_impact_eur"
    if any(value is None or not math.isfinite(value) or value < 0 for value in values):
        return _metric(None, "ambiguous", source)
    if any(value == 0 for value in values):
        # The stored zero may be either a valid modeled value or a default.
        return _metric(None, "legacy_default", source)
    total = sum(values)
    if not math.isfinite(total):
        return _metric(None, "ambiguous", source)
    band: ImpactBand = "low" if total < 5_000 else "medium" if total < 25_000 else "high" if total < 100_000 else "very_high"
    return _derived(band, source)


def project_free_live_evidence(bound: BoundScanEvidence, company_id: str) -> FreeLiveEvidence:
    scan, run = bound.scan, bound.run
    scope, auto_score = _scope(bound)
    finding_count, severity, occurrences, areas, impact = _aggregate_findings(bound)
    score = _metric(None, "unavailable", "scans.data_score")
    # Finalized sync requires the original score, unlike several optional
    # profile fields. Do not recover it from an auto score or a BC rating.
    if run is not None and run.status in COMPLETED:
        score = (
            _metric(scan.data_score, "authoritative", "scans.data_score", bound.evidence.methodology_version)
            if 0 <= scan.data_score <= 100 else _metric(None, "ambiguous", "scans.data_score")
        )

    return FreeLiveEvidence(
        identity=EvidenceIdentity(tenant_id=scan.tenant_id, company_id=company_id, scan_id=scan.scan_id),
        scan_status=_metric(run.status, "authoritative", "scan_run_statuses.status")
        if run else _metric(None, "unavailable"),
        scan_time_utc=_metric(utc(scan.generated_at_utc), "authoritative", "scans.generated_at_utc")
        if run and run.status in COMPLETED and isinstance(scan.generated_at_utc, datetime) else _metric(None, "unavailable"),
        company_label=_metric(run.company_name, "authoritative", "scan_run_statuses.company_name")
        if run and (run.company_name or "").strip() else _metric(None, "unavailable"),
        environment_label=_metric(run.environment_name, "authoritative", "scan_run_statuses.environment_name")
        if run and (run.environment_name or "").strip() else _metric(None, "unavailable"),
        evidence=bound.evidence, checks=bound.checks, scope=scope,
        metrics=FreeMetrics(
            data_health_score=score, auto_scope_score=auto_score, finding_count=finding_count,
            severity=severity, records_profiled=_profile(bound) if run and run.status in COMPLETED else _metric(None, "unavailable"),
            affected_occurrences=occurrences, risk_areas=areas, impact_band=impact,
        ),
        test_data=TestDataEvidence(),
    )
