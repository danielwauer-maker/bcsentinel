from decimal import Decimal
import re
from pathlib import Path

import pytest

from app.services.full_category_projection import (
    CATEGORY_MODULE, PROJECTION_VERSION, ProjectionFinding, project_categories,
    resolve_standard_module, standard_checks,
)

ITEMS = ["ITEMS_MISSING_CATEGORY", "ITEMS_MISSING_INVENTORY_POSTING",
         "ITEMS_NEGATIVE_INVENTORY", "ITEMS_WITHOUT_UNIT_COST",
         "ITEMS_WITHOUT_UNIT_PRICE", "ITEMS_WITHOUT_VENDOR_NO"]
VENDORS = ["VENDORS_MISSING_ADDRESS", "VENDORS_MISSING_BANK_ACCOUNT",
           "VENDORS_MISSING_CITY", "VENDORS_MISSING_EMAIL",
           "VENDORS_MISSING_PAYMENT_METHOD", "VENDORS_MISSING_PAYMENT_TERMS",
           "VENDORS_MISSING_PHONE", "VENDORS_MISSING_POST_CODE"]
LEDGERS = ["CUSTOMER_LEDGER_OVERDUE_30", "VENDOR_LEDGER_OVERDUE_30"]
ALL_MODULES = set(CATEGORY_MODULE.values())


@pytest.mark.parametrize("code,category,module", [
    *((code, "ITEM", "inventory") for code in ITEMS),
    *((code, "VENDOR", "purchasing") for code in VENDORS),
    *((code, "LEDGER", "finance") for code in LEDGERS),
])
def test_sixteen_contracts(code, category, module):
    assert resolve_standard_module(code, category) == module


def test_pinned_catalog_matches_all_199_registered_pairs():
    path = Path(__file__).resolve().parents[2] / "bc-extension/app/src/codeunits/DHScanCheckMgt.Codeunit.al"
    pairs = re.findall(r"\bAddCheck\('([^']+)',\s*'([^']+)'", path.read_text())
    assert len(pairs) == 199
    assert len(standard_checks()) == 199
    assert set(pairs) == {(code, value[0]) for code, value in standard_checks().items()}


@pytest.mark.parametrize("code,category", [
    ("EXTENSION", "FINANCE"), ("CUSTOM_VENDOR", "VENDOR"),
    (ITEMS[0], "Custom Finance Workflow"), (ITEMS[0], None),
    (ITEMS[0], "VENDOR"), ("", "SYSTEM"),
])
def test_unknown_or_conflicting_definition_fails_closed(code, category):
    assert resolve_standard_module(code, category) is None


def synthetic_findings():
    special = [(code, "ITEM", "610.00") for code in ITEMS]
    special += [(code, "VENDOR", "52.96" if index < 4 else "52.97")
                for index, code in enumerate(VENDORS)]
    special += [(code, "LEDGER", "571.20") for code in LEDGERS]
    used = {row[0] for row in special}
    ordinary = [(code, category, "55017.20" if index == 0 else "0")
                for index, (code, (category, _)) in enumerate(
                    (entry for entry in sorted(standard_checks().items()) if entry[0] not in used))
                if index < 79]
    return [ProjectionFinding(code, category, 1, Decimal(amount)) for code, category, amount in special + ordinary]


def test_synthetic_reprojection_counts_impact_and_confirmed_score():
    result = project_categories(synthetic_findings(), ALL_MODULES, 56)
    assert result.version == PROJECTION_VERSION
    assert len(result.findings) == result.affected_count == 95
    assert result.impact_eur == Decimal("60243.32")
    assert result.score == 56


@pytest.mark.parametrize("excluded,excluded_codes", [
    ("inventory", ITEMS), ("purchasing", VENDORS), ("finance", LEDGERS),
])
def test_excluded_module_removes_its_known_codes(excluded, excluded_codes):
    result = project_categories(synthetic_findings(), ALL_MODULES - {excluded}, 56)
    assert not ({f.code for f in result.findings} & set(excluded_codes))
    assert result.score == 56


def test_repeated_preview_is_deterministic_and_does_not_mutate_input():
    findings = synthetic_findings()
    before = list(findings)
    assert project_categories(findings, ALL_MODULES, 56) == project_categories(findings, ALL_MODULES, 56)
    assert findings == before


def test_duplicate_codes_and_invalid_scope_fail_closed():
    finding = synthetic_findings()[0]
    with pytest.raises(ValueError, match="Duplicate"):
        project_categories([finding, finding], ALL_MODULES, 56)
    with pytest.raises(ValueError, match="scope"):
        project_categories([finding], {"inventory"}, 56)
