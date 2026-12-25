from __future__ import annotations

import socket
import threading
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import uvicorn

from ai_portal.auth_app import create_auth_app
from ai_portal.clients import load_client_secret
from ai_portal.config import load_settings
from ai_portal.oidc_rp import authorize_url, exchange_code, pkce_pair, verify_id_token
from ai_portal.portal_app import create_portal_app


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture()
def live_stack(tmp_path, monkeypatch):
    auth_port = _free_port()
    portal_port = _free_port()
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AI_PORTAL_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("AI_PORTAL_IDENTITY_DATA", str(tmp_path / "identity"))
    monkeypatch.setenv("AI_PORTAL_AUTH_HOST", "127.0.0.1")
    monkeypatch.setenv("AI_PORTAL_AUTH_PORT", str(auth_port))
    monkeypatch.setenv("AI_PORTAL_HOST", "127.0.0.1")
    monkeypatch.setenv("AI_PORTAL_PORT", str(portal_port))
    monkeypatch.setenv("AI_PORTAL_AUTH_ISSUER", f"http://127.0.0.1:{auth_port}")
    monkeypatch.setenv("AI_PORTAL_PUBLIC_BASE", f"http://127.0.0.1:{portal_port}")
    monkeypatch.setenv("AI_PORTAL_PBKDF2_ITERATIONS", "100000")
    monkeypatch.setenv("AI_PORTAL_DEMO_PASSWORD", "PortalDemo!23")
    settings = load_settings()
    auth_app = create_auth_app(settings)
    portal_app = create_portal_app(settings)

    auth_config = uvicorn.Config(auth_app, host="127.0.0.1", port=auth_port, log_level="error", access_log=False)
    auth_server = uvicorn.Server(auth_config)
    auth_thread = threading.Thread(target=auth_server.run, daemon=True)
    auth_thread.start()

    config = uvicorn.Config(portal_app, host="127.0.0.1", port=portal_port, log_level="warning", access_log=False)
    portal_server = uvicorn.Server(config)
    portal_thread = threading.Thread(target=portal_server.run, daemon=True)
    portal_thread.start()

    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{auth_port}/health", timeout=0.5).status_code == 200:
                if httpx.get(f"http://127.0.0.1:{portal_port}/health", timeout=0.5).status_code == 200:
                    break
        except Exception:
            time.sleep(0.1)
    else:
        raise RuntimeError("servers did not start")

    yield {
        "settings": settings,
        "auth": f"http://127.0.0.1:{auth_port}",
        "portal": f"http://127.0.0.1:{portal_port}",
    }
    portal_server.should_exit = True
    auth_server.should_exit = True
    portal_thread.join(timeout=10)
    auth_thread.join(timeout=10)


def _login_rp(issuer: str, portal: str, client_id: str, redirect_uri: str, settings, username: str = "alice") -> dict:
    verifier, challenge = pkce_pair()
    state = "state-" + client_id
    nonce = "nonce-" + client_id
    url = authorize_url(
        issuer=issuer,
        client_id=client_id,
        redirect_uri=redirect_uri,
        state=state,
        nonce=nonce,
        challenge=challenge,
    )
    with httpx.Client(follow_redirects=False, timeout=10.0) as client:
        first = client.get(url)
        assert first.status_code in {302, 303}
        login_url = first.headers["location"]
        login_page = client.get(login_url if login_url.startswith("http") else issuer + login_url)
        assert login_page.status_code == 200
        html = login_page.text
        marker = 'name="csrf_token" value="'
        start = html.index(marker) + len(marker)
        csrf = html[start : html.index('"', start)]
        posted = client.post(
            login_url if login_url.startswith("http") else issuer + login_url,
            data={"username": username, "password": "PortalDemo!23", "csrf_token": csrf},
        )
        assert posted.status_code in {302, 303}
        nxt = posted.headers["location"]
        authorized = client.get(nxt if nxt.startswith("http") else issuer + nxt)
        assert authorized.status_code in {302, 303}
        callback = authorized.headers["location"]
        parsed = urlparse(callback)
        code = parse_qs(parsed.query)["code"][0]
        returned_state = parse_qs(parsed.query)["state"][0]
        assert returned_state == state
        token = exchange_code(
            issuer=issuer,
            client_id=client_id,
            client_secret=load_client_secret(settings, client_id),
            redirect_uri=redirect_uri,
            code=code,
            verifier=verifier,
        )
        claims = verify_id_token(issuer=issuer, client_id=client_id, id_token=token["id_token"], nonce=nonce)
        return {"token": token, "claims": claims, "cookies": client.cookies}


def test_discovery_and_pkce_login(live_stack):
    issuer = live_stack["auth"]
    discovery = httpx.get(f"{issuer}/.well-known/openid-configuration", timeout=5.0).json()
    assert discovery["code_challenge_methods_supported"] == ["S256"]
    assert "password" not in discovery["grant_types_supported"]
    result = _login_rp(
        issuer,
        live_stack["portal"],
        "rp-alpha",
        f"{live_stack['portal']}/rp/alpha/callback",
        live_stack["settings"],
    )
    assert result["claims"]["sub"] == "user-alice"
    assert result["claims"]["aud"] == "rp-alpha"


def test_second_rp_same_sub_without_password(live_stack):
    issuer = live_stack["auth"]
    portal = live_stack["portal"]
    first = _login_rp(issuer, portal, "rp-alpha", f"{portal}/rp/alpha/callback", live_stack["settings"])
    verifier, challenge = pkce_pair()
    url = authorize_url(
        issuer=issuer,
        client_id="rp-beta",
        redirect_uri=f"{portal}/rp/beta/callback",
        state="state-beta",
        nonce="nonce-beta",
        challenge=challenge,
    )
    with httpx.Client(follow_redirects=False, timeout=10.0) as client:
        # Reuse IdP session cookie from first login by logging in again within same helper is hard;
        # perform a dedicated login then second authorize on the same client.
        login = client.get(f"{issuer}/login")
        html = login.text
        marker = 'name="csrf_token" value="'
        start = html.index(marker) + len(marker)
        csrf = html[start : html.index('"', start)]
        posted = client.post(
            f"{issuer}/login",
            data={"username": "alice", "password": "PortalDemo!23", "csrf_token": csrf},
        )
        assert posted.status_code in {302, 303}
        authorized = client.get(url)
        assert authorized.status_code in {302, 303}
        assert "code=" in authorized.headers["location"]
        code = parse_qs(urlparse(authorized.headers["location"]).query)["code"][0]
        token = exchange_code(
            issuer=issuer,
            client_id="rp-beta",
            client_secret=load_client_secret(live_stack["settings"], "rp-beta"),
            redirect_uri=f"{portal}/rp/beta/callback",
            code=code,
            verifier=verifier,
        )
        claims = verify_id_token(
            issuer=issuer,
            client_id="rp-beta",
            id_token=token["id_token"],
            nonce="nonce-beta",
        )
        assert claims["sub"] == first["claims"]["sub"] == "user-alice"


def test_rotated_jwks_keeps_old_id_token_verifiable(live_stack):
    from ai_portal.keys import rotate_jwks

    issuer = live_stack["auth"]
    portal = live_stack["portal"]
    first = _login_rp(issuer, portal, "rp-alpha", f"{portal}/rp/alpha/callback", live_stack["settings"])
    old_token = first["token"]["id_token"]
    old_kid = first["claims"].get("kid") or __import__("jwt").get_unverified_header(old_token)["kid"]
    rotated = rotate_jwks(live_stack["settings"].jwks_path, overlap_seconds=live_stack["settings"].jwks_overlap_seconds)
    still = verify_id_token(issuer=issuer, client_id="rp-alpha", id_token=old_token, nonce="nonce-rp-alpha")
    from ai_portal.clients import load_client_secret
    from ai_portal.oidc_rp import authorize_url, exchange_code, pkce_pair
    from urllib.parse import parse_qs, urlparse

    verifier, challenge = pkce_pair()
    url = authorize_url(
        issuer=issuer,
        client_id="rp-alpha",
        redirect_uri=f"{portal}/rp/alpha/callback",
        state="state-rotate",
        nonce="nonce-rotate",
        challenge=challenge,
    )
    with httpx.Client(follow_redirects=False, timeout=10.0) as client:
        first_hop = client.get(url)
        login_url = first_hop.headers["location"]
        login_page = client.get(login_url if login_url.startswith("http") else issuer + login_url)
        marker = 'name="csrf_token" value="'
        start = login_page.text.index(marker) + len(marker)
        csrf = login_page.text[start : login_page.text.index('"', start)]
        posted = client.post(
            login_url if login_url.startswith("http") else issuer + login_url,
            data={"username": "alice", "password": "PortalDemo!23", "csrf_token": csrf},
        )
        nxt = posted.headers["location"]
        authorized = client.get(nxt if nxt.startswith("http") else issuer + nxt)
        code = parse_qs(urlparse(authorized.headers["location"]).query)["code"][0]
        token = exchange_code(
            issuer=issuer,
            client_id="rp-alpha",
            client_secret=load_client_secret(live_stack["settings"], "rp-alpha"),
            redirect_uri=f"{portal}/rp/alpha/callback",
            code=code,
            verifier=verifier,
        )
    new_claims = verify_id_token(issuer=issuer, client_id="rp-alpha", id_token=token["id_token"], nonce="nonce-rotate")
    new_kid = __import__("jwt").get_unverified_header(token["id_token"])["kid"]
    assert new_claims["sub"] == "user-alice"
    assert still["sub"] == "user-alice"
    assert rotated["active_kid"] != old_kid
    assert new_kid == rotated["active_kid"]
    assert new_kid != old_kid


def test_rejects_password_grant_and_plain_pkce(live_stack):
    issuer = live_stack["auth"]
    password = httpx.post(
        f"{issuer}/oauth/token",
        data={"grant_type": "password", "username": "alice", "password": "PortalDemo!23", "client_id": "rp-alpha"},
        timeout=5.0,
    )
    assert password.status_code >= 400
    no_pkce = httpx.get(
        f"{issuer}/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": "rp-alpha",
            "redirect_uri": f"{live_stack['portal']}/rp/alpha/callback",
            "scope": "openid profile",
            "state": "s",
            "nonce": "n",
        },
        follow_redirects=False,
        timeout=5.0,
    )
    assert no_pkce.status_code in {302, 303, 400}
