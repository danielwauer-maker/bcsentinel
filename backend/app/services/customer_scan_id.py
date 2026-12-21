"""Customer-facing scan labels. Never use these for lookup or authorization."""
import re

_GENERATED_ID = re.compile(r"RUN_([0-9]{8})_([0-9]{6})_([0-9A-Fa-f]{29})", re.ASCII)

def customer_scan_id(technical_id: str) -> str:
    match = _GENERATED_ID.fullmatch(technical_id)
    if match is None:
        return technical_id
    counter = int(match.group(2))
    if counter < 1:
        return technical_id
    return f"RUN_{match.group(1)}_{counter:03d}"
