from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from ai_portal.db import connect
from ai_portal.growth import (
    GROWTH_PROJECTION_VERSION,
    HttpGrowthSource,
    MemoryGrowthSource,
    UnavailableGrowthSource,
    build_growth_source,
)
from ai_portal.hosts import surface_allows
from ai_portal.portal_app import SESSION_COOKIE
from ai_portal.sso_policy import Scope
from tests.helpers import bind_session, csrf_token


def _set_orgs(settings, subject_id: str, orgs: list[dict]) -> None:
    conn = connect(settings.identity_db)
    try:
        conn.execute(
            "UPDATE users SET organizations = ? WHERE subject_id = ?",
            (json.dumps(orgs, ensure_ascii=False), subject_id),
        )
        conn.commit()
    finally:
        conn.close()


def _overview(org: str, **extra) -> dict:
    return {
        "schema": "career.growth-overview/v1",
        "subject_id": "user-alice",
        "tenant_id": "demo-tenant-a",
        "generated_at": "2026-12-31T10:00:00+00:00",
        "profile_completion": 0.5,
        "profile": {"exists": True, "version": 2, "completion": 0.5},
        "active_goals": [],
        "active_plans": [],
        "pending_actions": [],
        "recent_events": [],
        "evidence_summary": {"total": 1, "self_reported": 1, "assessment_verified": 0},
        "sync_status": {"career": "ok", "assessment": "not_connected", "aicourse": "not_connected", "deeptutor": "not_connected"},
        "organizationTag": org,
        **extra,
    }


def test_r406_surface_and_growth_source_config_are_fail_closed(settings):
    assert surface_allows("workspace", "/api/me/growth/overview", local_rp_enabled=False, single_host=False)
    assert surface_allows("workspace", "/workspace/growth", local_rp_enabled=False, single_host=False)
    assert not surface_allows("public", "/api/me/growth/overview", local_rp_enabled=False, single_host=False)
    assert not surface_allows("admin", "/api/me/growth/overview", local_rp_enabled=False, single_host=False)

    # Test fixture has no Career source configured -> disabled, not a mock or fabricated card.
    assert isinstance(build_growth_source(settings), UnavailableGrowthSource)
    configured = replace(
        settings,
        career_source_base="https://career.internal",
        career_source_jwt_secret="c" * 40,
        career_source_jwt_issuer="https://career-dev-issuer.example",
    )
    assert isinstance(build_growth_source(configured), HttpGrowthSource)
    # A non-development environment refuses the HS256 development adapter.
    production = replace(configured, app_env="production")
    assert isinstance(build_growth_source(production), UnavailableGrowthSource)
    staging = replace(configured, app_env="staging")
    assert isinstance(build_growth_source(staging), UnavailableGrowthSource)
    # Partial or unsafe configuration fails closed.
    assert isinstance(build_growth_source(replace(configured, career_source_jwt_secret="short")), UnavailableGrowthSource)
    assert isinstance(build_growth_source(replace(configured, career_source_base="http://career.example")), UnavailableGrowthSource)
    assert isinstance(
        build_growth_source(replace(configured, career_allowed_hosts=("other.example",))),
        UnavailableGrowthSource,
    )

    root = Path(__file__).resolve().parents[1]
    proxy = (root / "frontend/lib/proxy.ts").read_text(encoding="utf-8")
    for token in (r"me\/growth", "If-Match", '"PATCH"', '"DELETE"'):
        assert token in proxy
    migrations = sorted(path.name for path in (root / "src/ai_portal/migrations").glob("*.sql"))
    assert len(migrations) == 26 and migrations[-1] == "023_portal.sql"


def test_r406_growth_bff_forwards_session_scope_csrf_and_etag(settings):
    _set_orgs(
        settings,
        "user-alice",
        [
            {"organization_id": "org-a", "name": "知行集团", "active": True, "entitlements": ["aicourse.access"]},
            {"organization_id": "org-c", "name": "第二组织", "active": True, "entitlements": ["deeptutor.access"]},
        ],
    )
    app, session_a, row, _sid = bind_session(settings, "alice")
    app.state.directory.invalidate(row["subject_id"])
    client = TestClient(app, follow_redirects=False)

    # No configured source: fail closed with no growth data.
    unavailable = client.get("/api/me/growth/overview", cookies={SESSION_COOKIE: session_a})
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"] == "growth source unavailable"
    assert client.get("/api/me/growth/overview").status_code == 401

    scope_a = Scope(settings.auth_issuer, row["subject_id"], row["tenant_id"], "org-a")
    scope_c = Scope(settings.auth_issuer, row["subject_id"], row["tenant_id"], "org-c")
    source = MemoryGrowthSource()
    source.put("GET", "/v1/growth/overview", scope_a, _overview("org-a"))
    source.put("GET", "/v1/growth/profile", scope_a, {"exists": True, "version": 3, "completion": 0.8}, headers={"ETag": '"3"'})
    source.put(
        "POST",
        "/v1/growth/goals",
        scope_a,
        {"id": "11111111-1111-4111-8111-111111111111", "title": "完成 AI 素养学习", "status": "ACTIVE", "version": 1},
        status=201,
        headers={"ETag": '"1"'},
    )
    source.put(
        "PATCH",
        "/v1/growth/goals/11111111-1111-4111-8111-111111111111",
        scope_a,
        {"id": "11111111-1111-4111-8111-111111111111", "status": "PAUSED", "version": 2},
        headers={"ETag": '"2"'},
    )
    source.put(
        "GET",
        "/v1/growth/goals",
        scope_a,
        {"items": [{"id": "11111111-1111-4111-8111-111111111111", "title": "完成 AI 素养学习"}], "limit": 100},
    )
    source.put("GET", "/v1/growth/overview", scope_c, _overview("org-c"))
    app.state.growth_source = source

    overview = client.get("/api/me/growth/overview", cookies={SESSION_COOKIE: session_a})
    assert overview.status_code == 200, overview.text
    assert overview.headers["cache-control"] == "no-store"
    body = overview.json()
    assert body["organizationTag"] == "org-a"
    assert body["organizationId"] == "org-a"
    assert body["projectionVersion"] == GROWTH_PROJECTION_VERSION
    assert body["requestId"]
    assert "token" not in overview.text.lower()

    profile = client.get("/api/me/growth/profile", cookies={SESSION_COOKIE: session_a})
    assert profile.status_code == 200
    assert profile.headers["etag"] == '"3"'

    listed = client.get("/api/me/growth/goals", cookies={SESSION_COOKIE: session_a})
    assert listed.status_code == 200 and listed.json()["items"][0]["id"] == "11111111-1111-4111-8111-111111111111"

    # State-changing BFF routes require CSRF and forward optimistic concurrency headers.
    csrf = csrf_token(app, session_a)
    denied = client.post(
        "/api/me/growth/goals",
        cookies={SESSION_COOKIE: session_a},
        json={"title": "x"},
    )
    assert denied.status_code == 403
    created = client.post(
        "/api/me/growth/goals",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "growth-goal-idem-01", "Origin": "http://testserver"},
        json={"goal_type": "LEARNING", "title": "完成 AI 素养学习", "priority": "HIGH"},
    )
    assert created.status_code == 201, created.text
    assert created.headers["etag"] == '"1"'
    call = next(item for item in source.calls if item["method"] == "POST" and item["path"] == "/v1/growth/goals")
    assert call["scope"] == (settings.auth_issuer, row["subject_id"], row["tenant_id"], "org-a")
    assert call["idempotency_key"] == "growth-goal-idem-01"
    assert call["body"]["title"] == "完成 AI 素养学习"

    patched = client.patch(
        "/api/me/growth/goals/11111111-1111-4111-8111-111111111111",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "If-Match": '"1"', "Origin": "http://testserver"},
        json={"status": "PAUSED"},
    )
    assert patched.status_code == 200
    patch_call = next(item for item in source.calls if item["method"] == "PATCH")
    assert patch_call["if_match"] == '"1"'

    # Upstream validation/version errors are mapped without leaking internals.
    source.put("PATCH", "/v1/growth/goals/11111111-1111-4111-8111-111111111111", scope_a, {"detail": "conflict"}, status=412)
    conflict = client.patch(
        "/api/me/growth/goals/11111111-1111-4111-8111-111111111111",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "If-Match": '"1"', "Origin": "http://testserver"},
        json={"status": "PAUSED"},
    )
    assert conflict.status_code == 412
    assert conflict.json()["detail"] == "conflict"

    # Malformed list projection fails closed instead of rendering fake empty data.
    source.put("GET", "/v1/growth/goals", scope_a, {"items": "not-a-list"})
    malformed = client.get("/api/me/growth/goals", cookies={SESSION_COOKIE: session_a})
    assert malformed.status_code == 503
    source.put("GET", "/v1/growth/goals", scope_a, {"items": [], "limit": 100})

    # Organization switch rotates the session and clears the old scope.
    switched = client.post(
        "/api/org/switch",
        cookies={SESSION_COOKIE: session_a},
        data={"organization_id": "org-c", "csrf_token": csrf},
        headers={"Origin": "http://testserver"},
    )
    assert switched.status_code == 302
    session_c = switched.cookies.get(SESSION_COOKIE)
    assert session_c and session_c != session_a
    assert client.get("/api/me/growth/overview", cookies={SESSION_COOKIE: session_a}).status_code == 401
    after = client.get("/api/me/growth/overview", cookies={SESSION_COOKIE: session_c})
    assert after.status_code == 200
    assert after.json()["organizationTag"] == "org-c"
    assert after.json()["organizationId"] == "org-c"

    # Source denial and outage map to explicit errors, not empty success payloads.
    source.denied = True
    assert client.get("/api/me/growth/overview", cookies={SESSION_COOKIE: session_c}).status_code == 403
    source.denied = False
    source.unavailable = True
    assert client.get("/api/me/growth/overview", cookies={SESSION_COOKIE: session_c}).status_code == 503


def test_r406_frontend_growth_contract_states_and_safety():
    root = Path(__file__).resolve().parents[1]
    page = (root / "frontend/app/workspace/growth/page.tsx").read_text(encoding="utf-8")
    for token in (
        "WorkspaceGrowth",
        "fetchMe",
        "force-dynamic",
        "return_to=/workspace/growth",
        "csrfToken={me.csrfToken}",
        "/workspace/growth",
    ):
        assert token in page
    workspace = (root / "frontend/app/workspace/page.tsx").read_text(encoding="utf-8")
    assert "/workspace/growth" in workspace
    services = (root / "frontend/app/workspace/services/page.tsx").read_text(encoding="utf-8")
    assert "/workspace/growth" in services

    component = (root / "frontend/components/WorkspaceGrowth.tsx").read_text(encoding="utf-8")
    for token in (
        '"use client"',
        "/api/me/growth/overview",
        "/api/me/growth/profile",
        "/api/me/growth/goals",
        "/api/me/growth/plans",
        "/api/me/growth/timeline",
        "/api/me/growth/evidence",
        "/api/me/growth/consents",
        "X-CSRF-Token",
        "If-Match",
        "Idempotency-Key",
        "role=\"alert\"",
        "role=\"status\"",
        "aria-current",
        "aria-label",
        "newIdempotencyKey",
        "GROWTH_SOURCE_NAMES",
        "not_connected",
    ):
        assert token in component
    for forbidden in ("localStorage", "sessionStorage", "document.cookie", "dangerouslySetInnerHTML", "as any", "@ts-ignore"):
        assert forbidden not in component
    helper = (root / "frontend/lib/growth.ts").read_text(encoding="utf-8")
    for token in ("GrowthOverview", "GrowthPlan", "GROWTH_ERROR_COPY", "growth source unavailable", "growth version conflict"):
        assert token in helper
    css = (root / "frontend/app/globals.css").read_text(encoding="utf-8")
    for token in (".gr-shell", ".gr-tabs", ".gr-plan-layout", ".gr-task-list", ".gr-progress", ":focus-visible", "@media (max-width: 560px)"):
        assert token in css
    migrations = sorted(path.name for path in (root / "src/ai_portal/migrations").glob("*.sql"))
    assert len(migrations) == 26 and migrations[-1] == "023_portal.sql"
