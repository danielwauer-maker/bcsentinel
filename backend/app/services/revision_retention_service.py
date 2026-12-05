"""Fail-closed deletion preflights for immutable report revisions."""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.assessment_scope_models import AssessmentScopeSnapshot, ValidationScopeBinding
from app.exception_snapshot_models import ScanExceptionSnapshot, ScanExceptionSnapshotCapture
from app.models import Scan, Tenant, ScanExpectationSnapshot, ScanExecutionEvidence, ScanRecordIdentityEvidence
from app.report_archive_models import FullReportRevision, ReportArchive, ReportAccessGrant

PROTECTED = "REPORT_REVISION_RETENTION_PROTECTED"


def commit_scan_deletions(db):
    """Translate only the known scope-parent FK; preserve all other errors."""
    try:
        db.commit()
    except IntegrityError as exc:
        original = exc.orig
        constraint = getattr(getattr(original, "diag", None), "constraint_name", None)
        if getattr(original, "sqlstate", None) != "23503" or constraint != "assessment_scope_snapshots_scan_id_fkey":
            raise
        db.rollback()
        raise HTTPException(status_code=409, detail="SCAN_SCOPE_RETENTION_PROTECTED") from exc


def _deny_if_revision(db, *conditions):
    if db.scalar(select(FullReportRevision.revision_id).where(*conditions).limit(1)) is not None:
        raise HTTPException(status_code=409, detail=PROTECTED)


def protect_scan_deletion(db, tenant_id, scan_ids):
    ids = sorted(set(scan_ids))
    if not ids:
        return []
    # Lock parents before checking. PostgreSQL FK key-share locks prevent a
    # concurrent revision insert from passing the check/delete boundary.
    locked = db.scalars(select(Scan).where(Scan.tenant_id == tenant_id, Scan.scan_id.in_(ids))
                        .order_by(Scan.scan_id).with_for_update()).all()
    _deny_if_revision(db, FullReportRevision.tenant_id == tenant_id,
                      FullReportRevision.scan_id.in_(ids))
    # No approved lifecycle rule permits removing scope snapshots, even auto
    # snapshots, or their associated evidentiary records here.
    if db.scalar(select(AssessmentScopeSnapshot.id).where(
        AssessmentScopeSnapshot.tenant_id == tenant_id,
        AssessmentScopeSnapshot.scan_id.in_(ids)).limit(1)) is not None:
        raise HTTPException(status_code=409, detail="SCAN_SCOPE_RETENTION_PROTECTED")
    for model in (ReportArchive, ReportAccessGrant, ScanExpectationSnapshot,
                  ScanExecutionEvidence, ScanRecordIdentityEvidence,
                  ScanExceptionSnapshot, ScanExceptionSnapshotCapture):
        if db.scalar(select(model.scan_id).where(model.tenant_id == tenant_id,
            model.scan_id.in_(ids)).limit(1)) is not None:
            raise HTTPException(status_code=409, detail="SCAN_EVIDENCE_RETENTION_PROTECTED")
    if db.scalar(select(ValidationScopeBinding.id).where(
        ValidationScopeBinding.tenant_id == tenant_id,
        (ValidationScopeBinding.validation_scan_id.in_(ids) | ValidationScopeBinding.baseline_scan_id.in_(ids))).limit(1)) is not None:
        raise HTTPException(status_code=409, detail="SCAN_EVIDENCE_RETENTION_PROTECTED")
    return [scan.scan_id for scan in locked]


def protect_tenant_deletion(db, tenant_id):
    db.scalar(select(Tenant.tenant_id).where(Tenant.tenant_id == tenant_id).with_for_update())
    _deny_if_revision(db, FullReportRevision.tenant_id == tenant_id)
    scan_ids = db.scalars(select(Scan.scan_id).where(Scan.tenant_id == tenant_id)).all()
    protect_scan_deletion(db, tenant_id, scan_ids)


def protect_scope_deletion(db, tenant_id, scope_id):
    db.scalar(select(AssessmentScopeSnapshot.id).where(
        AssessmentScopeSnapshot.tenant_id == tenant_id,
        AssessmentScopeSnapshot.id == scope_id).with_for_update())
    _deny_if_revision(db, FullReportRevision.tenant_id == tenant_id,
                      FullReportRevision.scope_snapshot_id == scope_id)
