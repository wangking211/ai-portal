from __future__ import annotations

import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from ai_portal.content_authz import (
    CourseOffer,
    FacultyGrant,
    HttpFacultySource,
    HttpOfferSource,
    MemoryFacultySource,
    MemoryOfferSource,
    SourceDenied,
    SourceUnavailable,
)
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from ai_portal.showcase_source import HttpShowcaseSource
from tests.helpers import bind_session, csrf_token, publish_reviewed
from tests.test_005 import EDU, _admin, _import_education, _publish_entity
from tests.test_005r1 import COURSE

ROOT = Path(__file__).resolve().parents[1]


def _drill():
    spec = importlib.util.spec_from_file_location("content_migration_drill", ROOT / "scripts" / "content_migration_drill.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _post(client, sid, csrf, path, body):
    return client.post(path, cookies={SESSION_COOKIE: sid}, headers={"X-CSRF-Token": csrf}, json=body)


def _create_approved(client, sid, csrf, site_id, entity_type, payload, slug):
    created = _post(client, sid, csrf, "/api/admin/content", {"siteId": site_id, "type": entity_type, "payload": payload})
    assert created.status_code == 200, created.text
    entity_id = created.json()["entityId"]
    submitted = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/submit", {"expectedEditVersion": created.json()["editVersion"]})
    assert submitted.status_code == 200, submitted.text
    approved = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/approve", {"expectedEditVersion": submitted.json()["editVersion"]})
    assert approved.status_code == 200, approved.text
    bound = _post(
        client, sid, csrf, f"/api/admin/sites/{site_id}/content/bind",
        {"entityId": entity_id, "pinnedRevision": approved.json()["revision"], "slug": slug, "locale": "zh-CN"},
    )
    assert bound.status_code == 200, bound.text
    return entity_id


def _binding(client, sid, entity_id, site_id="education"):
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    return next(entry for entry in detail["bindings"] if entry["site_id"] == site_id)


def _release_count(app, entity_id):
    return app.state.content.conn.execute("SELECT COUNT(*) FROM content_site_releases WHERE entity_id = ?", (entity_id,)).fetchone()[0]


# --- R2-00 migration -------------------------------------------------------------------------


def test_migration_drill_isolates_conflicts_reruns_and_restores(tmp_path):
    report = _drill().run_drill(tmp_path / "drill")
    kinds = {(item["kind"], item["siteId"]) for item in report["conflicts"]}
    assert ("mixed_scope", "corp") in kinds and ("mixed_scope", "lab") in kinds
    assert ("unapproved_pointer", "edu") in kinds
    assert ("orphan_binding", "edu") in kinds
    assert ("id_collision", None) in kinds and ("orphan_revision", None) in kinds
    view = report["publicView"]
    assert view["edu/gen-101"] and view["corp/gen-101"] and view["corp/gen-101"] != view["edu/gen-101"]
    for hidden in ("corp/gen-101-cross", "lab/gen-101", "edu/draft-x", "edu/ghost", "edu/col"):
        assert view[hidden] is None, hidden
    assert view["corp/col-y"]
    assert "/courses/draft-x" not in view["edu.sitemap"] and "/courses/col" not in view["edu.sitemap"]
    assert view["lab.sitemap"] == []
    assert view["edu.legacyAliasRef"] == view["edu/gen-101"]
    assert report["secondRun"]["conflicts"] == 0 and report["secondRun"]["promoted"] == 0
    assert report["rerunStable"] is True
    assert report["integrity"] == {
        "integrityCheck": "ok",
        "foreignKeyViolations": 0,
        "releasesWithoutEntity": 0,
        "pointersWithoutRelease": 0,
        "duplicateOwnerSlugs": 0,
    }
    assert report["legacyCmsUnchanged"] is True
    assert report["restore"]["matchesPreMigration"] is True and report["restore"]["schemaIs009"] is True


def test_conflict_resolution_is_explicit_and_never_auto_publishes(tmp_path):
    drill = _drill()
    drill.run_drill(tmp_path / "drill")
    from ai_portal.content_store import ContentStore
    from ai_portal.db import connect

    conn = connect(tmp_path / "drill" / "portal-009.sqlite")
    store = ContentStore(conn)
    conflicts = {(item["kind"], item["siteId"]): item for item in store.list_conflicts()}
    acknowledged = store.resolve_conflict(conflicts[("id_collision", None)]["conflictId"], resolution="acknowledge", actor="ops")
    assert acknowledged["state"] == "acknowledged"
    assert store.published_by_slug("edu", "zh-CN", "col") is None
    unbound = store.resolve_conflict(conflicts[("mixed_scope", "corp")]["conflictId"], resolution="unbind", actor="ops")
    assert unbound["state"] == "resolved"
    assert store.published_by_slug("corp", "zh-CN", "gen-101-cross") is None
    cloned = store.resolve_conflict(conflicts[("mixed_scope", "lab")]["conflictId"], resolution="clone_to_site_owner", actor="ops")
    assert cloned["state"] == "resolved"
    clone = conn.execute("SELECT * FROM content_entities WHERE owner_scope = 'tenant-a:org-lab'").fetchone()
    assert clone is not None and clone["state"] == "draft"
    assert store.published_by_slug("lab", "zh-CN", "gen-101") is None
    with pytest.raises(Exception):
        store.resolve_conflict(conflicts[("mixed_scope", "corp")]["conflictId"], resolution="unbind", actor="ops")
    rerun = ContentStore(conn).migration_report
    assert rerun["conflicts"] == 0
    conn.close()


def test_conflict_worklist_route_is_platform_only(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, sid, csrf)
    _publish_entity(client, sid, csrf, "course-gen-101")
    conn = app.state.content.conn
    entity_id = client.get("/api/admin/content/course-gen-101", cookies={SESSION_COOKIE: sid}).json()["entityId"]
    conn.execute(
        "INSERT INTO content_site_bindings (site_id, entity_id, locale, pinned_revision, published_pointer, approved_override, visible, ordering, slug, edit_version, updated_at, state, media_refs, draft_override) VALUES ('corporate', ?, 'zh-CN', 1, 1, '{}', 1, 0, 'smuggled', 1, '2026-01-01', 'published', '[]', '{}')",
        (entity_id,),
    )
    conn.commit()
    restarted = create_portal_app(settings)
    restarted_client = TestClient(restarted)
    listed = restarted_client.get("/api/admin/content/conflicts", cookies={SESSION_COOKIE: sid})
    assert listed.status_code == 200
    item = next(entry for entry in listed.json()["items"] if entry["siteId"] == "corporate")
    assert item["kind"] == "mixed_scope"
    assert restarted_client.get("/api/public/content/courses/smuggled", headers={"Host": "www.example.test"}).status_code == 404
    editor_app, editor, *_ = bind_session(settings, "editor")
    denied = TestClient(editor_app).get("/api/admin/content/conflicts", cookies={SESSION_COOKIE: editor})
    assert denied.status_code == 403
    resolved = _post(restarted_client, sid, csrf, f"/api/admin/content/conflicts/{item['conflictId']}/resolve", {"resolution": "unbind"})
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["state"] == "resolved"
    assert restarted_client.get("/api/public/content/courses/gen-101", headers=EDU).status_code == 200


# --- R2-01 publish review, races, media, DTO --------------------------------------------------


def test_publish_requires_confirmed_candidate_digest(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", COURSE, "gen-101")
    candidate = client.get(f"/api/admin/sites/education/content/{entity_id}/candidate", cookies={SESSION_COOKIE: sid}).json()
    assert candidate["candidateDigest"].startswith("sha256:")
    assert candidate["snapshot"]["slug"] == "gen-101" and candidate["currentRelease"] is None
    assert any(change["field"] == "binding.slug" for change in candidate["diff"])
    missing = _post(client, sid, csrf, "/api/admin/sites/education/content/publish", {"entityId": entity_id, "expectedVersion": candidate["bindingVersion"], "locale": "zh-CN"})
    assert missing.status_code == 409
    rebound = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": entity_id, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": candidate["bindingVersion"], "override": {"description": "评审后改动"}},
    )
    assert rebound.status_code == 200
    stale = _post(
        client, sid, csrf, "/api/admin/sites/education/content/publish",
        {"entityId": entity_id, "expectedVersion": rebound.json()["edit_version"], "candidateDigest": candidate["candidateDigest"], "locale": "zh-CN"},
    )
    assert stale.status_code == 409
    assert _release_count(app, entity_id) == 0
    fresh = client.get(f"/api/admin/sites/education/content/{entity_id}/candidate", cookies={SESSION_COOKIE: sid}).json()
    assert fresh["candidateDigest"] != candidate["candidateDigest"]
    assert any(change["field"] == "binding.override" for change in fresh["diff"])
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    assert client.get("/api/public/content/courses/gen-101", headers=EDU).json()["payload"]["description"] == "评审后改动"


def test_concurrent_publish_and_withdraw_leave_no_orphan_release(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", COURSE, "gen-101")
    candidate = client.get(f"/api/admin/sites/education/content/{entity_id}/candidate", cookies={SESSION_COOKIE: sid}).json()
    body = {"entityId": entity_id, "expectedVersion": candidate["bindingVersion"], "candidateDigest": candidate["candidateDigest"], "locale": "zh-CN"}

    def publish(_):
        return TestClient(app).post("/api/admin/sites/education/content/publish", cookies={SESSION_COOKIE: sid}, headers={"X-CSRF-Token": csrf}, json=body)

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(item.status_code for item in pool.map(publish, range(2)))
    assert statuses == [200, 409]
    assert _release_count(app, entity_id) == 1
    binding = _binding(client, sid, entity_id)
    fresh = client.get(f"/api/admin/sites/education/content/{entity_id}/candidate", cookies={SESSION_COOKIE: sid}).json()

    def race(kind):
        worker = TestClient(app)
        if kind == "publish":
            return kind, worker.post(
                "/api/admin/sites/education/content/publish", cookies={SESSION_COOKIE: sid}, headers={"X-CSRF-Token": csrf},
                json={"entityId": entity_id, "expectedVersion": fresh["bindingVersion"], "candidateDigest": fresh["candidateDigest"], "locale": "zh-CN"},
            )
        return kind, worker.post(
            "/api/admin/sites/education/content/unpublish", cookies={SESSION_COOKIE: sid}, headers={"X-CSRF-Token": csrf},
            json={"entityId": entity_id, "expectedVersion": binding["edit_version"], "locale": "zh-CN"},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = dict((kind, response.status_code) for kind, response in pool.map(race, ("publish", "withdraw")))
    assert sorted(results.values()) == [200, 409]
    pointer = app.state.content.get_pointer("education", entity_id, "zh-CN")
    if results["publish"] == 200:
        assert _release_count(app, entity_id) == 2 and pointer["current_release_id"]
    else:
        assert _release_count(app, entity_id) == 1 and pointer["current_release_id"] is None
    stale_withdraw = _post(client, sid, csrf, "/api/admin/sites/education/content/unpublish", {"entityId": entity_id, "expectedVersion": 0, "locale": "zh-CN"})
    assert stale_withdraw.status_code in {404, 409}


def test_media_refs_must_be_site_owned_approved_and_licensed(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", COURSE, "gen-101")
    conn = app.state.content.conn
    for site_id, asset_id in (("education", "img-pending"), ("corporate", "img-other")):
        conn.execute(
            "INSERT INTO media_assets (site_id, asset_id, tenant_id, filename, mime, size, sha256, width, height, alt, source, license, approval_state, created_at, storage_path) VALUES (?, ?, 't', 'a.png', 'image/png', 1, 'x', 1, 1, 'alt', 'upload', '', 'pending', '2026-01-01', 'x')",
            (site_id, asset_id),
        )
    conn.commit()
    binding = _binding(client, sid, entity_id)
    foreign = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": entity_id, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": binding["edit_version"], "mediaRefs": ["img-other"]})
    assert foreign.status_code == 422
    pending = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": entity_id, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": binding["edit_version"], "mediaRefs": ["img-pending"]})
    assert pending.status_code == 200, pending.text
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 409
    conn.execute("UPDATE media_assets SET approval_state = 'approved' WHERE asset_id = 'img-pending'")
    conn.commit()
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 409
    conn.execute("UPDATE media_assets SET license = 'owned-by-site' WHERE asset_id = 'img-pending'")
    conn.commit()
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200


def test_override_clears_and_slug_cannot_be_hijacked(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    first = _create_approved(client, sid, csrf, "education", "course", COURSE, "gen-101")
    binding = _binding(client, sid, first)
    _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": first, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": binding["edit_version"], "override": {"description": "站点覆盖"}})
    assert publish_reviewed(client, sid, csrf, "education", first).status_code == 200
    assert client.get("/api/public/content/courses/gen-101", headers=EDU).json()["payload"]["description"] == "站点覆盖"
    binding = _binding(client, sid, first)
    _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": first, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": binding["edit_version"], "override": None})
    assert publish_reviewed(client, sid, csrf, "education", first).status_code == 200
    assert client.get("/api/public/content/courses/gen-101", headers=EDU).json()["payload"]["description"] == COURSE["description"]
    second = _create_approved(client, sid, csrf, "education", "course", {**COURSE, "id": "GEN-102", "slug": "gen-102", "title": "第二门"}, "gen-102")
    second_binding = _binding(client, sid, second)
    duplicate = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": second, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": second_binding["edit_version"]})
    assert duplicate.status_code == 409
    binding = _binding(client, sid, first)
    _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": first, "pinnedRevision": 1, "slug": "gen-101-renamed", "locale": "zh-CN", "expectedVersion": binding["edit_version"]})
    hijack = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": second, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": second_binding["edit_version"]})
    assert hijack.status_code == 200
    assert publish_reviewed(client, sid, csrf, "education", second).status_code == 409
    assert client.get("/api/public/content/courses/gen-101", headers=EDU).json()["entityId"] == first


FACULTY = {
    "slug": "mentor-r2",
    "publicDisplayName": "授权教师",
    "kind": "human",
    "approvedBio": "源端批准简介",
    "consentGrant": "grant-r2",
    "expiry": "2099-01-01T00:00:00Z",
    "verificationRef": "ver-r2",
    "scope": ["education"],
    "providerRef": "aicourse",
    "subjectRef": "teacher-r2",
    "grantVersion": "3",
    "verifiedCredentialClaims": ["高级讲师"],
}


def _grant(**changes):
    base = dict(
        provider_ref="aicourse",
        subject_ref="teacher-r2",
        purpose="public_faculty",
        version="3",
        tenant_id="demo-tenant-b",
        organization_id="org-b",
        site_ids=("education",),
        expires_at="2099-01-01T00:00:00Z",
        revoked=False,
        display_name="授权教师",
        claims=("高级讲师",),
        avatar_allowed=False,
        kind="human",
    )
    base.update(changes)
    return FacultyGrant(**base)


def test_faculty_profile_must_match_source_grant_fields(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    memory = MemoryFacultySource()
    app.state.content.faculty_source = memory
    memory.put("grant-r2", _grant(display_name="另一个名字"))
    entity_id = _create_approved(client, sid, csrf, "education", "faculty_profile", FACULTY, "mentor-r2")
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 409
    memory.put("grant-r2", _grant(claims=()))
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 409
    memory.put("grant-r2", _grant(subject_ref="someone-else"))
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 409
    memory.put("grant-r2", _grant())
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    public = client.get("/api/public/content/faculty/mentor-r2", headers=EDU)
    assert public.status_code == 200
    blob = json.dumps(public.json(), ensure_ascii=False)
    for banned in ("consentGrant", "subjectRef", "providerRef", "grantVersion", "verificationRef", "scope", "expiry", "teacher-r2"):
        assert banned not in blob
    etag = public.headers.get("etag", "")
    memory.put("grant-r2", _grant(version="4"))
    assert client.get("/api/public/content/faculty/mentor-r2", headers=EDU).status_code == 404
    assert client.get("/api/public/content/faculty/mentor-r2", headers={**EDU, "If-None-Match": etag or "*"}).status_code == 404
    head = client.head("/api/public/content/faculty/mentor-r2", headers=EDU)
    assert head.status_code == 404 and "授权教师" not in head.text
    page = client.get("/api/public/pages", params={"route": "/faculty/mentor-r2"}, headers=EDU)
    assert "授权教师" not in page.text
    memory.put("grant-r2", _grant())
    renamed = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    tamper = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/revisions", {"expectedEditVersion": renamed["editVersion"], "payload": {**FACULTY, "subjectRef": "forged"}})
    assert tamper.status_code == 422


def test_ai_faculty_versions_must_match_grant(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    memory = MemoryFacultySource()
    app.state.content.faculty_source = memory
    ai_payload = {**FACULTY, "slug": "ai-r2", "kind": "ai", "aiLabeled": True, "publicDisplayName": "AI 助教", "verifiedCredentialClaims": [], "aiTeacherRef": "dt-tutor-1", "courseRevision": "c7", "knowledgeRevision": "k3"}
    memory.put("grant-r2", _grant(kind="ai", display_name="AI 助教", ai_teacher_ref="dt-tutor-1", course_revision="c7", knowledge_revision="k2"))
    entity_id = _create_approved(client, sid, csrf, "education", "faculty_profile", ai_payload, "ai-r2")
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 409
    memory.put("grant-r2", _grant(kind="ai", display_name="AI 助教", ai_teacher_ref="dt-tutor-1", course_revision="c7", knowledge_revision="k3"))
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    assert client.get("/api/public/content/faculty/ai-r2", headers=EDU).json()["payload"]["aiLabeled"] is True


def test_public_dto_is_per_type_allowlist(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, sid, csrf)
    _publish_entity(client, sid, csrf, "product-ai-course")
    _publish_entity(client, sid, csrf, "course-gen-101")
    product = client.get("/api/public/content/products/ai-course", headers=EDU).json()
    course = client.get("/api/public/content/courses/gen-101", headers=EDU).json()
    page = client.get("/api/public/pages", params={"route": "/products/ai-course"}, headers=EDU).text
    for blob in (json.dumps(product, ensure_ascii=False), json.dumps(course, ensure_ascii=False), page):
        for banned in ("registryRef", "proofRef", "capabilityClaimsState", "sourceCourseId", "sourceRevision", "tenantId", "organizationId", "teacherRefs"):
            assert banned not in blob, banned
    assert set(product["payload"]["features"][0]) == {"text", "claimState"}
    assert set(course["payload"]["modules"][0]) <= {"id", "title", "hours", "summary", "objectives", "practice"}


def test_offer_scope_and_expiry_gate_availability(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    offers = MemoryOfferSource()
    app.state.content.offer_source = offers
    entity_id = _create_approved(client, sid, csrf, "education", "course", {**COURSE, "sourceCourseId": "aic-1", "sourceRevision": "r5"}, "gen-101")
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200

    def availability():
        return client.get("/api/public/content/courses/gen-101", headers=EDU).json()["availability"]

    offers.put(CourseOffer("aic-1", "r5", True, True, tenant_id="other", organization_id="org-b", site_ids=("education",), valid_until="2099-01-01T00:00:00Z"))
    assert availability() == "planned"
    offers.put(CourseOffer("aic-1", "r5", True, True, tenant_id="demo-tenant-b", organization_id="org-b", site_ids=("education",), valid_until="2020-01-01T00:00:00Z"))
    assert availability() == "unavailable"
    offers.put(CourseOffer("aic-1", "r6", True, True, tenant_id="demo-tenant-b", organization_id="org-b", site_ids=("education",), valid_until="2099-01-01T00:00:00Z"))
    assert availability() == "unavailable"
    offers.put(CourseOffer("aic-1", "r5", True, True, tenant_id="demo-tenant-b", organization_id="org-b", site_ids=("education",), valid_until="2099-01-01T00:00:00Z"))
    assert availability() == "available"
    assert client.get("/api/public/content/courses/gen-101", headers=EDU).json()["enrollOpen"] is False
    offers.unavailable = True
    assert availability() == "planned"
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    assert "modules" in detail["sourceLocked"]
    locked = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/revisions", {"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], "modules": [{"id": "m9", "title": "改大纲", "hours": 2, "summary": "x"}]}})
    assert locked.status_code == 422
    marketing = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/revisions", {"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], "description": "宣传文案可改"}})
    assert marketing.status_code == 200, marketing.text


# --- R2-02/03 studio --------------------------------------------------------------------------


def test_studio_list_options_cursor_and_scope(settings):
    _app, sid, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, sid, csrf)
    first = client.get("/api/admin/content/options", params={"siteId": "education", "type": "course", "limit": 5}, cookies={SESSION_COOKIE: sid})
    assert first.status_code == 200
    body = first.json()
    assert len(body["items"]) == 5 and body["nextCursor"]
    assert {"entityId", "code", "title", "publishedOnSite", "readOnlySource"} <= set(body["items"][0])
    second = client.get("/api/admin/content/options", params={"siteId": "education", "type": "course", "limit": 5, "cursor": body["nextCursor"]}, cookies={SESSION_COOKIE: sid}).json()
    assert not {item["entityId"] for item in body["items"]} & {item["entityId"] for item in second["items"]}
    paged = client.get("/api/admin/content", params={"type": "course", "limit": 10, "locale": "zh-CN"}, cookies={SESSION_COOKIE: sid}).json()
    assert len(paged["items"]) == 10 and paged["nextCursor"]
    assert client.get("/api/admin/content", params={"cursor": "%%%"}, cookies={SESSION_COOKIE: sid}).status_code == 400
    editor_app, editor, *_ = bind_session(settings, "editor")
    foreign = TestClient(editor_app).get("/api/admin/content/options", params={"siteId": "education", "type": "course"}, cookies={SESSION_COOKIE: editor})
    assert foreign.status_code in {403, 404}


def test_course_studio_schema_stable_modules_and_hours(settings):
    _app, sid, client, csrf = _admin(settings, "platformadmin")
    payload = {**COURSE, "hours": None, "modules": [
        {"id": "a1b2", "title": "一", "hours": 1.5, "summary": "s", "objectives": ["理解"], "practice": "练习"},
        {"id": "c3d4", "title": "二", "hours": 2, "summary": "s"},
    ], "level": "入门", "stage": "本科"}
    created = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "course", "payload": payload})
    assert created.status_code == 200, created.text
    assert created.json()["payload"]["hours"] == 3.5
    duplicate = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "course", "payload": {**payload, "slug": "dup-mod", "id": "DUP", "modules": [payload["modules"][0], payload["modules"][0]]}})
    assert duplicate.status_code == 422
    program = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "program", "payload": {
        "id": "PR-R2", "slug": "pr-r2", "title": "方案", "audience": "a", "hours": 3.5, "courseRefs": ["GEN-101"], "prerequisites": "无", "outcome": "o",
        "stages": [{"id": "s1", "title": "阶段一", "goal": "g", "courseRefs": ["GEN-999"]}],
    }})
    assert program.status_code == 422


def test_typed_preview_is_private_scoped_and_inert(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", COURSE, "gen-101")
    binding = _binding(client, sid, entity_id)
    created = _post(client, sid, csrf, f"/api/admin/sites/education/content/{entity_id}/preview", {"locale": "zh-CN", "revision": 1, "bindingVersion": binding["edit_version"]})
    assert created.status_code == 200, created.text
    assert created.headers["cache-control"] == "private, no-store"
    handle = created.json()["handle"]
    preview = client.get(f"/api/admin/content-preview/{handle}", cookies={SESSION_COOKIE: sid})
    assert preview.status_code == 200
    assert preview.headers["x-robots-tag"] == "noindex, nofollow"
    body = preview.json()
    assert body["draft"] is True and body["page"]["typed"]["draft"] is True
    assert all(action.get("disabled") for block in body["page"]["blocks"] for action in block.get("actions") or [])
    assert client.get("/api/public/content/courses/gen-101", headers=EDU).status_code == 404
    anonymous = TestClient(app).get(f"/api/admin/content-preview/{handle}")
    assert anonymous.status_code in {401, 403}
    other_app, other, *_ = bind_session(settings, "tenantadmin")
    assert TestClient(other_app).get(f"/api/admin/content-preview/{handle}", cookies={SESSION_COOKIE: other}).status_code == 404
    assert client.get(f"/api/admin/content-preview/{handle[:-2]}xx", cookies={SESSION_COOKIE: sid}).status_code == 404
    _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": entity_id, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": binding["edit_version"], "override": {"description": "新草稿"}})
    assert client.get(f"/api/admin/content-preview/{handle}", cookies={SESSION_COOKIE: sid}).status_code == 409
    stale = _post(client, sid, csrf, f"/api/admin/sites/education/content/{entity_id}/preview", {"locale": "zh-CN", "revision": 1, "bindingVersion": binding["edit_version"]})
    assert stale.status_code == 409


# --- R2-05/06 source adapters (fixture only; real sources are BLOCKED) ------------------------


class _Response:
    def __init__(self, status: int, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


GRANT_JSON = {
    "providerRef": "aicourse", "subjectRef": "t1", "purpose": "public_faculty", "version": "2", "tenantId": "t", "organizationId": "o",
    "siteIds": ["education"], "expiresAt": "2099-01-01T00:00:00Z", "revoked": False, "displayName": "教师", "claims": [], "kind": "human",
}


def test_http_faculty_and_offer_sources_fail_closed(monkeypatch):
    with pytest.raises(SourceUnavailable):
        HttpFacultySource(base="http://aicourse.example.com", service_token="s").resolve("g1")
    with pytest.raises(SourceUnavailable):
        HttpFacultySource(base="https://aicourse.example.com", service_token="").resolve("g1")
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(httpx, "get", fake_get)
    source = HttpFacultySource(base="https://aicourse.example.com", service_token="svc")
    responses = [_Response(200, GRANT_JSON)]
    grant = source.resolve("g/1")
    assert grant.subject_ref == "t1" and grant.revoked is False
    url, kwargs = calls[-1]
    assert url.endswith("/faculty-grants/g%2F1") and kwargs["follow_redirects"] is False and kwargs["timeout"] == 3.0
    assert kwargs["headers"]["Authorization"] == "Bearer svc" and "Cookie" not in kwargs["headers"]
    for bad, error in (
        (_Response(403, {}), SourceDenied),
        (_Response(503, {}), SourceUnavailable),
        (_Response(200, ValueError("bad json")), SourceUnavailable),
        (_Response(200, {**GRANT_JSON, "siteIds": "education"}), SourceUnavailable),
        (_Response(200, {k: v for k, v in GRANT_JSON.items() if k != "revoked"}), None),
    ):
        responses = [bad]
        if error is None:
            assert source.resolve("g1").revoked is True
        else:
            with pytest.raises(error):
                source.resolve("g1")

    def timeout(url, **kwargs):
        raise httpx.ConnectTimeout("slow")

    monkeypatch.setattr(httpx, "get", timeout)
    with pytest.raises(SourceUnavailable):
        source.resolve("g1")
    monkeypatch.setattr(httpx, "get", fake_get)
    offer_source = HttpOfferSource(base="https://aicourse.example.com", service_token="svc")
    responses = [_Response(200, {"sourceCourseId": "other", "sourceRevision": "r", "tenantId": "t", "organizationId": "o", "siteIds": [], "validUntil": "2099-01-01T00:00:00Z"})]
    with pytest.raises(SourceUnavailable):
        offer_source.resolve_offer("aic-1")


def test_http_showcase_eligible_pages_and_regates(monkeypatch):
    digest = "sha256:" + "a" * 64
    base = {
        "owner_product": "ai-course", "revision_id": "r1", "digest": digest, "grant_ref": "g", "grant_purpose": "public_showcase",
        "grant_state": "granted", "grant_version": 1, "tenant_ref": "tenant-a", "title": "作品", "summary": "s", "creators": [],
        "contributor_subject_ids": ["sub-1"], "review_kind": "teacher_review", "adult": True, "minor": False, "age_verified": True,
        "team_consents_complete": True,
    }
    pages = [
        _Response(200, {"items": [{**base, "work_id": "w1"}, {**base, "work_id": "w2", "minor": True}], "next_cursor": "c2"}),
        _Response(200, {"items": [{**base, "work_id": "w3", "tenant_ref": "tenant-b"}, {**base, "work_id": "w4"}], "next_cursor": None}),
    ]
    seen = []

    def fake_get(url, **kwargs):
        seen.append(kwargs["params"])
        return pages.pop(0)

    monkeypatch.setattr(httpx, "get", fake_get)
    source = HttpShowcaseSource(course_base="https://aicourse.example.com", career_base="", service_token="svc")
    items = source.list_eligible(subject_id="sub-1", tenant_id="tenant-a", organization_id="org-a", issuer="https://auth.example.com")
    assert [item.work_id for item in items] == ["w1", "w4"]
    assert seen[0]["sub"] == "sub-1" and seen[0]["issuer"] == "https://auth.example.com" and seen[1]["cursor"] == "c2"
    pages[:] = [_Response(200, {"items": "nope"})]
    with pytest.raises(Exception):
        source.list_eligible(subject_id="sub-1", tenant_id="tenant-a", organization_id="org-a")
