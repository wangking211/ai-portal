"""Admin HTTP commands for unified release preparation/review/activation/rollback."""

from __future__ import annotations

import sqlite3
from typing import Any, Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from .activation_request import (
    ActivationRequestError, MAX_BODY_BYTES, decode_activation_request, validate_locale,
)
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

    def command_response(operation: Callable[[], dict[str, Any]]) -> JSONResponse:
        try:
            return no_store(operation())
        except ActivationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except sqlite3.Error:
            raise HTTPException(status_code=503, detail="activation_database_unavailable") from None

    def authority(site, site_id: str) -> tuple[str, str, str]:
        if not site or site["site_id"] != site_id or not site["organization_id"]:
            raise HTTPException(status_code=404, detail="site not found")
        return (str(site["site_id"]), str(site["tenant_id"]), str(site["organization_id"]))

    def permission(request: Request, site_id: str):
        try:
            session, user = require_perm(request, "site.publish")
            require_csrf(request, session)
            site = require_site_permission(site_id, user, session)
            return user, authority(site, site_id)
        except sqlite3.Error:
            raise HTTPException(status_code=503, detail="activation_database_unavailable") from None

    async def read_payload(request: Request, operation: str) -> dict[str, Any]:
        if (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower() != "application/json":
            raise HTTPException(status_code=415, detail="activation_json_required")
        if (request.headers.get("content-encoding") or "identity").lower() != "identity":
            raise HTTPException(status_code=415, detail="activation_json_required")
        content_length = request.headers.get("content-length")
        if content_length is not None:
            if not content_length.isascii() or not content_length.isdecimal() or len(content_length) > 20:
                raise HTTPException(status_code=422, detail="invalid_activation_request")
            if int(content_length) > MAX_BODY_BYTES:
                raise HTTPException(status_code=413, detail="activation_body_too_large")
        raw = bytearray()
        try:
            async for chunk in request.stream():
                if len(raw) + len(chunk) > MAX_BODY_BYTES:
                    raise HTTPException(status_code=413, detail="activation_body_too_large")
                raw.extend(chunk)
            return decode_activation_request(operation, bytes(raw))
        except ActivationRequestError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.code) from None
        except ClientDisconnect:
            raise HTTPException(status_code=400, detail="invalid_activation_request") from None

    @app.post("/api/admin/sites/{site_id}/activation/prepare")
    async def activation_prepare(request: Request, site_id: str):
        user, expected_authority = permission(request, site_id)
        payload = await read_payload(request, "prepare")
        return command_response(
            lambda: prepare_candidate(
                settings.portal_db, run_id=payload["runId"], site_id=site_id, locale=payload["locale"],
                expected_generation=payload["expectedGeneration"], actor=str(user["subjectId"]),
                app_env=settings.app_env, redirects=payload.get("redirects"), expected_authority=expected_authority,
            )
        )

    @app.post("/api/admin/sites/{site_id}/activation/review")
    async def activation_review(request: Request, site_id: str):
        user, expected_authority = permission(request, site_id)
        payload = await read_payload(request, "review")
        return command_response(
            lambda: review_candidate(
                settings.portal_db, candidate_id=payload["candidateId"], digest=payload["digest"],
                actor=str(user["subjectId"]), can_review=bool(has_perm(user, "site.publish")),
                app_env=settings.app_env, expires_seconds=payload["expiresSeconds"], expected_authority=expected_authority,
            )
        )

    @app.post("/api/admin/sites/{site_id}/activation/activate")
    async def activation_activate(request: Request, site_id: str):
        user, expected_authority = permission(request, site_id)
        payload = await read_payload(request, "activate")
        return command_response(
            lambda: activate_candidate(
                settings.portal_db, candidate_id=payload["candidateId"], digest=payload["digest"],
                approval_ref=payload["approvalRef"], expected_generation=payload["expectedGeneration"],
                idempotency_key=payload["idempotencyKey"], actor=str(user["subjectId"]),
                can_activate=bool(has_perm(user, "site.publish")), app_env=settings.app_env,
                expected_authority=expected_authority,
            )
        )

    @app.post("/api/admin/sites/{site_id}/activation/rollback")
    async def activation_rollback(request: Request, site_id: str):
        user, expected_authority = permission(request, site_id)
        payload = await read_payload(request, "rollback")
        return command_response(
            lambda: rollback_activation(
                settings.portal_db, site_id=site_id, locale=payload["locale"], prior_activation_id=payload["priorActivationId"],
                expected_generation=payload["expectedGeneration"], reason=payload["reason"], idempotency_key=payload["idempotencyKey"],
                actor=str(user["subjectId"]), app_env=settings.app_env, expected_authority=expected_authority,
            )
        )

    @app.get("/api/admin/sites/{site_id}/activation")
    def get_activation_status(request: Request, site_id: str, locale: str = "zh-CN"):
        try:
            session, user = require_session(request)
            if not any(has_perm(user, perm) for perm in ("site.draft", "site.publish")):
                raise HTTPException(status_code=403, detail="forbidden")
            site = require_site_permission(site_id, user, session)
            status = activation_status(conn, site_id, validate_locale(locale), expected_authority=authority(site, site_id))
        except ActivationRequestError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.code) from None
        except ActivationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
        except sqlite3.Error:
            raise HTTPException(status_code=503, detail="activation_database_unavailable") from None
        return no_store(status)
