from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Scan, Tenant
from app.routers.membership_admin import _tenant_user_principal
from app.security.tenant import load_authenticated_tenant
from app.services.assessment_scope_service import confirm_scope, get_latest_scope, get_or_create_auto_scope, serialize_scope
from app.services.entitlement_guard_service import get_tenant_features

router = APIRouter(prefix="/scans", tags=["assessment-scope"])


class ConfirmScopeRequest(BaseModel):
    decisions: dict[str, str] = Field(default_factory=dict)


def _load_scan(db, scan_id: str, tenant_id: str) -> Scan:
    scan = db.scalar(select(Scan).where(Scan.scan_id == scan_id))
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan not found.")
    if scan.tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="Scan does not belong to authenticated tenant.")
    return scan


def _resolve_tenant(
    db,
    *,
    authorization: str | None,
    tenant_id_header: str | None,
    api_token_header: str | None,
) -> Tenant:
    if authorization:
        _, tenant_id, _ = _tenant_user_principal(authorization)
        tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == tenant_id))
        if tenant is None:
            raise HTTPException(status_code=404, detail="Tenant not found.")
        return tenant

    if tenant_id_header and api_token_header:
        return load_authenticated_tenant(db, tenant_id_header, api_token_header)

    raise HTTPException(status_code=401, detail="Tenant authentication required.")


def _has_full_assessment(db, tenant: Tenant) -> bool:
    from app.core.settings import settings
    if settings.ACCESS_MODEL_V2_ENABLED:
        # A free scan slot or an unused scan credit is NOT paid visibility.
        # License feature flags alone must not unlock scope edit details.
        from app.services.product_license_service import build_product_access_snapshot
        return bool(build_product_access_snapshot(db, tenant)["premium_active"])
    # Legacy entitlement behavior retained until the explicit v2 rollout.
    return "executive_report" in get_tenant_features(db, tenant)


@router.get("/{scan_id}/report-preflight")
def report_preflight(
    scan_id: str,
    authorization: str | None = Header(default=None, alias="Authorization"),
    tenant_id_header: str | None = Header(default=None, alias="X-Tenant-Id"),
    api_token_header: str | None = Header(default=None, alias="X-Api-Token"),
) -> dict:
    """Read-only evidence checklist. Does not create scopes, archives or grants.

    A successful preflight does NOT imply report rendering succeeded. The
    report endpoint remains the final authority for entitlement and integrity.
    """
    from app.core.settings import settings
    from app.models import TenantScanCredit
    from app.services.assessment_scope_service import get_latest_confirmed_scope
    from app.services.product_license_service import (
        PRODUCT_VALIDATION_CHECK, build_product_access_snapshot,
    )
    from app.services.report_archive_service import full_scan_blocker, has_paid_full_access, require_report_company
    from app.services.validation_comparison_v2_service import choose_validation_references
    with SessionLocal() as db:
        tenant = _resolve_tenant(
            db, authorization=authorization,
            tenant_id_header=tenant_id_header,
            api_token_header=api_token_header,
        )
        scan = _load_scan(db, scan_id, tenant.tenant_id)
        access = build_product_access_snapshot(db, tenant)
        latest_scope = get_latest_scope(db, scan_id)
        confirmed = get_latest_confirmed_scope(db, scan_id)
        validation_credit = db.scalar(select(TenantScanCredit.id).where(
            TenantScanCredit.tenant_id == tenant.tenant_id,
            TenantScanCredit.product_code == PRODUCT_VALIDATION_CHECK,
            TenantScanCredit.status == "consumed",
            TenantScanCredit.consumed_scan_id == scan_id,
        ).limit(1))
        missing: list[str] = []
        original_free_scan = None
        if settings.ACCESS_MODEL_V2_ENABLED:
            from app.services.product_license_service import is_original_free_scan
            # Completion, persisted scan result and first-Free provenance are
            # all required before accepting this scan as the immutable baseline.
            original_free_scan = is_original_free_scan(db, tenant.tenant_id, scan.scan_id)
            if not original_free_scan:
                missing.append("original_completed_free_scan_missing")
        try:
            verified_company_id = require_report_company(tenant, scan)
        except HTTPException:
            verified_company_id = None
        if verified_company_id is None:
            missing.append("verified_company_missing")
        if str(scan.lcy_code or "").upper() != "EUR":
            missing.append("verified_eur_currency_missing")
        if latest_scope is None:
            missing.append("scope_snapshot_missing")
        if confirmed is None:
            missing.append("confirmed_scope_missing")
        if validation_credit is not None and not settings.ACCESS_MODEL_V2_ENABLED:
            missing.append("full_report_not_valid_for_validation_scan")
        if not access["premium_active"]:
            missing.append("premium_access_inactive")
        full_reason = full_scan_blocker(db, tenant, scan)
        if full_reason is None:
            if not has_paid_full_access(db, tenant):
                full_reason = "FULL_ACCESS_INACTIVE"
            elif verified_company_id is None:
                full_reason = "SCAN_COMPANY_NOT_VERIFIED"
            elif scan.lcy_code != "EUR":
                full_reason = "SCAN_CURRENCY_NOT_VERIFIED"
            elif confirmed is None or confirmed.confirmed_at_utc is None or confirmed.included_modules_count < 1:
                full_reason = "ASSESSMENT_SCOPE_NOT_CONFIRMED"

        # A confirmed scope alone does not establish that the Full artifact exists.
        from app.report_archive_models import ReportArchive
        full_archive_available = False
        if full_reason is None:
            full_archive_available = db.scalar(select(ReportArchive.id).where(
                ReportArchive.tenant_id == tenant.tenant_id,
                ReportArchive.company_id == verified_company_id,
                ReportArchive.scan_id == scan_id,
                ReportArchive.variant == "full",
            ).limit(1)) is not None

        comparison = None
        if settings.ACCESS_MODEL_V2_ENABLED and latest_scope is not None:
            try:
                references = choose_validation_references(db, tenant, scan)
                comparison = {
                    "previous_scan_id": references.previous.scan_id,
                    "initial_baseline_scan_id": references.initial.scan_id,
                    "initial_baseline_scope_version": references.scope_version,
                }
            except HTTPException:
                # No automatic confirmation or guessed baseline: detailed
                # validation diagnostics belong to the report workflow.
                comparison = None

        return {
            "scan_id": scan_id,
            "preflight_only": True,
            "original_free_scan": original_free_scan,
            "premium_active": bool(access["premium_active"]),
            "scope_state": latest_scope.state if latest_scope is not None else "missing",
            "confirmed_scope_version": confirmed.version if confirmed is not None else None,
            "company_bound": verified_company_id is not None,
            "company_id": verified_company_id,
            "eur_currency_verified": str(scan.lcy_code or "").upper() == "EUR",
            "is_validation_credit_scan": validation_credit is not None,
            "missing_prerequisites": missing,
            "full_report_reason": full_reason,
            # Readiness is scan-bound, not a reusable detail-access grant.
            "full_report_preflight_ready": full_reason is None,
            "full_archive_available": full_archive_available,
            "validation_comparison": comparison,
        }


@router.get("/{scan_id}/assessment-scope")
def assessment_scope(
    scan_id: str,
    authorization: str | None = Header(default=None, alias="Authorization"),
    tenant_id_header: str | None = Header(default=None, alias="X-Tenant-Id"),
    api_token_header: str | None = Header(default=None, alias="X-Api-Token"),
) -> dict:
    with SessionLocal() as db:
        tenant = _resolve_tenant(
            db,
            authorization=authorization,
            tenant_id_header=tenant_id_header,
            api_token_header=api_token_header,
        )
        scan = _load_scan(db, scan_id, tenant.tenant_id)
        scope = get_latest_scope(db, scan_id) or get_or_create_auto_scope(db, scan)
        # Free/Quick may consume the scope summary but never receive module-level
        # edit data. Full Assessment receives the module list for confirmation.
        include_modules = _has_full_assessment(db, tenant)
        from app.core.settings import settings
        if include_modules and settings.ACCESS_MODEL_V2_ENABLED:
            from app.services.report_archive_service import full_scan_blocker, require_report_company
            include_modules = full_scan_blocker(db, tenant, scan) is None and scan.lcy_code == "EUR"
            if include_modules:
                try:
                    require_report_company(tenant, scan)
                except HTTPException:
                    include_modules = False
        return serialize_scope(scope, include_modules=include_modules)


@router.post("/{scan_id}/assessment-scope/confirm")
def confirm_assessment_scope(
    scan_id: str,
    payload: ConfirmScopeRequest,
    authorization: str | None = Header(default=None, alias="Authorization"),
    tenant_id_header: str | None = Header(default=None, alias="X-Tenant-Id"),
    api_token_header: str | None = Header(default=None, alias="X-Api-Token"),
) -> dict:
    with SessionLocal() as db:
        tenant = _resolve_tenant(
            db,
            authorization=authorization,
            tenant_id_header=tenant_id_header,
            api_token_header=api_token_header,
        )
        if not _has_full_assessment(db, tenant):
            raise HTTPException(status_code=403, detail="Scope confirmation requires an active Full Assessment.")
        scan = _load_scan(db, scan_id, tenant.tenant_id)
        from app.core.settings import settings
        from app.services.report_archive_service import full_scan_blocker, require_report_company
        if settings.ACCESS_MODEL_V2_ENABLED:
            # Serialize competing confirmations for this scan on PostgreSQL;
            # otherwise concurrent requests could each create a new baseline.
            scan = db.scalar(
                select(Scan).where(
                    Scan.tenant_id == tenant.tenant_id,
                    Scan.scan_id == scan_id,
                ).with_for_update()
            )
            if scan is None:
                raise HTTPException(status_code=404, detail="Scan not found.")
            # The original completed Free scan is the Full Assessment baseline.
            # Validation/Monitoring scans must not be relabelled as baselines.
        blocker = full_scan_blocker(db, tenant, scan, require_baseline=settings.ACCESS_MODEL_V2_ENABLED)
        if blocker is not None:
            raise HTTPException(status_code=409, detail=blocker)
        if settings.ACCESS_MODEL_V2_ENABLED:
            from app.services.assessment_scope_service import get_latest_confirmed_scope
            require_report_company(tenant, scan)
            if scan.lcy_code != "EUR":
                raise HTTPException(status_code=409, detail="SCAN_CURRENCY_NOT_VERIFIED")
            confirmed = get_latest_confirmed_scope(db, scan.scan_id)
            if confirmed is not None:
                # Do not allow later re-confirmations to rewrite the original
                # historical baseline used by Validation comparisons.
                if payload.decisions:
                    raise HTTPException(
                        status_code=409,
                        detail="Full Assessment baseline is already confirmed and immutable.",
                    )
                return serialize_scope(confirmed, include_modules=True)
        scope = confirm_scope(db, scan, payload.decisions)
        return serialize_scope(scope, include_modules=True)


@router.get("/{scan_id}/full-findings")
def full_findings(
    scan_id: str,
    authorization: str | None = Header(default=None, alias="Authorization"),
    tenant_id_header: str | None = Header(default=None, alias="X-Tenant-Id"),
    api_token_header: str | None = Header(default=None, alias="X-Api-Token"),
) -> dict:
    """Read the confirmed Full artifact, never unlock the original Free payload."""
    import hashlib
    import json
    from app.core.settings import settings
    from app.report_archive_models import ReportArchive
    from app.services.report_archive_service import full_scan_blocker, has_paid_full_access, require_report_company
    from app.services.tenant_access_service import enforce_tenant_is_active

    if not settings.ACCESS_MODEL_V2_ENABLED:
        raise HTTPException(status_code=404, detail="Full findings unavailable.")
    with SessionLocal() as db:
        tenant = _resolve_tenant(db, authorization=authorization,
                                 tenant_id_header=tenant_id_header, api_token_header=api_token_header)
        enforce_tenant_is_active(db, tenant.tenant_id)
        scan = _load_scan(db, scan_id, tenant.tenant_id)
        if not has_paid_full_access(db, tenant):
            raise HTTPException(status_code=403, detail="FULL_ACCESS_INACTIVE")
        company_id = require_report_company(tenant, scan)
        blocker = full_scan_blocker(db, tenant, scan)
        if blocker is not None:
            raise HTTPException(status_code=409, detail=blocker)
        if scan.lcy_code != "EUR":
            raise HTTPException(status_code=409, detail="SCAN_CURRENCY_NOT_VERIFIED")
        archive = db.scalar(select(ReportArchive).where(
            ReportArchive.tenant_id == tenant.tenant_id,
            ReportArchive.company_id == company_id,
            ReportArchive.scan_id == scan_id,
            ReportArchive.variant == "full",
        ))
        if archive is None:
            raise HTTPException(status_code=409, detail="REPORT_ARCHIVE_UNAVAILABLE")
        if hashlib.sha256(archive.payload_json.encode("utf-8")).hexdigest() != archive.sha256:
            raise HTTPException(status_code=409, detail="REPORT_ARCHIVE_UNAVAILABLE")
        envelope = json.loads(archive.payload_json)
        if (envelope.get("tenant_id"), envelope.get("company_id"), envelope.get("scan_id"),
                envelope.get("variant")) != (tenant.tenant_id, company_id, scan_id, "full"):
            raise HTTPException(status_code=409, detail="REPORT_ARCHIVE_UNAVAILABLE")
        findings = envelope.get("report", {}).get("all_findings")
        if not isinstance(findings, list):
            raise HTTPException(status_code=409, detail="REPORT_ARCHIVE_UNAVAILABLE")
        return {"scan_id": scan_id, "company_id": company_id, "variant": "full",
                "archive_sha256": archive.sha256, "findings": findings}
