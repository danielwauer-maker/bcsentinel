"""Pure, opt-in category projection; not an issued or archived report.

No endpoint uses this module. Issuance requires a separately designed revision
identity, immutable storage and the existing authorization checks.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from types import MappingProxyType
from typing import Mapping
from typing import Iterable

from app.services.scan_catalog_contract import catalog_1_0_2_57

PROJECTION_VERSION = "full-category-01-preview-v1"

# These are business ownership mappings, not scan-execution module mappings.
# LEDGER is finance (receivables/payables aging); customer and vendor master
# data belong to CRM and purchasing respectively.
CATEGORY_MODULE = {
    "CUSTOMER": "crm", "VENDOR": "purchasing", "LEDGER": "finance",
    "ITEM": "inventory", "PURCHASE": "purchasing", "JOB": "jobs",
    "SYSTEM": "system", "FINANCE": "finance", "SALES": "sales",
    "INVENTORY": "inventory", "CRM": "crm", "MANUFACTURING": "manufacturing",
    "SERVICE": "service", "HR": "hr",
}


@lru_cache(maxsize=1)
def standard_checks() -> Mapping[str, tuple[str, str]]:
    _, _, checks = catalog_1_0_2_57()
    result = {}
    for code, category in checks:
        if code in result or category not in CATEGORY_MODULE:
            raise ValueError("Ambiguous or unsupported pinned catalog")
        result[code] = (category, CATEGORY_MODULE[category])
    return MappingProxyType(result)


def resolve_standard_module(code: str, original_category: str | None) -> str | None:
    """Require both a pinned code and its exact original BC category.

    Unknown, custom, missing or conflicting metadata is fail-closed. A code is
    not proof of provenance if an extension can forge the same code/category.
    """
    definition = standard_checks().get(code)
    if definition is None or (original_category or "").strip().upper() != definition[0]:
        return None
    return definition[1]


@dataclass(frozen=True)
class ProjectionFinding:
    code: str
    category: str | None
    affected_count: int
    impact_eur: Decimal


@dataclass(frozen=True)
class CategoryPreview:
    version: str
    score: int
    findings: tuple[ProjectionFinding, ...]
    affected_count: int
    impact_eur: Decimal


def project_categories(findings: Iterable[ProjectionFinding], included_modules: set[str], confirmed_score: int) -> CategoryPreview:
    """Build an ephemeral preview only; never persists or issues a report."""
    if not isinstance(confirmed_score, int) or not 0 <= confirmed_score <= 100:
        raise ValueError("A confirmed scope score is required")
    if "system" not in included_modules or not included_modules <= set(CATEGORY_MODULE.values()):
        raise ValueError("Invalid confirmed module scope")
    seen = set()
    selected = []
    for finding in findings:
        if finding.code in seen:
            raise ValueError("Duplicate finding code")
        seen.add(finding.code)
        try:
            amount = Decimal(str(finding.impact_eur))
        except InvalidOperation as exc:
            raise ValueError("Invalid impact") from exc
        if not amount.is_finite() or amount < 0 or finding.affected_count < 0:
            raise ValueError("Invalid finding values")
        module = resolve_standard_module(finding.code, finding.category)
        if module in included_modules:
            selected.append(finding)
    return CategoryPreview(
        PROJECTION_VERSION, confirmed_score, tuple(selected),
        sum(f.affected_count for f in selected),
        sum((Decimal(str(f.impact_eur)) for f in selected), Decimal("0")),
    )
