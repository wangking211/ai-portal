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

GOAL_ID = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
PLAN_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
REV_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
ACTION_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
GRANT_ID = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"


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


def _capabilities(**providers) -> dict:
    return {
        "enabled": True,
        "features": ["growth-profile", "multi-goal", "plan-revisions", "action-bindings", "evidence-projections", "grants"],
        "providers": {
            "manual": {"status": "AVAILABLE"},
            "aicourse": {"status": providers.get("aicourse", "NOT_CONFIGURED")},
            "deeptutor": {"status": providers.get("deeptutor", "NOT_CONFIGURED")},
            "assessment": {"status": providers.get("assessment", "NOT_CONFIGURED")},
        },
        "advisory": {"available": False, "mode": "MANUAL_ONLY"},
        "event_ingestion_available": False,
        "release_default": "disabled",
    }


def _profile(state: str = "HIGH_SCHOOL", version: int = 1) -> dict:
    return {
        "id": "99999999-9999-4999-8999-999999999999",
        "life_stage": state,
        "interests": ["人工智能", "设计"],
        "self_reported_abilities": ["信息辨别"],
        "constraints": ["每周 4 小时"],
        "target_countries": [],
        "target_majors": ["产品设计"],
        "birth_year": 2008,
        "is_minor": True,
        "guardian_required": True,
        "growth_subject_ref": "growth-subject-demo",
        "skill_tags": [],
        "target_roles": [],
        "matching_consent": False,
        "version": version,
        "created_at": "2026-12-31T10:00:00+00:00",
        "updated_at": "2026-12-31T10:05:00+00:00",
    }


def _goal(status: str = "ACTIVE", version: int = 1) -> dict:
    return {
        "id": GOAL_ID,
        "title": "完成 AI 素养基础学习",
        "kind": "SKILL_GROWTH",
        "start_date": "2026-12-31",
        "end_date": "2027-06-30",
        "alternative": "先从信息辨别开始",
        "status": status,
        "source": "SELF",
        "source_ref": None,
        "version": version,
        "created_at": "2026-12-31T10:00:00+00:00",
        "updated_at": "2026-12-31T10:00:00+00:00",
    }


def _action(state: str = "PROPOSED", version: int = 1) -> dict:
    return {
        "id": ACTION_ID,
        "revision_id": REV_ID,
        "milestone_id": None,
        "action_ref": None,
        "title": "完成课程模块一",
        "details": "记录三个来源并说明可信度。",
        "kind": "COURSE",
        "provider": "MANUAL",
        "due_date": "2027-01-10T00:00:00+00:00",
        "window_start": None,
        "window_end": None,
        "resource_ref": None,
        "resource_grant_ref": None,
        "state": state,
        "check_in": None,
        "version": version,
        "bindings": [],
        "updated_at": "2026-12-31T10:00:00+00:00",
    }


def _plan(state: str = "PROPOSED", revision_status: str = "DRAFT", *, include_revisions: bool = False) -> dict:
    plan = {
        "id": PLAN_ID,
        "title": "12 周 AI 素养成长计划",
        "goal": "围绕信息辨别、隐私保护和小项目实践分阶段推进。",
        "kind": "GROWTH_MULTI_YEAR",
        "target_role_label": None,
        "state": state,
        "source_refs": [],
        "accepted_at": None,
        "created_at": "2026-12-31T10:00:00+00:00",
        "updated_at": "2026-12-31T10:00:00+00:00",
        "active_revision_id": REV_ID if state == "ACTIVE" else None,
        "latest_revision_id": REV_ID,
        "latest_revision_status": revision_status,
        "actions": [_action("PROPOSED" if state != "ACTIVE" else "IN_PROGRESS")],
    }
    if include_revisions:
        plan["revisions"] = [
            {
                "id": REV_ID,
                "plan_id": PLAN_ID,
                "goal_id": GOAL_ID,
                "revision_number": 1,
                "status": revision_status,
                "title": plan["title"],
                "goal": plan["goal"],
                "target_role_label": None,
                "horizon_start": "2026-12-31",
                "horizon_end": "2027-03-31",
                "version": 1 if revision_status == "DRAFT" else 2,
                "submitted_at": None,
                "approved_at": None,
                "activated_at": None,
                "rejected_at": None,
                "milestones": [
                    {
                        "id": "ffffffff-ffff-4fff-8fff-ffffffffffff",
                        "milestone_key": "m1",
                        "position": 1,
                        "title": "完成基础学习",
                        "outcome": "理解 AI 能力边界",
                        "level": "MONTH",
                        "parent_milestone_key": None,
                        "estimated_minutes": 240,
                        "start_date": "2026-12-31",
                        "end_date": "2027-01-31",
                    }
                ],
                "actions": plan["actions"],
            }
        ]
    return plan


def _evidence() -> dict:
    return {
        "id": "12121212-1212-4121-8121-121212121212",
        "source": "career",
        "source_ref": "profile:self",
        "source_version": None,
        "evidence_kind": "SELF_REPORTED",
        "evidence_type": "SELF_REPORTED",
        "quality": "SELF_REPORTED",
        "status": "AVAILABLE",
        "official_certification": False,
        "mastery_claimed": False,
        "grant_ref": None,
        "purpose": None,
        "observed_at": "2026-12-31T10:00:00+00:00",
        "expires_at": None,
        "plan_revision_ref": None,
        "action_ref": None,
        "revoked_at": None,
    }


def _grant(status: str = "ACTIVE") -> dict:
    return {
        "id": GRANT_ID,
        "grant_ref": "grant-demo-1",
        "grantee_type": "ADVISOR",
        "grantee_ref": "advisor-001",
        "purpose": "advisor_coaching",
        "scopes": ["context:read", "goals:read", "plan:read"],
        "status": status,
        "issued_by": "user-alice",
        "verification_ref": None,
        "crosswalk_ref": None,
        "effective_from": "2026-12-31T10:00:00+00:00",
        "expires_at": "2027-01-30T10:00:00+00:00",
        "created_at": "2026-12-31T10:00:00+00:00",
        "revoked_at": "2026-12-31T11:00:00+00:00" if status == "REVOKED" else None,
    }


def _put_scope(source: MemoryGrowthSource, scope: Scope, *, org_tag: str = "a", profile_404: bool = True) -> None:
    if profile_404:
        source.put("GET", "/v1/growth/profile", scope, {"detail": "growth resource not found"}, status=404)
    else:
        source.put("GET", "/v1/growth/profile", scope, _profile(), headers={"ETag": '"1"'})
    source.put("GET", "/v1/growth/capabilities", scope, _capabilities())
    source.put("GET", "/v1/growth/goals", scope, {"items": [_goal()], "limit": 50})
    source.put("GET", "/v1/growth/plans", scope, {"items": [_plan()], "limit": 50})
    source.put("GET", "/v1/growth/evidence", scope, {"items": [_evidence()], "limit": 200})
    source.put("GET", "/v1/growth/grants", scope, {"items": [_grant()], "limit": 100})
    source.put(
        "PATCH",
        "/v1/growth/profile",
        scope,
        _profile(version=1),
        headers={"ETag": '"1"'},
    )
    source.put(
        "POST",
        "/v1/growth/goals",
        scope,
        _goal(),
        status=201,
    )
    source.put(
        "PATCH",
        f"/v1/growth/goals/{GOAL_ID}",
        scope,
        _goal(status="PAUSED", version=2),
        headers={"ETag": '"2"'},
    )
    source.put("POST", "/v1/growth/plans", scope, _plan(include_revisions=True), status=201)
    source.put("GET", f"/v1/growth/plans/{PLAN_ID}", scope, _plan(include_revisions=True))
    source.put("POST", f"/v1/growth/revisions/{REV_ID}/submit", scope, {**_plan(include_revisions=True)["revisions"][0], "status": "REVIEW"})
    source.put(
        "POST",
        f"/v1/growth/revisions/{REV_ID}/accept",
        scope,
        {**_plan(state="ACTIVE", revision_status="ACTIVE", include_revisions=True)["revisions"][0], "status": "ACTIVE"},
        headers={"ETag": '"3"'},
    )
    source.put(
        "PATCH",
        f"/v1/growth/actions/{ACTION_ID}",
        scope,
        _action(state="IN_PROGRESS", version=2),
        headers={"ETag": '"2"'},
    )
    source.put(
        "GET",
        f"/v1/growth/actions/{ACTION_ID}/bindings",
        scope,
        {"action_id": ACTION_ID, "items": []},
    )
    source.put(
        "POST",
        f"/v1/growth/actions/{ACTION_ID}/bindings",
        scope,
        {
            "id": "abababab-abab-4bab-8bab-abababababab",
            "action_id": ACTION_ID,
            "provider": "MANUAL",
            "resource_ref": "portal-work:12121212-1212-4121-8121-121212121212:revision:rev-1",
            "grant_ref": None,
            "status": "AVAILABLE",
            "verification": "USER_CONFIRMED",
            "version": 1,
        },
        status=201,
    )
    source.put(
        "POST",
        "/v1/growth/grants",
        scope,
        _grant(),
        status=201,
    )
    source.put("POST", f"/v1/growth/grants/{GRANT_ID}/revoke", scope, _grant(status="REVOKED"))


def test_r406_surface_and_growth_source_config_are_fail_closed(settings):
    assert surface_allows("workspace", "/api/me/growth/overview", local_rp_enabled=False, single_host=False)
    assert surface_allows("workspace", "/workspace/growth", local_rp_enabled=False, single_host=False)
    assert not surface_allows("public", "/api/me/growth/overview", local_rp_enabled=False, single_host=False)
    assert not surface_allows("admin", "/api/me/growth/overview", local_rp_enabled=False, single_host=False)

    assert isinstance(build_growth_source(settings), UnavailableGrowthSource)
    configured = replace(
        settings,
        career_source_base="https://career.internal",
        career_source_jwt_secret="c" * 40,
        career_source_jwt_issuer="https://career-dev-issuer.example",
    )
    assert isinstance(build_growth_source(configured), HttpGrowthSource)
    assert isinstance(build_growth_source(replace(configured, app_env="production")), UnavailableGrowthSource)
    assert isinstance(build_growth_source(replace(configured, app_env="staging")), UnavailableGrowthSource)
    assert isinstance(build_growth_source(replace(configured, career_source_jwt_secret="short")), UnavailableGrowthSource)
    assert isinstance(build_growth_source(replace(configured, career_source_base="http://career.example")), UnavailableGrowthSource)
    assert isinstance(
        build_growth_source(replace(configured, career_allowed_hosts=("other.example",))),
        UnavailableGrowthSource,
    )

    root = Path(__file__).resolve().parents[1]
    proxy = (root / "frontend/lib/proxy.ts").read_text(encoding="utf-8")
    for token in (r"me\/growth", "If-Match", '"POST"', '"PATCH"'):
        assert token in proxy
    assert "consents" not in proxy and "revisions" in proxy and "grants" in proxy
    migrations = sorted(path.name for path in (root / "src/ai_portal/migrations").glob("*.sql"))
    assert len(migrations) >= 26 and "023_portal.sql" in migrations


def test_r406_growth_bff_maps_cp_growth_contract_and_preserves_security(settings):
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

    unavailable = client.get("/api/me/growth/overview", cookies={SESSION_COOKIE: session_a})
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"] == "growth source unavailable"
    assert client.get("/api/me/growth/overview").status_code == 401

    scope_a = Scope(settings.auth_issuer, row["subject_id"], row["tenant_id"], "org-a")
    scope_c = Scope(settings.auth_issuer, row["subject_id"], row["tenant_id"], "org-c")
    source = MemoryGrowthSource()
    _put_scope(source, scope_a)
    _put_scope(source, scope_c)
    app.state.growth_source = source

    # Profile 404 from CP-GROWTH is mapped to an honest "not created yet" state.
    empty_profile = client.get("/api/me/growth/profile", cookies={SESSION_COOKIE: session_a})
    assert empty_profile.status_code == 200
    assert empty_profile.json()["exists"] is False
    assert empty_profile.json()["version"] == 0
    assert empty_profile.headers["cache-control"] == "no-store"

    overview = client.get("/api/me/growth/overview", cookies={SESSION_COOKIE: session_a})
    assert overview.status_code == 200, overview.text
    body = overview.json()
    assert overview.headers["cache-control"] == "no-store"
    assert body["organizationId"] == "org-a"
    assert body["projectionVersion"] == GROWTH_PROJECTION_VERSION
    assert body["requestId"]
    assert body["profile"]["exists"] is False
    assert body["active_goals"][0]["id"] == GOAL_ID
    assert body["pending_actions"][0]["action_id"] == ACTION_ID
    assert body["active_plans"][0]["progress"]["actions_total"] == 1
    assert body["sync_status"]["career"] == "ok"
    assert body["sync_status"]["aicourse"] == "not_connected"
    assert body["sync_status"]["assessment"] == "not_connected"
    assert body["sync_status"]["advisory"] == "manual_only"
    assert body["evidence_summary"]["self_reported"] == 1
    assert body["evidence_summary"]["official"] == 0
    assert "token" not in overview.text.lower()

    csrf = csrf_token(app, session_a)
    denied = client.post("/api/me/growth/goals", cookies={SESSION_COOKIE: session_a}, json={"title": "x"})
    assert denied.status_code == 403

    # Profile create/update forwards CP profile fields; missing profile does not require If-Match.
    created_profile = client.patch(
        "/api/me/growth/profile",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "Origin": "http://testserver"},
        json={"life_stage": "HIGH_SCHOOL", "interests": ["人工智能"], "self_reported_abilities": ["信息辨别"]},
    )
    assert created_profile.status_code == 200, created_profile.text
    assert created_profile.headers["etag"] == '"1"'
    assert created_profile.json()["exists"] is True
    profile_call = next(call for call in source.calls if call["method"] == "PATCH" and call["path"] == "/v1/growth/profile")
    assert profile_call["if_match"] is None
    assert profile_call["body"] == {"life_stage": "HIGH_SCHOOL", "interests": ["人工智能"], "self_reported_abilities": ["信息辨别"]}

    created_goal = client.post(
        "/api/me/growth/goals",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "growth-goal-idem-01", "Origin": "http://testserver"},
        json={"title": "完成 AI 素养基础学习", "kind": "SKILL_GROWTH", "status": "ACTIVE", "source": "SELF"},
    )
    assert created_goal.status_code == 201
    goal_post = next(call for call in source.calls if call["method"] == "POST" and call["path"] == "/v1/growth/goals")
    assert goal_post["idempotency_key"] == "growth-goal-idem-01"
    assert goal_post["body"]["kind"] == "SKILL_GROWTH"
    assert "priority" not in goal_post["body"]

    patched_goal = client.patch(
        f"/api/me/growth/goals/{GOAL_ID}",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "If-Match": '"1"', "Origin": "http://testserver"},
        json={"status": "PAUSED"},
    )
    assert patched_goal.status_code == 200
    assert patched_goal.headers["etag"] == '"2"'
    goal_patch = next(call for call in source.calls if call["method"] == "PATCH" and call["path"] == f"/v1/growth/goals/{GOAL_ID}")
    assert goal_patch["if_match"] == '"1"'

    plans = client.get("/api/me/growth/plans", cookies={SESSION_COOKIE: session_a})
    assert plans.status_code == 200 and plans.json()["items"][0]["id"] == PLAN_ID
    detail = client.get(f"/api/me/growth/plans/{PLAN_ID}", cookies={SESSION_COOKIE: session_a})
    assert detail.status_code == 200 and detail.json()["revisions"][0]["status"] == "DRAFT"

    created_plan = client.post(
        "/api/me/growth/plans",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "growth-plan-idem-01", "Origin": "http://testserver"},
        json={
            "title": "12 周 AI 素养成长计划",
            "goal": "围绕信息辨别、隐私保护和小项目实践分阶段推进。",
            "milestones": [{"milestone_key": "m1", "title": "完成基础学习", "level": "MONTH"}],
            "actions": [{"title": "完成课程模块一", "kind": "COURSE", "provider": "MANUAL", "milestone_key": "m1"}],
        },
    )
    assert created_plan.status_code == 201, created_plan.text
    plan_post = next(call for call in source.calls if call["method"] == "POST" and call["path"] == "/v1/growth/plans")
    assert plan_post["idempotency_key"] == "growth-plan-idem-01"
    assert plan_post["body"]["actions"][0]["provider"] == "MANUAL"

    submitted = client.post(f"/api/me/growth/revisions/{REV_ID}/submit", cookies={SESSION_COOKIE: session_a}, headers={"X-CSRF-Token": csrf, "Origin": "http://testserver"})
    assert submitted.status_code == 200
    accepted = client.post(
        f"/api/me/growth/revisions/{REV_ID}/accept",
        cookies={SESSION_COOKIE: session_a},
        headers={
            "X-CSRF-Token": csrf,
            "If-Match": '"2"',
            "Idempotency-Key": "growth-accept-idem-01",
            "Origin": "http://testserver",
        },
    )
    assert accepted.status_code == 200
    accept_call = next(call for call in source.calls if call["path"] == f"/v1/growth/revisions/{REV_ID}/accept")
    assert accept_call["if_match"] == '"2"'
    assert accept_call["idempotency_key"] == "growth-accept-idem-01"

    progressed = client.patch(
        f"/api/me/growth/actions/{ACTION_ID}",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "If-Match": '"1"', "Origin": "http://testserver"},
        json={"state": "IN_PROGRESS"},
    )
    assert progressed.status_code == 200
    action_call = next(call for call in source.calls if call["method"] == "PATCH" and call["path"] == f"/v1/growth/actions/{ACTION_ID}")
    assert action_call["if_match"] == '"1"'
    assert action_call["body"] == {"state": "IN_PROGRESS"}

    bindings = client.get(f"/api/me/growth/actions/{ACTION_ID}/bindings", cookies={SESSION_COOKIE: session_a})
    assert bindings.status_code == 200 and bindings.json()["items"] == []
    denied_bind = client.post(
        f"/api/me/growth/actions/{ACTION_ID}/bindings",
        cookies={SESSION_COOKIE: session_a},
        json={"provider": "MANUAL", "resource_ref": "portal-work:demo", "confirmed": True},
    )
    assert denied_bind.status_code == 403
    linked = client.post(
        f"/api/me/growth/actions/{ACTION_ID}/bindings",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "growth-bind-idem-01", "Origin": "http://testserver"},
        json={"provider": "MANUAL", "resource_ref": "portal-work:12121212-1212-4121-8121-121212121212:revision:rev-1", "confirmed": True},
    )
    assert linked.status_code == 201, linked.text
    bind_call = next(call for call in source.calls if call["method"] == "POST" and call["path"] == f"/v1/growth/actions/{ACTION_ID}/bindings")
    assert bind_call["idempotency_key"] == "growth-bind-idem-01"
    assert bind_call["body"]["provider"] == "MANUAL" and bind_call["body"]["confirmed"] is True

    evidence = client.get("/api/me/growth/evidence", cookies={SESSION_COOKIE: session_a})
    assert evidence.status_code == 200
    assert evidence.json()["items"][0]["official_certification"] is False
    timeline = client.get("/api/me/growth/timeline", cookies={SESSION_COOKIE: session_a})
    assert timeline.status_code == 200
    assert {item["type"] for item in timeline.json()["items"]} >= {"goal", "plan", "action"}
    assert timeline.json()["source_status"]["aicourse"] == "not_connected"

    grants = client.get("/api/me/growth/grants", cookies={SESSION_COOKIE: session_a})
    assert grants.status_code == 200 and grants.json()["items"][0]["grantee_type"] == "ADVISOR"
    created_grant = client.post(
        "/api/me/growth/grants",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "growth-grant-idem-01", "Origin": "http://testserver"},
        json={
            "grantee_type": "ADVISOR",
            "grantee_ref": "advisor-001",
            "purpose": "advisor_coaching",
            "scopes": ["context:read", "goals:read"],
            "expires_at": "2027-01-30T10:00:00+00:00",
        },
    )
    assert created_grant.status_code == 201
    grant_call = next(call for call in source.calls if call["method"] == "POST" and call["path"] == "/v1/growth/grants")
    assert grant_call["idempotency_key"] == "growth-grant-idem-01"
    revoked = client.post(
        f"/api/me/growth/grants/{GRANT_ID}/revoke",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "Origin": "http://testserver"},
    )
    assert revoked.status_code == 200 and revoked.json()["status"] == "REVOKED"

    # Upstream validation/version errors and malformed projections fail safely.
    source.put("PATCH", f"/v1/growth/goals/{GOAL_ID}", scope_a, {"detail": "growth version conflict"}, status=412)
    conflict = client.patch(
        f"/api/me/growth/goals/{GOAL_ID}",
        cookies={SESSION_COOKIE: session_a},
        headers={"X-CSRF-Token": csrf, "If-Match": '"1"', "Origin": "http://testserver"},
        json={"status": "PAUSED"},
    )
    assert conflict.status_code == 412
    source.put("GET", "/v1/growth/goals", scope_a, {"items": "not-a-list"})
    malformed = client.get("/api/me/growth/goals", cookies={SESSION_COOKIE: session_a})
    assert malformed.status_code == 503
    source.put("GET", "/v1/growth/goals", scope_a, {"items": [_goal()], "limit": 50})

    # Organization switch rotates session and scope.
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
    assert after.json()["organizationId"] == "org-c"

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
        "/api/me/growth/revisions/",
        "/api/me/growth/actions/",
        "/api/me/growth/evidence",
        "/api/me/growth/grants",
        "X-CSRF-Token",
        "If-Match",
        "Idempotency-Key",
        "role=\"alert\"",
        "role=\"status\"",
        "aria-current",
        "aria-label",
        "newIdempotencyKey",
        "SYNC_SOURCE_NAMES",
        "official_certification",
        "ACTION_TRANSITIONS",
    ):
        assert token in component
    for forbidden in ("localStorage", "sessionStorage", "document.cookie", "dangerouslySetInnerHTML", "as any", "@ts-ignore"):
        assert forbidden not in component
    helper = (root / "frontend/lib/growth.ts").read_text(encoding="utf-8")
    for token in ("GrowthOverview", "GrowthPlan", "GrowthRevision", "GrowthGrant", "GRANT_POLICIES", "SYNC_STATUS_LABELS", "growth source unavailable", "growth version conflict"):
        assert token in helper
    css = (root / "frontend/app/globals.css").read_text(encoding="utf-8")
    for token in (".gr-shell", ".gr-tabs", ".gr-plan-layout", ".gr-task-list", ".gr-progress", ":focus-visible", "@media (max-width: 560px)"):
        assert token in css
    migrations = sorted(path.name for path in (root / "src/ai_portal/migrations").glob("*.sql"))
    assert len(migrations) >= 26 and "023_portal.sql" in migrations
