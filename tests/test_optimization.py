from __future__ import annotations

import base64
import hashlib
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.db import apply_migrations, connect, thread_connection
from ai_portal.portal_app import create_portal_app

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZQmcAAAAASUVORK5CYII="
)


def _login_csrf(html: str) -> str:
    marker = 'name="csrf_token" value="'
    start = html.index(marker) + len(marker)
    return html[start : html.index('"', start)]


def test_thread_local_connection_uses_separate_connections(tmp_path):
    db = tmp_path / "portal.sqlite"
    conn = thread_connection(db)
    apply_migrations(conn, kind="portal")
    barrier = threading.Barrier(8)

    def worker(index: int):
        barrier.wait()
        conn.execute("SELECT ? AS n", (index,)).fetchone()
        return id(conn.raw)

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(worker, range(8)))
    assert len(set(ids)) == 8
    # The same thread reuses its own connection.
    assert id(conn.raw) == id(conn.raw)
    conn.close_all()


def test_auth_login_rate_limit_persists_in_identity_db(settings):
    app = create_auth_app(settings)
    client = TestClient(app, base_url="http://testserver", follow_redirects=False)
    page = client.get("/login")
    assert page.status_code == 200
    csrf_token = _login_csrf(page.text)
    statuses = []
    for _ in range(9):
        response = client.post(
            "/login",
            data={"username": "alice", "password": "definitely-wrong", "csrf_token": csrf_token},
        )
        statuses.append(response.status_code)
    assert statuses[:8] == [200] * 8
    assert statuses[8] == 429
    attempts = app.state.db.execute("SELECT COUNT(*) AS n FROM login_attempts WHERE bucket LIKE '%alice'").fetchone()["n"]
    assert attempts >= 8


def test_auth_tampered_session_cookie_is_rejected(settings):
    app = create_auth_app(settings)
    client = TestClient(app, base_url="http://testserver", follow_redirects=False)
    page = client.get("/login")
    csrf_token = _login_csrf(page.text)
    login = client.post("/login", data={"username": "alice", "password": "PortalDemo!23", "csrf_token": csrf_token})
    assert login.status_code == 302
    raw_cookie = client.cookies.get("auth_session")
    assert raw_cookie
    tampered = raw_cookie[:-1] + ("0" if raw_cookie[-1] != "0" else "1")
    forged = TestClient(app, base_url="http://testserver", follow_redirects=False, cookies={"auth_session": tampered})
    response = forged.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": "rp-alpha",
            "redirect_uri": "http://127.0.0.1:8080/rp/alpha/callback",
            "scope": "openid profile",
            "state": "s",
            "nonce": "n",
            "code_challenge": "a" * 43,
            "code_challenge_method": "S256",
        },
    )
    assert response.status_code in {302, 303}
    location = response.headers.get("location", "")
    assert "code=" not in location
    assert location.startswith("/login")


def test_public_site_etag_304(settings):
    app = create_portal_app(settings)
    client = TestClient(app)
    first = client.get("/api/public/site", headers={"Host": "www.example.test"})
    assert first.status_code == 200
    etag = first.headers.get("etag")
    assert etag
    cached = client.get("/api/public/site", headers={"Host": "www.example.test", "If-None-Match": etag})
    assert cached.status_code == 304
    assert cached.content == b""


def test_versioned_media_long_cache_and_etag(settings):
    prod = replace(settings, app_env="production")
    app = create_portal_app(prod)
    data = PNG_1X1
    digest = hashlib.sha256(data).hexdigest()
    relative = Path("media") / "corporate" / "m-test.png"
    target = prod.data_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    app.state.store.register_media(
        site_id="corporate",
        tenant_id="demo-tenant-a",
        asset_id="m-test",
        filename="pixel.png",
        mime="image/png",
        size=len(data),
        sha256=digest,
        width=1,
        height=1,
        alt="pixel",
        source="test",
        license="test",
        storage_path=relative.as_posix(),
        approval_state="approved",
    )
    client = TestClient(app)
    url = f"/media/m-test?v={digest[:12]}"
    first = client.get(url, headers={"Host": "www.example.test"})
    assert first.status_code == 200
    assert "immutable" in first.headers["cache-control"]
    etag = first.headers["etag"]
    second = client.get(url, headers={"Host": "www.example.test", "If-None-Match": etag})
    assert second.status_code == 304
    assert second.content == b""
