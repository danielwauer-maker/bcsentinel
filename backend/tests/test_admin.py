from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import select

from app.db import SessionLocal
from app.models import (
    AdminAuditEvent,
    CheckTranslation,
    ImpactSettingsConfig,
    IssueImpactConfig,
    Partner,
    PartnerReferral,
    Scan,
    ScanRunStatus,
    Tenant,
    TenantProductEntitlement,
    TenantScanCredit,
)
from app.services.impact_service import calculate_issue_impact, calculate_scan_commercials, get_impact_source, get_impact_definition
from app.services.product_license_service import build_license_snapshot


def _admin_auth_header() -> dict[str, str]:
    token = base64.b64encode(b"admin-test:admin-password-for-tests-123").decode("ascii")
    return {"Authorization": f"Basic {token}"}


def _admin_csrf(client, path: str = "/admin/config/issue-costs") -> dict[str, str]:
    response = client.get(path, headers=_admin_auth_header())
    assert response.status_code == 200
    token = client.cookies.get("bcs_csrf")
    assert token
    return {"csrf_token": token}


def test_admin_check_catalog_lists_and_updates_customer_overrides(client):
    list_response = client.get("/admin/config/check-catalog", headers=_admin_auth_header())
    assert list_response.status_code == 200
    assert "CUSTOMERS_MISSING_POSTCODE" in list_response.text
    assert "Debitoren ohne Postleitzahl" in list_response.text

    detail_path = "/admin/config/check-catalog/CUSTOMERS_MISSING_POSTCODE"
    detail_response = client.get(detail_path, headers=_admin_auth_header())
    assert detail_response.status_code == 200
    assert "Bewertungslogik" in detail_response.text
    assert "Standardtexte wiederherstellen" in detail_response.text

    update_response = client.post(
        detail_path,
        headers=_admin_auth_header(),
        data={
            **_admin_csrf(client, detail_path),
            "title_de": "Kundentitel",
            "short_description_de": "Kundenspezifische Kurzbeschreibung.",
            "recommendation_de": "Kundenspezifische Empfehlung.",
            "title_en": "Customer title",
            "short_description_en": "Customer-specific short description.",
            "recommendation_en": "Customer-specific recommendation.",
        },
        follow_redirects=False,
    )
    assert update_response.status_code == 303
    with SessionLocal() as db:
        translation = db.get(CheckTranslation, ("CUSTOMERS_MISSING_POSTCODE", "de-DE"))
        assert translation.title == "Kundentitel"
        assert translation.is_customized is True

    restore_response = client.post(
        f"{detail_path}/restore",
        headers=_admin_auth_header(),
        data=_admin_csrf(client, detail_path),
        follow_redirects=False,
    )
    assert restore_response.status_code == 303
    with SessionLocal() as db:
        translation = db.get(CheckTranslation, ("CUSTOMERS_MISSING_POSTCODE", "de-DE"))
        assert translation.title == "Debitoren ohne Postleitzahl"
        assert translation.is_customized is False


def test_admin_issue_cost_page_lists_estimated_loss_issue_inputs(client):
    response = client.get("/admin/config/issue-costs", headers=_admin_auth_header())

    assert response.status_code == 200
    assert "INTERNAL_HOURLY_RATE_EUR" in response.text
    assert "issue-costs-panel" in response.text
    assert "CUSTOMERS_MISSING_CITY" in response.text
    assert "minutes_per_occurrence" in response.text
    assert "frequency_per_year" in response.text


def test_admin_catalog_includes_fallbacks_without_creating_overrides(client):
    codes = ('GL_ENTRIES_MISSING_DIM1', 'GL_ENTRIES_MISSING_DIM2', 'GL_ENTRIES_MISSING_BOTH_DIMS')
    with SessionLocal() as db:
        assert all(db.get(IssueImpactConfig, code) is None for code in codes)
    response = client.get('/admin/config/issue-costs', headers=_admin_auth_header())
    assert response.status_code == 200
    assert all(code in response.text for code in codes)
    assert 'FALLBACK' in response.text
    assert 'Kein individueller Override gespeichert; Eingaben als Vorlage.' in response.text
    with SessionLocal() as db:
        assert all(db.get(IssueImpactConfig, code) is None for code in codes)


def test_impact_source_respects_active_and_inactive_overrides(client):
    code = 'GL_ENTRIES_MISSING_DIM1'
    with SessionLocal() as db:
        assert get_impact_source(db, code) == 'FALLBACK'
        assert get_impact_source(db, 'CUSTOMERS_MISSING_ADDRESS') == 'CUSTOM'
        explicit = db.get(IssueImpactConfig, 'CUSTOMERS_MISSING_ADDRESS')
        explicit.is_active = False
        db.add(IssueImpactConfig(code=code, title='override', minutes_per_occurrence=9, probability=0.5, frequency_per_year=3, is_active=True))
        db.commit()
        assert get_impact_source(db, 'CUSTOMERS_MISSING_ADDRESS') == 'EXPLICIT_DEFAULT'
        assert get_impact_source(db, code) == 'CUSTOM'
        assert get_impact_definition(db, code).minutes_per_occurrence == 9
        db.get(IssueImpactConfig, code).is_active = False
        db.commit()
        assert get_impact_source(db, code) == 'FALLBACK'
        assert get_impact_definition(db, code).minutes_per_occurrence == 5


def test_admin_shows_inactive_saved_override_separately_from_effective_fallback(client):
    code = 'GL_ENTRIES_MISSING_DIM1'
    with SessionLocal() as db:
        db.add(IssueImpactConfig(code=code, title='inaktiver Override', minutes_per_occurrence=9,
                                 probability=0.5, frequency_per_year=3, is_active=False))
        db.commit()
    response = client.get('/admin/config/issue-costs', headers=_admin_auth_header())
    assert response.status_code == 200
    form = response.text.split('action="/admin/config/issue-costs/' + code + '"', 1)[1].split('</form>', 1)[0]
    assert 'Effektiv: FALLBACK' in form
    assert '5 Min.' in form and '0.2' in form and '12/Jahr' in form
    assert 'Gespeicherter Override: inaktiv' in form
    assert 'name="minutes_per_occurrence" value="9.0"' in form
    assert 'name="probability" value="0.5"' in form
    assert 'name="frequency_per_year" value="3.0"' in form
    assert 'name="is_active" checked' not in form


def test_admin_creates_fallback_override_via_existing_api(client):
    code = 'GL_ENTRIES_MISSING_DIM1'
    response = client.post('/admin/config/issue-costs/' + code, headers=_admin_auth_header(),
        data={**_admin_csrf(client), 'title': 'GL dimension', 'minutes_per_occurrence': '7',
              'probability': '0.5', 'frequency_per_year': '4', 'is_active': 'on'}, follow_redirects=False)
    assert response.status_code == 303
    with SessionLocal() as db:
        assert get_impact_source(db, code) == 'CUSTOM'
        assert get_impact_definition(db, code).minutes_per_occurrence == 7


def test_admin_issue_cost_updates_change_estimated_loss_inputs(client):
    with SessionLocal() as db:
        before = calculate_issue_impact(db, "CUSTOMERS_MISSING_ADDRESS", 2)

    update_response = client.post(
        "/admin/config/issue-costs/CUSTOMERS_MISSING_ADDRESS",
        headers=_admin_auth_header(),
        data={
            **_admin_csrf(client),
            "title": "Customers missing address",
            "minutes_per_occurrence": "12",
            "probability": "1.0",
            "frequency_per_year": "10",
            "is_active": "on",
        },
        follow_redirects=False,
    )

    hourly_response = client.post(
        "/admin/config/issue-costs/hourly-rate",
        headers=_admin_auth_header(),
        data={**_admin_csrf(client), "hourly_rate_eur": "60"},
        follow_redirects=False,
    )

    assert update_response.status_code == 303
    assert hourly_response.status_code == 303

    with SessionLocal() as db:
        after = calculate_issue_impact(db, "CUSTOMERS_MISSING_ADDRESS", 2)
        hourly_rate = db.get(ImpactSettingsConfig, "default_hourly_rate_eur")

    assert hourly_rate is not None
    assert float(hourly_rate.value_number) == 60.0
    assert after == 240.0
    assert after != before


def test_admin_hourly_rate_changes_estimated_loss_and_potential_saving(client):
    issue = SimpleNamespace(
        code="CUSTOMERS_MISSING_ADDRESS",
        title="Customers missing address",
        category="general",
        severity="medium",
        affected_count=2,
        premium_only=False,
        recommendation_preview=None,
    )

    with SessionLocal() as db:
        before = calculate_scan_commercials(
            db,
            issues=[issue],
            total_records=1000,
            supplied_estimated_premium_price_monthly=99.0,
        )

    hourly_response = client.post(
        "/admin/config/issue-costs/hourly-rate",
        headers=_admin_auth_header(),
        data={**_admin_csrf(client), "hourly_rate_eur": "60"},
        follow_redirects=False,
    )

    assert hourly_response.status_code == 303

    with SessionLocal() as db:
        after = calculate_scan_commercials(
            db,
            issues=[issue],
            total_records=1000,
            supplied_estimated_premium_price_monthly=99.0,
        )

    assert after["estimated_loss_eur"] > before["estimated_loss_eur"]
    assert after["potential_saving_eur"] > before["potential_saving_eur"]


def test_admin_post_without_csrf_is_rejected(client):
    response = client.post(
        "/admin/config/issue-costs/hourly-rate",
        headers=_admin_auth_header(),
        data={"hourly_rate_eur": "60"},
        follow_redirects=False,
    )

    assert response.status_code == 403


def test_admin_tenant_numbers_are_creation_order_stable(client, tenant_factory):
    first = tenant_factory(tenant_id="ten_first")
    second = tenant_factory(tenant_id="ten_second")

    response = client.get("/admin/tenants", headers=_admin_auth_header())

    assert response.status_code == 200
    first_pos = response.text.index(first["tenant_id"])
    second_pos = response.text.index(second["tenant_id"])
    assert first_pos < second_pos
    assert "00001" in response.text
    assert "00002" in response.text


def test_admin_delete_tenant_removes_monitor_status_and_referral_dependents(client, tenant_factory):
    tenant = tenant_factory(tenant_id="ten_delete_me")
    now = datetime.now(timezone.utc)

    with SessionLocal() as db:
        partner = Partner(
            name="Delete Test Partner",
            partner_code="delete-test-partner",
            contact_email="delete-test@example.com",
            status="active",
            default_commission_rate=0.2,
            created_at_utc=now,
            updated_at_utc=now,
        )
        db.add(partner)
        db.flush()
        db.add(
            PartnerReferral(
                partner_id=partner.id,
                tenant_id=tenant["tenant_id"],
                referral_code="delete-test",
                attribution_source="manual",
                attributed_at_utc=now,
            )
        )
        db.add(
            ScanRunStatus(
                run_id="RUN_DELETE_TEST",
                tenant_id=tenant["tenant_id"],
                scan_mode="deep",
                status="queued",
                updated_at_utc=now,
            )
        )
        db.commit()

    response = client.post(
        f"/admin/tenants/{tenant['tenant_id']}/delete",
        headers=_admin_auth_header(),
        data=_admin_csrf(client, "/admin/tenants"),
        follow_redirects=False,
    )

    assert response.status_code == 303
    with SessionLocal() as db:
        assert db.scalar(select(Tenant).where(Tenant.tenant_id == tenant["tenant_id"])) is None
        assert db.scalar(select(ScanRunStatus).where(ScanRunStatus.tenant_id == tenant["tenant_id"])) is None
        assert db.scalar(select(PartnerReferral).where(PartnerReferral.tenant_id == tenant["tenant_id"])) is None
        event = db.query(AdminAuditEvent).filter(AdminAuditEvent.action == "tenant.delete").one()
        assert event.target_id == tenant["tenant_id"]


def _tenant_csrf(client, tenant_id: str) -> dict[str, str]:
    return _admin_csrf(client, f"/admin/tenants/{tenant_id}")


def _post_tenant_action(client, tenant_id: str, action: str, data: dict | None = None):
    return client.post(
        f"/admin/tenant/{tenant_id}/{action}",
        headers=_admin_auth_header(),
        data={**_tenant_csrf(client, tenant_id), **(data or {})},
        follow_redirects=False,
    )


def _license_snapshot(tenant_id: str) -> dict:
    with SessionLocal() as db:
        tenant = db.query(Tenant).filter(Tenant.tenant_id == tenant_id).one()
        return build_license_snapshot(db, tenant)


def test_admin_product_management_grant_and_revoke_product(client, tenant_factory):
    tenant = tenant_factory()

    grant_response = _post_tenant_action(
        client,
        tenant["tenant_id"],
        "grant-product",
        {"product_code": "assessment"},
    )
    snapshot_after_grant = _license_snapshot(tenant["tenant_id"])

    revoke_response = _post_tenant_action(
        client,
        tenant["tenant_id"],
        "revoke-product",
        {"product_code": "assessment"},
    )
    snapshot_after_revoke = _license_snapshot(tenant["tenant_id"])

    assert grant_response.status_code == 303
    assert snapshot_after_grant["scan_credits_available"] == 0
    assert snapshot_after_grant["assessment_access_active"] is True
    assert revoke_response.status_code == 303
    assert snapshot_after_revoke["scan_credits_available"] == 0
    assert snapshot_after_revoke["assessment_access_active"] is False


def test_admin_scan_credit_management_add_remove_and_reset(client, tenant_factory):
    tenant = tenant_factory()

    add_response = _post_tenant_action(client, tenant["tenant_id"], "add-credit", {"count": "5"})
    remove_response = _post_tenant_action(client, tenant["tenant_id"], "remove-credit", {"count": "1"})
    snapshot_after_remove = _license_snapshot(tenant["tenant_id"])
    reset_response = _post_tenant_action(client, tenant["tenant_id"], "reset-credits")
    snapshot_after_reset = _license_snapshot(tenant["tenant_id"])

    assert add_response.status_code == 303
    assert remove_response.status_code == 303
    assert snapshot_after_remove["scan_credits_available"] == 4
    assert reset_response.status_code == 303
    assert snapshot_after_reset["scan_credits_available"] == 0


def test_admin_monitoring_management_enable_and_disable(client, tenant_factory):
    tenant = tenant_factory()

    enable_response = _post_tenant_action(
        client,
        tenant["tenant_id"],
        "enable-monitoring",
        {"product_code": "monitoring_annual"},
    )
    snapshot_after_enable = _license_snapshot(tenant["tenant_id"])
    disable_response = _post_tenant_action(client, tenant["tenant_id"], "disable-monitoring")
    snapshot_after_disable = _license_snapshot(tenant["tenant_id"])

    assert enable_response.status_code == 303
    assert snapshot_after_enable["monitoring_active"] is True
    assert "monitoring_annual" in snapshot_after_enable["active_products"]
    assert disable_response.status_code == 303
    assert snapshot_after_disable["monitoring_active"] is False


def test_admin_access_management_extend_and_expire(client, tenant_factory, scan_factory):
    tenant = tenant_factory()
    scan_factory(tenant_id=tenant["tenant_id"], scan_id="ADMIN_ACCESS_HISTORY")
    with SessionLocal() as db:
        db.query(Tenant).filter_by(tenant_id=tenant["tenant_id"]).update({"free_assessment_used": True})
        db.commit()

    extend_response = _post_tenant_action(client, tenant["tenant_id"], "extend-access", {"days": "7"})
    snapshot_after_extend = _license_snapshot(tenant["tenant_id"])
    expire_response = _post_tenant_action(
        client,
        tenant["tenant_id"],
        "extend-access",
        {"action_value": "expire"},
    )
    snapshot_after_expire = _license_snapshot(tenant["tenant_id"])

    assert extend_response.status_code == 303
    assert snapshot_after_extend["product_access"]["premium_active"] is True
    assert snapshot_after_extend["product_access"]["capabilities"]["full_dashboard"] is True
    assert snapshot_after_extend["dashboard_access_until"]
    assert expire_response.status_code == 303
    access = snapshot_after_expire["product_access"]
    assert access["premium_active"] is False
    assert access["capabilities"]["full_dashboard"] is False
    assert access["capabilities"]["issues"] is False
    assert access["capabilities"]["actions"] is False
    assert access["capabilities"]["executive_report_full"] is False
    assert access["capabilities"]["monitoring"] is False
    assert access["capabilities"]["free_dashboard"] is False
    assert access["free_assessment_used"] is True


def test_admin_reset_licensing_clears_products_monitoring_credits_and_access(client, tenant_factory, scan_factory):
    tenant = tenant_factory()
    scan_factory(tenant_id=tenant["tenant_id"], scan_id="ADMIN_RESET_HISTORY")
    with SessionLocal() as db:
        db.query(Tenant).filter_by(tenant_id=tenant["tenant_id"]).update({"free_assessment_used": True})
        db.commit()
    _post_tenant_action(client, tenant["tenant_id"], "grant-product", {"product_code": "assessment"})
    _post_tenant_action(client, tenant["tenant_id"], "enable-monitoring", {"product_code": "monitoring_monthly"})
    _post_tenant_action(client, tenant["tenant_id"], "extend-access", {"days": "30"})

    reset_response = _post_tenant_action(client, tenant["tenant_id"], "reset-licensing")
    snapshot = _license_snapshot(tenant["tenant_id"])

    assert reset_response.status_code == 303
    assert snapshot["scan_credits_available"] == 0
    assert snapshot["monitoring_active"] is False
    assert snapshot["active_products"] == []
    access = snapshot["product_access"]
    assert access["premium_active"] is False
    assert access["validation_credits"] == 0
    assert access["capabilities"]["full_dashboard"] is False
    assert access["capabilities"]["issues"] is False
    assert access["capabilities"]["actions"] is False
    assert access["capabilities"]["executive_report_full"] is False
    assert access["capabilities"]["monitoring"] is False
    assert access["capabilities"]["free_dashboard"] is False
    assert access["free_assessment_used"] is True
    with SessionLocal() as db:
        assert db.query(Tenant).filter_by(tenant_id=tenant["tenant_id"]).one().free_assessment_used is True
        assert db.query(Scan).filter_by(tenant_id=tenant["tenant_id"]).count() == 1


def test_admin_reset_registration_is_dev_only_and_audited(client, tenant_factory):
    tenant = tenant_factory()

    response = _post_tenant_action(client, tenant["tenant_id"], "reset-registration")

    assert response.status_code == 303
    with SessionLocal() as db:
        row = db.query(Tenant).filter(Tenant.tenant_id == tenant["tenant_id"]).one()
        event = db.query(AdminAuditEvent).filter(AdminAuditEvent.action == "tenant.registration.reset").one()
        assert row.api_token is None
        assert row.api_token_hash is None
        assert row.last_seen_at_utc is None
        assert event.admin_username == "admin-test"


def test_admin_reset_registration_is_blocked_in_production(client, tenant_factory, settings_state):
    tenant = tenant_factory()
    settings_state(ENV="prod")

    response = _post_tenant_action(client, tenant["tenant_id"], "reset-registration")

    assert response.status_code == 403


def _site_translation_fixture(tmp_path, monkeypatch):
    import app.services.site_translation_service as site_translation_service

    landingpage_dir = tmp_path / "landingpage"
    lang_dir = landingpage_dir / "lang"
    lang_dir.mkdir(parents=True)
    de_path = lang_dir / "de.json"
    en_path = lang_dir / "en.json"
    de_path.write_text(
        json.dumps(
            {
                "brand_sub": "Data Quality & Business Impact for Business Central",
                "hero_title": "Deutscher Hero",
                "help_title": "Hilfe",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    en_path.write_text(
        json.dumps(
            {
                "brand_sub": "Data Quality & Business Impact for Business Central",
                "hero_title": "English hero",
                "help_title": "Help",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (landingpage_dir / "index.html").write_text(
        '<span data-i18n="brand_sub"></span><button data-i18n="shared_status_text"></button>',
        encoding="utf-8",
    )
    monkeypatch.setattr(site_translation_service, "LANDINGPAGE_DIR", landingpage_dir)
    monkeypatch.setattr(site_translation_service, "DE_TRANSLATIONS_PATH", de_path)
    monkeypatch.setattr(site_translation_service, "EN_TRANSLATIONS_PATH", en_path)
    return de_path, en_path


def test_admin_site_translations_page_lists_json_and_common_shared_keys(client, tmp_path, monkeypatch):
    _site_translation_fixture(tmp_path, monkeypatch)

    response = client.get("/admin/config/site-translations", headers=_admin_auth_header())

    assert response.status_code == 200
    assert "Uebersetzungen - bcsentinel.com" in response.text
    assert "Global / Header / Footer" in response.text
    assert "brand_sub" in response.text
    assert "hero_title" in response.text
    assert "shared_status_text" in response.text


def test_admin_site_translations_post_updates_de_en_json_and_audits(client, tmp_path, monkeypatch):
    de_path, en_path = _site_translation_fixture(tmp_path, monkeypatch)

    response = client.post(
        "/admin/config/site-translations",
        headers=_admin_auth_header(),
        data={
            **_admin_csrf(client, "/admin/config/site-translations"),
            "keys": ["brand_sub", "hero_title", "help_title"],
            "de_values": ["Claim DE", "Hero DE neu", "Hilfe"],
            "en_values": ["Claim EN", "Hero EN new", "Help"],
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert json.loads(de_path.read_text(encoding="utf-8"))["hero_title"] == "Hero DE neu"
    assert json.loads(en_path.read_text(encoding="utf-8"))["hero_title"] == "Hero EN new"

    with SessionLocal() as db:
        event = db.query(AdminAuditEvent).filter(AdminAuditEvent.action == "update_site_translation").one()
        assert event.admin_username == "admin-test"
        assert "hero_title" in event.details_json


def test_admin_site_translations_rejects_unknown_key_without_write(client, tmp_path, monkeypatch):
    de_path, _ = _site_translation_fixture(tmp_path, monkeypatch)
    before = de_path.read_text(encoding="utf-8")

    response = client.post(
        "/admin/config/site-translations",
        headers=_admin_auth_header(),
        data={
            **_admin_csrf(client, "/admin/config/site-translations"),
            "keys": ["unknown_key"],
            "de_values": ["x"],
            "en_values": ["y"],
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert "site_translation_status=error" in response.headers["location"]
    assert de_path.read_text(encoding="utf-8") == before


def test_landingpage_html_i18n_keys_exist_in_de_and_en_json():
    from app.services.site_translation_service import (
        DE_TRANSLATIONS_PATH,
        EN_TRANSLATIONS_PATH,
        discover_landingpage_i18n_keys,
        load_site_translation_json,
    )

    html_keys = discover_landingpage_i18n_keys()
    de_keys = set(load_site_translation_json(DE_TRANSLATIONS_PATH))
    en_keys = set(load_site_translation_json(EN_TRANSLATIONS_PATH))

    assert html_keys - de_keys == set()
    assert html_keys - en_keys == set()


def test_admin_site_translations_uses_configured_env_path(client, tmp_path, monkeypatch):
    landingpage_dir = tmp_path / "landingpage"
    lang_dir = landingpage_dir / "lang"
    lang_dir.mkdir(parents=True)
    (lang_dir / "de.json").write_text(json.dumps({"brand_sub": "Claim DE"}), encoding="utf-8")
    (lang_dir / "en.json").write_text(json.dumps({"brand_sub": "Claim EN"}), encoding="utf-8")
    (landingpage_dir / "index.html").write_text('<span data-i18n="brand_sub"></span>', encoding="utf-8")
    monkeypatch.setenv("SITE_TRANSLATIONS_PATH", str(lang_dir))

    response = client.get("/admin/config/site-translations", headers=_admin_auth_header())

    assert response.status_code == 200
    assert "Claim DE" in response.text
    assert "Claim EN" in response.text


def test_admin_site_translations_missing_files_returns_structured_page(client, tmp_path, monkeypatch):
    missing_dir = tmp_path / "missing-lang"
    monkeypatch.setenv("SITE_TRANSLATIONS_PATH", str(missing_dir))

    response = client.get("/admin/config/site-translations", headers=_admin_auth_header())

    assert response.status_code == 200
    assert "Landingpage translation files are not available." in response.text
    assert "configured_path" in response.text
    assert str(missing_dir) in response.text
    assert "missing_files" in response.text
