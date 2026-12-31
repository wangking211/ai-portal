from __future__ import annotations

import dataclasses
import json
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.catalog import CatalogUntrusted, envelope_digest, launch_allowed, product_by_id, verify_snapshot
from ai_portal.config import load_settings
from ai_portal.db import connect
from ai_portal.directory import DirectoryUnavailable, _valid_user
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from ai_portal.sso_policy import Grant, Scope, decide, effective_entitlements, exact_launch, membership_org, safe_launch_url
from ai_portal.workspace_access import DECISION_VERSION, authorize_launch, build_workspace_access
from tests.helpers import bind_session


def _set_orgs(settings, subject_id: str, orgs: list[dict]) -> None:
    conn = connect(settings.identity_db)
    try:
        conn.execute("UPDATE users SET organizations = ? WHERE subject_id = ?", (json.dumps(orgs, ensure_ascii=False), subject_id))
        conn.commit()
    finally:
        conn.close()


def _csrf(app, session_id: str) -> str:
    return app.state.store.get_session(session_id)["csrf_token"]


def test_r404_scope_policy_matches_reference_and_launch_url_rules():
    scope = Scope("https://id.example", "u1", "t1", "o1")
    grant = Grant(scope, "course", "learn", True)
    args = dict(sid_active=True, membership_active=True, authority_fresh=True, grants=[grant], resource_allowed=True)
    assert decide(scope, "course", "learn", **args) == 200
    assert decide(scope, "course", "learn", **{**args, "grants": []}) == 403
    assert decide(scope, "course", "learn", **{**args, "resource_allowed": False}) == 403
    assert decide(scope, "course", "learn", **{**args, "grants": [dataclasses.replace(grant, active=False)]}) == 403
    assert decide(scope, "course", "learn", **{**args, "grants": [grant, dataclasses.replace(grant, active=False)]}) == 403
    assert decide(scope, "course", "learn", **{**args, "sid_active": False}) == 401
    assert decide(scope, "course", "learn", **{**args, "membership_active": False}) == 403
    assert decide(scope, "course", "learn", **{**args, "authority_fresh": False}) == 503
    for field in ("issuer", "sub", "tenant", "org"):
        other = dataclasses.replace(scope, **{field: "different"})
        assert decide(scope, "course", "learn", **{**args, "grants": [dataclasses.replace(grant, scope=other)]}) == 403
    assert decide(scope, "tutor", "learn", **args) == 403
    assert decide(scope, "course", "admin", **args) == 403

    good = "https://course.example/learn"
    assert exact_launch(good, {good})
    for bad in (
        "//course.example/learn",
        "http://course.example/learn",
        "https://course.example.evil/learn",
        "https://course.example@evil/learn",
        "https://course.example/learn#x",
        "https://course.example/%2e%2e/learn",
        "https://course.example/learn?redirect=https://evil",
    ):
        assert not exact_launch(bad, {good}), bad
    for bad in ("http://course.example/learn", "https://user@course.example/learn", "https://course.example/learn#x", "https://course.example/%2e%2e/learn"):
        assert not exact_launch(bad, {bad}), bad
    assert safe_launch_url("https://course.example/learn", approved_origin="https://course.example", dev_like=False)
    assert not safe_launch_url("http://course.example/learn", approved_origin="http://course.example", dev_like=False)
    assert not safe_launch_url("https://course.example/learn#frag", approved_origin="https://course.example", dev_like=False)
    assert not safe_launch_url("https://course.example/%2e%2e/learn", approved_origin="https://course.example", dev_like=False)
    assert not safe_launch_url("https://course.example/learn", approved_origin="https://other.example", dev_like=False)
    assert safe_launch_url("http://127.0.0.1:8080/rp/aicourse", approved_origin="http://127.0.0.1:8080", dev_like=True)
    assert not safe_launch_url("http://127.0.0.1:8080/rp/aicourse", approved_origin="http://127.0.0.1:8080", dev_like=False)
    assert not safe_launch_url("https://course.example:bad/learn", approved_origin="https://course.example:bad", dev_like=False)
    assert not safe_launch_url("https://course.example:99999/learn", approved_origin="https://course.example:99999", dev_like=False)
    assert not safe_launch_url("https://course.example//evil", approved_origin="https://course.example", dev_like=False)
    assert not safe_launch_url("https://course.example/learn\n", approved_origin="https://course.example", dev_like=False)

    # Scoped entitlement resolution: org-level overrides legacy global fallback.
    user = {
        "entitlements": ["aicourse.access", "deeptutor.access"],
        "organizations": [
            {"organization_id": "org-a", "entitlements": ["deeptutor.access"]},
            {"organization_id": "org-b"},
            {"organization_id": "org-c", "active": False, "entitlements": ["aicourse.access"]},
            {"organization_id": "org-d", "status": "disabled", "entitlements": ["aicourse.access"]},
            {"organization_id": "org-e", "entitlements": ["aicourse.access"], "revokedEntitlements": ["aicourse.access"]},
            {"organization_id": "org-f", "entitlements": "aicourse.access"},
        ],
    }
    assert effective_entitlements(user, "org-a") == ({"deeptutor.access"}, None)
    assert effective_entitlements(user, "org-b") == ({"aicourse.access", "deeptutor.access"}, None)
    assert effective_entitlements(
        {"entitlements": ["aicourse.access", "ri.access"], "revokedEntitlements": ["ri.access"], "organizations": [{"organization_id": "org-a"}]},
        "org-a",
    ) == ({"aicourse.access"}, None)
    assert effective_entitlements(
        {"entitlements": ["aicourse.access"], "revokedEntitlements": ["aicourse.access"], "organizations": [{"organization_id": "org-a"}]},
        "org-a",
    ) == (set(), None)
    assert effective_entitlements(user, "org-c") == (set(), "membership_inactive")
    assert effective_entitlements(user, "org-d") == (set(), "membership_inactive")
    assert effective_entitlements(user, "org-e") == (set(), None)
    assert effective_entitlements(user, "org-f") == (set(), "entitlement_invalid")
    assert effective_entitlements(user, "org-missing") == (set(), "membership_inactive")
    assert membership_org(user, "org-d")[1] is False
    assert membership_org({"organizations": []}, "org-a") == (None, False)


def test_r404_directory_validation_rejects_malformed_scoped_fields():
    base = {
        "issuer": "https://id.example",
        "sub": "u1",
        "subjectId": "u1",
        "tenantId": "t1",
        "status": "active",
        "roles": [],
        "entitlements": [],
        "organizations": [{"organization_id": "o1", "entitlements": ["aicourse.access"], "revokedEntitlements": []}],
        "revokedEntitlements": [],
        "activeSids": [],
    }
    assert _valid_user(base, issuer="https://id.example", subject_id="u1")["organizations"][0]["organization_id"] == "o1"
    bad_payloads = [
        {**base, "organizations": [{"organization_id": "o1"}, {"organization_id": "o1"}]},
        {**base, "organizations": [{"organization_id": "o1", "active": "yes"}]},
        {**base, "organizations": [{"organization_id": "o1", "status": 1}]},
        {**base, "organizations": [{"organization_id": "o1", "entitlements": "aicourse.access"}]},
        {**base, "organizations": [{"organization_id": "o1", "entitlements": [1]}]},
        {**base, "organizations": [{"organization_id": "o1", "revokedEntitlements": [""]}]},
        {**base, "revokedEntitlements": "aicourse.access"},
    ]
    for payload in bad_payloads:
        with pytest.raises(DirectoryUnavailable):
            _valid_user(payload, issuer="https://id.example", subject_id="u1")


def test_r404_registry_snapshot_rejects_unsafe_launch_variants():
    def envelope(product):
        payload = {
            "schemaVersion": "portal-registry-v1",
            "revision": "r404",
            "sourceCommit": "abc",
            "issuedAt": "2026-01-01T00:00:00Z",
            "expiresAt": "2099-01-01T00:00:00Z",
            "products": [product],
        }
        payload["digest"] = envelope_digest(payload)
        return payload

    good = {"productId": "aicourse", "status": "active", "launchUrl": "https://course.example/launch", "allowedOrigin": "https://course.example"}
    assert verify_snapshot(envelope(good), trusted_digest=envelope(good)["digest"])[0]["productId"] == "aicourse"
    for url in (
        "https://user:pass@course.example/launch",
        "https://course.example/launch#fragment",
        "https://course.example/launch%2f..%2fadmin",
        "https://course.example/launch\\evil",
        "https://course.example/%2e%2e/admin",
    ):
        payload = envelope({**good, "launchUrl": url})
        with pytest.raises(CatalogUntrusted):
            verify_snapshot(payload, trusted_digest=payload["digest"])

    listed = {**good, "allowedPaths": ["/launch"], "category": "教育学习"}
    assert verify_snapshot(envelope(listed), trusted_digest=envelope(listed)["digest"])[0]["category"] == "教育学习"
    for product in (
        {**listed, "allowedPaths": ["/other"]},
        {**listed, "allowedPaths": []},
        {**listed, "allowedPaths": ["launch"]},
        {**listed, "allowedPaths": ["/launch/../admin"]},
        {**listed, "allowedPaths": ["//evil"]},
        {**listed, "allowedPaths": ["/launch#frag"]},
        {**listed, "allowedPaths": "/launch"},
        {**listed, "category": ""},
        {**listed, "category": 1},
        {"productId": "aicourse", "status": "pending-real-integration", "allowedPaths": ["/launch"]},
    ):
        payload = envelope(product)
        with pytest.raises(CatalogUntrusted):
            verify_snapshot(payload, trusted_digest=payload["digest"])


def test_r404_launch_path_allowlist_and_production_exact_url(settings):
    assert safe_launch_url(
        "https://course.example/launch",
        approved_origin="https://course.example",
        dev_like=False,
        allowed_paths=["/launch"],
    )
    assert not safe_launch_url(
        "https://course.example/launch",
        approved_origin="https://course.example",
        dev_like=False,
        allowed_paths=["/other"],
    )
    assert safe_launch_url(
        "https://course.example/launch?x=1",
        approved_origin="https://course.example",
        dev_like=False,
        allowed_paths=["/launch?x=1"],
    )
    assert not safe_launch_url(
        "https://course.example/launch?x=1",
        approved_origin="https://course.example",
        dev_like=False,
        allowed_paths=["/launch"],
    )
    prod = dataclasses.replace(settings, app_env="production")
    product = {
        "productId": "aicourse",
        "status": "active",
        "launchUrl": "https://course.example/launch",
        "allowedOrigin": "https://course.example",
        "allowedPaths": ["/launch"],
    }
    assert launch_allowed(prod, product)
    assert not launch_allowed(prod, {**product, "allowedPaths": ["/other"]})
    assert not launch_allowed(prod, {**product, "launchUrl": "https://course.example/launch/deeper"})
    # Legacy snapshots without allowedPaths stay compatible for their registered URL.
    legacy = {k: v for k, v in product.items() if k != "allowedPaths"}
    assert launch_allowed(prod, legacy)
    assert not launch_allowed(prod, {**legacy, "allowedPaths": []})


def test_r404_runtime_workspace_access_uses_shared_policy(settings):
    session = {"organization_id": "org-a", "issuer": settings.auth_issuer, "sid": "sid-r404"}
    user = {
        "subjectId": "user-r404",
        "tenantId": "tenant-a",
        "entitlements": ["aicourse.access"],
        "organizations": [{"organization_id": "org-a", "active": True}],
        "authSessionActive": True,
    }
    access = build_workspace_access(settings, user, session)
    by_id = {item["productId"]: item for item in access.discovery}
    assert by_id["aicourse"]["appStatus"] == "allowed" and by_id["aicourse"]["launchable"]
    assert by_id["deeptutor"]["appStatus"] == "not_entitled" and not by_id["deeptutor"].get("launchUrl")
    assert [item["productId"] for item in access.apps if item["launchable"]] == ["aicourse"]
    product = product_by_id(settings, "aicourse")
    assert product is not None
    status, decision = authorize_launch(settings, user, session, product)
    assert status == 200 and decision["appStatus"] == "allowed" and decision.get("launchUrl")
    inactive = {**user, "authSessionActive": False}
    inactive_access = build_workspace_access(settings, inactive, session)
    inactive_item = next(item for item in inactive_access.discovery if item["productId"] == "aicourse")
    assert inactive_item["appStatus"] == "unavailable" and not inactive_item["launchable"] and not inactive_item.get("launchUrl")
    status, decision = authorize_launch(settings, inactive, session, product)
    assert status == 401 and decision["appStatus"] == "unavailable" and not decision.get("launchUrl")


def test_r404_audit_request_id_and_decision_metadata(settings):
    app, session_id, row, _sid = bind_session(settings, "alice")
    app.state.directory.invalidate(row["subject_id"])
    client = TestClient(app, follow_redirects=False)
    csrf = _csrf(app, session_id)
    denied = client.post(
        "/api/apps/aicourse/launch",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf, "Origin": "https://evil.example", "X-Request-Id": "req-r404-audit"},
    )
    assert denied.status_code == 403
    assert denied.headers.get("x-request-id") == "req-r404-audit"
    conn = connect(settings.portal_db)
    try:
        event = conn.execute(
            "SELECT action, trace_id, detail FROM audit_events WHERE action = 'launch_denied' ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    assert event is not None and event["trace_id"] == "req-r404-audit"
    payload = json.loads(event["detail"])
    assert payload["reason"] == "origin rejected"
    assert payload["decisionVersion"] == DECISION_VERSION
    assert payload["organizationId"] == "org-a"
    blob = f"{event['detail']} {event['trace_id']}"
    assert csrf not in blob and session_id not in blob and "evil.example" not in blob


def test_r404_request_access_url_configurable_and_invalid_rejected(settings, monkeypatch):
    assert settings.request_access_url == "http://127.0.0.1:8080/contact"
    monkeypatch.setenv("AI_PORTAL_REQUEST_ACCESS_URL", "https://help.example.test/apply")
    assert load_settings().request_access_url == "https://help.example.test/apply"
    for invalid in ("javascript:alert(1)", "//evil.example/apply", "https://help.example.test/apply\nX"):
        monkeypatch.setenv("AI_PORTAL_REQUEST_ACCESS_URL", invalid)
        with pytest.raises(RuntimeError, match="request access url invalid"):
            load_settings()
    monkeypatch.delenv("AI_PORTAL_REQUEST_ACCESS_URL", raising=False)
    custom = dataclasses.replace(settings, request_access_url="https://help.example.test/apply")
    app, session_id, _row, _sid = bind_session(custom, "alice")
    client = TestClient(app)
    me = client.get("/api/me", cookies={SESSION_COOKIE: session_id})
    assert me.status_code == 200 and me.json()["requestAccessUrl"] == "https://help.example.test/apply"
    listed = client.get("/api/apps", cookies={SESSION_COOKIE: session_id})
    assert listed.status_code == 200 and listed.json()["requestAccessUrl"] == "https://help.example.test/apply"
    assert listed.json()["decisionVersion"] == DECISION_VERSION


def test_r404_org_scoped_apps_and_session_rotation(settings):
    alice_orgs = [
        {"organization_id": "org-a", "name": "知行集团", "active": True, "entitlements": ["aicourse.access"]},
        {"organization_id": "org-c", "name": "第二组织", "active": True, "entitlements": ["deeptutor.access"]},
    ]
    _set_orgs(settings, "user-alice", alice_orgs)
    app, old_session, row, _sid = bind_session(settings, "alice")
    app.state.directory.invalidate(row["subject_id"])
    client = TestClient(app, follow_redirects=False)

    me = client.get("/api/me", cookies={SESSION_COOKIE: old_session})
    assert me.status_code == 200
    assert me.headers["cache-control"] == "no-store"
    assert me.json()["organizationId"] == "org-a"
    assert me.json()["entitlements"] == ["aicourse.access"]
    assert me.json()["effectiveEntitlements"] == ["aicourse.access"]
    assert me.json()["entitlementState"] == "active"

    listed = client.get("/api/apps", cookies={SESSION_COOKIE: old_session})
    assert listed.status_code == 200
    payload = listed.json()
    by_id = {item["productId"]: item for item in payload["discovery"]}
    assert by_id["aicourse"]["appStatus"] == "allowed"
    assert by_id["aicourse"]["launchUrl"]
    assert by_id["deeptutor"]["appStatus"] == "not_entitled"
    assert not by_id["deeptutor"].get("launchUrl")
    assert by_id["deeptutor"]["reason"]
    assert "deeptutor" not in {item["productId"] for item in payload["apps"] if item.get("launchUrl")}

    old_csrf = _csrf(app, old_session)
    launched = client.post("/api/apps/aicourse/launch", cookies={SESSION_COOKIE: old_session}, headers={"X-CSRF-Token": old_csrf, "Origin": "http://testserver"})
    assert launched.status_code == 200 and launched.json()["launchUrl"].endswith("/rp/aicourse")
    recent = client.get("/api/apps", cookies={SESSION_COOKIE: old_session}).json()["recent"]
    assert [item["product_id"] for item in recent] == ["aicourse"]

    # Same-org switch is also rotated and audited.
    switched = client.post(
        "/api/org/switch",
        cookies={SESSION_COOKIE: old_session},
        data={"organization_id": "org-c", "csrf_token": old_csrf},
        headers={"Origin": "http://testserver"},
    )
    assert switched.status_code == 302
    assert switched.headers.get("cache-control") == "no-store"
    new_session = switched.cookies.get(SESSION_COOKIE)
    assert new_session and new_session != old_session
    assert app.state.store.get_session(old_session) is None
    new_csrf = _csrf(app, new_session)
    assert new_csrf != old_csrf
    assert app.state.store.rotate_session(old_session, "org-c") is None

    assert client.get("/api/me", cookies={SESSION_COOKIE: old_session}).status_code == 401
    old_csrf_reuse = client.post("/api/org/switch", cookies={SESSION_COOKIE: new_session}, data={"organization_id": "org-a", "csrf_token": old_csrf})
    assert old_csrf_reuse.status_code == 403

    me_new = client.get("/api/me", cookies={SESSION_COOKIE: new_session})
    assert me_new.status_code == 200 and me_new.json()["organizationId"] == "org-c"
    assert me_new.json()["entitlements"] == ["deeptutor.access"]
    assert me_new.json()["effectiveEntitlements"] == ["deeptutor.access"]
    apps_new = client.get("/api/apps", cookies={SESSION_COOKIE: new_session}).json()
    new_by_id = {item["productId"]: item for item in apps_new["discovery"]}
    assert new_by_id["deeptutor"]["appStatus"] == "allowed" and new_by_id["deeptutor"]["launchUrl"]
    assert new_by_id["aicourse"]["appStatus"] == "not_entitled" and not new_by_id["aicourse"].get("launchUrl")
    assert apps_new["recent"] == []

    old_launch = client.post("/api/apps/aicourse/launch", cookies={SESSION_COOKIE: new_session}, headers={"X-CSRF-Token": new_csrf})
    assert old_launch.status_code == 403
    new_launch = client.post("/api/apps/deeptutor/launch", cookies={SESSION_COOKIE: new_session}, headers={"X-CSRF-Token": new_csrf, "Origin": "http://testserver"})
    assert new_launch.status_code == 200 and new_launch.json()["launchUrl"].endswith("/rp/deeptutor")

    conn = connect(settings.portal_db)
    try:
        actions = [row[0] for row in conn.execute("SELECT action FROM audit_events WHERE action IN ('org_switch','org_switch_denied','launch','launch_denied')")]
        details = " ".join(str(row[0] or "") for row in conn.execute("SELECT detail FROM audit_events"))
    finally:
        conn.close()
    assert "org_switch" in actions and "launch" in actions
    assert old_csrf not in details and new_csrf not in details and old_session not in details and new_session not in details


def test_r404_fresh_authority_revocation_conflict_inactive_and_origin(settings):
    app, session_id, row, _sid = bind_session(settings, "alice")
    app.state.directory.invalidate(row["subject_id"])
    client = TestClient(app, follow_redirects=False)
    csrf = _csrf(app, session_id)
    subject = row["subject_id"]
    base_org = [{"organization_id": "org-a", "name": "知行集团", "active": True, "entitlements": ["aicourse.access"]}]

    # Cross-origin and missing CSRF are rejected and audited.
    bad_origin = client.post("/api/apps/aicourse/launch", cookies={SESSION_COOKIE: session_id}, headers={"X-CSRF-Token": csrf, "Origin": "https://evil.example"})
    assert bad_origin.status_code == 403
    missing_csrf = client.post("/api/apps/aicourse/launch", cookies={SESSION_COOKIE: session_id})
    assert missing_csrf.status_code == 403
    bad_switch_origin = client.post("/api/org/switch", cookies={SESSION_COOKIE: session_id}, data={"organization_id": "org-a", "csrf_token": csrf}, headers={"Origin": "https://evil.example"})
    assert bad_switch_origin.status_code == 403
    assert client.get("/api/me", cookies={SESSION_COOKIE: session_id}).status_code == 200

    # Revocation/removal is visible immediately on fresh launch and hides launch URL.
    _set_orgs(settings, subject, [{"organization_id": "org-a", "name": "知行集团", "active": True, "entitlements": []}])
    app.state.directory.invalidate(subject)
    revoked = client.post("/api/apps/aicourse/launch", cookies={SESSION_COOKIE: session_id}, headers={"X-CSRF-Token": csrf})
    assert revoked.status_code == 403
    apps = client.get("/api/apps", cookies={SESSION_COOKIE: session_id}).json()
    assert all(not item.get("launchUrl") for item in apps["apps"])
    assert next(item for item in apps["discovery"] if item["productId"] == "aicourse")["appStatus"] == "not_entitled"

    # Explicit revocation wins over a still-present grant and fails closed.
    _set_orgs(settings, subject, [{"organization_id": "org-a", "name": "知行集团", "active": True, "entitlements": ["aicourse.access"], "revokedEntitlements": ["aicourse.access"]}])
    app.state.directory.invalidate(subject)
    revoked_me = client.get("/api/me", cookies={SESSION_COOKIE: session_id})
    assert revoked_me.status_code == 200
    assert revoked_me.json()["entitlementState"] == "active"
    assert revoked_me.json()["entitlements"] == []
    assert revoked_me.json()["effectiveEntitlements"] == []
    revoked_launch = client.post("/api/apps/aicourse/launch", cookies={SESSION_COOKIE: session_id}, headers={"X-CSRF-Token": csrf})
    assert revoked_launch.status_code == 403
    revoked_apps = client.get("/api/apps", cookies={SESSION_COOKIE: session_id}).json()
    revoked_item = next(item for item in revoked_apps["discovery"] if item["productId"] == "aicourse")
    assert revoked_item["appStatus"] == "not_entitled" and not revoked_item.get("launchUrl")

    # Inactive membership rejects both /api/me and launch.
    _set_orgs(settings, subject, [{"organization_id": "org-a", "name": "知行集团", "active": False, "entitlements": ["aicourse.access"]}])
    app.state.directory.invalidate(subject)
    assert client.get("/api/me", cookies={SESSION_COOKIE: session_id}).status_code == 403
    assert client.post("/api/apps/aicourse/launch", cookies={SESSION_COOKIE: session_id}, headers={"X-CSRF-Token": csrf}).status_code == 403

    # Restore, then simulate directory outage on a fresh launch -> 503, no stale grant reuse.
    _set_orgs(settings, subject, base_org)
    app.state.directory.invalidate(subject)
    app.state.directory.settings = settings.__class__(**{**settings.__dict__, "auth_issuer": "http://127.0.0.1:1"})
    assert client.post("/api/apps/aicourse/launch", cookies={SESSION_COOKIE: session_id}, headers={"X-CSRF-Token": csrf}).status_code == 503

    conn = connect(settings.portal_db)
    try:
        actions = [row[0] for row in conn.execute("SELECT action FROM audit_events WHERE action IN ('launch_denied','org_switch_denied')")]
        details = " ".join(str(row[0] or "") for row in conn.execute("SELECT detail FROM audit_events WHERE action IN ('launch_denied','org_switch_denied')"))
    finally:
        conn.close()
    assert actions.count("launch_denied") >= 3
    assert "org_switch_denied" in actions
    assert csrf not in details and "evil.example" not in details


def test_r404_concurrent_org_switch_has_single_winner(settings, monkeypatch):
    import ai_portal.portal_store as portal_store_module

    orgs = [
        {"organization_id": "org-a", "name": "知行集团", "active": True, "entitlements": ["aicourse.access"]},
        {"organization_id": "org-c", "name": "第二组织", "active": True, "entitlements": ["deeptutor.access"]},
    ]
    _set_orgs(settings, "user-alice", orgs)
    app, session_id, row, _sid = bind_session(settings, "alice")
    app.state.directory.invalidate(row["subject_id"])
    csrf = _csrf(app, session_id)

    # Audit failure inside rotate_session rolls back revoke + insert atomically.
    original_write_audit = portal_store_module.write_audit

    def failing_audit(*args, **kwargs):
        raise RuntimeError("injected audit failure")

    monkeypatch.setattr(portal_store_module, "write_audit", failing_audit)
    conn = connect(settings.portal_db)
    try:
        before = conn.execute("SELECT COUNT(*) FROM portal_sessions").fetchone()[0]
    finally:
        conn.close()
    with pytest.raises(RuntimeError, match="injected audit failure"):
        app.state.store.rotate_session(
            session_id,
            "org-c",
            audit={"actor": row["subject_id"], "tenant_id": row["tenant_id"], "resource": "org-c", "action": "org_switch"},
        )
    assert app.state.store.get_session(session_id) is not None
    conn = connect(settings.portal_db)
    try:
        after = conn.execute("SELECT COUNT(*) FROM portal_sessions").fetchone()[0]
    finally:
        conn.close()
    assert after == before
    monkeypatch.setattr(portal_store_module, "write_audit", original_write_audit)

    # Two concurrent HTTP switches using the same old session/CSRF: one winner, one rejected.
    barrier = threading.Barrier(2)
    results: list[tuple[int, str | None]] = []
    lock = threading.Lock()

    def attempt():
        worker = TestClient(app, follow_redirects=False)
        barrier.wait(5)
        response = worker.post(
            "/api/org/switch",
            cookies={SESSION_COOKIE: session_id},
            data={"organization_id": "org-c", "csrf_token": csrf},
            headers={"Origin": "http://testserver"},
        )
        with lock:
            results.append((response.status_code, response.cookies.get(SESSION_COOKIE)))

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    statuses = sorted(code for code, _ in results)
    assert statuses == [302, 401], results
    new_session_ids = [new_id for code, new_id in results if code == 302 and new_id]
    assert len(new_session_ids) == 1 and new_session_ids[0] != session_id
    assert app.state.store.get_session(session_id) is None
    assert app.state.store.get_session(new_session_ids[0]) is not None
    active = TestClient(app).get("/api/me", cookies={SESSION_COOKIE: new_session_ids[0]})
    assert active.status_code == 200 and active.json()["organizationId"] == "org-c"
    conn = connect(settings.portal_db)
    try:
        active_count = conn.execute(
            "SELECT COUNT(*) FROM portal_sessions WHERE subject_id = ? AND revoked = 0",
            (row["subject_id"],),
        ).fetchone()[0]
    finally:
        conn.close()
    assert active_count == 1


def test_r404_frontend_workspace_states_and_no_schema_expansion():
    root = Path(__file__).resolve().parents[1]
    actions = (root / "frontend/components/WorkspaceActions.tsx").read_text(encoding="utf-8")
    for text in (
        "正在校验应用权益",
        "当前组织未开通该应用，或权益已失效",
        "权限或目录服务暂不可用",
        "网络不可用",
        "正在确认组织成员关系并切换会话",
        "组织切换失败，当前组织保持不变",
        "登录会话已失效",
        "ws-session-actions",
        "setSelectedOrg(me.organizationId)",
        "退出未完成",
        "fetchWithTimeout",
        "DETAIL_MESSAGES",
    ):
        assert text in actions
    assert "document.cookie" not in actions and "localStorage" not in actions and "sessionStorage" not in actions

    page = (root / "frontend/app/workspace/page.tsx").read_text(encoding="utf-8")
    for status in ("待开通", "暂不可用", "即将接入", "可用"):
        assert status in page
    for token in (
        "reason",
        "discovery",
        "requestAccessUrl",
        "force-dynamic",
        "safeRequestAccessUrl",
        "fetchMeResult",
        "fetchAppsResult",
        "WorkspaceErrorPanel",
        "Promise.all",
        "app.category",
    ):
        assert token in page
    api = (root / "frontend/lib/api.ts").read_text(encoding="utf-8")
    assert "ApiResult" in api and "AbortSignal.timeout" in api and "status: 0" in api
    template = (root / "src/ai_portal/templates/workspace.html").read_text(encoding="utf-8")
    assert "app.appStatus" in template and "me.requestAccessUrl" in template and "已停用" in template

    css = (root / "frontend/app/globals.css").read_text(encoding="utf-8")
    assert ".ws-status.is-not-entitled" in css and ".ws-status.is-unavailable" in css and ".ws-action-status.ws-error" in css
    assert ".ws-error-panel" in css
    migrations = sorted(path.name for path in (root / "src/ai_portal/migrations").glob("*.sql"))
    assert len(migrations) == 25 and migrations[-1] == "023_portal.sql"
