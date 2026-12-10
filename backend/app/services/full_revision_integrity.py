"""Serialization primitives for future full report revision persistence.

This module does not store or issue reports and does not authorize callers.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re


def canonical_payload(payload: dict) -> tuple[str, str]:
    """Return deterministic UTF-8 JSON text and its SHA-256 digest."""
    if not isinstance(payload, dict):
        raise ValueError("Report payload must be an object")
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False)
    return encoded, hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def verified_payload(encoded: str, expected_hash: str) -> dict:
    """Verify stored bytes before decoding; never regenerate a report."""
    if not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        raise ValueError("Invalid payload hash")
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    if not hmac.compare_digest(digest, expected_hash):
        raise ValueError("Payload integrity check failed")
    try:
        payload = json.loads(encoded, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid stored report payload") from exc
    if not isinstance(payload, dict):
        raise ValueError("Report payload must be an object")
    return payload
