"""Internal revision orchestration; this module does not authorize or publish."""
from sqlalchemy import select, text

from app.report_archive_models import FullReportRevision
from app.services.executive_report_v2_service import build_revision_executive_report
from app.services.full_report_render_service import build_full_render_vm_from_report
from app.services.full_revision_persistence import create_revision, read_revision, RevisionConflict
from app.services.full_revision_scope import load_revision_scope

ENVELOPE_VERSION = "full-revision-envelope-v1"


class RevisionReconciliationError(ValueError):
    """A revision must not persist or return unreconciled financial data."""


def create_full_revision(db, *, tenant, scan_id, scope_id, catalog_version,
                         catalog_sha256, created_by, idempotency_key):
    """Use a transaction-scoped lock; caller owns authorization and transaction."""
    scan, scope = load_revision_scope(db, tenant, scan_id, scope_id)
    if db.bind.dialect.name != "postgresql":
        raise ValueError("PostgreSQL required")
    # Serialize retries for the same key before generating timestamps or reports.
    lock_key = f"{tenant.tenant_id}\x1f{scan_id}\x1f{idempotency_key}"
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": lock_key})
    existing = db.scalar(select(FullReportRevision).where(
        FullReportRevision.tenant_id == tenant.tenant_id,
        FullReportRevision.scan_id == scan_id,
        FullReportRevision.idempotency_key == idempotency_key))
    if existing is not None:
        if (existing.company_id != scan.bc_company_id or existing.scope_snapshot_id != scope.id
                or existing.scope_version != scope.version or existing.catalog_version != catalog_version
                or existing.catalog_sha256 != catalog_sha256 or existing.created_by != created_by
                or existing.calculation_version != "full-category-01-preview-v1"
                or existing.contract_version != ENVELOPE_VERSION):
            raise RevisionConflict("Idempotency key already used for a different request")
        payload = read_revision(db, tenant_id=tenant.tenant_id, company_id=scan.bc_company_id,
                                scan_id=scan_id, revision_id=existing.revision_id)
        _validate_envelope(payload, scope.id, scope.version)
        return existing.revision_id
    report = build_revision_executive_report(db, tenant, scan_id, scope.id)
    vm = build_full_render_vm_from_report(db, tenant, scan, scope, report)
    payload = {"contract_version": ENVELOPE_VERSION, "scope_id": scope.id,
               "scope_version": scope.version, "executive": report.model_dump(mode="json"),
               "viewmodel": vm}
    _validate_envelope(payload, scope.id, scope.version)
    row, _ = create_revision(db, tenant_id=tenant.tenant_id, company_id=scan.bc_company_id,
        scan_id=scan_id, scope_snapshot_id=scope.id, scope_version=scope.version,
        calculation_version="full-category-01-preview-v1", catalog_version=catalog_version,
        catalog_sha256=catalog_sha256, contract_version=ENVELOPE_VERSION, payload=payload,
        created_by=created_by, idempotency_key=idempotency_key)
    return row.revision_id


def _validate_envelope(payload, scope_id, scope_version):
    if not isinstance(payload, dict) or payload.get("contract_version") != ENVELOPE_VERSION:
        raise ValueError("Invalid revision envelope")
    if payload.get("scope_id") != scope_id or payload.get("scope_version") != scope_version:
        raise ValueError("Invalid revision scope")
    report, vm = payload.get("executive"), payload.get("viewmodel")
    if not isinstance(report, dict) or not isinstance(vm, dict):
        raise ValueError("Invalid revision content")
    impact_model = vm.get("impactModel")
    if not isinstance(impact_model, dict) or impact_model.get("reconciliationStatus") != "backend_reconciled":
        raise RevisionReconciliationError("Revision impact reconciliation required")
    if (report.get("contract_version") != "executive-revision-v1"
            or vm.get("contractVersion") != "full-v6-revision-v1"
            or report.get("potential_saving_eur") is not None
            or vm.get("improvementPotentialEur") is not None
            or vm.get("validationBaseline", {}).get("potentialEur") is not None
            or report.get("issues_count") != vm.get("scope", {}).get("findingCount")
            or report.get("data_health_score") != vm.get("score", {}).get("value")
            or report.get("scan_id") != vm.get("meta", {}).get("scanId")
            or report.get("estimated_loss_eur") != vm.get("totalImpactEur")):
        raise ValueError("Inconsistent revision content")
    codes = [item.get("code") for item in report.get("all_findings", [])]
    vm_codes = [item.get("code") for item in vm.get("topFindings", []) + vm.get("appendix", [])]
    if len(codes) != len(set(codes)) or set(codes) != set(vm_codes) or len(codes) != len(vm_codes):
        raise ValueError("Inconsistent revision findings")


def read_full_revision(db, *, tenant_id, company_id, scan_id, revision_id):
    row = db.scalar(select(FullReportRevision).where(
        FullReportRevision.tenant_id == tenant_id, FullReportRevision.company_id == company_id,
        FullReportRevision.scan_id == scan_id, FullReportRevision.revision_id == revision_id))
    if row is None:
        return None
    if row.contract_version != ENVELOPE_VERSION or row.calculation_version != "full-category-01-preview-v1":
        raise ValueError("Unsupported revision version")
    payload = read_revision(db, tenant_id=tenant_id, company_id=company_id,
                            scan_id=scan_id, revision_id=revision_id)
    _validate_envelope(payload, row.scope_snapshot_id, row.scope_version)
    if payload["executive"].get("tenant_id") != tenant_id or payload["executive"].get("scan_id") != scan_id:
        raise ValueError("Invalid revision ownership")
    return payload
