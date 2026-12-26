from __future__ import annotations

import json
import secrets
import time

from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.db import connect
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app


def bind_session(settings, username: str, *, host: str = "testserver", surface: str = "public", organization_id: str | None = None):
    create_auth_app(settings)
    app = create_portal_app(settings)
    identity = connect(settings.identity_db)
    row = identity.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    orgs = json.loads(row["organizations"])
    sid = secrets.token_urlsafe(24)
    now = int(time.time())
    identity.execute(
        "INSERT INTO auth_sessions (session_id, subject_id, auth_time, expires_at) VALUES (?, ?, ?, ?)",
        (sid, row["subject_id"], now, now + 8 * 3600),
    )
    identity.commit()
    session_id = app.state.store.create_session(
        subject_id=row["subject_id"],
        tenant_id=row["tenant_id"],
        organization_id=organization_id or orgs[0]["organization_id"],
        id_token=None,
        issuer=settings.auth_issuer,
        sid=sid,
        surface=surface,
        host=host,
        client_id="portal-bff",
    )
    return app, session_id, row, sid


def csrf_token(app, session_id: str) -> str:
    return app.state.store.get_session(session_id)["csrf_token"]


def publish_reviewed(client: TestClient, session_id: str, csrf: str, site_id: str, entity_id: str, locale: str = "zh-CN"):
    """Reviewer flow: read the exact release candidate, then publish with its digest and binding version."""
    candidate = client.get(
        f"/api/admin/sites/{site_id}/content/{entity_id}/candidate",
        params={"locale": locale},
        cookies={SESSION_COOKIE: session_id},
    )
    assert candidate.status_code == 200, candidate.text
    body = candidate.json()
    return client.post(
        f"/api/admin/sites/{site_id}/content/publish",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": entity_id, "expectedVersion": body["bindingVersion"], "candidateDigest": body["candidateDigest"], "locale": locale},
    )


def cms_cas(client: TestClient, session_id: str, site_id: str = "corporate", locale: str = "zh-CN") -> dict:
    revisions = client.get(
        f"/api/admin/sites/{site_id}/revisions",
        params={"locale": locale},
        cookies={SESSION_COOKIE: session_id},
    ).json()
    draft = revisions.get("draft") or {}
    published = revisions.get("published") or {}
    payload = {"locale": locale, "basePublishedRevision": published.get("revision") or 0}
    if draft.get("state") == "draft":
        payload["expectedEditVersion"] = draft.get("editVersion") or 1
    return payload
