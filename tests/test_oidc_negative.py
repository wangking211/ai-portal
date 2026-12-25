from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app


def _login(client):
    page = client.get("/login")
    assert page.status_code == 200
    html = page.text
    marker = 'name="csrf_token" value="'
    start = html.index(marker) + len(marker)
    csrf = html[start : html.index('"', start)]
    response = client.post("/login", data={"username": "alice", "password": "PortalDemo!23", "csrf_token": csrf})
    assert response.status_code in {302, 303}


def test_authorize_rejects_missing_pkce_plain_method_and_bad_redirect(settings):
    app = create_auth_app(settings)
    client = TestClient(app, base_url="http://testserver", follow_redirects=False)
    _login(client)
    redirect_uri = "http://127.0.0.1:8080/rp/alpha/callback"
    missing = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": "rp-alpha",
            "redirect_uri": redirect_uri,
            "scope": "openid profile",
            "state": "s",
            "nonce": "n",
        },
    )
    assert missing.status_code >= 400 or "error=" in (missing.headers.get("Location") or "")
    plain = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": "rp-alpha",
            "redirect_uri": redirect_uri,
            "scope": "openid profile",
            "state": "s",
            "nonce": "n",
            "code_challenge": "a" * 43,
            "code_challenge_method": "plain",
        },
    )
    assert plain.status_code >= 400 or "error=" in (plain.headers.get("Location") or "")
    bad_redirect = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": "rp-alpha",
            "redirect_uri": "http://evil.example/callback",
            "scope": "openid profile",
            "state": "s",
            "nonce": "n",
            "code_challenge": "a" * 43,
            "code_challenge_method": "S256",
        },
    )
    location = bad_redirect.headers.get("Location") or ""
    assert "evil.example" not in location
    missing_nonce = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": "rp-alpha",
            "redirect_uri": redirect_uri,
            "scope": "openid profile",
            "state": "s",
            "code_challenge": "a" * 43,
            "code_challenge_method": "S256",
        },
    )
    assert missing_nonce.status_code >= 400 or "error=" in (missing_nonce.headers.get("Location") or "")
