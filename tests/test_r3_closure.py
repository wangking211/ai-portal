from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.catalog import load_catalog
from ai_portal.db import connect
from ai_portal.keys import ensure_jwks, public_jwks, rotate_jwks
from ai_portal.local_rp_app import create_local_rp_app
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from tests.helpers import bind_session, cms_cas, csrf_token


def test_same_tenant_other_org_site_denied(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    client = TestClient(app)
    listed = client.get("/api/admin/sites", cookies={SESSION_COOKIE: editor}).json()["sites"]
    ids = {item["site_id"] for item in listed}
    assert "corporate" in ids
    assert "lab" not in ids
    denied = client.get("/api/admin/sites/lab/revisions", cookies={SESSION_COOKIE: editor})
    assert denied.status_code == 403
    preview = client.get("/api/admin/sites/lab/preview", cookies={SESSION_COOKIE: editor})
    assert preview.status_code == 403
    lab_app, lab_editor, _row, _sid = bind_session(settings, "labeditor")
    lab_ok = TestClient(lab_app).get("/api/admin/sites/lab/revisions", cookies={SESSION_COOKIE: lab_editor})
    assert lab_ok.status_code == 200
    cross = TestClient(lab_app).get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: lab_editor})
    assert cross.status_code == 403


def test_unknown_site_org_is_denied(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    conn = app.state.db
    conn.execute(
        "INSERT INTO sites (site_id, tenant_id, slug, status, locale, theme, organization_id) VALUES ('orphan', 'demo-tenant-a', 'orphan', 'active', 'zh-CN', 'brand', NULL)"
    )
    conn.commit()
    denied = TestClient(app).get("/api/admin/sites/orphan/revisions", cookies={SESSION_COOKIE: editor})
    assert denied.status_code == 403
    listed = TestClient(app).get("/api/admin/sites", cookies={SESSION_COOKIE: editor}).json()["sites"]
    assert "orphan" not in {item["site_id"] for item in listed}


def test_tenant_admin_does_not_cross_org_by_default(settings):
    app, admin, _row, _sid = bind_session(settings, "tenantadmin")
    listed = TestClient(app).get("/api/admin/sites", cookies={SESSION_COOKIE: admin}).json()["sites"]
    ids = {item["site_id"] for item in listed}
    assert "corporate" in ids
    assert "lab" not in ids
    denied = TestClient(app).post(
        "/api/admin/sites/lab/draft",
        cookies={SESSION_COOKIE: admin},
        headers={"X-CSRF-Token": csrf_token(app, admin)},
        json={"route": "/", "seo": {"title": "x", "description": "y"}, "blocks": [{"type": "hero", "title": "x", "body": "y"}], "basePublishedRevision": 1},
    )
    assert denied.status_code == 403


def test_platform_admin_cross_org_is_audited(settings):
    app, admin, _row, _sid = bind_session(settings, "platformadmin")
    allowed = TestClient(app).get("/api/admin/sites/lab/revisions", cookies={SESSION_COOKIE: admin})
    assert allowed.status_code == 200
    events = app.state.db.execute(
        "SELECT action FROM audit_events WHERE action = 'platform_admin_site_access' AND resource = 'lab'"
    ).fetchall()
    assert events


def test_cross_site_cms_actions_denied(settings):
    lab_app, lab_editor, _row, _sid = bind_session(settings, "labeditor")
    saved = TestClient(lab_app).post(
        "/api/admin/sites/lab/draft",
        cookies={SESSION_COOKIE: lab_editor},
        headers={"X-CSRF-Token": csrf_token(lab_app, lab_editor)},
        json={
            **cms_cas(TestClient(lab_app), lab_editor, site_id="lab"),
            "route": "/",
            "seo": {"title": "lab-draft", "description": "lab"},
            "blocks": [{"type": "hero", "title": "lab-draft", "body": "lab"}],
        },
    )
    assert saved.status_code == 200
    revision = saved.json()["revision"]
    app, editor, _row, _sid = bind_session(settings, "editor")
    editor_client = TestClient(app)
    editor_token = csrf_token(app, editor)
    assert editor_client.post(
        "/api/admin/sites/lab/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_token},
        json={"route": "/", "seo": {"title": "x", "description": "y"}, "blocks": [{"type": "hero", "title": "x", "body": "y"}], "basePublishedRevision": 1},
    ).status_code == 403
    assert editor_client.post(
        "/api/admin/sites/lab/submit",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_token},
        json={"revision": revision},
    ).status_code == 403
    app, reviewer, _row, _sid = bind_session(settings, "reviewer")
    reviewer_client = TestClient(app)
    reviewer_token = csrf_token(app, reviewer)
    assert reviewer_client.post(
        "/api/admin/sites/lab/reject",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_token},
        json={"revision": revision, "reason": "no"},
    ).status_code == 403
    assert reviewer_client.post(
        "/api/admin/sites/lab/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_token},
        json={"revision": revision, "expectedPointer": 1},
    ).status_code == 403
    assert reviewer_client.post(
        "/api/admin/sites/lab/rollback",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_token},
        json={"revision": 1, "expectedPointer": 1},
    ).status_code == 403
    assert reviewer_client.get("/api/admin/sites/lab/preview", cookies={SESSION_COOKIE: reviewer}).status_code == 403


def test_lead_and_audit_follow_site_scope(settings):
    create_auth_app(settings)
    client = TestClient(create_portal_app(settings))
    created = client.post(
        "/api/public/leads",
        headers={"Host": "lab.example.test", "Idempotency-Key": "lab-lead"},
        json={"contact": "13600136000", "purpose": "实验室咨询", "consent": True, "noticeVersion": "portal-privacy-v1"},
    )
    assert created.status_code == 202
    lead_id = created.json()["leadId"]
    app, operator, _row, _sid = bind_session(settings, "operator")
    denied = TestClient(app).post(
        f"/api/admin/leads/{lead_id}/handoff",
        cookies={SESSION_COOKIE: operator},
        headers={"X-CSRF-Token": csrf_token(app, operator), "Idempotency-Key": "retry-lab"},
    )
    assert denied.status_code == 403
    listed = TestClient(app).get("/api/admin/leads", cookies={SESSION_COOKIE: operator}).json()["leads"]
    assert lead_id not in {item["lead_id"] for item in listed}
    admin_app, tenant_admin, _row, _sid = bind_session(settings, "tenantadmin")
    audit = TestClient(admin_app).get("/api/admin/audit", cookies={SESSION_COOKIE: tenant_admin})
    assert audit.status_code == 200
    assert lead_id not in {item["resource"] for item in audit.json()["events"]}
    assert "lab" not in {item["resource"] for item in audit.json()["events"]}


def test_role_revoke_blocks_admin_read(settings):
    app, editor, row, _sid = bind_session(settings, "editor")
    client = TestClient(app)
    assert client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).status_code == 200
    identity = connect(settings.identity_db)
    identity.execute("UPDATE users SET roles = ? WHERE subject_id = ?", (json.dumps(["learner"]), row["subject_id"]))
    identity.commit()
    app.state.directory.invalidate(row["subject_id"])
    denied = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor})
    assert denied.status_code == 403


def test_malformed_catalog_fails_closed(settings):
    create_auth_app(settings)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "registry-snapshot.json").write_text("{not-json", encoding="utf-8")
    products = load_catalog(settings)
    assert products
    assert all(item.get("launchUrl") in {None, ""} for item in products)
    assert all(item.get("registrySource") == "unverified-fail-closed" for item in products)
    app, session_id, _row, _sid = bind_session(settings, "alice")
    ready = TestClient(app).get("/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    apps = TestClient(app).get("/api/apps", cookies={SESSION_COOKIE: session_id})
    assert apps.status_code == 200
    assert all(not item.get("launchUrl") for item in apps.json()["apps"])


def test_csrf_rejects_scheme_mismatch(settings):
    app, session_id, _row, _sid = bind_session(settings, "alice")
    denied = TestClient(app, follow_redirects=False).post(
        "/auth/logout",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf_token(app, session_id), "Origin": "https://testserver"},
    )
    assert denied.status_code == 403


def test_public_head_and_empty_test_endpoints(settings):
    create_auth_app(settings)
    client = TestClient(create_portal_app(settings))
    head = client.head("/api/public/site", headers={"Host": "www.example.test"})
    assert head.status_code == 200
    assert head.content == b""
    empty = client.get("/api/test/empty", headers={"Host": "www.example.test"})
    assert empty.status_code == 204
    assert empty.content == b""
    not_modified = client.get("/api/test/not-modified", headers={"Host": "www.example.test"})
    assert not_modified.status_code == 304
    assert not_modified.content == b""


def test_dev_login_origin_keeps_frontend_port(settings):
    create_auth_app(settings)
    app = create_portal_app(settings)
    token = (settings.data_dir / "proxy.token").read_text(encoding="utf-8").strip()
    started = TestClient(app, follow_redirects=False).get(
        "/auth/login",
        headers={
            "Host": "admin.portal.test:3010",
            "X-Portal-Site-Host": "admin.portal.test:3010",
            "X-Portal-Internal-Token": token,
            "X-Forwarded-Proto": "http",
        },
    )
    assert started.status_code == 302
    assert "admin.portal.test%3A3010" in started.headers["location"] or "admin.portal.test:3010" in started.headers["location"]
    assert ":3010:3010" not in started.headers["location"]


def test_rp_state_ttl_expires(settings, monkeypatch):
    monkeypatch.setenv("AI_PORTAL_RP_STATE_TTL", "1")
    create_auth_app(settings)
    app = create_local_rp_app("course")
    client = TestClient(app)
    started = client.get("/login", follow_redirects=False)
    assert started.status_code == 302
    from urllib.parse import parse_qs, urlparse

    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    deadline = time.time() + 1.2
    while time.time() < deadline:
        time.sleep(0.05)
    expired = client.get("/callback", params={"code": "late", "state": state}, follow_redirects=False)
    assert expired.status_code == 400


def test_jwks_multiprocess_rotate_does_not_lose_keys(settings):
    ensure_jwks(settings.jwks_path)
    script = (
        "from pathlib import Path\n"
        "from ai_portal.keys import rotate_jwks, public_jwks\n"
        "import sys\n"
        "path = Path(sys.argv[1])\n"
        "rotate_jwks(path)\n"
        "print(len(public_jwks(path)['keys']))\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src") + os.pathsep + env.get("PYTHONPATH", "")
    procs = [
        subprocess.Popen([sys.executable, "-c", script, str(settings.jwks_path)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for _ in range(2)
    ]
    outputs = [proc.communicate(timeout=30) for proc in procs]
    assert all(proc.returncode == 0 for proc in procs), outputs
    data = json.loads(settings.jwks_path.read_text(encoding="utf-8"))
    kids = [item["kid"] for item in data["keys"]]
    assert len(kids) == len(set(kids))
    assert data["epoch"] >= 3
    restarted = public_jwks(settings.jwks_path)
    assert {item["kid"] for item in restarted["keys"]} == set(kids) or data["active_kid"] in {item["kid"] for item in restarted["keys"]}
    rotated = rotate_jwks(settings.jwks_path)
    assert rotated["active_kid"] not in data.get("retired_kids", [])
    assert rotated["epoch"] == data["epoch"] + 1


def test_disabled_locale_rejected(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    denied = TestClient(app).get(
        "/api/admin/sites/corporate/revisions",
        params={"locale": "fr-FR"},
        cookies={SESSION_COOKIE: editor},
    )
    assert denied.status_code == 400
    public = TestClient(app).get("/api/public/site", params={"locale": "en-US"}, headers={"Host": "www.example.test"})
    assert public.status_code == 404
    zh = TestClient(app).get("/api/public/site", headers={"Host": "www.example.test"})
    assert zh.status_code == 200
    sitemap = TestClient(app).get("/sitemap.xml", headers={"Host": "www.example.test"})
    robots = TestClient(app).get("/robots.txt", headers={"Host": "www.example.test"})
    edu = TestClient(app).get("/sitemap.xml", headers={"Host": "edu.example.test"})
    assert sitemap.status_code == 200 and "www.example.test" in sitemap.text
    assert "edu.example.test" not in sitemap.text
    assert edu.status_code == 200 and "edu.example.test" in edu.text
    assert robots.status_code == 200 and "Sitemap:" in robots.text


def test_editor_can_save_with_cas_after_acl(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    client = TestClient(app)
    saved = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf_token(app, editor)},
        json={
            **cms_cas(client, editor),
            "route": "/",
            "seo": {"title": "acl-keep", "description": "acl-keep"},
            "blocks": [{"type": "hero", "title": "acl-keep", "body": "acl"}],
        },
    )
    assert saved.status_code == 200
