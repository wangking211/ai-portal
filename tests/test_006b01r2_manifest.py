from __future__ import annotations

import json

import pytest

from ai_portal.content_authz import MemoryFacultySource
from ai_portal.content_registry import register_fixture_article
from ai_portal.portal_app import SESSION_COOKIE
from tests.helpers import publish_reviewed
from tests.test_005 import EDU, _admin
from tests.test_005r1 import COURSE
from tests.test_005r2 import FACULTY, _binding, _create_approved, _grant, _post

ARTICLE = {
    "title": "R2 依赖清单测试文章",
    "summary": "验证 pinned 依赖清单与 stale candidate。",
    "seo": {"title": "R2 文章", "description": "隔离测试内容。"},
    "blocks": [
        {"id": "hero1", "kind": "hero", "data": {"headline": "内容依赖", "summary": "测试 pinned 引用。"}},
        {"id": "ref1", "kind": "content_ref", "data": {"entityId": "placeholder", "expectedKind": "course", "locale": "zh-CN"}},
    ],
}


@pytest.fixture()
def article_kind():
    register_fixture_article(True)
    try:
        yield
    finally:
        register_fixture_article(False)


def _course(pid: str, slug: str, title: str, description: str = "初版描述") -> dict:
    return {**COURSE, "id": pid, "slug": slug, "title": title, "description": description}


def _article(ref_id: str, *, slug: str = "r2-manifest-article", title: str = "R2 依赖清单测试文章") -> dict:
    payload = json.loads(json.dumps(ARTICLE, ensure_ascii=False))
    payload["title"] = title
    payload["blocks"][1]["data"]["entityId"] = ref_id
    return payload


def _approve_revise(client, sid, csrf, entity_id, payload):
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    revised = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/revisions", {"expectedEditVersion": detail["editVersion"], "payload": payload})
    assert revised.status_code == 200, revised.text
    sub = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/submit", {"expectedEditVersion": revised.json()["editVersion"]})
    app = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/approve", {"expectedEditVersion": sub.json()["editVersion"]})
    assert sub.status_code == app.status_code == 200
    return revised.json()["revision"]


def test_006b01r2_m01_resolved_manifest_candidate_stale_and_release_store(settings, article_kind):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    course_id = _create_approved(client, sid, csrf, "education", "course", _course("R2-C1", "r2-c1", "依赖课程一"), "r2-c1")
    assert publish_reviewed(client, sid, csrf, "education", course_id).status_code == 200

    created = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "article", "payload": _article(course_id)})
    assert created.status_code == 200, created.text
    article_id = created.json()["entityId"]
    sub = _post(client, sid, csrf, f"/api/admin/content/{article_id}/submit", {"expectedEditVersion": created.json()["editVersion"]})
    appr = _post(client, sid, csrf, f"/api/admin/content/{article_id}/approve", {"expectedEditVersion": sub.json()["editVersion"]})
    assert appr.status_code == 200
    bind = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": article_id, "locale": "zh-CN", "pinnedRevision": 1, "slug": "r2-manifest-article"})
    assert bind.status_code == 200

    candidate = client.get(f"/api/admin/sites/education/content/{article_id}/candidate", params={"locale": "zh-CN"}, cookies={SESSION_COOKIE: sid}).json()
    manifest = candidate["dependencyManifest"]
    pinned = manifest["pinned"][0]
    assert manifest["schemaVersion"] == 2 and manifest["siteId"] == "education" and manifest["locale"] == "zh-CN"
    assert pinned["resolved"] is True and pinned["entityId"] == course_id and pinned["kind"] == "course"
    assert pinned["releaseId"] and pinned["revision"] == 1 and pinned["schemaVersion"] == "portal.content/v1"
    assert pinned["pointerGeneration"] == 1 and pinned["revisionDigest"].startswith("sha256:") and pinned["onUnavailable"] == "omit"
    assert manifest["digest"].startswith("sha256:")
    old_digest = candidate["candidateDigest"]

    # Target republished between review and publish -> candidate recomputed inside publish transaction differs (409).
    course_detail = client.get(f"/api/admin/content/{course_id}", cookies={SESSION_COOKIE: sid}).json()
    revised_course = _post(
        client, sid, csrf, f"/api/admin/content/{course_id}/revisions",
        {"expectedEditVersion": course_detail["editVersion"], "payload": _course("R2-C1", "r2-c1", "依赖课程一", "第二版描述")},
    )
    assert revised_course.status_code == 200
    csub = _post(client, sid, csrf, f"/api/admin/content/{course_id}/submit", {"expectedEditVersion": revised_course.json()["editVersion"]})
    capp = _post(client, sid, csrf, f"/api/admin/content/{course_id}/approve", {"expectedEditVersion": csub.json()["editVersion"]})
    assert capp.status_code == 200
    cbinding = _binding(client, sid, course_id)
    assert _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": course_id, "locale": "zh-CN", "pinnedRevision": 2, "slug": "r2-c1", "expectedVersion": cbinding["edit_version"]}).status_code == 200
    assert publish_reviewed(client, sid, csrf, "education", course_id).status_code == 200
    # Target pointer/release changed after review -> stale candidate digest is rejected 409.
    stale = _post(client, sid, csrf, "/api/admin/sites/education/content/publish", {"entityId": article_id, "expectedVersion": candidate["bindingVersion"], "candidateDigest": old_digest, "locale": "zh-CN"})
    assert stale.status_code == 409
    fresh = client.get(f"/api/admin/sites/education/content/{article_id}/candidate", params={"locale": "zh-CN"}, cookies={SESSION_COOKIE: sid}).json()
    assert fresh["dependencyManifest"]["digest"] != manifest["digest"]
    assert fresh["candidateDigest"] != old_digest
    assert fresh["dependencyManifest"]["pinned"][0]["revision"] == 2
    published = _post(client, sid, csrf, "/api/admin/sites/education/content/publish", {"entityId": article_id, "expectedVersion": fresh["bindingVersion"], "candidateDigest": fresh["candidateDigest"], "locale": "zh-CN"})
    assert published.status_code == 200, published.text
    release_id = published.json()["currentReleaseId"]
    stored = app.state.content.release_dependency_manifest(release_id)
    assert stored["state"] == "VALID" and stored["manifest"] == fresh["dependencyManifest"]
    public = client.get("/api/public/content/articles/r2-manifest-article", headers=EDU)
    assert public.status_code == 200
    ref_block = next(block for block in public.json()["payload"]["blocks"] if block["kind"] == "content_ref")
    assert ref_block["data"]["resolved"]["entityId"] == course_id


def test_006b01r2_m01_pinned_no_silent_substitution_and_rollback_revalidation(settings, article_kind):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    course_id = _create_approved(client, sid, csrf, "education", "course", _course("R2-C2", "r2-c2", "Pinned 课程 v1", "v1"), "r2-c2")
    assert publish_reviewed(client, sid, csrf, "education", course_id).status_code == 200
    article_id = _create_approved(client, sid, csrf, "education", "article", _article(course_id, slug="r2-pinned"), "r2-pinned")
    assert publish_reviewed(client, sid, csrf, "education", article_id).status_code == 200
    pub1 = client.get("/api/public/content/articles/r2-pinned", headers=EDU)
    assert pub1.status_code == 200
    assert "Pinned 课程 v1" in pub1.text
    release1 = pub1.json()["releaseId"]
    assert app.state.content.release_dependency_manifest(release1)["manifest"]["pinned"][0]["revision"] == 1

    # Replace target course with revision 2: pinned public article must NOT silently show latest course v2.
    detail = client.get(f"/api/admin/content/{course_id}", cookies={SESSION_COOKIE: sid}).json()
    revised = _post(client, sid, csrf, f"/api/admin/content/{course_id}/revisions", {"expectedEditVersion": detail["editVersion"], "payload": _course("R2-C2", "r2-c2", "Pinned 课程 v2", "v2")})
    assert revised.status_code == 200
    sub = _post(client, sid, csrf, f"/api/admin/content/{course_id}/submit", {"expectedEditVersion": revised.json()["editVersion"]})
    appr = _post(client, sid, csrf, f"/api/admin/content/{course_id}/approve", {"expectedEditVersion": sub.json()["editVersion"]})
    assert appr.status_code == 200
    b = _binding(client, sid, course_id)
    assert _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": course_id, "locale": "zh-CN", "pinnedRevision": 2, "slug": "r2-c2", "expectedVersion": b["edit_version"]}).status_code == 200
    assert publish_reviewed(client, sid, csrf, "education", course_id).status_code == 200
    pub_after = client.get("/api/public/content/articles/r2-pinned", headers=EDU)
    assert pub_after.status_code == 200
    assert all(block["kind"] != "content_ref" for block in pub_after.json()["payload"]["blocks"])
    assert "Pinned 课程 v2" not in pub_after.text and "Pinned 课程 v1" not in pub_after.text

    # Article revision 2 pins course release 2; publish it, then rolling back to release 1 (pins old course release 1) must be rejected.
    _approve_revise(client, sid, csrf, article_id, _article(course_id, slug="r2-pinned", title="R2 pinned v2"))
    b2 = _binding(client, sid, article_id)
    assert _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": article_id, "locale": "zh-CN", "pinnedRevision": 2, "slug": "r2-pinned", "expectedVersion": b2["edit_version"]}).status_code == 200
    cand = client.get(f"/api/admin/sites/education/content/{article_id}/candidate", params={"locale": "zh-CN"}, cookies={SESSION_COOKIE: sid}).json()
    pub2 = _post(client, sid, csrf, "/api/admin/sites/education/content/publish", {"entityId": article_id, "expectedVersion": cand["bindingVersion"], "candidateDigest": cand["candidateDigest"], "locale": "zh-CN"})
    assert pub2.status_code == 200, pub2.text
    assert "Pinned 课程 v2" in client.get("/api/public/content/articles/r2-pinned", headers=EDU).text
    rb = _binding(client, sid, article_id)
    blocked = _post(client, sid, csrf, "/api/admin/sites/education/content/rollback", {"entityId": article_id, "locale": "zh-CN", "revision": 1, "expectedVersion": rb["edit_version"]})
    assert blocked.status_code == 409, blocked.text
    # Withdrawing the pinned target hides its block immediately; rollback revalidation still fails closed.
    cd = client.get(f"/api/admin/content/{course_id}", cookies={SESSION_COOKIE: sid}).json()
    revoked = _post(client, sid, csrf, f"/api/admin/content/{course_id}/withdraw", {"expectedEditVersion": cd["editVersion"], "confirmImpact": True})
    assert revoked.status_code == 200, revoked.text
    after_withdraw = client.get("/api/public/content/articles/r2-pinned", headers=EDU)
    assert after_withdraw.status_code == 200 and all(block["kind"] != "content_ref" for block in after_withdraw.json()["payload"]["blocks"])
    assert "Pinned 课程" not in after_withdraw.text

def test_006b01r2_m01_revoked_or_expired_faculty_grant_hidden_even_on_rollback(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    memory = MemoryFacultySource()
    app.state.content.faculty_source = memory
    memory.put("grant-r2", _grant())
    entity_id = _create_approved(client, sid, csrf, "education", "faculty_profile", FACULTY, "mentor-r2")
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    assert "授权教师" in client.get("/api/public/content/faculty/mentor-r2", headers=EDU).text
    assert client.get("/api/public/content/faculty/mentor-r2", headers=EDU).status_code == 200

    # Revision 2 approved and published while the grant is still valid.
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    revised = _post(
        client, sid, csrf, f"/api/admin/content/{entity_id}/revisions",
        {"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], "approvedBio": "第二版源端批准简介"}},
    )
    assert revised.status_code == 200, revised.text
    sub = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/submit", {"expectedEditVersion": revised.json()["editVersion"]})
    appr = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/approve", {"expectedEditVersion": sub.json()["editVersion"]})
    assert sub.status_code == appr.status_code == 200
    binding = _binding(client, sid, entity_id)
    bound = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": entity_id, "locale": "zh-CN", "pinnedRevision": 2, "slug": "mentor-r2", "expectedVersion": binding["edit_version"]},
    )
    assert bound.status_code == 200, bound.text
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    assert "第二版源端批准简介" in client.get("/api/public/content/faculty/mentor-r2", headers=EDU).text

    # Revoked grant: public read hidden immediately and rollback to revision 1 is rejected (no resurrection).
    memory.put("grant-r2", _grant(version="4"))
    assert client.get("/api/public/content/faculty/mentor-r2", headers=EDU).status_code == 404
    assert all(item["entityId"] != entity_id for item in client.get("/api/public/content/faculty", headers=EDU).json()["items"])
    current = _binding(client, sid, entity_id)
    blocked = _post(
        client, sid, csrf, "/api/admin/sites/education/content/rollback",
        {"entityId": entity_id, "locale": "zh-CN", "revision": 1, "expectedVersion": current["edit_version"]},
    )
    assert blocked.status_code == 409, blocked.text

    # Expired grant: still hidden and rollback still rejected.
    memory.put("grant-r2", _grant(expires_at="2000-01-01T00:00:00Z"))
    assert client.get("/api/public/content/faculty/mentor-r2", headers=EDU).status_code == 404
    current = _binding(client, sid, entity_id)
    blocked = _post(
        client, sid, csrf, "/api/admin/sites/education/content/rollback",
        {"entityId": entity_id, "locale": "zh-CN", "revision": 1, "expectedVersion": current["edit_version"]},
    )
    assert blocked.status_code == 409, blocked.text

    # Valid grant restored: rollback is allowed again and revision 1 is served.
    memory.put("grant-r2", _grant())
    assert client.get("/api/public/content/faculty/mentor-r2", headers=EDU).status_code == 200
    current = _binding(client, sid, entity_id)
    rolled = _post(
        client, sid, csrf, "/api/admin/sites/education/content/rollback",
        {"entityId": entity_id, "locale": "zh-CN", "revision": 1, "expectedVersion": current["edit_version"]},
    )
    assert rolled.status_code == 200, rolled.text
    public = client.get("/api/public/content/faculty/mentor-r2", headers=EDU)
    assert public.status_code == 200 and "第二版源端批准简介" not in public.text
