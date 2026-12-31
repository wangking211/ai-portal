"""Admin and public HTTP routes for the typed content library."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .audit import write_audit
from .content_ids import owner_scope
from .content_import import catalog_hash, dry_run_catalog, import_catalog_draft
from .content_authz import public_payload
from .content_public import draft_detail_payload, faq_visible, resolve_article_item
from .content_registry import (
    article_schema,
    preview_path as registry_preview_path,
    registry_snapshot,
    supported_versions,
    type_definition,
)
from .content_store import TEMPLATE_SCOPE, ContentBusy, ContentConflict, ContentStore, SourceLocked, locked_source_fields
from .content_types import ENTITY_STATES, ENTITY_TYPES, validate_typed_payload
from .sanitize import sanitize_text


def register_content_routes(
    app: FastAPI,
    *,
    store,
    content: ContentStore,
    conn,
    binding_or_404: Callable,
    require_session: Callable,
    require_perm: Callable,
    require_csrf: Callable,
    require_site_permission: Callable,
    has_perm: Callable,
    accessible_sites: Callable,
    preview_secret: str = "",
) -> None:
    def no_store(payload: Any, status: int = 200) -> JSONResponse:
        return JSONResponse(payload, status_code=status, headers={"Cache-Control": "no-store"})

    @app.exception_handler(ContentBusy)
    async def content_busy(_request: Request, _exc: ContentBusy) -> JSONResponse:
        return JSONResponse(
            {"detail": "content store busy; nothing was written, retry later"},
            status_code=503,
            headers={"Retry-After": "2", "Cache-Control": "no-store"},
        )

    def private_no_store(payload: Any, status: int = 200) -> JSONResponse:
        return JSONResponse(
            payload,
            status_code=status,
            headers={"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"},
        )

    def require_studio(request: Request):
        session, user = require_session(request)
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish")):
            raise HTTPException(status_code=403, detail="forbidden")
        return session, user

    def site_owner(site) -> str:
        return owner_scope(site["tenant_id"], site["organization_id"] or "org")

    def site_scope_or_404(site_id: str, user, session):
        return require_site_permission(site_id, user, session)

    def hide_or_404():
        raise HTTPException(status_code=404, detail="content not found")

    def entity_or_404(entity_id: str, user=None, session=None, site_id: str | None = None):
        owner = None
        if site_id and user is not None:
            site = site_scope_or_404(site_id, user, session)
            owner = owner_scope(site["tenant_id"], site["organization_id"] or "org")
        entity = content.resolve_entity(entity_id, owner=owner) if owner else content.get_entity(entity_id)
        if not entity and owner:
            entity = content.resolve_entity(entity_id, owner="platform:template")
        if not entity:
            hide_or_404()
        return entity

    def is_platform(user) -> bool:
        return "platform_admin" in user["roles"]

    def owner_matches(entity, user, session) -> bool:
        if is_platform(user):
            return True
        return entity["tenant_id"] == user["tenantId"] and entity["organization_id"] == session["organization_id"]

    def accessible_bindings(entity, user, session) -> list[Any]:
        rows = conn.execute("SELECT * FROM content_site_bindings WHERE entity_id = ?", (entity["entity_id"],)).fetchall()
        allowed_sites = {row["site_id"] for row in accessible_sites(session, user)}
        visible = []
        for row in rows:
            if is_platform(user) or row["site_id"] in allowed_sites:
                visible.append(row)
        return visible

    def require_entity_scope(entity, user, session, *, owner_write: bool = False):
        bindings = accessible_bindings(entity, user, session)
        if owner_write:
            if not owner_matches(entity, user, session):
                hide_or_404()
            return
        if owner_matches(entity, user, session):
            return
        if entity["owner_scope"] == "platform:template":
            return
        if bindings:
            return
        hide_or_404()

    def scoped_admin_dict(entity, user, session) -> dict[str, Any]:
        payload = content.admin_dict(entity["entity_id"])
        allowed = {row["site_id"] for row in accessible_bindings(entity, user, session)}
        payload["bindings"] = [item for item in payload.get("bindings") or [] if is_platform(user) or item["site_id"] in allowed]
        if not owner_matches(entity, user, session):
            payload["readOnlySource"] = True
            if entity["owner_scope"] != "platform:template":
                payload["payload"] = {}
        return payload

    @app.get("/api/admin/content")
    def admin_content(
        request: Request,
        type: str | None = None,
        siteId: str | None = None,
        state: str | None = None,
        q: str | None = None,
        locale: str | None = None,
        cursor: str | None = None,
        limit: int = 200,
    ):
        session, user = require_studio(request)
        if type and type not in ENTITY_TYPES:
            raise HTTPException(status_code=400, detail="invalid type")
        if state and state not in ENTITY_STATES:
            raise HTTPException(status_code=400, detail="invalid state")
        limit = max(1, min(int(limit), 200))
        needle = sanitize_text(q or "", max_length=80) or None
        fingerprint = _cursor_fingerprint("admin", type, siteId, state, needle, locale)
        after = _decode_cursor(cursor, fingerprint)
        site = site_scope_or_404(siteId, user, session) if siteId else None
        platform = is_platform(user)
        allowed_sites = {row["site_id"] for row in accessible_sites(session, user)}
        viewer = None if platform else {"tenantId": user["tenantId"], "organizationId": session["organization_id"], "siteIds": allowed_sites}
        page, has_more = content.catalog_page(
            limit=limit, viewer=viewer, site=site, entity_type=type, state=state, locale=locale,
            query=needle, include_archived=True, after=after,
        )
        items = []
        for entry in page:
            row, payload = entry["entity"], entry["payload"]
            bindings = entry["bindings"] if platform else [item for item in entry["bindings"] if item["site_id"] in allowed_sites]
            items.append(
                {
                    "entityId": row["entity_id"],
                    "alias": row["public_alias"],
                    "type": row["entity_type"],
                    "slug": row["stable_slug"],
                    "locale": row["locale"],
                    "state": row["state"],
                    "revision": int(row["current_revision"]),
                    "editVersion": int(row["edit_generation"]),
                    "availability": row["availability"],
                    "archived": bool(row["archived"]),
                    "ownerScope": row["owner_scope"],
                    "siteIds": [item["site_id"] for item in bindings],
                    "title": payload.get("title") or payload.get("name") or payload.get("publicDisplayName") or row["stable_slug"],
                    "bindings": bindings,
                    "readOnlySource": not owner_matches(row, user, session),
                }
            )
        next_cursor = _encode_cursor(_sort_key(page[-1]["entity"]), fingerprint) if has_more and page else None
        return no_store({"items": items, "nextCursor": next_cursor, "csrfToken": session["csrf_token"]})

    @app.get("/api/admin/content/types")
    def admin_content_types(request: Request):
        require_studio(request)
        return no_store({"items": registry_snapshot()})

    @app.get("/api/admin/content/schema/{kind}")
    def admin_content_schema(request: Request, kind: str, schemaVersion: str | None = None):
        require_studio(request)
        if kind not in ENTITY_TYPES:
            raise HTTPException(status_code=404, detail="unknown content kind")
        if schemaVersion is not None and schemaVersion not in supported_versions(kind):
            raise HTTPException(status_code=400, detail="unsupported schema version")
        try:
            definition = type_definition(kind)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        payload: dict[str, Any] = {"definition": definition, "schema": None}
        if kind == "article":
            payload["schema"] = article_schema()
        return no_store(payload)

    @app.get("/api/admin/content/options")
    def admin_content_options(
        request: Request,
        siteId: str,
        type: str,
        locale: str = "zh-CN",
        q: str | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ):
        session, user = require_studio(request)
        if type not in ENTITY_TYPES:
            raise HTTPException(status_code=400, detail="invalid type")
        site = site_scope_or_404(siteId, user, session)
        limit = max(1, min(int(limit), 50))
        needle = sanitize_text(q or "", max_length=80) or None
        fingerprint = _cursor_fingerprint("options", type, siteId, None, needle, locale)
        after = _decode_cursor(cursor, fingerprint)
        page, has_more = content.catalog_page(
            limit=limit, owners=sorted({site_owner(site), TEMPLATE_SCOPE}), entity_type=type, locale=locale, query=needle, after=after,
        )
        items = []
        for entry in page:
            row, payload = entry["entity"], entry["payload"]
            published = any(
                item["site_id"] == siteId and item["locale"] == locale and item["currentReleaseId"] for item in entry["bindings"]
            )
            items.append(
                {
                    "entityId": row["entity_id"],
                    "type": row["entity_type"],
                    "slug": row["stable_slug"],
                    "code": str(payload.get("id") or row["stable_slug"]),
                    "title": payload.get("title") or payload.get("name") or payload.get("publicDisplayName") or row["stable_slug"],
                    "hours": payload.get("hours"),
                    "state": row["state"],
                    "revision": int(row["current_revision"]),
                    "publishedOnSite": published,
                    "readOnlySource": row["owner_scope"] == TEMPLATE_SCOPE,
                }
            )
        next_cursor = _encode_cursor(_sort_key(page[-1]["entity"]), fingerprint) if has_more and page else None
        return no_store({"items": items, "nextCursor": next_cursor})

    @app.get("/api/admin/content/conflicts")
    def admin_content_conflicts(request: Request, includeResolved: bool = False):
        _session, user = require_studio(request)
        if not is_platform(user):
            raise HTTPException(status_code=403, detail="platform admin required")
        return no_store({"items": content.list_conflicts(include_resolved=includeResolved)})

    @app.post("/api/admin/content/conflicts/{conflict_id}/resolve")
    async def resolve_content_conflict(request: Request, conflict_id: str):
        session, user = require_studio(request)
        require_csrf(request, session)
        if not is_platform(user):
            raise HTTPException(status_code=403, detail="platform admin required")
        payload = await request.json()
        try:
            with content.transaction():
                result = content.resolve_conflict(conflict_id, resolution=str(payload.get("resolution") or ""), actor=user["subjectId"])
                write_audit(
                    conn,
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource=conflict_id,
                    action=f"content_conflict_{result['resolution']}",
                    commit=False,
                )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return no_store(result)

    @app.get("/api/admin/content/{entity_id}")
    def admin_content_detail(request: Request, entity_id: str, siteId: str | None = None):
        session, user = require_session(request)
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish")):
            raise HTTPException(status_code=403, detail="forbidden")
        entity = entity_or_404(entity_id, user, session, siteId)
        require_entity_scope(entity, user, session)
        payload = scoped_admin_dict(entity, user, session)
        current = content.get_revision(entity["entity_id"], int(entity["current_revision"]))
        previous = content.get_revision(entity["entity_id"], int(entity["current_revision"]) - 1) if int(entity["current_revision"]) > 1 else None
        payload["diff"] = {
            "currentDigest": current["source_digest"] if current else None,
            "previousDigest": previous["source_digest"] if previous else None,
            "changed": bool(previous and current and previous["source_digest"] != current["source_digest"]),
        }
        payload["related"] = _related(content, entity, user, session, accessible_sites)
        payload["previewPath"] = _preview_path(entity["entity_type"], entity["stable_slug"])
        payload["sourceLocked"] = sorted(locked_source_fields(payload.get("payload") or {}, entity["entity_type"]))
        return no_store(payload)

    @app.get("/api/admin/sites/{site_id}/content/{entity_id}/candidate")
    def admin_release_candidate(request: Request, site_id: str, entity_id: str, locale: str = "zh-CN"):
        session, user = require_studio(request)
        site_scope_or_404(site_id, user, session)
        entity = entity_or_404(entity_id, user, session, site_id)
        require_entity_scope(entity, user, session)
        try:
            candidate = content.release_candidate(site_id, entity["entity_id"], locale)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return no_store(candidate)

    @app.post("/api/admin/sites/{site_id}/content/{entity_id}/preview")
    async def create_typed_preview(request: Request, site_id: str, entity_id: str):
        session, user = require_studio(request)
        require_csrf(request, session)
        site_scope_or_404(site_id, user, session)
        entity = entity_or_404(entity_id, user, session, site_id)
        require_entity_scope(entity, user, session)
        payload = await request.json()
        locale = str(payload.get("locale") or "zh-CN")
        binding = content.get_binding(site_id, entity["entity_id"], locale)
        if not binding:
            raise HTTPException(status_code=404, detail="binding not found")
        if int(payload.get("bindingVersion") or 0) != int(binding["edit_version"]):
            raise HTTPException(status_code=409, detail="binding version conflict")
        if int(payload.get("revision") or 0) != int(binding["pinned_revision"]):
            raise HTTPException(status_code=409, detail="preview revision is not the pinned draft")
        if not content.media_refs_approved(site_id, json.loads(binding["media_refs"] or "[]")):
            raise HTTPException(status_code=409, detail="preview media no longer approved")
        claims = {
            "s": site_id,
            "e": entity["entity_id"],
            "l": locale,
            "r": int(binding["pinned_revision"]),
            "g": int(binding["edit_version"]),
            "sub": user["subjectId"],
            "exp": int(time.time()) + PREVIEW_TTL_SECONDS,
        }
        return private_no_store({"handle": _sign_preview(preview_secret, claims), "expiresIn": PREVIEW_TTL_SECONDS})

    @app.get("/api/admin/content-preview/{handle}")
    def read_typed_preview(request: Request, handle: str):
        session, user = require_studio(request)
        claims = _verify_preview(preview_secret, handle)
        if not claims or claims["sub"] != user["subjectId"]:
            raise HTTPException(status_code=404, detail="preview not found")
        site_scope_or_404(claims["s"], user, session)
        entity = entity_or_404(claims["e"], user, session, claims["s"])
        require_entity_scope(entity, user, session)
        binding = content.get_binding(claims["s"], entity["entity_id"], claims["l"])
        if not binding or int(binding["edit_version"]) != claims["g"] or int(binding["pinned_revision"]) != claims["r"]:
            raise HTTPException(status_code=409, detail="draft changed since preview was created")
        if not content.media_refs_approved(claims["s"], json.loads(binding["media_refs"] or "[]")):
            raise HTTPException(status_code=409, detail="preview media no longer approved")
        revision = content.get_revision(entity["entity_id"], claims["r"])
        if not revision:
            raise HTTPException(status_code=404, detail="preview not found")
        typed = json.loads(revision["typed_payload"])
        raw_override = binding["draft_override"] if binding["draft_override"] is not None else binding["approved_override"]
        typed.update({key: value for key, value in json.loads(raw_override or "{}").items() if value})
        item = {
            "entityId": entity["entity_id"],
            "type": entity["entity_type"],
            "slug": binding["slug"],
            "revision": claims["r"],
            "releaseId": None,
            "availability": "planned",
            "payload": public_payload(entity["entity_type"], typed),
        }
        if entity["entity_type"] == "program":
            item["courses"] = [{"id": ref, "slug": None, "title": ref, "hours": None, "unpublished": True} for ref in item["payload"].get("courseRefs") or []]
        page = draft_detail_payload(item)
        return private_no_store(
            {
                "draft": True,
                "siteId": claims["s"],
                "locale": claims["l"],
                "route": _preview_path(entity["entity_type"], binding["slug"]),
                "revision": claims["r"],
                "bindingVersion": claims["g"],
                "role": "reviewer" if has_perm(user, "site.publish") else "editor",
                "facultyGrantPending": entity["entity_type"] == "faculty_profile",
                "page": page,
            }
        )

    @app.get("/api/admin/content/{entity_id}/revisions")
    def admin_content_revisions(request: Request, entity_id: str):
        session, user = require_session(request)
        entity = entity_or_404(entity_id, user, session)
        require_entity_scope(entity, user, session, owner_write=True)
        rows = conn.execute(
            "SELECT revision, state, source_digest, created_at FROM content_revisions WHERE entity_id = ? ORDER BY revision DESC",
            (entity["entity_id"],),
        ).fetchall()
        return no_store({"items": [dict(row) for row in rows]})

    @app.get("/api/admin/sites/{site_id}/content/{entity_id}/releases")
    def admin_site_releases(request: Request, site_id: str, entity_id: str, locale: str = "zh-CN"):
        session, user = require_session(request)
        site_scope_or_404(site_id, user, session)
        entity = entity_or_404(entity_id, user, session, site_id)
        require_entity_scope(entity, user, session)
        rows = content.list_releases(site_id, entity["entity_id"], locale)
        return no_store(
            {
                "items": [
                    {
                        "releaseId": row["release_id"],
                        "revision": row["entity_revision"],
                        "slug": row["slug"],
                        "visible": bool(row["visible"]),
                        "revoked": bool(row["revoked"]),
                        "reviewedAt": row["reviewed_at"],
                    }
                    for row in rows
                ]
            }
        )

    @app.post("/api/admin/content")
    async def create_content(request: Request):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        payload = await request.json()
        entity_type = str(payload.get("type") or "")
        typed = payload.get("payload")
        site_id = str(payload.get("siteId") or "")
        site = site_scope_or_404(site_id, user, session)
        if entity_type not in ENTITY_TYPES or not isinstance(typed, dict):
            raise HTTPException(status_code=422, detail="invalid content")
        if entity_type == "faculty_profile" and not is_platform(user) and "tenant_admin" not in user["roles"]:
            raise HTTPException(status_code=403, detail="faculty profile requires authorized owner")
        platform_template = bool(payload.get("platformTemplate"))
        if platform_template and not is_platform(user):
            raise HTTPException(status_code=403, detail="platform template requires platform admin")
        try:
            with content.transaction():
                result = content.upsert_draft(
                    entity_id="",
                    entity_type=entity_type,
                    tenant_id=site["tenant_id"],
                    organization_id=site["organization_id"] or session["organization_id"],
                    locale=str(payload.get("locale") or site["locale"] or "zh-CN"),
                    stable_slug=str(typed.get("slug") or typed.get("id") or ""),
                    payload=typed,
                    actor=user["subjectId"],
                    platform_template=platform_template,
                    must_create=True,
                )
                write_audit(
                    conn,
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource=result["entityId"],
                    action="content_create",
                    commit=False,
                )
        except (ValueError, ContentConflict) as exc:
            raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 409, detail=str(exc)) from exc
        return no_store(content.admin_dict(result["entityId"]))

    @app.post("/api/admin/content/import/validate")
    async def validate_content_import(request: Request):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        payload = await request.json()
        site_id = str(payload.get("siteId") or "")
        site = site_scope_or_404(site_id, user, session)
        locale = str(payload.get("locale") or site["locale"] or "zh-CN")
        result = dry_run_catalog(
            site_id=site_id,
            store=content,
            media_ids=store.media_ids(site_id),
            tenant_id=site["tenant_id"],
            organization_id=site["organization_id"] or session["organization_id"],
            locale=locale,
            actor=user["subjectId"],
        )
        if result.get("ok") and result.get("dryRunHash") and result.get("expiresAt"):
            content.save_import_proof(
                result["dryRunHash"],
                site_id=site_id,
                tenant_id=site["tenant_id"],
                organization_id=site["organization_id"] or session["organization_id"],
                locale=locale,
                actor=user["subjectId"],
                snapshot={"versions": result.get("snapshot") or [], "conflicts": result.get("conflicts") or []},
                expires_at=result["expiresAt"],
            )
        return no_store(result, 200 if result["ok"] else 400)

    @app.post("/api/admin/content/import/draft")
    async def draft_content_import(request: Request):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        payload = await request.json()
        site_id = str(payload.get("siteId") or "")
        site = site_scope_or_404(site_id, user, session)
        dry_run_hash = str(payload.get("dryRunHash") or "")
        key = str(payload.get("idempotencyKey") or "")
        locale = str(payload.get("locale") or site["locale"] or "zh-CN")
        organization_id = site["organization_id"] or session["organization_id"]
        if not key or len(key) > 80:
            raise HTTPException(status_code=400, detail="idempotencyKey required")
        conflict_policy = str(payload.get("conflictPolicy") or "block")
        media_ids = store.media_ids(site_id)
        try:
            with content.transaction():
                receipt = content.get_import_receipt(key, tenant_id=site["tenant_id"], site_id=site_id, actor=user["subjectId"])
                if receipt:
                    if receipt["dry_run_hash"] != dry_run_hash:
                        raise HTTPException(status_code=409, detail="idempotency conflict")
                    return no_store(json.loads(receipt["result_json"]))
                proof = content.get_import_proof(dry_run_hash)
                if (
                    not proof
                    or proof["site_id"] != site_id
                    or proof["actor"] != user["subjectId"]
                    or proof["tenant_id"] != site["tenant_id"]
                    or (proof["organization_id"] or "") != (organization_id or "")
                    or proof["locale"] != locale
                ):
                    raise HTTPException(status_code=409, detail="dry-run hash mismatch")
                expires = str(proof["expires_at"]).replace("Z", "+00:00")
                if datetime.fromisoformat(expires) <= datetime.now(timezone.utc):
                    raise HTTPException(status_code=409, detail="dry-run expired")
                current = dry_run_catalog(
                    site_id=site_id,
                    store=content,
                    media_ids=media_ids,
                    tenant_id=site["tenant_id"],
                    organization_id=organization_id,
                    locale=locale,
                    actor=user["subjectId"],
                )
                stored = json_snapshot(proof)
                if stored and stored.get("versions") != current.get("snapshot"):
                    raise HTTPException(status_code=409, detail="dry-run snapshot changed")
                if current.get("conflicts") and conflict_policy == "block":
                    raise HTTPException(status_code=409, detail="import conflicts blocked")
                result = import_catalog_draft(
                    content,
                    site_id=site_id,
                    tenant_id=site["tenant_id"],
                    organization_id=organization_id,
                    actor=user["subjectId"],
                    locale=locale,
                    media_ids=media_ids,
                    conflict_policy=conflict_policy,
                    receipt={"key": key, "dryRunHash": dry_run_hash},
                )
                if result.get("ok"):
                    write_audit(
                        conn,
                        actor=user["subjectId"],
                        tenant_id=user["tenantId"],
                        resource=site_id,
                        action="content_import_draft",
                        commit=False,
                    )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not result.get("ok"):
            return no_store(result, 409 if result.get("conflicts") else 400)
        return no_store(result)

    @app.post("/api/admin/sites/{site_id}/content/batch-precheck")
    async def precheck_content_batch(request: Request, site_id: str):
        """Validate many draft payloads per row without writing or publishing anything."""
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        site = site_scope_or_404(site_id, user, session)
        payload = await request.json()
        if payload.get("publish") is True or str(payload.get("mode") or "").lower() == "publish":
            raise HTTPException(status_code=400, detail="batch publish is not allowed")
        items = payload.get("items")
        if not isinstance(items, list) or not items or len(items) > 50:
            raise HTTPException(status_code=422, detail="items required (1-50)")
        locale = str(payload.get("locale") or site["locale"] or "zh-CN")
        scope = owner_scope(site["tenant_id"], site["organization_id"] or session["organization_id"])
        seen_slugs: set[tuple[str, str]] = set()
        results = []
        for index, item in enumerate(items):
            errors: list[dict[str, str]] = []
            entity_type = None
            if not isinstance(item, dict):
                errors.append({"field": "item", "message": "item must be an object"})
            else:
                entity_type = str(item.get("type") or "")
                typed = item.get("payload")
                if entity_type not in ENTITY_TYPES:
                    errors.append({"field": "type", "message": "unsupported entity type"})
                elif not isinstance(typed, dict):
                    errors.append({"field": "payload", "message": "payload must be an object"})
                elif entity_type == "faculty_profile" and not is_platform(user) and "tenant_admin" not in user["roles"]:
                    errors.append({"field": "type", "message": "faculty profile requires authorized owner"})
                else:
                    try:
                        cleaned = validate_typed_payload(entity_type, typed)
                    except ValueError as exc:
                        field = str(exc).split(" ", 1)[0] or "payload"
                        errors.append({"field": field, "message": str(exc)[:200]})
                    else:
                        slug = str(cleaned.get("slug") or "")
                        key = (entity_type, slug)
                        if key in seen_slugs:
                            errors.append({"field": "payload.slug", "message": "duplicate slug in batch"})
                        seen_slugs.add(key)
                        exists = conn.execute(
                            "SELECT 1 FROM content_entities WHERE owner_scope = ? AND entity_type = ? AND locale = ? AND stable_slug = ?",
                            (scope, entity_type, locale, slug),
                        ).fetchone()
                        if exists:
                            errors.append({"field": "payload.slug", "message": "slug already exists in this scope"})
            results.append({"index": index, "ok": not errors, "type": entity_type, "errors": errors})
        return no_store({"siteId": site_id, "ok": all(row["ok"] for row in results), "publishAllowed": False, "items": results})

    async def _transition(request: Request, entity_id: str, *, perm: str, from_states: set[str], to_state: str):
        session, user = require_perm(request, perm)
        require_csrf(request, session)
        payload = await request.json()
        entity = entity_or_404(entity_id, user, session)
        require_entity_scope(entity, user, session, owner_write=True)
        try:
            with content.transaction():
                updated = content.transition(
                    entity["entity_id"],
                    expected_edit_version=int(payload.get("expectedEditVersion") or 0),
                    from_states=from_states,
                    to_state=to_state,
                )
                write_audit(
                    conn,
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource=entity["entity_id"],
                    action=f"content_{to_state}",
                    commit=False,
                )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return no_store(updated)

    @app.post("/api/admin/content/{entity_id}/submit")
    async def submit_content(request: Request, entity_id: str):
        return await _transition(request, entity_id, perm="site.draft", from_states={"draft"}, to_state="submitted")

    @app.post("/api/admin/content/{entity_id}/approve")
    async def approve_content(request: Request, entity_id: str):
        return await _transition(request, entity_id, perm="site.publish", from_states={"submitted"}, to_state="approved")

    @app.post("/api/admin/content/{entity_id}/reject")
    async def reject_content(request: Request, entity_id: str):
        session, user = require_perm(request, "site.publish")
        require_csrf(request, session)
        payload = await request.json()
        if not str(payload.get("reason") or "").strip():
            raise HTTPException(status_code=422, detail="reason required")
        entity = entity_or_404(entity_id, user, session)
        require_entity_scope(entity, user, session, owner_write=True)
        try:
            with content.transaction():
                updated = content.transition(
                    entity["entity_id"],
                    expected_edit_version=int(payload.get("expectedEditVersion") or 0),
                    from_states={"submitted", "approved"},
                    to_state="draft",
                )
                write_audit(
                    conn,
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource=entity["entity_id"],
                    action="content_reject",
                    commit=False,
                )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return no_store(updated)

    @app.post("/api/admin/content/{entity_id}/withdraw")
    async def withdraw_content(request: Request, entity_id: str):
        session, user = require_perm(request, "site.publish")
        require_csrf(request, session)
        payload = await request.json()
        entity = entity_or_404(entity_id, user, session)
        site_id = str(payload.get("siteId") or "")
        if site_id:
            site_scope_or_404(site_id, user, session)
            require_entity_scope(entity, user, session)
            try:
                with content.transaction():
                    binding = content.withdraw_site(site_id, entity["entity_id"], str(payload.get("locale") or "zh-CN"), expected_version=int(payload.get("expectedVersion") or payload.get("expectedEditVersion") or 0))
                    write_audit(
                        conn,
                        actor=user["subjectId"],
                        tenant_id=user["tenantId"],
                        resource=entity["entity_id"],
                        action="content_unpublish_site",
                        commit=False,
                    )
            except ContentConflict as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            return no_store(binding)
        if not payload.get("confirmImpact"):
            raise HTTPException(status_code=422, detail="global withdraw requires confirmImpact")
        require_entity_scope(entity, user, session, owner_write=True)
        try:
            with content.transaction():
                updated = content.withdraw_global(
                    entity["entity_id"],
                    expected_edit_version=int(payload.get("expectedEditVersion") or 0),
                    confirm_impact=True,
                )
                write_audit(
                    conn,
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource=entity["entity_id"],
                    action="content_withdraw_global",
                    commit=False,
                )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return no_store(updated)

    @app.post("/api/admin/content/{entity_id}/archive")
    async def archive_content(request: Request, entity_id: str):
        session, user = require_session(request)
        require_csrf(request, session)
        payload = await request.json()
        entity = entity_or_404(entity_id, user, session)
        require_entity_scope(entity, user, session, owner_write=True)
        needed = "site.draft" if entity["state"] in {"draft", "submitted"} else "site.publish"
        if not has_perm(user, needed):
            raise HTTPException(status_code=403, detail="forbidden")
        try:
            with content.transaction():
                updated = content.transition(
                    entity["entity_id"],
                    expected_edit_version=int(payload.get("expectedEditVersion") or 0),
                    from_states={"draft", "submitted", "approved", "published", "withdrawn"},
                    to_state="archived",
                )
                write_audit(
                    conn,
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource=entity["entity_id"],
                    action="content_archived",
                    commit=False,
                )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return no_store(updated)

    @app.post("/api/admin/sites/{site_id}/content/bind")
    async def bind_content(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        site = site_scope_or_404(site_id, user, session)
        payload = await request.json()
        entity_id = str(payload.get("entityId") or "")
        entity = entity_or_404(entity_id, user, session, site_id)
        require_entity_scope(entity, user, session)
        if entity["owner_scope"] != "platform:template" and (
            entity["tenant_id"] != site["tenant_id"]
            or (site["organization_id"] and entity["organization_id"] != site["organization_id"])
        ):
            hide_or_404()
        locale = str(payload.get("locale") or "zh-CN")
        try:
            with content.transaction():
                binding = content.bind_site(
                    site_id=site_id,
                    entity_id=entity["entity_id"],
                    locale=locale,
                    pinned_revision=int(payload.get("pinnedRevision") or entity["current_revision"]),
                    slug=str(payload.get("slug") or entity["stable_slug"]),
                    expected_version=payload.get("expectedVersion"),
                    override=payload.get("override"),
                    visible=bool(payload.get("visible", True)),
                    ordering=int(payload.get("ordering") or 0),
                    media_refs=payload.get("mediaRefs"),
                )
                write_audit(
                    conn,
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource=entity["entity_id"],
                    action="content_bind",
                    commit=False,
                )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return no_store(binding)

    @app.post("/api/admin/sites/{site_id}/content/publish")
    async def publish_content_binding(request: Request, site_id: str):
        session, user = require_perm(request, "site.publish")
        require_csrf(request, session)
        site = site_scope_or_404(site_id, user, session)
        payload = await request.json()
        entity_id = str(payload.get("entityId") or "")
        entity = entity_or_404(entity_id, user, session, site_id)
        require_entity_scope(entity, user, session)
        try:
            with content.transaction():
                binding = content.publish_binding(
                    site_id,
                    entity["entity_id"],
                    str(payload.get("locale") or "zh-CN"),
                    expected_version=int(payload.get("expectedVersion") or 0),
                    reviewer=user["subjectId"],
                    candidate_digest=str(payload.get("candidateDigest") or ""),
                )
                write_audit(
                    conn,
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource=entity["entity_id"],
                    action="content_publish",
                    commit=False,
                )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return no_store(binding)

    @app.post("/api/admin/sites/{site_id}/content/rollback")
    async def rollback_content_binding(request: Request, site_id: str):
        session, user = require_perm(request, "site.publish")
        require_csrf(request, session)
        site = site_scope_or_404(site_id, user, session)
        payload = await request.json()
        entity = entity_or_404(str(payload.get("entityId") or ""), user, session, site_id)
        require_entity_scope(entity, user, session)
        try:
            with content.transaction():
                binding = content.rollback_binding(
                    site_id,
                    entity["entity_id"],
                    str(payload.get("locale") or "zh-CN"),
                    revision=int(payload.get("revision") or 0),
                    release_id=str(payload.get("releaseId") or "") or None,
                    expected_version=int(payload.get("expectedVersion") or 0),
                )
                write_audit(
                    conn,
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource=entity["entity_id"],
                    action="content_rollback",
                    commit=False,
                )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return no_store(binding)

    @app.post("/api/admin/sites/{site_id}/content/unpublish")
    async def unpublish_content_binding(request: Request, site_id: str):
        session, user = require_perm(request, "site.publish")
        require_csrf(request, session)
        site_scope_or_404(site_id, user, session)
        payload = await request.json()
        entity = entity_or_404(str(payload.get("entityId") or ""), user, session, site_id)
        require_entity_scope(entity, user, session)
        try:
            with content.transaction():
                binding = content.withdraw_site(
                    site_id,
                    entity["entity_id"],
                    str(payload.get("locale") or "zh-CN"),
                    expected_version=int(payload.get("expectedVersion") or 0),
                )
                write_audit(
                    conn,
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource=entity["entity_id"],
                    action="content_unpublish_site",
                    commit=False,
                )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return no_store(binding)

    @app.post("/api/admin/content/{entity_id}/revisions")
    async def revise_content(request: Request, entity_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        payload = await request.json()
        entity = entity_or_404(entity_id, user, session)
        require_entity_scope(entity, user, session, owner_write=True)
        typed = payload.get("payload")
        if not isinstance(typed, dict):
            raise HTTPException(status_code=400, detail="payload required")
        try:
            with content.transaction():
                result = content.upsert_draft(
                    entity_id=entity["entity_id"],
                    entity_type=entity["entity_type"],
                    tenant_id=entity["tenant_id"],
                    organization_id=entity["organization_id"],
                    locale=entity["locale"],
                    stable_slug=entity["stable_slug"],
                    payload=typed,
                    actor=user["subjectId"],
                    expected_generation=int(payload.get("expectedEditVersion") or 0),
                    studio_edit=True,
                )
                write_audit(
                    conn,
                    actor=user["subjectId"],
                    tenant_id=user["tenantId"],
                    resource=entity["entity_id"],
                    action="content_revision",
                    commit=False,
                )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return no_store({**content.admin_dict(entity["entity_id"]), "unchanged": result["unchanged"]})

    @app.api_route("/api/public/content/{entity_type}", methods=["GET", "HEAD"])
    def public_content_list(request: Request, entity_type: str, locale: str | None = None):
        if not getattr(request.app.state.settings, "typed_overlay_enabled", True):
            raise HTTPException(status_code=404, detail="not found")
        binding = binding_or_404(request)
        if binding.surface != "public" and not getattr(request.app.state.settings, "dev_single_host", False):
            raise HTTPException(status_code=404, detail="unknown host")
        mapped = {
            "courses": "course",
            "programs": "program",
            "products": "product",
            "projects": "project_template",
            "faculty": "faculty_role",
            "faqs": "faq",
            "articles": "article",
            "services": "service_offer",
            "cases": "case_study",
            "insights": "insight",
        }.get(entity_type, entity_type)
        if mapped not in ENTITY_TYPES or mapped == "consult_rule":
            raise HTTPException(status_code=404, detail="not found")
        chosen = locale or binding.locale
        items = content.published_bindings(binding.site_id, chosen, entity_type=mapped)
        if mapped == "faq":
            items = [item for item in items if faq_visible(item)]
        if mapped == "article":
            items = [
                resolved
                for resolved in (resolve_article_item(content, binding.site_id, chosen, item) for item in items)
                if resolved is not None
            ]
        if mapped == "faculty_role":
            items += content.published_bindings(binding.site_id, chosen, entity_type="faculty_profile")
        public_items = [_public_api_item(item) for item in items]
        if request.method == "HEAD":
            return JSONResponse({}, headers={"Cache-Control": "no-store"})
        return no_store({"items": public_items, "facultyPending": mapped == "faculty_role" and not any(item["type"] == "faculty_profile" for item in items)})

    @app.api_route("/api/public/content/{entity_type}/{slug}", methods=["GET", "HEAD"])
    def public_content_detail(request: Request, entity_type: str, slug: str, locale: str | None = None):
        if not getattr(request.app.state.settings, "typed_overlay_enabled", True):
            raise HTTPException(status_code=404, detail="not found")
        binding = binding_or_404(request)
        if binding.surface != "public" and not getattr(request.app.state.settings, "dev_single_host", False):
            raise HTTPException(status_code=404, detail="unknown host")
        item = content.published_by_slug(binding.site_id, locale or binding.locale, slug)
        mapped = {
            "courses": "course",
            "programs": "program",
            "products": "product",
            "projects": "project_template",
            "faculty": "faculty_role",
            "faqs": "faq",
            "articles": "article",
            "services": "service_offer",
            "cases": "case_study",
            "insights": "insight",
        }.get(entity_type, entity_type)
        if mapped == "consult_rule":
            raise HTTPException(status_code=404, detail="not found")
        if not item or (mapped != "faculty_role" and item["type"] != mapped) or (mapped == "faculty_role" and item["type"] not in {"faculty_role", "faculty_profile"}):
            raise HTTPException(status_code=404, detail="not found")
        if mapped == "faq" and not faq_visible(item):
            raise HTTPException(status_code=404, detail="not found")
        if mapped == "article":
            item = resolve_article_item(content, binding.site_id, locale or binding.locale, item)
            if item is None:
                raise HTTPException(status_code=404, detail="not found")
        if request.method == "HEAD":
            return JSONResponse({}, headers={"Cache-Control": "no-store"})
        return no_store(_public_api_item(item))


PREVIEW_TTL_SECONDS = 600


def _sort_key(row) -> tuple[str, str, str]:
    return (row["entity_type"], row["stable_slug"], row["entity_id"])


def _cursor_fingerprint(*filters: str | None) -> str:
    return hashlib.sha256(json.dumps(list(filters), ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _encode_cursor(key: tuple[str, str, str], fingerprint: str) -> str:
    return base64.urlsafe_b64encode(json.dumps([*key, fingerprint]).encode("utf-8")).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str | None, fingerprint: str) -> tuple[str, str, str] | None:
    if not cursor:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        value = json.loads(raw)
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="invalid cursor") from exc
    if not isinstance(value, list) or len(value) != 4 or not all(isinstance(item, str) for item in value):
        raise HTTPException(status_code=400, detail="invalid cursor")
    if value[3] != fingerprint:
        raise HTTPException(status_code=400, detail="cursor does not match the current filters")
    return (value[0], value[1], value[2])


def _sign_preview(secret: str, claims: dict[str, Any]) -> str:
    if not secret:
        raise HTTPException(status_code=503, detail="preview signing unavailable")
    body = base64.urlsafe_b64encode(json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    mac = hmac.new(secret.encode("utf-8"), b"typed-preview." + body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{mac}"


def _verify_preview(secret: str, handle: str) -> dict[str, Any] | None:
    if not secret or "." not in handle or len(handle) > 2048:
        return None
    body, mac = handle.rsplit(".", 1)
    expected = hmac.new(secret.encode("utf-8"), b"typed-preview." + body.encode("ascii", "ignore"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(mac, expected):
        return None
    try:
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(claims, dict) or int(claims.get("exp") or 0) <= int(time.time()):
        return None
    return claims


def json_snapshot(proof) -> dict[str, Any] | None:
    try:
        return json.loads(proof["snapshot_json"])
    except (TypeError, ValueError, KeyError):
        return None


def _public_api_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "entityId": item["entityId"],
        "type": item["type"],
        "slug": item["slug"],
        "revision": item["revision"],
        "releaseId": item.get("releaseId"),
        "availability": item.get("availability") or "planned",
        "enrollOpen": False,
        "payload": item["payload"],
    }


def _preview_path(entity_type: str, slug: str) -> str:
    return registry_preview_path(entity_type, slug)


def _related(content: ContentStore, entity, user, session, accessible_sites_fn) -> list[dict[str, Any]]:
    is_platform = "platform_admin" in (user.get("roles") or [])
    sites = accessible_sites_fn(session, user)
    allowed_site_ids = {row["site_id"] for row in sites}
    if is_platform:
        allowed_scopes: set[str] | None = None
        can_edit_source = True
    else:
        allowed_scopes = {
            owner_scope(row["tenant_id"], str(row["organization_id"] or ""))
            for row in sites
            if row["organization_id"]
        }
        if session and session["organization_id"]:
            allowed_scopes.add(owner_scope(user["tenantId"], str(session["organization_id"])))
        can_edit_source = entity["owner_scope"] != TEMPLATE_SCOPE and entity["owner_scope"] in allowed_scopes
    related = content.related_entities(entity["entity_id"], allowed_owner_scopes=allowed_scopes)
    if not can_edit_source:
        # Read-only bindings/shared templates cannot repair refs: hide authored unresolved raw values.
        related = [item for item in related if not item.get("unresolved")]
    if entity["entity_type"] == "product":
        current = content.admin_dict(entity["entity_id"])
        payload = current.get("payload") or {}
        for site_id in payload.get("relatedSiteIds") or []:
            if str(site_id) in allowed_site_ids:
                related.append({"entityId": str(site_id), "type": "site", "title": str(site_id), "relation": "relatedSite"})
    return related
