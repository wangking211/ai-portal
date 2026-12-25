from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.config import load_settings
from ai_portal.db import connect
from ai_portal.keys import public_jwks, rotate_jwks
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app


def _session(settings, username: str):
    from tests.helpers import bind_session

    app, session_id, row, _sid = bind_session(settings, username)
    return app, session_id, row


def test_portal_source_does_not_open_identity_db():
    source = Path("src/ai_portal/portal_app.py").read_text(encoding="utf-8")
    store = Path("src/ai_portal/portal_store.py").read_text(encoding="utf-8")
    assert "identity.sqlite" not in source
    assert "password_hash" not in source
    assert "identity_db" not in source
    assert "identity.sqlite" not in store


def test_staging_boot_refuses_demo_defaults(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("AI_PORTAL_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("AI_PORTAL_IDENTITY_DATA", str(tmp_path / "identity"))
    monkeypatch.setenv("DEMO_SEED", "true")
    monkeypatch.setenv("LOCAL_RP_ENABLED", "true")
    monkeypatch.setenv("AI_PORTAL_COOKIE_SECURE", "false")
    with pytest.raises(RuntimeError, match="refusing to start"):
        load_settings()


def test_unknown_host_and_wrong_surface_rejected(settings):
    create_auth_app(settings)
    client = TestClient(create_portal_app(settings))
    assert client.get("/api/me", headers={"Host": "evil.example.test"}).status_code == 404
    assert client.get("/workspace", headers={"Host": "www.example.test"}).status_code == 404
    assert client.get("/", headers={"Host": "app.example.test"}).status_code in {302, 404}
    public = client.get("/api/public/site", headers={"Host": "www.example.test"})
    assert public.status_code == 200


def test_csrf_required_for_cookie_writes(settings):
    app, session_id, _ = _session(settings, "alice")
    client = TestClient(app)
    denied = client.post("/auth/logout", cookies={SESSION_COOKIE: session_id})
    assert denied.status_code == 403
    still = client.get("/api/me", cookies={SESSION_COOKIE: session_id})
    assert still.status_code == 200


def test_disabled_account_loses_portal_access(settings):
    app, session_id, row = _session(settings, "alice")
    client = TestClient(app)
    assert client.get("/api/me", cookies={SESSION_COOKIE: session_id}).status_code == 200
    identity = connect(settings.identity_db)
    identity.execute("UPDATE users SET status = 'disabled' WHERE subject_id = ?", (row["subject_id"],))
    identity.commit()
    app.state.directory.invalidate(row["subject_id"])
    denied = client.get("/api/me", cookies={SESSION_COOKIE: session_id})
    assert denied.status_code == 401


def test_directory_unavailable_fails_closed(settings):
    app, session_id, row = _session(settings, "alice")
    app.state.directory.invalidate(row["subject_id"])
    app.state.directory.settings = settings.__class__(**{**settings.__dict__, "auth_issuer": "http://127.0.0.1:1"})
    client = TestClient(app)
    response = client.get("/api/me", cookies={SESSION_COOKIE: session_id})
    assert response.status_code == 503


def test_rollback_then_new_draft_uses_monotonic_revision(settings):
    app, editor, _ = _session(settings, "editor")
    _, reviewer, _ = _session(settings, "reviewer")
    client = TestClient(app)
    editor_csrf = app.state.store.get_session(editor)["csrf_token"]
    reviewer_csrf = app.state.store.get_session(reviewer)["csrf_token"]
    from tests.helpers import cms_cas

    first_cas = cms_cas(client, editor)
    draft = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={
            **first_cas,
            "route": "/",
            "seo": {"title": "v2", "description": "v2"},
            "blocks": [{"type": "hero", "kicker": "V2", "title": "第二版标题", "body": "发布后回滚"}],
        },
    )
    revision = draft.json()["revision"]
    assert revision >= 2
    submitted = client.post(
        "/api/admin/sites/corporate/submit",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"revision": revision, **cms_cas(client, editor)},
    )
    assert submitted.status_code == 200
    published = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"revision": revision, "expectedPointer": 1},
    )
    assert published.status_code == 200
    rolled = client.post(
        "/api/admin/sites/corporate/rollback",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"revision": 1, "expectedPointer": revision},
    )
    assert rolled.status_code == 200
    again = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={
            **cms_cas(client, editor),
            "route": "/",
            "seo": {"title": "v3", "description": "v3"},
            "blocks": [{"type": "hero", "kicker": "V3", "title": "回滚后再编辑", "body": "版本必须递增"}],
        },
    )
    assert again.status_code == 200
    assert again.json()["revision"] > revision
    resubmit = client.post(
        "/api/admin/sites/corporate/submit",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"revision": again.json()["revision"], **cms_cas(client, editor)},
    )
    assert resubmit.status_code == 200
    republish = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"revision": again.json()["revision"], "expectedPointer": 1},
    )
    assert republish.status_code == 200
    assert "回滚后再编辑" in client.get("/", headers={"Host": "www.example.test"}).text


def test_lead_idempotency_rejects_payload_mismatch(settings):
    create_auth_app(settings)
    client = TestClient(create_portal_app(settings))
    headers = {"Host": "www.example.test", "Idempotency-Key": "same-key"}
    first = client.post(
        "/api/public/leads",
        headers=headers,
        json={"contact": "13800138000", "purpose": "咨询课程", "consent": True, "noticeVersion": "portal-privacy-v1"},
    )
    conflict = client.post(
        "/api/public/leads",
        headers=headers,
        json={"contact": "13800138000", "purpose": "另一个目的", "consent": True, "noticeVersion": "portal-privacy-v1"},
    )
    assert first.status_code == 202
    assert conflict.status_code == 409


def test_illegal_block_and_route_rejected(settings):
    app, editor, _ = _session(settings, "editor")
    client = TestClient(app)
    csrf = app.state.store.get_session(editor)["csrf_token"]
    bad_block = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={"route": "/", "seo": {"title": "x", "description": "y"}, "blocks": [{"type": "script", "body": "alert(1)"}]},
    )
    bad_route = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={"route": "/../etc", "seo": {"title": "x", "description": "y"}, "blocks": [{"type": "hero", "title": "x", "body": "y"}]},
    )
    bad_href = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={
            "route": "/",
            "seo": {"title": "x", "description": "y"},
            "blocks": [{"type": "cta", "title": "x", "href": "javascript:alert(1)", "label": "go"}],
        },
    )
    assert bad_block.status_code == 400
    assert bad_route.status_code == 400
    assert bad_href.status_code == 400


def test_create_third_site_without_code_change(settings):
    app, session_id, _ = _session(settings, "tenantadmin")
    client = TestClient(app)
    csrf = app.state.store.get_session(session_id)["csrf_token"]
    created = client.post(
        "/api/admin/sites",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "talent", "host": "talent.example.test", "brand": "知习行人才", "locale": "zh-CN", "theme": "brand"},
    )
    assert created.status_code == 200
    page = client.get("/", headers={"Host": "talent.example.test"})
    assert page.status_code == 200
    assert "知习行人才" in page.text
    duplicate = client.post(
        "/api/admin/sites",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "talent-2", "host": "talent.example.test", "brand": "重复", "locale": "zh-CN"},
    )
    assert duplicate.status_code == 409


def test_jwks_rotation_keeps_old_public_key(settings):
    create_auth_app(settings)
    before = public_jwks(settings.jwks_path)
    rotated = rotate_jwks(settings.jwks_path)
    after = public_jwks(settings.jwks_path)
    assert rotated["active_kid"] != before["keys"][0]["kid"]
    kids = {item["kid"] for item in after["keys"]}
    assert before["keys"][0]["kid"] in kids
    assert rotated["active_kid"] in kids
    assert os.path.exists(settings.jwks_path)
