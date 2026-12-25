from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from urllib.parse import parse_qs, urlparse

from ai_portal.auth_app import create_auth_app
from ai_portal.catalog import CatalogUntrusted, envelope_digest, verify_snapshot
from ai_portal.config import load_settings
from ai_portal.db import apply_migrations, connect
from ai_portal.directory import DirectoryUnavailable, _valid_user
from ai_portal.keys import public_jwks, rotate_jwks
from ai_portal.local_rp_app import create_local_rp_app
from ai_portal.portal_app import ADMIN_COOKIE, SESSION_COOKIE, WORKSPACE_COOKIE, create_portal_app
from tests.helpers import bind_session, cms_cas, csrf_token


def test_unbound_session_is_revoked(settings):
    create_auth_app(settings)
    app = create_portal_app(settings)
    identity = connect(settings.identity_db)
    row = identity.execute("SELECT * FROM users WHERE username = 'alice'").fetchone()
    orgs = json.loads(row["organizations"])
    session_id = app.state.store.create_session(
        subject_id=row["subject_id"],
        tenant_id=row["tenant_id"],
        organization_id=orgs[0]["organization_id"],
        id_token=None,
    )
    denied = TestClient(app).get("/api/me", cookies={SESSION_COOKIE: session_id})
    assert denied.status_code == 401
    assert app.state.store.get_session(session_id) is None


def test_workspace_session_cannot_cross_admin_host(settings):
    app, session_id, _row, _sid = bind_session(settings, "editor", host="app.example.test", surface="workspace")
    client = TestClient(app)
    allowed = client.get("/api/me", headers={"Host": "app.example.test"}, cookies={WORKSPACE_COOKIE: session_id})
    crossed = client.get("/api/me", headers={"Host": "admin.example.test"}, cookies={ADMIN_COOKIE: session_id})
    assert allowed.status_code == 200
    assert crossed.status_code in {401, 403}


def test_relogin_does_not_revive_old_sid(settings):
    app, session_id, row, sid = bind_session(settings, "alice")
    client = TestClient(app)
    assert client.get("/api/me", cookies={SESSION_COOKIE: session_id}).status_code == 200
    identity = connect(settings.identity_db)
    identity.execute("DELETE FROM auth_sessions WHERE session_id = ?", (sid,))
    identity.commit()
    app.state.directory.invalidate(row["subject_id"])
    new_sid = "sid-after-relogin"
    now = int(__import__("time").time())
    identity.execute(
        "INSERT INTO auth_sessions (session_id, subject_id, auth_time, expires_at) VALUES (?, ?, ?, ?)",
        (new_sid, row["subject_id"], now, now + 3600),
    )
    identity.commit()
    app.state.directory.invalidate(row["subject_id"])
    denied = client.get("/api/me", cookies={SESSION_COOKIE: session_id})
    assert denied.status_code == 401


def test_cms_cas_conflict_keeps_first_write(settings):
    app, editor, _ =_unpack(bind_session(settings, "editor"))
    client = TestClient(app)
    csrf = csrf_token(app, editor)
    first = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={
            **cms_cas(client, editor),
            "route": "/",
            "seo": {"title": "first", "description": "first"},
            "blocks": [{"type": "hero", "title": "第一写保留", "body": "cas"}],
        },
    )
    assert first.status_code == 200
    stale = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={
            "locale": "zh-CN",
            "route": "/",
            "seo": {"title": "second", "description": "second"},
            "blocks": [{"type": "hero", "title": "第二写覆盖", "body": "cas"}],
            "expectedEditVersion": first.json()["editVersion"] - 1,
            "basePublishedRevision": 1,
        },
    )
    assert stale.status_code == 409
    draft = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()["draft"]
    assert draft["pages"]["/"]["blocks"][0]["title"] == "第一写保留"
    missing = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={"route": "/", "seo": {"title": "x", "description": "y"}, "blocks": [{"type": "hero", "title": "x", "body": "y"}]},
    )
    assert missing.status_code == 428


def _unpack(bound):
    app, session_id, row, sid = bound
    return app, session_id, row


def test_revisions_respect_locale_and_published_init(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    client = TestClient(app)
    zh = client.get("/api/admin/sites/corporate/revisions", params={"locale": "zh-CN"}, cookies={SESSION_COOKIE: editor}).json()
    en = client.get("/api/admin/sites/corporate/revisions", params={"locale": "en-US"}, cookies={SESSION_COOKIE: editor}).json()
    assert zh["locale"] == "zh-CN"
    assert zh["published"]["pages"]["/"]
    assert en["locale"] == "en-US"
    assert en["draft"] is None
    assert en["published"] is None


def test_editor_cannot_read_other_tenant_site(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    denied = TestClient(app).get("/api/admin/sites/education/revisions", cookies={SESSION_COOKIE: editor})
    assert denied.status_code == 403


def test_lead_notice_and_withdraw(settings):
    create_auth_app(settings)
    client = TestClient(create_portal_app(settings))
    missing = client.post(
        "/api/public/leads",
        headers={"Host": "www.example.test", "Idempotency-Key": "notice-missing"},
        json={"contact": "13900139000", "purpose": "咨询", "consent": True},
    )
    assert missing.status_code == 400
    created = client.post(
        "/api/public/leads",
        headers={"Host": "www.example.test", "Idempotency-Key": "notice-ok"},
        json={"contact": "13900139001", "purpose": "咨询", "consent": True, "noticeVersion": "portal-privacy-v1"},
    )
    assert created.status_code == 202
    receipt = created.json()["receiptToken"]
    withdrawn = client.post(
        "/api/public/leads/withdraw",
        headers={"Host": "www.example.test"},
        json={"receiptToken": receipt},
    )
    replay = client.post(
        "/api/public/leads/withdraw",
        headers={"Host": "www.example.test"},
        json={"receiptToken": receipt},
    )
    again = client.post(
        "/api/public/leads",
        headers={"Host": "www.example.test", "Idempotency-Key": "notice-ok"},
        json={"contact": "13900139001", "purpose": "咨询", "consent": True, "noticeVersion": "portal-privacy-v1"},
    )
    assert withdrawn.status_code == 200
    assert replay.json()["handoffStatus"] == "withdrawn"
    assert again.json()["handoffStatus"] == "withdrawn"
    guessed = client.post(
        "/api/public/leads/withdraw",
        headers={"Host": "www.example.test"},
        json={"receiptToken": created.json()["leadId"]},
    )
    assert guessed.status_code == 404


def test_directory_token_cannot_rotate_keys(settings):
    auth = create_auth_app(settings)
    token = auth.extensions["directory_token"]
    denied = httpx.post(
        f"{settings.auth_issuer}/internal/keys/rotate",
        headers={"Authorization": f"Bearer {token}"},
        timeout=3.0,
    )
    admin = (settings.identity_data_dir / "jwks-admin.token").read_text(encoding="utf-8").strip()
    allowed = httpx.post(
        f"{settings.auth_issuer}/internal/keys/rotate",
        headers={"Authorization": f"Bearer {admin}"},
        timeout=3.0,
    )
    assert denied.status_code == 401
    assert allowed.status_code == 200


def test_jwks_kids_are_not_reused_after_prune(settings):
    create_auth_app(settings)
    first = public_jwks(settings.jwks_path)["keys"][0]["kid"]
    rotate_jwks(settings.jwks_path, overlap_seconds=0)
    rotate_jwks(settings.jwks_path, overlap_seconds=0)
    kids = {item["kid"] for item in public_jwks(settings.jwks_path, overlap_seconds=0)["keys"]}
    stored = json.loads(Path(settings.jwks_path).read_text(encoding="utf-8"))
    assert first not in kids
    assert first in stored.get("retired_kids", [])
    assert stored["active_kid"] not in stored.get("retired_kids", [])


def test_self_digest_without_pin_is_untrusted():
    now = datetime.now(timezone.utc)
    payload = {
        "schemaVersion": "portal-registry-v1",
        "revision": "r2",
        "sourceCommit": "deadbeef",
        "issuedAt": now.isoformat(),
        "expiresAt": (now + timedelta(days=1)).isoformat(),
        "products": [{"productId": "aicourse", "status": "pending-real-integration"}],
    }
    payload["digest"] = envelope_digest(payload)
    with pytest.raises(CatalogUntrusted, match="pinned or signed"):
        verify_snapshot(payload)
    pending = dict(payload)
    pending["products"] = [{"productId": "aicourse", "status": "pending-real-integration", "launchUrl": "https://course.example/x", "allowedOrigin": "https://course.example"}]
    pending["digest"] = envelope_digest(pending)
    with pytest.raises(CatalogUntrusted):
        verify_snapshot(pending, trusted_digest=pending["digest"])


def test_staging_requires_registry_pin(monkeypatch, tmp_path):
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
    monkeypatch.setenv("AI_PORTAL_STAGING_ACCESS_TOKEN", "staging-access-token")
    with pytest.raises(RuntimeError, match="REGISTRY_TRUSTED_DIGEST"):
        load_settings()


def test_independent_rp_refuses_when_disabled(settings, monkeypatch):
    monkeypatch.setenv("INDEPENDENT_RP_ENABLED", "false")
    with pytest.raises(RuntimeError, match="independent test RP"):
        create_local_rp_app("course")


def test_csrf_rejects_different_port_origin(settings):
    app, session_id, _row, _sid = bind_session(settings, "alice")
    denied = TestClient(app, follow_redirects=False).post(
        "/auth/logout",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf_token(app, session_id), "Origin": "http://testserver:9999"},
    )
    assert denied.status_code == 403


def test_migration_adds_r2_columns_and_snapshot_restore(tmp_path):
    db = tmp_path / "portal.sqlite"
    conn = connect(db)
    apply_migrations(conn, kind="portal")
    columns = {row[1] for row in conn.execute("PRAGMA table_info(portal_sessions)")}
    lead_columns = {row[1] for row in conn.execute("PRAGMA table_info(leads)")}
    revision_columns = {row[1] for row in conn.execute("PRAGMA table_info(site_revisions)")}
    assert {"surface", "host", "client_id", "sid"} <= columns
    assert {"notice_version", "receipt_token_hash", "consent_state"} <= lead_columns
    assert "edit_version" in revision_columns
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    snapshot = tmp_path / "portal.sqlite.bak"
    snapshot.write_bytes(db.read_bytes())
    mutated = connect(db)
    mutated.execute("DELETE FROM sites")
    mutated.commit()
    mutated.close()
    db.write_bytes(snapshot.read_bytes())
    restored = connect(db)
    assert restored.execute("SELECT COUNT(*) AS n FROM schema_migrations").fetchone()["n"] >= 1


def test_rp_state_rejects_foreign_browser_and_replay(settings):
    create_auth_app(settings)
    app = create_local_rp_app("course")
    client = TestClient(app)
    started = client.get("/login", follow_redirects=False)
    assert started.status_code == 302
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    foreign = TestClient(app)
    denied = foreign.get("/callback", params={"code": "replay", "state": state}, follow_redirects=False)
    assert denied.status_code == 400
    replay = client.get("/callback", params={"code": "replay", "state": state}, follow_redirects=False)
    assert replay.status_code == 400


def test_directory_rejects_illegal_structure():
    with pytest.raises(DirectoryUnavailable):
        _valid_user({"sub": "user-alice"}, issuer="http://127.0.0.1:8100", subject_id="user-alice")
    with pytest.raises(DirectoryUnavailable):
        _valid_user(
            {
                "issuer": "http://127.0.0.1:8100",
                "sub": "user-alice",
                "subjectId": "user-alice",
                "tenantId": "demo-tenant-a",
                "status": "active",
                "roles": ["learner"],
                "organizations": [{"organization_id": "org-a"}],
                "activeSids": "not-a-list",
            },
            issuer="http://127.0.0.1:8100",
            subject_id="user-alice",
        )


def test_publish_and_rollback_require_cas_pointer(settings):
    app, editor, _ = _unpack(bind_session(settings, "editor"))
    _app, reviewer, _row, _sid = bind_session(settings, "reviewer")
    client = TestClient(app)
    editor_csrf = csrf_token(app, editor)
    draft = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={
            **cms_cas(client, editor),
            "route": "/",
            "seo": {"title": "cas-publish", "description": "cas-publish"},
            "blocks": [{"type": "hero", "title": "cas-publish", "body": "cas"}],
        },
    )
    assert draft.status_code == 200
    revision = draft.json()["revision"]
    submitted = client.post(
        "/api/admin/sites/corporate/submit",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"locale": "zh-CN", "revision": revision, **cms_cas(client, editor)},
    )
    assert submitted.status_code == 200
    reviewer_csrf = csrf_token(app, reviewer)
    missing = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"locale": "zh-CN", "revision": revision},
    )
    assert missing.status_code == 428
    stale = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"locale": "zh-CN", "revision": revision, "expectedPointer": 0},
    )
    assert stale.status_code == 409
    published = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"locale": "zh-CN", "revision": revision, "expectedPointer": 1},
    )
    assert published.status_code == 200
    rollback_missing = client.post(
        "/api/admin/sites/corporate/rollback",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"locale": "zh-CN", "revision": 1},
    )
    assert rollback_missing.status_code == 428

