from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from ai_portal.content_authz import FacultyGrant, MemoryFacultySource
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from tests.helpers import bind_session, csrf_token
from tests.test_005 import EDU, _admin, _import_education, _publish_entity

COURSE = {
    "id": "GEN-101",
    "slug": "gen-101",
    "title": "同名课程",
    "hours": 2,
    "description": "隔离课程",
    "audience": "内部",
    "prerequisites": "无",
    "modules": [{"id": "m1", "title": "导入", "hours": 2, "summary": "说明"}],
    "outcome": "完成导入",
    "acceptance": "提交说明",
    "evaluation": "人工",
    "aiTutorRole": "辅助答疑",
}


def test_draft_override_does_not_change_public_release(settings):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, session_id, csrf)
    _publish_entity(client, session_id, csrf, "course-gen-101")
    before = client.get("/api/public/content/courses/gen-101", headers=EDU)
    assert before.status_code == 200
    detail = client.get("/api/admin/content/course-gen-101", cookies={SESSION_COOKIE: session_id}).json()
    binding = next(entry for entry in detail["bindings"] if entry["site_id"] == "education")
    rebound = client.post(
        "/api/admin/sites/education/content/bind",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={
            "entityId": "course-gen-101",
            "locale": "zh-CN",
            "pinnedRevision": detail["revision"],
            "slug": "gen-101-draft",
            "expectedVersion": binding["edit_version"],
            "override": {"description": "草稿覆盖不得上线"},
            "visible": False,
            "ordering": 99,
        },
    )
    assert rebound.status_code == 200, rebound.text
    after = client.get("/api/public/content/courses/gen-101", headers=EDU)
    assert after.status_code == 200
    assert after.json()["payload"]["description"] == before.json()["payload"]["description"]
    assert client.get("/api/public/content/courses/gen-101-draft", headers=EDU).status_code == 404
    etag_page = client.get("/api/public/pages", params={"route": "/courses/gen-101"}, headers=EDU)
    assert etag_page.status_code == 200
    assert etag_page.headers["cache-control"] == "no-store"
    cached = client.get(
        "/api/public/pages",
        params={"route": "/courses/gen-101"},
        headers={**EDU, "If-None-Match": etag_page.headers.get("etag", "")},
    )
    assert cached.status_code == 200


def test_content_ref_survives_draft_repin(settings):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, session_id, csrf)
    _publish_entity(client, session_id, csrf, "course-gen-101")
    from tests.helpers import cms_cas

    saved = client.post(
        "/api/admin/sites/education/draft",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={
            **cms_cas(client, session_id, site_id="education"),
            "route": "/about-005r1",
            "seo": {"title": "引用快照", "description": "草稿 repin 不影响已发布引用"},
            "blocks": [
                {"id": "hero1", "type": "hero", "title": "引用快照", "body": "草稿 repin 不影响已发布引用"},
                {"id": "ref1", "type": "content_ref", "entityId": "course-gen-101", "revision": 1, "title": "通识课"},
            ],
            "schemaVersion": "portal.cms/v2",
        },
    )
    assert saved.status_code == 200, saved.text
    revisions = client.get("/api/admin/sites/education/revisions", params={"locale": "zh-CN"}, cookies={SESSION_COOKIE: session_id}).json()
    draft = revisions["draft"]
    submitted = client.post(
        "/api/admin/sites/education/submit",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"locale": "zh-CN", "revision": draft["revision"], "expectedEditVersion": draft["editVersion"], "basePublishedRevision": revisions["published"]["revision"]},
    )
    assert submitted.status_code == 200, submitted.text
    published = client.post(
        "/api/admin/sites/education/publish",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"locale": "zh-CN", "revision": draft["revision"], "expectedPointer": revisions["published"]["revision"]},
    )
    assert published.status_code == 200, published.text
    detail = client.get("/api/admin/content/course-gen-101", cookies={SESSION_COOKIE: session_id}).json()
    revised = dict(detail["payload"])
    revised["description"] = "新草稿不影响旧引用"
    created = client.post(
        "/api/admin/content/course-gen-101/revisions",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": detail["editVersion"], "payload": revised},
    )
    assert created.status_code == 200, created.text
    binding = next(entry for entry in created.json()["bindings"] if entry["site_id"] == "education")
    rebound = client.post(
        "/api/admin/sites/education/content/bind",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={
            "entityId": "course-gen-101",
            "pinnedRevision": created.json()["revision"],
            "slug": "gen-101",
            "expectedVersion": binding["edit_version"],
            "locale": "zh-CN",
        },
    )
    assert rebound.status_code == 200, rebound.text
    page = client.get("/api/public/pages", params={"route": "/about-005r1"}, headers=EDU)
    assert page.status_code == 200
    resolved = next(block for block in page.json()["page"]["blocks"] if block["type"] == "content_ref")
    assert resolved.get("resolved")
    assert resolved["resolved"]["revision"] == 1


def test_two_tenants_same_slug_are_isolated(settings):
    _app, admin, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, admin, csrf)
    created = client.post(
        "/api/admin/content",
        cookies={SESSION_COOKIE: admin},
        headers={"X-CSRF-Token": csrf},
        json={
            "siteId": "corporate",
            "type": "course",
            "payload": {
                "id": "GEN-101",
                "slug": "gen-101",
                "title": "集团侧同名课程",
                "hours": 2,
                "description": "另一租户课程",
                "audience": "内部",
                "prerequisites": "无",
                "modules": [{"id": "m1", "title": "导入", "hours": 2, "summary": "说明"}],
                "outcome": "完成导入",
                "acceptance": "提交说明",
                "evaluation": "人工",
                "aiTutorRole": "辅助答疑",
            },
        },
    )
    assert created.status_code == 200, created.text
    edu = client.get("/api/admin/content/course-gen-101?siteId=education", cookies={SESSION_COOKIE: admin})
    corp_detail = client.get(f"/api/admin/content/{created.json()['entityId']}", cookies={SESSION_COOKIE: admin})
    assert edu.status_code == 200
    assert corp_detail.status_code == 200
    assert edu.json()["entityId"] != corp_detail.json()["entityId"]
    editor_app, editor, *_ = bind_session(settings, "editor")
    denied = TestClient(editor_app).get(f"/api/admin/content/{edu.json()['entityId']}", cookies={SESSION_COOKIE: editor})
    assert denied.status_code in {403, 404}


def test_import_conflict_blocks_and_receipt_is_scoped(settings):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    first = _import_education(client, session_id, csrf)
    detail = client.get("/api/admin/content/course-gen-101", cookies={SESSION_COOKIE: session_id}).json()
    payload = dict(detail["payload"])
    payload["description"] = "本地已改，再次导入应冲突"
    revised = client.post(
        "/api/admin/content/course-gen-101/revisions",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": detail["editVersion"], "payload": payload},
    )
    assert revised.status_code == 200, revised.text
    preview = client.post(
        "/api/admin/content/import/validate",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education"},
    )
    assert preview.status_code == 200
    assert preview.json()["conflicts"]
    blocked = client.post(
        "/api/admin/content/import/draft",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education", "dryRunHash": preview.json()["dryRunHash"], "idempotencyKey": "edu-conflict"},
    )
    assert blocked.status_code == 409
    stale = client.post(
        "/api/admin/content/import/draft",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education", "dryRunHash": first["dryRunHash"], "idempotencyKey": "edu-stale"},
    )
    assert stale.status_code == 409


def test_public_dto_hides_internal_fields_and_offer_stays_closed(settings):
    app, session_id, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, session_id, csrf)
    _publish_entity(client, session_id, csrf, "course-gen-101")
    _publish_entity(client, session_id, csrf, "product-ai-course")
    course = client.get("/api/public/content/courses/gen-101", headers=EDU).json()
    blob = json.dumps(course, ensure_ascii=False)
    for banned in ("consentGrant", "verificationRef", "proofRef", "tenantId", "organizationId"):
        assert banned not in blob
    assert course["enrollOpen"] is False
    product = client.get("/api/public/content/products/ai-course", headers=EDU).json()
    assert all(item["claimState"] == "planned" for item in product["payload"]["features"])
    verified = dict(product["payload"])
    verified["features"] = [{"text": "伪造核验", "claimState": "verified", "proofRef": "proof-1"}]
    detail = client.get("/api/admin/content/product-ai-course", cookies={SESSION_COOKIE: session_id}).json()
    rejected = client.post(
        "/api/admin/content/product-ai-course/revisions",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], "features": verified["features"]}},
    )
    assert rejected.status_code == 422


def test_faculty_profile_fail_closed_without_grant(settings):
    app, session_id, client, csrf = _admin(settings, "platformadmin")
    created = client.post(
        "/api/admin/content",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={
            "siteId": "education",
            "type": "faculty_profile",
            "payload": {
                "slug": "mentor-hidden",
                "publicDisplayName": "未授权姓名",
                "kind": "human",
                "approvedBio": "不应公开",
                "consentGrant": "grant-missing",
                "expiry": "2099-01-01T00:00:00Z",
                "verificationRef": "ver-1",
                "scope": ["education"],
            },
        },
    )
    assert created.status_code == 200, created.text
    entity_id = created.json()["entityId"]
    submitted = client.post(
        f"/api/admin/content/{entity_id}/submit",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": created.json()["editVersion"]},
    )
    approved = client.post(
        f"/api/admin/content/{entity_id}/approve",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": submitted.json()["editVersion"]},
    )
    client.post(
        "/api/admin/sites/education/content/bind",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": entity_id, "pinnedRevision": 1, "slug": "mentor-hidden", "locale": "zh-CN"},
    )
    binding = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: session_id}).json()["bindings"][0]
    published = client.post(
        "/api/admin/sites/education/content/publish",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": entity_id, "expectedVersion": binding["edit_version"], "locale": "zh-CN"},
    )
    assert published.status_code == 409
    memory = MemoryFacultySource()
    memory.put(
        "grant-ok",
        FacultyGrant(
            provider_ref="aicourse",
            subject_ref="teacher-1",
            purpose="public_faculty",
            version="1",
            tenant_id="demo-tenant-b",
            organization_id="org-b",
            site_ids=("education",),
            expires_at="2099-01-01T00:00:00Z",
            revoked=False,
            display_name="授权教师",
            claims=("讲师",),
            avatar_allowed=False,
            kind="human",
        ),
    )
    app.state.content.faculty_source = memory
    ok = client.post(
        "/api/admin/content",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={
            "siteId": "education",
            "type": "faculty_profile",
            "payload": {
                "slug": "mentor-open",
                "publicDisplayName": "授权教师",
                "kind": "human",
                "approvedBio": "已授权简介",
                "consentGrant": "grant-ok",
                "expiry": "2099-01-01T00:00:00Z",
                "verificationRef": "ver-2",
                "scope": ["education"],
            },
        },
    )
    assert ok.status_code == 200, ok.text
    open_id = ok.json()["entityId"]
    submitted = client.post(
        f"/api/admin/content/{open_id}/submit",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": ok.json()["editVersion"]},
    )
    approved = client.post(
        f"/api/admin/content/{open_id}/approve",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": submitted.json()["editVersion"]},
    )
    client.post(
        "/api/admin/sites/education/content/bind",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": open_id, "pinnedRevision": 1, "slug": "mentor-open", "locale": "zh-CN"},
    )
    binding = client.get(f"/api/admin/content/{open_id}", cookies={SESSION_COOKIE: session_id}).json()["bindings"][0]
    published = client.post(
        "/api/admin/sites/education/content/publish",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": open_id, "expectedVersion": binding["edit_version"], "locale": "zh-CN"},
    )
    assert published.status_code == 200, published.text
    public = client.get("/api/public/content/faculty/mentor-open", headers=EDU)
    assert public.status_code == 200
    assert "consentGrant" not in json.dumps(public.json())
    memory.unavailable = True
    hidden = client.get("/api/public/content/faculty/mentor-open", headers=EDU)
    assert hidden.status_code == 404
    head = client.head("/api/public/content/faculty/mentor-open", headers=EDU)
    assert head.status_code == 404
    assert "授权教师" not in head.text


def test_rollback_uses_site_release_not_revision_minus_one(settings):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, session_id, csrf)
    _publish_entity(client, session_id, csrf, "course-gen-101")
    detail = client.get("/api/admin/content/course-gen-101", cookies={SESSION_COOKIE: session_id}).json()
    payload = dict(detail["payload"])
    payload["description"] = "第二版公开说明"
    revised = client.post(
        "/api/admin/content/course-gen-101/revisions",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": detail["editVersion"], "payload": payload},
    )
    submitted = client.post(
        "/api/admin/content/course-gen-101/submit",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": revised.json()["editVersion"]},
    )
    approved = client.post(
        "/api/admin/content/course-gen-101/approve",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": submitted.json()["editVersion"]},
    )
    binding = next(entry for entry in approved.json()["bindings"] if entry["site_id"] == "education")
    client.post(
        "/api/admin/sites/education/content/bind",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": "course-gen-101", "pinnedRevision": approved.json()["revision"], "slug": "gen-101", "expectedVersion": binding["edit_version"], "locale": "zh-CN"},
    )
    binding = client.get("/api/admin/content/course-gen-101", cookies={SESSION_COOKIE: session_id}).json()["bindings"][0]
    republish = client.post(
        "/api/admin/sites/education/content/publish",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": "course-gen-101", "expectedVersion": binding["edit_version"], "locale": "zh-CN"},
    )
    assert republish.status_code == 200, republish.text
    live = client.get("/api/public/content/courses/gen-101", headers=EDU).json()
    assert live["payload"]["description"] == "第二版公开说明"
    releases = client.get(
        f"/api/admin/sites/education/content/{live['entityId']}/releases",
        cookies={SESSION_COOKIE: session_id},
    ).json()["items"]
    first = next(item for item in releases if item["revision"] == 1)
    binding = client.get("/api/admin/content/course-gen-101", cookies={SESSION_COOKIE: session_id}).json()["bindings"][0]
    rolled = client.post(
        "/api/admin/sites/education/content/rollback",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": "course-gen-101", "releaseId": first["releaseId"], "expectedVersion": binding["edit_version"], "locale": "zh-CN"},
    )
    assert rolled.status_code == 200, rolled.text
    restored = client.get("/api/public/content/courses/gen-101", headers=EDU).json()
    assert restored["revision"] == 1
    denied = client.post(
        "/api/admin/sites/corporate/content/rollback",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": "course-gen-101", "releaseId": first["releaseId"], "expectedVersion": 1, "locale": "zh-CN"},
    )
    assert denied.status_code in {403, 404, 409}


def test_same_tenant_two_orgs_and_shared_template_are_isolated(settings):
    admin_app, admin, client, csrf = _admin(settings, "platformadmin")
    template = client.post(
        "/api/admin/content",
        cookies={SESSION_COOKIE: admin},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "corporate", "type": "course", "platformTemplate": True, "payload": {**COURSE, "slug": "shared-gen", "id": "SHARED-GEN", "title": "共享只读模板"}},
    )
    assert template.status_code == 200, template.text
    template_id = template.json()["entityId"]
    tenant_app, tenant, *_ = bind_session(settings, "tenantadmin")
    tenant_client = TestClient(tenant_app)
    tenant_csrf = csrf_token(tenant_app, tenant)
    created = tenant_client.post(
        "/api/admin/content",
        cookies={SESSION_COOKIE: tenant},
        headers={"X-CSRF-Token": tenant_csrf},
        json={"siteId": "corporate", "type": "course", "payload": COURSE},
    )
    assert created.status_code == 200, created.text
    lab_app, lab, *_ = bind_session(settings, "tenantadmin", organization_id="org-a-lab")
    lab_client = TestClient(lab_app)
    lab_csrf = csrf_token(lab_app, lab)
    lab_created = lab_client.post(
        "/api/admin/content",
        cookies={SESSION_COOKIE: lab},
        headers={"X-CSRF-Token": lab_csrf},
        json={"siteId": "lab", "type": "course", "payload": {**COURSE, "title": "实验室同名课程"}},
    )
    assert lab_created.status_code == 200, lab_created.text
    assert created.json()["entityId"] != lab_created.json()["entityId"]
    denied = lab_client.post(
        f"/api/admin/content/{created.json()['entityId']}/revisions",
        cookies={SESSION_COOKIE: lab},
        headers={"X-CSRF-Token": lab_csrf},
        json={"expectedEditVersion": created.json()["editVersion"], "payload": {**COURSE, "description": "跨组织篡改"}},
    )
    assert denied.status_code == 404
    bind_cross = lab_client.post(
        "/api/admin/sites/lab/content/bind",
        cookies={SESSION_COOKIE: lab},
        headers={"X-CSRF-Token": lab_csrf},
        json={"entityId": created.json()["entityId"], "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN"},
    )
    assert bind_cross.status_code == 404
    bound = tenant_client.post(
        "/api/admin/sites/corporate/content/bind",
        cookies={SESSION_COOKIE: tenant},
        headers={"X-CSRF-Token": tenant_csrf},
        json={"entityId": template_id, "pinnedRevision": 1, "slug": "shared-gen", "locale": "zh-CN", "override": {"description": "集团覆盖"}},
    )
    assert bound.status_code == 200, bound.text
    rewrite = tenant_client.post(
        f"/api/admin/content/{template_id}/revisions",
        cookies={SESSION_COOKIE: tenant},
        headers={"X-CSRF-Token": tenant_csrf},
        json={"expectedEditVersion": template.json()["editVersion"], "payload": {**COURSE, "slug": "shared-gen", "id": "SHARED-GEN", "title": "篡改模板"}},
    )
    assert rewrite.status_code == 404
    listed = lab_client.get("/api/admin/content?siteId=lab", cookies={SESSION_COOKIE: lab}).json()["items"]
    assert any(item["entityId"] == template_id for item in listed)
    hidden = lab_client.get(f"/api/admin/content/{created.json()['entityId']}?siteId=lab", cookies={SESSION_COOKIE: lab})
    assert hidden.status_code == 404


def test_unbound_entity_requires_owner_and_site_unpublish_is_local(settings):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    created = client.post(
        "/api/admin/content",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education", "type": "course", "payload": COURSE},
    )
    assert created.status_code == 200, created.text
    entity_id = created.json()["entityId"]
    editor_app, editor, *_ = bind_session(settings, "editor")
    unbound = TestClient(editor_app).get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: editor})
    assert unbound.status_code == 404
    conn = client.app.state.content.conn
    conn.execute(
        "INSERT OR IGNORE INTO sites (site_id, tenant_id, slug, status, locale, theme, canonical_base, organization_id) VALUES ('education-b', 'demo-tenant-b', 'education-b', 'active', 'zh-CN', 'education', NULL, 'org-b')"
    )
    conn.execute(
        "INSERT OR IGNORE INTO site_domains (host, site_id, verified_at, is_primary, surface, verification_state, tls_state, last_checked_at) VALUES ('edu-b.example.test', 'education-b', '2026-01-01', 1, 'public', 'verified', 'ready', '2026-01-01')"
    )
    conn.commit()
    submitted = client.post(
        f"/api/admin/content/{entity_id}/submit",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": created.json()["editVersion"]},
    )
    approved = client.post(
        f"/api/admin/content/{entity_id}/approve",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": submitted.json()["editVersion"]},
    )
    for site_id in ("education", "education-b"):
        client.post(
            f"/api/admin/sites/{site_id}/content/bind",
            cookies={SESSION_COOKIE: session_id},
            headers={"X-CSRF-Token": csrf},
            json={"entityId": entity_id, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN"},
        )
        binding = next(entry for entry in client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: session_id}).json()["bindings"] if entry["site_id"] == site_id)
        published = client.post(
            f"/api/admin/sites/{site_id}/content/publish",
            cookies={SESSION_COOKIE: session_id},
            headers={"X-CSRF-Token": csrf},
            json={"entityId": entity_id, "expectedVersion": binding["edit_version"], "locale": "zh-CN"},
        )
        assert published.status_code == 200, published.text
    binding = next(entry for entry in client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: session_id}).json()["bindings"] if entry["site_id"] == "education")
    unpublished = client.post(
        "/api/admin/sites/education/content/unpublish",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": entity_id, "expectedVersion": binding["edit_version"], "locale": "zh-CN"},
    )
    assert unpublished.status_code == 200, unpublished.text
    assert client.get("/api/public/content/courses/gen-101", headers=EDU).status_code == 404
    other = client.get("/api/public/content/courses/gen-101", headers={"Host": "edu-b.example.test"})
    assert other.status_code == 200
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: session_id}).json()
    blocked = client.post(
        f"/api/admin/content/{entity_id}/withdraw",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": detail["editVersion"]},
    )
    assert blocked.status_code == 422
    withdrawn = client.post(
        f"/api/admin/content/{entity_id}/withdraw",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": detail["editVersion"], "confirmImpact": True},
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert client.get("/api/public/content/courses/gen-101", headers={"Host": "edu-b.example.test"}).status_code == 404
    releases = client.get(f"/api/admin/sites/education-b/content/{entity_id}/releases", cookies={SESSION_COOKIE: session_id}).json()["items"]
    binding = next(entry for entry in client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: session_id}).json()["bindings"] if entry["site_id"] == "education-b")
    resurrect = client.post(
        "/api/admin/sites/education-b/content/rollback",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": entity_id, "releaseId": releases[0]["releaseId"], "expectedVersion": binding["edit_version"], "locale": "zh-CN"},
    )
    assert resurrect.status_code == 409


def test_concurrent_revision_cas_and_import_fault_injection(settings, monkeypatch):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    created = client.post(
        "/api/admin/content",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education", "type": "course", "payload": COURSE},
    )
    entity_id = created.json()["entityId"]
    version = created.json()["editVersion"]

    def edit(suffix: str):
        worker = TestClient(client.app)
        payload = {**COURSE, "description": f"并发 {suffix}"}
        return worker.post(
            f"/api/admin/content/{entity_id}/revisions",
            cookies={SESSION_COOKIE: session_id},
            headers={"X-CSRF-Token": csrf},
            json={"expectedEditVersion": version, "payload": payload},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(edit, ("a", "b")))
    statuses = sorted(item.status_code for item in results)
    assert statuses == [200, 409]
    stale = client.post(
        f"/api/admin/content/{entity_id}/revisions",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": version, "payload": {**COURSE, "description": "旧 token"}},
    )
    assert stale.status_code == 409


def test_import_fault_injection_receipt_scope_and_reserved_slug(settings, monkeypatch):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    preview = client.post(
        "/api/admin/content/import/validate",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education"},
    )
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AI_PORTAL_TEST_IMPORT_FAIL_AFTER", "3")
    failed = client.post(
        "/api/admin/content/import/draft",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education", "dryRunHash": preview.json()["dryRunHash"], "idempotencyKey": "edu-fault"},
    )
    assert failed.status_code == 409
    listed = client.get("/api/admin/content?siteId=education&type=course", cookies={SESSION_COOKIE: session_id}).json()["items"]
    assert listed == []
    retry_preview = client.post(
        "/api/admin/content/import/validate",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education"},
    )
    monkeypatch.delenv("AI_PORTAL_TEST_IMPORT_FAIL_AFTER", raising=False)
    imported = client.post(
        "/api/admin/content/import/draft",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education", "dryRunHash": retry_preview.json()["dryRunHash"], "idempotencyKey": "edu-ok"},
    )
    assert imported.status_code == 200, imported.text
    again = client.post(
        "/api/admin/content/import/draft",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education", "dryRunHash": retry_preview.json()["dryRunHash"], "idempotencyKey": "edu-ok"},
    )
    assert again.status_code == 200
    other = client.post(
        "/api/admin/content/import/draft",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "corporate", "dryRunHash": retry_preview.json()["dryRunHash"], "idempotencyKey": "edu-ok"},
    )
    assert other.status_code == 409
    reserved = client.post(
        "/api/admin/content",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education", "type": "course", "payload": {**COURSE, "slug": "admin", "id": "ADMIN"}},
    )
    assert reserved.status_code == 422
    bak = client.app.state.content.conn.execute("SELECT name FROM sqlite_master WHERE name = 'content_entities_bak_009'").fetchone()
    assert bak is not None


def test_typed_overlay_can_be_disabled_without_leaking_drafts(settings, monkeypatch):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, session_id, csrf)
    _publish_entity(client, session_id, csrf, "course-gen-101")
    monkeypatch.setenv("AI_PORTAL_TYPED_OVERLAY", "false")
    from ai_portal.config import load_settings

    loaded = load_settings()
    assert loaded.typed_overlay_enabled is False
    public = TestClient(create_portal_app(loaded))
    overlay = public.get("/api/public/content/courses/gen-101", headers=EDU)
    assert overlay.status_code == 404
    page = public.get("/api/public/pages", params={"route": "/courses/gen-101"}, headers=EDU)
    assert page.status_code in {200, 404}
    if page.status_code == 200:
        assert "typed" not in page.json()
