"""Read and validate stored scan evidence without filling gaps in its history."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assessment_scope_models import AssessmentScopeSnapshot
from app.models import Scan, ScanExecutionEvidence, ScanExpectationSnapshot, ScanIssueRecord, ScanRunStatus
from app.schemas.free_live_evidence import CheckCounts, EvidenceStatus
from app.schemas.scan_evidence import FailedScanEvidence, PartialCheckExecutionEvidence, ScanStartExpectation
from app.services.assessment_scope_service import SUPPORTED_STANDARD_MODULES
from app.services.scan_catalog_contract import CHECK_MODULE_TO_RUN_MODULE, SUPPORTED_METHODOLOGIES, catalog_1_0_2_57
from app.services.scan_comparability_service import catalog_fingerprint
from app.services.scan_company_service import canonical_company_id
from app.services.scan_status_service import VALID_STATUSES

SUCCESS = {"PASS", "FINDINGS"}
COMPLETED = {"completed", "completed_with_warnings"}


class InvalidFreeEvidence(ValueError):
    """Stored evidence is inconsistent, corrupt, or outside the supported contract."""


@dataclass(frozen=True)
class BoundScanEvidence:
    scan: Scan
    run: ScanRunStatus | None
    issues: tuple[ScanIssueRecord, ...]
    auto_scope: AssessmentScopeSnapshot | None
    expectation: ScanStartExpectation | None
    evidence: EvidenceStatus
    checks: CheckCounts


def utc(value: datetime) -> datetime:
    # SQLite drops the timezone from DB columns whose application contract is UTC.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _require(condition: bool) -> None:
    if not condition:
        raise InvalidFreeEvidence("Stored Free evidence failed validation.")


def _canonical_payload(row: ScanExpectationSnapshot | ScanExecutionEvidence) -> dict:
    encoded = row.payload_json.encode("utf-8")
    _require(len(encoded) <= 500_000 and sha256(encoded).hexdigest() == row.payload_sha256)
    body = json.loads(row.payload_json)
    _require(isinstance(body, dict))
    _require(_encode(body) == row.payload_json)
    return body


def _encode(body: dict) -> str:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _expectation(row, scan: Scan, run: ScanRunStatus, company: str):
    body = _canonical_payload(row)
    _require(body.pop("scan_id", None) == scan.scan_id and body.pop("tenant_id", None) == scan.tenant_id)
    fingerprint = body.pop("catalog_fingerprint", None)
    frozen = ScanStartExpectation.model_validate(body)
    _require(_encode(frozen.model_dump(mode="json", exclude_unset=True)) == _encode(body))
    version, _, catalog = catalog_1_0_2_57()
    pairs = tuple((item.code, item.module) for item in frozen.checks)
    _require(frozen.company_id == company and frozen.currency == scan.lcy_code)
    _require(frozen.environment == (run.environment_name or "").strip())
    _require(frozen.catalog_version == version and frozen.methodology_version in SUPPORTED_METHODOLOGIES)
    _require(frozenset(pairs) == catalog and list(pairs) == sorted(pairs))
    _require(fingerprint == catalog_fingerprint(version, frozen.methodology_version, pairs))
    _require(frozen.modules == sorted(frozen.modules) and set(frozen.modules) <= set(CHECK_MODULE_TO_RUN_MODULE.values()))
    _require(any(item.enabled for item in frozen.checks))
    _require(all(not item.enabled or CHECK_MODULE_TO_RUN_MODULE[item.module] in frozen.modules for item in frozen.checks))
    if frozen.exception_scope is not None:
        catalog_codes = {code for code, _ in catalog}
        entries = [item.entry_no for item in frozen.exception_scope]
        _require(entries == sorted(entries) and all(item.issue_code in catalog_codes for item in frozen.exception_scope))
    if run.started_at_utc is not None:
        _require(utc(row.created_at_utc) <= utc(run.started_at_utc))
    if run.status in COMPLETED:
        # Match the sealed module set, never use the legacy checks_count as proof.
        modules = (scan.enabled_modules or "").split(",")
        _require(sorted(name.strip().upper() for name in modules) == frozen.modules)
    return frozen


def _execution(row, run: ScanRunStatus, expectation_row, frozen, issues):
    body = _canonical_payload(row)
    if row.schema_version == "bc-check-execution-partial-v1":
        execution = PartialCheckExecutionEvidence.model_validate(body)
        _require(run.status in COMPLETED and run.result_persisted_at_utc is not None and run.completed_at_utc is not None)
        stop = utc(run.result_persisted_at_utc)
        _require(stop <= utc(run.completed_at_utc) <= utc(row.created_at_utc))
    elif row.schema_version == "bc-check-failure-partial-v1":
        execution = FailedScanEvidence.model_validate(body)
        _require(run.status == "failed" and run.failed_at_utc is not None and expectation_row is not None)
        stop = utc(run.failed_at_utc)
        _require(stop <= utc(row.created_at_utc))
    else:
        raise InvalidFreeEvidence("Unsupported execution evidence schema.")
    _require(_encode(execution.model_dump(mode="json")) == row.payload_json)
    codes = [item.code for item in execution.checks]
    _require(codes == sorted(codes))
    catalog_codes = {code for code, _ in catalog_1_0_2_57()[2]}
    expected = {item.code: item.enabled for item in frozen.checks} if frozen else None
    # Successful sync binds observations to persisted issue rows. Failure sync
    # stores its own observations, without committing the worker's partial findings.
    counts = Counter(issue.code.strip().upper() for issue in issues)
    # A worker may sync directly from queued/preparing. The backend then
    # records its own run start during finalization, after BC's observations.
    accepted = expectation_row.created_at_utc if expectation_row else run.created_at_utc
    _require(utc(accepted) <= stop)
    if run.started_at_utc is not None:
        _require(utc(accepted) <= utc(run.started_at_utc) <= stop)
    for item in execution.checks:
        _require(item.code in catalog_codes and utc(accepted) <= utc(item.observed_at_utc) <= stop)
        if expected is not None:
            _require(expected[item.code] == (item.status != "SKIPPED"))
        if run.status in COMPLETED:
            _require(item.finding_count == counts[item.code])
    if expected is not None and run.status in COMPLETED:
        _require(set(counts) <= set(codes))
    return execution


def _check_counts(frozen, execution, run: ScanRunStatus | None) -> tuple[EvidenceStatus, CheckCounts]:
    expected = {item.code for item in frozen.checks if item.enabled} if frozen else None
    observations = {item.code: item.status for item in execution.checks} if execution else {}
    unknown = len(expected - observations.keys()) if expected is not None and execution is not None else None
    complete = unknown == 0 and run is not None and run.status == "completed"
    status = "complete" if complete else ("partial" if frozen or execution else "unavailable")
    totals = Counter(observations.values())

    def observed(*statuses: str, known_zero: bool = False) -> int | None:
        count = sum(totals[item] for item in statuses)
        return count if count or (complete and known_zero) else None

    # A complete successful run proves no selected checks failed or went
    # unexecuted. Disabled checks need not emit a SKIPPED observation.
    evidence = EvidenceStatus(
        status=status, expectation_schema=frozen.schema_version if frozen else None,
        execution_schema=execution.schema_version if execution else None,
        integrity="verified" if frozen or execution else "not_checked",
        catalog_version=frozen.catalog_version if frozen else None,
        methodology_version=frozen.methodology_version if frozen else None,
    )
    return evidence, CheckCounts(
        catalog_count=len(frozen.checks) if frozen else None,
        selected_count=len(expected) if expected is not None else None,
        started_count=None,
        completed_count=observed("PASS", "FINDINGS", "FAILED", known_zero=True),
        successful_count=observed("PASS", "FINDINGS", known_zero=True),
        skipped_count=observed("SKIPPED", known_zero=frozen is not None and all(item.enabled for item in frozen.checks)),
        failed_count=observed("FAILED", known_zero=True),
        not_executed_count=observed("NOT_EXECUTED", known_zero=True),
        not_applicable_count=None,
        unknown_count=unknown,
    )


def _read_auto_scope(db: Session, scan: Scan) -> AssessmentScopeSnapshot | None:
    scope = db.scalar(select(AssessmentScopeSnapshot).where(
        AssessmentScopeSnapshot.scan_id == scan.scan_id, AssessmentScopeSnapshot.state == "auto",
    ).order_by(AssessmentScopeSnapshot.version.desc()).limit(1))
    if scope is None:
        return None
    _require(scope.tenant_id == scan.tenant_id and scope.version >= 1 and scope.confirmed_at_utc is None)
    _require(scope.score_type == "preliminary" and 0 <= scope.score_value <= 100)
    _require(scope.source in {"usage_detection", "legacy_scan_contract"})
    modules = scope.modules
    _require(len(modules) == len(SUPPORTED_STANDARD_MODULES) == scope.supported_modules_count)
    _require({item.module_code for item in modules} == set(SUPPORTED_STANDARD_MODULES))
    _require(all(
        item.support_status == "supported" and item.decision == "inherit"
        and item.detection_status in {"active", "not_detected", "unknown"}
        and item.included_in_score == int(item.detection_status == "active")
        for item in modules
    ))
    _require(sum(item.included_in_score for item in modules) == scope.included_modules_count)
    _require(sum(item.detection_status == "unknown" for item in modules) == scope.unknown_modules_count)
    _require(all(0 <= item.module_score <= 100 for item in modules))
    if scope.source == "usage_detection" and scope.included_modules_count:
        included_scores = [item.module_score for item in modules if item.included_in_score]
        _require(scope.score_value == int(sum(included_scores) / len(included_scores) + 0.5))
    return scope


def load_bound_scan_evidence(db: Session, scan: Scan, *, tenant_id: str, company_id: str) -> BoundScanEvidence:
    """Check all stored observations for a caller-authorized scan."""
    try:
        company = canonical_company_id(company_id)
        _require(scan.tenant_id == tenant_id and canonical_company_id(scan.bc_company_id) == company)
        run = db.scalar(select(ScanRunStatus).where(ScanRunStatus.run_id == scan.scan_id))
        if run is not None:
            _require(run.tenant_id == tenant_id and run.status in VALID_STATUSES)
        expectation_row = db.get(ScanExpectationSnapshot, scan.scan_id)
        observation_row = db.get(ScanExecutionEvidence, scan.scan_id)
        for row in (expectation_row, observation_row):
            if row is not None:
                _require(run is not None and row.scan_id == scan.scan_id and row.tenant_id == tenant_id and row.company_id == company)
        issues = tuple(db.scalars(select(ScanIssueRecord).where(ScanIssueRecord.scan_id == scan.scan_id)))
        if observation_row is not None and run.status in COMPLETED:
            _require(run.result_persisted_at_utc is not None and scan.issues_count == len(issues))
        frozen = _expectation(expectation_row, scan, run, company) if expectation_row is not None else None
        execution = _execution(observation_row, run, expectation_row, frozen, issues) if observation_row is not None else None
        evidence, checks = _check_counts(frozen, execution, run)
        return BoundScanEvidence(scan, run, issues, _read_auto_scope(db, scan), frozen, evidence, checks)
    except (ValueError, TypeError) as exc:
        raise InvalidFreeEvidence("Stored Free evidence failed validation.") from exc
