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
from .content_public import draft_detail_payload
from .content_store import TEMPLATE_SCOPE, ContentConflict, ContentStore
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
        after = _decode_cursor(cursor)
        site = site_scope_or_404(siteId, user, session) if siteId else None
        rows = content.list_entities(entity_type=type, state=state, query=sanitize_text(q or "", max_length=80) or None, include_archived=True)
        rows = [row for row in rows if (not locale or row["locale"] == locale) and (after is None or _sort_key(row) > after)]
        rows.sort(key=_sort_key)
        allowed_sites = {row["site_id"] for row in accessible_sites(session, user)}
        items = []
        items_rows: list[Any] = []
        next_cursor = None
        for row in rows:
            if len(items) >= limit:
                next_cursor = _encode_cursor(_sort_key(items_rows[-1]))
                break
            bindings = accessible_bindings(row, user, session)
            site_ids = [item["site_id"] for item in bindings]
            template = row["owner_scope"] == "platform:template"
            if siteId and siteId not in site_ids and not template and not (site and row["tenant_id"] == site["tenant_id"] and row["organization_id"] == (site["organization_id"] or row["organization_id"])):
                if siteId not in site_ids:
                    continue
            if not is_platform(user) and not template and not owner_matches(row, user, session) and not (set(site_ids) & allowed_sites):
                continue
            if not is_platform(user) and not template and not site_ids and not owner_matches(row, user, session):
                continue
            detail = scoped_admin_dict(row, user, session)
            payload = content.admin_dict(row["entity_id"]).get("payload") or {}
            items_rows.append(row)
            items.append(
                {
                    "entityId": detail["entityId"],
                    "alias": detail.get("alias"),
                    "type": detail["type"],
                    "slug": detail["slug"],
                    "locale": detail["locale"],
                    "state": detail["state"],
                    "revision": detail["revision"],
                    "editVersion": detail["editVersion"],
                    "availability": detail["availability"],
                    "archived": detail["archived"],
                    "ownerScope": detail["ownerScope"],
                    "siteIds": site_ids,
                    "title": payload.get("title") or payload.get("name") or payload.get("publicDisplayName") or detail["slug"],
                    "bindings": detail.get("bindings") or [],
                    "readOnlySource": detail.get("readOnlySource", False),
                }
            )
        return no_store({"items": items, "nextCursor": next_cursor, "csrfToken": session["csrf_token"]})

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
        after = _decode_cursor(cursor)
        owners = {site_owner(site), TEMPLATE_SCOPE}
        needle = sanitize_text(q or "", max_length=80) or None
        rows = [
            row
            for row in content.list_entities(entity_type=type, query=needle)
            if row["owner_scope"] in owners and row["locale"] == locale and (after is None or _sort_key(row) > after)
        ]
        rows.sort(key=_sort_key)
        page = rows[:limit]
        items = []
        for row in page:
            payload = content.admin_dict(row["entity_id"]).get("payload") or {}
            pointer = content.get_pointer(siteId, row["entity_id"], locale)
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
                    "publishedOnSite": bool(pointer and pointer["current_release_id"]),
                    "readOnlySource": row["owner_scope"] == TEMPLATE_SCOPE,
                }
            )
        next_cursor = _encode_cursor(_sort_key(page[-1])) if len(rows) > limit and page else None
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
            result = content.resolve_conflict(conflict_id, resolution=str(payload.get("resolution") or ""), actor=user["subjectId"])
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=conflict_id, action=f"content_conflict_{result['resolution']}")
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
        payload["related"] = _related(content, entity, user, session)
        payload["previewPath"] = _preview_path(entity["entity_type"], entity["stable_slug"])
        payload["sourceLocked"] = sorted(_locked_source_fields(payload.get("payload") or {}, entity["entity_type"]))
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
            )
        except (ValueError, ContentConflict) as exc:
            raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 409, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=result["entityId"], action="content_create")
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
        receipt = content.get_import_receipt(key, tenant_id=site["tenant_id"], site_id=site_id, actor=user["subjectId"])
        if receipt:
            if receipt["dry_run_hash"] != dry_run_hash:
                raise HTTPException(status_code=409, detail="idempotency conflict")
            return no_store(json.loads(receipt["result_json"]))
        proof = content.get_import_proof(dry_run_hash)
        if not proof or proof["site_id"] != site_id or proof["actor"] != user["subjectId"] or proof["tenant_id"] != site["tenant_id"]:
            raise HTTPException(status_code=409, detail="dry-run hash mismatch")
        expires = str(proof["expires_at"]).replace("Z", "+00:00")
        if datetime.fromisoformat(expires) <= datetime.now(timezone.utc):
            raise HTTPException(status_code=409, detail="dry-run expired")
        current = dry_run_catalog(
            site_id=site_id,
            store=content,
            media_ids=store.media_ids(site_id),
            tenant_id=site["tenant_id"],
            organization_id=organization_id,
            locale=locale,
            actor=user["subjectId"],
        )
        versions_now = current.get("snapshot")
        stored = json_snapshot(proof)
        if stored and stored.get("versions") != versions_now:
            raise HTTPException(status_code=409, detail="dry-run snapshot changed")
        conflict_policy = str(payload.get("conflictPolicy") or "block")
        if current.get("conflicts") and conflict_policy == "block":
            raise HTTPException(status_code=409, detail="import conflicts blocked")
        try:
            result = import_catalog_draft(
                content,
                site_id=site_id,
                tenant_id=site["tenant_id"],
                organization_id=organization_id,
                actor=user["subjectId"],
                locale=locale,
                media_ids=store.media_ids(site_id),
                conflict_policy=conflict_policy,
                receipt={"key": key, "dryRunHash": dry_run_hash},
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not result.get("ok"):
            return no_store(result, 409 if result.get("conflicts") else 400)
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=site_id, action="content_import_draft")
        return no_store(result)

    async def _transition(request: Request, entity_id: str, *, perm: str, from_states: set[str], to_state: str):
        session, user = require_perm(request, perm)
        require_csrf(request, session)
        payload = await request.json()
        entity = entity_or_404(entity_id, user, session)
        require_entity_scope(entity, user, session, owner_write=True)
        try:
            updated = content.transition(
                entity["entity_id"],
                expected_edit_version=int(payload.get("expectedEditVersion") or 0),
                from_states=from_states,
                to_state=to_state,
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity["entity_id"], action=f"content_{to_state}")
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
            updated = content.transition(
                entity["entity_id"],
                expected_edit_version=int(payload.get("expectedEditVersion") or 0),
                from_states={"submitted", "approved"},
                to_state="draft",
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity["entity_id"], action="content_reject")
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
                binding = content.withdraw_site(site_id, entity["entity_id"], str(payload.get("locale") or "zh-CN"), expected_version=int(payload.get("expectedVersion") or payload.get("expectedEditVersion") or 0))
            except ContentConflict as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity["entity_id"], action="content_unpublish_site")
            return no_store(binding)
        if not payload.get("confirmImpact"):
            raise HTTPException(status_code=422, detail="global withdraw requires confirmImpact")
        require_entity_scope(entity, user, session, owner_write=True)
        try:
            updated = content.withdraw_global(
                entity["entity_id"],
                expected_edit_version=int(payload.get("expectedEditVersion") or 0),
                confirm_impact=True,
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity["entity_id"], action="content_withdraw_global")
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
            updated = content.transition(
                entity["entity_id"],
                expected_edit_version=int(payload.get("expectedEditVersion") or 0),
                from_states={"draft", "submitted", "approved", "published", "withdrawn"},
                to_state="archived",
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity["entity_id"], action="content_archived")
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
        if payload.get("expectedVersion") is None and content.get_binding(site_id, entity["entity_id"], locale):
            raise HTTPException(status_code=409, detail="expectedVersion required to overwrite an existing binding")
        try:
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
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity["entity_id"], action="content_bind")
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
            binding = content.publish_binding(
                site_id,
                entity["entity_id"],
                str(payload.get("locale") or "zh-CN"),
                expected_version=int(payload.get("expectedVersion") or 0),
                reviewer=user["subjectId"],
                candidate_digest=str(payload.get("candidateDigest") or ""),
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity["entity_id"], action="content_publish")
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
            binding = content.rollback_binding(
                site_id,
                entity["entity_id"],
                str(payload.get("locale") or "zh-CN"),
                revision=int(payload.get("revision") or 0),
                release_id=str(payload.get("releaseId") or "") or None,
                expected_version=int(payload.get("expectedVersion") or 0),
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity["entity_id"], action="content_rollback")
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
            binding = content.withdraw_site(
                site_id,
                entity["entity_id"],
                str(payload.get("locale") or "zh-CN"),
                expected_version=int(payload.get("expectedVersion") or 0),
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity["entity_id"], action="content_unpublish_site")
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
        current = content.admin_dict(entity["entity_id"]).get("payload") or {}
        locked = _locked_source_fields(current, entity["entity_type"])
        if any(typed.get(field) != current.get(field) for field in locked):
            raise HTTPException(status_code=422, detail="source-owned fields are read-only; edit marketing fields or site override")
        try:
            validate_typed_payload(entity["entity_type"], typed, allow_verified=_verified_claims_unchanged(entity["entity_type"], typed, current))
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
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity["entity_id"], action="content_revision")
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
        }.get(entity_type, entity_type)
        if mapped not in ENTITY_TYPES:
            raise HTTPException(status_code=404, detail="not found")
        chosen = locale or binding.locale
        items = content.published_bindings(binding.site_id, chosen, entity_type=mapped)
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
        }.get(entity_type, entity_type)
        if not item or (mapped != "faculty_role" and item["type"] != mapped) or (mapped == "faculty_role" and item["type"] not in {"faculty_role", "faculty_profile"}):
            raise HTTPException(status_code=404, detail="not found")
        if request.method == "HEAD":
            return JSONResponse({}, headers={"Cache-Control": "no-store"})
        return no_store(_public_api_item(item))


PREVIEW_TTL_SECONDS = 600
SOURCE_LOCKED = {
    "course": ("sourceCourseId", "sourceRevision", "modules", "hours"),
    "program": ("sourceProgramId", "sourceRevision", "courseRefs"),
    "product": ("registryRef", "sourceRegistryId", "capabilityClaimsState"),
    "faculty_profile": (
        "providerRef", "subjectRef", "grantVersion", "consentGrant", "aiTeacherRef", "courseRevision", "knowledgeRevision",
        "publicDisplayName", "verifiedCredentialClaims", "portraitRef", "expiry", "scope", "verificationRef", "kind", "aiLabeled",
    ),
}


def _locked_source_fields(payload: dict[str, Any], entity_type: str) -> set[str]:
    """Once an entity is mapped to an authoritative source, its source facts are read-only in the studio."""
    if entity_type == "faculty_profile":
        return set(SOURCE_LOCKED[entity_type]) if payload.get("subjectRef") else set()
    if entity_type == "product":
        return set(SOURCE_LOCKED[entity_type])
    source_key = {"course": "sourceCourseId", "program": "sourceProgramId"}.get(entity_type)
    if source_key and payload.get(source_key):
        return set(SOURCE_LOCKED[entity_type])
    return set()


def _verified_claims_unchanged(entity_type: str, typed: dict[str, Any], current: dict[str, Any]) -> bool:
    """Studio edits may carry verified product claims forward unchanged; they can never mint or alter one."""
    if entity_type != "product":
        return False

    def verified(payload: dict[str, Any]) -> list[tuple[str, Any]]:
        return [
            (str(item.get("text") or ""), item.get("proofRef"))
            for item in payload.get("features") or []
            if isinstance(item, dict) and item.get("claimState") == "verified"
        ]

    claimed = verified(typed)
    if not claimed:
        return False
    existing = verified(current)
    return all(claimed.count(item) <= existing.count(item) for item in claimed)


def _sort_key(row) -> tuple[str, str, str]:
    return (row["entity_type"], row["stable_slug"], row["entity_id"])


def _encode_cursor(key: tuple[str, str, str]) -> str:
    return base64.urlsafe_b64encode(json.dumps(list(key)).encode("utf-8")).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str | None) -> tuple[str, str, str] | None:
    if not cursor:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        value = json.loads(raw)
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="invalid cursor") from exc
    if not isinstance(value, list) or len(value) != 3 or not all(isinstance(item, str) for item in value):
        raise HTTPException(status_code=400, detail="invalid cursor")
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
    return {
        "course": f"/courses/{slug}",
        "program": f"/programs/{slug}",
        "product": f"/products/{slug}",
        "faculty_role": f"/faculty/{slug}",
        "faculty_profile": f"/faculty/{slug}",
        "project_template": f"/projects/{slug}",
    }.get(entity_type, "/")


def _related(content: ContentStore, entity, user, session) -> list[dict[str, str]]:
    current = content.admin_dict(entity["entity_id"])
    payload = current.get("payload") or {}
    related: list[dict[str, str]] = []
    owner = entity["owner_scope"]
    if entity["entity_type"] == "course":
        course_id = str(payload.get("id") or "")
        for row in content.list_entities(entity_type="program", owner=owner):
            program = content.admin_dict(row["entity_id"])
            if course_id and course_id in ((program.get("payload") or {}).get("courseRefs") or []):
                related.append({"entityId": program["entityId"], "type": "program", "title": (program.get("payload") or {}).get("title") or program["slug"]})
    elif entity["entity_type"] == "program":
        wanted = set((payload.get("courseRefs") or []))
        for row in content.list_entities(entity_type="course", owner=owner):
            course = content.admin_dict(row["entity_id"])
            course_id = str((course.get("payload") or {}).get("id") or "")
            if course_id in wanted:
                related.append({"entityId": course["entityId"], "type": "course", "title": (course.get("payload") or {}).get("title") or course["slug"]})
    elif entity["entity_type"] == "product":
        for site_id in payload.get("relatedSiteIds") or []:
            related.append({"entityId": str(site_id), "type": "site", "title": str(site_id)})
    return related
