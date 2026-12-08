import secrets
import smtplib
from io import StringIO
from pathlib import Path
from urllib.parse import quote_plus
import csv
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.core.settings import settings
from app.db import SessionLocal
from app.models import (
    AdminAuditEvent,
    BillingWebhookEvent,
    CheckDefinition,
    CheckTranslation,
    CreditLedgerEntry,
    DashboardUser,
    DashboardUserTenantMembership,
    ImpactSettingsConfig,
    Invoice,
    IssueCostConfig,
    IssueImpactConfig,
    Partner,
    PartnerApplication,
    PartnerCommission,
    PartnerReferral,
    ProductPricingConfig,
    ProductPricingMatrixConfig,
    PublicContactMessage,
    Scan,
    ScanRunStatus,
    Subscription,
    Tenant,
    TenantProductEntitlement,
    TenantProductPurchase,
    TenantScanCredit,
)
from app.services.cost_service import ensure_default_issue_costs
from app.services.check_catalog_service import (
    CheckCatalogValidationError,
    ensure_default_check_catalog,
    restore_standard_texts,
    update_check_translation,
)
from app.services.product_pricing_service import (
    PRODUCT_PRICING_DEFAULTS,
    PRODUCT_PRICING_MATRIX_DEFAULTS,
    PRICING_TIER_MAX_RECORDS,
    PRICING_TIER_ORDER,
    V2_TIER_ORDER,
    V2_TIER_MAX_RECORDS,
    ProductPricingValidationError,
    ensure_default_product_pricing,
    ensure_default_product_pricing_matrix,
    list_product_pricing_matrix,
    list_product_pricing,
    validate_product_pricing_update,
)
from app.services.landingpage_visibility_service import (
    list_landingpage_visibility,
    update_landingpage_visibility,
)
from app.services.site_translation_service import (
    SiteTranslationConfigError,
    load_site_translation_groups,
    update_site_translations,
)
from app.services.dashboard_translation_service import (
    load_dashboard_translation_groups,
    update_dashboard_translations,
)
from app.services.billing_service import utc_now
from app.services.impact_service import ensure_default_impact_config, get_hourly_rate_eur
from app.services.admin_audit_service import log_admin_event
from app.services.email_template_service import (
    DEFAULT_ADMIN_EMAIL_TEMPLATES,
    list_email_templates_for_admin,
    render_email_template,
    render_email_template_preview,
    update_email_template,
)
from app.services.partner_service import normalize_partner_code
from app.services.product_license_service import (
    PRODUCT_ASSESSMENT,
    PRODUCT_FULL_ANALYSIS,
    PRODUCT_DISPLAY_NAMES,
    PRODUCT_MONITORING_ANNUAL,
    PRODUCT_MONITORING_MONTHLY,
    PRODUCT_VALIDATION_CHECK,
    MONITORING_PRODUCTS,
    ONE_TIME_PRODUCTS,
    NEW_ACCESS_PRODUCTS,
    active_entitlement_product_codes,
    calculate_access_window_until,
    calculate_product_access_until,
    grant_product_entitlement,
    grant_scan_credit,
    build_license_snapshot,
    normalize_product_code,
    scan_credit_count,
)
from app.security.token_hash import hash_api_token
from app.security.token import create_token
from app.security.csrf import CSRF_COOKIE_NAME, create_csrf_token

router = APIRouter(tags=["admin"])
security = HTTPBasic()
TEMPLATES = Jinja2Templates(
    directory=str(Path(__file__).resolve().parent.parent / "templates")
)

ALLOWED_PLANS = {"free", "premium"}
ALLOWED_LICENSE_STATUSES = {"trial", "active", "expired", "blocked"}
ALLOWED_COMMISSION_STATUSES = {"pending", "approved", "paid", "rejected"}
ALLOWED_PARTNER_STATUSES = {"active", "inactive"}
ALLOWED_PARTNER_APPLICATION_STATUSES = {"new", "reviewed", "accepted", "rejected"}
ALLOWED_PRODUCT_GRANTS = {
    PRODUCT_ASSESSMENT,
    PRODUCT_VALIDATION_CHECK,
    PRODUCT_MONITORING_MONTHLY,
    PRODUCT_MONITORING_ANNUAL,
}
ADMIN_SECTION_META = {
    "tenants": {
        "label": "Tenants",
        "href": "/admin/tenants",
        "subtitle": "aktive BC Cloud Umgebungen",
    },
    "issue_costs": {
        "label": "Issue Cost",
        "href": "/admin/config/issue-costs",
        "subtitle": "Estimated Loss & Potential Savings Konfiguration",
    },
    "license_pricing": {
        "label": "Product Pricing",
        "href": "/admin/config/license-pricing",
        "subtitle": "Zentrale Produktpreise",
    },
    "partners": {
        "label": "Partners",
        "href": "/admin/partners",
        "subtitle": "Partnerstammdaten und Zugangsdaten",
    },
    "partner_commissions": {
        "label": "Recent Partner Commissions",
        "href": "/admin/partners/commissions",
        "subtitle": "letzte 50 Provisionen",
    },
    "partner_applications": {
        "label": "Partner Applications",
        "href": "/admin/partners/applications",
        "subtitle": "oeffentliche Registrierungen mit Review-Workflow",
    },
    "contact_inbox": {
        "label": "Contact Inbox",
        "href": "/admin/contact-inbox",
        "subtitle": "oeffentliche Pilot-, Demo- und Supportanfragen",
    },
    "payouts": {
        "label": "Payout Overview",
        "href": "/admin/commissions/payouts",
        "subtitle": "aggregiert je Partner und Waehrung",
    },
    "audit": {
        "label": "Admin Audit",
        "href": "/admin/audit",
        "subtitle": "letzte Admin-Aktionen",
    },
    "email_templates": {
        "label": "Mail Templates",
        "href": "/admin/config/email-templates",
        "subtitle": "Partner-Mails direkt im Admin anpassen",
    },
    "check_catalog": {
        "label": "Check Catalog",
        "href": "/admin/config/check-catalog",
        "subtitle": "Mehrsprachige Checktexte und Empfehlungen zentral pflegen",
    },
    "site_translations": {
        "label": "Uebersetzungen - bcsentinel.com",
        "href": "/admin/config/site-translations",
        "subtitle": "Landingpage- und Shared-Texte in DE/EN pflegen",
    },
    "dashboard_translations": {
        "label": "Dashboard Translations",
        "href": "/admin/config/dashboard-translations",
        "subtitle": "Dashboard und Unterseiten in DE/EN pflegen",
    },
    "landingpage_visibility": {
        "label": "Website Visibility",
        "href": "/admin/config/landingpage-pages",
        "subtitle": "Phase-1-Seiten der neuen Landingpage ein- und ausblenden",
    },
    "ai_control_center": {
        "label": "AI Control Center",
        "href": "/admin/ai-control-center",
        "subtitle": "geschuetzte, schreibgeschuetzte Projekt- und Evidence-Ansicht",
    },
}
ADMIN_NAV_ORDER = [
    "tenants",
    "issue_costs",
    "check_catalog",
    "license_pricing",
    "partners",
    "partner_commissions",
    "partner_applications",
    "contact_inbox",
    "payouts",
    "audit",
    "email_templates",
    "site_translations",
    "dashboard_translations",
    "landingpage_visibility",
    "ai_control_center",
]


def require_admin(credentials: HTTPBasicCredentials = Depends(security)) -> str:
    expected_username = settings.ADMIN_USERNAME
    expected_password = settings.ADMIN_PASSWORD

    is_username_ok = secrets.compare_digest(credentials.username, expected_username)
    is_password_ok = secrets.compare_digest(credentials.password, expected_password)

    if not (is_username_ok and is_password_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Basic"},
        )

    return credentials.username


@router.get("/_internal/admin-auth", include_in_schema=False, status_code=status.HTTP_204_NO_CONTENT)
def verify_reverse_proxy_admin_auth(_: str = Depends(require_admin)) -> Response:
    """Authenticate an nginx ``auth_request`` subrequest without exposing data."""
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _fmt_dt(value) -> str:
    if value is None:
        return "—"
    return value.strftime("%d.%m.%Y %H:%M:%S")


def _fmt_product_access_date(value) -> str:
    if not value:
        return "-"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    return parsed.strftime("%d.%m.%Y %H:%M:%S")


def _fmt_product_access_dates(product_access: dict) -> dict:
    formatted = dict(product_access or {})
    for key in [
        "dashboard_access_until",
        "dashboard_access_until_bc",
        "issue_access_until",
        "issue_access_until_bc",
        "assessment_access_until",
        "full_analysis_access_until",
        "validation_access_until",
        "validation_check_access_until",
        "monitoring_access_until",
        "monitoring_access_until_bc",
        "monitoring_period_end",
        "monitoring_period_end_bc",
        "premium_access_until",
        "premium_access_until_bc",
        "product_access_until",
        "subscription_end",
        "subscription_end_bc",
        "subscription_end_utc",
    ]:
        raw = formatted.get(key)
        if not raw:
            continue
        formatted[key] = _fmt_product_access_date(raw)
    return formatted


def _fmt_money(value) -> str:
    try:
        return f"{float(value or 0.0):.2f}"
    except (TypeError, ValueError):
        return "0.00"


def _normalize_email(value: str | None) -> str | None:
    normalized = (value or "").strip().lower()
    return normalized or None


def _partner_reset_url(request: Request, token: str) -> str:
    base = (settings.PARTNER_RESET_URL_BASE or "").strip()
    if base:
        base = base.rstrip("/")
    else:
        base = str(request.base_url).rstrip("/")
    return f"{base}/partner-reset-password.html?token={token}"


def _send_partner_access_invite_email(
    target_email: str,
    contact_name: str,
    reset_url: str,
) -> tuple[bool, str | None]:
    host = (settings.SMTP_HOST or "").strip()
    from_email = (settings.SMTP_FROM_EMAIL or "").strip()
    if not host or not from_email:
        return False, "SMTP not configured."

    display_name = (contact_name or "").strip() or "Partner"
    with SessionLocal() as db:
        subject, html_body = render_email_template(
            db,
            "partner_access_invite",
            {
                "contact_name": display_name,
                "reset_url": reset_url,
            },
        )
    return _send_html_email(target_email=target_email, subject=subject, html_body=html_body)


def _send_html_email(
    *,
    target_email: str,
    subject: str,
    html_body: str,
) -> tuple[bool, str | None]:
    host = (settings.SMTP_HOST or "").strip()
    from_email = (settings.SMTP_FROM_EMAIL or "").strip()
    if not host or not from_email:
        return False, "SMTP not configured."

    msg = MIMEText(html_body, "html", "utf-8")
    msg["Subject"] = subject
    msg["From"] = (
        f"{settings.SMTP_FROM_NAME} <{from_email}>"
        if settings.SMTP_FROM_NAME
        else from_email
    )
    msg["To"] = target_email

    try:
        with smtplib.SMTP(host, settings.SMTP_PORT, timeout=15) as smtp:
            if settings.SMTP_USE_TLS:
                smtp.starttls()
            username = (settings.SMTP_USERNAME or "").strip()
            password = settings.SMTP_PASSWORD or ""
            if username:
                smtp.login(username, password)
            smtp.sendmail(from_email, [target_email], msg.as_string())
        return True, None
    except Exception as exc:
        return False, str(exc)


def _build_email_template_test_context(request: Request) -> dict[str, str]:
    return {
        "contact_name": "Max Mustermann",
        "reset_url": _partner_reset_url(request, "test-token"),
    }


def _derive_partner_code_seed(company_name: str, contact_name: str) -> str:
    raw = f"{company_name} {contact_name}".strip().lower()
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in raw)
    compact = "-".join(part for part in cleaned.split("-") if part)
    return normalize_partner_code(compact[:30] or "partner") or "partner"


def _unique_partner_code(db, seed: str) -> str:
    base = normalize_partner_code(seed) or "partner"
    if db.scalar(select(Partner).where(Partner.partner_code == base)) is None:
        return base
    idx = 2
    while idx < 1000:
        candidate = normalize_partner_code(f"{base[:32]}-{idx}") or f"partner-{idx}"
        if db.scalar(select(Partner).where(Partner.partner_code == candidate)) is None:
            return candidate
        idx += 1
    raise HTTPException(status_code=500, detail="Could not allocate unique partner_code.")


def _load_tenant_rows(db):
    tenants = db.scalars(select(Tenant).order_by(Tenant.id.asc())).all()
    tenant_ids = [tenant.tenant_id for tenant in tenants]
    scan_counts = {}
    last_scans = {}

    if tenant_ids:
        for tenant_id, scan_count in db.execute(
            select(Scan.tenant_id, func.count(Scan.id))
            .where(Scan.tenant_id.in_(tenant_ids))
            .group_by(Scan.tenant_id)
        ).all():
            scan_counts[tenant_id] = int(scan_count)

        for tenant_id, last_scan in db.execute(
            select(Scan.tenant_id, func.max(Scan.generated_at_utc))
            .where(Scan.tenant_id.in_(tenant_ids))
            .group_by(Scan.tenant_id)
        ).all():
            last_scans[tenant_id] = last_scan

    rows = []
    latest_subscriptions = (
        db.scalars(select(Subscription).order_by(Subscription.tenant_id.asc(), Subscription.updated_at_utc.desc()))
        .all()
    )
    latest_subscription_map: dict[str, Subscription] = {}
    for sub in latest_subscriptions:
        if sub.tenant_id not in latest_subscription_map:
            latest_subscription_map[sub.tenant_id] = sub

    for tenant in tenants:
        latest_subscription = latest_subscription_map.get(tenant.tenant_id)
        license_snapshot = build_license_snapshot(db, tenant)
        product_access = _fmt_product_access_dates(license_snapshot["product_access"])
        rows.append(
            {
                "tenant_no": f"{tenant.id:05d}",
                "tenant_id": tenant.tenant_id,
                "environment_name": tenant.environment_name,
                "app_version": tenant.app_version,
                "created_at": _fmt_dt(tenant.created_at_utc),
                "last_seen_at": _fmt_dt(tenant.last_seen_at_utc),
                "product_access": product_access["access_model"],
                "monitoring_status": "active" if product_access["monitoring_active"] else "inactive",
                "available_scan_credits": license_snapshot["scan_credits_available"],
                "scan_count": scan_counts.get(tenant.tenant_id, 0),
                "last_scan": _fmt_dt(last_scans.get(tenant.tenant_id)),
                "billing_provider": latest_subscription.provider if latest_subscription else "—",
                "billing_status": latest_subscription.status if latest_subscription else "—",
            }
        )
    return rows


def _admin_tenant_redirect(tenant_id: str) -> RedirectResponse:
    return RedirectResponse(
        url=f"/admin/tenants/{tenant_id}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


def _delete_tenant_dependents(db, tenant: Tenant) -> None:
    """Remove tenant-owned rows that are not reachable through Tenant ORM cascades."""
    scan_runs = db.scalars(
        select(ScanRunStatus).where(ScanRunStatus.tenant_id == tenant.tenant_id)
    ).all()
    for scan_run in scan_runs:
        db.delete(scan_run)

    partner_referral = db.scalar(
        select(PartnerReferral).where(PartnerReferral.tenant_id == tenant.tenant_id)
    )
    if partner_referral is not None:
        db.delete(partner_referral)


def _load_tenant_or_404(db, tenant_id: str) -> Tenant:
    tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == tenant_id))
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    return tenant


def _deactivate_entitlements(db, tenant_id: str, product_codes: set[str]) -> int:
    now = utc_now()
    rows = db.scalars(
        select(TenantProductEntitlement).where(
            TenantProductEntitlement.tenant_id == tenant_id,
            TenantProductEntitlement.status == "active",
        )
    ).all()
    changed = 0
    for row in rows:
        if normalize_product_code(row.product_code) not in product_codes:
            continue
        row.status = "revoked"
        row.valid_until_utc = now - timedelta(seconds=1)
        row.updated_at_utc = now
        changed += 1
    return changed


def _expire_one_time_sources(db, tenant_id: str, product_codes: set[str]) -> dict[str, int]:
    now = utc_now()
    credit_count = 0
    purchase_count = 0

    credits = db.scalars(
        select(TenantScanCredit).where(TenantScanCredit.tenant_id == tenant_id)
    ).all()
    for credit in credits:
        if normalize_product_code(credit.product_code) not in product_codes:
            continue
        if credit.status == "available":
            credit.status = "revoked"
        credit_count += 1

    purchases = db.scalars(
        select(TenantProductPurchase).where(TenantProductPurchase.tenant_id == tenant_id)
    ).all()
    for purchase in purchases:
        if normalize_product_code(purchase.product_code) not in product_codes:
            continue
        if purchase.status in {"paid", "complete", "completed"}:
            purchase.status = "expired"
            purchase.updated_at_utc = now
            purchase_count += 1

    return {"credits": credit_count, "purchases": purchase_count}


def _disable_monitoring_sources(db, tenant: Tenant) -> dict[str, int]:
    now = utc_now()
    monitoring_products = set(MONITORING_PRODUCTS)
    entitlements = _deactivate_entitlements(db, tenant.tenant_id, monitoring_products)
    subscriptions_changed = 0
    subscriptions = db.scalars(
        select(Subscription).where(Subscription.tenant_id == tenant.tenant_id)
    ).all()
    for subscription in subscriptions:
        if normalize_product_code(subscription.plan_code) not in monitoring_products:
            continue
        if (subscription.status or "").strip().lower() in {"trialing", "active"}:
            subscription.status = "canceled"
            subscription.cancel_at_period_end = True
            subscription.canceled_at_utc = now
            subscription.updated_at_utc = now
            subscriptions_changed += 1

    if normalize_product_code(tenant.current_plan) in monitoring_products or (tenant.current_plan or "").strip().lower() == "premium":
        tenant.current_plan = "free"
        tenant.license_status = "expired"

    return {"entitlements": entitlements, "subscriptions": subscriptions_changed}


def _grant_monitoring(db, tenant: Tenant, product_code: str) -> TenantProductEntitlement:
    entitlement = grant_product_entitlement(
        db,
        tenant_id=tenant.tenant_id,
        product_code=product_code,
        source="admin_manual",
        valid_until_utc=calculate_product_access_until(product_code),
    )
    tenant.current_plan = "premium"
    tenant.license_status = "active"
    return entitlement


def _extend_one_time_access(db, tenant_id: str, days: int) -> TenantProductEntitlement:
    now = utc_now()
    return grant_product_entitlement(
        db,
        tenant_id=tenant_id,
        product_code=PRODUCT_FULL_ANALYSIS,
        source="admin_access_window",
        valid_until_utc=calculate_access_window_until(days=days, anchor=now),
    )


def _load_partner_payout_rows(db):
    approved = db.execute(
        select(
            Partner.id,
            Partner.name,
            Partner.partner_code,
            PartnerCommission.currency,
            func.count(PartnerCommission.id),
            func.coalesce(func.sum(PartnerCommission.commission_amount), 0.0),
        )
        .join(PartnerCommission, PartnerCommission.partner_id == Partner.id)
        .where(PartnerCommission.status == "approved")
        .group_by(
            Partner.id,
            Partner.name,
            Partner.partner_code,
            PartnerCommission.currency,
        )
        .order_by(Partner.name.asc(), PartnerCommission.currency.asc())
    ).all()

    rows = []
    for partner_id, name, partner_code, currency, items_count, total_amount in approved:
        rows.append(
            {
                "partner_id": int(partner_id),
                "partner_name": name,
                "partner_code": partner_code,
                "currency": (currency or "EUR").upper(),
                "items_count": int(items_count or 0),
                "approved_total": float(total_amount or 0.0),
            }
        )
    return rows


def _build_admin_nav(active_section: str, request: Request | None = None) -> list[dict[str, str | bool]]:
    nav = []
    host = request.url.hostname if request is not None else None
    for key in ADMIN_NAV_ORDER:
        item = ADMIN_SECTION_META[key]
        href = item["href"]
        # The Control Center is mounted on DEV API, not on the DEV Admin hostname.
        # Never point the production Admin navigation at the DEV environment.
        if key == "ai_control_center" and host == "dev-admin.bcsentinel.com":
            href = "https://dev-api.bcsentinel.com/admin/ai-control-center/"
        nav.append(
            {
                "key": key,
                "label": item["label"],
                "href": href,
                "active": key == active_section,
            }
        )
    return nav


def _load_partner_application_context(db, request: Request) -> dict:
    app_status_filter = (request.query_params.get("app_status") or "").strip().lower()
    mail_status_filter = (request.query_params.get("mail_status") or "").strip().lower()
    app_search = (request.query_params.get("app_search") or "").strip()

    app_query = select(PartnerApplication)
    if app_status_filter:
        app_query = app_query.where(PartnerApplication.status == app_status_filter)
    if mail_status_filter:
        app_query = app_query.where(PartnerApplication.mail_status == mail_status_filter)
    if app_search:
        needle = f"%{app_search}%"
        app_query = app_query.where(
            or_(
                PartnerApplication.company_name.ilike(needle),
                PartnerApplication.contact_name.ilike(needle),
                PartnerApplication.contact_email.ilike(needle),
            )
        )

    return {
        "partner_applications": db.scalars(
            app_query.order_by(PartnerApplication.created_at_utc.desc(), PartnerApplication.id.desc()).limit(300)
        ).all(),
        "partner_application_stats": {
            "new_count": int(
                db.scalar(
                    select(func.count(PartnerApplication.id)).where(PartnerApplication.status == "new")
                )
                or 0
            ),
            "accepted_count": int(
                db.scalar(
                    select(func.count(PartnerApplication.id)).where(PartnerApplication.status == "accepted")
                )
                or 0
            ),
            "mail_failed_count": int(
                db.scalar(
                    select(func.count(PartnerApplication.id)).where(PartnerApplication.mail_status == "failed")
                )
                or 0
            ),
            "total_count": int(db.scalar(select(func.count(PartnerApplication.id))) or 0),
        },
        "app_status_filter": app_status_filter,
        "mail_status_filter": mail_status_filter,
        "app_search": app_search,
    }


def _render_admin_page(
    request: Request,
    active_section: str,
):
    section_meta = ADMIN_SECTION_META[active_section]
    context = {
        "request": request,
        "page_title": f"BCSentinel Admin · {section_meta['label']}",
        "active_section": active_section,
        "section_title": section_meta["label"],
        "section_subtitle": section_meta["subtitle"],
        "admin_nav": _build_admin_nav(active_section, request),
        "fmt_dt": _fmt_dt,
        "fmt_money": _fmt_money,
        "email_template_flash": {
            "status": (request.query_params.get("email_template_status") or "").strip().lower(),
            "message": (request.query_params.get("email_template_message") or "").strip(),
        },
        "site_translation_flash": {
            "status": (request.query_params.get("site_translation_status") or "").strip().lower(),
            "message": (request.query_params.get("site_translation_message") or "").strip(),
        },
        "dashboard_translation_flash": {
            "status": (request.query_params.get("dashboard_translation_status") or "").strip().lower(),
            "message": (request.query_params.get("dashboard_translation_message") or "").strip(),
        },
        "csrf_token": create_csrf_token(settings.SECRET_KEY),
    }

    with SessionLocal() as db:
        if active_section != "issue_costs":
            ensure_default_issue_costs(db)
            ensure_default_impact_config(db)
        ensure_default_product_pricing(db)
        ensure_default_product_pricing_matrix(db)
        ensure_default_check_catalog(db)

        if active_section == "tenants":
            context["tenants"] = _load_tenant_rows(db)
        elif active_section == "issue_costs":
            context["hourly_rate_eur"] = get_hourly_rate_eur(db)
            from app.services.impact_service import get_impact_definition, get_impact_source
            existing = {row.code: row for row in db.scalars(select(IssueImpactConfig)).all()}
            catalog = set(db.scalars(select(CheckDefinition.check_id)).all())
            context["issue_impacts"] = []
            for code in sorted(catalog | set(existing)):
                definition = get_impact_definition(db, code)
                override = existing.get(code)
                context["issue_impacts"].append({
                    "code": code, "source": get_impact_source(db, code),
                    "override_exists": override is not None,
                    "effective": definition,
                    "title": override.title if override else definition.title,
                    "minutes_per_occurrence": override.minutes_per_occurrence if override else definition.minutes_per_occurrence,
                    "probability": override.probability if override else definition.probability,
                    "frequency_per_year": override.frequency_per_year if override else definition.frequency_per_year,
                    "is_active": override.is_active if override else True,
                })
        elif active_section == "check_catalog":
            checks = db.scalars(
                select(CheckDefinition)
                .options(selectinload(CheckDefinition.translations))
                .order_by(CheckDefinition.check_id.asc())
            ).all()
            context["check_catalog_rows"] = [
                {
                    "check_id": check.check_id,
                    "module": check.module,
                    "title_de": next((row.title for row in check.translations if row.language_code == "de-DE"), check.check_id),
                    "title_en": next((row.title for row in check.translations if row.language_code == "en-US"), check.check_id),
                    "customized": any(row.is_customized for row in check.translations),
                }
                for check in checks
            ]
        elif active_section == "license_pricing":
            context["product_prices"] = list_product_pricing(db)
            context["product_price_matrix"] = list_product_pricing_matrix(db)
            context["product_price_defaults"] = PRODUCT_PRICING_DEFAULTS
        elif active_section == "partners":
            context["partners"] = db.scalars(
                select(Partner).order_by(Partner.created_at_utc.desc(), Partner.id.desc())
            ).all()
        elif active_section == "partner_commissions":
            context["recent_commissions"] = db.scalars(
                select(PartnerCommission)
                .order_by(PartnerCommission.created_at_utc.desc(), PartnerCommission.id.desc())
                .limit(50)
            ).all()
        elif active_section == "partner_applications":
            context.update(_load_partner_application_context(db, request))
        elif active_section == "contact_inbox":
            context["contact_messages"] = db.scalars(
                select(PublicContactMessage)
                .order_by(PublicContactMessage.created_at_utc.desc(), PublicContactMessage.id.desc())
                .limit(200)
            ).all()
        elif active_section == "payouts":
            context["payout_rows"] = _load_partner_payout_rows(db)
        elif active_section == "audit":
            context["audit_events"] = db.scalars(
                select(AdminAuditEvent)
                .order_by(AdminAuditEvent.created_at_utc.desc(), AdminAuditEvent.id.desc())
                .limit(20)
            ).all()
        elif active_section == "email_templates":
            context["email_templates"] = list_email_templates_for_admin(db)
        elif active_section == "site_translations":
            try:
                context["site_translation_groups"] = load_site_translation_groups()
            except SiteTranslationConfigError as exc:
                context["site_translation_groups"] = []
                context["site_translation_error"] = {
                    "message": str(exc),
                    "details": exc.details,
                }
        elif active_section == "dashboard_translations":
            context["dashboard_translation_groups"] = load_dashboard_translation_groups()
        elif active_section == "landingpage_visibility":
            context["landingpage_pages"] = list_landingpage_visibility(db)

        response = TEMPLATES.TemplateResponse(
            name="admin_tenants.html",
            context=context,
        )
        response.set_cookie(
            CSRF_COOKIE_NAME,
            context["csrf_token"],
            httponly=True,
            secure=settings.ENV.lower() == "prod",
            samesite="strict",
            path="/admin",
        )
        return response


@router.get("/admin", response_class=HTMLResponse)
def admin_root(_: str = Depends(require_admin)):
    return RedirectResponse(url="/admin/tenants", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/admin/tenants", response_class=HTMLResponse)
@router.get("/admin/tenants/", response_class=HTMLResponse)
def admin_tenants(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="tenants")


@router.get("/admin/config/issue-costs", response_class=HTMLResponse)
@router.get("/admin/config/issue-costs/", response_class=HTMLResponse)
def admin_issue_costs(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="issue_costs")


@router.get("/admin/config/check-catalog", response_class=HTMLResponse)
@router.get("/admin/config/check-catalog/", response_class=HTMLResponse)
def admin_check_catalog(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="check_catalog")


@router.get("/admin/config/check-catalog/{check_id}", response_class=HTMLResponse)
def admin_check_catalog_detail(check_id: str, request: Request, _: str = Depends(require_admin)):
    with SessionLocal() as db:
        ensure_default_check_catalog(db)
        check = db.scalar(
            select(CheckDefinition)
            .options(selectinload(CheckDefinition.translations))
            .where(CheckDefinition.check_id == check_id)
        )
        if check is None:
            raise HTTPException(status_code=404, detail="Check not found.")
        translations = {row.language_code: row for row in check.translations}
        impact = db.get(IssueImpactConfig, check_id)
        csrf_token = create_csrf_token(settings.SECRET_KEY)
        response = TEMPLATES.TemplateResponse(
            name="admin_check_catalog_detail.html",
            context={
                "request": request,
                "page_title": f"BCSentinel Admin · {check_id}",
                "active_section": "check_catalog",
                "section_title": "Check Catalog",
                "section_subtitle": "Texte pflegen; fachliche Produktlogik bleibt schreibgeschützt",
                "admin_nav": _build_admin_nav("check_catalog", request),
                "check": check,
                "translation_de": translations.get("de-DE"),
                "translation_en": translations.get("en-US"),
                "financial_impact": impact,
                "flash_status": (request.query_params.get("status") or "").strip(),
                "flash_message": (request.query_params.get("message") or "").strip(),
                "csrf_token": csrf_token,
            },
        )
        response.set_cookie(
            CSRF_COOKIE_NAME,
            csrf_token,
            httponly=True,
            secure=settings.ENV.lower() == "prod",
            samesite="strict",
            path="/admin",
        )
        return response


@router.post("/admin/config/check-catalog/{check_id}")
def update_admin_check_catalog(
    check_id: str,
    title_de: str = Form(...),
    short_description_de: str = Form(...),
    recommendation_de: str = Form(...),
    title_en: str = Form(...),
    short_description_en: str = Form(...),
    recommendation_en: str = Form(...),
    admin_username: str = Depends(require_admin),
):
    try:
        with SessionLocal() as db:
            update_check_translation(
                db, check_id, "de-DE", title=title_de,
                short_description=short_description_de, recommendation=recommendation_de,
            )
            update_check_translation(
                db, check_id, "en-US", title=title_en,
                short_description=short_description_en, recommendation=recommendation_en,
            )
            log_admin_event(
                db, admin_username=admin_username, action="check_catalog.update",
                target_type="check", target_id=check_id,
                details={"languages": ["de-DE", "en-US"]},
            )
            db.commit()
    except CheckCatalogValidationError as exc:
        return RedirectResponse(
            url=f"/admin/config/check-catalog/{quote_plus(check_id)}?status=error&message={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return RedirectResponse(
        url=f"/admin/config/check-catalog/{quote_plus(check_id)}?status=success&message={quote_plus('Checktexte erfolgreich gespeichert.')}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/config/check-catalog/{check_id}/restore")
def restore_admin_check_catalog(check_id: str, admin_username: str = Depends(require_admin)):
    with SessionLocal() as db:
        restore_standard_texts(db, check_id)
        log_admin_event(
            db, admin_username=admin_username, action="check_catalog.restore",
            target_type="check", target_id=check_id, details={"texts_only": True},
        )
        db.commit()
    return RedirectResponse(
        url=f"/admin/config/check-catalog/{quote_plus(check_id)}?status=success&message={quote_plus('Standardtexte erfolgreich wiederhergestellt.')}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/config/check-catalog/actions/restore-all")
def restore_all_admin_check_catalog(admin_username: str = Depends(require_admin)):
    with SessionLocal() as db:
        restored = restore_standard_texts(db)
        log_admin_event(
            db, admin_username=admin_username, action="check_catalog.restore_all",
            target_type="check_catalog", target_id="all",
            details={"texts_only": True, "translations_restored": restored},
        )
        db.commit()
    return RedirectResponse(
        url="/admin/config/check-catalog",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/admin/config/license-pricing", response_class=HTMLResponse)
@router.get("/admin/config/license-pricing/", response_class=HTMLResponse)
def admin_license_pricing(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="license_pricing")


@router.get("/admin/partners", response_class=HTMLResponse)
@router.get("/admin/partners/", response_class=HTMLResponse)
def admin_partners(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="partners")


@router.get("/admin/partners/commissions", response_class=HTMLResponse)
@router.get("/admin/partners/commissions/", response_class=HTMLResponse)
def admin_partner_commissions(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="partner_commissions")


@router.get("/admin/contact-inbox", response_class=HTMLResponse)
@router.get("/admin/contact-inbox/", response_class=HTMLResponse)
def admin_contact_inbox(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="contact_inbox")


@router.post("/admin/contact-inbox/{message_id}/delete")
def delete_admin_contact_message(message_id: int, admin_username: str = Depends(require_admin)):
    with SessionLocal() as db:
        row = db.get(PublicContactMessage, message_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Contact message not found.")
        log_admin_event(
            db,
            admin_username=admin_username,
            action="contact_message.delete",
            target_type="public_contact_message",
            target_id=str(message_id),
            details={"email": row.email, "intent": row.intent},
        )
        db.delete(row)
        db.commit()
    return RedirectResponse(url="/admin/contact-inbox", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/admin/partners/applications", response_class=HTMLResponse)
@router.get("/admin/partners/applications/", response_class=HTMLResponse)
def admin_partner_applications(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="partner_applications")


@router.get("/admin/commissions/payouts", response_class=HTMLResponse)
@router.get("/admin/commissions/payouts/", response_class=HTMLResponse)
def admin_partner_payouts(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="payouts")


@router.get("/admin/audit", response_class=HTMLResponse)
@router.get("/admin/audit/", response_class=HTMLResponse)
def admin_audit(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="audit")


@router.get("/admin/config/email-templates", response_class=HTMLResponse)
@router.get("/admin/config/email-templates/", response_class=HTMLResponse)
def admin_email_templates(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="email_templates")


@router.get("/admin/config/site-translations", response_class=HTMLResponse)
@router.get("/admin/config/site-translations/", response_class=HTMLResponse)
def admin_site_translations(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="site_translations")


@router.get("/admin/config/dashboard-translations", response_class=HTMLResponse)
@router.get("/admin/config/dashboard-translations/", response_class=HTMLResponse)
def admin_dashboard_translations(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="dashboard_translations")


@router.get("/admin/config/landingpage-pages", response_class=HTMLResponse)
@router.get("/admin/config/landingpage-pages/", response_class=HTMLResponse)
def admin_landingpage_pages(request: Request, _: str = Depends(require_admin)):
    return _render_admin_page(request, active_section="landingpage_visibility")


@router.get("/admin/tenants/{tenant_id}", response_class=HTMLResponse)
@router.get("/admin/tenants/{tenant_id}/", response_class=HTMLResponse)
def admin_tenant_detail(tenant_id: str, request: Request, _: str = Depends(require_admin)):
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == tenant_id))
        if tenant is None:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        scan_count = db.scalar(
            select(func.count(Scan.id)).where(Scan.tenant_id == tenant_id)
        ) or 0
        last_scan = db.scalar(
            select(func.max(Scan.generated_at_utc)).where(Scan.tenant_id == tenant_id)
        )
        scans = db.scalars(
            select(Scan)
            .where(Scan.tenant_id == tenant_id)
            .order_by(Scan.generated_at_utc.desc())
            .limit(20)
        ).all()
        latest_subscription = db.scalar(
            select(Subscription)
            .where(Subscription.tenant_id == tenant_id)
            .order_by(Subscription.updated_at_utc.desc(), Subscription.id.desc())
            .limit(1)
        )
        invoices = db.scalars(
            select(Invoice)
            .where(Invoice.tenant_id == tenant_id)
            .order_by(Invoice.created_at_utc.desc(), Invoice.id.desc())
            .limit(10)
        ).all()
        webhook_events = db.scalars(
            select(BillingWebhookEvent)
            .order_by(BillingWebhookEvent.received_at_utc.desc(), BillingWebhookEvent.id.desc())
            .limit(20)
        ).all()
        partner_referral = db.scalar(
            select(PartnerReferral)
            .where(PartnerReferral.tenant_id == tenant_id)
            .limit(1)
        )
        partner = None
        if partner_referral is not None:
            partner = db.scalar(select(Partner).where(Partner.id == partner_referral.partner_id))
        partner_commissions = db.scalars(
            select(PartnerCommission)
            .where(PartnerCommission.tenant_id == tenant_id)
            .order_by(PartnerCommission.created_at_utc.desc(), PartnerCommission.id.desc())
            .limit(20)
        ).all()
        product_purchases = db.scalars(
            select(TenantProductPurchase)
            .where(TenantProductPurchase.tenant_id == tenant_id)
            .order_by(TenantProductPurchase.created_at_utc.desc(), TenantProductPurchase.id.desc())
            .limit(20)
        ).all()
        scan_credits = db.scalars(
            select(TenantScanCredit)
            .where(TenantScanCredit.tenant_id == tenant_id)
            .order_by(TenantScanCredit.created_at_utc.desc(), TenantScanCredit.id.desc())
            .limit(20)
        ).all()
        product_entitlements = db.scalars(
            select(TenantProductEntitlement)
            .where(TenantProductEntitlement.tenant_id == tenant_id)
            .order_by(TenantProductEntitlement.created_at_utc.desc(), TenantProductEntitlement.id.desc())
            .limit(20)
        ).all()

        tenant_rows = _load_tenant_rows(db)
        tenant_no = next(
            (row["tenant_no"] for row in tenant_rows if row["tenant_id"] == tenant_id),
            "—",
        )

        csrf_token = create_csrf_token(settings.SECRET_KEY)
        license_snapshot = build_license_snapshot(db, tenant)
        product_access = _fmt_product_access_dates(license_snapshot["product_access"])
        active_product_codes = active_entitlement_product_codes(db, tenant_id)
        if product_access["assessment_access_active"]:
            active_product_codes = sorted(set(active_product_codes + [PRODUCT_FULL_ANALYSIS]))
        if product_access["validation_access_active"]:
            active_product_codes = sorted(set(active_product_codes + [PRODUCT_VALIDATION_CHECK]))
        if product_access["monitoring_active"] and not set(active_product_codes).intersection(MONITORING_PRODUCTS):
            active_product_codes = sorted(set(active_product_codes + [PRODUCT_MONITORING_MONTHLY]))
        response = TEMPLATES.TemplateResponse(
            name="admin_tenant_detail.html",
            context={
                "request": request,
                "page_title": f"BCSentinel Admin · {tenant_id}",
                "active_section": "tenants",
                "section_title": "Tenant Detail",
                "section_subtitle": f"{tenant.environment_name} · {tenant.app_version}",
                "admin_nav": _build_admin_nav("tenants", request),
                "tenant": tenant,
                "tenant_no": tenant_no,
                "scan_count": int(scan_count),
                "last_scan": _fmt_dt(last_scan),
                "created_at": _fmt_dt(tenant.created_at_utc),
                "last_seen_at": _fmt_dt(tenant.last_seen_at_utc),
                "scans": scans,
                "latest_subscription": latest_subscription,
                "invoices": invoices,
                "webhook_events": webhook_events,
                "partner_referral": partner_referral,
                "partner": partner,
                "partner_commissions": partner_commissions,
                "product_purchases": product_purchases,
                "scan_credits": scan_credits,
                "product_entitlements": product_entitlements,
                "available_scan_credits": scan_credit_count(db, tenant_id),
                "active_product_codes": active_product_codes,
                "active_products_for_admin": [
                    {"code": code, "label": PRODUCT_DISPLAY_NAMES.get(code, code)}
                    for code in active_product_codes
                ],
                "license_snapshot": license_snapshot,
                "product_access": product_access,
                "is_dev_environment": (settings.ENV or "").strip().lower() != "prod",
                "product_grant_options": [
                    {"code": code, "label": PRODUCT_DISPLAY_NAMES.get(code, code)}
                    for code in [
                        PRODUCT_ASSESSMENT,
                        PRODUCT_VALIDATION_CHECK,
                        PRODUCT_MONITORING_MONTHLY,
                        PRODUCT_MONITORING_ANNUAL,
                    ]
                ],
                "commission_statuses": sorted(ALLOWED_COMMISSION_STATUSES),
                "fmt_dt": _fmt_dt,
                "fmt_money": _fmt_money,
                "csrf_token": csrf_token,
            },
        )
        response.set_cookie(
            CSRF_COOKIE_NAME,
            csrf_token,
            httponly=True,
            secure=settings.ENV.lower() == "prod",
            samesite="strict",
            path="/admin",
        )
        return response


@router.post("/admin/tenants/{tenant_id}/license")
def update_tenant_license(
    tenant_id: str,
    plan: str = Form(...),
    license_status: str = Form(...),
    admin_username: str = Depends(require_admin),
):
    normalized_plan = (plan or "").strip().lower()
    normalized_license_status = (license_status or "").strip().lower()

    if normalized_plan not in ALLOWED_PLANS:
        raise HTTPException(status_code=400, detail="Invalid plan.")

    if normalized_license_status not in ALLOWED_LICENSE_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid license status.")

    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == tenant_id))
        if tenant is None:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        before_plan = tenant.current_plan
        before_license_status = tenant.license_status
        tenant.current_plan = normalized_plan
        tenant.license_status = normalized_license_status
        log_admin_event(
            db,
            admin_username=admin_username,
            action="tenant.license.update",
            target_type="tenant",
            target_id=tenant.tenant_id,
            details={
                "before_plan": before_plan,
                "after_plan": normalized_plan,
                "before_license_status": before_license_status,
                "after_license_status": normalized_license_status,
            },
        )
        db.commit()

    return RedirectResponse(
        url=f"/admin/tenants/{tenant_id}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/tenant/{tenant_id}/dashboard-access/{action}")
def update_tenant_dashboard_access(
    tenant_id: str,
    action: str,
    admin_username: str = Depends(require_admin),
):
    normalized_action = (action or "").strip().lower()
    if normalized_action not in {"suspend", "reactivate", "revoke-invite"}:
        raise HTTPException(status_code=400, detail="Invalid dashboard access action.")

    with SessionLocal() as db:
        tenant = _load_tenant_or_404(db, tenant_id)
        rows = list(
            db.execute(
                select(DashboardUserTenantMembership, DashboardUser)
                .join(DashboardUser, DashboardUser.id == DashboardUserTenantMembership.dashboard_user_id)
                .where(DashboardUserTenantMembership.tenant_id == tenant.tenant_id)
            ).all()
        )
        if not rows:
            raise HTTPException(status_code=404, detail="No dashboard membership found.")

        changed_users: set[int] = set()
        now = utc_now()
        for membership, user in rows:
            if normalized_action == "suspend":
                membership.is_active = False
                membership.updated_at_utc = now
                user.invite_token_hash = None
                user.invite_expires_at_utc = None
                user.password_reset_token_hash = None
                user.password_reset_expires_at_utc = None
                user.locked_until_utc = None
                user.failed_login_count = 0
            elif normalized_action == "reactivate":
                membership.is_active = True
                membership.updated_at_utc = now
                user.status = "active" if user.password_hash else "invited"
            else:
                user.invite_token_hash = None
                user.invite_expires_at_utc = None
                if user.password_hash is None:
                    user.status = "invited"
            user.updated_at_utc = now
            changed_users.add(user.id)

        if normalized_action == "suspend":
            db.flush()
            for user_id in changed_users:
                user = db.get(DashboardUser, user_id)
                active_count = db.scalar(
                    select(func.count(DashboardUserTenantMembership.id)).where(
                        DashboardUserTenantMembership.dashboard_user_id == user_id,
                        DashboardUserTenantMembership.is_active.is_(True),
                    )
                ) or 0
                if user is not None and active_count == 0:
                    user.status = "disabled"

        log_admin_event(
            db,
            admin_username=admin_username,
            action=f"tenant.dashboard_access.{normalized_action}",
            target_type="tenant",
            target_id=tenant.tenant_id,
            details={
                "affected_memberships": len(rows),
                "affected_users": sorted(changed_users),
            },
        )
        db.commit()

    return _admin_tenant_redirect(tenant_id)


@router.post("/admin/tenant/{tenant_id}/grant-product")
@router.post("/admin/tenants/{tenant_id}/product-grant")
def grant_tenant_product(
    tenant_id: str,
    product_code: str = Form(...),
    admin_username: str = Depends(require_admin),
):
    normalized_product_code = normalize_product_code(product_code)
    if normalized_product_code not in ALLOWED_PRODUCT_GRANTS:
        raise HTTPException(status_code=400, detail="Invalid product_code.")

    with SessionLocal() as db:
        tenant = _load_tenant_or_404(db, tenant_id)
        old_state = build_license_snapshot(db, tenant)["product_access"]

        if normalized_product_code == PRODUCT_VALIDATION_CHECK:
            grant_scan_credit(
                db,
                tenant_id=tenant.tenant_id,
                product_code=normalized_product_code,
                source="admin_manual",
            )
            action = "tenant.scan_credit.grant"
        elif normalized_product_code == PRODUCT_FULL_ANALYSIS:
            grant_product_entitlement(
                db,
                tenant_id=tenant.tenant_id,
                product_code=normalized_product_code,
                source="admin_manual",
                valid_until_utc=calculate_product_access_until(normalized_product_code),
            )
            action = "tenant.product_entitlement.grant"
        else:
            _grant_monitoring(db, tenant, normalized_product_code)
            action = "tenant.product_entitlement.grant"

        db.flush()
        new_state = build_license_snapshot(db, tenant)["product_access"]

        log_admin_event(
            db,
            admin_username=admin_username,
            action=action,
            target_type="tenant",
            target_id=tenant.tenant_id,
            details={
                "product_code": normalized_product_code,
                "source": "admin_manual",
                "reason": "explicit product grant",
                "company_id": tenant.bc_company_id,
                "environment_name": tenant.bc_environment_name or tenant.environment_name,
                "old_state": {
                    "free_assessment_used": old_state["free_assessment_used"],
                    "premium_until": old_state["premium_until"],
                    "validation_credits": old_state["validation_credits"],
                    "monitoring_until": old_state["monitoring_until"],
                },
                "new_state": {
                    "free_assessment_used": new_state["free_assessment_used"],
                    "premium_until": new_state["premium_until"],
                    "validation_credits": new_state["validation_credits"],
                    "monitoring_until": new_state["monitoring_until"],
                },
                "validation_credit_delta": new_state["validation_credits"] - old_state["validation_credits"],
                "premium_until_delta": [old_state["premium_until"], new_state["premium_until"]],
                "monitoring_until_delta": [old_state["monitoring_until"], new_state["monitoring_until"]],
            },
        )
        db.commit()

    return _admin_tenant_redirect(tenant_id)


@router.post("/admin/tenant/{tenant_id}/revoke-product")
def revoke_tenant_product(
    tenant_id: str,
    product_code: str = Form(...),
    admin_username: str = Depends(require_admin),
):
    normalized_product_code = normalize_product_code(product_code)
    if normalized_product_code not in ALLOWED_PRODUCT_GRANTS:
        raise HTTPException(status_code=400, detail="Invalid product_code.")

    with SessionLocal() as db:
        tenant = _load_tenant_or_404(db, tenant_id)
        details = {"product_code": normalized_product_code}

        if normalized_product_code in ONE_TIME_PRODUCTS:
            details.update(_expire_one_time_sources(db, tenant.tenant_id, {normalized_product_code}))
            details["entitlements"] = _deactivate_entitlements(db, tenant.tenant_id, {normalized_product_code})
            tenant.premium_until_utc = utc_now() - timedelta(seconds=1)
            details["premium_revocation_scope"] = "all_one_time_premium_access"
        else:
            details.update(_disable_monitoring_sources(db, tenant))

        log_admin_event(
            db,
            admin_username=admin_username,
            action="tenant.product.revoke",
            target_type="tenant",
            target_id=tenant.tenant_id,
            details=details,
        )
        db.commit()

    return _admin_tenant_redirect(tenant_id)


@router.post("/admin/tenant/{tenant_id}/add-credit")
def add_tenant_scan_credit(
    tenant_id: str,
    count: int = Form(1),
    product_code: str = Form(PRODUCT_VALIDATION_CHECK),
    admin_username: str = Depends(require_admin),
):
    normalized_count = max(1, min(int(count or 1), 100))
    normalized_product_code = normalize_product_code(product_code)
    if normalized_product_code != PRODUCT_VALIDATION_CHECK:
        raise HTTPException(status_code=400, detail="Only Validation Check grants scan credits.")

    with SessionLocal() as db:
        tenant = _load_tenant_or_404(db, tenant_id)
        for _ in range(normalized_count):
            grant_scan_credit(
                db,
                tenant_id=tenant.tenant_id,
                product_code=normalized_product_code,
                source="admin_credit_adjustment",
            )
        log_admin_event(
            db,
            admin_username=admin_username,
            action="tenant.scan_credit.add",
            target_type="tenant",
            target_id=tenant.tenant_id,
            details={"count": normalized_count, "product_code": normalized_product_code},
        )
        db.commit()

    return _admin_tenant_redirect(tenant_id)


@router.post("/admin/tenant/{tenant_id}/remove-credit")
def remove_tenant_scan_credit(
    tenant_id: str,
    count: int = Form(1),
    admin_username: str = Depends(require_admin),
):
    normalized_count = max(1, min(int(count or 1), 100))
    with SessionLocal() as db:
        tenant = _load_tenant_or_404(db, tenant_id)
        credits = db.scalars(
            select(TenantScanCredit)
            .where(TenantScanCredit.tenant_id == tenant.tenant_id, TenantScanCredit.status == "available")
            .order_by(TenantScanCredit.created_at_utc.desc(), TenantScanCredit.id.desc())
            .limit(normalized_count)
        ).all()
        removed = 0
        for credit in credits:
            credit.status = "revoked"
            db.flush()
            db.add(CreditLedgerEntry(
                tenant_id=tenant.tenant_id,
                credit_id=credit.id,
                source_purchase_id=credit.source_purchase_id,
                product_code=credit.product_code,
                operation_type="MANUAL_ADJUSTMENT",
                amount=-1,
                balance_after=scan_credit_count(db, tenant.tenant_id),
                reason="Credit revoked by administrator",
                created_at_utc=utc_now(),
            ))
            removed += 1
        log_admin_event(
            db,
            admin_username=admin_username,
            action="tenant.scan_credit.remove",
            target_type="tenant",
            target_id=tenant.tenant_id,
            details={"requested": normalized_count, "removed": removed},
        )
        db.commit()

    return _admin_tenant_redirect(tenant_id)


@router.post("/admin/tenant/{tenant_id}/reset-credits")
def reset_tenant_scan_credits(tenant_id: str, admin_username: str = Depends(require_admin)):
    with SessionLocal() as db:
        tenant = _load_tenant_or_404(db, tenant_id)
        credits = db.scalars(
            select(TenantScanCredit).where(
                TenantScanCredit.tenant_id == tenant.tenant_id,
                TenantScanCredit.status == "available",
            )
        ).all()
        for credit in credits:
            credit.status = "revoked"
            db.flush()
            db.add(CreditLedgerEntry(
                tenant_id=tenant.tenant_id,
                credit_id=credit.id,
                source_purchase_id=credit.source_purchase_id,
                product_code=credit.product_code,
                operation_type="MANUAL_ADJUSTMENT",
                amount=-1,
                balance_after=scan_credit_count(db, tenant.tenant_id),
                reason="Available credits reset by administrator",
                created_at_utc=utc_now(),
            ))
        log_admin_event(
            db,
            admin_username=admin_username,
            action="tenant.scan_credit.reset",
            target_type="tenant",
            target_id=tenant.tenant_id,
            details={"revoked": len(credits)},
        )
        db.commit()

    return _admin_tenant_redirect(tenant_id)


@router.post("/admin/tenant/{tenant_id}/extend-access")
def extend_tenant_access(
    tenant_id: str,
    days: int = Form(7),
    action_value: str | None = Form(default=None),
    admin_username: str = Depends(require_admin),
):
    normalized_action = (action_value or "").strip().lower()
    normalized_days = max(1, min(int(days or 7), 365))

    with SessionLocal() as db:
        tenant = _load_tenant_or_404(db, tenant_id)
        if normalized_action == "expire":
            details = _expire_one_time_sources(db, tenant.tenant_id, set(ONE_TIME_PRODUCTS))
            details["entitlements"] = _deactivate_entitlements(db, tenant.tenant_id, set(ONE_TIME_PRODUCTS))
            tenant.premium_until_utc = utc_now() - timedelta(seconds=1)
            details["premium_until_utc"] = tenant.premium_until_utc.isoformat()
            action_name = "tenant.access.expire"
        else:
            entitlement = _extend_one_time_access(db, tenant.tenant_id, normalized_days)
            details = {
                "days": normalized_days,
                "valid_until_utc": entitlement.valid_until_utc.isoformat() if entitlement.valid_until_utc else None,
            }
            action_name = "tenant.access.extend"

        log_admin_event(
            db,
            admin_username=admin_username,
            action=action_name,
            target_type="tenant",
            target_id=tenant.tenant_id,
            details=details,
        )
        db.commit()

    return _admin_tenant_redirect(tenant_id)


@router.post("/admin/tenant/{tenant_id}/enable-monitoring")
def enable_tenant_monitoring(
    tenant_id: str,
    product_code: str = Form(PRODUCT_MONITORING_MONTHLY),
    admin_username: str = Depends(require_admin),
):
    normalized_product_code = normalize_product_code(product_code)
    if normalized_product_code not in {PRODUCT_MONITORING_MONTHLY, PRODUCT_MONITORING_ANNUAL}:
        raise HTTPException(status_code=400, detail="Invalid monitoring product_code.")

    with SessionLocal() as db:
        tenant = _load_tenant_or_404(db, tenant_id)
        _grant_monitoring(db, tenant, normalized_product_code)
        log_admin_event(
            db,
            admin_username=admin_username,
            action="tenant.monitoring.enable",
            target_type="tenant",
            target_id=tenant.tenant_id,
            details={"product_code": normalized_product_code},
        )
        db.commit()

    return _admin_tenant_redirect(tenant_id)


@router.post("/admin/tenant/{tenant_id}/disable-monitoring")
def disable_tenant_monitoring(tenant_id: str, admin_username: str = Depends(require_admin)):
    with SessionLocal() as db:
        tenant = _load_tenant_or_404(db, tenant_id)
        details = _disable_monitoring_sources(db, tenant)
        log_admin_event(
            db,
            admin_username=admin_username,
            action="tenant.monitoring.disable",
            target_type="tenant",
            target_id=tenant.tenant_id,
            details=details,
        )
        db.commit()

    return _admin_tenant_redirect(tenant_id)


@router.post("/admin/tenant/{tenant_id}/reset-licensing")
def reset_tenant_licensing(tenant_id: str, admin_username: str = Depends(require_admin)):
    with SessionLocal() as db:
        tenant = _load_tenant_or_404(db, tenant_id)
        one_time_details = _expire_one_time_sources(db, tenant.tenant_id, set(ONE_TIME_PRODUCTS))
        monitoring_details = _disable_monitoring_sources(db, tenant)
        entitlements = db.scalars(
            select(TenantProductEntitlement).where(
                TenantProductEntitlement.tenant_id == tenant.tenant_id,
                TenantProductEntitlement.status == "active",
            )
        ).all()
        now = utc_now()
        for entitlement in entitlements:
            entitlement.status = "revoked"
            entitlement.valid_until_utc = now - timedelta(seconds=1)
            entitlement.updated_at_utc = now
        tenant.premium_until_utc = now - timedelta(seconds=1)
        tenant.current_plan = "free"
        tenant.license_status = "expired"
        log_admin_event(
            db,
            admin_username=admin_username,
            action="tenant.product_licensing.reset",
            target_type="tenant",
            target_id=tenant.tenant_id,
            details={
                "one_time": one_time_details,
                "monitoring": monitoring_details,
                "entitlements": len(entitlements),
            },
        )
        db.commit()

    return _admin_tenant_redirect(tenant_id)


@router.post("/admin/tenant/{tenant_id}/reset-registration")
def reset_tenant_registration(tenant_id: str, admin_username: str = Depends(require_admin)):
    if (settings.ENV or "").strip().lower() == "prod":
        raise HTTPException(status_code=403, detail="Reset registration is disabled in production.")

    with SessionLocal() as db:
        tenant = _load_tenant_or_404(db, tenant_id)
        tenant.api_token = None
        tenant.api_token_hash = None
        tenant.last_seen_at_utc = None
        log_admin_event(
            db,
            admin_username=admin_username,
            action="tenant.registration.reset",
            target_type="tenant",
            target_id=tenant.tenant_id,
            details={"env": settings.ENV},
        )
        db.commit()

    return _admin_tenant_redirect(tenant_id)


@router.post("/admin/tenants/{tenant_id}/delete")
def delete_tenant(tenant_id: str, admin_username: str = Depends(require_admin)):
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == tenant_id))
        if tenant is None:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        from app.services.revision_retention_service import protect_tenant_deletion
        protect_tenant_deletion(db, tenant_id)
        log_admin_event(
            db,
            admin_username=admin_username,
            action="tenant.delete",
            target_type="tenant",
            target_id=tenant.tenant_id,
            details={"environment_name": tenant.environment_name},
        )
        _delete_tenant_dependents(db, tenant)
        db.delete(tenant)
        db.commit()

    return RedirectResponse(url="/admin/tenants", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/config/issue-costs/hourly-rate")
def update_issue_cost_hourly_rate(
    hourly_rate_eur: float = Form(...),
    admin_username: str = Depends(require_admin),
):
    with SessionLocal() as db:
        ensure_default_impact_config(db)

        row = db.get(ImpactSettingsConfig, "default_hourly_rate_eur")
        if row is None:
            row = ImpactSettingsConfig(
                key="default_hourly_rate_eur",
                title="Default hourly rate (EUR)",
            )
            db.add(row)

        before = float(row.value_number or 0.0)
        row.value_number = max(float(hourly_rate_eur or 0.0), 0.0)
        log_admin_event(
            db,
            admin_username=admin_username,
            action="config.impact_setting.update",
            target_type="impact_settings_config",
            target_id=row.key,
            details={
                "before": {"value_number": before},
                "after": {"value_number": float(row.value_number)},
            },
        )
        db.commit()

    return RedirectResponse(url="/admin/config/issue-costs", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/config/issue-costs/{code}")
def update_issue_cost(
    code: str,
    title: str = Form(...),
    minutes_per_occurrence: float = Form(...),
    probability: float = Form(...),
    frequency_per_year: float = Form(...),
    is_active: str | None = Form(default=None),
    admin_username: str = Depends(require_admin),
):
    with SessionLocal() as db:
        ensure_default_impact_config(db)

        row = db.get(IssueImpactConfig, code)
        if row is None:
            row = IssueImpactConfig(code=code)
            db.add(row)

        before = {
            "title": row.title,
            "minutes_per_occurrence": float(row.minutes_per_occurrence or 0.0),
            "probability": float(row.probability or 0.0),
            "frequency_per_year": float(row.frequency_per_year or 0.0),
            "is_active": bool(row.is_active),
        }
        row.title = title.strip()
        row.minutes_per_occurrence = max(float(minutes_per_occurrence or 0.0), 0.0)
        row.probability = min(max(float(probability or 0.0), 0.0), 1.0)
        row.frequency_per_year = max(float(frequency_per_year or 0.0), 0.0)
        row.is_active = is_active == "on"
        log_admin_event(
            db,
            admin_username=admin_username,
            action="config.issue_impact.update",
            target_type="issue_impact_config",
            target_id=code,
            details={
                "before": before,
                "after": {
                    "title": row.title,
                    "minutes_per_occurrence": float(row.minutes_per_occurrence),
                    "probability": float(row.probability),
                    "frequency_per_year": float(row.frequency_per_year),
                    "is_active": bool(row.is_active),
                },
            },
        )
        db.commit()

    return RedirectResponse(url="/admin/config/issue-costs", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/config/product-pricing/{product_key}")
def update_product_pricing(
    product_key: str,
    display_name: str = Form(...),
    price_cents: int = Form(...),
    currency: str = Form(...),
    billing_interval: str = Form(...),
    is_active: str | None = Form(default=None),
    admin_username: str = Depends(require_admin),
):
    normalized_key = normalize_product_code(product_key)
    normalized_currency = (currency or "").strip().upper()
    normalized_interval = (billing_interval or "").strip().lower()
    normalized_display_name = (display_name or "").strip()
    try:
        validate_product_pricing_update(
            product_key=normalized_key,
            display_name=normalized_display_name,
            price_cents=int(price_cents),
            currency=normalized_currency,
            billing_interval=normalized_interval,
        )
    except (TypeError, ValueError, ProductPricingValidationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "Invalid product pricing update.") from exc

    with SessionLocal() as db:
        ensure_default_product_pricing(db)
        row = db.get(ProductPricingConfig, normalized_key)
        if row is None:
            row = ProductPricingConfig(product_key=normalized_key, updated_at_utc=utc_now())
            db.add(row)

        before = {
            "display_name": row.display_name,
            "price_cents": int(row.price_cents or 0),
            "currency": row.currency,
            "billing_interval": row.billing_interval,
            "is_active": bool(row.is_active),
        }
        row.display_name = normalized_display_name
        row.price_cents = int(price_cents)
        row.currency = normalized_currency
        row.billing_interval = normalized_interval
        row.is_active = is_active == "on"
        row.updated_at_utc = utc_now()
        log_admin_event(
            db,
            admin_username=admin_username,
            action="config.product_pricing.update",
            target_type="product_pricing_config",
            target_id=normalized_key,
            details={
                "before": before,
                "after": {
                    "display_name": row.display_name,
                    "price_cents": int(row.price_cents),
                    "currency": row.currency,
                    "billing_interval": row.billing_interval,
                    "is_active": bool(row.is_active),
                },
            },
        )
        db.commit()

    return RedirectResponse(url="/admin/config/license-pricing", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/config/product-pricing-matrix/{product_key}/{pricing_tier}")
def update_product_pricing_matrix(
    product_key: str,
    pricing_tier: str,
    max_records: str | None = Form(default=None),
    amount_cents: str | None = Form(default=None),
    currency: str = Form("EUR"),
    billing_interval: str = Form(...),
    display_name_de: str = Form(...),
    display_name_en: str = Form(...),
    stripe_price_id: str | None = Form(default=None),
    is_active: str | None = Form(default=None),
    admin_username: str = Depends(require_admin),
):
    normalized_key = normalize_product_code(product_key)
    normalized_tier = (pricing_tier or "").strip().lower()
    if normalized_key not in PRODUCT_PRICING_MATRIX_DEFAULTS:
        raise HTTPException(status_code=400, detail="Unknown product key.")
    allowed_tiers = V2_TIER_ORDER if normalized_key in NEW_ACCESS_PRODUCTS else PRICING_TIER_ORDER
    if normalized_tier not in allowed_tiers:
        raise HTTPException(status_code=400, detail="Unknown pricing tier.")

    normalized_currency = (currency or "").strip().upper()
    if normalized_currency != "EUR":
        raise HTTPException(status_code=400, detail="Only EUR pricing is supported.")
    normalized_interval = (billing_interval or "").strip().lower()
    if normalized_interval not in {"one_time", "month", "year", "contact_sales"}:
        raise HTTPException(status_code=400, detail="Invalid billing interval.")

    parsed_amount_cents: int | None = None
    if str(amount_cents or "").strip():
        parsed_amount_cents = int(str(amount_cents).strip())
        if parsed_amount_cents < 0:
            raise HTTPException(status_code=400, detail="Price must not be negative.")
    if normalized_interval != "contact_sales" and parsed_amount_cents is None:
        raise HTTPException(status_code=400, detail="Price is required unless interval is contact_sales.")
    # New paid one-time passes must never be activated at zero price, nor
    # without a separately configured Stripe price for this exact tier.
    if normalized_key in NEW_ACCESS_PRODUCTS and is_active == "on":
        if normalized_interval != "one_time" or parsed_amount_cents is None or parsed_amount_cents <= 0:
            raise HTTPException(status_code=400, detail="Active v2 access products require a positive one-time price.")
        if not (stripe_price_id or "").strip():
            raise HTTPException(status_code=400, detail="Active v2 access products require a tier-specific Stripe Price ID.")

    parsed_max_records: int | None = (V2_TIER_MAX_RECORDS if normalized_key in NEW_ACCESS_PRODUCTS else PRICING_TIER_MAX_RECORDS)[normalized_tier]
    if str(max_records or "").strip():
        parsed_max_records = int(str(max_records).strip())
        if parsed_max_records < 0:
            raise HTTPException(status_code=400, detail="Max records must not be negative.")

    with SessionLocal() as db:
        ensure_default_product_pricing_matrix(db)
        row = db.scalar(
            select(ProductPricingMatrixConfig).where(
                ProductPricingMatrixConfig.product_key == normalized_key,
                ProductPricingMatrixConfig.pricing_tier == normalized_tier,
            )
        )
        if row is None:
            row = ProductPricingMatrixConfig(
                product_key=normalized_key,
                pricing_tier=normalized_tier,
                updated_at_utc=utc_now(),
            )
            db.add(row)

        before = {
            "max_records": row.max_records,
            "amount_cents": row.amount_cents,
            "currency": row.currency,
            "billing_interval": row.billing_interval,
            "display_name_de": row.display_name_de,
            "display_name_en": row.display_name_en,
            "stripe_price_id": row.stripe_price_id,
            "is_active": bool(row.is_active),
        }
        row.max_records = parsed_max_records
        row.amount_cents = parsed_amount_cents
        row.currency = normalized_currency
        row.billing_interval = normalized_interval
        row.display_name_de = (display_name_de or "").strip()
        row.display_name_en = (display_name_en or "").strip()
        row.stripe_price_id = (stripe_price_id or "").strip() or None
        row.is_active = is_active == "on"
        row.updated_at_utc = utc_now()
        log_admin_event(
            db,
            admin_username=admin_username,
            action="config.product_pricing_matrix.update",
            target_type="product_pricing_matrix_config",
            target_id=f"{normalized_key}:{normalized_tier}",
            details={
                "before": before,
                "after": {
                    "max_records": row.max_records,
                    "amount_cents": row.amount_cents,
                    "currency": row.currency,
                    "billing_interval": row.billing_interval,
                    "display_name_de": row.display_name_de,
                    "display_name_en": row.display_name_en,
                    "stripe_price_id": row.stripe_price_id,
                    "is_active": bool(row.is_active),
                },
            },
        )
        db.commit()

    return RedirectResponse(url="/admin/config/license-pricing", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/config/email-templates/{template_key}")
def update_admin_email_template(
    template_key: str,
    subject_template: str = Form(...),
    html_template: str = Form(...),
    admin_username: str = Depends(require_admin),
):
    normalized_key = (template_key or "").strip()
    if normalized_key not in DEFAULT_ADMIN_EMAIL_TEMPLATES:
        raise HTTPException(status_code=404, detail="Email template not found.")
    if not (subject_template or "").strip():
        raise HTTPException(status_code=400, detail="subject_template is required.")
    if not (html_template or "").strip():
        raise HTTPException(status_code=400, detail="html_template is required.")

    with SessionLocal() as db:
        row = update_email_template(
            db,
            key=normalized_key,
            subject_template=subject_template,
            html_template=html_template,
        )
        log_admin_event(
            db,
            admin_username=admin_username,
            action="config.email_template.update",
            target_type="email_template",
            target_id=row.key,
            details={"updated_at_utc": row.updated_at_utc.isoformat()},
        )
        db.commit()

    return RedirectResponse(url="/admin/config/email-templates", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/config/site-translations")
def update_admin_site_translations(
    keys: list[str] = Form(default=[]),
    de_values: list[str] = Form(default=[]),
    en_values: list[str] = Form(default=[]),
    admin_username: str = Depends(require_admin),
):
    try:
        result = update_site_translations(keys, de_values, en_values)
    except (SiteTranslationConfigError, ValueError) as exc:
        details = getattr(exc, "details", None)
        message = str(exc)
        if details:
            message = f"{message} {details}"
        return RedirectResponse(
            url="/admin/config/site-translations?site_translation_status=error&site_translation_message="
            + quote_plus(message),
            status_code=status.HTTP_303_SEE_OTHER,
        )

    changed_keys = result["changed_keys"]
    with SessionLocal() as db:
        log_admin_event(
            db,
            admin_username=admin_username,
            action="update_site_translation",
            target_type="site_translation",
            target_id="bcsentinel.com",
            details={
                "changed_count": result["changed_count"],
                "changed_keys": changed_keys[:100],
                "truncated": len(changed_keys) > 100,
            },
        )
        db.commit()

    message = f"{result['changed_count']} Translation Keys gespeichert."
    return RedirectResponse(
        url="/admin/config/site-translations?site_translation_status=success&site_translation_message="
        + quote_plus(message),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/config/dashboard-translations")
def update_admin_dashboard_translations(
    keys: list[str] = Form(default=[]),
    de_values: list[str] = Form(default=[]),
    en_values: list[str] = Form(default=[]),
    admin_username: str = Depends(require_admin),
):
    try:
        result = update_dashboard_translations(keys, de_values, en_values)
    except ValueError as exc:
        return RedirectResponse(
            url="/admin/config/dashboard-translations?dashboard_translation_status=error&dashboard_translation_message="
            + quote_plus(str(exc)),
            status_code=status.HTTP_303_SEE_OTHER,
        )

    changed_keys = result["changed_keys"]
    with SessionLocal() as db:
        log_admin_event(
            db,
            admin_username=admin_username,
            action="update_dashboard_translation",
            target_type="dashboard_translation",
            target_id="analytics_dashboard",
            details={
                "changed_count": result["changed_count"],
                "changed_keys": changed_keys[:100],
                "truncated": len(changed_keys) > 100,
            },
        )
        db.commit()

    message = f"{result['changed_count']} Dashboard Translation Keys gespeichert."
    return RedirectResponse(
        url="/admin/config/dashboard-translations?dashboard_translation_status=success&dashboard_translation_message="
        + quote_plus(message),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/landingpage/pages")
@router.post("/admin/config/landingpage-pages")
def update_admin_landingpage_pages(
    visible_pages: list[str] = Form(default=[]),
    admin_username: str = Depends(require_admin),
):
    with SessionLocal() as db:
        try:
            before = list_landingpage_visibility(db)
            after = update_landingpage_visibility(db, set(visible_pages))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        log_admin_event(
            db,
            admin_username=admin_username,
            action="config.landingpage_visibility.update",
            target_type="landingpage_page_visibility",
            target_id="phase_1",
            details={"before": before, "after": after},
        )
        db.commit()

    return RedirectResponse(url="/admin/config/landingpage-pages", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/config/email-templates/{template_key}/test-send")
def test_admin_email_template(
    template_key: str,
    request: Request,
    test_recipient: str = Form(...),
    subject_template: str = Form(...),
    html_template: str = Form(...),
    admin_username: str = Depends(require_admin),
):
    normalized_key = (template_key or "").strip()
    if normalized_key not in DEFAULT_ADMIN_EMAIL_TEMPLATES:
        raise HTTPException(status_code=404, detail="Email template not found.")

    target_email = _normalize_email(test_recipient)
    if target_email is None:
        return RedirectResponse(
            url="/admin/config/email-templates?email_template_status=error&email_template_message="
            + quote_plus("Bitte eine gueltige Test-E-Mail angeben."),
            status_code=status.HTTP_303_SEE_OTHER,
        )

    subject, html_body = render_email_template_preview(
        subject_template=subject_template,
        html_template=html_template,
        context=_build_email_template_test_context(request),
    )
    ok, error = _send_html_email(
        target_email=target_email,
        subject=subject,
        html_body=html_body,
    )

    with SessionLocal() as db:
        log_admin_event(
            db,
            admin_username=admin_username,
            action="config.email_template.test_send",
            target_type="email_template",
            target_id=normalized_key,
            details={
                "recipient": target_email,
                "sent": ok,
                "error": error,
            },
        )
        db.commit()

    if ok:
        message = f"Testmail fuer {normalized_key} an {target_email} versendet."
        status_value = "success"
    else:
        message = error or "Testmail konnte nicht versendet werden."
        status_value = "error"

    return RedirectResponse(
        url="/admin/config/email-templates?email_template_status="
        + quote_plus(status_value)
        + "&email_template_message="
        + quote_plus(message),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/commissions/{commission_id}/status")
def update_commission_status(
    commission_id: int,
    status_value: str = Form(...),
    note: str = Form(default=""),
    admin_username: str = Depends(require_admin),
):
    normalized_status = (status_value or "").strip().lower()
    if normalized_status not in ALLOWED_COMMISSION_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid commission status.")

    with SessionLocal() as db:
        commission = db.scalar(
            select(PartnerCommission).where(PartnerCommission.id == commission_id)
        )
        if commission is None:
            raise HTTPException(status_code=404, detail="Commission not found.")

        previous_status = commission.status
        commission.status = normalized_status
        commission.note = (note or "").strip() or None
        if normalized_status == "approved" and commission.approved_at_utc is None:
            commission.approved_at_utc = utc_now()
        if normalized_status == "paid" and commission.paid_at_utc is None:
            commission.paid_at_utc = utc_now()
        log_admin_event(
            db,
            admin_username=admin_username,
            action="commission.status.update",
            target_type="partner_commission",
            target_id=str(commission.id),
            details={
                "tenant_id": commission.tenant_id,
                "provider_invoice_id": commission.provider_invoice_id,
                "before_status": previous_status,
                "after_status": normalized_status,
            },
        )
        db.commit()

        redirect_tenant_id = (commission.tenant_id or "").strip()

    if redirect_tenant_id:
        return RedirectResponse(
            url=f"/admin/tenants/{redirect_tenant_id}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return RedirectResponse(url="/admin/partners/commissions", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/partners/create")
def create_partner(
    name: str = Form(...),
    partner_code: str = Form(...),
    contact_email: str = Form(...),
    new_password: str = Form(...),
    default_commission_rate: float = Form(default=0.3),
    status_value: str = Form(default="active"),
    admin_username: str = Depends(require_admin),
):
    normalized_name = (name or "").strip()
    normalized_code = normalize_partner_code(partner_code)
    normalized_email = _normalize_email(contact_email)
    raw_password = (new_password or "").strip()
    normalized_status = (status_value or "").strip().lower()
    normalized_rate = float(default_commission_rate)

    if not normalized_name:
        raise HTTPException(status_code=400, detail="name is required.")
    if not normalized_code:
        raise HTTPException(status_code=400, detail="partner_code is required.")
    if normalized_status not in ALLOWED_PARTNER_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid partner status.")
    if normalized_rate < 0.0 or normalized_rate > 1.0:
        raise HTTPException(status_code=400, detail="default_commission_rate must be between 0 and 1.")
    if normalized_email is None:
        raise HTTPException(status_code=400, detail="contact_email is required.")
    if len(raw_password) < 8:
        raise HTTPException(status_code=400, detail="new_password must be at least 8 characters.")

    with SessionLocal() as db:
        existing = db.scalar(select(Partner).where(Partner.partner_code == normalized_code))
        if existing is not None:
            raise HTTPException(status_code=409, detail="partner_code already exists.")
        existing_email_owner = db.scalar(select(Partner).where(Partner.contact_email == normalized_email))
        if existing_email_owner is not None:
            raise HTTPException(status_code=409, detail="contact_email already exists.")

        row = Partner(
            name=normalized_name,
            partner_code=normalized_code,
            contact_email=normalized_email,
            password_hash=hash_api_token(raw_password),
            status=normalized_status,
            default_commission_rate=normalized_rate,
            created_at_utc=utc_now(),
            updated_at_utc=utc_now(),
        )
        db.add(row)
        log_admin_event(
            db,
            admin_username=admin_username,
            action="partner.create",
            target_type="partner",
            target_id=normalized_code,
            details={
                "name": normalized_name,
                "status": normalized_status,
                "default_commission_rate": normalized_rate,
                "contact_email": normalized_email,
            },
        )
        db.commit()

    return RedirectResponse(url="/admin/partners", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/partners/{partner_id}/update")
def update_partner(
    partner_id: int,
    name: str = Form(...),
    partner_code: str = Form(...),
    contact_email: str = Form(default=""),
    default_commission_rate: float = Form(...),
    status_value: str = Form(...),
    admin_username: str = Depends(require_admin),
):
    normalized_name = (name or "").strip()
    normalized_code = normalize_partner_code(partner_code)
    normalized_email = _normalize_email(contact_email)
    normalized_status = (status_value or "").strip().lower()
    normalized_rate = float(default_commission_rate)

    if not normalized_name:
        raise HTTPException(status_code=400, detail="name is required.")
    if not normalized_code:
        raise HTTPException(status_code=400, detail="partner_code is required.")
    if normalized_status not in ALLOWED_PARTNER_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid partner status.")
    if normalized_rate < 0.0 or normalized_rate > 1.0:
        raise HTTPException(status_code=400, detail="default_commission_rate must be between 0 and 1.")

    with SessionLocal() as db:
        row = db.scalar(select(Partner).where(Partner.id == partner_id))
        if row is None:
            raise HTTPException(status_code=404, detail="Partner not found.")

        existing_code_owner = db.scalar(
            select(Partner).where(Partner.partner_code == normalized_code, Partner.id != partner_id)
        )
        if existing_code_owner is not None:
            raise HTTPException(status_code=409, detail="partner_code already exists.")
        if normalized_email:
            existing_email_owner = db.scalar(
                select(Partner).where(Partner.contact_email == normalized_email, Partner.id != partner_id)
            )
            if existing_email_owner is not None:
                raise HTTPException(status_code=409, detail="contact_email already exists.")

        before = {
            "name": row.name,
            "partner_code": row.partner_code,
            "contact_email": row.contact_email,
            "status": row.status,
            "default_commission_rate": float(row.default_commission_rate or 0.0),
        }
        row.name = normalized_name
        row.partner_code = normalized_code
        row.contact_email = normalized_email
        row.status = normalized_status
        row.default_commission_rate = normalized_rate
        row.updated_at_utc = utc_now()
        log_admin_event(
            db,
            admin_username=admin_username,
            action="partner.update",
            target_type="partner",
            target_id=str(row.id),
            details={
                "before": before,
                "after": {
                    "name": row.name,
                    "partner_code": row.partner_code,
                    "contact_email": row.contact_email,
                    "status": row.status,
                    "default_commission_rate": float(row.default_commission_rate),
                },
            },
        )
        db.commit()

    return RedirectResponse(url="/admin/partners", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/partners/{partner_id}/credentials")
def set_partner_credentials(
    partner_id: int,
    contact_email: str = Form(...),
    new_password: str = Form(...),
    admin_username: str = Depends(require_admin),
):
    normalized_email = _normalize_email(contact_email)
    raw_password = (new_password or "").strip()
    if normalized_email is None:
        raise HTTPException(status_code=400, detail="contact_email is required.")
    if len(raw_password) < 8:
        raise HTTPException(status_code=400, detail="new_password must be at least 8 characters.")

    with SessionLocal() as db:
        partner = db.scalar(select(Partner).where(Partner.id == partner_id))
        if partner is None:
            raise HTTPException(status_code=404, detail="Partner not found.")

        existing_email_owner = db.scalar(
            select(Partner).where(Partner.contact_email == normalized_email, Partner.id != partner_id)
        )
        if existing_email_owner is not None:
            raise HTTPException(status_code=409, detail="contact_email already exists.")

        before_email = partner.contact_email
        partner.contact_email = normalized_email
        partner.password_hash = hash_api_token(raw_password)
        partner.updated_at_utc = utc_now()
        log_admin_event(
            db,
            admin_username=admin_username,
            action="partner.credentials.reset",
            target_type="partner",
            target_id=str(partner.id),
            details={
                "partner_code": partner.partner_code,
                "before_contact_email": before_email,
                "after_contact_email": normalized_email,
                "password_reset": True,
            },
        )
        db.commit()

    return RedirectResponse(url="/admin/partners", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/partners/{partner_id}/reset-link", response_class=HTMLResponse)
def generate_partner_reset_link(
    partner_id: int,
    request: Request,
    admin_username: str = Depends(require_admin),
):
    with SessionLocal() as db:
        partner = db.scalar(select(Partner).where(Partner.id == partner_id))
        if partner is None:
            raise HTTPException(status_code=404, detail="Partner not found.")

        token = create_token(
            {
                "sub": f"partner_reset:{partner.id}",
                "scope": "partner_reset",
                "partner_id": partner.id,
                "partner_code": partner.partner_code,
            }
        )
        reset_url = _partner_reset_url(request, token)
        log_admin_event(
            db,
            admin_username=admin_username,
            action="partner.credentials.reset_link.generate",
            target_type="partner",
            target_id=str(partner.id),
            details={
                "partner_code": partner.partner_code,
                "contact_email": partner.contact_email,
            },
        )
        db.commit()

    html = f"""
    <!doctype html>
    <html><head><meta charset="utf-8"><title>Partner Reset Link</title></head>
    <body style="font-family: Inter, Arial, sans-serif; margin: 24px;">
      <h2>Partner Reset Link</h2>
      <p>Partner: <strong>{partner.partner_code}</strong></p>
      <p>Use this link to reset password:</p>
      <p id="resetUrlWrap"><a id="resetUrl" href="{reset_url}" target="_blank" rel="noopener noreferrer">{reset_url}</a></p>
      <p>
        <button id="copyBtn" type="button" style="min-height: 34px; padding: 0 12px; border-radius: 8px; border: 1px solid #c7d2e7; background: #f5f8ff; cursor: pointer;">Copy Link</button>
        <span id="copyState" style="margin-left: 8px; color:#2f5f2f;"></span>
      </p>
      <p style="color:#666;">Token validity follows TOKEN_EXPIRE_MINUTES from backend settings.</p>
      <p><a href="/admin/partners">Back to Admin</a></p>
      <script>
        const copyBtn = document.getElementById("copyBtn");
        const copyState = document.getElementById("copyState");
        const resetUrl = document.getElementById("resetUrl").href;
        copyBtn.addEventListener("click", async () => {{
          try {{
            await navigator.clipboard.writeText(resetUrl);
            copyState.textContent = "Copied.";
          }} catch (_) {{
            copyState.textContent = "Copy failed. Please copy manually.";
          }}
        }});
      </script>
    </body></html>
    """
    return HTMLResponse(content=html)


@router.post("/admin/partners/{partner_id}/delete")
def delete_partner(
    partner_id: int,
    admin_username: str = Depends(require_admin),
):
    with SessionLocal() as db:
        partner = db.scalar(select(Partner).where(Partner.id == partner_id))
        if partner is None:
            raise HTTPException(status_code=404, detail="Partner not found.")

        referral_count = db.scalar(
            select(func.count(PartnerReferral.id)).where(PartnerReferral.partner_id == partner_id)
        ) or 0
        commission_count = db.scalar(
            select(func.count(PartnerCommission.id)).where(PartnerCommission.partner_id == partner_id)
        ) or 0
        if referral_count > 0 or commission_count > 0:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Partner has linked referrals or commissions and cannot be deleted. "
                    "Please keep partner inactive for audit/history."
                ),
            )

        log_admin_event(
            db,
            admin_username=admin_username,
            action="partner.delete",
            target_type="partner",
            target_id=str(partner.id),
            details={
                "partner_code": partner.partner_code,
                "name": partner.name,
                "contact_email": partner.contact_email,
            },
        )
        db.delete(partner)
        db.commit()

    return RedirectResponse(url="/admin/partners", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/partners/applications/{application_id}/status")
def update_partner_application_status(
    application_id: int,
    request: Request,
    status_value: str = Form(...),
    default_commission_rate: float = Form(default=0.30),
    admin_username: str = Depends(require_admin),
):
    normalized_status = (status_value or "").strip().lower()
    if normalized_status not in ALLOWED_PARTNER_APPLICATION_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid application status.")

    with SessionLocal() as db:
        application = db.scalar(select(PartnerApplication).where(PartnerApplication.id == application_id))
        if application is None:
            raise HTTPException(status_code=404, detail="Partner application not found.")

        before_status = application.status
        application.status = normalized_status
        application.reviewed_at_utc = utc_now() if normalized_status in {"reviewed", "accepted", "rejected"} else None

        created_or_updated_partner_id: int | None = None
        invite_sent = False
        invite_error: str | None = None
        if normalized_status == "accepted":
            normalized_email = _normalize_email(application.contact_email)
            if normalized_email is None:
                raise HTTPException(status_code=400, detail="Application contact_email is invalid.")

            partner = db.scalar(select(Partner).where(Partner.contact_email == normalized_email))
            if partner is None:
                seed = _derive_partner_code_seed(application.company_name, application.contact_name)
                partner = Partner(
                    name=(application.company_name or "").strip() or (application.contact_name or "").strip() or "Partner",
                    partner_code=_unique_partner_code(db, seed),
                    contact_email=normalized_email,
                    status="active",
                    default_commission_rate=float(default_commission_rate),
                    created_at_utc=utc_now(),
                    updated_at_utc=utc_now(),
                )
                db.add(partner)
                db.flush()
            else:
                partner.name = (application.company_name or "").strip() or partner.name
                partner.status = "active"
                partner.default_commission_rate = float(default_commission_rate)
                partner.updated_at_utc = utc_now()

            created_or_updated_partner_id = int(partner.id)
            token = create_token(
                {
                    "sub": f"partner_reset:{partner.id}",
                    "scope": "partner_reset",
                    "partner_id": partner.id,
                    "partner_code": partner.partner_code,
                }
            )
            reset_url = _partner_reset_url(request, token)
            invite_sent, invite_error = _send_partner_access_invite_email(
                target_email=partner.contact_email or "",
                contact_name=application.contact_name,
                reset_url=reset_url,
            )
            application.mail_status = "sent" if invite_sent else "failed"
            application.last_mail_error = None if invite_sent else (invite_error or "invite mail delivery failed")
            application.last_mail_sent_at_utc = utc_now() if invite_sent else None

        log_admin_event(
            db,
            admin_username=admin_username,
            action="partner.application.status.update",
            target_type="partner_application",
            target_id=str(application.id),
            details={
                "before_status": before_status,
                "after_status": normalized_status,
                "partner_id": created_or_updated_partner_id,
                "invite_sent": invite_sent,
                "invite_error": invite_error,
            },
        )
        db.commit()

    return RedirectResponse(url="/admin/partners/applications", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/admin/partners/applications.csv")
def export_partner_applications_csv(_: str = Depends(require_admin)):
    with SessionLocal() as db:
        rows = db.scalars(
            select(PartnerApplication).order_by(PartnerApplication.created_at_utc.desc(), PartnerApplication.id.desc())
        ).all()

    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "id",
            "created_at_utc",
            "company_name",
            "contact_name",
            "contact_email",
            "phone",
            "website",
            "country",
            "status",
            "mail_status",
            "last_mail_error",
            "source_page",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                row.id,
                row.created_at_utc.isoformat() if row.created_at_utc else "",
                row.company_name,
                row.contact_name,
                row.contact_email,
                row.phone or "",
                row.website or "",
                row.country or "",
                row.status,
                row.mail_status,
                row.last_mail_error or "",
                row.source_page or "",
            ]
        )

    csv_data = output.getvalue()
    return Response(
        content=csv_data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="partner-applications.csv"'},
    )


@router.post("/admin/tenants/{tenant_id}/referral")
def upsert_tenant_referral(
    tenant_id: str,
    partner_code: str = Form(default=""),
    attribution_source: str = Form(default="admin"),
    admin_username: str = Depends(require_admin),
):
    normalized_partner_code = normalize_partner_code(partner_code)
    normalized_source = (attribution_source or "admin").strip().lower() or "admin"

    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.tenant_id == tenant_id))
        if tenant is None:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        referral = db.scalar(
            select(PartnerReferral).where(PartnerReferral.tenant_id == tenant_id).limit(1)
        )

        if not normalized_partner_code:
            if referral is not None:
                previous_partner_id = referral.partner_id
                db.delete(referral)
                log_admin_event(
                    db,
                    admin_username=admin_username,
                    action="tenant.referral.remove",
                    target_type="tenant",
                    target_id=tenant_id,
                    details={"previous_partner_id": previous_partner_id},
                )
                db.commit()
            return RedirectResponse(
                url=f"/admin/tenants/{tenant_id}",
                status_code=status.HTTP_303_SEE_OTHER,
            )

        partner = db.scalar(select(Partner).where(Partner.partner_code == normalized_partner_code))
        if partner is None:
            raise HTTPException(status_code=400, detail="Invalid partner_code.")
        if (partner.status or "").strip().lower() != "active":
            raise HTTPException(status_code=400, detail="Partner is not active.")

        if referral is None:
            referral = PartnerReferral(
                partner_id=partner.id,
                tenant_id=tenant_id,
                referral_code=normalized_partner_code,
                attribution_source=normalized_source,
                attributed_at_utc=utc_now(),
            )
            db.add(referral)
            log_admin_event(
                db,
                admin_username=admin_username,
                action="tenant.referral.create",
                target_type="tenant",
                target_id=tenant_id,
                details={"partner_id": partner.id, "partner_code": normalized_partner_code},
            )
        else:
            before_partner_id = referral.partner_id
            referral.partner_id = partner.id
            referral.referral_code = normalized_partner_code
            referral.attribution_source = normalized_source
            referral.attributed_at_utc = utc_now()
            log_admin_event(
                db,
                admin_username=admin_username,
                action="tenant.referral.update",
                target_type="tenant",
                target_id=tenant_id,
                details={
                    "before_partner_id": before_partner_id,
                    "after_partner_id": partner.id,
                    "partner_code": normalized_partner_code,
                },
            )

        db.commit()

    return RedirectResponse(
        url=f"/admin/tenants/{tenant_id}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/admin/commissions/payouts.csv")
def export_partner_payouts_csv(_: str = Depends(require_admin)):
    with SessionLocal() as db:
        rows = _load_partner_payout_rows(db)

    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "partner_id",
            "partner_name",
            "partner_code",
            "currency",
            "approved_items_count",
            "approved_total",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                row["partner_id"],
                row["partner_name"],
                row["partner_code"],
                row["currency"],
                row["items_count"],
                f'{row["approved_total"]:.2f}',
            ]
        )

    csv_data = output.getvalue()
    return Response(
        content=csv_data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="partner-payouts.csv"'},
    )


@router.post("/admin/commissions/payouts/close")
def close_partner_payout(
    partner_id: int = Form(...),
    currency: str = Form(...),
    admin_username: str = Depends(require_admin),
):
    normalized_currency = (currency or "").strip().upper()
    if not normalized_currency:
        raise HTTPException(status_code=400, detail="currency is required.")

    with SessionLocal() as db:
        partner = db.scalar(select(Partner).where(Partner.id == partner_id))
        if partner is None:
            raise HTTPException(status_code=404, detail="Partner not found.")

        rows = db.scalars(
            select(PartnerCommission).where(
                PartnerCommission.partner_id == partner_id,
                PartnerCommission.currency == normalized_currency,
                PartnerCommission.status == "approved",
            )
        ).all()
        closed_at = utc_now()
        for row in rows:
            row.status = "paid"
            if row.approved_at_utc is None:
                row.approved_at_utc = closed_at
            row.paid_at_utc = closed_at
        log_admin_event(
            db,
            admin_username=admin_username,
            action="partner.payout.close",
            target_type="partner",
            target_id=str(partner_id),
            details={
                "currency": normalized_currency,
                "closed_items_count": len(rows),
            },
        )
        db.commit()

    return RedirectResponse(url="/admin/commissions/payouts", status_code=status.HTTP_303_SEE_OTHER)
