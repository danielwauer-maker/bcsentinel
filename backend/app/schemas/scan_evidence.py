"""BC evidence wire schemas shared by ingest and read-side validation."""
from datetime import datetime, timedelta
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError


class CheckExecutionObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=50, pattern=r"^[A-Z0-9_]+$")
    status: Literal["PASS", "FINDINGS", "SKIPPED"]
    finding_count: int = Field(ge=0, le=100000)
    observed_at_utc: datetime

    @model_validator(mode="after")
    def validate_observation(self):
        if self.observed_at_utc.utcoffset() != timedelta(0):
            raise PydanticCustomError("evidence_timezone", "observed_at_utc must be UTC")
        if (self.status == "FINDINGS") != (self.finding_count > 0):
            raise PydanticCustomError("evidence_count", "finding count does not match status")
        return self


class PartialCheckExecutionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["bc-check-execution-partial-v1"]
    checks: list[CheckExecutionObservation] = Field(max_length=1500)

    @model_validator(mode="after")
    def unique_codes(self):
        if len({item.code for item in self.checks}) != len(self.checks):
            raise PydanticCustomError("evidence_duplicate", "duplicate check code")
        return self


class ExpectedCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=50, pattern=r"^[A-Z0-9_]+$")
    module: str = Field(min_length=1, max_length=100, pattern=r"^[A-Z0-9_]+$")
    enabled: bool


class ExpectedException(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry_no: int = Field(gt=0)
    table_id: int = Field(gt=0)
    record_system_id: UUID
    issue_code: str = Field(min_length=1, max_length=50, pattern=r"^[A-Z0-9_]+$")

    @model_validator(mode="after")
    def valid_record(self):
        if self.record_system_id.int == 0:
            raise PydanticCustomError("scope_record", "record SystemId must be nonzero")
        return self


class ScanStartExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["bc-scan-expectation-v1", "bc-scan-expectation-v2"]
    methodology_version: str = Field(min_length=1, max_length=80)
    catalog_version: str = Field(min_length=1, max_length=80)
    company_id: str = Field(min_length=1, max_length=64)
    environment: str = Field(min_length=1, max_length=100)
    currency: str = Field(min_length=1, max_length=10)
    modules: list[str] = Field(min_length=1, max_length=100)
    checks: list[ExpectedCheck] = Field(min_length=1, max_length=1500)
    exception_scope: Optional[list[ExpectedException]] = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_sets(self):
        if len({check.code for check in self.checks}) != len(self.checks):
            raise PydanticCustomError("expectation_duplicate", "duplicate expected check")
        if any(not module.strip() or module != module.strip().upper() for module in self.modules) or len(set(self.modules)) != len(self.modules):
            raise PydanticCustomError("expectation_modules", "invalid or duplicate module")
        if not self.methodology_version.strip() or not self.catalog_version.strip() or not self.environment.strip():
            raise PydanticCustomError("expectation_metadata", "expectation metadata must be nonempty")
        if self.schema_version == "bc-scan-expectation-v2" and self.exception_scope is None:
            raise PydanticCustomError("expectation_scope", "exception scope is required for v2")
        if self.schema_version == "bc-scan-expectation-v1" and self.exception_scope is not None:
            raise PydanticCustomError("expectation_scope", "exception scope requires v2")
        if self.exception_scope is not None and len({item.entry_no for item in self.exception_scope}) != len(self.exception_scope):
            raise PydanticCustomError("expectation_scope", "duplicate exception entry")
        return self


class FailedCheckObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=50, pattern=r"^[A-Z0-9_]+$")
    status: Literal["PASS", "FINDINGS", "SKIPPED", "FAILED", "NOT_EXECUTED"]
    finding_count: int = Field(ge=0, le=100000)
    observed_at_utc: datetime

    @model_validator(mode="after")
    def validate_observation(self):
        if self.observed_at_utc.utcoffset() != timedelta(0):
            raise PydanticCustomError("evidence_timezone", "observed_at_utc must be UTC")
        if self.status in {"PASS", "SKIPPED", "NOT_EXECUTED"} and self.finding_count != 0:
            raise PydanticCustomError("evidence_count", "finding count does not match status")
        if self.status == "FINDINGS" and self.finding_count == 0:
            raise PydanticCustomError("evidence_count", "finding count does not match status")
        return self


class FailedScanEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["bc-check-failure-partial-v1"]
    checks: list[FailedCheckObservation] = Field(max_length=1500)

    @model_validator(mode="after")
    def unique_codes(self):
        if len({item.code for item in self.checks}) != len(self.checks):
            raise PydanticCustomError("evidence_duplicate", "duplicate check code")
        return self
