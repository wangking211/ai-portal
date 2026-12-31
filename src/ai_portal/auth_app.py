from __future__ import annotations

import base64
import hashlib
import hmac
import html as html_lib
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from authlib.common.security import generate_token
from authlib.oauth2.rfc6749 import (
    AuthorizationCodeMixin,
    AuthorizationServer as CoreAuthorizationServer,
    ClientMixin,
    JsonPayload,
    JsonRequest,
    OAuth2Payload,
    OAuth2Request,
    TokenMixin,
    grants,
)
from authlib.oauth2.rfc6749.errors import OAuth2Error
from authlib.oauth2.rfc6749.models import AuthorizationSessionMixin
from authlib.oauth2.rfc6750 import BearerTokenGenerator
from authlib.oauth2.rfc7009 import RevocationEndpoint
from authlib.oauth2.rfc7636 import CodeChallenge
from authlib.oidc.core.grants import OpenIDCode
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from joserfc.jwk import KeySet
from starlette.datastructures import FormData, Headers, QueryParams

from .audit import write_audit
from .clients import load_client_secret
from .config import Settings, load_settings
from .crypto import ensure_text_secret
from .db import apply_migrations, thread_connection
from .keys import active_kid, load_keyset, public_jwks, rotate_jwks
from .passwords import PasswordPolicyError, hash_password, validate_password, verify_password
from .account_pages import render_admin_invites, render_change_password, render_message, render_register
from .seed import seed_identity

AUTH_SESSION_COOKIE = "auth_session"
ACCOUNT_ROLES = ("learner", "site_editor", "site_reviewer", "operator", "tenant_admin", "platform_admin")
USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
TENANT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
ENTITLEMENT_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
INVITE_EXPIRY_DAYS = {1, 3, 7, 14, 30}
LOGIN_PAGE = """
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>登录 · 知习行身份</title>
  <style>
    :root { color-scheme: light; }
    body { margin: 0; font-family: "Segoe UI", "PingFang SC", sans-serif; background: #102027; color: #f4f7f6; }
    main { max-width: 28rem; margin: 12vh auto; padding: 2rem; background: #173039; }
    h1 { font-family: Palatino, "Songti SC", serif; font-weight: 600; }
    label { display: block; margin: 1rem 0 0.35rem; }
    input { width: 100%; box-sizing: border-box; padding: 0.7rem; border: 1px solid #8aa; background: #0d1b21; color: inherit; }
    button { margin-top: 1.25rem; padding: 0.75rem 1.1rem; border: 0; background: #c46b2c; color: #fff; cursor: pointer; }
    .err { color: #ffb4a8; }
    p { color: #d5e0de; line-height: 1.5; }
    a { color: #ffd08a; }
    .muted { color: #a9bfbc; font-size: 0.9rem; }
  </style>
</head>
<body>
  <main>
    <h1>知习行统一身份</h1>
    <p>这是独立认证入口。产品不会在此收集第二套密码。</p>
    __ERROR__
    <form method="post">
      <input type="hidden" name="csrf_token" value="__CSRF__">
      <label for="username">用户名</label>
      <input id="username" name="username" autocomplete="username" required>
      <label for="password">密码</label>
      <input id="password" name="password" type="password" autocomplete="current-password" required>
      <button type="submit">登录</button>
    </form>
    <p><a href="/login?next=/account/password">修改密码</a></p>
    <p class="muted">首次使用？请打开管理员提供的邀请注册链接完成注册。</p>
  </main>
</body>
</html>
"""


def _render_login(error: str | None, csrf_token: str, notice: str | None = None) -> str:
    messages = ""
    if error:
        messages += f'<p class="err" role="alert">{html_lib.escape(error)}</p>'
    if notice:
        messages += f'<p class="ok" role="status">{html_lib.escape(notice)}</p>'
    return LOGIN_PAGE.replace("__ERROR__", messages).replace("__CSRF__", html_lib.escape(csrf_token))


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def _session_signature(payload: str, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()


def encode_session(data: dict[str, Any], secret: str) -> str:
    payload = _b64encode(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return f"{payload}.{_session_signature(payload, secret)}"


def decode_session(cookie_value: str | None, secret: str) -> dict[str, Any]:
    if not cookie_value or "." not in cookie_value:
        return {}
    payload, signature = cookie_value.split(".", 1)
    expected = _session_signature(payload, secret)
    if not secrets.compare_digest(signature, expected):
        return {}
    try:
        data = json.loads(_b64decode(payload).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


@dataclass
class User:
    subject_id: str
    username: str
    display_name: str
    email: str | None
    tenant_id: str
    status: str
    roles: list[str]
    entitlements: list[str]
    organizations: list[dict[str, str]]

    def get_user_id(self) -> str:
        return self.subject_id


@dataclass
class Client(ClientMixin):
    client_id: str
    client_secret: str | None
    redirect_uris: list[str]
    scope: str
    grant_types: list[str]
    response_types: list[str]
    token_endpoint_auth_method: str
    post_logout_redirect_uris: list[str]

    def get_client_id(self) -> str:
        return self.client_id

    def get_default_redirect_uri(self) -> str | None:
        return self.redirect_uris[0] if self.redirect_uris else None

    def get_allowed_scope(self, scope: str | None) -> str:
        allowed = set(self.scope.split())
        if not scope:
            return self.scope
        return " ".join(item for item in scope.split() if item in allowed)

    def check_redirect_uri(self, redirect_uri: str) -> bool:
        return redirect_uri in self.redirect_uris

    def check_client_secret(self, client_secret: str) -> bool:
        if not self.client_secret:
            return False
        return secrets.compare_digest(self.client_secret, client_secret)

    def check_endpoint_auth_method(self, method: str, endpoint: str) -> bool:
        if endpoint == "token":
            return self.token_endpoint_auth_method == method
        return True

    def check_response_type(self, response_type: str) -> bool:
        return response_type in self.response_types

    def check_grant_type(self, grant_type: str) -> bool:
        return grant_type in self.grant_types

    def get_client_secret(self) -> str | None:
        return self.client_secret


@dataclass
class AuthorizationCode(AuthorizationCodeMixin):
    code: str
    client_id: str
    redirect_uri: str
    scope: str | None
    subject_id: str
    nonce: str | None
    code_challenge: str | None
    code_challenge_method: str | None
    auth_time: int | None
    expires_at: int
    sid: str | None = None

    def get_redirect_uri(self) -> str:
        return self.redirect_uri

    def get_scope(self) -> str | None:
        return self.scope

    def get_nonce(self) -> str | None:
        return self.nonce

    def get_auth_time(self) -> int | None:
        return self.auth_time

    def get_acr(self) -> str | None:
        return None

    def get_amr(self) -> list[str] | None:
        return ["pwd"]

    def is_expired(self) -> bool:
        return self.expires_at < int(time.time())


@dataclass
class Token(TokenMixin):
    access_token: str
    refresh_token: str | None
    client_id: str
    subject_id: str | None
    scope: str | None
    expires_at: int
    revoked: bool

    def check_client(self, client: Client) -> bool:
        return self.client_id == client.client_id

    def get_scope(self) -> str | None:
        return self.scope

    def get_expires_in(self) -> int:
        return max(self.expires_at - int(time.time()), 0)

    def is_expired(self) -> bool:
        return self.expires_at < int(time.time())

    def is_revoked(self) -> bool:
        return self.revoked


class AuthzSession(AuthorizationSessionMixin):
    def __init__(self, user: User | None, auth_time: int | None):
        self.user = user
        self.auth_time = auth_time

    def get_user(self) -> User | None:
        return self.user

    def get_interaction_time(self, request, interaction: str):
        if interaction == "login":
            return float(self.auth_time) if self.auth_time else None
        return None


class StarletteOAuth2Payload(OAuth2Payload):
    def __init__(self, query: QueryParams, form: FormData):
        self._query = query
        self._form = form
        self._data: dict[str, Any] = {}
        for source in (query, form):
            for key in source.keys():
                if key not in self._data:
                    self._data[key] = source.get(key)
        self._datalist: dict[str, list[Any]] = {}
        for source in (query, form):
            for key in source.keys():
                self._datalist.setdefault(key, []).extend(source.getlist(key))

    @property
    def data(self) -> dict[str, Any]:
        return self._data

    @property
    def datalist(self) -> dict[str, list[Any]]:
        return self._datalist


class StarletteOAuth2Request(OAuth2Request):
    def __init__(
        self,
        request: Request,
        *,
        form: FormData | None = None,
        session_data: dict[str, Any] | None = None,
    ):
        uri = str(request.url)
        # Starlette TestClient uses the non-loopback synthetic host "testserver".
        # Authlib treats it like production HTTP; normalize only this test host.
        if uri.startswith("http://testserver"):
            uri = "http://localhost" + uri[len("http://testserver"):]
        super().__init__(request.method, uri, headers=request.headers)
        self.framework_request = request
        self._query = request.query_params
        self._form = form if form is not None else FormData()
        self.payload = StarletteOAuth2Payload(self._query, self._form)
        self.session_data = session_data if session_data is not None else {}

    @property
    def args(self) -> QueryParams:
        return self._query

    @property
    def form(self) -> FormData:
        return self._form


class _JsonPayload(JsonPayload):
    def __init__(self, data: Any):
        self._data = data

    @property
    def data(self) -> Any:
        return self._data


class StarletteJsonRequest(JsonRequest):
    def __init__(self, request: Request, *, data: Any = None, form: FormData | None = None):
        super().__init__(request.method, str(request.url), headers=request.headers)
        self.framework_request = request
        self.payload = _JsonPayload(data)
        self._form = form if form is not None else FormData()

    @property
    def form(self) -> FormData:
        return self._form


class PortalAuthorizationServer(CoreAuthorizationServer):
    def __init__(self, query_client, save_token, resolve_jwks):
        super().__init__(scopes_supported=["openid", "profile"])
        self._query_client = query_client
        self._save_token = save_token
        self._resolve_jwks = resolve_jwks
        self.register_token_generator(
            "default",
            BearerTokenGenerator(lambda *args, **kwargs: generate_token(42), None, 3600),
        )

    def query_client(self, client_id: str) -> Client | None:
        return self._query_client(client_id)

    def save_token(self, token: dict[str, Any], request: OAuth2Request):
        return self._save_token(token, request)

    def resolve_jwks(self) -> KeySet:
        return self._resolve_jwks()

    def create_oauth2_request(self, request: Any = None) -> StarletteOAuth2Request:
        if isinstance(request, StarletteOAuth2Request):
            return request
        raise TypeError("StarletteOAuth2Request adapter required")

    def create_json_request(self, request: Any = None) -> StarletteJsonRequest:
        if isinstance(request, StarletteJsonRequest):
            return request
        raise TypeError("StarletteJsonRequest adapter required")

    def send_signal(self, name: str, *args: Any, **kwargs: Any) -> None:
        # Framework integration hook; this portal has no signal consumers.
        return None

    def handle_response(
        self,
        status: int | None,
        body: dict[str, Any] | str | None,
        headers: list[tuple[str, str]],
    ) -> Response:
        response_headers = dict(headers or [])
        if isinstance(body, dict):
            return JSONResponse(body, status_code=status or 200, headers=response_headers)
        if status == 204:
            return Response(status_code=204, headers=response_headers)
        if body is None:
            return Response(status_code=status or 200, headers=response_headers)
        return Response(content=body, status_code=status or 200, headers=response_headers)


class TrustedIngressSchemeMiddleware:
    """Honor X-Forwarded-Proto only from the local trusted nginx ingress."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and os.environ.get("AI_PORTAL_TRUST_INGRESS") == "1":
            # The ingress flag is enabled only when Uvicorn is bound to loopback
            # behind the trusted nginx ingress. Uvicorn proxy headers may already
            # have rewritten scope["client"] to the upstream Web server address.
            proto = Headers(scope=scope).get("x-forwarded-proto", "").split(",")[0].strip().lower()
            if proto in {"http", "https"}:
                scope = dict(scope)
                scope["scheme"] = proto
        await self.app(scope, receive, send)


def _row_user(row) -> User:
    return User(
        subject_id=row["subject_id"],
        username=row["username"],
        display_name=row["display_name"],
        email=row["email"],
        tenant_id=row["tenant_id"],
        status=row["status"],
        roles=json.loads(row["roles"]),
        entitlements=json.loads(row["entitlements"]),
        organizations=json.loads(row["organizations"]),
    )


def create_auth_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.identity_data_dir.mkdir(parents=True, exist_ok=True)
    conn = thread_connection(settings.identity_db)
    apply_migrations(conn, kind="identity")
    seed_identity(conn, settings)
    directory_token = settings.directory_token or ensure_text_secret(settings.directory_token_path)

    secret_path = settings.session_secret_path
    if not secret_path.exists():
        secret_path.write_text(secrets.token_hex(32), encoding="utf-8")
    session_secret = secret_path.read_text(encoding="utf-8").strip()

    clients = _build_clients(settings)
    app = FastAPI(title="AI Portal Auth", version="0.3.0", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedIngressSchemeMiddleware)

    def query_client(client_id: str) -> Client | None:
        return clients.get(client_id)

    def save_token(token: dict[str, Any], oauth_request) -> None:
        expires_at = int(time.time()) + int(token.get("expires_in") or 3600)
        subject_id = oauth_request.user.subject_id if oauth_request.user else None
        conn.execute(
            """
            INSERT INTO oauth_tokens (access_token, refresh_token, client_id, subject_id, scope, expires_at, revoked, sid)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                token["access_token"],
                token.get("refresh_token"),
                oauth_request.client.client_id,
                subject_id,
                token.get("scope"),
                expires_at,
                getattr(oauth_request, "authorization_code", None) and getattr(oauth_request.authorization_code, "sid", None),
            ),
        )
        conn.commit()

    def resolve_jwks() -> KeySet:
        return load_keyset(settings.jwks_path, overlap_seconds=settings.jwks_overlap_seconds)

    class AuthServer(PortalAuthorizationServer):
        def resolve_signing_key(self, alg):
            keyset = self.resolve_jwks()
            kid = active_kid(settings.jwks_path, overlap_seconds=settings.jwks_overlap_seconds)
            key = keyset.get_by_kid(kid) if keyset is not None else None
            if key is None:
                return super().resolve_signing_key(alg)
            return key

    server = AuthServer(query_client, save_token, resolve_jwks)

    class CodeGrant(grants.AuthorizationCodeGrant):
        TOKEN_ENDPOINT_AUTH_METHODS = ["client_secret_basic", "client_secret_post", "none"]

        def save_authorization_code(self, code, request):
            session_data = getattr(request, "session_data", {})
            item = AuthorizationCode(
                code=code,
                client_id=request.client.client_id,
                redirect_uri=request.payload.redirect_uri,
                scope=request.payload.scope,
                subject_id=request.user.subject_id,
                nonce=request.payload.data.get("nonce"),
                code_challenge=request.payload.data.get("code_challenge"),
                code_challenge_method=request.payload.data.get("code_challenge_method"),
                auth_time=int(session_data.get("auth_time") or time.time()),
                expires_at=int(time.time()) + 300,
                sid=session_data.get("sid"),
            )
            conn.execute(
                """
                INSERT INTO oauth_codes (
                  code, client_id, redirect_uri, scope, subject_id, nonce, code_challenge, code_challenge_method, auth_time, expires_at, sid
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.code,
                    item.client_id,
                    item.redirect_uri,
                    item.scope,
                    item.subject_id,
                    item.nonce,
                    item.code_challenge,
                    item.code_challenge_method,
                    item.auth_time,
                    item.expires_at,
                    item.sid,
                ),
            )
            if item.nonce:
                conn.execute(
                    "INSERT OR IGNORE INTO used_nonces (client_id, nonce) VALUES (?, ?)",
                    (item.client_id, item.nonce),
                )
            conn.commit()
            return item

        def query_authorization_code(self, code, client):
            row = conn.execute(
                "SELECT * FROM oauth_codes WHERE code = ? AND client_id = ?",
                (code, client.client_id),
            ).fetchone()
            if not row:
                return None
            item = AuthorizationCode(**{k: row[k] for k in row.keys()})
            if item.is_expired():
                return None
            return item

        def delete_authorization_code(self, authorization_code):
            conn.execute("DELETE FROM oauth_codes WHERE code = ?", (authorization_code.code,))
            conn.commit()

        def authenticate_user(self, authorization_code):
            row = conn.execute(
                "SELECT * FROM users WHERE subject_id = ?",
                (authorization_code.subject_id,),
            ).fetchone()
            if not row or row["status"] != "active":
                return None
            return _row_user(row)

    class PortalOpenIDCode(OpenIDCode):
        def exists_nonce(self, nonce, request):
            row = conn.execute(
                "SELECT 1 FROM used_nonces WHERE client_id = ? AND nonce = ?",
                (request.payload.client_id, nonce),
            ).fetchone()
            return bool(row)

        def generate_user_info(self, user, scope, claims):
            from authlib.oidc.core import UserInfo

            return UserInfo(
                sub=user.subject_id,
                name=user.display_name,
                preferred_username=user.username,
                tenant_id=user.tenant_id,
                roles=user.roles,
                entitlements=user.entitlements,
            )

        def get_client_claims(self, client):
            return {
                "iss": settings.auth_issuer,
                "aud": client.get_client_id(),
            }

    class PortalCodeChallenge(CodeChallenge):
        SUPPORTED_CODE_CHALLENGE_METHOD = ["S256"]

        def is_code_challenge_required(self, request) -> bool:
            return True

    class TokenRevocation(RevocationEndpoint):
        def query_token(self, token_string, token_type_hint):
            row = conn.execute(
                "SELECT * FROM oauth_tokens WHERE access_token = ? OR refresh_token = ?",
                (token_string, token_string),
            ).fetchone()
            if not row:
                return None
            return Token(
                access_token=row["access_token"],
                refresh_token=row["refresh_token"],
                client_id=row["client_id"],
                subject_id=row["subject_id"],
                scope=row["scope"],
                expires_at=row["expires_at"],
                revoked=bool(row["revoked"]),
            )

        def revoke_token(self, token, request):
            conn.execute("UPDATE oauth_tokens SET revoked = 1 WHERE access_token = ?", (token.access_token,))
            conn.commit()

    server.register_grant(CodeGrant, [PortalCodeChallenge(), PortalOpenIDCode(require_nonce=True)])
    server.register_endpoint(TokenRevocation)

    def load_session(request: Request) -> dict[str, Any]:
        return decode_session(request.cookies.get(AUTH_SESSION_COOKIE), session_secret)

    def save_session(response: Response, data: dict[str, Any]) -> Response:
        if not data:
            response.delete_cookie(AUTH_SESSION_COOKIE, path="/")
            return response
        response.set_cookie(
            AUTH_SESSION_COOKIE,
            encode_session(data, session_secret),
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
        return response

    def session_csrf(session_data: dict[str, Any]) -> str:
        token = session_data.get("login_csrf")
        if not token:
            token = secrets.token_urlsafe(24)
            session_data["login_csrf"] = token
        return token

    def current_user(session_data: dict[str, Any]) -> User | None:
        session_id = session_data.get("sid")
        if not session_id:
            return None
        row = conn.execute(
            """
            SELECT u.* FROM auth_sessions s
            JOIN users u ON u.subject_id = s.subject_id
            WHERE s.session_id = ? AND s.expires_at > ? AND u.status = 'active'
            """,
            (session_id, int(time.time())),
        ).fetchone()
        return _row_user(row) if row else None

    def rate_limited(bucket: str) -> bool:
        now = time.time()
        conn.execute("DELETE FROM login_attempts WHERE occurred_at < ?", (now - 60,))
        hits = conn.execute(
            "SELECT COUNT(*) AS n FROM login_attempts WHERE bucket = ? AND occurred_at >= ?",
            (bucket, now - 60),
        ).fetchone()["n"]
        if int(hits) >= 8:
            conn.commit()
            return True
        conn.execute("INSERT INTO login_attempts (bucket, occurred_at) VALUES (?, ?)", (bucket, now))
        conn.commit()
        return False

    def full_request_path(request: Request) -> str:
        query = request.url.query
        return request.url.path + (f"?{query}" if query else "")

    def login_redirect(request: Request) -> RedirectResponse:
        return RedirectResponse("/login?" + urlencode({"next": full_request_path(request)}), status_code=302)

    async def request_form(request: Request) -> FormData:
        if request.method.upper() == "POST":
            return await request.form()
        return FormData()

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "auth"}

    @app.get("/.well-known/openid-configuration")
    def discovery():
        issuer = settings.auth_issuer
        return {
            "issuer": issuer,
            "authorization_endpoint": f"{issuer}/oauth/authorize",
            "token_endpoint": f"{issuer}/oauth/token",
            "userinfo_endpoint": f"{issuer}/oauth/userinfo",
            "jwks_uri": f"{issuer}/oauth/jwks",
            "revocation_endpoint": f"{issuer}/oauth/revoke",
            "end_session_endpoint": f"{issuer}/oauth/logout",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code"],
            "code_challenge_methods_supported": ["S256"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "token_endpoint_auth_methods_supported": ["client_secret_post", "none"],
            "scopes_supported": ["openid", "profile"],
        }

    @app.get("/oauth/jwks")
    def jwks():
        return public_jwks(settings.jwks_path, overlap_seconds=settings.jwks_overlap_seconds)

    @app.get("/login", response_class=HTMLResponse)
    def login_get(request: Request):
        session_data = load_session(request)
        csrf_token = session_csrf(session_data)
        notice = None
        if request.query_params.get("registered"):
            notice = "账号已创建，请使用新账号和密码登录。"
        elif request.query_params.get("password_changed"):
            notice = "密码已修改，所有旧会话已失效，请重新登录。"
        response = HTMLResponse(_render_login(None, csrf_token, notice=notice))
        return save_session(response, session_data)

    @app.post("/login", response_class=HTMLResponse)
    async def login_post(request: Request):
        session_data = load_session(request)
        form = await request.form()
        expected = str(session_data.get("login_csrf") or "")
        posted = str(form.get("csrf_token") or "")
        if not expected or not posted or not secrets.compare_digest(posted, expected):
            csrf_token = session_csrf(session_data)
            response = HTMLResponse(_render_login("请求无效，请重试", csrf_token), status_code=400)
            return save_session(response, session_data)
        username = str(form.get("username") or "").strip()
        password = str(form.get("password") or "")
        client_host = request.client.host if request.client else "unknown"
        bucket = f"{client_host}:{username.lower()}"
        rate_row = conn.execute(
            "SELECT COUNT(*) AS n FROM login_attempts WHERE bucket = ? AND occurred_at >= ?",
            (bucket, time.time() - 60),
        ).fetchone()
        if int(rate_row["n"]) >= 8:
            response = HTMLResponse(_render_login("尝试过多，请稍后再试", expected), status_code=429)
            return save_session(response, session_data)
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if not row or row["status"] != "active" or not verify_password(password, row["password_hash"]):
            rate_limited(bucket)
            write_audit(conn, actor=None, tenant_id=None, resource="auth", action="login_failed")
            response = HTMLResponse(_render_login("用户名或密码不正确", expected))
            return save_session(response, session_data)
        rate_limited(bucket)
        sid = secrets.token_urlsafe(32)
        auth_time = int(time.time())
        conn.execute(
            "INSERT INTO auth_sessions (session_id, subject_id, auth_time, expires_at) VALUES (?, ?, ?, ?)",
            (sid, row["subject_id"], auth_time, auth_time + 8 * 3600),
        )
        conn.commit()
        write_audit(
            conn,
            actor=row["subject_id"],
            tenant_id=row["tenant_id"],
            resource="auth",
            action="login",
        )
        session_data["sid"] = sid
        session_data["auth_time"] = auth_time
        session_data["login_csrf"] = secrets.token_urlsafe(24)
        nxt = request.query_params.get("next") or "/"
        if not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
            nxt = "/"
        response = RedirectResponse(nxt, status_code=302)
        return save_session(response, session_data)

    def _posted_csrf_ok(session_data: dict[str, Any], form: FormData) -> bool:
        expected = str(session_data.get("login_csrf") or "")
        posted = str(form.get("csrf_token") or "")
        return bool(expected and posted and secrets.compare_digest(posted, expected))

    def _invite_token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def _invite_state(row) -> str:
        if row["used_at"]:
            return "used"
        if row["revoked_at"]:
            return "revoked"
        if int(row["expires_at"]) <= int(time.time()):
            return "expired"
        return "pending"

    def _invite_view(row) -> dict[str, Any]:
        data = dict(row)
        try:
            data["roles"] = ", ".join(str(item) for item in json.loads(data.get("roles") or "[]"))
        except (TypeError, ValueError):
            data["roles"] = ""
        data["state"] = _invite_state(row)
        data["expires_at"] = datetime.fromtimestamp(int(row["expires_at"]), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        data["created_at"] = str(row["created_at"] or "").replace("T", " ")[:19]
        return data

    def _list_invites() -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM account_invitations ORDER BY created_at DESC LIMIT 200"
        ).fetchall()
        return [_invite_view(row) for row in rows]

    def _invite_by_token(token: str):
        if not token or len(token) > 256:
            return None
        return conn.execute(
            "SELECT * FROM account_invitations WHERE token_hash = ?",
            (_invite_token_hash(token),),
        ).fetchone()

    def _admin_context(request: Request):
        session_data = load_session(request)
        user = current_user(session_data)
        if user is None:
            return session_data, None, RedirectResponse(
                "/login?" + urlencode({"next": "/admin/invites"}), status_code=302
            )
        if "platform_admin" not in user.roles:
            return session_data, user, HTMLResponse(
                render_message("无权限", "仅平台管理员可以管理账号邀请。", links=[("/login", "返回登录")]),
                status_code=403,
            )
        return session_data, user, None

    def _render_admin_invites(session_data: dict[str, Any], user: User, *, status: int = 200, **kwargs) -> Response:
        csrf_token = session_csrf(session_data)
        html = render_admin_invites(csrf_token, user.display_name, _list_invites(), **kwargs)
        return save_session(HTMLResponse(html, status_code=status), session_data)

    @app.get("/account/password", response_class=HTMLResponse)
    def account_password_get(request: Request):
        session_data = load_session(request)
        user = current_user(session_data)
        if user is None:
            return RedirectResponse(
                "/login?" + urlencode({"next": "/account/password"}), status_code=302
            )
        csrf_token = session_csrf(session_data)
        response = HTMLResponse(render_change_password(csrf_token, user.display_name))
        return save_session(response, session_data)

    @app.post("/account/password", response_class=HTMLResponse)
    async def account_password_post(request: Request):
        session_data = load_session(request)
        user = current_user(session_data)
        if user is None:
            return RedirectResponse(
                "/login?" + urlencode({"next": "/account/password"}), status_code=302
            )
        form = await request.form()
        csrf_token = session_csrf(session_data)
        if not _posted_csrf_ok(session_data, form):
            response = HTMLResponse(
                render_change_password(csrf_token, user.display_name, error="请求无效，请重试"),
                status_code=400,
            )
            return save_session(response, session_data)
        if rate_limited(f"pwchange:{user.subject_id}"):
            response = HTMLResponse(
                render_change_password(csrf_token, user.display_name, error="尝试过多，请稍后再试"),
                status_code=429,
            )
            return save_session(response, session_data)
        current_password = str(form.get("current_password") or "")
        new_password = str(form.get("new_password") or "")
        confirm_password = str(form.get("confirm_password") or "")
        row = conn.execute(
            "SELECT password_hash FROM users WHERE subject_id = ? AND status = 'active'",
            (user.subject_id,),
        ).fetchone()
        error: str | None = None
        if not row or not verify_password(current_password, row["password_hash"]):
            error = "当前密码不正确"
        elif new_password != confirm_password:
            error = "两次输入的新密码不一致"
        elif new_password == current_password:
            error = "新密码不能与当前密码相同"
        elif len(new_password) > 128:
            error = "新密码过长"
        else:
            try:
                validate_password(new_password)
            except PasswordPolicyError as exc:
                error = str(exc)
        if error:
            response = HTMLResponse(
                render_change_password(csrf_token, user.display_name, error=error),
                status_code=400,
            )
            return save_session(response, session_data)
        new_hash = hash_password(new_password)
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE subject_id = ?",
            (new_hash, user.subject_id),
        )
        conn.execute("DELETE FROM auth_sessions WHERE subject_id = ?", (user.subject_id,))
        conn.execute("DELETE FROM oauth_codes WHERE subject_id = ?", (user.subject_id,))
        conn.execute("UPDATE oauth_tokens SET revoked = 1 WHERE subject_id = ?", (user.subject_id,))
        write_audit(
            conn,
            actor=user.subject_id,
            tenant_id=user.tenant_id,
            resource="auth",
            action="password_changed",
            commit=False,
        )
        conn.commit()
        response = RedirectResponse("/login?password_changed=1", status_code=302)
        return save_session(response, {})

    def _register_invalid(status: int = 404, message: str = "该邀请不存在、已过期或已使用。"):
        return HTMLResponse(
            render_message("邀请无效", message, links=[("/login", "返回登录")]),
            status_code=status,
        )

    @app.get("/register", response_class=HTMLResponse)
    def register_get(request: Request):
        session_data = load_session(request)
        row = _invite_by_token(request.query_params.get("invite") or "")
        if row is None or _invite_state(row) != "pending":
            return _register_invalid()
        csrf_token = session_csrf(session_data)
        response = HTMLResponse(render_register(dict(row), csrf_token))
        return save_session(response, session_data)

    @app.post("/register", response_class=HTMLResponse)
    async def register_post(request: Request):
        session_data = load_session(request)
        form = await request.form()
        csrf_token = session_csrf(session_data)
        row = _invite_by_token(request.query_params.get("invite") or "")
        if row is None or _invite_state(row) != "pending":
            return _register_invalid()
        if not _posted_csrf_ok(session_data, form):
            response = HTMLResponse(render_register(dict(row), csrf_token, error="请求无效，请重试"), status_code=400)
            return save_session(response, session_data)
        password = str(form.get("password") or "")
        confirm_password = str(form.get("confirm_password") or "")
        error: str | None = None
        if password != confirm_password:
            error = "两次输入的密码不一致"
        elif len(password) > 128:
            error = "密码过长"
        else:
            try:
                validate_password(password)
            except PasswordPolicyError as exc:
                error = str(exc)
        if error:
            response = HTMLResponse(render_register(dict(row), csrf_token, error=error), status_code=400)
            return save_session(response, session_data)
        password_hash = hash_password(password)
        subject_id = f"user-invite-{row['invite_id']}"
        used_at = datetime.now(timezone.utc).isoformat()
        try:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute(
                "SELECT * FROM account_invitations WHERE invite_id = ?", (row["invite_id"],)
            ).fetchone()
            if current is None or _invite_state(current) != "pending":
                conn.rollback()
                return _register_invalid()
            if conn.execute("SELECT 1 FROM users WHERE username = ?", (current["username"],)).fetchone():
                conn.rollback()
                response = HTMLResponse(
                    render_register(dict(current), csrf_token, error="该用户名已存在，请联系管理员重新创建邀请。"),
                    status_code=409,
                )
                return save_session(response, session_data)
            conn.execute(
                "INSERT INTO users (subject_id, username, password_hash, display_name, email, tenant_id, status, roles, entitlements, organizations) "
                "VALUES (?, ?, ?, ?, NULL, ?, 'active', ?, ?, ?)",
                (
                    subject_id,
                    current["username"],
                    password_hash,
                    current["display_name"],
                    current["tenant_id"],
                    current["roles"],
                    current["entitlements"],
                    current["organizations"],
                ),
            )
            updated = conn.execute(
                "UPDATE account_invitations SET used_at = ?, used_subject_id = ? "
                "WHERE invite_id = ? AND used_at IS NULL AND revoked_at IS NULL",
                (used_at, subject_id, current["invite_id"]),
            )
            if updated.rowcount != 1:
                conn.rollback()
                return _register_invalid()
            write_audit(
                conn,
                actor=subject_id,
                tenant_id=current["tenant_id"],
                resource="account_invitation",
                action="invitation.registered",
                detail=json.dumps({"inviteId": current["invite_id"], "username": current["username"]}),
                commit=False,
            )
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            response = HTMLResponse(
                render_register(dict(row), csrf_token, error="账号创建冲突，请联系管理员重新创建邀请。"),
                status_code=409,
            )
            return save_session(response, session_data)
        return RedirectResponse("/login?registered=1", status_code=302)

    def _validate_invite_form(form: FormData) -> tuple[dict[str, Any] | None, str | None]:
        username = str(form.get("username") or "").strip().lower()
        display_name = str(form.get("display_name") or "").strip()
        tenant_id = str(form.get("tenant_id") or "").strip()
        role = str(form.get("role") or "learner").strip()
        organization_id = str(form.get("organization_id") or "").strip()
        organization_name = str(form.get("organization_name") or "").strip()
        entitlements_raw = str(form.get("entitlements") or "").strip()
        expiry_raw = str(form.get("expiry_days") or "7").strip()
        if not re.fullmatch(USERNAME_PATTERN, username):
            return None, "用户名必须为 3-32 位小写字母、数字、点、下划线或连字符"
        if not display_name or len(display_name) > 80 or any(ord(c) < 32 for c in display_name):
            return None, "显示名称必须为 1-80 个字符"
        if not re.fullmatch(TENANT_PATTERN, tenant_id):
            return None, "租户 ID 格式无效"
        if role not in ACCOUNT_ROLES:
            return None, "角色无效"
        if not re.fullmatch(TENANT_PATTERN, organization_id):
            return None, "组织 ID 格式无效"
        if not organization_name or len(organization_name) > 80 or any(ord(c) < 32 for c in organization_name):
            return None, "组织名称必须为 1-80 个字符"
        entitlements: list[str] = []
        if entitlements_raw:
            for part in entitlements_raw.split(","):
                item = part.strip()
                if not item:
                    continue
                if not re.fullmatch(ENTITLEMENT_PATTERN, item):
                    return None, "权益标识格式无效"
                if item not in entitlements:
                    entitlements.append(item)
            if len(entitlements) > 20:
                return None, "权益数量不能超过 20 项"
        try:
            expiry_days = int(expiry_raw)
        except ValueError:
            return None, "有效期无效"
        if expiry_days not in INVITE_EXPIRY_DAYS:
            return None, "有效期无效"
        return {
            "username": username,
            "display_name": display_name,
            "tenant_id": tenant_id,
            "role": role,
            "organization_id": organization_id,
            "organization_name": organization_name,
            "entitlements": entitlements,
            "expiry_days": expiry_days,
        }, None

    @app.get("/admin/invites", response_class=HTMLResponse)
    def admin_invites_get(request: Request):
        session_data, user, early = _admin_context(request)
        if early is not None:
            return early
        ok = "邀请已撤销。" if request.query_params.get("revoked") else None
        return _render_admin_invites(session_data, user, ok=ok)

    @app.post("/admin/invites", response_class=HTMLResponse)
    async def admin_invites_create(request: Request):
        session_data, user, early = _admin_context(request)
        if early is not None:
            return early
        form = await request.form()
        if not _posted_csrf_ok(session_data, form):
            return _render_admin_invites(session_data, user, status=400, error="请求无效，请重试")
        data, error = _validate_invite_form(form)
        if error or data is None:
            return _render_admin_invites(session_data, user, status=400, error=error or "表单无效")
        now = time.time()
        if conn.execute("SELECT 1 FROM users WHERE username = ?", (data["username"],)).fetchone():
            return _render_admin_invites(session_data, user, status=409, error="用户名已存在")
        pending = conn.execute(
            "SELECT 1 FROM account_invitations WHERE username = ? AND used_at IS NULL AND revoked_at IS NULL AND expires_at > ?",
            (data["username"], int(now)),
        ).fetchone()
        if pending:
            return _render_admin_invites(session_data, user, status=409, error="该用户名已有待使用邀请")
        token = secrets.token_urlsafe(32)
        invite_id = uuid.uuid4().hex
        roles_json = json.dumps([data["role"]], ensure_ascii=False)
        entitlements_json = json.dumps(data["entitlements"], ensure_ascii=False)
        organizations_json = json.dumps(
            [{"organization_id": data["organization_id"], "name": data["organization_name"]}],
            ensure_ascii=False,
        )
        created_at = datetime.now(timezone.utc).isoformat()
        expires_at = int(now) + data["expiry_days"] * 86400
        try:
            conn.execute(
                "INSERT INTO account_invitations (invite_id, token_hash, username, display_name, tenant_id, roles, entitlements, organizations, created_by, created_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    invite_id,
                    _invite_token_hash(token),
                    data["username"],
                    data["display_name"],
                    data["tenant_id"],
                    roles_json,
                    entitlements_json,
                    organizations_json,
                    user.subject_id,
                    created_at,
                    expires_at,
                ),
            )
            write_audit(
                conn,
                actor=user.subject_id,
                tenant_id=user.tenant_id,
                resource="account_invitation",
                action="invitation.created",
                detail=json.dumps(
                    {"inviteId": invite_id, "username": data["username"], "role": data["role"], "tenantId": data["tenant_id"]},
                    ensure_ascii=False,
                ),
                commit=False,
            )
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            return _render_admin_invites(session_data, user, status=409, error="邀请创建冲突，请重试")
        link = f"{settings.auth_issuer.rstrip('/')}/register?invite={token}"
        return _render_admin_invites(
            session_data,
            user,
            created_link=link,
            created_username=data["username"],
        )

    @app.post("/admin/invites/{invite_id}/revoke", response_class=HTMLResponse)
    async def admin_invites_revoke(request: Request, invite_id: str):
        session_data, user, early = _admin_context(request)
        if early is not None:
            return early
        form = await request.form()
        if not _posted_csrf_ok(session_data, form):
            return _render_admin_invites(session_data, user, status=400, error="请求无效，请重试")
        revoked_at = datetime.now(timezone.utc).isoformat()
        updated = conn.execute(
            "UPDATE account_invitations SET revoked_at = ? WHERE invite_id = ? AND used_at IS NULL AND revoked_at IS NULL",
            (revoked_at, invite_id),
        )
        if updated.rowcount:
            write_audit(
                conn,
                actor=user.subject_id,
                tenant_id=user.tenant_id,
                resource="account_invitation",
                action="invitation.revoked",
                detail=json.dumps({"inviteId": invite_id}),
                commit=False,
            )
            conn.commit()
        return RedirectResponse("/admin/invites?revoked=1", status_code=302)

    @app.api_route("/oauth/authorize", methods=["GET", "POST"])
    async def authorize(request: Request):
        session_data = load_session(request)
        form = await request_form(request)
        adapter = StarletteOAuth2Request(request, form=form, session_data=session_data)
        user = current_user(session_data)
        if user is None:
            return login_redirect(request)
        grant_session = AuthzSession(user, session_data.get("auth_time"))
        try:
            grant = server.get_consent_grant(request=adapter, session=grant_session)
        except OAuth2Error as error:
            return server.handle_error_response(adapter, error)
        if "login" in getattr(grant, "interactions", []):
            return login_redirect(request)
        return server.create_authorization_response(adapter, grant_user=user, grant=grant)

    @app.post("/oauth/token")
    async def issue_token(request: Request):
        form = await request.form()
        session_data = load_session(request)
        adapter = StarletteOAuth2Request(request, form=form, session_data=session_data)
        return server.create_token_response(adapter)

    @app.post("/oauth/revoke")
    async def revoke(request: Request):
        form = await request.form()
        session_data = load_session(request)
        adapter = StarletteOAuth2Request(request, form=form, session_data=session_data)
        return server.create_endpoint_response("revocation", adapter)

    @app.get("/oauth/userinfo")
    def userinfo(request: Request):
        header = request.headers.get("Authorization") or ""
        if not header.startswith("Bearer "):
            return JSONResponse({"error": "invalid_token"}, status_code=401)
        access_token = header[7:]
        row = conn.execute("SELECT * FROM oauth_tokens WHERE access_token = ?", (access_token,)).fetchone()
        if not row or row["revoked"] or row["expires_at"] < int(time.time()):
            return JSONResponse({"error": "invalid_token"}, status_code=401)
        user_row = conn.execute("SELECT * FROM users WHERE subject_id = ?", (row["subject_id"],)).fetchone()
        if not user_row or user_row["status"] != "active":
            return JSONResponse({"error": "invalid_token"}, status_code=401)
        user = _row_user(user_row)
        sid = row["sid"] if "sid" in row.keys() else None
        if sid:
            active = conn.execute(
                "SELECT 1 FROM auth_sessions WHERE session_id = ? AND subject_id = ? AND expires_at > ?",
                (sid, user.subject_id, int(time.time())),
            ).fetchone()
            if not active:
                return JSONResponse({"error": "invalid_token"}, status_code=401)
        return {
            "sid": sid,
            "sub": user.subject_id,
            "name": user.display_name,
            "preferred_username": user.username,
            "tenant_id": user.tenant_id,
            "roles": user.roles,
            "entitlements": user.entitlements,
            "organizations": user.organizations,
        }

    def directory_authorized(request: Request) -> bool:
        header = request.headers.get("Authorization") or ""
        if not header.startswith("Bearer "):
            return False
        return secrets.compare_digest(header[7:], directory_token)

    @app.get("/internal/directory/health")
    def directory_health(request: Request):
        if not directory_authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return {"status": "ok"}

    @app.get("/internal/directory/users/{subject_id}")
    def directory_user(subject_id: str, request: Request):
        if not directory_authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        row = conn.execute("SELECT * FROM users WHERE subject_id = ?", (subject_id,)).fetchone()
        if not row:
            return JSONResponse({"error": "not_found"}, status_code=404)
        return {
            "issuer": settings.auth_issuer,
            "sub": row["subject_id"],
            "subjectId": row["subject_id"],
            "username": row["username"],
            "displayName": row["display_name"],
            "tenantId": row["tenant_id"],
            "status": row["status"],
            "roles": json.loads(row["roles"]),
            "entitlements": json.loads(row["entitlements"]),
            "organizations": json.loads(row["organizations"]),
            "membershipVersion": row["status"],
            "activeSids": [
                item["session_id"]
                for item in conn.execute(
                    "SELECT session_id FROM auth_sessions WHERE subject_id = ? AND expires_at > ?",
                    (subject_id, int(time.time())),
                ).fetchall()
            ],
            "authSessionActive": bool(
                conn.execute(
                    "SELECT 1 FROM auth_sessions WHERE subject_id = ? AND expires_at > ?",
                    (subject_id, int(time.time())),
                ).fetchone()
            ),
            "checkedAt": int(time.time()),
        }

    keys_admin_token = ensure_text_secret(settings.identity_data_dir / "jwks-admin.token")

    @app.post("/internal/keys/rotate")
    def rotate_keys(request: Request):
        header = request.headers.get("Authorization") or ""
        if not header.startswith("Bearer ") or not secrets.compare_digest(header[7:], keys_admin_token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        data = rotate_jwks(settings.jwks_path, overlap_seconds=settings.jwks_overlap_seconds)
        return {"activeKid": data.get("active_kid"), "kids": [item.get("kid") for item in data.get("keys") or []]}

    @app.api_route("/oauth/logout", methods=["GET", "POST"])
    async def logout(request: Request):
        session_data = load_session(request)
        form = await request_form(request)
        sid = session_data.get("sid")
        scope = request.query_params.get("scope") or str(form.get("scope") or "session")
        if sid:
            row = conn.execute("SELECT subject_id FROM auth_sessions WHERE session_id = ?", (sid,)).fetchone()
            if scope == "account" and row:
                conn.execute("DELETE FROM auth_sessions WHERE subject_id = ?", (row["subject_id"],))
                conn.execute("UPDATE oauth_tokens SET revoked = 1 WHERE subject_id = ?", (row["subject_id"],))
            else:
                conn.execute("DELETE FROM auth_sessions WHERE session_id = ?", (sid,))
                conn.execute("UPDATE oauth_tokens SET revoked = 1 WHERE sid = ?", (sid,))
            conn.commit()
        redirect_uri = request.query_params.get("post_logout_redirect_uri") or str(form.get("post_logout_redirect_uri") or "")
        client_id = request.query_params.get("client_id") or str(form.get("client_id") or "")
        client = clients.get(client_id or "")
        if redirect_uri and client and redirect_uri in client.post_logout_redirect_uris:
            response: Response = RedirectResponse(redirect_uri, status_code=302)
        else:
            response = JSONResponse({"status": "signed_out"})
        return save_session(response, {})

    app.state.oauth_server = server
    app.state.settings = settings
    app.state.db = conn
    app.state.directory_token = directory_token
    app.extensions = {
        "oauth_server": server,
        "settings": settings,
        "db": conn,
        "directory_token": directory_token,
    }
    return app


def _frontend_callbacks(settings: Settings) -> tuple[list[str], list[str]]:
    redirects = [f"{origin}/auth/callback" for origin in settings.frontend_origins]
    logouts = [f"{origin}/" for origin in settings.frontend_origins]
    logouts.extend(f"{origin}/workspace" for origin in settings.frontend_origins)
    logouts.extend(f"{origin}/admin" for origin in settings.frontend_origins)
    return redirects, logouts


def _build_clients(settings: Settings) -> dict[str, Client]:
    portal = settings.portal_public_base
    frontend_redirects, frontend_logouts = _frontend_callbacks(settings)
    common_logout = [f"{portal}/", f"{portal}/workspace", f"{portal}/admin", *frontend_logouts]
    specs = [("portal-bff", [f"{portal}/auth/callback", *frontend_redirects], common_logout)]
    if settings.local_rp_enabled:
        specs.extend(
            [
                ("rp-alpha", [f"{portal}/rp/alpha/callback"], [f"{portal}/rp/alpha"]),
                ("rp-beta", [f"{portal}/rp/beta/callback"], [f"{portal}/rp/beta"]),
                ("aicourse-local", [f"{portal}/rp/aicourse/callback"], [f"{portal}/rp/aicourse"]),
                ("deeptutor-local", [f"{portal}/rp/deeptutor/callback"], [f"{portal}/rp/deeptutor"]),
            ]
        )
    if settings.independent_rp_enabled:
        course_base = settings.course_rp_base
        tutor_base = settings.tutor_rp_base
        specs.extend(
            [
                ("course-portal-test", [f"{course_base}/callback"], [f"{course_base}/"]),
                ("tutor-portal-test", [f"{tutor_base}/callback"], [f"{tutor_base}/"]),
            ]
        )
    clients = {}
    for client_id, redirects, logouts in specs:
        clients[client_id] = Client(
            client_id=client_id,
            client_secret=load_client_secret(settings, client_id),
            redirect_uris=redirects,
            scope="openid profile",
            grant_types=["authorization_code"],
            response_types=["code"],
            token_endpoint_auth_method="client_secret_post",
            post_logout_redirect_uris=logouts,
        )
    return clients


def main() -> None:
    import uvicorn

    from .dns_alias import install_dns_alias
    from .log_redact import install_access_log_redaction

    install_dns_alias()
    install_access_log_redaction()
    settings = load_settings()
    app = create_auth_app(settings)
    uvicorn.run(app, host=settings.auth_host, port=settings.auth_port, log_level="info")


if __name__ == "__main__":
    main()
