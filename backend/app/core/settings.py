from urllib.parse import urljoin

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.security.url_policy import UnsafeUrlError, normalize_service_base_url


class Settings(BaseSettings):
    # === CORE ===
    # Safety-sensitive DEV-only capabilities must never be enabled merely
    # because a deployment omitted ENV.  Consumers must use an explicit
    # allowlist rather than treating this as an implicit development default.
    ENV: str | None = None

    # === SECURITY ===
    SECRET_KEY: str
    ADMIN_USERNAME: str
    ADMIN_PASSWORD: str

    # === DATABASE ===
    DATABASE_URL: str

    # === TOKEN ===
    TOKEN_EXPIRE_MINUTES: int = 60
    CORS_ALLOW_ORIGINS: str | None = None
    APP_BASE_URL: str | None = None
    TENANT_REGISTRATION_INVITE_CODE: str | None = None
    PILOT_ENROLLMENT_ENABLED: bool = False  # Opt-in; legacy invites remain unchanged until approved.
    PILOT_ENROLLMENT_ADMIN_KEY: str | None = None  # Separate 32+ character operator secret, never logged.
    TENANT_REGISTRATION_RATE_LIMIT_ATTEMPTS: int = 5
    TENANT_REGISTRATION_RATE_LIMIT_WINDOW_SECONDS: int = 300
    ACCESS_MODEL_V2_ENABLED: bool = False  # Explicit rollout gate, old customer contracts unchanged.
    ACCESS_V2_PAID_CHECKOUT_ENABLED: bool = False  # Requires Stripe price, refund and chargeback acceptance.
    COMMERCIAL_CHECKOUT_ENABLED: bool = False  # New commercial-session endpoint is opt-in; legacy purchases unchanged.
    CUSTOMER_DASHBOARD_ENABLED: bool = False  # Report-only launch; enable only after access audit.
    QUICK_ASSESSMENT_ENABLED: bool = False  # Reserved for a later product release.
    DASHBOARD_LOGIN_MAX_FAILURES: int = 5
    DASHBOARD_LOGIN_LOCK_MINUTES: int = 15
    DASHBOARD_PASSWORD_RESET_EXPIRE_MINUTES: int = 30
    PARTNER_RESET_URL_BASE: str | None = None
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_USE_TLS: bool = True
    SMTP_FROM_EMAIL: str | None = None
    SMTP_FROM_NAME: str = "BCSentinel"
    CONTACT_INBOX_EMAIL: str = "support@bcsentinel.com"

    # BC-native v6 report viewer origin; no second account login required.
    REPORT_V6_VIEWER_BASE_URL: str | None = None
    # Separate origin for the independently hosted Free evidence-v2 viewer.
    REPORT_FREE_V2_VIEWER_BASE_URL: str | None = None
    WAITLIST_ADMIN_EMAIL: str = "admin@bcsentinel.com"

    # === CUSTOMER IDENTITY (OIDC) ===
    # Passwords, MFA and credential recovery remain provider-owned. BCSentinel
    # verifies the provider token and then resolves tenant membership itself.
    OIDC_ENABLED: bool = False
    OIDC_ISSUER: str | None = None
    OIDC_AUDIENCE: str | None = None
    OIDC_JWKS_URL: str | None = None
    OIDC_PROVIDER_KEY: str = "oidc"
    OIDC_EMAIL_CLAIM: str = "email"
    OIDC_NAME_CLAIM: str = "name"
    OIDC_HTTP_TIMEOUT_SECONDS: float = 5.0
    ACCOUNT_SESSION_MINUTES: int = 60

    # === BILLING (STRIPE) ===
    # Checkout uses Stripe Price objects (amount + interval). When list prices in
    # config/pricing_canonical.json or license_pricing_config change, create matching
    # new Prices in Stripe and update these env vars Ã¢â‚¬â€ see backend/README.md.
    STRIPE_SECRET_KEY: str | None = None
    STRIPE_WEBHOOK_SECRET: str | None = None
    STRIPE_PRICE_ID_ASSESSMENT: str | None = None
    STRIPE_PRICE_ID_VALIDATION_CHECK: str | None = None
    STRIPE_PRICE_ID_ACCESS_RENEWAL: str | None = None
    STRIPE_PRICE_ID_MONITORING_MONTHLY: str | None = None
    STRIPE_PRICE_ID_MONITORING_ANNUAL: str | None = None
    BILLING_SUCCESS_URL: str | None = None
    BILLING_CANCEL_URL: str | None = None
    BILLING_PORTAL_RETURN_URL: str | None = None
    SCAN_STALLED_AFTER_SECONDS: int = 14400
    SCAN_MAX_RUNTIME_SECONDS: int | None = 21600
    SCAN_LEASE_SECONDS: int = 14400
    SCAN_QUEUED_TIMEOUT_SECONDS: int = 600
    SCAN_MAX_ATTEMPTS: int = 3
    SCAN_RETRY_BACKOFF_SECONDS: int = 30
    SCAN_RECOVERY_INTERVAL_SECONDS: int = 60
    SCAN_RECOVERY_BATCH_SIZE: int = 100
    ANALYTICS_DEMO_MODE: bool = False

    model_config = SettingsConfigDict(
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()


def _normalize_url(value: str | None, *, allow_query: bool = False) -> str | None:
    try:
        return normalize_service_base_url(value, environment=settings.ENV, allow_query=allow_query)
    except UnsafeUrlError as exc:
        raise RuntimeError(str(exc)) from exc


def _default_dev_app_base_url() -> str:
    return "http://localhost:3000"


def _resolve_base_url() -> str | None:
    base_url = _normalize_url(settings.APP_BASE_URL)
    if base_url:
        return base_url

    if (settings.ENV or "").strip().lower() != "prod":
        return _default_dev_app_base_url()

    return None


def resolve_public_base_url() -> str | None:
    return _resolve_base_url()


def resolve_billing_url(setting_name: str) -> str:
    explicit_mapping = {
        "BILLING_SUCCESS_URL": settings.BILLING_SUCCESS_URL,
        "BILLING_CANCEL_URL": settings.BILLING_CANCEL_URL,
        "BILLING_PORTAL_RETURN_URL": settings.BILLING_PORTAL_RETURN_URL,
    }
    fallback_paths = {
        "BILLING_SUCCESS_URL": "/billing/success?session_id={CHECKOUT_SESSION_ID}",
        "BILLING_CANCEL_URL": "/billing/cancel",
        "BILLING_PORTAL_RETURN_URL": "/billing",
    }

    if setting_name not in explicit_mapping:
        raise RuntimeError(f"Unsupported billing URL setting: {setting_name}")

    explicit_url = _normalize_url(explicit_mapping[setting_name], allow_query=True)
    if explicit_url:
        return explicit_url

    base_url = _resolve_base_url()
    if base_url:
        return urljoin(f"{base_url}/", fallback_paths[setting_name].lstrip("/"))

    raise RuntimeError(
        f"{setting_name} is required. Set {setting_name} or APP_BASE_URL."
    )


def validate_settings() -> None:
    missing: list[str] = []

    if not settings.SECRET_KEY or not settings.SECRET_KEY.strip():
        missing.append("SECRET_KEY")

    if not settings.ADMIN_USERNAME or not settings.ADMIN_USERNAME.strip():
        missing.append("ADMIN_USERNAME")

    if not settings.ADMIN_PASSWORD or not settings.ADMIN_PASSWORD.strip():
        missing.append("ADMIN_PASSWORD")

    if not settings.DATABASE_URL or not settings.DATABASE_URL.strip():
        missing.append("DATABASE_URL")

    if missing:
        raise RuntimeError(
            f"Missing required environment variables: {', '.join(missing)}"
        )

    if settings.APP_BASE_URL:
        _normalize_url(settings.APP_BASE_URL)

    if settings.PARTNER_RESET_URL_BASE:
        _normalize_url(settings.PARTNER_RESET_URL_BASE)

    for setting_name in (
        "BILLING_SUCCESS_URL",
        "BILLING_CANCEL_URL",
        "BILLING_PORTAL_RETURN_URL",
    ):
        configured_value = getattr(settings, setting_name)
        if configured_value:
            _normalize_url(configured_value, allow_query=True)

    insecure_secret_values = {"changeme", "change-me", "dev_only_secret_key_change_me"}
    insecure_admin_password_values = {"changeme", "changeme-now", "admin", "password"}

    if settings.ENV.lower() == "prod":
        configured_cors = (settings.CORS_ALLOW_ORIGINS or "").strip()
        if not configured_cors:
            raise RuntimeError("CORS_ALLOW_ORIGINS is required in production.")
        configured_origins = {origin.strip() for origin in configured_cors.split(",") if origin.strip()}
        if "*" in configured_origins:
            raise RuntimeError("CORS_ALLOW_ORIGINS must not contain '*' in production.")
        if "https://dev.bcsentinel.com" in configured_origins:
            raise RuntimeError("CORS_ALLOW_ORIGINS must not contain dev origins in production.")
        for configured_origin in configured_origins:
            _normalize_url(configured_origin)

        if not _resolve_base_url():
            raise RuntimeError("APP_BASE_URL is required in production.")

        if not settings.PILOT_ENROLLMENT_ENABLED and not (settings.TENANT_REGISTRATION_INVITE_CODE or "").strip():
            raise RuntimeError(
                "TENANT_REGISTRATION_INVITE_CODE is required in production to prevent public tenant self-registration."
            )

        if settings.SECRET_KEY in insecure_secret_values or len(settings.SECRET_KEY) < 32:
            raise RuntimeError(
                "SECRET_KEY is insecure for production. Use a strong random value with at least 32 characters."
            )

        if settings.ADMIN_USERNAME.strip().lower() == "admin":
            # erlaubt, aber bewusst nur als Hinweis im Code-Kommentar dokumentiert;
            # kein Runtime-Block, damit dein bestehender Admin-Zugang weiter funktioniert
            pass

        if settings.ADMIN_PASSWORD in insecure_admin_password_values or len(settings.ADMIN_PASSWORD) < 16:
            raise RuntimeError(
                "ADMIN_PASSWORD is insecure for production. Use a strong password with at least 16 characters."
            )
