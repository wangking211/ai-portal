from __future__ import annotations

import json
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .audit import write_audit
from .catalog import entitled_products, product_by_id
from .config import ROOT, Settings, load_settings
from .crypto import contact_hash, ensure_fernet
from .db import apply_migrations, connect
from .hosts import resolve_request_host
from .oidc_rp import authorize_url, exchange_code, fetch_userinfo, new_state, pkce_pair, verify_id_token
from .portal_store import PortalStore
from .sanitize import sanitize_contact, sanitize_text
from .seed import seed_identity, seed_portal

PACKAGE_DIR = Path(__file__).resolve().parent
SESSION_COOKIE = "portal_session"
RP_COOKIE_PREFIX = "rp_session_"
CLIENT_SECRET = "local-dev-client-secret"
RATE_WINDOW = 60
RATE_LIMIT = 8

ROLE_PERMS = {
    "site_editor": {"site.draft"},
    "site_reviewer": {"site.publish", "site.rollback"},
    "operator": {"lead.read", "lead.handoff"},
    "tenant_admin": {"site.draft", "site.publish", "site.rollback", "lead.read", "lead.handoff", "audit.read"},
    "platform_admin": {"site.draft", "site.publish", "site.rollback", "lead.read", "lead.handoff", "audit.read"},
    "learner": set(),
}

RP_CLIENTS = {
    "alpha": "rp-alpha",
    "beta": "rp-beta",
    "aicourse": "aicourse-local",
    "deeptutor": "deeptutor-local",
}


def create_portal_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = connect(settings.portal_db)
    apply_migrations(conn)
    seed_portal(conn)
    identity = connect(settings.identity_db)
    apply_migrations(identity)
    seed_identity(identity, settings)
    store = PortalStore(conn)
    fernet = ensure_fernet(settings.data_dir / "lead.key")
    templates = Jinja2Templates(directory=str(PACKAGE_DIR / "templates"))
    lead_hits: dict[str, deque[float]] = defaultdict(deque)

    app = FastAPI(title="AI Portal", version="0.1.0")
    app.mount("/static", StaticFiles(directory=str(PACKAGE_DIR / "static")), name="static")
    app.state.settings = settings
    app.state.store = store
    app.state.db = conn
    app.state.identity = identity

    def request_host(request: Request) -> str:
        return resolve_request_host(
            host_header=request.headers.get("host"),
            forwarded_host=request.headers.get("x-forwarded-host"),
            trusted_proxy=settings.trusted_proxy,
        )

    def binding_or_404(request: Request):
        host = request_host(request)
        binding = store.binding_for_host(host)
        if not binding:
            raise HTTPException(status_code=404, detail="unknown host")
        return binding

    def identity_user(subject_id: str) -> dict[str, Any] | None:
        row = identity.execute("SELECT * FROM users WHERE subject_id = ?", (subject_id,)).fetchone()
        if not row or row["status"] != "active":
            return None
        return {
            "subjectId": row["subject_id"],
            "username": row["username"],
            "displayName": row["display_name"],
            "tenantId": row["tenant_id"],
            "roles": json.loads(row["roles"]),
            "entitlements": json.loads(row["entitlements"]),
            "organizations": json.loads(row["organizations"]),
        }

    def current_session(request: Request):
        return store.get_session(request.cookies.get(SESSION_COOKIE))

    def require_session(request: Request):
        session = current_session(request)
        if not session:
            raise HTTPException(status_code=401, detail="no valid session")
        user = identity_user(session["subject_id"])
        if not user:
            raise HTTPException(status_code=401, detail="account unavailable")
        if user["tenantId"] != session["tenant_id"]:
            raise HTTPException(status_code=403, detail="tenant mismatch")
        org_ids = {item["organization_id"] for item in user["organizations"]}
        if session["organization_id"] not in org_ids:
            raise HTTPException(status_code=403, detail="organization unauthorized")
        return session, user

    def has_perm(user: dict[str, Any], perm: str) -> bool:
        granted: set[str] = set()
        for role in user["roles"]:
            granted |= ROLE_PERMS.get(role, set())
        return perm in granted

    def require_perm(request: Request, perm: str):
        session, user = require_session(request)
        if not has_perm(user, perm):
            raise HTTPException(status_code=403, detail="forbidden")
        return session, user

    def set_session_cookie(response: Response, session_id: str) -> None:
        response.set_cookie(
            SESSION_COOKIE,
            session_id,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            max_age=8 * 3600,
            path="/",
        )

    def start_oidc(client_id: str, redirect_uri: str, return_to: str) -> RedirectResponse:
        verifier, challenge = pkce_pair()
        state = new_state()
        nonce = new_state()
        store.save_login_state(
            state=state,
            nonce=nonce,
            code_verifier=verifier,
            client_id=client_id,
            redirect_uri=redirect_uri,
            return_to=return_to,
            expires_at=int(time.time()) + 600,
        )
        url = authorize_url(
            issuer=settings.auth_issuer,
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            nonce=nonce,
            challenge=challenge,
        )
        return RedirectResponse(url, status_code=302)

    def safe_return_to(value: str | None) -> str:
        if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
            return "/workspace"
        return value

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "portal"}

    @app.get("/ready")
    def ready():
        return {"status": "ready"}

    @app.get("/api/public/site")
    def public_site(request: Request):
        binding = binding_or_404(request)
        if binding.surface != "public":
            raise HTTPException(status_code=404, detail="unknown host")
        site = store.published_site(binding.site_id, binding.locale)
        if not site:
            raise HTTPException(status_code=404, detail="unpublished")
        return site

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        return render_public(request, "/")

    @app.get("/sitemap.xml")
    def sitemap(request: Request):
        binding = binding_or_404(request)
        site = store.published_site(binding.site_id, binding.locale)
        if not site:
            raise HTTPException(status_code=404, detail="unpublished")
        urls = "".join(f"<url><loc>http://{binding.host}{route}</loc></url>" for route in site["pages"])
        body = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
        return Response(content=body, media_type="application/xml")

    @app.get("/robots.txt")
    def robots(request: Request):
        binding_or_404(request)
        return Response(content="User-agent: *\nAllow: /\nSitemap: /sitemap.xml\n", media_type="text/plain")

    def render_public(request: Request, route: str, *, preview: bool = False):
        binding = binding_or_404(request)
        if preview:
            session, user = require_perm(request, "site.draft")
            if user["tenantId"] != binding.tenant_id and "platform_admin" not in user["roles"]:
                raise HTTPException(status_code=403, detail="cross-tenant preview denied")
            site = store.draft_site(binding.site_id, binding.locale)
        else:
            if binding.surface != "public" and route not in {"/workspace", "/admin"}:
                # workspace/admin hosts still 404 unknown public routes
                if binding.surface in {"workspace", "admin"}:
                    raise HTTPException(status_code=404, detail="not a public surface")
            site = store.published_site(binding.site_id, binding.locale)
        if not site or route not in site["pages"]:
            raise HTTPException(status_code=404, detail="page not found")
        page = site["pages"][route]
        session = current_session(request)
        canonical = f"http://{binding.host}{route}"
        return templates.TemplateResponse(
            request,
            "public.html",
            {"site": site, "page": page, "session": session, "canonical": canonical, "preview": preview},
        )

    @app.get("/preview{route:path}", response_class=HTMLResponse)
    def preview(request: Request, route: str):
        path = route or "/"
        if not path.startswith("/"):
            path = "/" + path
        return render_public(request, path, preview=True)

    @app.get("/auth/login")
    def login(request: Request, return_to: str = "/workspace"):
        if not settings.sso_enabled:
            raise HTTPException(status_code=503, detail="sso disabled")
        redirect_uri = f"{settings.portal_public_base}/auth/callback"
        return start_oidc("portal-bff", redirect_uri, safe_return_to(return_to))

    @app.get("/auth/callback")
    def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
        if error or not code or not state:
            raise HTTPException(status_code=400, detail="invalid callback")
        saved = store.pop_login_state(state)
        if not saved or saved["client_id"] != "portal-bff":
            raise HTTPException(status_code=400, detail="invalid state")
        token = exchange_code(
            issuer=settings.auth_issuer,
            client_id="portal-bff",
            client_secret=CLIENT_SECRET,
            redirect_uri=saved["redirect_uri"],
            code=code,
            verifier=saved["code_verifier"],
        )
        claims = verify_id_token(
            issuer=settings.auth_issuer,
            client_id="portal-bff",
            id_token=token["id_token"],
            nonce=saved["nonce"],
        )
        info = fetch_userinfo(settings.auth_issuer, token["access_token"])
        if info["sub"] != claims["sub"]:
            raise HTTPException(status_code=400, detail="subject mismatch")
        user = identity_user(info["sub"])
        if not user:
            raise HTTPException(status_code=403, detail="user not provisioned")
        organization_id = user["organizations"][0]["organization_id"]
        session_id = store.create_session(
            subject_id=user["subjectId"],
            tenant_id=user["tenantId"],
            organization_id=organization_id,
            id_token=token.get("id_token"),
        )
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource="session", action="login")
        response = RedirectResponse(saved["return_to"], status_code=302)
        set_session_cookie(response, session_id)
        return response

    @app.post("/auth/logout")
    def logout(request: Request):
        store.revoke_session(request.cookies.get(SESSION_COOKIE))
        response = RedirectResponse(
            f"{settings.auth_issuer}/oauth/logout?client_id=portal-bff&post_logout_redirect_uri={settings.portal_public_base}/",
            status_code=302,
        )
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    @app.get("/api/me")
    def me(request: Request):
        session, user = require_session(request)
        return {
            "sub": user["subjectId"],
            "displayName": user["displayName"],
            "tenantId": user["tenantId"],
            "organizationId": session["organization_id"],
            "organizations": user["organizations"],
            "roles": user["roles"],
            "entitlements": user["entitlements"],
        }

    @app.post("/api/org/switch")
    def switch_org(request: Request, organization_id: str = Form(...)):
        session, user = require_session(request)
        allowed = {item["organization_id"] for item in user["organizations"]}
        if organization_id not in allowed:
            raise HTTPException(status_code=403, detail="organization unauthorized")
        store.switch_organization(session["session_id"], organization_id)
        return RedirectResponse("/workspace", status_code=302)

    @app.get("/workspace", response_class=HTMLResponse)
    def workspace(request: Request):
        try:
            session, user = require_session(request)
        except HTTPException as exc:
            if exc.status_code == 401:
                return RedirectResponse("/auth/login?return_to=/workspace", status_code=302)
            raise
        apps = entitled_products(user["entitlements"])
        me_payload = {
            "displayName": user["displayName"],
            "tenantId": user["tenantId"],
            "organizationId": session["organization_id"],
            "organizations": user["organizations"],
        }
        return templates.TemplateResponse(request, "workspace.html", {"me": me_payload, "apps": apps})

    @app.get("/api/apps")
    def list_apps(request: Request):
        session, user = require_session(request)
        return {"organizationId": session["organization_id"], "apps": entitled_products(user["entitlements"])}

    @app.post("/api/apps/{product_id}/launch")
    def launch_app(request: Request, product_id: str):
        session, user = require_session(request)
        product = product_by_id(product_id)
        if not product or product["entitlement"] not in user["entitlements"] or not product.get("launchUrl"):
            raise HTTPException(status_code=403, detail="no product entitlement")
        parsed = urlparse(product["launchUrl"])
        allowed_hosts = {"127.0.0.1", "localhost"}
        if parsed.hostname not in allowed_hosts:
            raise HTTPException(status_code=403, detail="launch url not allowlisted")
        write_audit(
            conn,
            actor=user["subjectId"],
            tenant_id=user["tenantId"],
            resource=product_id,
            action="launch",
        )
        accept = request.headers.get("accept") or ""
        if "text/html" in accept:
            return RedirectResponse(product["launchUrl"], status_code=302)
        return {"launchUrl": product["launchUrl"]}

    @app.get("/admin", response_class=HTMLResponse)
    def admin(request: Request):
        try:
            session, user = require_session(request)
        except HTTPException as exc:
            if exc.status_code == 401:
                return RedirectResponse("/auth/login?return_to=/admin", status_code=302)
            raise
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish", "lead.read", "audit.read")):
            raise HTTPException(status_code=403, detail="forbidden")
        sites = conn.execute(
            """
            SELECT s.site_id, s.tenant_id, p.version
            FROM sites s
            JOIN published_pointers p ON p.site_id = s.site_id
            WHERE s.tenant_id = ? OR ? = 1
            """,
            (user["tenantId"], 1 if "platform_admin" in user["roles"] else 0),
        ).fetchall()
        leads = []
        if has_perm(user, "lead.read"):
            leads = conn.execute(
                "SELECT lead_id, site_id, status, source FROM leads WHERE tenant_id = ? ORDER BY created_at DESC",
                (user["tenantId"],),
            ).fetchall()
        return templates.TemplateResponse(
            request,
            "admin.html",
            {"me": user, "sites": sites, "leads": leads},
        )

    @app.post("/api/admin/sites/{site_id}/draft")
    async def save_draft(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        site = conn.execute("SELECT * FROM sites WHERE site_id = ?", (site_id,)).fetchone()
        if not site:
            raise HTTPException(status_code=404, detail="site not found")
        if site["tenant_id"] != user["tenantId"] and "platform_admin" not in user["roles"]:
            raise HTTPException(status_code=403, detail="cross-tenant denied")
        if "site_reviewer" in user["roles"] and "site_editor" not in user["roles"] and "tenant_admin" not in user["roles"]:
            raise HTTPException(status_code=403, detail="reviewer cannot edit drafts")
        payload = await request.json()
        version = store.save_draft(
            site_id,
            payload.get("locale") or site["locale"],
            payload.get("route") or "/",
            payload.get("seo") or {"title": "draft", "description": "draft"},
            payload.get("blocks") or [],
        )
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=site_id, action="draft")
        return {"revision": version, "state": "draft"}

    @app.post("/api/admin/sites/{site_id}/publish")
    async def publish(request: Request, site_id: str):
        session, user = require_perm(request, "site.publish")
        if "site_editor" in user["roles"] and "site_reviewer" not in user["roles"] and "tenant_admin" not in user["roles"]:
            raise HTTPException(status_code=403, detail="editor cannot publish")
        site = conn.execute("SELECT * FROM sites WHERE site_id = ?", (site_id,)).fetchone()
        if not site:
            raise HTTPException(status_code=404, detail="site not found")
        if site["tenant_id"] != user["tenantId"] and "platform_admin" not in user["roles"]:
            raise HTTPException(status_code=403, detail="cross-tenant denied")
        payload = await request.json()
        revision = int(payload.get("revision") or 0)
        try:
            store.publish(site_id, site["locale"], revision)
        except KeyError:
            raise HTTPException(status_code=404, detail="revision not found")
        except RuntimeError:
            raise HTTPException(status_code=409, detail="revision conflict")
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=site_id, action="publish")
        return {"revision": revision, "state": "published"}

    @app.post("/api/admin/sites/{site_id}/rollback")
    async def rollback(request: Request, site_id: str):
        session, user = require_perm(request, "site.rollback")
        site = conn.execute("SELECT * FROM sites WHERE site_id = ?", (site_id,)).fetchone()
        if not site or (site["tenant_id"] != user["tenantId"] and "platform_admin" not in user["roles"]):
            raise HTTPException(status_code=403, detail="cross-tenant denied")
        payload = await request.json()
        store.rollback(site_id, site["locale"], int(payload["revision"]))
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=site_id, action="rollback")
        return {"revision": int(payload["revision"]), "state": "published"}

    @app.post("/api/public/leads")
    async def create_lead(request: Request):
        binding = binding_or_404(request)
        if binding.surface != "public":
            raise HTTPException(status_code=404, detail="unknown host")
        ip = request.client.host if request.client else "unknown"
        now = time.time()
        bucket = lead_hits[ip]
        while bucket and now - bucket[0] > RATE_WINDOW:
            bucket.popleft()
        if len(bucket) >= RATE_LIMIT:
            raise HTTPException(status_code=429, detail="rate limit")
        bucket.append(now)
        idem = request.headers.get("Idempotency-Key")
        if not idem:
            raise HTTPException(status_code=400, detail="Idempotency-Key required")
        payload = await request.json()
        if payload.get("consent") is not True:
            raise HTTPException(status_code=400, detail="consent required")
        try:
            contact = sanitize_contact(str(payload.get("contact") or ""))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        purpose = sanitize_text(str(payload.get("purpose") or ""), max_length=500)
        if not purpose:
            raise HTTPException(status_code=400, detail="purpose required")
        existing = conn.execute(
            "SELECT lead_id, status FROM leads WHERE tenant_id = ? AND idempotency_key = ?",
            (binding.tenant_id, idem),
        ).fetchone()
        if existing:
            return JSONResponse({"leadId": existing["lead_id"], "handoffStatus": existing["status"]}, status_code=202)
        dedupe = contact_hash(contact)
        duplicate = conn.execute(
            "SELECT lead_id, status FROM leads WHERE tenant_id = ? AND site_id = ? AND dedupe_key = ?",
            (binding.tenant_id, binding.site_id, dedupe),
        ).fetchone()
        if duplicate:
            return JSONResponse({"leadId": duplicate["lead_id"], "handoffStatus": duplicate["status"]}, status_code=202)
        lead_id = str(uuid.uuid4())
        status = "queued"
        conn.execute(
            """
            INSERT INTO leads (
              lead_id, tenant_id, site_id, consent_at, source, contact_encrypted, purpose, status, external_ref, dedupe_key, idempotency_key, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
            """,
            (
                lead_id,
                binding.tenant_id,
                binding.site_id,
                time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                binding.host,
                fernet.encrypt(contact.encode("utf-8")).decode("ascii"),
                purpose,
                status,
                dedupe,
                idem,
                time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            ),
        )
        conn.execute(
            "INSERT INTO handoff_attempts (lead_id, attempt, state, error, next_retry_at, idempotency_key) VALUES (?, 1, 'queued', ?, NULL, ?)",
            (lead_id, "AICourse lead API is not configured; kept as queued", idem),
        )
        conn.commit()
        write_audit(conn, actor=None, tenant_id=binding.tenant_id, resource=lead_id, action="lead_created")
        return JSONResponse({"leadId": lead_id, "handoffStatus": status}, status_code=202)

    @app.post("/api/admin/leads/{lead_id}/handoff")
    def retry_handoff(request: Request, lead_id: str):
        session, user = require_perm(request, "lead.handoff")
        lead = conn.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
        if not lead or lead["tenant_id"] != user["tenantId"]:
            raise HTTPException(status_code=403, detail="no lead permission")
        idem = request.headers.get("Idempotency-Key")
        if not idem:
            raise HTTPException(status_code=400, detail="Idempotency-Key required")
        attempt = conn.execute(
            "SELECT COALESCE(MAX(attempt), 0) AS n FROM handoff_attempts WHERE lead_id = ?",
            (lead_id,),
        ).fetchone()["n"] + 1
        conn.execute(
            "INSERT INTO handoff_attempts (lead_id, attempt, state, error, next_retry_at, idempotency_key) VALUES (?, ?, 'queued', ?, NULL, ?)",
            (lead_id, attempt, "AICourse lead API is not configured; kept as queued", idem),
        )
        conn.commit()
        return JSONResponse({"leadId": lead_id, "handoffStatus": "queued"}, status_code=202)

    def rp_cookie(name: str) -> str:
        return f"{RP_COOKIE_PREFIX}{name}"

    @app.get("/rp/{rp_name}", response_class=HTMLResponse)
    def rp_home(request: Request, rp_name: str):
        if rp_name not in RP_CLIENTS:
            raise HTTPException(status_code=404, detail="unknown rp")
        session = store.get_session(request.cookies.get(rp_cookie(rp_name)))
        payload = None
        if session:
            payload = {"subject_id": session["subject_id"], "tenant_id": session["tenant_id"]}
        return templates.TemplateResponse(
            request,
            "rp.html",
            {"client_id": RP_CLIENTS[rp_name], "rp_name": rp_name, "session": payload},
        )

    @app.get("/rp/{rp_name}/login")
    def rp_login(rp_name: str):
        if rp_name not in RP_CLIENTS:
            raise HTTPException(status_code=404, detail="unknown rp")
        redirect_uri = f"{settings.portal_public_base}/rp/{rp_name}/callback"
        return start_oidc(RP_CLIENTS[rp_name], redirect_uri, f"/rp/{rp_name}")

    @app.get("/rp/{rp_name}/callback")
    def rp_callback(request: Request, rp_name: str, code: str | None = None, state: str | None = None):
        if rp_name not in RP_CLIENTS or not code or not state:
            raise HTTPException(status_code=400, detail="invalid callback")
        saved = store.pop_login_state(state)
        client_id = RP_CLIENTS[rp_name]
        if not saved or saved["client_id"] != client_id:
            raise HTTPException(status_code=400, detail="invalid state")
        token = exchange_code(
            issuer=settings.auth_issuer,
            client_id=client_id,
            client_secret=CLIENT_SECRET,
            redirect_uri=saved["redirect_uri"],
            code=code,
            verifier=saved["code_verifier"],
        )
        claims = verify_id_token(
            issuer=settings.auth_issuer,
            client_id=client_id,
            id_token=token["id_token"],
            nonce=saved["nonce"],
        )
        user = identity_user(claims["sub"])
        if not user:
            raise HTTPException(status_code=403, detail="user not provisioned")
        session_id = store.create_session(
            subject_id=user["subjectId"],
            tenant_id=user["tenantId"],
            organization_id=user["organizations"][0]["organization_id"],
            id_token=token.get("id_token"),
        )
        response = RedirectResponse(f"/rp/{rp_name}", status_code=302)
        response.set_cookie(
            rp_cookie(rp_name),
            session_id,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
        return response

    @app.post("/rp/{rp_name}/logout")
    def rp_logout(request: Request, rp_name: str):
        store.revoke_session(request.cookies.get(rp_cookie(rp_name)))
        response = RedirectResponse(f"/rp/{rp_name}", status_code=302)
        response.delete_cookie(rp_cookie(rp_name), path="/")
        return response

    @app.get("/{route:path}", response_class=HTMLResponse)
    def public_page(request: Request, route: str):
        path = "/" + route if route else "/"
        if path.startswith("/api/") or path.startswith("/auth/") or path.startswith("/rp/") or path.startswith("/static/"):
            raise HTTPException(status_code=404, detail="not found")
        return render_public(request, path)

    return app


def main() -> None:
    import uvicorn

    settings = load_settings()
    uvicorn.run(create_portal_app(settings), host=settings.portal_host, port=settings.portal_port)


if __name__ == "__main__":
    main()
