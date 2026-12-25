from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.db import connect
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
import json


def _csrf(app, session_id: str) -> str:
    row = app.state.store.get_session(session_id)
    return row["csrf_token"]


def _login_session(settings, username: str) -> tuple:
    create_auth_app(settings)
    app = create_portal_app(settings)
    identity = connect(settings.identity_db)
    row = identity.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    orgs = json.loads(row["organizations"])
    session_id = app.state.store.create_session(
        subject_id=row["subject_id"],
        tenant_id=row["tenant_id"],
        organization_id=orgs[0]["organization_id"],
        id_token=None,
    )
    return app, session_id, orgs


def test_org_switch_rejects_foreign_org(settings):
    app, session_id, orgs = _login_session(settings, "alice")
    client = TestClient(app)
    token = _csrf(app, session_id)
    denied = client.post(
        "/api/org/switch",
        cookies={SESSION_COOKIE: session_id},
        data={"organization_id": "org-b", "csrf_token": token},
        follow_redirects=False,
    )
    assert denied.status_code == 403
    allowed = client.post(
        "/api/org/switch",
        cookies={SESSION_COOKIE: session_id},
        data={"organization_id": orgs[0]["organization_id"], "csrf_token": token},
        follow_redirects=False,
    )
    assert allowed.status_code == 302


def test_logout_revokes_local_session(settings):
    app, session_id, _ = _login_session(settings, "alice")
    client = TestClient(app, follow_redirects=False)
    me = client.get("/api/me", cookies={SESSION_COOKIE: session_id})
    assert me.status_code == 200
    logout = client.post(
        "/auth/logout",
        cookies={SESSION_COOKIE: session_id},
        data={"csrf_token": _csrf(app, session_id)},
    )
    assert logout.status_code == 302
    after = client.get("/api/me", cookies={SESSION_COOKIE: session_id})
    assert after.status_code == 401


def test_rollback_restores_previous_published_revision(settings):
    app, editor_session, _ = _login_session(settings, "editor")
    _, reviewer_session, _ = _login_session(settings, "reviewer")
    client = TestClient(app)
    original = client.get("/", headers={"Host": "www.example.test"}).text
    draft = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor_session},
        headers={"X-CSRF-Token": _csrf(app, editor_session)},
        json={
            "route": "/",
            "seo": {"title": "回滚测试", "description": "回滚"},
            "blocks": [{"type": "hero", "kicker": "RB", "title": "将被回滚的标题", "body": "临时发布"}],
        },
    )
    revision = draft.json()["revision"]
    submitted = client.post(
        "/api/admin/sites/corporate/submit",
        cookies={SESSION_COOKIE: editor_session},
        headers={"X-CSRF-Token": _csrf(app, editor_session)},
        json={"revision": revision},
    )
    assert submitted.status_code == 200
    published = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer_session},
        headers={"X-CSRF-Token": _csrf(app, reviewer_session)},
        json={"revision": revision},
    )
    assert published.status_code == 200
    assert "将被回滚的标题" in client.get("/", headers={"Host": "www.example.test"}).text
    rolled = client.post(
        "/api/admin/sites/corporate/rollback",
        cookies={SESSION_COOKIE: reviewer_session},
        headers={"X-CSRF-Token": _csrf(app, reviewer_session)},
        json={"revision": 1},
    )
    assert rolled.status_code == 200
    restored = client.get("/", headers={"Host": "www.example.test"}).text
    assert "将被回滚的标题" not in restored
    assert "把学习、人才和产品入口放在同一处" in original
