from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.db import connect
from ai_portal.my_services import (
    PROJECTION_VERSION,
    MemoryServiceSource,
    ServiceSourceUnavailable,
    validate_exceptions_projection,
    validate_services_projection,
)
from ai_portal.portal_app import SESSION_COOKIE
from ai_portal.sso_policy import Scope
from tests.helpers import bind_session


def _set_orgs(settings, subject_id: str, orgs: list[dict]) -> None:
    conn = connect(settings.identity_db)
    try:
        conn.execute("UPDATE users SET organizations = ? WHERE subject_id = ?", (json.dumps(orgs, ensure_ascii=False), subject_id))
        conn.commit()
    finally:
        conn.close()


def _scope_payload(scope: Scope) -> dict:
    return {"issuer": scope.issuer, "sub": scope.sub, "tenant": scope.tenant, "org": scope.org}


def _active_component(**overrides) -> dict:
    return {
        "componentId": "comp-course",
        "product": "aicourse",
        "componentType": "course_package",
        "sourceRef": "pkg-real-001",
        "grantRef": "grant-real-001",
        "status": "active",
        "startsAt": "2026-12-01T00:00:00+00:00",
        "expiresAt": "2027-02-01T00:00:00+00:00",
        "remainingUsage": None,
        "usageUnit": None,
        "launchProductId": "aicourse",
        "reason": None,
        **overrides,
    }


def _active_service(scope: Scope, **overrides) -> dict:
    return {
        "serviceId": "svc-001",
        "offerId": "ai-developer-8w",
        "offerVersion": "v1",
        "displayName": "AI 应用开发工程师入门",
        "status": "active",
        "orderRef": "ORD-R405-001",
        "orderLineRef": "line-001",
        "purchasedAt": "2026-12-01T00:00:00+00:00",
        "startsAt": "2026-12-01T00:00:00+00:00",
        "expiresAt": "2027-02-01T00:00:00+00:00",
        "components": [_active_component()],
        "nextAction": {"kind": "launch", "label": "打开课程", "productId": "aicourse"},
        **overrides,
    }


def _services_payload(scope: Scope, services: list[dict], **extra) -> dict:
    return {
        "scope": _scope_payload(scope),
        "sourceVersion": "src-v1",
        "fetchedAt": "2026-12-31T10:00:00+00:00",
        "services": services,
        **extra,
    }


def _exceptions_payload(scope: Scope, exceptions: list[dict], **extra) -> dict:
    return {
        "scope": _scope_payload(scope),
        "sourceVersion": "src-v1",
        "fetchedAt": "2026-12-31T10:00:00+00:00",
        "exceptions": exceptions,
        **extra,
    }


def test_r405_projection_validation_strict_contract():
    scope = Scope("https://id.example", "u1", "t1", "o1")
    pending = {
        "serviceId": "svc-pending",
        "offerId": "ai-developer-8w",
        "offerVersion": "v2",
        "displayName": "待开通服务",
        "status": "pending",
        "components": [
            {
                "componentId": "comp-tutor",
                "product": "deeptutor",
                "componentType": "tutoring",
                "status": "pending",
            }
        ],
        "nextAction": {"kind": "none", "label": None, "productId": None},
    }
    payload = _services_payload(
        scope,
        [
            {
                **_active_service(scope),
                "price": "trust-me",
                "components": [_active_component(href="https://evil.example")],
                "nextAction": {"kind": "launch", "label": "打开", "productId": "aicourse", "href": "https://evil.example"},
            },
            pending,
        ],
    )
    projection = validate_services_projection(payload, scope)
    assert projection["projectionVersion"] == PROJECTION_VERSION
    assert projection["sourceVersion"] == "src-v1"
    active = projection["services"][0]
    assert active["status"] == "active" and active["expiringSoon"] is False
    assert active["nextAction"] == {"kind": "launch", "label": "打开", "productId": "aicourse"}
    assert "price" not in active and "href" not in active["nextAction"]
    assert "href" not in active["components"][0]
    assert projection["services"][1]["status"] == "pending" and not projection["services"][1].get("launchUrl")

    # Expiring window is computed from the authority expiry.
    soon = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    expiring = validate_services_projection(
        _services_payload(scope, [_active_service(scope, expiresAt=soon)]), scope
    )
    assert expiring["services"][0]["expiringSoon"] is True

    invalid_payloads = [
        _services_payload(Scope("https://id.example", "u1", "t1", "o2"), [_active_service(scope)]),
        _services_payload(scope, [_active_service(scope), _active_service(scope)]),
        _services_payload(scope, [_active_service(scope, status="paid")]),
        _services_payload(scope, [_active_service(scope, expiresAt="not-a-date")]),
        _services_payload(scope, [_active_service(scope, nextAction={"kind": "launch", "label": "打开", "productId": "Bad_ID"})]),
        _services_payload(scope, [_active_service(scope, components=[_active_component(grantRef=None)])]),
        _services_payload(scope, [_active_service(scope, components=[_active_component(product="BAD PRODUCT")])]),
        _services_payload(scope, [_active_service(scope, components=[_active_component(status="active", sourceRef=None)])]),
        _services_payload(scope, [_active_service(scope, status="pending")]),  # launch action on pending fails closed
        _services_payload(scope, [_active_service(scope, components=[_active_component(remainingUsage=-1)])]),
        {**_services_payload(scope, [_active_service(scope)]), "services": "not-a-list"},
    ]
    for bad in invalid_payloads:
        with pytest.raises(ServiceSourceUnavailable):
            validate_services_projection(bad, scope)

    exceptions = validate_exceptions_projection(
        _exceptions_payload(
            scope,
            [
                {
                    "exceptionId": "exc-1",
                    "serviceId": "svc-001",
                    "componentId": "comp-tutor",
                    "product": "deeptutor",
                    "status": "retrying",
                    "reason": "grant timeout",
                    "attempts": 2,
                    "retryable": True,
                    "orderRef": "ORD-R405-001",
                    "traceId": "trace-001",
                    "occurredAt": "2026-12-31T10:00:00+00:00",
                    "approveRefund": True,
                }
            ],
        ),
        scope,
    )
    assert exceptions["exceptions"][0]["status"] == "retrying"
    assert "approveRefund" not in exceptions["exceptions"][0]
    with pytest.raises(ServiceSourceUnavailable):
        validate_exceptions_projection(
            _exceptions_payload(scope, [{"exceptionId": "exc-1", "status": "open", "reason": "", "attempts": 0}]),
            scope,
        )


def test_r405_my_services_api_fail_closed_and_org_scope(settings):
    _set_orgs(
        settings,
        "user-alice",
        [
            {"organization_id": "org-a", "name": "知行集团", "active": True, "entitlements": ["aicourse.access"]},
            {"organization_id": "org-c", "name": "第二组织", "active": True, "entitlements": ["deeptutor.access"]},
        ],
    )
    app, old_session, row, _sid = bind_session(settings, "alice")
    app.state.directory.invalidate(row["subject_id"])
    client = TestClient(app, follow_redirects=False)

    # No configured production source: fail closed, no fabricated service cards.
    unavailable = client.get("/api/my-services", cookies={SESSION_COOKIE: old_session})
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"] == "service source unavailable"
    assert client.get("/api/my-services").status_code == 401

    scope_a = Scope(settings.auth_issuer, row["subject_id"], row["tenant_id"], "org-a")
    scope_c = Scope(settings.auth_issuer, row["subject_id"], row["tenant_id"], "org-c")
    source = MemoryServiceSource()
    source.put_services(scope_a, _services_payload(scope_a, [_active_service(scope_a)]))
    source.put_services(scope_c, _services_payload(scope_c, [_active_service(scope_c, serviceId="svc-c", displayName="第二组织服务")]))
    app.state.service_source = source

    listed = client.get("/api/my-services", cookies={SESSION_COOKIE: old_session})
    assert listed.status_code == 200
    assert listed.headers["cache-control"] == "no-store"
    body = listed.json()
    assert body["organizationId"] == "org-a" and body["projectionVersion"] == PROJECTION_VERSION
    assert [item["serviceId"] for item in body["services"]] == ["svc-001"]
    assert body["services"][0]["components"][0]["grantRef"] == "grant-real-001"
    assert body["requestId"]
    assert "token" not in listed.text.lower()

    # Organization switch clears old projection: new scope only sees its own services; old session/CSRF are dead.
    csrf = app.state.store.get_session(old_session)["csrf_token"]
    switched = client.post(
        "/api/org/switch",
        cookies={SESSION_COOKIE: old_session},
        data={"organization_id": "org-c", "csrf_token": csrf},
        headers={"Origin": "http://testserver"},
    )
    assert switched.status_code == 302
    new_session = switched.cookies.get(SESSION_COOKIE)
    assert new_session and new_session != old_session
    assert client.get("/api/my-services", cookies={SESSION_COOKIE: old_session}).status_code == 401
    after = client.get("/api/my-services", cookies={SESSION_COOKIE: new_session})
    assert after.status_code == 200
    after_body = after.json()
    assert after_body["organizationId"] == "org-c"
    assert [item["serviceId"] for item in after_body["services"]] == ["svc-c"]
    assert all(item["serviceId"] != "svc-001" for item in after_body["services"])

    # Scope mismatch or malformed authority payload fails closed.
    source.put_services(scope_c, _services_payload(scope_a, [_active_service(scope_a)]))
    assert client.get("/api/my-services", cookies={SESSION_COOKIE: new_session}).status_code == 503
    source.denied = True
    denied = client.get("/api/my-services", cookies={SESSION_COOKIE: new_session})
    assert denied.status_code == 403 and denied.json()["detail"] == "service source denied"
    source.denied = False
    source.unavailable = True
    assert client.get("/api/my-services", cookies={SESSION_COOKIE: new_session}).status_code == 503


def test_r405_admin_service_exceptions_read_only(settings):
    app, alice_session, _alice_row, _sid = bind_session(settings, "alice")
    source = MemoryServiceSource()
    app.state.service_source = source
    client = TestClient(app, follow_redirects=False)
    assert client.get("/api/admin/service-exceptions", cookies={SESSION_COOKIE: alice_session}).status_code == 403

    admin_app, admin_session, admin_row, _admin_sid = bind_session(settings, "tenantadmin")
    admin_app.state.directory.invalidate(admin_row["subject_id"])
    admin_app.state.service_source = source
    admin_client = TestClient(admin_app, follow_redirects=False)
    scope = Scope(settings.auth_issuer, admin_row["subject_id"], admin_row["tenant_id"], "org-a")
    source.put_exceptions(
        scope,
        _exceptions_payload(
            scope,
            [
                {
                    "exceptionId": "exc-1",
                    "serviceId": "svc-001",
                    "componentId": "comp-course",
                    "product": "aicourse",
                    "status": "open",
                    "reason": "grant timeout",
                    "attempts": 3,
                    "retryable": True,
                    "orderRef": "ORD-R405-001",
                    "traceId": "trace-001",
                    "occurredAt": "2026-12-31T10:00:00Z",
                }
            ],
        ),
    )
    # tenantadmin's session org is org-a, matching the fixture scope.
    listed = admin_client.get("/api/admin/service-exceptions", cookies={SESSION_COOKIE: admin_session})
    assert listed.status_code == 200
    body = listed.json()
    assert body["readOnly"] is True and body["projectionVersion"] == PROJECTION_VERSION
    assert body["exceptions"][0]["exceptionId"] == "exc-1"
    assert "approveRefund" not in body["exceptions"][0]
    # Read-only BFF: no mutation method is exposed.
    assert admin_client.post("/api/admin/service-exceptions", cookies={SESSION_COOKIE: admin_session}).status_code == 405
    source.unavailable = True
    assert admin_client.get("/api/admin/service-exceptions", cookies={SESSION_COOKIE: admin_session}).status_code == 503
    source.unavailable = False
    source.denied = True
    assert admin_client.get("/api/admin/service-exceptions", cookies={SESSION_COOKIE: admin_session}).status_code == 403


def test_r405_frontend_services_contract_and_no_schema_expansion():
    from ai_portal.hosts import surface_allows

    assert surface_allows("workspace", "/api/my-services", local_rp_enabled=False, single_host=False)
    assert surface_allows("workspace", "/workspace/services", local_rp_enabled=False, single_host=False)
    assert surface_allows("admin", "/api/admin/service-exceptions", local_rp_enabled=False, single_host=False)
    assert not surface_allows("public", "/api/my-services", local_rp_enabled=False, single_host=False)
    root = Path(__file__).resolve().parents[1]
    page = (root / "frontend/app/workspace/services/page.tsx").read_text(encoding="utf-8")
    for text in (
        "待开通",
        "已开通",
        "即将到期",
        "已完成",
        "退款中",
        "部分开通",
        "开通失败",
        "撤权中",
        "我的服务暂不可用",
        "fetchMyServicesResult",
        "WorkspaceActions",
        "remainingUsage",
        "orderRef",
    ):
        assert text in page
    assert "localStorage" not in page and "document.cookie" not in page and "dangerouslySetInnerHTML" not in page

    workspace = (root / "frontend/app/workspace/page.tsx").read_text(encoding="utf-8")
    assert "/workspace/services" in workspace and "我的服务" in workspace
    api = (root / "frontend/lib/api.ts").read_text(encoding="utf-8")
    assert "fetchMyServicesResult" in api and "MyServicesProjection" in api
    css = (root / "frontend/app/globals.css").read_text(encoding="utf-8")
    for token in (".ms-grid", ".ms-meta", ".ms-component", ":focus-visible"):
        assert token in css
    proxy = (root / "frontend/lib/proxy.ts").read_text(encoding="utf-8")
    assert "my-services" in proxy and "service-exceptions" in proxy
    migrations = sorted(path.name for path in (root / "src/ai_portal/migrations").glob("*.sql"))
    assert len(migrations) == 27 and migrations[-1] == "024_portal.sql"
    # Planning sample offers must not be imported as runtime data or auto-published.
    assert not list((root / "src/ai_portal").rglob("offers.example.json"))
    assert not list((root / "data").rglob("offers.example.json")) if (root / "data").exists() else True
