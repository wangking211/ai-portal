from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app


def _session_for(settings, username: str) -> str:
    import json
    from ai_portal.db import connect

    create_auth_app(settings)
    app = create_portal_app(settings)
    identity = connect(settings.identity_db)
    row = identity.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    store = app.state.store
    orgs = json.loads(row["organizations"])
    session_id = store.create_session(
        subject_id=row["subject_id"],
        tenant_id=row["tenant_id"],
        organization_id=orgs[0]["organization_id"],
        id_token=None,
    )
    return app, session_id


def _csrf(app, session_id: str) -> str:
    return app.state.store.get_session(session_id)["csrf_token"]


def test_editor_cannot_publish_and_cross_tenant_denied(settings):
    app, editor = _session_for(settings, "editor")
    _, reviewer = _session_for(settings, "reviewer")
    _, bob_client_session = _session_for(settings, "bob")
    client = TestClient(app)

    draft = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": _csrf(app, editor)},
        json={
            "route": "/",
            "seo": {"title": "草稿标题", "description": "草稿"},
            "blocks": [{"type": "hero", "kicker": "DRAFT", "title": "未发布标题", "body": "匿名不可见"}],
        },
    )
    assert draft.status_code == 200
    revision = draft.json()["revision"]

    public = client.get("/api/public/site", headers={"Host": "www.example.test"})
    assert "未发布标题" not in str(public.json())

    editor_publish = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": _csrf(app, editor)},
        json={"revision": revision},
    )
    assert editor_publish.status_code == 403

    submitted = client.post(
        "/api/admin/sites/corporate/submit",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": _csrf(app, editor)},
        json={"revision": revision},
    )
    assert submitted.status_code == 200
    published = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": _csrf(app, reviewer)},
        json={"revision": revision},
    )
    assert published.status_code == 200
    public_after = client.get("/", headers={"Host": "www.example.test"})
    assert "未发布标题" in public_after.text

    cross = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: bob_client_session},
        headers={"X-CSRF-Token": _csrf(app, bob_client_session)},
        json={"route": "/", "seo": {"title": "x", "description": "y"}, "blocks": [{"type": "hero", "title": "x", "body": "y"}]},
    )
    assert cross.status_code == 403


def test_unauthorized_app_launch_rejected(settings):
    app, alice = _session_for(settings, "alice")
    client = TestClient(app)
    apps = client.get("/api/apps", cookies={SESSION_COOKIE: alice})
    assert apps.status_code == 200
    ids = [item["productId"] for item in apps.json()["apps"]]
    assert "aicourse" in ids
    assert "deeptutor" not in ids
    denied = client.post(
        "/api/apps/deeptutor/launch",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": _csrf(app, alice)},
    )
    assert denied.status_code == 403
    allowed = client.post(
        "/api/apps/aicourse/launch",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": _csrf(app, alice)},
    )
    assert allowed.status_code == 200
    assert "token" not in allowed.json()["launchUrl"]
