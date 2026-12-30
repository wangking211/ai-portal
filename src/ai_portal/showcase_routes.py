"""HTTP routes for showcase listings. Source recheck happens on every public read."""

from __future__ import annotations

from typing import Any, Callable
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .audit import write_audit
from .content_schema import ID_RE
from .sanitize import sanitize_text
from .showcase_source import (
    HttpShowcaseSource,
    SourceDenied,
    SourceUnavailable,
    UnavailableShowcaseSource,
    assert_showcase_grant,
)
from .showcase_store import CATEGORIES, ShowcaseConflict, ShowcaseStore
from .legacy_writer_guard import LegacyWriterError
from .unified_activation import ActivationInvalid, showcase_listing_allowlist

SHOWCASE_NAV = {"label": "作品", "path": "/works"}


def showcase_nav(navigation: list[dict[str, Any]] | None, enabled: bool) -> list[dict[str, Any]]:
    items = list(navigation or [])
    if not enabled:
        return items
    if any(item.get("path") == "/works" for item in items):
        return items
    insert_at = max(len(items) - 1, 0) if items else 0
    items.insert(insert_at, dict(SHOWCASE_NAV))
    return items


def build_source(settings) -> Any:
    if settings.showcase_course_base or settings.showcase_career_base:
        return HttpShowcaseSource(
            course_base=settings.showcase_course_base,
            career_base=settings.showcase_career_base,
            service_token=settings.showcase_service_token,
            allowed_link_hosts=settings.showcase_link_hosts,
            allowed_hosts=settings.showcase_allowed_hosts,
        )
    return UnavailableShowcaseSource()


def public_showcase_projection(conn, row, *, allowed, source) -> Any:
    if allowed is not None and row["listing_id"] not in allowed:
        raise HTTPException(status_code=404, detail="not found")
    try:
        projection = source.resolve_publishable(
            owner_product=row["owner_product"],
            work_id=row["work_id"],
            revision_id=row["revision_id"],
            purpose="public_showcase",
        )
        assert_showcase_grant(
            projection,
            purpose="public_showcase",
            digest=row["digest"],
            grant_ref=row["grant_ref"],
            grant_version=int(row["grant_version"]),
        )
        if projection.tenant_ref != row["tenant_id"]:
            raise HTTPException(status_code=404, detail="not found")
        if (
            projection.owner_product != row["owner_product"]
            or projection.work_id != row["work_id"]
            or projection.revision_id != row["revision_id"]
        ):
            raise HTTPException(status_code=404, detail="not found")
        current = conn.execute(
            "SELECT state, edit_version FROM showcase_listings WHERE listing_id = ?",
            (row["listing_id"],),
        ).fetchone()
        if not current or current["state"] != row["state"] or current["edit_version"] != row["edit_version"]:
            raise HTTPException(status_code=404, detail="not found")
        return projection
    except SourceUnavailable as exc:
        raise HTTPException(status_code=503, detail="source unavailable") from exc
    except SourceDenied as exc:
        raise HTTPException(status_code=404, detail="not found") from exc


def guard_showcase_preview_media(conn, settings, binding, asset_id: str, *, source, page_media_ids: set[str]) -> None:
    """A work preview must not stay reachable when its only public listing is hidden or withdrawn."""
    rows = conn.execute(
        "SELECT * FROM showcase_listings WHERE site_id = ? AND preview_media_id = ?",
        (binding.site_id, asset_id),
    ).fetchall()
    if not rows or asset_id in page_media_ids:
        return
    try:
        allowed = showcase_listing_allowlist(conn, binding.site_id, binding.locale, app_env=settings.app_env)
    except (ActivationInvalid, LegacyWriterError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.code, headers={"Cache-Control": "no-store"}) from None
    unavailable = False
    for row in rows:
        if row["state"] != "published":
            continue
        if allowed is not None and row["listing_id"] not in allowed:
            continue
        try:
            public_showcase_projection(conn, row, allowed=allowed, source=source)
            return
        except HTTPException as exc:
            if exc.status_code == 503:
                unavailable = True
    if unavailable:
        raise HTTPException(status_code=503, detail="source unavailable", headers={"Cache-Control": "no-store"})
    raise HTTPException(status_code=404, detail="media not found", headers={"Cache-Control": "no-store"})


def register_showcase_routes(
    app: FastAPI,
    *,
    settings,
    conn,
    listings: ShowcaseStore,
    binding_or_404: Callable,
    require_session: Callable,
    require_perm: Callable,
    require_csrf: Callable,
    require_site_permission: Callable,
    has_perm: Callable,
) -> None:
    def enabled_or_404() -> None:
        if not settings.showcase_enabled:
            raise HTTPException(status_code=404, detail="showcase disabled")

    def source():
        return getattr(app.state, "showcase_source", None) or build_source(settings)

    def content_hall(slug: str):
        try:
            return conn.execute("SELECT * FROM showcase_org_halls WHERE slug = ?", (slug,)).fetchone()
        except Exception:
            return None

    def public_binding(request: Request):
        enabled_or_404()
        binding = binding_or_404(request)
        if binding.surface != "public" and not (settings.dev_single_host and binding.host in {"127.0.0.1", "localhost", "testserver"}):
            raise HTTPException(status_code=404, detail="unknown host")
        try:
            request.state.showcase_allowed = showcase_listing_allowlist(conn, binding.site_id, binding.locale, app_env=settings.app_env)
        except (ActivationInvalid, LegacyWriterError) as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code, headers={"Cache-Control": "no-store"}) from None
        return binding

    def recheck(row, *, allowed=None) -> Any:
        return public_showcase_projection(conn, row, allowed=allowed, source=source())

    def matching_published(site_id: str, *, category: str | None, query: str | None, org_only: bool, organization_id: str | None = None) -> list[Any]:
        rows = listings.list_for_site(site_id, states=("published",))
        matched = []
        for row in rows:
            if org_only and not row["organization_id"]:
                continue
            if organization_id and row["organization_id"] != organization_id:
                continue
            if category and row["category"] != category:
                continue
            haystack = f"{row['title']} {row['summary']} {row['institution_display_name'] or ''}".lower()
            if query and query.lower() not in haystack:
                continue
            matched.append(row)
        return matched

    def visible_page(rows: list[Any], *, cursor: int, limit: int, budget: int = 48, allowed=None) -> tuple[list[dict[str, Any]], int | None]:
        items: list[dict[str, Any]] = []
        checked = 0
        index = cursor
        while index < len(rows) and len(items) < limit and checked < budget:
            row = rows[index]
            index += 1
            checked += 1
            try:
                recheck(row, allowed=allowed)
            except HTTPException as exc:
                if exc.status_code == 503:
                    raise
                continue
            items.append(listings.public_dict(row))
        next_cursor = index if index < len(rows) else None
        return items, next_cursor

    def visible_published(site_id: str, *, category: str | None, query: str | None, org_only: bool) -> list[dict[str, Any]]:
        rows = matching_published(site_id, category=category, query=query, org_only=org_only)
        items, _ = visible_page(rows, cursor=0, limit=max(len(rows), 1), budget=max(len(rows), 1))
        return items

    def no_store(payload: Any, status: int = 200) -> JSONResponse:
        return JSONResponse(payload, status_code=status, headers={"Cache-Control": "no-store"})

    @app.api_route("/api/public/works", methods=["GET", "HEAD"])
    def public_works(request: Request, category: str | None = None, q: str | None = None, cursor: int = 0, limit: int = 12):
        binding = public_binding(request)
        if category and category not in CATEGORIES:
            raise HTTPException(status_code=400, detail="invalid category")
        limit = min(max(limit, 1), 24)
        cursor = max(cursor, 0)
        rows = matching_published(binding.site_id, category=category, query=sanitize_text(q or "", max_length=80) or None, org_only=False)
        page, next_cursor = visible_page(rows, cursor=cursor, limit=limit, allowed=request.state.showcase_allowed)
        if request.method == "HEAD":
            return JSONResponse({}, headers={"Cache-Control": "no-store"})
        return no_store({"items": page, "nextCursor": next_cursor})

    @app.api_route("/api/public/works/{slug}", methods=["GET", "HEAD"])
    def public_work_detail(request: Request, slug: str):
        binding = public_binding(request)
        if not ID_RE.fullmatch(slug):
            raise HTTPException(status_code=404, detail="not found")
        row = listings.get_by_slug(binding.site_id, slug)
        if not row or row["state"] != "published":
            raise HTTPException(status_code=404, detail="not found")
        projection = recheck(row, allowed=request.state.showcase_allowed)
        payload = listings.public_dict(row)
        href = None
        if projection.experience_href:
            parsed = urlparse(projection.experience_href)
            if parsed.scheme == "https" and parsed.hostname in set(settings.showcase_link_hosts) and not parsed.username:
                href = projection.experience_href
        payload["experience_href"] = href
        payload["commercial_availability"] = "not_for_sale"
        if request.method == "HEAD":
            return JSONResponse({}, headers={"Cache-Control": "no-store"})
        return no_store(payload)

    @app.api_route("/api/public/orgs/{slug}/works", methods=["GET", "HEAD"])
    def public_org_works(request: Request, slug: str, category: str | None = None, q: str | None = None, cursor: int = 0, limit: int = 12):
        binding = public_binding(request)
        hall = content_hall(slug)
        if not hall or hall["site_id"] != binding.site_id or hall["tenant_id"] != binding.tenant_id:
            raise HTTPException(status_code=404, detail="not found")
        rows = matching_published(
            binding.site_id,
            category=category,
            query=q,
            org_only=True,
            organization_id=hall["organization_id"],
        )
        limit = min(max(limit, 1), 24)
        cursor = max(cursor, 0)
        items, next_cursor = visible_page(rows, cursor=cursor, limit=limit, budget=48, allowed=request.state.showcase_allowed)
        return no_store({"siteId": binding.site_id, "items": items, "nextCursor": next_cursor, "featured": [item for item in items if item.get("slug")][:3]})

    @app.api_route("/api/public/profiles/{slug}", methods=["GET", "HEAD"])
    def public_profile(request: Request, slug: str):
        binding = public_binding(request)
        if not ID_RE.fullmatch(slug):
            raise HTTPException(status_code=404, detail="not found")
        try:
            profile = source().get_public_profile(slug)
        except SourceUnavailable as exc:
            raise HTTPException(status_code=503, detail="source unavailable") from exc
        except SourceDenied as exc:
            raise HTTPException(status_code=404, detail="not found") from exc
        works = []
        for work_slug in profile.work_slugs:
            row = listings.get_by_slug(binding.site_id, work_slug)
            if not row or row["state"] != "published":
                continue
            try:
                recheck(row, allowed=request.state.showcase_allowed)
            except HTTPException as exc:
                if exc.status_code == 503:
                    raise
                continue
            works.append(listings.public_dict(row))
        career_works = []
        for item in profile.works:
            work_slug = str(item.get("listing_slug") or item.get("slug") or "")
            if not work_slug or not ID_RE.fullmatch(work_slug):
                continue
            row = listings.get_by_slug(binding.site_id, work_slug)
            if not row or row["state"] != "published":
                continue
            try:
                recheck(row, allowed=request.state.showcase_allowed)
            except HTTPException as exc:
                if exc.status_code == 503:
                    raise
                continue
            career_works.append(
                {
                    "title": item.get("title") or row["title"],
                    "summary": item.get("summary") or row["summary"],
                    "category": item.get("category") or row["category"],
                    "role": item.get("role") or "",
                    "slug": work_slug,
                }
            )
        if request.state.showcase_allowed is not None and not (works or career_works):
            raise HTTPException(status_code=404, detail="not found")
        return no_store(
            {
                "slug": profile.slug,
                "display_name": profile.display_name,
                "headline": profile.headline,
                "works": works,
                "career_works": career_works,
            }
        )

    def listing_or_404(listing_id: str):
        row = listings.get(listing_id)
        if not row:
            raise HTTPException(status_code=404, detail="listing not found")
        return row

    @app.get("/api/workspace/works")
    def workspace_works(request: Request):
        enabled_or_404()
        session, user = require_session(request)
        rows = [row for row in listings.list_for_author(user["subjectId"]) if row["tenant_id"] == user["tenantId"]]
        eligible = []
        eligible_error = None
        src = source()
        if hasattr(src, "list_eligible"):
            try:
                eligible = [
                    {
                        "ownerProduct": item.owner_product,
                        "workId": item.work_id,
                        "revisionId": item.revision_id,
                        "title": item.title,
                        "summary": item.summary,
                    }
                    for item in src.list_eligible(
                        subject_id=user["subjectId"],
                        tenant_id=user["tenantId"],
                        organization_id=session["organization_id"],
                        issuer=str(session["issuer"] or ""),
                    )
                ]
            except SourceUnavailable:
                eligible_error = "source_unavailable"
            except SourceDenied:
                eligible_error = "source_denied"
        return no_store(
            {
                "items": [listings.admin_dict(row) for row in rows],
                "eligible": eligible,
                "eligibleError": eligible_error,
                "sourceStatus": _source_status(),
            }
        )

    def _source_status() -> str:
        try:
            source().resolve_publishable(
                owner_product="ai-course",
                work_id="__probe__",
                revision_id="__probe__",
                purpose="public_showcase",
            )
            return "AVAILABLE"
        except SourceDenied:
            return "AVAILABLE"
        except SourceUnavailable:
            return "UNAVAILABLE"

    @app.post("/api/workspace/works")
    async def create_workspace_listing(request: Request):
        enabled_or_404()
        session, user = require_session(request)
        require_csrf(request, session)
        payload = await request.json()
        site_id = str(payload.get("siteId") or "")
        site = conn.execute("SELECT * FROM sites WHERE site_id = ?", (site_id,)).fetchone()
        if not site or site["tenant_id"] != user["tenantId"] or (site["organization_id"] and site["organization_id"] != session["organization_id"]):
            raise HTTPException(status_code=403, detail="site permission denied")
        owner = str(payload.get("ownerProduct") or "ai-course")
        work_id = str(payload.get("workId") or "")
        revision_id = str(payload.get("revisionId") or "")
        slug = str(payload.get("slug") or "")
        try:
            projection = source().resolve_publishable(
                owner_product=owner,
                work_id=work_id,
                revision_id=revision_id,
                purpose="public_showcase",
            )
            assert_showcase_grant(
                projection,
                purpose="public_showcase",
                digest=projection.digest,
                grant_ref=projection.grant_ref,
                grant_version=projection.grant_version,
            )
        except SourceUnavailable as exc:
            raise HTTPException(status_code=503, detail="source unavailable") from exc
        except SourceDenied as exc:
            raise HTTPException(status_code=403, detail="source denied") from exc
        if (projection.owner_product, projection.work_id, projection.revision_id) != (owner, work_id, revision_id):
            raise HTTPException(status_code=403, detail="source identity mismatch")
        if user["subjectId"] not in projection.contributor_subject_ids:
            raise HTTPException(status_code=403, detail="not a contributor")
        if projection.tenant_ref != user["tenantId"]:
            raise HTTPException(status_code=403, detail="tenant mismatch")
        try:
            row = listings.create_draft(
                site_id=site_id,
                tenant_id=site["tenant_id"],
                organization_id=site["organization_id"] or session["organization_id"],
                slug=slug,
                projection=projection,
                author_subject_id=user["subjectId"],
                created_by=user["subjectId"],
                title=payload.get("title"),
                summary=payload.get("summary"),
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": None,
                    "action": "showcase_draft",
                },
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except ShowcaseConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return listings.admin_dict(row)

    @app.post("/api/workspace/works/{listing_id}/submit")
    async def submit_workspace_listing(request: Request, listing_id: str):
        enabled_or_404()
        session, user = require_session(request)
        require_csrf(request, session)
        payload = await request.json()
        row = listing_or_404(listing_id)
        if row["author_subject_id"] != user["subjectId"] or row["tenant_id"] != user["tenantId"]:
            raise HTTPException(status_code=403, detail="forbidden")
        recheck(row)
        try:
            updated = listings.transition(
                listing_id,
                expected_version=int(payload.get("expectedEditVersion") or 0),
                from_states={"draft", "rejected"},
                to_state="in_review",
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": listing_id,
                    "action": "showcase_submit",
                },
            )
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except ShowcaseConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return listings.admin_dict(updated)

    @app.post("/api/workspace/works/{listing_id}/withdraw")
    async def withdraw_workspace_listing(request: Request, listing_id: str):
        session, user = require_session(request)
        require_csrf(request, session)
        payload = await request.json()
        row = listing_or_404(listing_id)
        if row["author_subject_id"] != user["subjectId"] or row["tenant_id"] != user["tenantId"]:
            raise HTTPException(status_code=403, detail="forbidden")
        try:
            updated = listings.transition(
                listing_id,
                expected_version=int(payload.get("expectedEditVersion") or 0),
                from_states={"draft", "in_review", "approved", "published", "rejected"},
                to_state="withdrawn",
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": listing_id,
                    "action": "showcase_withdraw",
                },
            )
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except ShowcaseConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return listings.admin_dict(updated)

    @app.get("/api/admin/works")
    def admin_works(request: Request, siteId: str | None = None, state: str | None = None):
        enabled_or_404()
        session, user = require_session(request)
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish")):
            raise HTTPException(status_code=403, detail="forbidden")
        if siteId:
            require_site_permission(siteId, user, session)
            rows = listings.list_for_site(siteId)
        else:
            rows = []
            sites = conn.execute("SELECT * FROM sites").fetchall()
            for site in sites:
                try:
                    require_site_permission(site["site_id"], user, session)
                except HTTPException:
                    continue
                rows.extend(listings.list_for_site(site["site_id"]))
        if state:
            rows = [row for row in rows if row["state"] == state]
        items = []
        for row in rows:
            item = listings.admin_dict(row)
            try:
                recheck(row)
                item["sourceStatus"] = "AVAILABLE"
            except HTTPException as exc:
                item["sourceStatus"] = "UNAVAILABLE" if exc.status_code == 503 else "DENIED"
            items.append(item)
        return no_store({"items": items})

    def _admin_transition(request: Request, listing_id: str, payload: dict[str, Any], *, perm: str, from_states: set[str], to_state: str, published: bool = False, recheck_source: bool = False):
        if to_state != "withdrawn":
            enabled_or_404()
        session, user = require_perm(request, perm)
        require_csrf(request, session)
        row = listing_or_404(listing_id)
        require_site_permission(row["site_id"], user, session)
        if recheck_source:
            recheck(row)
        try:
            updated = listings.transition(
                listing_id,
                expected_version=int(payload.get("expectedEditVersion") or 0),
                from_states=from_states,
                to_state=to_state,
                review_note=sanitize_text(str(payload.get("reason") or ""), max_length=400) or None,
                published=published,
                audit={
                    "actor": user["subjectId"],
                    "tenant_id": user["tenantId"],
                    "resource": listing_id,
                    "action": f"showcase_{to_state}",
                },
            )
        except LegacyWriterError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except ShowcaseConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return listings.admin_dict(updated)

    @app.post("/api/admin/works/{listing_id}/approve")
    async def approve_listing(request: Request, listing_id: str):
        payload = await request.json()
        return _admin_transition(request, listing_id, payload, perm="site.publish", from_states={"in_review"}, to_state="approved", recheck_source=True)

    @app.post("/api/admin/works/{listing_id}/reject")
    async def reject_listing(request: Request, listing_id: str):
        payload = await request.json()
        if not str(payload.get("reason") or "").strip():
            raise HTTPException(status_code=422, detail="reason required")
        return _admin_transition(request, listing_id, payload, perm="site.publish", from_states={"in_review", "approved"}, to_state="rejected")

    @app.post("/api/admin/works/{listing_id}/publish")
    async def publish_listing(request: Request, listing_id: str):
        payload = await request.json()
        return _admin_transition(
            request,
            listing_id,
            payload,
            perm="site.publish",
            from_states={"approved"},
            to_state="published",
            published=True,
            recheck_source=True,
        )

    @app.post("/api/admin/works/{listing_id}/withdraw")
    async def admin_withdraw_listing(request: Request, listing_id: str):
        payload = await request.json()
        return _admin_transition(
            request,
            listing_id,
            payload,
            perm="site.publish",
            from_states={"published", "approved"},
            to_state="withdrawn",
        )
