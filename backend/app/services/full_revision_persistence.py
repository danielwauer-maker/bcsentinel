"""Internal persistence only. Callers must enforce authorization separately."""
from datetime import datetime, timezone
import hashlib
import re
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.assessment_scope_models import AssessmentScopeSnapshot
from app.models import Scan, Tenant
from app.report_archive_models import FullReportRevision
from app.services.full_revision_integrity import canonical_payload, verified_payload


class RevisionConflict(ValueError):
    pass


def create_revision(db, *, tenant_id, company_id, scan_id, scope_snapshot_id,
                    scope_version, calculation_version, catalog_version,
                    catalog_sha256, contract_version, payload, created_by,
                    idempotency_key):
    """Insert within caller's transaction; caller controls commit/rollback."""
    fields = (tenant_id, company_id, scan_id, calculation_version, catalog_version,
              contract_version, created_by, idempotency_key)
    limits = (50, 64, 50, 80, 80, 80, 200, 200)
    if any(not isinstance(x, str) or not x.strip() or len(x) > limit
           for x, limit in zip(fields, limits)):
        raise ValueError("Invalid revision metadata")
    if not isinstance(scope_version, int) or scope_version < 1 or not isinstance(scope_snapshot_id, int):
        raise ValueError("Invalid scope")
    if not isinstance(catalog_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", catalog_sha256):
        raise ValueError("Invalid catalog hash")
    encoded, payload_hash = canonical_payload(payload)
    fingerprint_text, _ = canonical_payload(dict(
        tenant_id=tenant_id, company_id=company_id, scan_id=scan_id,
        scope_snapshot_id=scope_snapshot_id, scope_version=scope_version,
        calculation_version=calculation_version, catalog_version=catalog_version,
        catalog_sha256=catalog_sha256, contract_version=contract_version,
        created_by=created_by, payload=payload))
    fingerprint = hashlib.sha256(fingerprint_text.encode("utf-8")).hexdigest()
    binding = db.execute(select(Scan.scan_id).join(Tenant, Tenant.tenant_id == Scan.tenant_id)
        .join(AssessmentScopeSnapshot, AssessmentScopeSnapshot.scan_id == Scan.scan_id)
        .where(Scan.scan_id == scan_id, Scan.tenant_id == tenant_id,
               Tenant.bc_company_id == company_id, Scan.bc_company_id == company_id,
               AssessmentScopeSnapshot.tenant_id == tenant_id,
               AssessmentScopeSnapshot.id == scope_snapshot_id,
               AssessmentScopeSnapshot.version == scope_version,
               AssessmentScopeSnapshot.state == "confirmed",
               AssessmentScopeSnapshot.confirmed_at_utc.is_not(None))).first()
    if binding is None:
        raise ValueError("Invalid revision binding")
    values = dict(revision_id=str(uuid4()), tenant_id=tenant_id, company_id=company_id,
                  scan_id=scan_id, scope_snapshot_id=scope_snapshot_id, scope_version=scope_version,
                  calculation_version=calculation_version, catalog_version=catalog_version,
                  catalog_sha256=catalog_sha256, contract_version=contract_version,
                  payload_json=encoded, payload_sha256=payload_hash,
                  created_at_utc=datetime.now(timezone.utc), created_by=created_by,
                  idempotency_key=idempotency_key, request_fingerprint=fingerprint)
    stmt = insert(FullReportRevision).values(**values).on_conflict_do_nothing(
        constraint="uq_full_revision_request").returning(FullReportRevision.revision_id)
    revision_id = db.execute(stmt).scalar_one_or_none()
    row = db.scalar(select(FullReportRevision).where(
        FullReportRevision.tenant_id == tenant_id, FullReportRevision.scan_id == scan_id,
        FullReportRevision.idempotency_key == idempotency_key))
    if row is None:
        raise RuntimeError("Revision conflict not visible; retry transaction")
    if row.request_fingerprint != fingerprint:
        raise RevisionConflict("Idempotency key already used for a different request")
    verified_payload(row.payload_json, row.payload_sha256)
    return row, revision_id is not None


def read_revision(db, *, tenant_id, company_id, scan_id, revision_id):
    row = db.scalar(select(FullReportRevision).where(
        FullReportRevision.tenant_id == tenant_id, FullReportRevision.company_id == company_id,
        FullReportRevision.scan_id == scan_id, FullReportRevision.revision_id == revision_id))
    if row is None:
        return None
    return verified_payload(row.payload_json, row.payload_sha256)
