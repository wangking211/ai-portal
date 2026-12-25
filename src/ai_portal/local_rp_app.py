"""Independent-origin test RP. Not a production AICourse or DeepTutor process."""

from __future__ import annotations

import html
import os
import secrets
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .clients import load_client_secret
from .config import load_settings
from .oidc_rp import authorize_url, exchange_code, fetch_userinfo, new_state, pkce_pair, verify_id_token

RP_SPECS = {
    "course": {
        "client_id": "course-portal-test",
        "cookie": "course_rp_session",
        "txn": "course_rp_txn",
        "title": "本地课程测试 RP",
        "port": 8201,
        "host": "course.portal.test",
    },
    "tutor": {
        "client_id": "tutor-portal-test",
        "cookie": "tutor_rp_session",
        "txn": "tutor_rp_txn",
        "title": "本地学习测试 RP",
        "port": 8202,
        "host": "tutor.portal.test",
    },
}
def _state_ttl() -> int:
    return int(os.environ.get("AI_PORTAL_RP_STATE_TTL", "300"))


def create_local_rp_app(kind: str) -> FastAPI:
    if kind not in RP_SPECS:
        raise ValueError("unknown local rp")
    spec = RP_SPECS[kind]
    settings = load_settings()
    if not settings.is_dev_like or not settings.independent_rp_enabled:
        raise RuntimeError("independent test RP is only allowed in development/test")
    client_id = spec["client_id"]
    client_secret = load_client_secret(settings, client_id)
    default_base = settings.course_rp_base if kind == "course" else settings.tutor_rp_base
    public_base = os.environ.get("AI_PORTAL_RP_PUBLIC_BASE", default_base)
    pending: dict[str, dict[str, Any]] = {}
    sessions: dict[str, dict[str, Any]] = {}
    app = FastAPI(title=spec["title"])

    def _session(request: Request) -> dict[str, Any] | None:
        session = sessions.get(request.cookies.get(spec["cookie"]) or "")
        if not session:
            return None
        if session.get("host") != spec["host"] or session.get("clientId") != client_id:
            return None
        try:
            info = fetch_userinfo(settings.auth_issuer, session["access_token"])
        except Exception:
            sessions.pop(request.cookies.get(spec["cookie"]) or "", None)
            return None
        if info.get("sub") != session.get("sub"):
            sessions.pop(request.cookies.get(spec["cookie"]) or "", None)
            return None
        return session

    @app.get("/health")
    def health():
        return {"status": "ok", "rp": kind, "clientId": client_id}

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        session = _session(request)
        if not session:
            body = "<p>未登录</p><p><a href='/login'>登录</a></p>"
        else:
            body = (
                f"<p>已登录</p><p>sub={html.escape(str(session['sub']))}</p>"
                f"<p>issuer={html.escape(str(session['issuer']))}</p>"
                f"<p>tenant={html.escape(str(session.get('tenantId') or ''))}</p>"
                "<p>退出本 RP 只结束本站会话，不会退出其他产品。</p>"
                "<form method='post' action='/logout'><button>退出本 RP</button></form>"
                f"<p><a href='{html.escape(settings.auth_issuer)}/oauth/logout?client_id={html.escape(client_id)}&amp;scope=account&amp;post_logout_redirect_uri={html.escape(public_base)}/'>全局退出</a></p>"
            )
        return HTMLResponse(
            "<!doctype html><html lang='zh-CN'><body>"
            f"<h1>{html.escape(spec['title'])}</h1>"
            f"<p>这是独立 origin 测试 RP，不是生产产品。</p>{body}</body></html>"
        )

    @app.get("/login")
    def login(hold: str | None = None):
        verifier, challenge = pkce_pair()
        state = new_state()
        nonce = new_state()
        browser_id = secrets.token_urlsafe(24)
        pending[state] = {
            "verifier": verifier,
            "nonce": nonce,
            "browser_id": browser_id,
            "host": spec["host"],
            "client_id": client_id,
            "expires_at": time.time() + _state_ttl(),
            "hold": hold == "1",
        }
        url = authorize_url(
            issuer=settings.auth_issuer,
            client_id=client_id,
            redirect_uri=f"{public_base}/callback",
            state=state,
            nonce=nonce,
            challenge=challenge,
        )
        response = RedirectResponse(url, status_code=302)
        response.set_cookie(
            spec["txn"],
            browser_id,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
        return response

    @app.get("/callback")
    def callback(request: Request, code: str | None = None, state: str | None = None):
        saved = pending.pop(state or "", None)
        if not code or not saved:
            raise HTTPException(status_code=400, detail="invalid callback")
        if saved.get("hold"):
            remaining = float(saved["expires_at"]) - time.time() + 0.5
            if remaining > 0:
                time.sleep(remaining)
        if saved["expires_at"] < time.time():
            raise HTTPException(status_code=400, detail="state expired")
        if saved["browser_id"] != request.cookies.get(spec["txn"]) or saved["host"] != spec["host"] or saved["client_id"] != client_id:
            raise HTTPException(status_code=400, detail="state browser mismatch")
        token = exchange_code(
            issuer=settings.auth_issuer,
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=f"{public_base}/callback",
            code=code,
            verifier=saved["verifier"],
        )
        claims = verify_id_token(
            issuer=settings.auth_issuer,
            client_id=client_id,
            id_token=token["id_token"],
            nonce=saved["nonce"],
        )
        info = fetch_userinfo(settings.auth_issuer, token["access_token"])
        if info.get("sub") != claims.get("sub"):
            raise HTTPException(status_code=400, detail="subject mismatch")
        session_id = secrets.token_urlsafe(24)
        sessions[session_id] = {
            "sub": claims["sub"],
            "issuer": settings.auth_issuer,
            "tenantId": info.get("tenant_id"),
            "access_token": token["access_token"],
            "sid": info.get("sid"),
            "host": spec["host"],
            "clientId": client_id,
        }
        response = RedirectResponse("/", status_code=302)
        response.set_cookie(
            spec["cookie"],
            session_id,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
        response.delete_cookie(spec["txn"], path="/")
        return response

    @app.get("/api/me")
    def me(request: Request):
        session = _session(request)
        if not session:
            raise HTTPException(status_code=401, detail="no session")
        return {
            "sub": session["sub"],
            "issuer": settings.auth_issuer,
            "tenantId": session.get("tenantId"),
            "clientId": client_id,
            "sid": session.get("sid"),
        }

    @app.post("/logout")
    def logout(request: Request):
        sessions.pop(request.cookies.get(spec["cookie"]) or "", None)
        response = RedirectResponse("/", status_code=302)
        response.delete_cookie(spec["cookie"], path="/")
        return response

    return app


def main() -> None:
    import uvicorn

    from .dns_alias import install_dns_alias
    from .log_redact import install_access_log_redaction

    install_dns_alias()
    install_access_log_redaction()
    kind = os.environ.get("AI_PORTAL_RP_KIND", "course")
    spec = RP_SPECS[kind]
    uvicorn.run(create_local_rp_app(kind), host="127.0.0.1", port=int(os.environ.get("AI_PORTAL_RP_PORT", spec["port"])))


if __name__ == "__main__":
    main()
