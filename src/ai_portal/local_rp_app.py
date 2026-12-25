"""Independent-origin test RP. Not a production AICourse or DeepTutor process."""

from __future__ import annotations

import os
import secrets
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
        "title": "本地课程测试 RP",
        "port": 8201,
        "host": "course.portal.test",
    },
    "tutor": {
        "client_id": "tutor-portal-test",
        "cookie": "tutor_rp_session",
        "title": "本地学习测试 RP",
        "port": 8202,
        "host": "tutor.portal.test",
    },
}


def create_local_rp_app(kind: str) -> FastAPI:
    if kind not in RP_SPECS:
        raise ValueError("unknown local rp")
    spec = RP_SPECS[kind]
    settings = load_settings()
    client_id = spec["client_id"]
    client_secret = load_client_secret(settings, client_id)
    public_base = os.environ.get("AI_PORTAL_RP_PUBLIC_BASE", f"http://{spec['host']}:{spec['port']}")
    pending: dict[str, dict[str, str]] = {}
    sessions: dict[str, dict[str, Any]] = {}
    app = FastAPI(title=spec["title"])

    @app.get("/health")
    def health():
        return {"status": "ok", "rp": kind, "clientId": client_id}

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        session = sessions.get(request.cookies.get(spec["cookie"]) or "")
        if not session:
            body = f"<p>未登录</p><p><a href='/login'>登录</a></p>"
        else:
            body = (
                f"<p>已登录</p><p>sub={session['sub']}</p>"
                f"<p>issuer={session['issuer']}</p><p>tenant={session.get('tenantId')}</p>"
                f"<form method='post' action='/logout'><button>退出本 RP</button></form>"
            )
        return HTMLResponse(
            f"<!doctype html><html lang='zh-CN'><body><h1>{spec['title']}</h1>"
            f"<p>这是独立 origin 测试 RP，不是生产产品。</p>{body}</body></html>"
        )

    @app.get("/login")
    def login():
        verifier, challenge = pkce_pair()
        state = new_state()
        nonce = new_state()
        pending[state] = {"verifier": verifier, "nonce": nonce}
        url = authorize_url(
            issuer=settings.auth_issuer,
            client_id=client_id,
            redirect_uri=f"{public_base}/callback",
            state=state,
            nonce=nonce,
            challenge=challenge,
        )
        return RedirectResponse(url, status_code=302)

    @app.get("/callback")
    def callback(code: str | None = None, state: str | None = None):
        saved = pending.pop(state or "", None)
        if not code or not saved:
            raise HTTPException(status_code=400, detail="invalid callback")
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
        session_id = secrets.token_urlsafe(24)
        sessions[session_id] = {
            "sub": claims["sub"],
            "issuer": settings.auth_issuer,
            "tenantId": info.get("tenant_id"),
            "access_token": token["access_token"],
        }
        response = RedirectResponse("/", status_code=302)
        response.set_cookie(spec["cookie"], session_id, httponly=True, samesite="lax", path="/")
        return response

    @app.get("/api/me")
    def me(request: Request):
        session = sessions.get(request.cookies.get(spec["cookie"]) or "")
        if not session:
            raise HTTPException(status_code=401, detail="no session")
        try:
            info = fetch_userinfo(settings.auth_issuer, session["access_token"])
        except Exception as exc:
            sessions.pop(request.cookies.get(spec["cookie"]) or "", None)
            raise HTTPException(status_code=401, detail="token revoked") from exc
        return {"sub": info["sub"], "issuer": settings.auth_issuer, "tenantId": info.get("tenant_id"), "clientId": client_id}

    @app.post("/logout")
    def logout(request: Request):
        sessions.pop(request.cookies.get(spec["cookie"]) or "", None)
        response = RedirectResponse("/", status_code=302)
        response.delete_cookie(spec["cookie"], path="/")
        return response

    return app


def main() -> None:
    import uvicorn

    kind = os.environ.get("AI_PORTAL_RP_KIND", "course")
    spec = RP_SPECS[kind]
    uvicorn.run(create_local_rp_app(kind), host="127.0.0.1", port=int(os.environ.get("AI_PORTAL_RP_PORT", spec["port"])))


if __name__ == "__main__":
    main()
