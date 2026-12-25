from __future__ import annotations

import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any

from authlib.integrations.flask_oauth2 import AuthorizationServer
from authlib.oauth2.rfc6749 import AuthorizationCodeMixin, ClientMixin, TokenMixin, grants
from authlib.oauth2.rfc6749.models import AuthorizationSessionMixin
from authlib.oauth2.rfc7009 import RevocationEndpoint
from authlib.oauth2.rfc7636 import CodeChallenge
from authlib.oidc.core.grants import OpenIDCode
from flask import Flask, redirect, render_template_string, request, session, url_for
from joserfc.jwk import KeySet

from .audit import write_audit
from .clients import load_client_secret
from .config import Settings, load_settings
from .crypto import ensure_text_secret
from .db import apply_migrations, connect
from .keys import active_kid, load_keyset, public_jwks, rotate_jwks
from .passwords import verify_password
from .seed import seed_identity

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
  </style>
</head>
<body>
  <main>
    <h1>知习行统一身份</h1>
    <p>这是独立认证入口。产品不会在此收集第二套密码。</p>
    {% if error %}<p class="err">{{ error }}</p>{% endif %}
    <form method="post">
      <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
      <label for="username">用户名</label>
      <input id="username" name="username" autocomplete="username" required>
      <label for="password">密码</label>
      <input id="password" name="password" type="password" autocomplete="current-password" required>
      <button type="submit">登录</button>
    </form>
  </main>
</body>
</html>
"""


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


def create_auth_app(settings: Settings | None = None) -> Flask:
    settings = settings or load_settings()
    settings.identity_data_dir.mkdir(parents=True, exist_ok=True)
    conn = connect(settings.identity_db)
    apply_migrations(conn, kind="identity")
    seed_identity(conn, settings)
    directory_token = settings.directory_token or ensure_text_secret(settings.directory_token_path)
    login_hits: dict[str, list[float]] = {}

    secret_path = settings.session_secret_path
    if not secret_path.exists():
        secret_path.write_text(secrets.token_hex(32), encoding="utf-8")
    app = Flask("ai_portal_auth")
    app.config["SECRET_KEY"] = secret_path.read_text(encoding="utf-8").strip()
    app.config["SESSION_COOKIE_NAME"] = "auth_session"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = settings.cookie_secure

    clients = _build_clients(settings)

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

    class PortalAuthorizationServer(AuthorizationServer):
        def resolve_signing_key(self, alg):
            keyset = self.resolve_jwks()
            kid = active_kid(settings.jwks_path, overlap_seconds=settings.jwks_overlap_seconds)
            key = keyset.get_by_kid(kid) if keyset is not None else None
            if key is None:
                return super().resolve_signing_key(alg)
            return key

    server = PortalAuthorizationServer(app, query_client, save_token, resolve_jwks)

    class CodeGrant(grants.AuthorizationCodeGrant):
        TOKEN_ENDPOINT_AUTH_METHODS = ["client_secret_basic", "client_secret_post", "none"]

        def save_authorization_code(self, code, request):
            item = AuthorizationCode(
                code=code,
                client_id=request.client.client_id,
                redirect_uri=request.payload.redirect_uri,
                scope=request.payload.scope,
                subject_id=request.user.subject_id,
                nonce=request.payload.data.get("nonce"),
                code_challenge=request.payload.data.get("code_challenge"),
                code_challenge_method=request.payload.data.get("code_challenge_method"),
                auth_time=int(session.get("auth_time") or time.time()),
                expires_at=int(time.time()) + 300,
                sid=session.get("sid"),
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

    def current_user() -> User | None:
        session_id = session.get("sid")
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

    def _login_csrf() -> str:
        token = session.get("login_csrf")
        if not token:
            token = secrets.token_urlsafe(24)
            session["login_csrf"] = token
        return token

    def _rate_limited(bucket: str) -> bool:
        now = time.time()
        hits = [item for item in login_hits.get(bucket, []) if now - item < 60]
        login_hits[bucket] = hits
        return len(hits) >= 8

    @app.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        csrf_token = _login_csrf()
        if request.method == "POST":
            posted = request.form.get("csrf_token") or ""
            if not posted or not secrets.compare_digest(posted, csrf_token):
                return render_template_string(LOGIN_PAGE, error="请求无效，请重试", csrf_token=_login_csrf()), 400
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            bucket = f"{request.remote_addr}:{username.lower()}"
            if _rate_limited(bucket):
                return render_template_string(LOGIN_PAGE, error="尝试过多，请稍后再试", csrf_token=csrf_token), 429
            login_hits.setdefault(bucket, []).append(time.time())
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            if not row or row["status"] != "active" or not verify_password(password, row["password_hash"]):
                write_audit(conn, actor=None, tenant_id=None, resource="auth", action="login_failed")
                error = "用户名或密码不正确"
            else:
                sid = secrets.token_urlsafe(32)
                auth_time = int(time.time())
                conn.execute(
                    "INSERT INTO auth_sessions (session_id, subject_id, auth_time, expires_at) VALUES (?, ?, ?, ?)",
                    (sid, row["subject_id"], auth_time, auth_time + 8 * 3600),
                )
                conn.commit()
                session["sid"] = sid
                session["auth_time"] = auth_time
                write_audit(
                    conn,
                    actor=row["subject_id"],
                    tenant_id=row["tenant_id"],
                    resource="auth",
                    action="login",
                )
                nxt = request.args.get("next") or "/"
                if not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
                    nxt = "/"
                session["login_csrf"] = secrets.token_urlsafe(24)
                return redirect(nxt)
        return render_template_string(LOGIN_PAGE, error=error, csrf_token=csrf_token)

    @app.route("/oauth/authorize", methods=["GET", "POST"])
    def authorize():
        user = current_user()
        if user is None:
            return redirect(url_for("login", next=request.full_path))
        grant_session = AuthzSession(user, session.get("auth_time"))
        try:
            grant = server.get_consent_grant(session=grant_session)
        except Exception as error:
            from authlib.oauth2 import OAuth2Error

            if isinstance(error, OAuth2Error):
                return server.handle_error_response(request, error)
            raise
        if "login" in getattr(grant, "interactions", []):
            return redirect(url_for("login", next=request.full_path))
        return server.create_authorization_response(grant=grant, grant_user=user)

    @app.post("/oauth/token")
    def issue_token():
        return server.create_token_response()

    @app.post("/oauth/revoke")
    def revoke():
        return server.create_endpoint_response("revocation")

    @app.get("/oauth/userinfo")
    def userinfo():
        header = request.headers.get("Authorization") or ""
        if not header.startswith("Bearer "):
            return {"error": "invalid_token"}, 401
        access_token = header[7:]
        row = conn.execute("SELECT * FROM oauth_tokens WHERE access_token = ?", (access_token,)).fetchone()
        if not row or row["revoked"] or row["expires_at"] < int(time.time()):
            return {"error": "invalid_token"}, 401
        user_row = conn.execute("SELECT * FROM users WHERE subject_id = ?", (row["subject_id"],)).fetchone()
        if not user_row or user_row["status"] != "active":
            return {"error": "invalid_token"}, 401
        user = _row_user(user_row)
        sid = row["sid"] if "sid" in row.keys() else None
        if sid:
            active = conn.execute(
                "SELECT 1 FROM auth_sessions WHERE session_id = ? AND subject_id = ? AND expires_at > ?",
                (sid, user.subject_id, int(time.time())),
            ).fetchone()
            if not active:
                return {"error": "invalid_token"}, 401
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

    def _directory_auth() -> bool:
        header = request.headers.get("Authorization") or ""
        if not header.startswith("Bearer "):
            return False
        return secrets.compare_digest(header[7:], directory_token)

    @app.get("/internal/directory/health")
    def directory_health():
        if not _directory_auth():
            return {"error": "unauthorized"}, 401
        return {"status": "ok"}

    @app.get("/internal/directory/users/<subject_id>")
    def directory_user(subject_id: str):
        if not _directory_auth():
            return {"error": "unauthorized"}, 401
        row = conn.execute("SELECT * FROM users WHERE subject_id = ?", (subject_id,)).fetchone()
        if not row:
            return {"error": "not_found"}, 404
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
    def rotate_keys():
        header = request.headers.get("Authorization") or ""
        if not header.startswith("Bearer ") or not secrets.compare_digest(header[7:], keys_admin_token):
            return {"error": "unauthorized"}, 401
        data = rotate_jwks(settings.jwks_path, overlap_seconds=settings.jwks_overlap_seconds)
        return {"activeKid": data.get("active_kid"), "kids": [item.get("kid") for item in data.get("keys") or []]}

    @app.route("/oauth/logout", methods=["GET", "POST"])
    def logout():
        sid = session.get("sid")
        scope = request.values.get("scope") or "session"
        if sid:
            row = conn.execute("SELECT subject_id FROM auth_sessions WHERE session_id = ?", (sid,)).fetchone()
            if scope == "account" and row:
                conn.execute("DELETE FROM auth_sessions WHERE subject_id = ?", (row["subject_id"],))
                conn.execute("UPDATE oauth_tokens SET revoked = 1 WHERE subject_id = ?", (row["subject_id"],))
            else:
                conn.execute("DELETE FROM auth_sessions WHERE session_id = ?", (sid,))
                conn.execute("UPDATE oauth_tokens SET revoked = 1 WHERE sid = ?", (sid,))
            conn.commit()
        session.clear()
        redirect_uri = request.values.get("post_logout_redirect_uri")
        client_id = request.values.get("client_id")
        client = clients.get(client_id or "")
        if redirect_uri and client and redirect_uri in client.post_logout_redirect_uris:
            return redirect(redirect_uri)
        return {"status": "signed_out"}

    app.extensions["oauth_server"] = server
    app.extensions["settings"] = settings
    app.extensions["db"] = conn
    app.extensions["directory_token"] = directory_token

    class TrustedIngressScheme:
        def __init__(self, wsgi_app):
            self.wsgi_app = wsgi_app

        def __call__(self, environ, start_response):
            remote = environ.get("REMOTE_ADDR")
            if os.environ.get("AI_PORTAL_TRUST_INGRESS") == "1" and remote in {"127.0.0.1", "::1"}:
                proto = (environ.get("HTTP_X_FORWARDED_PROTO") or "").split(",")[0].strip().lower()
                if proto in {"http", "https"}:
                    environ["wsgi.url_scheme"] = proto
            return self.wsgi_app(environ, start_response)

    app.wsgi_app = TrustedIngressScheme(app.wsgi_app)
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
    from werkzeug.serving import WSGIRequestHandler

    from .dns_alias import install_dns_alias
    from .log_redact import install_access_log_redaction

    class RedactingRequestHandler(WSGIRequestHandler):
        def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
            path = self.path.split("?", 1)[0]
            self.log_message('"%s %s %s" %s %s', self.command, path, self.request_version, str(code), str(size))

    install_dns_alias()
    install_access_log_redaction()
    settings = load_settings()
    app = create_auth_app(settings)
    app.run(host=settings.auth_host, port=settings.auth_port, debug=False, request_handler=RedactingRequestHandler)


if __name__ == "__main__":
    main()
