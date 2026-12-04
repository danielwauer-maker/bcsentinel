from types import SimpleNamespace as NS
import pytest

from app.services import full_revision_scope as scope_service


def test_mapping_and_excluded_modules(monkeypatch):
    monkeypatch.setattr(scope_service, "included_module_codes", lambda _: {"inventory", "finance", "system"})
    issues = [NS(code="ITEMS_MISSING_CATEGORY", category="ITEM"),
              NS(code="VENDORS_MISSING_ADDRESS", category="VENDOR"),
              NS(code="CUSTOMER_LEDGER_OVERDUE_30", category="LEDGER"),
              NS(code="UNKNOWN", category="SYSTEM"),
              NS(code="ITEMS_NEGATIVE_INVENTORY", category="VENDOR")]
    selected = scope_service.select_revision_findings(object(), issues)
    assert [(issue.code, module) for issue, module in selected] == [
        ("ITEMS_MISSING_CATEGORY", "inventory"), ("CUSTOMER_LEDGER_OVERDUE_30", "finance")]


def test_duplicate_rejected_even_if_unrecognized(monkeypatch):
    monkeypatch.setattr(scope_service, "included_module_codes", lambda _: {"system"})
    with pytest.raises(ValueError, match="duplicate"):
        scope_service.select_revision_findings(object(), [NS(code="X", category="CUSTOM"), NS(code="X", category="CUSTOM")])
