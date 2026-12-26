"""Admin and public HTTP routes for the typed content library."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .audit import write_audit
from .content_import import catalog_hash, dry_run_catalog, import_catalog_draft
from .content_store import ContentConflict, ContentStore
from .content_types import ENTITY_TYPES, validate_typed_payload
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
) -> None:
    def no_store(payload: Any, status: int = 200) -> JSONResponse:
        return JSONResponse(payload, status_code=status, headers={"Cache-Control": "no-store"})

    def site_scope_or_404(site_id: str, user, session):
        return require_site_permission(site_id, user, session)

    def entity_or_404(entity_id: str):
        entity = content.get_entity(entity_id)
        if not entity:
            raise HTTPException(status_code=404, detail="content not found")
        return entity

    def require_entity_scope(entity, user, session):
        rows = conn.execute("SELECT site_id FROM content_site_bindings WHERE entity_id = ?", (entity["entity_id"],)).fetchall()
        if not rows:
            if entity["tenant_id"] != user["tenantId"] and "platform_admin" not in user["roles"]:
                raise HTTPException(status_code=403, detail="content permission denied")
            return
        allowed = False
        for row in rows:
            try:
                require_site_permission(row["site_id"], user, session)
                allowed = True
                break
            except HTTPException:
                continue
        if not allowed:
            raise HTTPException(status_code=403, detail="content permission denied")

    @app.get("/api/admin/content")
    def admin_content(
        request: Request,
        type: str | None = None,
        siteId: str | None = None,
        state: str | None = None,
        q: str | None = None,
    ):
        session, user = require_session(request)
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish")):
            raise HTTPException(status_code=403, detail="forbidden")
        if type and type not in ENTITY_TYPES:
            raise HTTPException(status_code=400, detail="invalid type")
        if siteId:
            site_scope_or_404(siteId, user, session)
        rows = content.list_entities(entity_type=type, state=state, query=sanitize_text(q or "", max_length=80) or None, include_archived=True)
        allowed_sites = {row["site_id"] for row in accessible_sites(session, user)}
        items = []
        for row in rows:
            bindings = conn.execute("SELECT site_id FROM content_site_bindings WHERE entity_id = ?", (row["entity_id"],)).fetchall()
            site_ids = [item["site_id"] for item in bindings]
            if siteId and siteId not in site_ids:
                continue
            if "platform_admin" not in user["roles"] and site_ids and not (set(site_ids) & allowed_sites):
                continue
            if "platform_admin" not in user["roles"] and row["tenant_id"] != user["tenantId"]:
                continue
            detail = content.admin_dict(row["entity_id"])
            payload = detail.get("payload") or {}
            items.append(
                {
                    "entityId": detail["entityId"],
                    "type": detail["type"],
                    "slug": detail["slug"],
                    "state": detail["state"],
                    "revision": detail["revision"],
                    "editVersion": detail["editVersion"],
                    "availability": detail["availability"],
                    "archived": detail["archived"],
                    "siteIds": site_ids,
                    "title": payload.get("title") or payload.get("name") or payload.get("publicDisplayName") or detail["slug"],
                    "bindings": detail.get("bindings") or [],
                }
            )
        return no_store({"items": items, "csrfToken": session["csrf_token"]})

    @app.get("/api/admin/content/{entity_id}")
    def admin_content_detail(request: Request, entity_id: str):
        session, user = require_session(request)
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish")):
            raise HTTPException(status_code=403, detail="forbidden")
        entity = entity_or_404(entity_id)
        require_entity_scope(entity, user, session)
        payload = content.admin_dict(entity_id)
        current = content.get_revision(entity_id, int(entity["current_revision"]))
        previous = content.get_revision(entity_id, int(entity["current_revision"]) - 1) if int(entity["current_revision"]) > 1 else None
        payload["diff"] = {
            "currentDigest": current["source_digest"] if current else None,
            "previousDigest": previous["source_digest"] if previous else None,
            "changed": bool(previous and current and previous["source_digest"] != current["source_digest"]),
        }
        payload["related"] = _related(content, entity)
        payload["previewPath"] = _preview_path(entity["entity_type"], entity["stable_slug"])
        return no_store(payload)

    @app.post("/api/admin/content/import/validate")
    async def validate_content_import(request: Request):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        payload = await request.json()
        site_id = str(payload.get("siteId") or "")
        site_scope_or_404(site_id, user, session)
        result = dry_run_catalog(site_id=site_id, store=content, media_ids=store.media_ids(site_id))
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
        if not key or len(key) > 80:
            raise HTTPException(status_code=400, detail="idempotencyKey required")
        expected = catalog_hash()
        if dry_run_hash != expected:
            raise HTTPException(status_code=409, detail="dry-run hash mismatch")
        receipt = content.get_import_receipt(key)
        if receipt:
            if receipt["dry_run_hash"] != dry_run_hash or receipt["site_id"] != site_id:
                raise HTTPException(status_code=409, detail="idempotency conflict")
            import json

            return no_store(json.loads(receipt["result_json"]))
        try:
            result = import_catalog_draft(
                content,
                site_id=site_id,
                tenant_id=site["tenant_id"],
                organization_id=site["organization_id"] or session["organization_id"],
                actor=user["subjectId"],
                locale=site["locale"],
                media_ids=store.media_ids(site_id),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not result.get("ok"):
            return no_store(result, 400)
        content.save_import_receipt(key, dry_run_hash, site_id, user["subjectId"], result)
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=site_id, action="content_import_draft")
        return no_store(result)

    async def _transition(request: Request, entity_id: str, *, perm: str, from_states: set[str], to_state: str):
        session, user = require_perm(request, perm)
        require_csrf(request, session)
        payload = await request.json()
        entity = entity_or_404(entity_id)
        require_entity_scope(entity, user, session)
        try:
            updated = content.transition(
                entity_id,
                expected_edit_version=int(payload.get("expectedEditVersion") or 0),
                from_states=from_states,
                to_state=to_state,
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity_id, action=f"content_{to_state}")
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
        entity = entity_or_404(entity_id)
        require_entity_scope(entity, user, session)
        try:
            updated = content.transition(
                entity_id,
                expected_edit_version=int(payload.get("expectedEditVersion") or 0),
                from_states={"submitted", "approved"},
                to_state="draft",
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity_id, action="content_reject")
        return no_store(updated)

    @app.post("/api/admin/content/{entity_id}/withdraw")
    async def withdraw_content(request: Request, entity_id: str):
        return await _transition(request, entity_id, perm="site.publish", from_states={"published", "approved"}, to_state="withdrawn")

    @app.post("/api/admin/content/{entity_id}/archive")
    async def archive_content(request: Request, entity_id: str):
        session, user = require_session(request)
        require_csrf(request, session)
        payload = await request.json()
        entity = entity_or_404(entity_id)
        require_entity_scope(entity, user, session)
        needed = "site.draft" if entity["state"] in {"draft", "submitted"} else "site.publish"
        if not has_perm(user, needed):
            raise HTTPException(status_code=403, detail="forbidden")
        try:
            updated = content.transition(
                entity_id,
                expected_edit_version=int(payload.get("expectedEditVersion") or 0),
                from_states={"draft", "submitted", "approved", "published", "withdrawn"},
                to_state="archived",
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity_id, action="content_archived")
        return no_store(updated)

    @app.post("/api/admin/sites/{site_id}/content/bind")
    async def bind_content(request: Request, site_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        site_scope_or_404(site_id, user, session)
        payload = await request.json()
        entity_id = str(payload.get("entityId") or "")
        entity = entity_or_404(entity_id)
        require_entity_scope(entity, user, session)
        try:
            binding = content.bind_site(
                site_id=site_id,
                entity_id=entity_id,
                locale=str(payload.get("locale") or "zh-CN"),
                pinned_revision=int(payload.get("pinnedRevision") or entity["current_revision"]),
                slug=str(payload.get("slug") or entity["stable_slug"]),
                expected_version=payload.get("expectedVersion"),
                override=payload.get("override"),
                visible=bool(payload.get("visible", True)),
                ordering=int(payload.get("ordering") or 0),
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity_id, action="content_bind")
        return no_store(binding)

    @app.post("/api/admin/sites/{site_id}/content/publish")
    async def publish_content_binding(request: Request, site_id: str):
        session, user = require_perm(request, "site.publish")
        require_csrf(request, session)
        site_scope_or_404(site_id, user, session)
        payload = await request.json()
        entity_id = str(payload.get("entityId") or "")
        entity = entity_or_404(entity_id)
        require_entity_scope(entity, user, session)
        try:
            binding = content.publish_binding(
                site_id,
                entity_id,
                str(payload.get("locale") or "zh-CN"),
                expected_version=int(payload.get("expectedVersion") or 0),
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity_id, action="content_publish")
        return no_store(binding)

    @app.post("/api/admin/sites/{site_id}/content/rollback")
    async def rollback_content_binding(request: Request, site_id: str):
        session, user = require_perm(request, "site.publish")
        require_csrf(request, session)
        site_scope_or_404(site_id, user, session)
        payload = await request.json()
        try:
            binding = content.rollback_binding(
                site_id,
                str(payload.get("entityId") or ""),
                str(payload.get("locale") or "zh-CN"),
                revision=int(payload.get("revision") or 0),
                expected_version=int(payload.get("expectedVersion") or 0),
            )
        except ContentConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=str(payload.get("entityId") or ""), action="content_rollback")
        return no_store(binding)

    @app.post("/api/admin/content/{entity_id}/revisions")
    async def revise_content(request: Request, entity_id: str):
        session, user = require_perm(request, "site.draft")
        require_csrf(request, session)
        payload = await request.json()
        entity = entity_or_404(entity_id)
        require_entity_scope(entity, user, session)
        current = content.admin_dict(entity_id)
        if int(payload.get("expectedEditVersion") or 0) != int(current["editVersion"]):
            raise HTTPException(status_code=409, detail="edit version conflict")
        typed = payload.get("payload")
        if not isinstance(typed, dict):
            raise HTTPException(status_code=400, detail="payload required")
        try:
            validate_typed_payload(entity["entity_type"], typed)
            result = content.upsert_draft(
                entity_id=entity_id,
                entity_type=entity["entity_type"],
                tenant_id=entity["tenant_id"],
                organization_id=entity["organization_id"],
                locale=entity["locale"],
                stable_slug=entity["stable_slug"],
                payload=typed,
                actor=user["subjectId"],
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        write_audit(conn, actor=user["subjectId"], tenant_id=user["tenantId"], resource=entity_id, action="content_revision")
        return no_store({**content.admin_dict(entity_id), "unchanged": result["unchanged"]})

    @app.api_route("/api/public/content/{entity_type}", methods=["GET", "HEAD"])
    def public_content_list(request: Request, entity_type: str, locale: str | None = None):
        binding = binding_or_404(request)
        if binding.surface != "public" and not getattr(request.app.state.settings, "dev_single_host", False):
            raise HTTPException(status_code=404, detail="unknown host")
        mapped = {"courses": "course", "programs": "program", "products": "product", "faculty": "faculty_role"}.get(entity_type, entity_type)
        if mapped not in ENTITY_TYPES:
            raise HTTPException(status_code=404, detail="not found")
        chosen = locale or binding.locale
        items = content.published_bindings(binding.site_id, chosen, entity_type=mapped)
        if mapped == "faculty_role":
            items += content.published_bindings(binding.site_id, chosen, entity_type="faculty_profile")
        if request.method == "HEAD":
            return JSONResponse({}, headers={"Cache-Control": "no-store"})
        return no_store({"items": items, "facultyPending": mapped == "faculty_role" and not any(item["type"] == "faculty_profile" for item in items)})

    @app.api_route("/api/public/content/{entity_type}/{slug}", methods=["GET", "HEAD"])
    def public_content_detail(request: Request, entity_type: str, slug: str, locale: str | None = None):
        binding = binding_or_404(request)
        item = content.published_by_slug(binding.site_id, locale or binding.locale, slug)
        mapped = {"courses": "course", "programs": "program", "products": "product", "faculty": "faculty_role"}.get(entity_type, entity_type)
        if not item or (mapped != "faculty_role" and item["type"] != mapped) or (mapped == "faculty_role" and item["type"] not in {"faculty_role", "faculty_profile"}):
            raise HTTPException(status_code=404, detail="not found")
        if request.method == "HEAD":
            return JSONResponse({}, headers={"Cache-Control": "no-store"})
        return no_store(item)


def _preview_path(entity_type: str, slug: str) -> str:
    return {
        "course": f"/courses/{slug}",
        "program": f"/programs/{slug}",
        "product": f"/products/{slug}",
        "faculty_role": f"/faculty/{slug}",
        "faculty_profile": f"/faculty/{slug}",
        "project_template": f"/programs/{slug}",
    }.get(entity_type, "/")


def _related(content: ContentStore, entity) -> list[dict[str, str]]:
    current = content.admin_dict(entity["entity_id"])
    payload = current.get("payload") or {}
    related: list[dict[str, str]] = []
    if entity["entity_type"] == "course":
        course_id = str(payload.get("id") or "")
        for row in content.list_entities(entity_type="program", tenant_id=entity["tenant_id"]):
            program = content.admin_dict(row["entity_id"])
            if course_id and course_id in ((program.get("payload") or {}).get("courseRefs") or []):
                related.append({"entityId": program["entityId"], "type": "program", "title": (program.get("payload") or {}).get("title") or program["slug"]})
    elif entity["entity_type"] == "program":
        wanted = set((payload.get("courseRefs") or []))
        for row in content.list_entities(entity_type="course", tenant_id=entity["tenant_id"]):
            course = content.admin_dict(row["entity_id"])
            course_id = str((course.get("payload") or {}).get("id") or "")
            if course_id in wanted:
                related.append({"entityId": course["entityId"], "type": "course", "title": (course.get("payload") or {}).get("title") or course["slug"]})
    elif entity["entity_type"] == "product":
        for site_id in payload.get("relatedSiteIds") or []:
            related.append({"entityId": str(site_id), "type": "site", "title": str(site_id)})
    return related
