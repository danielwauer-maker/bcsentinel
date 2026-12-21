from copy import deepcopy

import pytest

from app.routers.scans import _protect_free_sync_response
from app.services.free_live_evidence_service import classify_free_impact


@pytest.mark.parametrize(("values", "band", "quality"), [
    ([4999.99], "low", "derived"),
    ([5000], "medium", "derived"),
    ([25000], "high", "derived"),
    ([100000], "very_high", "derived"),
    ([2000, 3000], "medium", "derived"),
    ([0], None, "legacy_default"),
    ([None], None, "ambiguous"),
    ([-1], None, "ambiguous"),
    ([float("nan")], None, "ambiguous"),
    ([float("inf")], None, "ambiguous"),
])
def test_shared_impact_classifier(values, band, quality):
    result = classify_free_impact(values)
    assert result["value"] == band
    assert result["quality"] == quality


@pytest.fixture
def sync_response():
    return {
        "impact_band": classify_free_impact([5000]),
        "commercials": {"total_records": 10, "estimated_loss_eur": 5000,
                        "potential_saving_eur": 1000, "roi_eur": 900},
        "issues": [{"finding_id": "id", "code": "CHECK", "severity": "high",
                    "title": "Protected", "recommendation_preview": "Protected",
                    "estimated_impact_eur": 5000}],
    }


def test_free_sync_retains_only_reconciliation_fields(sync_response):
    result = _protect_free_sync_response(deepcopy(sync_response), "data_health_score")
    assert result["commercials"] == {"total_records": 10}
    assert result["issues"] == [{"finding_id": "id", "code": "CHECK", "severity": "high"}]
    assert result["impact_band"] == sync_response["impact_band"]


@pytest.mark.parametrize("mode", ["validation", "monitoring"])
def test_paid_sync_response_unchanged(sync_response, mode):
    assert _protect_free_sync_response(deepcopy(sync_response), mode) == sync_response
