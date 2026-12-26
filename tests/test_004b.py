from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from ai_portal.cms_import import load_candidate_assets, load_candidate_products, validate_bundle
from ai_portal.content_schema import SCHEMA_V2, normalize_legacy_blocks, validate_blocks
from ai_portal.domains import canonicalize_public_host
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from tests.helpers import bind_session, csrf_token

ROOT = Path(__file__).resolve().parents[1]


def test_legacy_seed_home_can_save_as_v2(settings):
    pages = json.loads((ROOT / "src" / "ai_portal" / "fixtures" / "pages.json").read_text(encoding="utf-8"))
    home = pages["corporate"]["/"]["blocks"]
    cleaned = validate_blocks(
        normalize_legacy_blocks(home),
        schema_version=SCHEMA_V2,
        known_routes=set(pages["corporate"]),
    )
    assert cleaned[1]["items"][0]["title"] == "AICourse"
    app, editor, _row, _sid = bind_session(settings, "editor")
    client = TestClient(app)
    csrf = csrf_token(app, editor)
    revisions = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()
    published_home = revisions["published"]["pages"]["/"]
    saved = client.post(
        "/api/admin/sites/corporate/pages/batch",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={
            "locale": "zh-CN",
            "basePublishedRevision": 1,
            "schemaVersion": "portal.cms/v2",
            "changes": [{"action": "upsert", "route": "/", "page": published_home}],
        },
    )
    assert saved.status_code == 200, saved.text
    draft = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()["draft"]
    assert draft["pages"]["/"]["blocks"][1]["items"][0]["title"] == "AICourse"


def test_domain_request_verify_activate_and_reserved_hosts(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    admin_app, platform, _prow, _psid = bind_session(settings, "platformadmin")
    editor_client = TestClient(app)
    platform_client = TestClient(admin_app)
    editor_csrf = csrf_token(app, editor)
    platform_csrf = csrf_token(admin_app, platform)
    reserved = editor_client.post(
        "/api/admin/sites/corporate/domains/request",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"host": "teacher.mizhike.com"},
    )
    assert reserved.status_code == 400
    requested = editor_client.post(
        "/api/admin/sites/corporate/domains/request",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"host": "Alias.Example.Test"},
    )
    assert requested.status_code == 200, requested.text
    challenge = requested.json()["challenge"]
    pending = editor_client.get("/", headers={"Host": "alias.example.test"})
    assert pending.status_code == 404
    mismatch = editor_client.post(
        "/api/admin/sites/corporate/domains/verify",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"host": "alias.example.test", "txtValue": "wrong"},
    )
    assert mismatch.status_code == 400
    verified = editor_client.post(
        "/api/admin/sites/corporate/domains/verify",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"host": "alias.example.test", "txtValue": challenge},
    )
    assert verified.status_code == 200
    denied = editor_client.post(
        "/api/admin/sites/corporate/domains/activate",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"host": "alias.example.test", "tlsReady": True, "primary": False, "canonicalOrigin": "https://www.example.test"},
    )
    assert denied.status_code == 403
    activated = platform_client.post(
        "/api/admin/sites/corporate/domains/activate",
        cookies={SESSION_COOKIE: platform},
        headers={"X-CSRF-Token": platform_csrf},
        json={"host": "alias.example.test", "tlsReady": True, "primary": False, "canonicalOrigin": "https://www.example.test"},
    )
    assert activated.status_code == 200, activated.text
    redirected = platform_client.get("/products?utm_source=pilot&x=1", headers={"Host": "alias.example.test"}, follow_redirects=False)
    assert redirected.status_code == 308
    assert redirected.headers["location"].startswith("https://www.example.test/products")
    assert "utm_source=pilot" in redirected.headers["location"]
    assert "x=1" not in redirected.headers["location"]
    lookup = platform_client.get("/api/public/canonical?path=/products", headers={"Host": "alias.example.test"})
    assert lookup.status_code == 200
    assert lookup.json()["location"] == "https://www.example.test/products"
    posted = platform_client.post("/products", headers={"Host": "alias.example.test"}, follow_redirects=False)
    assert posted.status_code != 308
    unknown = platform_client.get("/", headers={"Host": "unknown.example.test"})
    assert unknown.status_code == 404
    disabled = platform_client.post(
        "/api/admin/sites/corporate/domains/disable",
        cookies={SESSION_COOKIE: platform},
        headers={"X-CSRF-Token": platform_csrf},
        json={"host": "alias.example.test"},
    )
    assert disabled.status_code == 200
    gone = platform_client.get("/", headers={"Host": "alias.example.test"})
    assert gone.status_code == 404


def test_draft_site_is_not_public_until_activation(settings):
    app, session_id, _ = __import__("tests.test_r1_hardening", fromlist=["_session"])._session(settings, "tenantadmin")
    client = TestClient(app)
    store = app.state.store
    store.create_site(
        site_id="draft-talent",
        tenant_id="demo-tenant-a",
        locale="zh-CN",
        theme="talent-engineer",
        host="draft-talent.example.test",
        brand="草稿学院",
        organization_id="org-a",
        activate=False,
    )
    hidden = client.get("/", headers={"Host": "draft-talent.example.test"})
    assert hidden.status_code == 404
    listed = client.get("/api/admin/sites", cookies={SESSION_COOKIE: session_id}).json()["sites"]
    assert any(item["site_id"] == "draft-talent" and item["status"] == "draft" for item in listed)


def test_talent_template_creates_unpublished_draft(settings):
    app, admin, _row, _sid = bind_session(settings, "tenantadmin")
    client = TestClient(app)
    csrf = csrf_token(app, admin)
    created = client.post(
        "/api/admin/sites/from-template",
        cookies={SESSION_COOKIE: admin},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "ai-engineer", "profileId": "ai-engineer"},
    )
    assert created.status_code == 200, created.text
    payload = created.json()
    assert payload["published"] is False
    assert payload["domainActivated"] is False
    assert payload["pages"] >= 10
    revisions = client.get("/api/admin/sites/ai-engineer/revisions", cookies={SESSION_COOKIE: admin}).json()
    assert revisions["published"] is None
    assert revisions["draft"]["pages"]["/programs"]
    public = client.get("/", headers={"Host": "engineer.mizhike.com"})
    assert public.status_code == 404
    education = client.get("/api/admin/sites/education/revisions", cookies={SESSION_COOKIE: admin})
    assert education.status_code in {200, 403}


def test_education_site_still_resolves(settings):
    app = create_portal_app(settings)
    client = TestClient(app)
    page = client.get("/", headers={"Host": "edu.example.test"})
    assert page.status_code == 200
    assert "知习行教育" in page.text or "课程" in page.text


def test_canonicalize_rejects_urls_ports_and_reserved():
    assert canonicalize_public_host("Engineer.Mizhike.COM") == "engineer.mizhike.com"
    for bad in ("https://engineer.mizhike.com", "engineer.mizhike.com:443", "teacher.mizhike.com", "career.mizhike.com", "127.0.0.1"):
        try:
            canonicalize_public_host(bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_forged_forwarded_host_still_rejected(settings):
    app = create_portal_app(replace(settings, trusted_proxy=False))
    client = TestClient(app)
    response = client.get("/api/public/site", headers={"Host": "www.example.test", "X-Forwarded-Host": "edu.example.test"})
    assert response.status_code == 200
    assert response.json()["siteId"] == "corporate"


def test_004b_bundles_validate_as_127_draft_pages():
    manifest = json.loads((ROOT / "content" / "004b" / "config" / "import_manifest.json").read_text(encoding="utf-8"))
    products = load_candidate_products()
    media_ids = {item["id"] for item in load_candidate_assets() if item.get("id")}
    total = 0
    for entry in manifest:
        bundle = json.loads((ROOT / "content" / "004b" / "bundles" / entry["bundle"]).read_text(encoding="utf-8"))
        result = validate_bundle(bundle, site_id=entry["siteId"], media_ids=media_ids, known_products=products)
        assert result["ok"], result["errors"]
        assert result["summary"]["pages"] == entry["pages"]
        total += result["summary"]["pages"]
    assert len(manifest) == 7
    assert total == 127


def test_youth_lead_requires_guardian_and_rejects_sensitive_data(settings):
    app = create_portal_app(settings)
    client = TestClient(app)
    store = app.state.store
    store.create_site(
        site_id="youth-ai",
        tenant_id="demo-tenant-a",
        locale="zh-CN",
        theme="talent-youth",
        host="youth.example.test",
        brand="青少年学院",
        organization_id="org-a",
        activate=True,
    )
    denied = client.post(
        "/api/public/leads",
        headers={"Host": "youth.example.test", "Idempotency-Key": "youth-1"},
        json={"contact": "parent@example.test", "purpose": "咨询适龄课程", "consent": True, "noticeVersion": "portal-privacy-v1"},
    )
    assert denied.status_code == 400
    sensitive = client.post(
        "/api/public/leads",
        headers={"Host": "youth.example.test", "Idempotency-Key": "youth-2"},
        json={
            "contact": "parent@example.test",
            "purpose": "请查看身份证和成绩单",
            "consent": True,
            "guardianConsent": True,
            "noticeVersion": "portal-privacy-v1",
        },
    )
    assert sensitive.status_code == 400
    accepted = client.post(
        "/api/public/leads",
        headers={"Host": "youth.example.test", "Idempotency-Key": "youth-3"},
        json={
            "contact": "parent@example.test",
            "purpose": "家长咨询适龄课程",
            "consent": True,
            "guardianConsent": True,
            "noticeVersion": "portal-privacy-v1",
        },
    )
    assert accepted.status_code == 202


def test_education_talent_directory_hides_unpublished_drafts(settings):
    app, admin, _row, _sid = bind_session(settings, "tenantadmin")
    client = TestClient(app)
    csrf = csrf_token(app, admin)
    created = client.post(
        "/api/admin/sites/from-template",
        cookies={SESSION_COOKIE: admin},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "ai-engineer", "profileId": "ai-engineer"},
    )
    assert created.status_code == 200, created.text
    education = client.get("/api/public/talent-directory", headers={"Host": "edu.example.test"})
    assert education.status_code == 200
    assert education.json()["items"] == []
    corporate = client.get("/api/public/talent-directory", headers={"Host": "www.example.test"})
    assert corporate.status_code == 404
    public = client.get("/", headers={"Host": "engineer.mizhike.com"})
    assert public.status_code == 404


def test_public_media_is_scoped_to_request_host(settings):
    app = create_portal_app(settings)
    client = TestClient(app)
    corporate = client.get("/api/public/pages", headers={"Host": "www.example.test"})
    assert corporate.status_code == 200
    media = corporate.json().get("media") or {}
    if not media:
        return
    asset_id = next(iter(media))
    same_site = client.get(f"/media/{asset_id}", headers={"Host": "www.example.test"})
    other_site = client.get(f"/media/{asset_id}", headers={"Host": "edu.example.test"})
    unknown_host = client.get(f"/media/{asset_id}", headers={"Host": "unknown.example.test"})
    assert same_site.status_code in {200, 304}
    assert unknown_host.status_code == 404
    if other_site.status_code == 200:
        assert other_site.headers.get("etag") != same_site.headers.get("etag")
    else:
        assert other_site.status_code == 404
