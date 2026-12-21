"""Aggregate-only response for the versioned Free evidence endpoint."""

from datetime import datetime
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")
Count = Annotated[int, Field(ge=0)]
Score = Annotated[int, Field(ge=0, le=100)]
Quality = Literal["authoritative", "derived", "unavailable", "ambiguous", "legacy_default"]
Severity = Literal["critical", "high", "medium", "low", "info"]
ImpactBand = Literal["low", "medium", "high", "very_high"]
Coverage = Literal["complete", "partial", "unavailable"]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Metric(ContractModel, Generic[T]):
    value: T | None
    quality: Quality
    source: str | None
    calculation_version: str | None


class EvidenceIdentity(ContractModel):
    tenant_id: str
    company_id: str
    scan_id: str


class EvidenceStatus(ContractModel):
    status: Coverage
    expectation_schema: Literal["bc-scan-expectation-v1", "bc-scan-expectation-v2"] | None
    execution_schema: Literal["bc-check-execution-partial-v1", "bc-check-failure-partial-v1"] | None
    integrity: Literal["verified", "not_checked"]
    catalog_version: str | None
    methodology_version: str | None


class CheckCounts(ContractModel):
    catalog_count: Count | None
    selected_count: Count | None
    started_count: Count | None
    completed_count: Count | None
    successful_count: Count | None
    skipped_count: Count | None
    failed_count: Count | None
    not_executed_count: Count | None
    not_applicable_count: Count | None
    unknown_count: Count | None


class ModuleEvidence(ContractModel):
    code: str
    enabled_for_scan: Metric[bool]
    usage: Metric[Literal["active", "not_detected", "unknown"]]
    included_in_auto_score: Metric[bool]


class AutoScopeEvidence(ContractModel):
    kind: Literal["auto", "unknown"]
    snapshot_id: int | None
    snapshot_version: int | None
    source: Literal["usage_detection", "legacy_scan_contract"] | None
    modules: list[ModuleEvidence] | None


class SeverityCounts(ContractModel):
    critical: Count
    high: Count
    medium: Count
    low: Count
    info: Count


class RiskArea(ContractModel):
    area: str
    finding_count: Count
    highest_severity: Severity
    affected_occurrences: Count


class FreeMetrics(ContractModel):
    data_health_score: Metric[Score]
    auto_scope_score: Metric[Score]
    finding_count: Metric[Count]
    severity: Metric[SeverityCounts]
    records_profiled: Metric[Count]
    affected_occurrences: Metric[Count]
    risk_areas: Metric[list[RiskArea]]
    impact_band: Metric[ImpactBand]


class TestDataEvidence(ContractModel):
    status: Literal["unknown"] = "unknown"
    quality: Literal["unavailable"] = "unavailable"


class FreeLiveEvidence(ContractModel):
    contract_version: Literal["free-live-evidence-v2"] = "free-live-evidence-v2"
    identity: EvidenceIdentity
    scan_status: Metric[str]
    scan_time_utc: Metric[datetime]
    company_label: Metric[str]
    environment_label: Metric[str]
    evidence: EvidenceStatus
    checks: CheckCounts
    scope: AutoScopeEvidence
    metrics: FreeMetrics
    test_data: TestDataEvidence
