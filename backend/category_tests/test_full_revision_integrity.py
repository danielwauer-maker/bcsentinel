import pytest

from app.services.full_revision_integrity import canonical_payload, verified_payload


def test_deterministic_unicode_payload_round_trip():
    encoded, digest = canonical_payload({"z": "ä", "a": [1, 2]})
    assert (encoded, digest) == canonical_payload({"a": [1, 2], "z": "ä"})
    assert verified_payload(encoded, digest) == {"z": "ä", "a": [1, 2]}


def test_tampering_and_bad_digest_are_rejected():
    encoded, digest = canonical_payload({"score": 56})
    with pytest.raises(ValueError):
        verified_payload(encoded.replace("56", "55"), digest)
    with pytest.raises(ValueError):
        verified_payload(encoded, "bad")


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_values_are_rejected(value):
    with pytest.raises(ValueError):
        canonical_payload({"score": value})


def test_non_object_rejected():
    with pytest.raises(ValueError):
        canonical_payload([])
