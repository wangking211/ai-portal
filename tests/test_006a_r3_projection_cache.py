from __future__ import annotations

from ai_portal.portal_app import SESSION_COOKIE
from tests.test_005 import EDU, _admin
from tests.test_005r1 import COURSE
from tests.test_005r2 import _binding, _create_approved, _post
from tests.helpers import publish_reviewed


def _publish(client, sid, csrf, entity_id, slug, revision_label="r1"):
    if revision_label == "r1":
        binding = _binding(client, sid, entity_id)
        bound = _post(
            client, sid, csrf, "/api/admin/sites/education/content/bind",
            {"entityId": entity_id, "pinnedRevision": 1, "slug": slug, "locale": "zh-CN", "expectedVersion": binding["edit_version"]},
        )
        assert bound.status_code == 200, bound.text
    published = publish_reviewed(client, sid, csrf, "education", entity_id)
    assert published.status_code == 200, published.text
    return published.json()


def test_006a_r3_projection_version_cache_and_etag_invalidation(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    content_store = app.state.content
    payload = {**COURSE, "id": "GEN-R3-CACHE", "slug": "r3-cache-course", "title": "缓存测试课程 r1"}
    entity_id = _create_approved(client, sid, csrf, "education", "course", payload, "r3-cache-course")
    _publish(client, sid, csrf, entity_id, "r3-cache-course")

    version1 = content_store.projection_version("education", "zh-CN")
    assert version1 and version1 != "legacy"
    first = content_store.published_bindings("education", "zh-CN", entity_type="course")
    second = content_store.published_bindings("education", "zh-CN", entity_type="course")
    assert first == second
    # Final public projection is rebuilt per read (no shared mutable payload across callers).
    assert first is not second and first[0] is not second[0]
    first[0]["payload"]["title"] = "调用方篡改"
    assert content_store.published_bindings("education", "zh-CN", entity_type="course")[0]["payload"]["title"] == "缓存测试课程 r1"
    assert second[0]["payload"]["title"] == "缓存测试课程 r1"
    page1 = client.get("/api/public/pages", params={"route": "/courses/r3-cache-course"}, headers=EDU)
    assert page1.status_code == 200
    etag1 = page1.headers["etag"]

    # Publishing a new revision changes projection_version, ETag and cached projection payload.
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    revised = _post(
        client, sid, csrf, f"/api/admin/content/{entity_id}/revisions",
        {"expectedEditVersion": detail["editVersion"], "payload": {**payload, "title": "缓存测试课程 r2"}},
    )
    assert revised.status_code == 200, revised.text
    submitted = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/submit", {"expectedEditVersion": revised.json()["editVersion"]})
    assert submitted.status_code == 200, submitted.text
    approved = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/approve", {"expectedEditVersion": submitted.json()["editVersion"]})
    assert approved.status_code == 200, approved.text
    binding2 = _binding(client, sid, entity_id)
    bound2 = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": entity_id, "pinnedRevision": 2, "slug": "r3-cache-course", "locale": "zh-CN", "expectedVersion": binding2["edit_version"]},
    )
    assert bound2.status_code == 200, bound2.text
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    version2 = content_store.projection_version("education", "zh-CN")
    assert version2 != version1
    third = content_store.published_bindings("education", "zh-CN", entity_type="course")
    assert third[0] is not first[0] and third[0]["revision"] == 2 and third[0]["payload"]["title"] == "缓存测试课程 r2"
    page2 = client.get("/api/public/pages", params={"route": "/courses/r3-cache-course"}, headers=EDU)
    assert page2.status_code == 200 and page2.headers["etag"] != etag1

    # Rollback to revision 1 changes version/ETag again and reflects revision 1 content.
    current = _binding(client, sid, entity_id)
    rolled = _post(
        client, sid, csrf, "/api/admin/sites/education/content/rollback",
        {"entityId": entity_id, "locale": "zh-CN", "revision": 1, "expectedVersion": current["edit_version"]},
    )
    assert rolled.status_code == 200, rolled.text
    version3 = content_store.projection_version("education", "zh-CN")
    assert version3 not in {version1, version2}
    fourth = content_store.published_bindings("education", "zh-CN", entity_type="course")
    assert fourth[0]["payload"]["title"] == "缓存测试课程 r1" and fourth[0]["revision"] == 1

    # Archiving removes it from cached public projection (cache cleared on write transaction).
    detail_now = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    archived = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/archive", {"expectedEditVersion": detail_now["editVersion"]})
    assert archived.status_code == 200, archived.text
    assert all(item["entityId"] != entity_id for item in content_store.published_bindings("education", "zh-CN", entity_type="course"))
    assert client.get("/api/public/content/courses/r3-cache-course", headers=EDU).status_code == 404
