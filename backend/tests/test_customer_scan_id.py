import pytest
from app.services.customer_scan_id import customer_scan_id

@pytest.mark.parametrize("counter, expected", [
    ("000001", "001"), ("000999", "999"), ("001000", "1000"),
    ("999999", "999999"),
])
def test_generated_scan_id(counter, expected):
    technical = f"RUN_20261221_{counter}_" + "A" * 29
    assert customer_scan_id(technical) == f"RUN_20261221_{expected}"

@pytest.mark.parametrize("technical", [
    "", "legacy-scan", "RUN_20261221_001",
    "RUN_20261221_000000_" + "A" * 29,
    "RUN_20261221_000001_invalid",
])
def test_legacy_or_invalid_id_is_unchanged(technical):
    assert customer_scan_id(technical) == technical
