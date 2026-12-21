"""Presentation lifecycle only; callers must authorize the actor before use."""
from datetime import datetime, timezone

from sqlalchemy import select

from app.models import Scan, ScanRunStatus
from app.services.admin_audit_service import log_admin_event
from app.services.scan_company_service import canonical_company_id
from app.services.scan_status_service import TERMINAL_STATUSES


class ScanArchiveError(ValueError):
    pass


def set_scan_archived(db, *, tenant_id: str, company_id: str, scan_id: str,
                      archived: bool, actor: str, reason: str) -> Scan:
    """Lock scan then run; caller commits state and audit event together.

    Actor must be supplied by a trusted authorization layer, never a request body.
    Archive state does not affect entitlement, validity or report references.
    """
    actor = actor.strip()
    reason = reason.strip()
    if not actor or len(actor) > 120 or not reason or len(reason) > 250:
        raise ScanArchiveError("archive_actor_or_reason_invalid")
    try:
        company = canonical_company_id(company_id)
    except ValueError as exc:
        raise ScanArchiveError("scan_company_unverified") from exc
    scan = db.scalar(select(Scan).where(
        Scan.tenant_id == tenant_id, Scan.scan_id == scan_id
    ).with_for_update())
    if scan is None:
        raise ScanArchiveError("scan_not_found")
    try:
        bound = canonical_company_id(scan.bc_company_id)
    except ValueError as exc:
        raise ScanArchiveError("scan_company_unverified") from exc
    if bound != company:
        raise ScanArchiveError("scan_not_found")
    run = db.scalar(select(ScanRunStatus).where(
        ScanRunStatus.tenant_id == tenant_id, ScanRunStatus.run_id == scan_id
    ).with_for_update())
    if run is None or run.status not in TERMINAL_STATUSES:
        raise ScanArchiveError("scan_terminal_state_unverified")
    if run.status in {"completed", "completed_with_warnings"} and run.result_persisted_at_utc is None:
        raise ScanArchiveError("scan_result_not_persisted")
    if (scan.archived_at_utc is not None) == archived:
        return scan
    previous = {
        "archived_at_utc": scan.archived_at_utc.isoformat() if scan.archived_at_utc else None,
        "archived_by": scan.archived_by,
        "archive_reason": scan.archive_reason,
    }
    scan.archived_at_utc = datetime.now(timezone.utc) if archived else None
    scan.archived_by = actor if archived else None
    scan.archive_reason = reason if archived else None
    log_admin_event(db, admin_username=actor,
                    action="scan_archived" if archived else "scan_restored",
                    target_type="scan", target_id=scan_id,
                    details={"tenant_id": tenant_id, "company_id": company,
                             "reason": reason, "previous": previous})
    db.flush()
    return scan
