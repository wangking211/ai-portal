from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.catalog import snapshot_digest, verify_snapshot, CatalogUntrusted
from ai_portal.clients import load_client_secret
from ai_portal.config import load_settings
from ai_portal.keys import public_jwks, rotate_jwks
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app


def test_client_secrets_are_independent(settings):
    create_auth_app(settings)
    alpha = load_client_secret(settings, "rp-alpha")
    beta = load_client_secret(settings, "rp-beta")
    bff = load_client_secret(settings, "portal-bff")
    assert alpha != beta != bff
    assert alpha != "local-dev-client-secret"


def test_jwks_rotation_window_and_prune(settings):
    create_auth_app(settings)
    before = public_jwks(settings.jwks_path, overlap_seconds=settings.jwks_overlap_seconds)
    rotated = rotate_jwks(settings.jwks_path, overlap_seconds=settings.jwks_overlap_seconds)
    during = public_jwks(settings.jwks_path, overlap_seconds=settings.jwks_overlap_seconds)
    assert before["keys"][0]["kid"] in {item["kid"] for item in during["keys"]}
    pruned = public_jwks(settings.jwks_path, overlap_seconds=0)
    kids = {item["kid"] for item in pruned["keys"]}
    assert rotated["active_kid"] in kids
    assert before["keys"][0]["kid"] not in kids


def test_unverified_snapshot_is_not_labeled_signed(settings, tmp_path: Path):
    create_auth_app(settings)
    snapshot = settings.data_dir / "registry-snapshot.json"
    snapshot.write_text(json.dumps({"revision": "forged", "products": [{"productId": "aicourse"}]}), encoding="utf-8")
    from tests.test_r1_hardening import _session

    app, session_id, _ = _session(settings, "alice")
    payload = TestClient(app).get("/api/apps", cookies={SESSION_COOKIE: session_id}).json()
    sources = {item["registrySource"] for item in payload["apps"]}
    assert "signed-snapshot" not in sources
    assert "unverified-snapshot-ignored" in sources or "local-fixture" in sources


def test_verified_snapshot_rejects_tamper_and_userinfo():
    products = [{"productId": "aicourse", "launchUrl": "https://course.example/launch"}]
    good = {
        "revision": "r1",
        "sourceCommit": "abc",
        "digest": snapshot_digest(products),
        "products": products,
    }
    assert verify_snapshot(good)[0]["productId"] == "aicourse"
    bad = dict(good)
    bad["digest"] = "00"
    with pytest.raises(CatalogUntrusted):
        verify_snapshot(bad)
    evil = [{"productId": "aicourse", "launchUrl": "https://user:pass@evil.example/launch"}]
    with pytest.raises(CatalogUntrusted):
        verify_snapshot({"revision": "r1", "sourceCommit": "abc", "digest": snapshot_digest(evil), "products": evil})


def test_staging_boot_does_not_require_unused_demo_password(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("AI_PORTAL_DATA", str(tmp_path / "portal"))
    monkeypatch.setenv("AI_PORTAL_IDENTITY_DATA", str(tmp_path / "identity"))
    monkeypatch.setenv("DEMO_SEED", "false")
    monkeypatch.setenv("LOCAL_RP_ENABLED", "false")
    monkeypatch.setenv("INDEPENDENT_RP_ENABLED", "false")
    monkeypatch.setenv("AI_PORTAL_DEV_SINGLE_HOST", "false")
    monkeypatch.setenv("AI_PORTAL_JINJA_FALLBACK", "false")
    monkeypatch.setenv("AI_PORTAL_COOKIE_SECURE", "true")
    monkeypatch.setenv("AI_PORTAL_AUTH_ISSUER", "https://auth.example")
    monkeypatch.setenv("AI_PORTAL_PUBLIC_BASE", "https://www.example")
    monkeypatch.setenv("AI_PORTAL_DIRECTORY_TOKEN", "directory-token-value")
    monkeypatch.setenv("AI_PORTAL_PROXY_TOKEN", "proxy-token-value")
    monkeypatch.setenv("AI_PORTAL_HMAC_SECRET", "hmac-secret-value")
    loaded = load_settings()
    assert loaded.demo_password == ""
    assert loaded.identity_data_dir != loaded.data_dir


def test_staging_refuses_shared_data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("AI_PORTAL_DATA", str(tmp_path / "shared"))
    monkeypatch.setenv("AI_PORTAL_IDENTITY_DATA", str(tmp_path / "shared"))
    monkeypatch.setenv("DEMO_SEED", "false")
    monkeypatch.setenv("LOCAL_RP_ENABLED", "false")
    monkeypatch.setenv("INDEPENDENT_RP_ENABLED", "false")
    monkeypatch.setenv("AI_PORTAL_DEV_SINGLE_HOST", "false")
    monkeypatch.setenv("AI_PORTAL_JINJA_FALLBACK", "false")
    monkeypatch.setenv("AI_PORTAL_COOKIE_SECURE", "true")
    monkeypatch.setenv("AI_PORTAL_AUTH_ISSUER", "https://auth.example")
    monkeypatch.setenv("AI_PORTAL_PUBLIC_BASE", "https://www.example")
    monkeypatch.setenv("AI_PORTAL_DIRECTORY_TOKEN", "directory-token-value")
    monkeypatch.setenv("AI_PORTAL_PROXY_TOKEN", "proxy-token-value")
    monkeypatch.setenv("AI_PORTAL_HMAC_SECRET", "hmac-secret-value")
    with pytest.raises(RuntimeError, match="separate directory"):
        load_settings()


def test_cms_preview_requires_auth_and_is_no_store(settings):
    from tests.test_r1_hardening import _session

    app, editor, _ = _session(settings, "editor")
    client = TestClient(app)
    anonymous = client.get("/api/admin/sites/corporate/preview")
    assert anonymous.status_code == 401
    preview = client.get("/api/admin/sites/corporate/preview", cookies={SESSION_COOKIE: editor})
    assert preview.status_code == 200
    assert preview.headers["cache-control"] == "no-store"
    assert "noindex" in preview.headers["x-robots-tag"]


def test_save_page_keeps_other_blocks(settings):
    from tests.test_r1_hardening import _session

    app, editor, _ = _session(settings, "editor")
    client = TestClient(app)
    csrf = app.state.store.get_session(editor)["csrf_token"]
    revisions = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()
    home = revisions["draft"]["pages"]["/"]
    assert len(home["blocks"]) >= 2
    edited = list(home["blocks"])
    edited[0] = {**edited[0], "title": "只改首块"}
    saved = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={"route": "/", "seo": home["seo"], "blocks": edited, "expectedVersion": revisions["draft"]["revision"]},
    )
    assert saved.status_code == 200
    after = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()
    blocks = after["draft"]["pages"]["/"]["blocks"]
    assert blocks[0]["title"] == "只改首块"
    assert blocks[1]["type"] == home["blocks"][1]["type"]
    assert "/products" in after["draft"]["pages"]
