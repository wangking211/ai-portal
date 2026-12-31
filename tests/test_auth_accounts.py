from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app


def _csrf(html: str) -> str:
    marker = 'name="csrf_token" value="'
    start = html.index(marker) + len(marker)
    return html[start : html.index('"', start)]


def _login(client: TestClient, username: str, password: str):
    page = client.get("/login")
    assert page.status_code == 200
    csrf = _csrf(page.text)
    return client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": csrf},
    )


def test_password_change_requires_session_csrf_and_revokes_old_credentials(settings):
    settings.identity_db.parent.mkdir(parents=True, exist_ok=True)
    app = create_auth_app(settings)
    client = TestClient(app, base_url="http://testserver", follow_redirects=False)

    anonymous = client.get("/account/password")
    assert anonymous.status_code == 302
    assert anonymous.headers["location"].startswith("/login?next=")

    assert _login(client, "alice", "PortalDemo!23").status_code == 302
    page = client.get("/account/password")
    assert page.status_code == 200
    assert "修改密码" in page.text and "当前账号" in page.text
    csrf = _csrf(page.text)

    missing_csrf = client.post(
        "/account/password",
        data={"current_password": "PortalDemo!23", "new_password": "NewPortal!2345", "confirm_password": "NewPortal!2345"},
    )
    assert missing_csrf.status_code == 400
    wrong_current = client.post(
        "/account/password",
        data={"csrf_token": csrf, "current_password": "wrong-password", "new_password": "NewPortal!2345", "confirm_password": "NewPortal!2345"},
    )
    assert wrong_current.status_code == 400 and "当前密码不正确" in wrong_current.text
    mismatch = client.post(
        "/account/password",
        data={"csrf_token": csrf, "current_password": "PortalDemo!23", "new_password": "NewPortal!2345", "confirm_password": "OtherPortal!2345"},
    )
    assert mismatch.status_code == 400 and "两次输入的新密码不一致" in mismatch.text
    too_short = client.post(
        "/account/password",
        data={"csrf_token": csrf, "current_password": "PortalDemo!23", "new_password": "short", "confirm_password": "short"},
    )
    assert too_short.status_code == 400

    changed = client.post(
        "/account/password",
        data={
            "csrf_token": csrf,
            "current_password": "PortalDemo!23",
            "new_password": "NewPortal!2345",
            "confirm_password": "NewPortal!2345",
        },
    )
    assert changed.status_code == 302
    assert changed.headers["location"] == "/login?password_changed=1"
    sessions = app.state.db.execute(
        "SELECT COUNT(*) AS n FROM auth_sessions WHERE subject_id = 'user-alice'"
    ).fetchone()["n"]
    assert sessions == 0
    action = app.state.db.execute(
        "SELECT 1 FROM audit_events WHERE actor = 'user-alice' AND action = 'password_changed'"
    ).fetchone()
    assert action is not None

    fresh = TestClient(app, base_url="http://testserver", follow_redirects=False)
    assert _login(fresh, "alice", "PortalDemo!23").status_code == 200
    assert _login(fresh, "alice", "NewPortal!2345").status_code == 302


def test_admin_invitation_registration_and_revocation(settings):
    app = create_auth_app(settings)
    admin = TestClient(app, base_url="http://testserver", follow_redirects=False)
    assert _login(admin, "alice", "PortalDemo!23").status_code == 302
    # alice starts as learner, so the admin page is forbidden.
    assert admin.get("/admin/invites").status_code == 403

    app.state.db.execute("UPDATE users SET roles = ? WHERE username = 'alice'", ('["platform_admin"]',))
    app.state.db.commit()
    page = admin.get("/admin/invites")
    assert page.status_code == 200
    assert "账号邀请" in page.text and "生成一次性注册链接" in page.text
    csrf = _csrf(page.text)

    created = admin.post(
        "/admin/invites",
        data={
            "csrf_token": csrf,
            "username": "learner01",
            "display_name": "学员一号",
            "tenant_id": "demo-tenant-a",
            "role": "learner",
            "organization_id": "org-a",
            "organization_name": "知行集团",
            "entitlements": "aicourse.access",
            "expiry_days": "7",
        },
    )
    assert created.status_code == 200, created.text
    match = re.search(r"http://[^\s<]+/register\?invite=[A-Za-z0-9_-]+", created.text)
    assert match, created.text
    link = match.group(0)
    token = link.split("invite=", 1)[1]
    row = app.state.db.execute(
        "SELECT * FROM account_invitations WHERE username = 'learner01'"
    ).fetchone()
    assert row is not None
    assert row["token_hash"] == hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert token not in row["token_hash"]

    # Duplicate pending invite for the same username is rejected.
    duplicate = admin.post(
        "/admin/invites",
        data={
            "csrf_token": csrf,
            "username": "learner01",
            "display_name": "重复",
            "tenant_id": "demo-tenant-a",
            "role": "learner",
            "organization_id": "org-a",
            "organization_name": "知行集团",
            "expiry_days": "7",
        },
    )
    assert duplicate.status_code == 409

    invitee = TestClient(app, base_url="http://testserver", follow_redirects=False)
    register_page = invitee.get(f"/register?invite={token}")
    assert register_page.status_code == 200
    assert "learner01" in register_page.text and "学员一号" in register_page.text
    reg_csrf = _csrf(register_page.text)
    invalid = invitee.post(
        f"/register?invite={token}",
        data={"csrf_token": reg_csrf, "password": "Learner!2345", "confirm_password": "Mismatch!2345"},
    )
    assert invalid.status_code == 400
    registered = invitee.post(
        f"/register?invite={token}",
        data={"csrf_token": reg_csrf, "password": "Learner!2345", "confirm_password": "Learner!2345"},
    )
    assert registered.status_code == 302
    assert registered.headers["location"] == "/login?registered=1"

    user = app.state.db.execute(
        "SELECT * FROM users WHERE username = 'learner01'"
    ).fetchone()
    assert user is not None and user["subject_id"].startswith("user-invite-")
    assert user["tenant_id"] == "demo-tenant-a"
    assert user["roles"] == '["learner"]'
    assert user["entitlements"] == '["aicourse.access"]'
    assert user["organizations"] == '[{"organization_id": "org-a", "name": "知行集团"}]'
    used = app.state.db.execute(
        "SELECT used_at, used_subject_id FROM account_invitations WHERE username = 'learner01'"
    ).fetchone()
    assert used["used_at"] and used["used_subject_id"] == user["subject_id"]
    assert invitee.get(f"/register?invite={token}").status_code == 404
    assert invitee.post(
        f"/register?invite={token}",
        data={"csrf_token": reg_csrf, "password": "Another!2345", "confirm_password": "Another!2345"},
    ).status_code == 404

    new_user = TestClient(app, base_url="http://testserver", follow_redirects=False)
    assert _login(new_user, "learner01", "Learner!2345").status_code == 302

    # A second invitation can be revoked before use.
    second = admin.post(
        "/admin/invites",
        data={
            "csrf_token": csrf,
            "username": "learner02",
            "display_name": "学员二号",
            "tenant_id": "demo-tenant-a",
            "role": "learner",
            "organization_id": "org-a",
            "organization_name": "知行集团",
            "expiry_days": "3",
        },
    )
    assert second.status_code == 200
    second_link = re.search(r"http://[^\s<]+/register\?invite=[A-Za-z0-9_-]+", second.text)
    assert second_link
    second_token = second_link.group(0).split("invite=", 1)[1]
    invite_id = app.state.db.execute(
        "SELECT invite_id FROM account_invitations WHERE username = 'learner02'"
    ).fetchone()["invite_id"]
    revoked = admin.post(f"/admin/invites/{invite_id}/revoke", data={"csrf_token": csrf})
    assert revoked.status_code == 302
    assert invitee.get(f"/register?invite={second_token}").status_code == 404

    # Expired invites also fail closed.
    third = admin.post(
        "/admin/invites",
        data={
            "csrf_token": csrf,
            "username": "learner03",
            "display_name": "学员三号",
            "tenant_id": "demo-tenant-a",
            "role": "learner",
            "organization_id": "org-a",
            "organization_name": "知行集团",
            "expiry_days": "1",
        },
    )
    assert third.status_code == 200
    third_token = re.search(r"http://[^\s<]+/register\?invite=[A-Za-z0-9_-]+", third.text).group(0).split("invite=", 1)[1]
    app.state.db.execute(
        "UPDATE account_invitations SET expires_at = ? WHERE username = 'learner03'",
        (int(datetime.now(timezone.utc).timestamp()) - 10,),
    )
    app.state.db.commit()
    assert invitee.get(f"/register?invite={third_token}").status_code == 404
