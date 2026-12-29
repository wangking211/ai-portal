"""Admin HTTP commands for unified release preparation/review/activation/rollback (R3 A03-A05)."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .unified_activation import (
    ActivationError,
    activate_candidate,
    activation_status,
    prepare_candidate,
    review_candidate,
    rollback_activation,
)


def register_activation_routes(
    app: FastAPI,
    *,
    settings,
    conn,
    require_session: Callable,
    require_perm: Callable,
    require_csrf: Callable,
    require_site_permission: Callable,
    has_perm: Callable,
) -> None:
    def no_store(payload: Any, status: int = 200) -> JSONResponse:
        return JSONResponse(payload, status_code=status, headers={"Cache-Control": "no-store"})

    def raise_http(exc: ActivationError) -> None:
        raise HTTPException(status_code=exc.status_code, detail=exc.code)

    def permission(request: Request, site_id: str):
        session, user = require_perm(request, "site.publish")
        require_csrf(request, session)
        require_site_permission(site_id, user, session)
        return session, user

    @app.post("/api/admin/sites/{site_id}/activation/prepare")
    async def activation_prepare(request: Request, site_id: str):
        _session, user = permission(request, site_id)
        payload = await request.json()
        try:
            result = prepare_candidate(
                settings.portal_db,
                run_id=str(payload.get("runId") or ""),
                site_id=site_id,
                locale=str(payload.get("locale") or "zh-CN"),
                expected_generation=int(payload.get("expectedGeneration") or 0),
                actor=str(user["subjectId"]),
                app_env=settings.app_env,
                redirects=payload.get("redirects"),
            )
        except ActivationError as exc:
            raise_http(exc)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="invalid activation request")
        return no_store(result)

    @app.post("/api/admin/sites/{site_id}/activation/review")
    async def activation_review(request: Request, site_id: str):
        _session, user = permission(request, site_id)
        payload = await request.json()
        candidate_id = str(payload.get("candidateId") or "")
        candidate = conn.execute("SELECT site_id, locale FROM site_activation_candidates WHERE candidate_id = ?", (candidate_id,)).fetchone()
        if not candidate or candidate["site_id"] != site_id:
            raise HTTPException(status_code=404, detail="candidate_not_found")
        try:
            result = review_candidate(
                settings.portal_db,
                candidate_id=candidate_id,
                digest=str(payload.get("digest") or ""),
                actor=str(user["subjectId"]),
                can_review=bool(has_perm(user, "site.publish")),
                app_env=settings.app_env,
                expires_seconds=int(payload.get("expiresSeconds") or 3600),
            )
        except ActivationError as exc:
            raise_http(exc)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="invalid activation request")
        return no_store(result)

    @app.post("/api/admin/sites/{site_id}/activation/activate")
    async def activation_activate(request: Request, site_id: str):
        _session, user = permission(request, site_id)
        payload = await request.json()
        candidate_id = str(payload.get("candidateId") or "")
        candidate = conn.execute("SELECT site_id, locale FROM site_activation_candidates WHERE candidate_id = ?", (candidate_id,)).fetchone()
        if not candidate or candidate["site_id"] != site_id:
            raise HTTPException(status_code=404, detail="candidate_not_found")
        try:
            result = activate_candidate(
                settings.portal_db,
                candidate_id=candidate_id,
                digest=str(payload.get("digest") or ""),
                approval_ref=str(payload.get("approvalRef") or ""),
                expected_generation=int(payload.get("expectedGeneration") or 0),
                idempotency_key=str(payload.get("idempotencyKey") or ""),
                actor=str(user["subjectId"]),
                can_activate=bool(has_perm(user, "site.publish")),
                app_env=settings.app_env,
            )
        except ActivationError as exc:
            raise_http(exc)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="invalid activation request")
        return no_store(result)

    @app.post("/api/admin/sites/{site_id}/activation/rollback")
    async def activation_rollback(request: Request, site_id: str):
        _session, user = permission(request, site_id)
        payload = await request.json()
        locale = str(payload.get("locale") or "zh-CN")
        try:
            result = rollback_activation(
                settings.portal_db,
                site_id=site_id,
                locale=locale,
                prior_activation_id=str(payload.get("priorActivationId") or ""),
                expected_generation=int(payload.get("expectedGeneration") or 0),
                reason=str(payload.get("reason") or ""),
                idempotency_key=str(payload.get("idempotencyKey") or ""),
                actor=str(user["subjectId"]),
                app_env=settings.app_env,
            )
        except ActivationError as exc:
            raise_http(exc)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="invalid activation request")
        return no_store(result)

    @app.get("/api/admin/sites/{site_id}/activation")
    def get_activation_status(request: Request, site_id: str, locale: str = "zh-CN"):
        session, user = require_session(request)
        if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish")):
            raise HTTPException(status_code=403, detail="forbidden")
        require_site_permission(site_id, user, session)
        try:
            status = activation_status(conn, site_id, locale)
        except ActivationError as exc:
            raise_http(exc)
        return no_store(status)
