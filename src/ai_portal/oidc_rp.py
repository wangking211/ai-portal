from __future__ import annotations

import base64
import hashlib
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from .http_opts import httpx_kwargs


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def new_state() -> str:
    return secrets.token_urlsafe(24)


def authorize_url(
    *,
    issuer: str,
    client_id: str,
    redirect_uri: str,
    state: str,
    nonce: str,
    challenge: str,
) -> str:
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{issuer}/oauth/authorize?{query}"


def exchange_code(
    *,
    issuer: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    code: str,
    verifier: str,
) -> dict[str, Any]:
    response = httpx.post(
        f"{issuer}/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "client_secret": client_secret,
            "code_verifier": verifier,
        },
        **httpx_kwargs(timeout=10.0),
    )
    response.raise_for_status()
    return response.json()


def verify_id_token(*, issuer: str, client_id: str, id_token: str, nonce: str) -> dict[str, Any]:
    header = jwt.get_unverified_header(id_token)
    kid = header.get("kid")
    response = httpx.get(f"{issuer}/oauth/jwks", **httpx_kwargs(timeout=10.0))
    response.raise_for_status()
    keys = response.json().get("keys") or []
    matched = [item for item in keys if not kid or item.get("kid") == kid]
    if not matched:
        raise ValueError("jwks kid missing")
    signing_key = jwt.PyJWK.from_dict(matched[0]).key
    claims = jwt.decode(
        id_token,
        signing_key,
        algorithms=["RS256"],
        audience=client_id,
        issuer=issuer,
    )
    if claims.get("nonce") != nonce:
        raise ValueError("nonce mismatch")
    if int(claims.get("exp") or 0) < int(time.time()):
        raise ValueError("id token expired")
    return claims


def fetch_userinfo(issuer: str, access_token: str) -> dict[str, Any]:
    response = httpx.get(
        f"{issuer}/oauth/userinfo",
        headers={"Authorization": f"Bearer {access_token}"},
        **httpx_kwargs(timeout=10.0),
    )
    response.raise_for_status()
    return response.json()
