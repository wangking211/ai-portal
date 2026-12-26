from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.config import load_settings
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from ai_portal.showcase_source import MemoryShowcaseSource, PublishableProjection
from tests.helpers import bind_session, csrf_token


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture()
def showcase_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    auth_port = _free_port()
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AI_PORTAL_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("AI_PORTAL_IDENTITY_DATA", str(tmp_path / "identity"))
    monkeypatch.setenv("AI_PORTAL_AUTH_HOST", "127.0.0.1")
    monkeypatch.setenv("AI_PORTAL_AUTH_PORT", str(auth_port))
    monkeypatch.setenv("AI_PORTAL_AUTH_ISSUER", f"http://127.0.0.1:{auth_port}")
    monkeypatch.setenv("AI_PORTAL_PUBLIC_BASE", "http://127.0.0.1:8080")
    monkeypatch.setenv("AI_PORTAL_DEMO_PASSWORD", "PortalDemo!23")
    monkeypatch.setenv("AI_PORTAL_PBKDF2_ITERATIONS", "100000")
    monkeypatch.setenv("DEMO_SEED", "true")
    monkeypatch.setenv("LOCAL_RP_ENABLED", "true")
    monkeypatch.setenv("AI_PORTAL_SHOWCASE_ENABLED", "true")
    loaded = load_settings()
    auth_app = create_auth_app(loaded)
    config = uvicorn.Config(auth_app, host="127.0.0.1", port=auth_port, log_level="error", access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{auth_port}/health", timeout=0.4).status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=5)
        raise RuntimeError("auth server did not start")
    yield loaded
    server.should_exit = True
    thread.join(timeout=10)


def _digest(char: str = "a") -> str:
    return "sha256:" + (char * 64)


def _projection(**overrides) -> PublishableProjection:
    payload = dict(
        owner_product="ai-course",
        work_id="work-1",
        revision_id="rev-1",
        digest=_digest(),
        grant_ref="grant-1",
        grant_purpose="public_showcase",
        grant_state="granted",
        grant_version=1,
        tenant_ref="demo-tenant-a",
        title="校园环境监测样机",
        summary="原创传感器演示，示例数据非真实学员作品",
        category="hardware",
        creators=[{"display_name": "示例作者", "profile_slug": "demo-author", "role": "设计"}],
        contributor_subject_ids=("user-alice",),
        review_kind="teacher_review",
        institution_display_name="示例机构",
        preview_media_id=None,
        preview_alt="作品演示图",
        public_profile_slug="demo-author",
        adult=True,
        minor=False,
        age_verified=True,
        team_consents_complete=True,
        experience_href=None,
    )
    payload.update(overrides)
    return PublishableProjection(**payload)


def _bind_with_source(settings, username: str, memory: MemoryShowcaseSource):
    app, session_id, row, sid = bind_session(settings, username)
    app.state.showcase_source = memory
    return app, session_id, row, sid


def test_showcase_flag_defaults_off(settings):
    client = TestClient(create_portal_app(settings))
    assert client.get("/api/public/works", headers={"Host": "www.example.test"}).status_code == 404
    site = client.get("/api/public/site", headers={"Host": "www.example.test"}).json()
    assert all(item["path"] != "/works" for item in site["navigation"])


def test_cms_cannot_claim_works_route(settings):
    app, editor, *_ = bind_session(settings, "editor")
    client = TestClient(app)
    from tests.helpers import cms_cas

    response = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf_token(app, editor)},
        json={
            **cms_cas(client, editor),
            "route": "/works",
            "seo": {"title": "撞车", "description": "不应写入"},
            "blocks": [{"type": "hero", "title": "撞车", "body": "CMS 不得占用作品路由"}],
        },
    )
    assert response.status_code == 400


def test_draft_listing_not_anonymous_and_publish_rechecks_source(showcase_settings):
    memory = MemoryShowcaseSource()
    memory.put(_projection())
    app, alice, *_ = _bind_with_source(showcase_settings, "alice", memory)
    client = TestClient(app)
    created = client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf_token(app, alice), "Host": "testserver"},
        json={"siteId": "corporate", "workId": "work-1", "revisionId": "rev-1", "slug": "env-monitor"},
    )
    assert created.status_code == 200, created.text
    listing = created.json()
    public = client.get("/api/public/works", headers={"Host": "www.example.test"})
    assert public.status_code == 200
    assert public.json()["items"] == []
    assert client.get("/api/public/works/env-monitor", headers={"Host": "www.example.test"}).status_code == 404

    submitted = client.post(
        f"/api/workspace/works/{listing['listingId']}/submit",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf_token(app, alice)},
        json={"expectedEditVersion": listing["editVersion"]},
    )
    assert submitted.status_code == 200
    editor_app, editor, *_ = _bind_with_source(showcase_settings, "editor", memory)
    client = TestClient(editor_app)
    editor_publish = client.post(
        f"/api/admin/works/{listing['listingId']}/publish",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf_token(editor_app, editor)},
        json={"expectedEditVersion": submitted.json()["editVersion"]},
    )
    assert editor_publish.status_code == 403

    reviewer_app, reviewer, *_ = _bind_with_source(showcase_settings, "reviewer", memory)
    client = TestClient(reviewer_app)
    approved = client.post(
        f"/api/admin/works/{listing['listingId']}/approve",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(reviewer_app, reviewer)},
        json={"expectedEditVersion": submitted.json()["editVersion"]},
    )
    assert approved.status_code == 200, approved.text
    published = client.post(
        f"/api/admin/works/{listing['listingId']}/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(reviewer_app, reviewer)},
        json={"expectedEditVersion": approved.json()["editVersion"]},
    )
    assert published.status_code == 200, published.text
    public_app = create_portal_app(showcase_settings)
    public_app.state.showcase_source = memory
    client = TestClient(public_app)
    detail = client.get("/api/public/works/env-monitor", headers={"Host": "www.example.test"})
    assert detail.status_code == 200
    body = detail.json()
    assert body["title"] == "校园环境监测样机"
    assert "digest" not in body
    assert "grantRef" not in body
    assert "workId" not in body
    assert body["commercial_availability"] == "not_for_sale"
    sitemap = client.get("/sitemap.xml", headers={"Host": "www.example.test"})
    assert "/works/env-monitor" in sitemap.text

    memory.put(_projection(grant_state="revoked", grant_version=2))
    hidden = client.get("/api/public/works/env-monitor", headers={"Host": "www.example.test"})
    assert hidden.status_code == 404
    listed = client.get("/api/public/works", headers={"Host": "www.example.test"})
    assert listed.json()["items"] == []
    sitemap_after = client.get("/sitemap.xml", headers={"Host": "www.example.test"})
    assert "/works/env-monitor" not in sitemap_after.text


def test_source_unavailable_fail_closed(showcase_settings):
    memory = MemoryShowcaseSource()
    memory.put(_projection())
    app, alice, *_ = _bind_with_source(showcase_settings, "alice", memory)
    client = TestClient(app)
    created = client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf_token(app, alice)},
        json={"siteId": "corporate", "workId": "work-1", "revisionId": "rev-1", "slug": "env-monitor"},
    )
    listing = created.json()
    client.post(
        f"/api/workspace/works/{listing['listingId']}/submit",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf_token(app, alice)},
        json={"expectedEditVersion": listing["editVersion"]},
    )
    reviewer_app, reviewer, *_ = _bind_with_source(showcase_settings, "reviewer", memory)
    client = TestClient(reviewer_app)
    submitted = client.get("/api/admin/works", cookies={SESSION_COOKIE: reviewer}).json()["items"][0]
    approved = client.post(
        f"/api/admin/works/{listing['listingId']}/approve",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(reviewer_app, reviewer)},
        json={"expectedEditVersion": submitted["editVersion"]},
    )
    published = client.post(
        f"/api/admin/works/{listing['listingId']}/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(reviewer_app, reviewer)},
        json={"expectedEditVersion": approved.json()["editVersion"]},
    )
    assert published.status_code == 200
    memory.unavailable = True
    public_app = create_portal_app(showcase_settings)
    public_app.state.showcase_source = memory
    client = TestClient(public_app)
    assert client.get("/api/public/works", headers={"Host": "www.example.test"}).status_code == 503
    assert client.get("/api/public/works/env-monitor", headers={"Host": "www.example.test"}).status_code == 503


def test_cross_tenant_and_non_contributor_denied(showcase_settings):
    memory = MemoryShowcaseSource()
    memory.put(_projection())
    app, bob, *_ = _bind_with_source(showcase_settings, "bob", memory)
    client = TestClient(app)
    denied = client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: bob},
        headers={"X-CSRF-Token": csrf_token(app, bob)},
        json={"siteId": "corporate", "workId": "work-1", "revisionId": "rev-1", "slug": "stolen"},
    )
    assert denied.status_code == 403
    alice_app, alice, *_ = _bind_with_source(showcase_settings, "alice", memory)
    client = TestClient(alice_app)
    other_site = client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf_token(alice_app, alice)},
        json={"siteId": "education", "workId": "work-1", "revisionId": "rev-1", "slug": "edu-copy"},
    )
    assert other_site.status_code == 403


def test_minor_and_commercial_grant_rejected(showcase_settings):
    memory = MemoryShowcaseSource()
    memory.put(_projection(minor=True, adult=False, age_verified=False))
    app, alice, *_ = _bind_with_source(showcase_settings, "alice", memory)
    client = TestClient(app)
    minor = client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf_token(app, alice)},
        json={"siteId": "corporate", "workId": "work-1", "revisionId": "rev-1", "slug": "minor-work"},
    )
    assert minor.status_code == 403
    memory.put(_projection(grant_purpose="commercial"))
    commercial = client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf_token(app, alice)},
        json={"siteId": "corporate", "workId": "work-1", "revisionId": "rev-1", "slug": "sale-work"},
    )
    assert commercial.status_code == 403


def test_unknown_host_and_xss_stripped(showcase_settings):
    memory = MemoryShowcaseSource()
    memory.put(_projection(title="<script>alert(1)</script>环境监测", summary="<b>简介</b>"))
    public_app = create_portal_app(showcase_settings)
    public_app.state.showcase_source = memory
    client = TestClient(public_app)
    assert client.get("/api/public/works", headers={"Host": "evil.example.test"}).status_code == 404
    app, alice, *_ = _bind_with_source(showcase_settings, "alice", memory)
    client = TestClient(app)
    created = client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf_token(app, alice)},
        json={
            "siteId": "corporate",
            "workId": "work-1",
            "revisionId": "rev-1",
            "slug": "xss-work",
            "title": "<script>alert(1)</script>公开标题",
            "summary": "<img src=x onerror=alert(1)>摘要",
        },
    )
    assert created.status_code == 200
    assert "<script>" not in created.json()["title"]
    assert "<img" not in created.json()["summary"]


def test_public_profile_requires_career_source(showcase_settings):
    memory = MemoryShowcaseSource()
    app = create_portal_app(showcase_settings)
    app.state.showcase_source = memory
    client = TestClient(app)
    missing = client.get("/api/public/profiles/demo-author", headers={"Host": "www.example.test"})
    assert missing.status_code == 404
    memory.unavailable = True
    unavailable = client.get("/api/public/profiles/demo-author", headers={"Host": "www.example.test"})
    assert unavailable.status_code == 503
