from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse
from xml.sax.saxutils import escape

from fastapi import FastAPI, Form, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .audit import write_audit
from .catalog import load_catalog, product_by_id
from .sso_policy import membership_org
from .workspace_access import (
    DECISION_VERSION,
    authorize_launch,
    build_workspace_access,
    resolve_access_context,
)
from .cms_import import MAX_BUNDLE_BYTES, load_candidate_products, validate_bundle
from .clients import load_client_secret
from .config import Settings, load_settings
from .content_schema import ID_RE, SCHEMA_V2, iter_block_references, normalize_route, validate_locale
from .crypto import contact_hmac, ensure_fernet, ensure_text_secret, payload_hash
from .db import apply_migrations, thread_connection
from .directory import DirectoryClient, DirectoryUnavailable
from .domains import allowed_marketing_query, canonicalize_public_host
from .hosts import SINGLE_HOSTS, normalize_host, resolve_request_host, surface_allows
from .website_redirects import redirect_target as website_redirect_target
from .my_services import (
    PROJECTION_VERSION,
    ServiceSourceDenied,
    ServiceSourceUnavailable,
    build_service_source,
    scope_from_session,
    validate_exceptions_projection,
    validate_services_projection,
)
from .growth import (
    GROWTH_PROJECTION_VERSION,
    MAX_GROWTH_BODY_BYTES,
    GrowthSourceDenied,
    GrowthSourceUnavailable,
    build_growth_source,
    validate_growth_response,
)
from .talent_profiles import profile_for_site, profile_for_theme
from .media_upload import MAX_UPLOAD_BYTES, MediaRejected, generate_image_variants, inspect_image, sha256_hex, store_blob
from .oidc_rp import authorize_url, exchange_code, fetch_userinfo, new_state, pkce_pair, verify_id_token
from .portal_store import PortalStore, PublishBlocked
from .legacy_writer_guard import LegacyWriterError, assert_no_isolated_roots
from .sanitize import sanitize_contact, sanitize_text
from .seed import seed_portal
from .content_public import apply_content_refs, overlay_public_typed, typed_sitemap_routes
from .activation_routes import register_activation_routes
from .unified_activation import (
    ActivationInvalid,
    ISOLATED_UNIFIED,
    read_public_snapshot,
    resolve_public_page,
    showcase_listing_allowlist,
    ALLOWED_ENVS,
)
from .content_routes import register_content_routes
from .content_store import ContentStore, build_content_sources
from .consult import recommend as recommend_consultation
from .lead_handoff import LeadHandoffError, is_withdrawn, manual_takeover, record_withdrawal, requeue_for_retry, retention_deadline
from .showcase_routes import (
    build_source,
    guard_showcase_preview_media,
    public_showcase_projection,
    register_showcase_routes,
    showcase_lifecycle_events,
    showcase_nav,
)
from .showcase_store import ShowcaseStore

PACKAGE_DIR = Path(__file__).resolve().parent
SESSION_COOKIE = "portal_session"
WORKSPACE_COOKIE = "portal_workspace_session"
ADMIN_COOKIE = "portal_admin_session"
RP_COOKIE_PREFIX = "rp_session_"
LOGIN_TXN_COOKIE = "oidc_txn"
RATE_WINDOW = 60
RATE_LIMIT = 8
LEAD_INTERESTS = ("企业 AI", "教育机构", "企业学习与人才", "知识与内容", "AI 电商/供应链", "合作伙伴", "其他")


def _lead_optional_text(payload: dict, key: str, *, max_length: int) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{key} invalid")
    text = sanitize_text(value, max_length=max_length)
    return text or None


def _lead_interests(payload: dict) -> list[str] | None:
    value = payload.get("interests")
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > len(LEAD_INTERESTS):
        raise ValueError("interests invalid")
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str) or item not in LEAD_INTERESTS:
            raise ValueError("interests invalid")
        if item not in cleaned:
            cleaned.append(item)
    return cleaned or None

ROLE_PERMS = {
    "site_editor": {"site.draft"},
    "site_reviewer": {"site.publish", "site.rollback"},
    "operator": {"lead.read", "lead.handoff"},
    "tenant_admin": {"site.draft", "site.publish", "site.rollback", "lead.read", "lead.handoff", "audit.read", "site.create"},
    "platform_admin": {"site.draft", "site.publish", "site.rollback", "lead.read", "lead.handoff", "audit.read", "site.create"},
    "learner": set(),
}

RP_CLIENTS = {
    "alpha": "rp-alpha",
    "beta": "rp-beta",
    "aicourse": "aicourse-local",
    "deeptutor": "deeptutor-local",
}

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
}


def create_portal_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = thread_connection(settings.portal_db)
    apply_migrations(conn, kind="portal")
    if settings.app_env in {"test", "development"} and os.environ.get("AI_PORTAL_ENABLE_FIXTURE_ARTICLE") == "1":
        from .content_registry import register_fixture_article

        register_fixture_article(True)
    from .content_registry import register_fixture_shadow_content

    if settings.app_env in {"test", "development"} and os.environ.get("AI_PORTAL_ENABLE_SHADOW_CONTENT") == "1":
        register_fixture_shadow_content(True)
    else:
        register_fixture_shadow_content(False)
    seed_portal(conn, settings)
    store = PortalStore(conn)
    content_store = ContentStore(conn, **build_content_sources(settings))
    fernet = ensure_fernet(settings.data_dir / "lead.key")
    hmac_secret = settings.hmac_secret or ensure_text_secret(settings.hmac_secret_path)
    directory_token = settings.directory_token or (
        settings.directory_token_path.read_text(encoding="utf-8").strip() if settings.directory_token_path.exists() else ""
    )
    proxy_token = settings.proxy_token or (
        ensure_text_secret(settings.proxy_token_path) if settings.is_dev_like else ""
    )
    directory = DirectoryClient(settings, directory_token)
    templates = Jinja2Templates(directory=str(PACKAGE_DIR / "templates"))

    app = FastAPI(title="AI Portal", version="0.2.0")
    app.mount("/static", StaticFiles(directory=str(PACKAGE_DIR / "static")), name="static")

    @app.exception_handler(sqlite3.OperationalError)
    async def sqlite_operational(_request: Request, exc: sqlite3.OperationalError) -> JSONResponse:
        if "database is locked" in str(exc).lower() or "database is busy" in str(exc).lower():
            return JSONResponse(
                {"detail": "service busy; retry later"},
                status_code=503,
                headers={"Retry-After": "2", "Cache-Control": "no-store"},
            )
        logging.getLogger("ai_portal").error("sqlite operational error", exc_info=exc)
        return JSONResponse({"detail": "internal error"}, status_code=500, headers={"Cache-Control": "no-store"})
    app.state.settings = settings
    app.state.store = store
    app.state.content = content_store
    app.state.db = conn
    app.state.directory = directory
    app.state.service_source = build_service_source(settings)
    app.state.growth_source = build_growth_source(settings)
    app.state.lead_fernet = fernet

    def request_host(request: Request) -> str:
        internal_host = request.headers.get("x-portal-site-host")
        internal_token = request.headers.get("x-portal-internal-token") or ""
        expected = proxy_token
        allow_internal = bool(
            expected and internal_token and secrets.compare_digest(internal_token, expected)
        )
        return resolve_request_host(
            host_header=request.headers.get("host"),
            forwarded_host=internal_host or request.headers.get("x-forwarded-host"),
            trusted_proxy=settings.trusted_proxy,
            client_ip=request.client.host if request.client else None,
            trusted_cidrs=settings.trusted_proxy_cidrs,
            allow_internal_forwarded=allow_internal,
        )

    def binding_or_404(request: Request):
        host = request_host(request)
        binding = store.binding_for_host(host)
        if not binding:
            raise HTTPException(status_code=404, detail="unknown host")
        single = settings.dev_single_host and host in SINGLE_HOSTS
        if not surface_allows(
            binding.surface,
            request.url.path,
            local_rp_enabled=settings.local_rp_enabled,
            single_host=single,
        ):
            raise HTTPException(status_code=404, detail="unknown host")
        return binding

    def identity_user(subject_id: str, *, sid: str | None = None, fresh: bool = False) -> dict[str, Any] | None:
        try:
            payload = directory.lookup(subject_id, max_age=0 if fresh else None)
        except DirectoryUnavailable as exc:
            raise HTTPException(status_code=503, detail="directory unavailable") from exc
        if not payload:
            return None
        active_sids = payload.get("activeSids") or []
        return {
            "subjectId": payload["subjectId"],
            "username": payload["username"],
            "displayName": payload["displayName"],
            "tenantId": payload["tenantId"],
            "roles": payload["roles"],
            "entitlements": payload["entitlements"],
            "organizations": payload["organizations"],
            "authSessionActive": (sid in active_sids) if sid else False,
            "activeSids": active_sids,
        }

    def session_cookie_name(request: Request) -> str:
        binding = getattr(request.state, "binding", None)
        host = binding.host if binding else request_host(request)
        single = settings.dev_single_host and host in SINGLE_HOSTS
        if single or not binding:
            return SESSION_COOKIE
        if binding.surface == "workspace":
            return WORKSPACE_COOKIE
        if binding.surface == "admin":
            return ADMIN_COOKIE
        return SESSION_COOKIE

    def _trusted_internal(request: Request) -> bool:
        token = request.headers.get("x-portal-internal-token") or ""
        return bool(proxy_token and token and secrets.compare_digest(token, proxy_token))

    def request_site_scheme(request: Request) -> str:
        if settings.cookie_secure:
            return "https"
        proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        if proto in {"http", "https"} and (_trusted_internal(request) or settings.trusted_proxy):
            return proto
        return "https" if settings.cookie_secure else "http"

    def public_origin(request: Request) -> str:
        forwarded = request.headers.get("x-portal-site-host")
        if forwarded and _trusted_internal(request):
            host = forwarded.split(",")[0].strip().lower()
            hostname = normalize_host(host)
            https_public = settings.canonical_scheme == "https" or settings.cookie_secure
            if ":" not in host and settings.is_dev_like and hostname not in SINGLE_HOSTS and not https_public:
                host = f"{hostname}:{settings.frontend_port}"
            elif ":" not in host:
                host = hostname if hostname else host
            return f"{request_site_scheme(request)}://{host}"
        return settings.portal_public_base

    def current_session(request: Request, cookie_name: str | None = None):
        return store.get_session(request.cookies.get(cookie_name or session_cookie_name(request)))

    def require_session(request: Request, cookie_name: str | None = None, *, fresh: bool | None = None):
        session = current_session(request, cookie_name)
        if not session:
            raise HTTPException(status_code=401, detail="no valid session")
        binding = binding_or_404(request)
        host = request_host(request)
        session_surface = session["surface"] if "surface" in session.keys() else None
        session_host = session["host"] if "host" in session.keys() else None
        if not session_surface or not session_host or not session["sid"] or session["client_id"] != "portal-bff":
            store.revoke_session(session["session_id"])
            raise HTTPException(status_code=401, detail="session unbound")
        if session_host != host:
            raise HTTPException(status_code=401, detail="session host mismatch")
        single = settings.dev_single_host and host in SINGLE_HOSTS
        if not single and session_surface != binding.surface:
            raise HTTPException(status_code=403, detail="session surface mismatch")
        admin_path = request.url.path.startswith("/admin") or request.url.path.startswith("/api/admin")
        should_refresh = (admin_path or request.method not in {"GET", "HEAD"}) if fresh is None else fresh
        user = identity_user(
            session["subject_id"],
            sid=session["sid"],
            fresh=should_refresh,
        )
        if not user:
            raise HTTPException(status_code=401, detail="account unavailable")
        if user.get("authSessionActive") is False:
            store.revoke_session(session["session_id"])
            raise HTTPException(status_code=401, detail="identity session ended")
        if user["tenantId"] != session["tenant_id"]:
            raise HTTPException(status_code=403, detail="tenant mismatch")
        _org, org_active = membership_org(user, session["organization_id"])
        if not org_active:
            raise HTTPException(status_code=403, detail="organization unauthorized")
        return session, user

    def request_access_url() -> str:
        return settings.request_access_url or f"{settings.portal_public_base.rstrip('/')}/contact"

    def request_id(request: Request | None) -> str | None:
        if request is None:
            return None
        return getattr(request.state, "request_id", None)

    def audit_security_denial(
        *,
        actor: str | None,
        tenant_id: str | None,
        resource: str,
        action: str,
        reason: str,
        request: Request | None = None,
        organization_id: str | None = None,
        commit: bool = True,
    ) -> None:
        """Audit authorization denials without recording tokens, cookies or PII."""
        detail_payload: dict[str, Any] = {
            "reason": reason[:200],
            "decisionVersion": DECISION_VERSION,
        }
        if organization_id:
            detail_payload["organizationId"] = organization_id
        write_audit(
            conn,
            actor=actor,
            tenant_id=tenant_id,
            resource=resource,
            action=action,
            detail=json.dumps(detail_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            trace_id=request_id(request),
            commit=commit,
        )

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

    def _site_org(site) -> str:
        if site is None:
            return ""
        return str(site["organization_id"] or "") if "organization_id" in site.keys() else ""

    def site_in_scope(site, user: dict[str, Any], session) -> bool:
        if not site:
            return False
        if "platform_admin" in user["roles"]:
            return True
        if site["tenant_id"] != user["tenantId"]:
            return False
        org = _site_org(site)
        return bool(org) and org == session["organization_id"]

    def accessible_sites(session, user: dict[str, Any]):
        if "platform_admin" in user["roles"]:
            rows = conn.execute("SELECT * FROM sites").fetchall()
            write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource="sites", action="platform_admin_list")
            return rows
        rows = conn.execute("SELECT * FROM sites WHERE tenant_id = ?", (user["tenantId"],)).fetchall()
        return [row for row in rows if site_in_scope(row, user, session)]

    def require_site_permission(site_id: str, user: dict[str, Any], session):
        if not site_id or "/" in site_id or ".." in site_id:
            raise HTTPException(status_code=400, detail="invalid site")
        site = conn.execute("SELECT * FROM sites WHERE site_id = ?", (site_id,)).fetchone()
        if not site:
            raise HTTPException(status_code=404, detail="site not found")
        if "platform_admin" in user["roles"]:
            write_audit(
                conn,
                actor=user["subjectId"],
                tenant_id=user["tenantId"],
                resource=site_id,
                action="platform_admin_site_access",
            )
            return site
        if not site_in_scope(site, user, session):
            raise HTTPException(status_code=403, detail="site permission denied")
        return site

    def require_lead_permission(lead_id: str, user: dict[str, Any], session):
        lead = conn.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
        if not lead:
            raise HTTPException(status_code=403, detail="no lead permission")
        require_site_permission(lead["site_id"], user, session)
        if lead["tenant_id"] != user["tenantId"] and "platform_admin" not in user["roles"]:
            raise HTTPException(status_code=403, detail="no lead permission")
        return lead

    def request_site_authority(request: Request) -> str:
        internal_host = request.headers.get("x-portal-site-host")
        if _trusted_internal(request) and internal_host:
            host = internal_host.split(",")[0].strip().lower()
            hostname = normalize_host(host)
            https_public = settings.canonical_scheme == "https" or settings.cookie_secure
            if ":" not in host and settings.is_dev_like and hostname not in SINGLE_HOSTS and not https_public:
                host = f"{hostname}:{settings.frontend_port}"
            return host
        return (request.headers.get("host") or "").split(",")[0].strip().lower()

    def expected_request_origin(request: Request) -> str:
        return f"{request_site_scheme(request)}://{request_site_authority(request)}"

    def origin_allowed(request: Request, origin: str) -> bool:
        parsed = urlparse(origin)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
            return False
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            return False
        return f"{parsed.scheme}://{parsed.netloc.lower()}" == expected_request_origin(request)

    def require_csrf(request: Request, session) -> None:
        origin = request.headers.get("origin")
        if origin and not origin_allowed(request, origin):
            raise HTTPException(status_code=403, detail="origin rejected")
        token = request.headers.get("x-csrf-token") or request.headers.get("X-CSRF-Token")
        if not token:
            content_type = request.headers.get("content-type") or ""
            if "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
                # filled by callers that already parsed form when needed
                token = request.headers.get("x-csrf-token")
        expected = session["csrf_token"] if session and "csrf_token" in session.keys() else None
        if not expected or not token or not secrets.compare_digest(str(token), str(expected)):
            raise HTTPException(status_code=403, detail="csrf rejected")

    async def verify_write_request(
        request: Request,
        session,
        *,
        form_token: str | None = None,
        allow_form: bool = True,
    ) -> None:
        """Shared strict Origin + CSRF check for browser write endpoints."""
        origin = request.headers.get("origin")
        if origin and not origin_allowed(request, origin):
            raise HTTPException(status_code=403, detail="origin rejected")
        token = request.headers.get("x-csrf-token") or request.headers.get("X-CSRF-Token")
        if not token and form_token:
            token = str(form_token)
        if not token and allow_form:
            content_type = request.headers.get("content-type") or ""
            if "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
                form = dict(await request.form())
                token = form.get("csrf_token")
        expected = session["csrf_token"] if session and "csrf_token" in session.keys() else None
        if not expected or not token or not secrets.compare_digest(str(token), str(expected)):
            raise HTTPException(status_code=403, detail="csrf rejected")

    def set_session_cookie(response: Response, session_id: str, request: Request | None = None) -> None:
        cookie = session_cookie_name(request) if request is not None else SESSION_COOKIE
        response.set_cookie(
            cookie,
            session_id,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            max_age=8 * 3600,
            path="/",
        )

    def canonical_for(binding, route: str) -> str:
        base = binding.canonical_base or f"{settings.canonical_scheme}://{binding.host}"
        if settings.is_dev_like and binding.host in SINGLE_HOSTS:
            base = settings.portal_public_base
        return f"{base.rstrip('/')}{route}"

    published_cache: dict[tuple[str, str, int], dict[str, Any]] = {}
    published_cache_lock = threading.Lock()

    def cached_published_site(site_id: str, locale: str) -> dict[str, Any] | None:
        version = store.published_revision(site_id, locale)
        if version is None:
            return None
        key = (site_id, locale, version)
        with published_cache_lock:
            cached = published_cache.get(key)
        if cached is not None:
            return cached
        payload = store.published_site(site_id, locale)
        if payload is None:
            return None
        with published_cache_lock:
            if len(published_cache) >= 64:
                published_cache.pop(next(iter(published_cache)))
            published_cache[key] = payload
        return payload

    def referenced_media_ids(pages: dict[str, Any]) -> set[str]:
        found: set[str] = set()
        for page in pages.values():
            for kind, value, _location in iter_block_references(page.get("blocks") or []):
                if kind == "assetId" and isinstance(value, str):
                    found.add(value)
        return found

    def media_map_for(site_id: str, pages: dict[str, Any], *, preview: bool = False) -> dict[str, dict[str, Any]]:
        media: dict[str, dict[str, Any]] = {}
        for asset_id in sorted(referenced_media_ids(pages)):
            row = store.get_media(site_id, asset_id)
            if not row:
                continue
            if not preview and row["approval_state"] != "approved":
                continue
            url = f"/media/{asset_id}?v={str(row['sha256'])[:12]}"
            if preview:
                url += "&preview=1"
            entry = {
                "url": url,
                "alt": row["alt"] or row["filename"],
                "width": int(row["width"]),
                "height": int(row["height"]),
                "mime": row["mime"],
            }
            try:
                variants = json.loads(row.get("variants") or "{}")
            except (TypeError, json.JSONDecodeError):
                variants = {}
            if isinstance(variants, dict) and variants:
                srcset = []
                for width in sorted((int(key) for key in variants.keys())):
                    srcset.append(f"{url}&w={width} {width}w")
                entry["srcSet"] = ", ".join(srcset)
            if preview:
                entry["approvalState"] = row["approval_state"]
            media[asset_id] = entry
        return media

    def approved_workspace_url(config: dict[str, Any]) -> str | None:
        candidate = str(config.get("appOrigin") or "").strip().rstrip("/")
        if not candidate:
            return None
        if candidate not in settings.frontend_origins:
            return None
        return f"{candidate}/workspace"

    def site_chrome_profile(site_id: str, theme: str | None) -> dict[str, Any]:
        profile = profile_for_site(site_id) or profile_for_theme(str(theme or "")) or {}
        return {
            "layout": profile.get("layout") or "institutional",
            "mobileNav": profile.get("mobileNav")
            or [
                {"label": "首页", "path": "/"},
                {"label": "培养", "path": "/programs"},
                {"label": "课程", "path": "/courses"},
                {"label": "咨询", "path": "/contact"},
            ],
        }

    def site_payload(site: dict[str, Any], site_id: str, *, preview: bool = False) -> dict[str, Any]:
        pages = site.get("pages") or {}
        chrome = site_chrome_profile(site_id, site.get("theme"))
        payload = {
            **site,
            "media": media_map_for(site.get("siteId") or site_id, pages, preview=preview),
            "workspaceUrl": None if preview else approved_workspace_url(site),
            "navigation": showcase_nav(site.get("navigation") or [], settings.showcase_enabled),
            "layout": chrome["layout"],
            "mobileNav": chrome["mobileNav"],
            "youthGate": site_id == "youth-ai",
        }
        if preview:
            payload["preview"] = True
        return payload

    def start_oidc(request: Request, client_id: str, redirect_uri: str, return_to: str) -> RedirectResponse:
        binding = binding_or_404(request)
        verifier, challenge = pkce_pair()
        state = new_state()
        nonce = new_state()
        browser_id = secrets.token_urlsafe(24)
        store.save_login_state(
            state=state,
            nonce=nonce,
            code_verifier=verifier,
            client_id=client_id,
            redirect_uri=redirect_uri,
            return_to=return_to,
            expires_at=int(time.time()) + 600,
            host=binding.host,
            surface=binding.surface,
            browser_id=browser_id,
        )
        url = authorize_url(
            issuer=settings.auth_issuer,
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            nonce=nonce,
            challenge=challenge,
        )
        response = RedirectResponse(url, status_code=302)
        response.set_cookie(
            LOGIN_TXN_COOKIE,
            browser_id,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            max_age=600,
            path="/",
        )
        return response

    def safe_return_to(value: str | None) -> str:
        if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
            return "/workspace"
        if value.startswith("/api/") or value.startswith("/auth/"):
            return "/workspace"
        return value

    @app.middleware("http")
    async def security_and_host(request: Request, call_next):
        path = request.url.path
        incoming_request_id = (request.headers.get("x-request-id") or "").strip()
        if incoming_request_id and len(incoming_request_id) <= 64 and all(
            char.isalnum() or char in "._:-" for char in incoming_request_id
        ):
            request.state.request_id = incoming_request_id
        else:
            request.state.request_id = uuid.uuid4().hex
        if settings.app_env == "staging" and path not in {"/health", "/ready"}:
            provided = request.headers.get("x-portal-staging-token") or request.cookies.get("portal_staging_access") or ""
            expected_staging = settings.staging_access_token
            if (
                not expected_staging
                or not provided
                or len(provided) != len(expected_staging)
                or not secrets.compare_digest(provided, expected_staging)
            ):
                return JSONResponse({"detail": "staging access required"}, status_code=401)
        if path not in {"/health", "/ready"} and not path.startswith("/static/"):
            host = request_host(request)
            binding = store.binding_for_host(host)
            if not binding:
                return JSONResponse({"detail": "unknown host"}, status_code=404)
            single = settings.dev_single_host and host in SINGLE_HOSTS
            if not surface_allows(
                binding.surface,
                path,
                local_rp_enabled=settings.local_rp_enabled,
                single_host=single,
            ):
                return JSONResponse({"detail": "unknown host"}, status_code=404)
            request.state.binding = binding
            if settings.app_env not in ALLOWED_ENVS and binding.surface == "public":
                try:
                    assert_no_isolated_roots(conn, binding.site_id)
                except LegacyWriterError as exc:
                    return JSONResponse({"detail": exc.code}, status_code=exc.status_code, headers={"Cache-Control": "no-store"})
            if (
                binding.surface == "public"
                and request.method in {"GET", "HEAD"}
                and binding.redirect_policy == "canonical"
                and binding.canonical_origin
                and not path.startswith(("/api/", "/auth", "/admin", "/workspace", "/preview", "/media"))
            ):
                target_host = binding.canonical_origin.split("://", 1)[-1].split("/", 1)[0]
                if target_host and target_host != host:
                    query = allowed_marketing_query(request.url.query)
                    location = f"{binding.canonical_origin.rstrip('/')}{path}"
                    if query:
                        location = f"{location}?{query}"
                    return RedirectResponse(location, status_code=308)
            if (
                binding.surface == "public"
                and request.method in {"GET", "HEAD"}
                and not path.startswith(("/api/", "/auth", "/admin", "/workspace", "/preview", "/media"))
            ):
                # Controlled legacy-route redirect (知习行官网 V1.0): only after the old route is removed
                # from the published site and the new target route is published.
                legacy_target = website_redirect_target(binding.site_id, path)
                if legacy_target:
                    try:
                        normalized_source = normalize_route(path)
                    except ValueError:
                        normalized_source = None
                    published_site = store.published_site(binding.site_id, binding.locale) or {}
                    published_pages = published_site.get("pages") or {}
                    if normalized_source and normalized_source not in published_pages and legacy_target in published_pages:
                        query = allowed_marketing_query(request.url.query)
                        location = f"{legacy_target}?{query}" if query else legacy_target
                        return RedirectResponse(location, status_code=301)
        response = await call_next(request)
        response.headers.setdefault("X-Request-Id", request.state.request_id)
        for key, value in SECURITY_HEADERS.items():
            response.headers.setdefault(key, value)
        if (
            (path.startswith("/api/") and path not in {"/api/public/site", "/api/public/pages"})
            or path.startswith("/api/public/works")
            or path.startswith("/api/public/profiles")
            or path.startswith("/api/public/orgs")
            or path.startswith("/api/public/content")
            or path.startswith("/preview")
            or path.startswith("/admin")
            or path.startswith("/workspace")
        ):
            if "no-store" not in response.headers.get("Cache-Control", ""):
                response.headers["Cache-Control"] = "no-store"
        elif path in {"/api/public/site", "/api/public/pages"}:
            response.headers.setdefault(
                "Cache-Control",
                "public, max-age=60" if settings.app_env == "production" else "no-store",
            )
        if settings.app_env != "production":
            response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
        return response

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "portal"}

    @app.get("/ready")
    def ready():
        try:
            conn.execute("SELECT 1 FROM sites LIMIT 1").fetchone()
            if settings.app_env not in ALLOWED_ENVS:
                assert_no_isolated_roots(conn)
            directory.ping()
            catalog = load_catalog(settings)
        except Exception:
            return JSONResponse({"status": "not_ready"}, status_code=503)
        sources = {item.get("registrySource") for item in catalog}
        return {"status": "ready", "catalogSources": sorted(source for source in sources if source)}

    def _public_locale(binding, locale: str | None) -> str:
        if not locale:
            return binding.locale
        try:
            from .content_schema import validate_locale

            return validate_locale(locale)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/public/canonical")
    def public_canonical(request: Request, path: str = "/"):
        binding = binding_or_404(request)
        if binding.surface != "public":
            raise HTTPException(status_code=404, detail="unknown host")
        try:
            normalized = normalize_route(path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="invalid route") from exc
        location = None
        legacy_target = website_redirect_target(binding.site_id, normalized)
        legacy_applies = False
        if legacy_target and request.method in {"GET", "HEAD"}:
            published_site = store.published_site(binding.site_id, binding.locale) or {}
            published_pages = published_site.get("pages") or {}
            legacy_applies = normalized not in published_pages and legacy_target in published_pages
        if legacy_applies and legacy_target:
            # Next.js proxy calls this endpoint for every public document path; return the
            # post-migration target directly (on the canonical origin when one is configured).
            base = binding.canonical_origin or f"{settings.canonical_scheme}://{binding.host}"
            location = f"{base.rstrip('/')}{legacy_target}"
        elif (
            binding.redirect_policy == "canonical"
            and binding.canonical_origin
            and request.method in {"GET", "HEAD"}
        ):
            target_host = binding.canonical_origin.split("://", 1)[-1].split("/", 1)[0]
            if target_host and target_host != binding.host:
                location = f"{binding.canonical_origin.rstrip('/')}{normalized}"
        return JSONResponse({"location": location}, headers={"Cache-Control": "no-store"})

    @app.get("/api/public/talent-directory")
    def public_talent_directory(request: Request):
        binding = binding_or_404(request)
        if binding.site_id != "education" or binding.surface != "public":
            raise HTTPException(status_code=404, detail="unknown host")
        if settings.app_env not in ALLOWED_ENVS:
            try:
                assert_no_isolated_roots(conn)
            except LegacyWriterError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.code, headers={"Cache-Control": "no-store"}) from None
        items = store.list_published_talent_portals(scheme=settings.canonical_scheme)
        return JSONResponse({"items": items}, headers={"Cache-Control": "no-store"})

    @app.api_route("/api/public/site", methods=["GET", "HEAD"])
    def public_site(request: Request, locale: str | None = None):
        binding = binding_or_404(request)
        if binding.surface != "public" and not (settings.dev_single_host and binding.host in SINGLE_HOSTS):
            raise HTTPException(status_code=404, detail="unknown host")
        chosen = _public_locale(binding, locale)
        try:
            snapshot = read_public_snapshot(conn, binding.site_id, chosen, app_env=settings.app_env)
        except ActivationInvalid as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc
        if snapshot.get("writerMode") == ISOLATED_UNIFIED:
            cfg = snapshot["manifest"].get("siteConfig") or {}
            payload = {
                "siteId": binding.site_id,
                "locale": chosen,
                "theme": cfg.get("theme"),
                "navigation": showcase_nav(cfg.get("navigation") or [], settings.showcase_enabled),
                "brand": cfg.get("brand"),
                "icp": cfg.get("icp"),
                "copyright": cfg.get("copyright"),
                "defaultSeo": cfg.get("defaultSeo"),
                "schemaVersion": snapshot["manifest"].get("schemaVersion", 1),
                "revision": snapshot["generation"],
                "availableLocales": [chosen],
                "canonical": canonical_for(binding, "/"),
                "generation": snapshot["generation"],
                **site_chrome_profile(binding.site_id, cfg.get("theme")),
                "youthGate": binding.site_id == "youth-ai",
                "workspaceUrl": approved_workspace_url(snapshot["manifest"].get("siteConfig") or {}),
            }
            headers = {"Cache-Control": "no-store", "ETag": f'"portal-{binding.site_id}-{chosen}-g{snapshot["generation"]}-{snapshot["manifestDigest"][:16]}"'}
            if request.method == "HEAD":
                return Response(status_code=200, headers=headers)
            return JSONResponse(payload, headers=headers)
        site = cached_published_site(binding.site_id, chosen)
        if not site:
            raise HTTPException(status_code=404, detail="unpublished")
        locales = [
            item
            for item in ("zh-CN", "en-US")
            if cached_published_site(binding.site_id, item)
        ]
        payload = site_payload(site, binding.site_id)
        payload.update({"availableLocales": locales, "canonical": canonical_for(binding, "/")})
        cache = "public, max-age=60" if settings.app_env == "production" else "no-store"
        site_digest = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()[:16]
        etag = f'"portal-{binding.site_id}-{chosen}-r{site["revision"]}-{site_digest}"'
        headers = {"Cache-Control": cache, "ETag": etag}
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        if request.method == "HEAD":
            return Response(status_code=200, headers=headers)
        return JSONResponse(payload, headers=headers)

    @app.api_route("/api/public/pages", methods=["GET", "HEAD"])
    def public_page_payload(request: Request, route: str = "/", locale: str | None = None):
        binding = binding_or_404(request)
        if binding.surface != "public" and not (settings.dev_single_host and binding.host in SINGLE_HOSTS):
            raise HTTPException(status_code=404, detail="unknown host")
        try:
            normalized = normalize_route(route)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="invalid route") from exc
        chosen = _public_locale(binding, locale)
        try:
            snapshot = read_public_snapshot(conn, binding.site_id, chosen, app_env=settings.app_env)
        except ActivationInvalid as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc
        if snapshot.get("writerMode") == ISOLATED_UNIFIED:
            try:
                resolved = resolve_public_page(conn, snapshot, normalized)
            except ActivationInvalid as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc
            if not resolved:
                raise HTTPException(status_code=404, detail="page not found")
            cfg = resolved["siteConfig"]
            page = resolved["page"]
            page_media = media_map_for(binding.site_id, {normalized: page}, preview=False)
            dynamic = any(block.get("type") == "content_ref" for block in page.get("blocks") or [])
            cache = "no-store" if dynamic else ("public, max-age=60" if settings.app_env == "production" else "no-store")
            root_canonical = canonical_for(binding, "/")
            payload = {
                "siteId": binding.site_id,
                "locale": chosen,
                "revision": snapshot["generation"],
                "route": normalized,
                "page": page,
                "site": {
                    "brand": cfg.get("brand"),
                    "theme": cfg.get("theme"),
                    "navigation": showcase_nav(cfg.get("navigation") or [], settings.showcase_enabled),
                    "icp": cfg.get("icp"),
                    "copyright": cfg.get("copyright"),
                    "locale": chosen,
                    "workspaceUrl": approved_workspace_url(cfg),
                    "mobileNav": (profile_for_site(binding.site_id) or profile_for_theme(str(cfg.get("theme") or "")) or {}).get("mobileNav")
                    or [
                        {"label": "首页", "path": "/"},
                        {"label": "培养", "path": "/programs"},
                        {"label": "课程", "path": "/courses"},
                        {"label": "咨询", "path": "/contact"},
                    ],
                    "layout": (profile_for_site(binding.site_id) or profile_for_theme(str(cfg.get("theme") or "")) or {}).get("layout") or "institutional",
                    "youthGate": binding.site_id == "youth-ai",
                },
                "media": page_media,
                "canonical": canonical_for(binding, normalized),
                "languages": {chosen: root_canonical},
                "robots": "index,follow" if settings.app_env == "production" else "noindex,nofollow",
                "generation": snapshot["generation"],
            }
            representation = hashlib.sha256(
                json.dumps(
                    {"generation": snapshot["generation"], "manifestDigest": snapshot["manifestDigest"], "route": normalized, "page": page, "media": page_media},
                    ensure_ascii=False,
                    sort_keys=True,
                    default=str,
                ).encode("utf-8")
            ).hexdigest()[:16]
            etag = f'"portal-{binding.site_id}-{chosen}-g{snapshot["generation"]}-{snapshot["manifestDigest"][:12]}-{normalized.strip("/") or "home"}-{representation}"'
            headers = {"Cache-Control": cache, "ETag": etag}
            if not dynamic and cache != "no-store" and request.headers.get("if-none-match") == etag:
                return Response(status_code=304, headers=headers)
            if request.method == "HEAD":
                return Response(status_code=200, headers=headers)
            return JSONResponse(payload, headers=headers)
        site = cached_published_site(binding.site_id, chosen)
        if not site:
            raise HTTPException(status_code=404, detail="unpublished")
        typed = overlay_public_typed(content_store, binding.site_id, chosen, normalized) if settings.typed_overlay_enabled else None
        saw_ref = False
        if typed:
            page = {"seo": typed["seo"], "blocks": typed["blocks"], "schemaVersion": "portal.cms/v2"}
        elif normalized not in site["pages"]:
            raise HTTPException(status_code=404, detail="page not found")
        else:
            page = dict(site["pages"][normalized])
            page["blocks"], saw_ref = apply_content_refs(content_store, binding.site_id, chosen, list(page.get("blocks") or []))
        page_media = media_map_for(binding.site_id, {normalized: page}, preview=False)
        dynamic = bool(typed) or saw_ref or any(block.get("type") == "content_ref" for block in page.get("blocks") or []) or bool(page_media)
        cache = "no-store" if dynamic else (
            "public, max-age=60" if settings.app_env == "production" else "no-store"
        )
        root_canonical = canonical_for(binding, "/")
        languages = {
            item: (root_canonical if item == binding.locale else f"{root_canonical}?locale={item}")
            for item in ("zh-CN", "en-US")
            if cached_published_site(binding.site_id, item)
        }
        payload = {
            "siteId": binding.site_id,
            "locale": chosen,
            "revision": site["revision"],
            "route": normalized,
            "page": page,
            "site": {
                "brand": site.get("brand"),
                "theme": site.get("theme"),
                "navigation": showcase_nav(site.get("navigation") or [], settings.showcase_enabled),
                "icp": site.get("icp"),
                "copyright": site.get("copyright"),
                "locale": chosen,
                "workspaceUrl": approved_workspace_url(site),
                "mobileNav": (profile_for_site(binding.site_id) or profile_for_theme(str(site.get("theme") or "")) or {}).get("mobileNav")
                or [
                    {"label": "首页", "path": "/"},
                    {"label": "培养", "path": "/programs"},
                    {"label": "课程", "path": "/courses"},
                    {"label": "咨询", "path": "/contact"},
                ],
                "layout": (profile_for_site(binding.site_id) or profile_for_theme(str(site.get("theme") or "")) or {}).get("layout") or "institutional",
                "youthGate": binding.site_id == "youth-ai",
            },
            "media": page_media,
            "canonical": canonical_for(binding, normalized),
            "languages": languages,
            "robots": "index,follow" if settings.app_env == "production" else "noindex,nofollow",
        }
        if typed:
            payload["typed"] = typed["typed"]
            payload["page"]["typed"] = typed["typed"]
        content_version = content_store.projection_version(binding.site_id, chosen)
        representation = hashlib.sha256(
            json.dumps(
                {"revision": site["revision"], "contentVersion": content_version, "route": normalized, "page": page, "typed": typed, "media": page_media},
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            ).encode("utf-8")
        ).hexdigest()[:16]
        etag = f'"portal-{binding.site_id}-{chosen}-r{site["revision"]}-c{content_version[:8]}-{normalized.strip("/") or "home"}-{representation}"'
        headers = {"Cache-Control": cache, "ETag": etag}
        if not dynamic and request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        if request.method == "HEAD":
            return Response(status_code=200, headers=headers)
        return JSONResponse(payload, headers=headers)

    @app.post("/api/public/consult/recommendations")
    async def public_consultation(request: Request):
        """Deterministic fallback consultation over published portal projections only.

        No contact data is required or accepted; site/tenant/locale come from the trusted Host
        binding, never from the request body. Real AICourse recommendation remains blocked
        behind the source gate, so this bounded local fallback answers with consultOnly=true.
        """
        binding = binding_or_404(request)
        if binding.surface != "public" and not (settings.dev_single_host and binding.host in SINGLE_HOSTS):
            raise HTTPException(status_code=404, detail="unknown host")
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="invalid json") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=422, detail="object required")
        goal = sanitize_text(str(body.get("goal") or body.get("goalCode") or ""), max_length=120)
        if not goal:
            raise HTTPException(status_code=422, detail="goal required")
        audience = sanitize_text(str(body.get("audience") or body.get("levelCode") or ""), max_length=80)
        prerequisite = sanitize_text(str(body.get("prerequisite") or ""), max_length=80)
        available_hours = body.get("availableHours")
        if available_hours is not None:
            try:
                available_hours = float(available_hours)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail="availableHours invalid") from exc
        site_id = binding.site_id
        locale = binding.locale
        version = f"portal-fallback-v1:{site_id}:{locale}"
        try:
            course_items = content_store.published_bindings(site_id, locale, entity_type="course")
            program_items = content_store.published_bindings(site_id, locale, entity_type="program")
            items = [*course_items, *program_items]
        except Exception:
            return JSONResponse(
                {
                    "siteId": site_id,
                    "locale": locale,
                    "consultOnly": True,
                    "requiresContact": False,
                    "ruleVersion": version,
                    "uncertain": True,
                    "message": "不确定，建议咨询",
                    "candidates": [],
                    "degraded": True,
                },
                headers={"Cache-Control": "no-store"},
            )
        candidates: list[dict[str, Any]] = []
        meta: dict[str, dict[str, Any]] = {}
        for item in items:
            payload = item.get("payload") or {}
            entity_type = str(item.get("type") or "")
            slug = str(item.get("slug") or "")
            title = str(payload.get("title") or slug)
            summary = str(payload.get("description") or payload.get("outcome") or payload.get("summary") or "")
            prefix = "/courses/" if entity_type == "course" else "/programs/"
            candidates.append(
                {
                    "entityId": item["entityId"],
                    "type": entity_type,
                    "siteId": site_id,
                    "locale": locale,
                    "tenantId": binding.tenant_id,
                    "state": "published",
                    "revision": int(item.get("revision") or 0),
                    "title": title,
                    "summary": summary,
                    "hours": payload.get("hours"),
                    "audience": [str(payload.get("audience") or "")],
                    "tags": [entity_type, str(payload.get("direction") or "")],
                }
            )
            meta[item["entityId"]] = {"title": title, "publicPath": f"{prefix}{slug}"}
        try:
            published_rules = content_store.published_bindings(site_id, locale, entity_type="consult_rule")
        except Exception:
            published_rules = []
        rule_source = "fallback-generated"
        if published_rules:
            stored = published_rules[0].get("payload") or {}
            rule = {
                "version": str(stored.get("version") or version),
                "siteId": site_id,
                "locale": locale,
                "audience": stored.get("audience") or audience or "general",
                "goal": str(stored.get("goal") or goal),
                "prerequisites": stored.get("prerequisites") if isinstance(stored.get("prerequisites"), list) else ([prerequisite] if prerequisite else []),
                "publishedEntityRefs": stored.get("publishedEntityRefs") if isinstance(stored.get("publishedEntityRefs"), list) else [],
                "exclusions": stored.get("exclusions") if isinstance(stored.get("exclusions"), list) else [],
            }
            version = rule["version"]
            rule_source = "published-content"
        else:
            rule = {
                "version": version,
                "siteId": site_id,
                "locale": locale,
                "audience": audience or "general",
                "goal": goal,
                "prerequisites": [prerequisite] if prerequisite else [],
                "publishedEntityRefs": [{"entityId": item["entityId"], "revision": item["revision"]} for item in candidates],
                "exclusions": [],
            }
        result = recommend_consultation(
            rule,
            {
                "siteId": site_id,
                "locale": locale,
                "goal": goal,
                "audience": audience,
                "prerequisite": prerequisite,
                "availableHours": available_hours,
                "tenantId": binding.tenant_id,
            },
            candidates,
            limit=3,
        )
        reasons = {highlight["entityId"]: highlight["reason"] for highlight in result["highlights"]}
        output_candidates = []
        for ref in result["refs"]:
            info = meta.get(ref["entityId"], {})
            output_candidates.append(
                {
                    "entityId": ref["entityId"],
                    "revision": ref["revision"],
                    "title": info.get("title") or ref["entityId"],
                    "reason": reasons.get(ref["entityId"], f"已发布且匹配规则 {version}"),
                    "sourceRef": f"portal-content:{ref['entityId']}@{ref['revision']}",
                    "publicPath": info.get("publicPath") or "/contact",
                }
            )
        return JSONResponse(
            {
                "siteId": site_id,
                "locale": locale,
                "consultOnly": True,
                "requiresContact": False,
                "ruleVersion": result["ruleVersion"],
                "ruleSource": rule_source,
                "uncertain": result["uncertain"],
                "message": result["message"],
                "candidates": output_candidates,
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/media/{asset_id}")
    def public_media(request: Request, asset_id: str):
        binding = binding_or_404(request)
        if not ID_RE.fullmatch(asset_id):
            raise HTTPException(status_code=404, detail="media not found")
        row = store.get_media(binding.site_id, asset_id)
        if not row:
            raise HTTPException(status_code=404, detail="media not found")
        preview = request.query_params.get("preview") == "1"
        if preview:
            session, user = require_session(request)
            if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish")):
                raise HTTPException(status_code=403, detail="forbidden")
            require_site_permission(binding.site_id, user, session)
        elif row["approval_state"] != "approved":
            raise HTTPException(status_code=404, detail="media not found")
        if not preview:
            showcase_ref = conn.execute(
                "SELECT 1 FROM showcase_listings WHERE site_id = ? AND preview_media_id = ? LIMIT 1",
                (binding.site_id, asset_id),
            ).fetchone()
            if showcase_ref:
                try:
                    snapshot = read_public_snapshot(conn, binding.site_id, binding.locale, app_env=settings.app_env)
                except ActivationInvalid as exc:
                    raise HTTPException(status_code=exc.status_code, detail=exc.code, headers={"Cache-Control": "no-store"}) from exc
                page_media_ids: set[str] = set()
                if snapshot.get("writerMode") == ISOLATED_UNIFIED:
                    for entry in snapshot["manifest"].get("activeRoutes") or []:
                        try:
                            resolved = resolve_public_page(conn, snapshot, entry["route"])
                        except (ActivationInvalid, KeyError, TypeError):
                            continue
                        if resolved:
                            page_media_ids |= referenced_media_ids({entry["route"]: resolved["page"]})
                else:
                    site = cached_published_site(binding.site_id, binding.locale)
                    if site:
                        page_media_ids |= referenced_media_ids(site.get("pages") or {})
                showcase_source = getattr(app.state, "showcase_source", None) or build_source(settings)
                guard_showcase_preview_media(
                    conn,
                    settings,
                    binding,
                    asset_id,
                    source=showcase_source,
                    page_media_ids=page_media_ids,
                )
        base = (settings.data_dir / "media").resolve()
        target = (settings.data_dir / str(row["storage_path"])).resolve()
        mime = row["mime"]
        etag = f'"media-{row["sha256"]}"'
        width_param = request.query_params.get("w")
        if width_param is not None:
            try:
                variants = json.loads(row.get("variants") or "{}")
            except (TypeError, json.JSONDecodeError):
                variants = {}
            variant = variants.get(str(width_param)) if isinstance(variants, dict) else None
            if not isinstance(variant, dict) or not variant.get("path"):
                raise HTTPException(status_code=404, detail="media variant not found")
            target = (settings.data_dir / str(variant["path"])).resolve()
            mime = str(variant.get("mime") or "image/webp")
            etag = f'"media-{row["sha256"]}-{width_param}"'
        try:
            target.relative_to(base)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="media not found") from exc
        if not target.is_file():
            raise HTTPException(status_code=404, detail="media not found")
        fingerprint = str(row["sha256"])[:12]
        versioned = request.query_params.get("v") == fingerprint
        if preview:
            cache_control = "private, no-store"
        elif settings.app_env == "production" and versioned:
            cache_control = "public, max-age=31536000, immutable"
        elif settings.app_env == "production":
            cache_control = "public, max-age=300"
        else:
            cache_control = "no-store"
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"inline; filename=\"{asset_id}{target.suffix}\"",
            "Cache-Control": cache_control,
            "ETag": etag,
        }
        if preview or settings.app_env != "production":
            headers["X-Robots-Tag"] = "noindex, nofollow"
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        return FileResponse(target, media_type=mime, headers=headers)

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request, locale: str | None = None):
        binding = binding_or_404(request)
        if binding.surface == "workspace" and not (settings.dev_single_host and binding.host in SINGLE_HOSTS):
            return RedirectResponse("/workspace", status_code=302)
        if binding.surface == "admin" and not (settings.dev_single_host and binding.host in SINGLE_HOSTS):
            return RedirectResponse("/admin", status_code=302)
        return render_public(request, "/", locale=locale)

    @app.get("/sitemap.xml")
    def sitemap(request: Request, locale: str | None = None):
        binding = binding_or_404(request)
        chosen = _public_locale(binding, locale)
        site = cached_published_site(binding.site_id, chosen)
        if not site:
            raise HTTPException(status_code=404, detail="unpublished")
        published_locales = [
            alt for alt in ("zh-CN", "en-US") if cached_published_site(binding.site_id, alt)
        ]
        urls = []
        routes = list(site["pages"])
        if settings.showcase_enabled:
            try:
                allowed_showcase = showcase_listing_allowlist(conn, binding.site_id, chosen, app_env=settings.app_env)
            except (ActivationInvalid, LegacyWriterError) as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.code, headers={"Cache-Control": "no-store"}) from None
            routes.append("/works")
            listing_rows = conn.execute(
                "SELECT * FROM showcase_listings WHERE site_id = ? AND state = 'published'",
                (binding.site_id,),
            ).fetchall()
            source = getattr(app.state, "showcase_source", None) or build_source(settings)
            for listing in listing_rows:
                try:
                    public_showcase_projection(conn, listing, allowed=allowed_showcase, source=source)
                except HTTPException as exc:
                    if exc.status_code in {404, 503}:
                        continue
                    raise
                routes.append(f"/works/{listing['slug']}")
        if settings.typed_overlay_enabled:
            for extra in typed_sitemap_routes(content_store, binding.site_id, chosen):
                if extra not in routes:
                    routes.append(extra)
        for route in routes:
            loc = canonical_for(binding, route)
            if chosen != binding.locale:
                loc = f"{loc}?locale={chosen}"
            alts = []
            for alt in published_locales:
                href = canonical_for(binding, route)
                if alt != binding.locale:
                    href = f"{href}?locale={alt}"
                alts.append(
                    f'<xhtml:link rel="alternate" hreflang="{alt}" href="{escape(href)}"/>'
                )
            urls.append(f"<url><loc>{escape(loc)}</loc>{''.join(alts)}</url>")
        body = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:xhtml="http://www.w3.org/1999/xhtml">'
            f"{''.join(urls)}</urlset>"
        )
        return Response(content=body, media_type="application/xml", headers={"Cache-Control": "no-store"})

    @app.get("/robots.txt")
    def robots(request: Request):
        binding_or_404(request)
        sitemap_url = canonical_for(store.binding_for_host(request_host(request)), "/sitemap.xml")
        disallow = "Disallow: /preview\nDisallow: /admin\nDisallow: /workspace\n"
        index = "Allow: /\n" if settings.app_env == "production" else "Disallow: /\n"
        return Response(
            content=f"User-agent: *\n{index}{disallow}Sitemap: {sitemap_url}\n",
            media_type="text/plain",
            headers={"Cache-Control": "no-store"},
        )

    def render_public(request: Request, route: str, *, preview: bool = False, locale: str | None = None):
        if not settings.jinja_fallback:
            raise HTTPException(status_code=404, detail="frontend served separately")
        binding = binding_or_404(request)
        if preview:
            session, user = require_perm(request, "site.draft")
            require_site_permission(binding.site_id, user, session)
            chosen = _public_locale(binding, locale)
            site = store.draft_site(binding.site_id, chosen) or cached_published_site(binding.site_id, chosen)
        else:
            if binding.surface != "public" and route not in {"/workspace", "/admin"}:
                if binding.surface in {"workspace", "admin"} and not (
                    settings.dev_single_host and binding.host in SINGLE_HOSTS
                ):
                    raise HTTPException(status_code=404, detail="not a public surface")
            chosen = _public_locale(binding, locale)
            try:
                snapshot = read_public_snapshot(conn, binding.site_id, chosen, app_env=settings.app_env)
            except ActivationInvalid as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
            if snapshot.get("writerMode") == ISOLATED_UNIFIED:
                # Next.js public payload endpoints own unified rendering; no legacy fallback.
                raise HTTPException(status_code=503, detail="unified_jinja_unavailable", headers={"Cache-Control": "no-store"})
            site = cached_published_site(binding.site_id, chosen)
        if not site or route not in site["pages"]:
            raise HTTPException(status_code=404, detail="page not found")
        page = site["pages"][route]
        session = current_session(request)
        response = templates.TemplateResponse(
            request,
            "public.html",
            {
                "site": site,
                "page": page,
                "session": session,
                "canonical": canonical_for(binding, route),
                "preview": preview,
                "media": media_map_for(binding.site_id, {route: page}, preview=preview),
            },
        )
        if preview:
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
            response.headers["Cache-Control"] = "no-store"
        return response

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
        redirect_uri = f"{public_origin(request)}/auth/callback"
        return start_oidc(request, "portal-bff", redirect_uri, safe_return_to(return_to))

    @app.get("/auth/callback")
    def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
        if error or not code or not state:
            raise HTTPException(status_code=400, detail="invalid callback")
        saved = store.consume_login_state(
            state,
            browser_id=request.cookies.get(LOGIN_TXN_COOKIE),
            host=request_host(request),
            client_id="portal-bff",
        )
        if not saved:
            raise HTTPException(status_code=400, detail="invalid state")
        try:
            token = exchange_code(
                issuer=settings.auth_issuer,
                client_id="portal-bff",
                client_secret=load_client_secret(settings, "portal-bff"),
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
        except Exception as exc:
            raise HTTPException(status_code=400, detail="invalid callback") from exc
        if info["sub"] != claims["sub"]:
            raise HTTPException(status_code=400, detail="subject mismatch")
        user = identity_user(info["sub"], sid=info.get("sid"), fresh=True)
        if not user:
            raise HTTPException(status_code=403, detail="user not provisioned")
        if not info.get("sid") or user.get("authSessionActive") is False:
            raise HTTPException(status_code=401, detail="identity session ended")
        organization_id = user["organizations"][0]["organization_id"]
        binding = binding_or_404(request)
        session_id = store.create_session(
            subject_id=user["subjectId"],
            tenant_id=user["tenantId"],
            organization_id=organization_id,
            id_token=token.get("id_token"),
            issuer=settings.auth_issuer,
            sid=info.get("sid"),
            surface=binding.surface,
            host=request_host(request),
            client_id="portal-bff",
        )
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource="session", action="login")
        response = RedirectResponse(saved["return_to"], status_code=302)
        set_session_cookie(response, session_id, request)
        response.delete_cookie(LOGIN_TXN_COOKIE, path="/")
        return response

    @app.post("/auth/logout")
    async def logout(request: Request):
        session = current_session(request)
        form_token = None
        content_type = request.headers.get("content-type") or ""
        if "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
            form_token = (dict(await request.form())).get("csrf_token")
        if session:
            try:
                await verify_write_request(request, session, form_token=form_token)
            except HTTPException as exc:
                write_audit(
                    conn,
                    actor=session["subject_id"],
                    tenant_id=session["tenant_id"],
                    resource="session",
                    action="logout_denied",
                    detail=json.dumps(
                        {"reason": str(exc.detail)[:200], "decisionVersion": DECISION_VERSION},
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    trace_id=request_id(request),
                )
                raise
        cookie = session_cookie_name(request)
        store.revoke_session(request.cookies.get(cookie))
        origin = public_origin(request)
        response = RedirectResponse(
            f"{settings.auth_issuer}/oauth/logout?client_id=portal-bff&scope=account&post_logout_redirect_uri={origin}/",
            status_code=302,
        )
        response.delete_cookie(cookie, path="/")
        return response

    @app.get("/api/csrf")
    def csrf(request: Request):
        session, _user = require_session(request)
        return {"csrfToken": session["csrf_token"]}

    @app.get("/api/me")
    def me(request: Request):
        session, user = require_session(request)
        ctx = resolve_access_context(settings, user, session)
        entitlements = sorted(ctx.entitlements)
        return {
            "sub": user["subjectId"],
            "displayName": user["displayName"],
            "tenantId": user["tenantId"],
            "organizationId": session["organization_id"],
            "organizations": user["organizations"],
            "roles": user["roles"],
            "entitlements": entitlements,
            "effectiveEntitlements": entitlements,
            "entitlementState": ctx.entitlement_error or "active",
            "csrfToken": session["csrf_token"],
            "requestAccessUrl": request_access_url(),
            "decisionVersion": DECISION_VERSION,
        }

    @app.post("/api/org/switch")
    async def switch_org(request: Request, organization_id: str = Form(...), csrf_token: str | None = Form(None)):
        session, user = require_session(request, fresh=True)
        try:
            await verify_write_request(request, session, form_token=csrf_token)
        except HTTPException as exc:
            audit_security_denial(
                actor=user["subjectId"],
                tenant_id=user["tenantId"],
                resource=organization_id or "organization",
                action="org_switch_denied",
                reason=str(exc.detail),
                request=request,
                organization_id=session["organization_id"],
            )
            raise
        org, active = membership_org(user, organization_id)
        if not org or not active:
            audit_security_denial(
                actor=user["subjectId"],
                tenant_id=user["tenantId"],
                resource=organization_id or "organization",
                action="org_switch_denied",
                reason="organization unauthorized",
                request=request,
                organization_id=session["organization_id"],
            )
            raise HTTPException(status_code=403, detail="organization unauthorized")
        new_session_id = store.rotate_session(
            session["session_id"],
            organization_id,
            audit={
                "actor": user["subjectId"],
                "tenant_id": user["tenantId"],
                "resource": organization_id,
                "action": "org_switch",
                "detail": json.dumps(
                    {
                        "fromOrganizationId": session["organization_id"],
                        "toOrganizationId": organization_id,
                        "decisionVersion": DECISION_VERSION,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                "trace_id": request_id(request),
            },
        )
        if not new_session_id:
            audit_security_denial(
                actor=user["subjectId"],
                tenant_id=user["tenantId"],
                resource=organization_id,
                action="org_switch_denied",
                reason="session rotation conflict",
                request=request,
                organization_id=session["organization_id"],
            )
            raise HTTPException(status_code=401, detail="session rotated")
        response = RedirectResponse("/workspace", status_code=302)
        set_session_cookie(response, new_session_id, request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/workspace", response_class=HTMLResponse)
    def workspace(request: Request):
        binding_or_404(request)
        try:
            session, user = require_session(request)
        except HTTPException as exc:
            if exc.status_code == 401:
                return RedirectResponse("/auth/login?return_to=/workspace", status_code=302)
            raise
        access = build_workspace_access(settings, user, session)
        recent = store.recent_launches(user["subjectId"], session["organization_id"])
        allowed_ids = {item["productId"] for item in access.discovery if item["appStatus"] == "allowed"}
        recent = [item for item in recent if item["product_id"] in allowed_ids]
        me_payload = {
            "displayName": user["displayName"],
            "tenantId": user["tenantId"],
            "organizationId": session["organization_id"],
            "organizations": user["organizations"],
            "csrfToken": session["csrf_token"],
            "requestAccessUrl": request_access_url(),
            "decisionVersion": DECISION_VERSION,
        }
        return templates.TemplateResponse(
            request,
            "workspace.html",
            {"me": me_payload, "apps": access.apps, "discovery": access.discovery, "recent": recent},
        )

    @app.get("/api/apps")
    def list_apps(request: Request):
        session, user = require_session(request)
        access = build_workspace_access(settings, user, session)
        allowed_ids = {item["productId"] for item in access.discovery if item["appStatus"] == "allowed"}
        recent = [
            item
            for item in store.recent_launches(user["subjectId"], session["organization_id"])
            if item["product_id"] in allowed_ids
        ]
        return {
            "organizationId": session["organization_id"],
            "apps": access.apps,
            "discovery": access.discovery,
            "recent": recent,
            "entitlements": access.entitlements,
            "entitlementState": access.context.entitlement_error or "active",
            "requestAccessUrl": request_access_url(),
            "decisionVersion": DECISION_VERSION,
        }

    @app.post("/api/apps/{product_id}/launch")
    async def launch_app(request: Request, product_id: str):
        session, user = require_session(request, fresh=True)
        try:
            await verify_write_request(request, session)
        except HTTPException as exc:
            audit_security_denial(
                actor=user["subjectId"],
                tenant_id=user["tenantId"],
                resource=product_id or "product",
                action="launch_denied",
                reason=str(exc.detail),
                request=request,
                organization_id=session["organization_id"],
            )
            raise
        product = product_by_id(settings, product_id)
        if not product:
            audit_security_denial(
                actor=user["subjectId"],
                tenant_id=user["tenantId"],
                resource=product_id or "product",
                action="launch_denied",
                reason="unknown product",
                request=request,
                organization_id=session["organization_id"],
            )
            raise HTTPException(status_code=403, detail="no product entitlement")
        status, decision = authorize_launch(settings, user, session, product)
        if status != 200 or decision.get("appStatus") != "allowed" or not decision.get("launchUrl"):
            reason = decision.get("reason") or "launch denied"
            audit_security_denial(
                actor=user["subjectId"],
                tenant_id=user["tenantId"],
                resource=product_id,
                action="launch_denied",
                reason=reason,
                request=request,
                organization_id=session["organization_id"],
            )
            detail = "no product entitlement" if status == 403 and decision.get("appStatus") == "not_entitled" else reason
            raise HTTPException(status_code=status if status in {401, 403, 503} else 403, detail=detail)
        store.record_launch(
            user["subjectId"],
            session["organization_id"],
            product_id,
            audit={
                "actor": user["subjectId"],
                "tenant_id": user["tenantId"],
                "resource": product_id,
                "action": "launch",
                "trace_id": request_id(request),
            },
        )
        accept = request.headers.get("accept") or ""
        if "text/html" in accept:
            return RedirectResponse(decision["launchUrl"], status_code=302)
        return {
            "launchUrl": decision["launchUrl"],
            "appStatus": "allowed",
            "reason": "",
            "decisionVersion": DECISION_VERSION,
        }

    def _growth_now_iso() -> str:
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).isoformat()

    async def growth_prepare(request: Request, method: str, *, read_body: bool = False):
        if method in {"GET", "HEAD"}:
            session, user = require_session(request)
        else:
            session, user = require_session(request, fresh=True)
            try:
                await verify_write_request(request, session)
            except HTTPException as exc:
                audit_security_denial(
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource="growth",
                    action="growth_denied",
                    reason=str(exc.detail),
                    request=request,
                    organization_id=session["organization_id"],
                )
                raise
        scope = scope_from_session(settings, user, session)
        payload: dict[str, Any] | None = None
        if read_body:
            raw = await request.body()
            if len(raw) > MAX_GROWTH_BODY_BYTES:
                raise HTTPException(status_code=413, detail="request body too large")
            if raw:
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise HTTPException(status_code=400, detail="invalid JSON body") from exc
                if not isinstance(parsed, dict):
                    raise HTTPException(status_code=400, detail="JSON object required")
                payload = parsed
        return session, user, scope, payload

    def growth_source(request: Request, user: dict[str, Any], scope, method: str, remote_path: str, *,
                      payload: dict[str, Any] | None = None, if_match: str | None = None,
                      idempotency_key: str | None = None):
        try:
            return app.state.growth_source.request(
                method,
                remote_path,
                scope,
                body=payload,
                if_match=if_match,
                idempotency_key=idempotency_key,
            )
        except GrowthSourceDenied as exc:
            audit_security_denial(
                actor=user["subjectId"],
                tenant_id=user["tenantId"],
                resource="growth",
                action="growth_denied",
                reason="growth source denied",
                request=request,
                organization_id=scope.org,
            )
            raise HTTPException(status_code=403, detail="growth source denied") from exc
        except (GrowthSourceUnavailable, ValueError, TypeError) as exc:
            raise HTTPException(status_code=503, detail="growth source unavailable") from exc

    def growth_require(result, *, expect_items: bool = False) -> dict[str, Any]:
        if result.status in {200, 201}:
            try:
                return validate_growth_response(result.status, result.body, expect_items=expect_items)
            except (GrowthSourceUnavailable, ValueError, TypeError) as exc:
                raise HTTPException(status_code=503, detail="growth source unavailable") from exc
        detail = growth_error_detail(result.body) or "growth source unavailable"
        status = result.status if result.status in {400, 403, 404, 409, 412, 422, 428} else 503
        if status == 503:
            detail = "growth source unavailable"
        raise HTTPException(status_code=status, detail=detail)

    def growth_error_detail(payload: Any) -> str:
        if isinstance(payload, dict):
            detail = payload.get("detail")
            if isinstance(detail, str):
                return detail[:240]
        return ""

    def growth_profile_default() -> dict[str, Any]:
        return {
            "id": None,
            "exists": False,
            "life_stage": "UNSPECIFIED",
            "interests": [],
            "self_reported_abilities": [],
            "constraints": [],
            "target_countries": [],
            "target_majors": [],
            "birth_year": None,
            "is_minor": None,
            "guardian_required": True,
            "growth_subject_ref": None,
            "skill_tags": [],
            "target_roles": [],
            "matching_consent": False,
            "version": 0,
            "created_at": None,
            "updated_at": None,
        }

    def growth_profile_completion(profile: dict[str, Any]) -> float:
        sections = [
            str(profile.get("life_stage") or "UNSPECIFIED") != "UNSPECIFIED",
            bool(profile.get("interests")),
            bool(profile.get("self_reported_abilities")),
            bool(profile.get("constraints")),
            bool(profile.get("target_countries")),
            bool(profile.get("target_majors")),
            profile.get("birth_year") is not None,
        ]
        return round(sum(1 for item in sections if item) / len(sections), 2)

    def growth_plan_progress(plan: dict[str, Any]) -> dict[str, int]:
        actions = plan.get("actions") if isinstance(plan.get("actions"), list) else []
        done = sum(1 for action in actions if isinstance(action, dict) and action.get("state") == "COMPLETED")
        total = len(actions)
        return {"actions_total": total, "actions_completed": done, "completion": round(done / total, 2) if total else 0.0}

    def growth_sync_status(capabilities: dict[str, Any]) -> dict[str, str]:
        providers = capabilities.get("providers") if isinstance(capabilities.get("providers"), dict) else {}
        def provider_state(name: str) -> str:
            item = providers.get(name) if isinstance(providers.get(name), dict) else {}
            status = str(item.get("status") or "NOT_CONFIGURED")
            if status == "NOT_CONFIGURED":
                return "not_connected"
            if status.endswith("UNVERIFIED"):
                return "unverified"
            return "ok"
        advisory = capabilities.get("advisory") if isinstance(capabilities.get("advisory"), dict) else {}
        return {
            "career": "ok",
            "aicourse": provider_state("aicourse"),
            "deeptutor": provider_state("deeptutor"),
            "assessment": provider_state("assessment"),
            "advisory": "available" if advisory.get("available") is True else "manual_only",
        }

    def growth_timeline_items(goals: list[dict[str, Any]], plans: list[dict[str, Any]], evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for goal in goals:
            if not isinstance(goal, dict):
                continue
            items.append({
                "id": f"goal:{goal.get('id')}",
                "source": "career",
                "type": "goal",
                "title": str(goal.get("title") or ""),
                "detail": f"目标类型 {goal.get('kind') or ''} · 状态 {goal.get('status') or ''}",
                "source_ref": str(goal.get("id") or ""),
                "occurred_at": goal.get("updated_at") or goal.get("created_at"),
                "verification_status": "self_reported",
                "verified": False,
            })
        for plan in plans:
            if not isinstance(plan, dict):
                continue
            items.append({
                "id": f"plan:{plan.get('id')}",
                "source": "career",
                "type": "plan",
                "title": str(plan.get("title") or ""),
                "detail": f"计划状态 {plan.get('state') or ''} · 最新修订 {plan.get('latest_revision_status') or 'none'}",
                "source_ref": str(plan.get("id") or ""),
                "occurred_at": plan.get("updated_at") or plan.get("created_at"),
                "verification_status": "self_reported",
                "verified": False,
            })
            actions = plan.get("actions") if isinstance(plan.get("actions"), list) else []
            for action in actions:
                if not isinstance(action, dict):
                    continue
                items.append({
                    "id": f"action:{action.get('id')}",
                    "source": "career",
                    "type": "action",
                    "title": str(action.get("title") or ""),
                    "detail": f"行动类型 {action.get('kind') or ''} · 状态 {action.get('state') or ''}",
                    "source_ref": str(action.get("id") or ""),
                    "occurred_at": action.get("updated_at"),
                    "verification_status": "self_reported",
                    "verified": False,
                })
        for item in evidence:
            if not isinstance(item, dict):
                continue
            items.append({
                "id": f"evidence:{item.get('id')}",
                "source": str(item.get("source") or "career"),
                "type": str(item.get("evidence_type") or "UNVERIFIED"),
                "title": f"能力证据 · {item.get('evidence_type') or item.get('evidence_kind') or 'UNVERIFIED'}",
                "detail": f"状态 {item.get('status') or ''} · 质量 {item.get('quality') or ''}",
                "source_ref": str(item.get("source_ref") or ""),
                "occurred_at": item.get("observed_at"),
                "verification_status": str(item.get("evidence_type") or "UNVERIFIED").lower(),
                "verified": item.get("official_certification") is True,
            })
        items.sort(key=lambda entry: str(entry.get("occurred_at") or ""), reverse=True)
        return items

    async def growth_proxy(request: Request, method: str, remote_path: str, *, read_body: bool = False,
                           expect_items: bool = False, extra_scope: bool = False):
        _session, user, scope, payload = await growth_prepare(request, method, read_body=read_body)
        result = growth_source(
            request,
            user,
            scope,
            method,
            remote_path,
            payload=payload,
            if_match=request.headers.get("if-match"),
            idempotency_key=request.headers.get("idempotency-key"),
        )
        if result.status in {200, 201}:
            try:
                data = validate_growth_response(result.status, result.body, expect_items=expect_items)
            except (GrowthSourceUnavailable, ValueError, TypeError):
                return JSONResponse({"detail": "growth source unavailable"}, status_code=503, headers={"Cache-Control": "no-store"})
        else:
            if result.status not in {400, 403, 404, 409, 412, 422, 428}:
                return JSONResponse({"detail": "growth source unavailable"}, status_code=503, headers={"Cache-Control": "no-store"})
            data = result.body if isinstance(result.body, dict) else {"detail": "growth source unavailable"}
        headers = {"Cache-Control": "no-store"}
        if result.headers.get("ETag"):
            headers["ETag"] = result.headers["ETag"]
        if extra_scope and result.status in {200, 201} and isinstance(data, dict):
            data = {
                **data,
                "organizationId": scope.org,
                "projectionVersion": GROWTH_PROJECTION_VERSION,
                "requestId": request_id(request),
            }
        return JSONResponse(data, status_code=result.status, headers=headers)

    def growth_profile_result(request: Request, user: dict[str, Any], scope, result) -> JSONResponse:
        headers = {"Cache-Control": "no-store"}
        if result.status == 404:
            data = {**growth_profile_default(), "organizationId": scope.org, "projectionVersion": GROWTH_PROJECTION_VERSION, "requestId": request_id(request)}
            return JSONResponse(data, status_code=200, headers=headers)
        if result.status in {200, 201}:
            try:
                data = validate_growth_response(result.status, result.body)
            except (GrowthSourceUnavailable, ValueError, TypeError):
                return JSONResponse({"detail": "growth source unavailable"}, status_code=503, headers=headers)
            if isinstance(data, dict):
                data = {**data, "exists": True}
            if result.headers.get("ETag"):
                headers["ETag"] = result.headers["ETag"]
            return JSONResponse(data, status_code=result.status, headers=headers)
        detail = growth_error_detail(result.body) or "growth source unavailable"
        status = result.status if result.status in {400, 403, 404, 409, 412, 422, 428} else 503
        if status == 503:
            detail = "growth source unavailable"
        return JSONResponse({"detail": detail}, status_code=status, headers=headers)

    @app.get("/api/me/growth/overview")
    async def growth_overview(request: Request):
        _session, user, scope, _payload = await growth_prepare(request, "GET")
        profile_r = growth_source(request, user, scope, "GET", "/v1/growth/profile")
        profile = growth_profile_default()
        if profile_r.status == 200:
            try:
                profile = validate_growth_response(200, profile_r.body)
            except (GrowthSourceUnavailable, ValueError, TypeError) as exc:
                raise HTTPException(status_code=503, detail="growth source unavailable") from exc
        elif profile_r.status != 404:
            growth_require(profile_r)
        goals = growth_require(growth_source(request, user, scope, "GET", "/v1/growth/goals"), expect_items=True)
        plans = growth_require(growth_source(request, user, scope, "GET", "/v1/growth/plans"), expect_items=True)
        evidence = growth_require(growth_source(request, user, scope, "GET", "/v1/growth/evidence"), expect_items=True)
        caps = growth_require(growth_source(request, user, scope, "GET", "/v1/growth/capabilities"))
        goal_items = [item for item in goals.get("items", []) if isinstance(item, dict)]
        plan_items = []
        for plan in plans.get("items", []):
            if isinstance(plan, dict):
                plan_items.append({**plan, "progress": growth_plan_progress(plan)})
        evidence_items = [item for item in evidence.get("items", []) if isinstance(item, dict)]
        active_goals = [goal for goal in goal_items if goal.get("status") == "ACTIVE"]
        active_plans = [plan for plan in plan_items if plan.get("state") in {"PROPOSED", "ACTIVE", "PAUSED"}]
        pending = []
        for plan in active_plans:
            for action in plan.get("actions") or []:
                if isinstance(action, dict) and action.get("state") in {"PROPOSED", "READY", "IN_PROGRESS"}:
                    pending.append({
                        "plan_id": plan.get("id"),
                        "plan_title": plan.get("title"),
                        "action_id": action.get("id"),
                        "title": action.get("title"),
                        "details": action.get("details") or "",
                        "kind": action.get("kind"),
                        "provider": action.get("provider"),
                        "state": action.get("state"),
                        "due_date": action.get("due_date"),
                        "check_in": action.get("check_in"),
                        "version": action.get("version"),
                    })
        pending.sort(key=lambda item: (item.get("due_date") is None, str(item.get("due_date") or ""), str(item.get("plan_id") or ""), str(item.get("action_id") or "")))
        timeline = growth_timeline_items(goal_items, plan_items, evidence_items)
        if settings.showcase_enabled:
            timeline.extend(
                showcase_lifecycle_events(
                    conn,
                    subject_id=user["subjectId"],
                    tenant_id=user["tenantId"],
                    limit=30,
                )
            )
            timeline.sort(key=lambda entry: str(entry.get("occurred_at") or ""), reverse=True)
        official = sum(1 for item in evidence_items if item.get("official_certification") is True)
        self_reported = sum(1 for item in evidence_items if item.get("evidence_kind") == "SELF_REPORTED" or item.get("evidence_type") == "SELF_REPORTED")
        payload = {
            "schema": "portal.growth-overview/v2",
            "organizationId": scope.org,
            "projectionVersion": GROWTH_PROJECTION_VERSION,
            "requestId": request_id(request),
            "generated_at": _growth_now_iso(),
            "profile_completion": growth_profile_completion(profile),
            "profile": {**profile, "exists": profile_r.status == 200},
            "active_goals": active_goals,
            "active_plans": active_plans,
            "pending_actions": pending[:5],
            "recent_events": timeline[:15],
            "evidence_summary": {
                "total": len(evidence_items),
                "self_reported": self_reported,
                "official": official,
                "available": sum(1 for item in evidence_items if item.get("status") == "AVAILABLE"),
            },
            "sync_status": growth_sync_status(caps),
            "capabilities": caps,
            "policy": {"isolated_development": True, "no_second_authority_in_portal": True, "source_failure_is_not_zero_progress": True},
        }
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.get("/api/me/growth/profile")
    async def growth_profile(request: Request):
        _session, user, scope, _payload = await growth_prepare(request, "GET")
        result = growth_source(request, user, scope, "GET", "/v1/growth/profile")
        return growth_profile_result(request, user, scope, result)

    @app.patch("/api/me/growth/profile")
    async def growth_profile_update(request: Request):
        _session, user, scope, payload = await growth_prepare(request, "PATCH", read_body=True)
        result = growth_source(request, user, scope, "PATCH", "/v1/growth/profile", payload=payload, if_match=request.headers.get("if-match"))
        return growth_profile_result(request, user, scope, result)

    @app.get("/api/me/growth/goals")
    async def growth_goals(request: Request):
        return await growth_proxy(request, "GET", "/v1/growth/goals", expect_items=True)

    @app.post("/api/me/growth/goals")
    async def growth_goal_create(request: Request):
        return await growth_proxy(request, "POST", "/v1/growth/goals", read_body=True)

    @app.patch("/api/me/growth/goals/{goal_id}")
    async def growth_goal_update(request: Request, goal_id: uuid.UUID):
        return await growth_proxy(request, "PATCH", f"/v1/growth/goals/{goal_id}", read_body=True)

    @app.get("/api/me/growth/plans")
    async def growth_plans(request: Request):
        return await growth_proxy(request, "GET", "/v1/growth/plans", expect_items=True)

    @app.post("/api/me/growth/plans")
    async def growth_plan_create(request: Request):
        return await growth_proxy(request, "POST", "/v1/growth/plans", read_body=True)

    @app.get("/api/me/growth/plans/{plan_id}")
    async def growth_plan_detail(request: Request, plan_id: uuid.UUID):
        return await growth_proxy(request, "GET", f"/v1/growth/plans/{plan_id}")

    @app.post("/api/me/growth/plans/{plan_id}/revisions")
    async def growth_plan_revision_create(request: Request, plan_id: uuid.UUID):
        return await growth_proxy(request, "POST", f"/v1/growth/plans/{plan_id}/revisions", read_body=True)

    @app.post("/api/me/growth/revisions/{revision_id}/submit")
    async def growth_revision_submit(request: Request, revision_id: uuid.UUID):
        return await growth_proxy(request, "POST", f"/v1/growth/revisions/{revision_id}/submit")

    @app.post("/api/me/growth/revisions/{revision_id}/accept")
    async def growth_revision_accept(request: Request, revision_id: uuid.UUID):
        return await growth_proxy(request, "POST", f"/v1/growth/revisions/{revision_id}/accept")

    @app.post("/api/me/growth/revisions/{revision_id}/reject")
    async def growth_revision_reject(request: Request, revision_id: uuid.UUID):
        note = request.query_params.get("note")
        remote = f"/v1/growth/revisions/{revision_id}/reject"
        if note:
            remote = f"{remote}?{urlencode({'note': note[:500]})}"
        return await growth_proxy(request, "POST", remote)

    @app.patch("/api/me/growth/actions/{action_id}")
    async def growth_action_update(request: Request, action_id: uuid.UUID):
        return await growth_proxy(request, "PATCH", f"/v1/growth/actions/{action_id}", read_body=True)

    @app.get("/api/me/growth/actions/{action_id}/bindings")
    async def growth_action_bindings(request: Request, action_id: uuid.UUID):
        return await growth_proxy(request, "GET", f"/v1/growth/actions/{action_id}/bindings", expect_items=True)

    @app.post("/api/me/growth/actions/{action_id}/bindings")
    async def growth_action_bind(request: Request, action_id: uuid.UUID):
        return await growth_proxy(request, "POST", f"/v1/growth/actions/{action_id}/bindings", read_body=True)

    @app.get("/api/me/growth/timeline")
    async def growth_timeline(request: Request):
        _session, user, scope, _payload = await growth_prepare(request, "GET")
        goals = growth_require(growth_source(request, user, scope, "GET", "/v1/growth/goals"), expect_items=True)
        plans = growth_require(growth_source(request, user, scope, "GET", "/v1/growth/plans"), expect_items=True)
        evidence = growth_require(growth_source(request, user, scope, "GET", "/v1/growth/evidence"), expect_items=True)
        caps = growth_require(growth_source(request, user, scope, "GET", "/v1/growth/capabilities"))
        items = growth_timeline_items(
            [item for item in goals.get("items", []) if isinstance(item, dict)],
            [item for item in plans.get("items", []) if isinstance(item, dict)],
            [item for item in evidence.get("items", []) if isinstance(item, dict)],
        )
        if settings.showcase_enabled:
            items.extend(
                showcase_lifecycle_events(
                    conn,
                    subject_id=user["subjectId"],
                    tenant_id=user["tenantId"],
                    limit=30,
                )
            )
            items.sort(key=lambda entry: str(entry.get("occurred_at") or ""), reverse=True)
        payload = {
            "generated_at": _growth_now_iso(),
            "items": items[:80],
            "next_cursor": None,
            "source_status": growth_sync_status(caps),
            "organizationId": scope.org,
            "projectionVersion": GROWTH_PROJECTION_VERSION,
            "requestId": request_id(request),
        }
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.get("/api/me/growth/evidence")
    async def growth_evidence(request: Request):
        return await growth_proxy(request, "GET", "/v1/growth/evidence", expect_items=True, extra_scope=True)

    @app.get("/api/me/growth/grants")
    async def growth_grants(request: Request):
        return await growth_proxy(request, "GET", "/v1/growth/grants", expect_items=True)

    @app.post("/api/me/growth/grants")
    async def growth_grant_create(request: Request):
        return await growth_proxy(request, "POST", "/v1/growth/grants", read_body=True)

    @app.post("/api/me/growth/grants/{grant_id}/revoke")
    async def growth_grant_revoke(request: Request, grant_id: uuid.UUID):
        return await growth_proxy(request, "POST", f"/v1/growth/grants/{grant_id}/revoke")

    @app.get("/api/my-services")
    def my_services(request: Request):
        """Read-only service projection for the current verified scope (R4-05 T04)."""
        session, user = require_session(request, fresh=True)
        scope = scope_from_session(settings, user, session)
        try:
            raw = app.state.service_source.list_services(scope)
            projection = validate_services_projection(raw, scope)
        except ServiceSourceDenied as exc:
            audit_security_denial(
                actor=user["subjectId"],
                tenant_id=user["tenantId"],
                resource="my-services",
                action="my_services_denied",
                reason="service source denied",
                request=request,
                organization_id=scope.org,
            )
            raise HTTPException(status_code=403, detail="service source denied") from exc
        except (ServiceSourceUnavailable, ValueError, TypeError) as exc:
            raise HTTPException(status_code=503, detail="service source unavailable") from exc
        return {
            **projection,
            "organizationId": scope.org,
            "projectionVersion": PROJECTION_VERSION,
            "requestId": request_id(request),
        }

    @app.get("/api/admin/service-exceptions")
    def admin_service_exceptions(request: Request):
        """Read-only operational anomaly projection; never edits finance or grants."""
        session, user = require_perm(request, "audit.read")
        scope = scope_from_session(settings, user, session)
        try:
            raw = app.state.service_source.list_exceptions(scope)
            projection = validate_exceptions_projection(raw, scope)
        except ServiceSourceDenied as exc:
            audit_security_denial(
                actor=user["subjectId"],
                tenant_id=user["tenantId"],
                resource="service-exceptions",
                action="service_exceptions_denied",
                reason="service source denied",
                request=request,
                organization_id=scope.org,
            )
            raise HTTPException(status_code=403, detail="service source denied") from exc
        except (ServiceSourceUnavailable, ValueError, TypeError) as exc:
            raise HTTPException(status_code=503, detail="service source unavailable") from exc
        return {
            **projection,
            "organizationId": scope.org,
            "projectionVersion": PROJECTION_VERSION,
            "readOnly": True,
            "requestId": request_id(request),
        }

    @app.get("/admin", response_class=HTMLResponse)
    def admin(request: Request):
        binding_or_404(request)
        try:
            session, user = require_session(request)
        except HTTPException as exc:
            if exc.status_code == 401:
                return RedirectResponse("/auth/login?return_to=/admin", status_code=302)
            raise
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish", "lead.read", "audit.read")):
            raise HTTPException(status_code=403, detail="forbidden")
        allowed_ids = {row["site_id"] for row in accessible_sites(session, user)}
        sites = [
            row
            for row in conn.execute(
                """
                SELECT s.site_id, s.tenant_id, p.version
                FROM sites s
                JOIN published_pointers p ON p.site_id = s.site_id
                """
            ).fetchall()
            if row["site_id"] in allowed_ids
        ]
        leads = []
        if has_perm(user, "lead.read"):
            leads = [
                row
                for row in conn.execute(
                    "SELECT lead_id, site_id, status, source FROM leads ORDER BY created_at DESC"
                ).fetchall()
                if row["site_id"] in allowed_ids
            ]
        return templates.TemplateResponse(
            request,
            "admin.html",
            {"me": {**user, "csrfToken": session["csrf_token"]}, "sites": sites, "leads": leads},
        )

    @app.get("/api/admin/sites")
    def admin_sites(request: Request):
        session, user = require_session(request)
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish", "lead.read", "audit.read")):
            raise HTTPException(status_code=403, detail="forbidden")
        rows = accessible_sites(session, user)
        return {
            "sites": [
                {
                    "site_id": row["site_id"],
                    "tenant_id": row["tenant_id"],
                    "locale": row["locale"],
                    "theme": row["theme"],
                    "status": row["status"],
                    "organization_id": _site_org(row),
                }
                for row in rows
            ],
            "csrfToken": session["csrf_token"],
        }

    @app.post("/api/admin/sites")
    async def create_site(request: Request):
        session, user = require_perm(request, "site.create")
        require_csrf(request, session)
        payload = await request.json()
        site_id = sanitize_text(str(payload.get("siteId") or ""), max_length=40)
        raw_host = sanitize_text(str(payload.get("host") or ""), max_length=120).lower()
        brand = sanitize_text(str(payload.get("brand") or site_id), max_length=80)
        locale = str(payload.get("locale") or "zh-CN")
        theme = sanitize_text(str(payload.get("theme") or "brand"), max_length=40)
        if not site_id or not raw_host:
            raise HTTPException(status_code=400, detail="siteId and host required")
        try:
            host = raw_host if raw_host in SINGLE_HOSTS else canonicalize_public_host(raw_host)
            store.create_site(
                site_id=site_id,
                tenant_id=user["tenantId"],
                locale=locale,
                theme=theme,
                host=host,
                brand=brand,
                organization_id=session["organization_id"],
                activate=settings.is_dev_like,
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "site_create",
                },
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"siteId": site_id, "host": host, "status": "active" if settings.is_dev_like else "draft"}

    def _require_platform_domain_operator(user: dict[str, Any]) -> None:
        if "platform_admin" not in user["roles"]:
            raise HTTPException(status_code=403, detail="platform domain operator required")

    @app.get("/api/admin/talent-profiles")
    def talent_profiles(request: Request):
        require_perm(request, "site.create")
        from .talent_profiles import list_profiles

        return {"profiles": list_profiles(), "publication": "draft_only"}

    @app.post("/api/admin/sites/from-template")
    async def create_from_template(request: Request):
        session, user = require_perm(request, "site.create")
        require_csrf(request, session)
        payload = await request.json()
        site_id = sanitize_text(str(payload.get("siteId") or ""), max_length=40)
        profile_id = sanitize_text(str(payload.get("profileId") or site_id), max_length=40)
        if not site_id:
            raise HTTPException(status_code=400, detail="siteId required")
        from .talent_factory import create_talent_draft

        try:
            created = create_talent_draft(
                store,
                settings,
                site_id=site_id,
                tenant_id=user["tenantId"],
                organization_id=session["organization_id"],
                actor=user["subjectId"],
                locale=str(payload.get("locale") or "zh-CN"),
                copy_from=profile_id,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=site_id, action="talent_template_draft")
        return created

    @app.get("/api/admin/sites/{site_id}/domains")
    def list_site_domains(request: Request, site_id: str):
        session, user = require_session(request)
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish", "site.create")):
            raise HTTPException(status_code=403, detail="forbidden")
        require_site_permission(site_id, user, session)
        return {"domains": store.list_domains(site_id)}

    @app.post("/api/admin/sites/{site_id}/domains/request")
    async def request_site_domain(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        require_site_permission(site_id, user, session)
        payload = await request.json()
        try:
            result = store.request_domain(
                site_id,
                str(payload.get("host") or ""),
                owner=session["organization_id"],
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "domain_request",
                },
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return result

    @app.post("/api/admin/sites/{site_id}/domains/verify")
    async def verify_site_domain(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        require_site_permission(site_id, user, session)
        payload = await request.json()
        preauthorized = bool(payload.get("preauthorized")) and "platform_admin" in user["roles"]
        try:
            result = store.verify_domain(
                site_id,
                str(payload.get("host") or ""),
                txt_value=str(payload.get("txtValue") or "") or None,
                preauthorized=preauthorized,
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "domain_verify",
                },
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return result

    @app.post("/api/admin/sites/{site_id}/domains/activate")
    async def activate_site_domain(request: Request, site_id: str):
        session, user = require_session(request)
        require_csrf(request, session)
        _require_platform_domain_operator(user)
        require_site_permission(site_id, user, session)
        payload = await request.json()
        host = str(payload.get("host") or "")
        try:
            if payload.get("tlsReady") is True:
                store.mark_tls_ready(site_id, host)
            result = store.activate_domain(
                site_id,
                host,
                canonical_origin=str(payload.get("canonicalOrigin") or "") or None,
                primary=bool(payload.get("primary", True)),
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "domain_activate",
                },
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return result

    @app.post("/api/admin/sites/{site_id}/domains/disable")
    async def disable_site_domain(request: Request, site_id: str):
        session, user = require_session(request)
        require_csrf(request, session)
        _require_platform_domain_operator(user)
        require_site_permission(site_id, user, session)
        payload = await request.json()
        try:
            result = store.disable_domain(
                site_id,
                str(payload.get("host") or ""),
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "domain_disable",
                },
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return result

    @app.get("/api/admin/sites/{site_id}/revisions")
    def site_revisions(request: Request, site_id: str, locale: str | None = None):
        session, user = require_session(request)
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish")):
            raise HTTPException(status_code=403, detail="forbidden")
        site = require_site_permission(site_id, user, session)
        chosen = locale or site["locale"]
        try:
            from .content_schema import validate_locale

            chosen = validate_locale(chosen)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "locale": chosen,
            "defaultLocale": site["locale"],
            "locales": ["zh-CN", "en-US"],
            "draft": store.draft_site(site_id, chosen),
            "published": store.published_site(site_id, chosen),
            "revisions": store.list_revisions(site_id, chosen),
        }

    @app.post("/api/admin/sites/{site_id}/draft")
    async def save_draft(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        site = require_site_permission(site_id, user, session)
        if "site_reviewer" in user["roles"] and "site_editor" not in user["roles"] and "tenant_admin" not in user["roles"] and "platform_admin" not in user["roles"]:
            raise HTTPException(status_code=403, detail="reviewer cannot edit drafts")
        payload = await request.json()
        audit = {
            "actor": user["subjectId"],
            "tenant_id": user["tenantId"],
            "resource": site_id,
            "action": "draft_batch" if ("changes" in payload or "config" in payload) else "draft",
        }
        try:
            if "changes" in payload or "config" in payload:
                version, edit_version = store.apply_draft_changes(
                    site_id,
                    payload.get("locale") or site["locale"],
                    payload.get("changes") or [],
                    expected_edit_version=payload.get("expectedEditVersion"),
                    base_published_revision=payload.get("basePublishedRevision"),
                    config=payload.get("config"),
                    mode=payload.get("mode") or "merge",
                    replace_confirm=bool(payload.get("confirmReplace")),
                    schema_version=payload.get("schemaVersion") or SCHEMA_V2,
                    known_products=load_candidate_products(),
                    audit=audit,
                )
            else:
                version, edit_version = store.save_draft(
                    site_id,
                    payload.get("locale") or site["locale"],
                    payload.get("route") or "/",
                    payload.get("seo") or {"title": "draft", "description": "draft"},
                    payload.get("blocks") or [],
                    expected_version=payload.get("expectedVersion"),
                    expected_edit_version=payload.get("expectedEditVersion"),
                    base_published_revision=payload.get("basePublishedRevision"),
                    schema_version=payload.get("schemaVersion"),
                    audit=audit,
                )
        except ValueError as exc:
            status = 428 if "required" in str(exc) else 400
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except RuntimeError:
            raise HTTPException(status_code=409, detail="revision conflict")
        return {"revision": version, "editVersion": edit_version, "state": "draft"}

    @app.post("/api/admin/sites/{site_id}/pages/batch")
    async def draft_pages_batch(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        site = require_site_permission(site_id, user, session)
        payload = await request.json()
        try:
            version, edit_version = store.apply_draft_changes(
                site_id,
                payload.get("locale") or site["locale"],
                payload.get("changes") or [],
                expected_edit_version=payload.get("expectedEditVersion"),
                base_published_revision=payload.get("basePublishedRevision"),
                config=payload.get("config"),
                mode=payload.get("mode") or "merge",
                replace_confirm=bool(payload.get("confirmReplace")),
                schema_version=payload.get("schemaVersion") or SCHEMA_V2,
                known_products=load_candidate_products(),
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "draft_batch",
                },
            )
        except ValueError as exc:
            status = 428 if "required" in str(exc) else 400
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except RuntimeError:
            raise HTTPException(status_code=409, detail="revision conflict")
        return {"revision": version, "editVersion": edit_version, "state": "draft"}

    @app.post("/api/admin/sites/{site_id}/config")
    async def save_site_config(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        site = require_site_permission(site_id, user, session)
        payload = await request.json()
        try:
            version, edit_version = store.save_site_config(
                site_id,
                payload.get("locale") or site["locale"],
                payload.get("config") if isinstance(payload.get("config"), dict) else {},
                expected_edit_version=payload.get("expectedEditVersion"),
                base_published_revision=payload.get("basePublishedRevision"),
                known_products=load_candidate_products(),
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "site_config",
                },
            )
        except ValueError as exc:
            status = 428 if "required" in str(exc) else 400
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except RuntimeError:
            raise HTTPException(status_code=409, detail="revision conflict")
        return {"revision": version, "editVersion": edit_version, "state": "draft"}

    def _import_existing_pages(site_id: str, locale: str) -> dict[str, Any]:
        current = store.draft_site(site_id, locale) or store.published_site(site_id, locale)
        return (current or {}).get("pages", {})

    @app.post("/api/admin/sites/{site_id}/imports/validate")
    async def validate_import(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        site = require_site_permission(site_id, user, session)
        raw_body = await request.body()
        if len(raw_body) > MAX_BUNDLE_BYTES:
            raise HTTPException(status_code=413, detail="bundle too large")
        try:
            bundle = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail="invalid JSON bundle") from exc
        locale = str((bundle or {}).get("locale") or site["locale"]) if isinstance(bundle, dict) else site["locale"]
        try:
            locale = validate_locale(locale)
        except ValueError:
            locale = site["locale"]
        result = validate_bundle(
            bundle,
            site_id=site_id,
            media_ids=store.media_ids(site_id),
            known_products=load_candidate_products(),
            existing_pages=_import_existing_pages(site_id, locale),
        )
        status = 200 if result["ok"] else 400
        return JSONResponse(result, status_code=status)

    @app.post("/api/admin/sites/{site_id}/imports/draft")
    async def import_draft(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        site = require_site_permission(site_id, user, session)
        raw_body = await request.body()
        if len(raw_body) > MAX_BUNDLE_BYTES:
            raise HTTPException(status_code=413, detail="bundle too large")
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail="invalid JSON bundle") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="bundle must be an object")
        controls: dict[str, Any] = {}
        for key in ("mode", "confirmReplace", "expectedEditVersion", "basePublishedRevision"):
            if key in payload:
                controls[key] = payload.get(key)
            elif key in request.query_params:
                raw_value = request.query_params[key]
                controls[key] = raw_value.lower() in {"1", "true", "yes"} if key == "confirmReplace" else raw_value
        if "expectedEditVersion" in controls and controls["expectedEditVersion"] not in {None, ""}:
            try:
                controls["expectedEditVersion"] = int(controls["expectedEditVersion"])
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="invalid expectedEditVersion")
        if "basePublishedRevision" in controls and controls["basePublishedRevision"] not in {None, ""}:
            try:
                controls["basePublishedRevision"] = int(controls["basePublishedRevision"])
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="invalid basePublishedRevision")
        bundle = payload.get("bundle") if isinstance(payload.get("bundle"), dict) else payload
        locale = site["locale"]
        result = validate_bundle(
            bundle,
            site_id=site_id,
            media_ids=store.media_ids(site_id),
            known_products=load_candidate_products(),
            existing_pages=_import_existing_pages(site_id, locale),
        )
        if not result["ok"]:
            return JSONResponse({"ok": False, "errors": result["errors"], "diff": result["diff"]}, status_code=400)
        mode = str(controls.get("mode") or "merge")
        if mode not in {"merge", "replace"}:
            raise HTTPException(status_code=400, detail="mode must be merge or replace")
        if mode == "replace" and controls.get("confirmReplace") is not True:
            raise HTTPException(status_code=400, detail="replace requires confirmReplace=true")
        site_data = result["site"]
        changes = [{"action": "upsert", "route": route, "page": page} for route, page in result["pages"].items()]
        config = {
            "brand": site_data["brand"],
            "theme": site_data["theme"],
            "navigation": site_data["navigation"],
        }
        try:
            version, edit_version = store.apply_draft_changes(
                site_id,
                locale,
                changes,
                expected_edit_version=controls.get("expectedEditVersion"),
                base_published_revision=controls.get("basePublishedRevision"),
                config=config,
                mode=mode,
                replace_confirm=controls.get("confirmReplace") is True,
                schema_version=SCHEMA_V2,
                known_products=load_candidate_products(),
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "import_draft",
                },
            )
        except ValueError as exc:
            status = 428 if "required" in str(exc) else 400
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except RuntimeError:
            raise HTTPException(status_code=409, detail="revision conflict")
        return {
            "revision": version,
            "editVersion": edit_version,
            "state": "draft",
            "summary": result["summary"],
            "diff": result["diff"],
            "warnings": result["warnings"],
        }

    @app.get("/api/admin/sites/{site_id}/media")
    def admin_media_list(request: Request, site_id: str):
        session, user = require_session(request)
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish")):
            raise HTTPException(status_code=403, detail="forbidden")
        site_row = require_site_permission(site_id, user, session)
        items = []
        current = store.draft_site(site_id, site_row["locale"] or "zh-CN") or store.published_site(site_id, site_row["locale"] or "zh-CN")
        refs: dict[str, int] = {}
        for page in ((current or {}).get("pages") or {}).values():
            for kind, value, _loc in iter_block_references(page.get("blocks") or []):
                if kind == "assetId":
                    refs[value] = refs.get(value, 0) + 1
        for row in store.list_media(site_id):
            item = dict(row)
            item["approvalState"] = item.pop("approval_state")
            item["assetId"] = item.pop("asset_id")
            item["siteId"] = item.pop("site_id")
            item["tenantId"] = item.pop("tenant_id")
            item["createdBy"] = item.pop("created_by")
            item["approvedBy"] = item.pop("approved_by")
            item["approvedAt"] = item.pop("approved_at")
            item["createdAt"] = item.pop("created_at")
            item["references"] = refs.get(item["assetId"], 0)
            item["previewUrl"] = f"/media/{item['assetId']}?v={str(item['sha256'])[:12]}&preview=1"
            items.append(item)
        return {"media": items}

    @app.post("/api/admin/sites/{site_id}/media")
    async def admin_media_upload(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        site = require_site_permission(site_id, user, session)
        if "site_reviewer" in user["roles"] and "site_editor" not in user["roles"] and "tenant_admin" not in user["roles"] and "platform_admin" not in user["roles"]:
            raise HTTPException(status_code=403, detail="reviewer cannot upload media")
        content_type = request.headers.get("content-type") or ""
        if "multipart/form-data" not in content_type:
            raise HTTPException(status_code=400, detail="multipart/form-data required")
        try:
            form = await request.form()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="invalid multipart form") from exc
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(status_code=400, detail="file field required")
        data = await upload.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="file too large")
        try:
            mime, ext, width, height = inspect_image(data)
        except MediaRejected as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        digest = sha256_hex(data)
        requested = sanitize_text(str(form.get("assetId") or ""), max_length=64)
        if requested and not ID_RE.fullmatch(requested):
            raise HTTPException(status_code=400, detail="invalid assetId")
        existing = None
        asset_id = requested or f"m-{digest[:12]}"
        if store.get_media(site_id, asset_id):
            existing = store.get_media(site_id, asset_id)
            if existing and existing["sha256"] == digest:
                return {
                    "assetId": asset_id,
                    "duplicate": True,
                    "approvalState": existing["approval_state"],
                    "width": existing["width"],
                    "height": existing["height"],
                }
            if requested:
                raise HTTPException(status_code=409, detail="assetId already exists")
            asset_id = f"m-{digest[:10]}-{uuid.uuid4().hex[:6]}"
        filename = sanitize_text(str(getattr(upload, "filename", "upload") or "upload"), max_length=120)
        filename = Path(filename).name or "upload"
        alt = sanitize_text(str(form.get("alt") or ""), max_length=200)
        source = sanitize_text(str(form.get("source") or ""), max_length=200)
        license_text = sanitize_text(str(form.get("license") or ""), max_length=200)
        relative = store_blob(settings.data_dir, site_id, asset_id, ext, data)
        try:
            variants = generate_image_variants(settings.data_dir, site_id, asset_id, data)
        except MediaRejected as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.register_media(
            site_id=site_id,
            tenant_id=site["tenant_id"],
            asset_id=asset_id,
            filename=filename,
            mime=mime,
            size=len(data),
            sha256=digest,
            width=width,
            height=height,
            alt=alt,
            source=source,
            license=license_text,
            storage_path=relative,
            created_by=user["subjectId"],
            approval_state="pending",
            variants=variants,
            audit={
                "actor": user["subjectId"],
                "tenant_id": user["tenantId"],
                "resource": site_id,
                "action": "media_upload",
            },
        )
        return JSONResponse(
            {
                "assetId": asset_id,
                "mime": mime,
                "size": len(data),
                "width": width,
                "height": height,
                "sha256": digest,
                "approvalState": "pending",
                "previewUrl": f"/media/{asset_id}?v={digest[:12]}&preview=1",
            },
            status_code=201,
        )

    @app.post("/api/admin/sites/{site_id}/media/{asset_id}/approve")
    async def admin_media_approve(request: Request, site_id: str, asset_id: str):
        session, user = require_perm(request, "site.publish")
        require_csrf(request, session)
        require_site_permission(site_id, user, session)
        if not ID_RE.fullmatch(asset_id):
            raise HTTPException(status_code=404, detail="media not found")
        if not store.approve_media(
            site_id,
            asset_id,
            user["subjectId"],
            audit={
                "actor": user["subjectId"],
                "tenant_id": user["tenantId"],
                "resource": f"{site_id}:{asset_id}",
                "action": "media_approve",
            },
        ):
            raise HTTPException(status_code=404, detail="media not found")
        return {"assetId": asset_id, "approvalState": "approved"}

    @app.post("/api/admin/sites/{site_id}/submit")
    async def submit_review(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        site = require_site_permission(site_id, user, session)
        payload = await request.json()
        revision = int(payload.get("revision") or 0)
        try:
            store.submit_for_review(
                site_id,
                payload.get("locale") or site["locale"],
                revision,
                expected_edit_version=payload.get("expectedEditVersion"),
                base_published_revision=payload.get("basePublishedRevision"),
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "submit",
                },
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="revision not found")
        except ValueError as exc:
            raise HTTPException(status_code=428, detail=str(exc)) from exc
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except RuntimeError:
            raise HTTPException(status_code=409, detail="revision conflict")
        return {"revision": revision, "state": "in_review"}

    @app.post("/api/admin/sites/{site_id}/reject")
    async def reject_review(request: Request, site_id: str):
        session, user = require_perm(request, "site.publish")
        require_csrf(request, session)
        site = require_site_permission(site_id, user, session)
        payload = await request.json()
        try:
            store.reject_review(
                site_id,
                payload.get("locale") or site["locale"],
                int(payload.get("revision") or 0),
                str(payload.get("reason") or ""),
                reviewer=user["subjectId"],
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "reject",
                },
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="revision not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except RuntimeError:
            raise HTTPException(status_code=409, detail="revision conflict")
        return {"revision": int(payload.get("revision") or 0), "state": "draft"}

    @app.get("/api/admin/sites/{site_id}/preview")
    def preview_revision(request: Request, site_id: str, locale: str | None = None, revision: int | None = None, route: str = "/"):
        session, user = require_session(request)
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish")):
            raise HTTPException(status_code=403, detail="forbidden")
        site = require_site_permission(site_id, user, session)
        chosen_locale = locale or site["locale"]
        payload = (
            store.revision_site(site_id, chosen_locale, revision)
            if revision
            else store.draft_site(site_id, chosen_locale) or store.published_site(site_id, chosen_locale)
        )
        if not payload:
            raise HTTPException(status_code=404, detail="revision not found")
        page = (payload.get("pages") or {}).get(route)
        if not page:
            raise HTTPException(status_code=404, detail="page not found")
        return JSONResponse(
            {
                "siteId": site_id,
                "locale": chosen_locale,
                "revision": payload["revision"],
                "state": payload.get("state"),
                "route": route,
                "page": page,
                "brand": payload.get("brand"),
                "theme": payload.get("theme"),
                "navigation": payload.get("navigation") or [],
                "icp": payload.get("icp"),
                "copyright": payload.get("copyright"),
                "workspaceUrl": None,
                "media": media_map_for(site_id, {route: page}, preview=True),
            },
            headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"},
        )

    @app.post("/api/admin/sites/{site_id}/publish")
    async def publish(request: Request, site_id: str):
        session, user = require_perm(request, "site.publish")
        require_csrf(request, session)
        if "site_editor" in user["roles"] and "site_reviewer" not in user["roles"] and "tenant_admin" not in user["roles"] and "platform_admin" not in user["roles"]:
            raise HTTPException(status_code=403, detail="editor cannot publish")
        site = require_site_permission(site_id, user, session)
        payload = await request.json()
        revision = int(payload.get("revision") or 0)
        try:
            store.publish(
                site_id,
                payload.get("locale") or site["locale"],
                revision,
                expected_pointer=payload.get("expectedPointer"),
                reviewer=user["subjectId"],
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "publish",
                },
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="revision not found")
        except PublishBlocked as exc:
            return JSONResponse({"detail": "publish blocked", "issues": exc.issues}, status_code=409)
        except ValueError as exc:
            raise HTTPException(status_code=428, detail=str(exc)) from exc
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except RuntimeError:
            raise HTTPException(status_code=409, detail="revision conflict")
        return {"revision": revision, "state": "published"}

    @app.post("/api/admin/sites/{site_id}/rollback")
    async def rollback(request: Request, site_id: str):
        session, user = require_perm(request, "site.rollback")
        require_csrf(request, session)
        site = require_site_permission(site_id, user, session)
        payload = await request.json()
        try:
            store.rollback(
                site_id,
                payload.get("locale") or site["locale"],
                int(payload["revision"]),
                expected_pointer=payload.get("expectedPointer"),
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": site_id,
                    "action": "rollback",
                },
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="published revision not found")
        except ValueError as exc:
            raise HTTPException(status_code=428, detail=str(exc)) from exc
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except RuntimeError:
            raise HTTPException(status_code=409, detail="revision conflict")
        return {"revision": int(payload["revision"]), "state": "published"}

    def _lead_rate_limited(ip: str) -> bool:
        now = time.time()
        conn.execute("DELETE FROM lead_rate_limits WHERE occurred_at < ?", (now - RATE_WINDOW,))
        count = conn.execute("SELECT COUNT(*) AS n FROM lead_rate_limits WHERE bucket = ?", (ip,)).fetchone()["n"]
        if count >= RATE_LIMIT:
            conn.commit()
            return True
        conn.execute("INSERT INTO lead_rate_limits (bucket, occurred_at) VALUES (?, ?)", (ip, now))
        conn.commit()
        return False

    @app.post("/api/public/leads")
    async def create_lead(request: Request):
        binding = binding_or_404(request)
        if binding.surface != "public" and not (settings.dev_single_host and binding.host in SINGLE_HOSTS):
            raise HTTPException(status_code=404, detail="unknown host")
        ip = request.client.host if request.client else "unknown"
        if _lead_rate_limited(ip):
            raise HTTPException(status_code=429, detail="rate limit")
        idem = request.headers.get("Idempotency-Key")
        if not idem:
            raise HTTPException(status_code=400, detail="Idempotency-Key required")
        payload = await request.json()
        if payload.get("consent") is not True:
            raise HTTPException(status_code=400, detail="consent required")
        notice_version = str(payload.get("noticeVersion") or "")
        if notice_version != "portal-privacy-v1":
            raise HTTPException(status_code=400, detail="privacy notice version required")
        try:
            contact = sanitize_contact(str(payload.get("contact") or ""))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        purpose = sanitize_text(str(payload.get("purpose") or ""), max_length=500)
        if not purpose:
            raise HTTPException(status_code=400, detail="purpose required")
        try:
            full_name = _lead_optional_text(payload, "fullName", max_length=80)
            organization = _lead_optional_text(payload, "organization", max_length=120)
            interests = _lead_interests(payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        interests_json = json.dumps(interests, ensure_ascii=False) if interests else None
        if binding.site_id == "youth-ai":
            if payload.get("guardianConsent") is not True:
                raise HTTPException(status_code=400, detail="guardian or school consent required")
            if full_name or organization or interests:
                raise HTTPException(status_code=400, detail="structured fields not accepted for youth site")
            lowered = purpose.lower()
            if any(token in purpose for token in ("身份证", "护照", "成绩单", "病历")) or any(token in lowered for token in ("id card", "passport")):
                raise HTTPException(status_code=400, detail="sensitive minor data is not accepted")
        body_hash = payload_hash(
            json.dumps(
                {
                    "contact": contact,
                    "purpose": purpose,
                    "consent": True,
                    "noticeVersion": notice_version,
                    "fullName": full_name,
                    "organization": organization,
                    "interests": interests or [],
                },
                sort_keys=True,
                ensure_ascii=False,
            )
        )
        existing = conn.execute(
            "SELECT lead_id, status, payload_hash, consent_state FROM leads WHERE tenant_id = ? AND site_id = ? AND idempotency_key = ?",
            (binding.tenant_id, binding.site_id, idem),
        ).fetchone()
        def _public_status(value: str) -> str:
            return "queued" if value in {"pending", "queued"} else value

        if existing:
            if existing["payload_hash"] and existing["payload_hash"] != body_hash:
                raise HTTPException(status_code=409, detail="idempotency payload mismatch")
            status = "withdrawn" if existing["consent_state"] == "withdrawn" or existing["status"] == "withdrawn" else existing["status"]
            return JSONResponse({"leadId": existing["lead_id"], "handoffStatus": _public_status(status)}, status_code=202)
        dedupe = contact_hmac(hmac_secret, contact)
        duplicate = conn.execute(
            "SELECT lead_id, status FROM leads WHERE tenant_id = ? AND site_id = ? AND dedupe_key = ?",
            (binding.tenant_id, binding.site_id, dedupe),
        ).fetchone()
        if duplicate:
            return JSONResponse({"leadId": duplicate["lead_id"], "handoffStatus": _public_status(duplicate["status"])}, status_code=202)
        lead_id = str(uuid.uuid4())
        receipt = secrets.token_urlsafe(32)
        receipt_hash = payload_hash(receipt)
        status = "pending"
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        retention_until = retention_deadline()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO leads (
                  lead_id, tenant_id, site_id, consent_at, source, contact_encrypted, purpose, status, external_ref,
                  dedupe_key, idempotency_key, created_at, payload_hash, notice_version, receipt_token_hash, consent_state,
                  consent_id, consent_version, retention_expires_at, full_name, organization, interests
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, 'granted', ?, 1, ?, ?, ?, ?)
                """,
                (
                    lead_id,
                    binding.tenant_id,
                    binding.site_id,
                    now,
                    binding.host,
                    fernet.encrypt(contact.encode("utf-8")).decode("ascii"),
                    purpose,
                    status,
                    dedupe,
                    idem,
                    now,
                    body_hash,
                    notice_version,
                    receipt_hash,
                    lead_id,
                    retention_until,
                    full_name,
                    organization,
                    interests_json,
                ),
            )
            handoff_event_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO lead_outbox (
                  event_id, lead_id, tenant_id, site_id, operation, idempotency_key, payload_hash, state, created_at,
                  lease_owner, lease_expires_at, fencing_token, updated_at
                ) VALUES (?, ?, ?, ?, 'handoff', ?, ?, 'queued', ?, NULL, NULL, 0, ?)
                """,
                (handoff_event_id, lead_id, binding.tenant_id, binding.site_id, idem, body_hash, now, now),
            )
            conn.execute(
                """
                INSERT INTO handoff_attempts (lead_id, attempt, state, error, next_retry_at, idempotency_key, attempt_id, event_id, operation)
                VALUES (?, 1, 'queued', NULL, NULL, ?, ?, ?, 'handoff')
                """,
                (lead_id, idem, str(uuid.uuid4()), handoff_event_id),
            )
            write_audit(
                conn,
                actor=None,
                tenant_id=binding.tenant_id,
                resource=lead_id,
                action="lead_created",
                commit=False,
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return JSONResponse(
            {"leadId": lead_id, "handoffStatus": "queued", "receiptToken": receipt, "noticeVersion": notice_version},
            status_code=202,
        )

    @app.post("/api/public/leads/withdraw")
    async def withdraw_lead(request: Request):
        binding = binding_or_404(request)
        payload = await request.json()
        receipt = str(payload.get("receiptToken") or "")
        if not receipt:
            raise HTTPException(status_code=400, detail="receipt token required")
        receipt_hash = payload_hash(receipt)
        lead = conn.execute(
            "SELECT * FROM leads WHERE tenant_id = ? AND site_id = ? AND receipt_token_hash = ?",
            (binding.tenant_id, binding.site_id, receipt_hash),
        ).fetchone()
        if not lead:
            raise HTTPException(status_code=404, detail="lead not found")
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        conn.execute("BEGIN IMMEDIATE")
        try:
            record_withdrawal(conn, lead["lead_id"], now=now)
            write_audit(
                conn,
                actor=None,
                tenant_id=binding.tenant_id,
                resource=lead["lead_id"],
                action="lead_withdrawn",
                commit=False,
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return {"leadId": lead["lead_id"], "handoffStatus": "withdrawn"}

    @app.post("/api/admin/leads/{lead_id}/handoff")
    async def retry_handoff(request: Request, lead_id: str):
        session, user = require_perm(request, "lead.handoff")
        require_csrf(request, session)
        lead = require_lead_permission(lead_id, user, session)
        if is_withdrawn(lead):
            raise HTTPException(status_code=409, detail="consent withdrawn")
        idem = request.headers.get("Idempotency-Key")
        if not idem:
            raise HTTPException(status_code=400, detail="Idempotency-Key required")
        existing = conn.execute(
            "SELECT attempt_id, state FROM handoff_attempts WHERE lead_id = ? AND idempotency_key = ?",
            (lead_id, idem),
        ).fetchone()
        if existing:
            return JSONResponse({"leadId": lead_id, "handoffStatus": "queued"}, status_code=202)
        try:
            requeue_for_retry(conn, lead_id, attempt_idempotency_key=idem)
        except LeadHandoffError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="lead not found") from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=lead["tenant_id"], resource=lead_id, action="lead_handoff_retry")
        return JSONResponse({"leadId": lead_id, "handoffStatus": "queued"}, status_code=202)

    @app.post("/api/admin/leads/{lead_id}/takeover")
    async def lead_manual_takeover(request: Request, lead_id: str):
        session, user = require_perm(request, "lead.handoff")
        require_csrf(request, session)
        lead = require_lead_permission(lead_id, user, session)
        payload = await request.json()
        action = str(payload.get("action") or "")
        try:
            result = manual_takeover(conn, lead["lead_id"], action=action, actor=user["subjectId"])
        except LeadHandoffError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="lead not found") from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=lead["tenant_id"], resource=lead_id, action=f"lead_manual_{action}")
        status = "queued" if result["handoffStatus"] in {"pending", "queued"} else result["handoffStatus"]
        return JSONResponse({"leadId": lead_id, "handoffStatus": status}, status_code=200 if action == "resolve" else 202)

    @app.get("/api/admin/leads")
    def admin_leads(request: Request):
        session, user = require_perm(request, "lead.read")
        allowed_ids = {row["site_id"] for row in accessible_sites(session, user)}
        rows = []
        for row in conn.execute(
            "SELECT lead_id, site_id, status, source, consent_state, full_name, organization, interests FROM leads ORDER BY created_at DESC"
        ).fetchall():
            if row["site_id"] not in allowed_ids:
                continue
            item = dict(row)
            try:
                item["interests"] = json.loads(row["interests"]) if row["interests"] else []
            except (TypeError, ValueError):
                item["interests"] = []
            rows.append(item)
        return {"leads": rows}

    @app.get("/api/admin/audit")
    def admin_audit(request: Request):
        session, user = require_perm(request, "audit.read")
        allowed_ids = {row["site_id"] for row in accessible_sites(session, user)}
        lead_ids = {
            row["lead_id"]
            for row in conn.execute("SELECT lead_id, site_id FROM leads").fetchall()
            if row["site_id"] in allowed_ids
        }
        rows = []
        for row in conn.execute(
            "SELECT event_id, actor, tenant_id, resource, action, occurred_at FROM audit_events ORDER BY occurred_at DESC LIMIT 200"
        ).fetchall():
            resource = row["resource"]
            visible = resource in allowed_ids or resource in lead_ids or resource in {"session", "sites"}
            if visible and (row["tenant_id"] in {None, user["tenantId"]} or "platform_admin" in user["roles"]):
                rows.append(dict(row))
        return {"events": rows}

    def rp_cookie(name: str) -> str:
        return f"{RP_COOKIE_PREFIX}{name}"

    @app.get("/rp/{rp_name}", response_class=HTMLResponse)
    def rp_home(request: Request, rp_name: str):
        if not settings.local_rp_enabled or rp_name not in RP_CLIENTS:
            raise HTTPException(status_code=404, detail="unknown rp")
        session = store.get_session(request.cookies.get(rp_cookie(rp_name)))
        payload = None
        if session:
            user = identity_user(session["subject_id"], sid=session["sid"] if "sid" in session.keys() else None, fresh=True)
            if user and user.get("authSessionActive"):
                payload = {"subject_id": session["subject_id"], "tenant_id": session["tenant_id"]}
            else:
                store.revoke_session(session["session_id"])
        return templates.TemplateResponse(
            request,
            "rp.html",
            {"client_id": RP_CLIENTS[rp_name], "rp_name": rp_name, "session": payload},
        )

    @app.get("/rp/{rp_name}/login")
    def rp_login(request: Request, rp_name: str):
        if not settings.local_rp_enabled or rp_name not in RP_CLIENTS:
            raise HTTPException(status_code=404, detail="unknown rp")
        redirect_uri = f"{settings.portal_public_base}/rp/{rp_name}/callback"
        return start_oidc(request, RP_CLIENTS[rp_name], redirect_uri, f"/rp/{rp_name}")

    @app.get("/rp/{rp_name}/callback")
    def rp_callback(request: Request, rp_name: str, code: str | None = None, state: str | None = None):
        if not settings.local_rp_enabled or rp_name not in RP_CLIENTS or not code or not state:
            raise HTTPException(status_code=400, detail="invalid callback")
        client_id = RP_CLIENTS[rp_name]
        saved = store.consume_login_state(
            state,
            browser_id=request.cookies.get(LOGIN_TXN_COOKIE),
            host=request_host(request),
            client_id=client_id,
        )
        if not saved:
            raise HTTPException(status_code=400, detail="invalid state")
        try:
            token = exchange_code(
                issuer=settings.auth_issuer,
                client_id=client_id,
                client_secret=load_client_secret(settings, client_id),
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
        except Exception as exc:
            raise HTTPException(status_code=400, detail="invalid callback") from exc
        try:
            info = fetch_userinfo(settings.auth_issuer, token["access_token"])
        except Exception as exc:
            raise HTTPException(status_code=400, detail="invalid callback") from exc
        if info.get("sub") != claims["sub"]:
            raise HTTPException(status_code=400, detail="subject mismatch")
        user = identity_user(claims["sub"], sid=info.get("sid"), fresh=True)
        if not user or not info.get("sid") or user.get("authSessionActive") is False:
            raise HTTPException(status_code=403, detail="user not provisioned")
        session_id = store.create_session(
            subject_id=user["subjectId"],
            tenant_id=user["tenantId"],
            organization_id=user["organizations"][0]["organization_id"],
            id_token=token.get("id_token"),
            issuer=settings.auth_issuer,
            sid=info.get("sid"),
            surface="rp",
            host=request_host(request),
            client_id=client_id,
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
    async def rp_logout(request: Request, rp_name: str):
        session = store.get_session(request.cookies.get(rp_cookie(rp_name)))
        if session:
            form = dict(await request.form()) if request.headers.get("content-type", "").startswith("application/") else {}
            token = request.headers.get("x-csrf-token") or form.get("csrf_token")
            if not token or not secrets.compare_digest(str(token), str(session["csrf_token"] or "")):
                raise HTTPException(status_code=403, detail="csrf rejected")
        store.revoke_session(request.cookies.get(rp_cookie(rp_name)))
        response = RedirectResponse(f"/rp/{rp_name}", status_code=302)
        response.delete_cookie(rp_cookie(rp_name), path="/")
        return response

    if settings.is_dev_like:

        @app.api_route("/api/test/empty", methods=["GET", "HEAD"])
        def test_empty():
            return Response(status_code=204)

        @app.api_route("/api/test/not-modified", methods=["GET", "HEAD"])
        def test_not_modified():
            return Response(status_code=304, headers={"ETag": '"portal-test"'})

        @app.get("/api/test/stall")
        async def test_stall():
            async def generate():
                yield b""
                await asyncio.sleep(12)
                yield b'{"ok":true}'

            return StreamingResponse(generate(), media_type="application/json")

    listings = ShowcaseStore(conn)
    app.state.showcase_source = build_source(settings)
    register_content_routes(
        app,
        store=store,
        content=content_store,
        conn=conn,
        binding_or_404=binding_or_404,
        require_session=require_session,
        require_perm=require_perm,
        require_csrf=require_csrf,
        require_site_permission=require_site_permission,
        has_perm=has_perm,
        accessible_sites=accessible_sites,
        preview_secret=hmac_secret,
    )
    register_activation_routes(
        app,
        settings=settings,
        conn=conn,
        require_session=require_session,
        require_perm=require_perm,
        require_csrf=require_csrf,
        require_site_permission=require_site_permission,
        has_perm=has_perm,
    )
    register_showcase_routes(
        app,
        settings=settings,
        conn=conn,
        listings=listings,
        binding_or_404=binding_or_404,
        require_session=require_session,
        require_perm=require_perm,
        require_csrf=require_csrf,
        require_site_permission=require_site_permission,
        has_perm=has_perm,
    )

    @app.get("/{route:path}", response_class=HTMLResponse)
    def public_page(request: Request, route: str, locale: str | None = None):
        path = "/" + route if route else "/"
        if path.startswith("/api/") or path.startswith("/auth/") or path.startswith("/rp/") or path.startswith("/static/"):
            raise HTTPException(status_code=404, detail="not found")
        return render_public(request, path, locale=locale)

    return app


def main() -> None:
    import uvicorn

    from .dns_alias import install_dns_alias
    from .log_redact import install_access_log_redaction

    install_dns_alias()
    install_access_log_redaction()
    settings = load_settings()
    uvicorn.run(create_portal_app(settings), host=settings.portal_host, port=settings.portal_port)


if __name__ == "__main__":
    main()
