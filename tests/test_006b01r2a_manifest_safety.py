from __future__ import annotations

import json

import pytest

from ai_portal.content_manifest import manifest_digest, validate_release_manifest
from ai_portal.content_registry import register_fixture_article, register_fixture_shadow_content
from ai_portal.portal_app import SESSION_COOKIE
from tests.helpers import publish_reviewed
from tests.test_005 import EDU, _admin
from tests.test_005r1 import COURSE
from tests.test_005r2 import _binding, _create_approved, _post


ARTICLE = {
    "title": "R2A 依赖安全文章",
    "summary": "验证 v1/v2 manifest、fail-closed 与回滚拒绝。",
    "seo": {"title": "R2A 安全", "description": "隔离测试内容。"},
    "blocks": [
        {"id": "hero1", "kind": "hero", "data": {"headline": "安全校验", "summary": "测试 manifest 严格校验。"}},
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


def _course(pid: str, slug: str, title: str) -> dict:
    return {**COURSE, "id": pid, "slug": slug, "title": title, "description": "依赖课程描述"}


def _article(ref_id: str, *, slug: str, title: str = "R2A 依赖安全文章") -> dict:
    payload = json.loads(json.dumps(ARTICLE, ensure_ascii=False))
    payload["slug"] = slug
    payload["title"] = title
    payload["blocks"][1]["data"]["entityId"] = ref_id
    payload["blocks"][1]["data"]["expectedKind"] = "course"
    return payload


def _publish_article(client, sid, csrf, article_id: str) -> dict:
    response = publish_reviewed(client, sid, csrf, "education", article_id)
    assert response.status_code == 200, response.text
    return response.json()


def _revise_and_publish_article(client, sid, csrf, article_id: str, slug: str, payload: dict) -> dict:
    detail = client.get(f"/api/admin/content/{article_id}", cookies={SESSION_COOKIE: sid}).json()
    revised = _post(client, sid, csrf, f"/api/admin/content/{article_id}/revisions", {"expectedEditVersion": detail["editVersion"], "payload": payload})
    assert revised.status_code == 200, revised.text
    sub = _post(client, sid, csrf, f"/api/admin/content/{article_id}/submit", {"expectedEditVersion": revised.json()["editVersion"]})
    appr = _post(client, sid, csrf, f"/api/admin/content/{article_id}/approve", {"expectedEditVersion": sub.json()["editVersion"]})
    assert sub.status_code == appr.status_code == 200
    binding = _binding(client, sid, article_id)
    bound = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": article_id, "locale": "zh-CN", "pinnedRevision": revised.json()["revision"], "slug": slug, "expectedVersion": binding["edit_version"]},
    )
    assert bound.status_code == 200, bound.text
    return _publish_article(client, sid, csrf, article_id)


def _set_manifest(app, release_id: str, raw: str | None) -> None:
    app.state.content.conn.execute("UPDATE content_site_releases SET dependency_manifest = ? WHERE release_id = ?", (raw, release_id))
    app.state.content.conn.commit()


def test_006b01r2a_manifest_v1_compat_and_legacy_null(settings, article_kind):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    course_id = _create_approved(client, sid, csrf, "education", "course", _course("R2A-C1", "r2a-c1", "R2A 兼容课程"), "r2a-c1")
    assert publish_reviewed(client, sid, csrf, "education", course_id).status_code == 200
    article_id = _create_approved(client, sid, csrf, "education", "article", _article(course_id, slug="r2a-compat"), "r2a-compat")
    release1 = _publish_article(client, sid, csrf, article_id)["currentReleaseId"]
    state = app.state.content.release_dependency_manifest(release1)
    assert state["state"] == "VALID" and state["manifest"]["schemaVersion"] == 2
    v2 = state["manifest"]
    assert v2["digest"] == manifest_digest(v2) and v2["liveQueries"] == []
    assert "R2A 兼容课程" in client.get("/api/public/content/articles/r2a-compat", headers=EDU).text

    # Historical v1 digest compatibility reader: pinned-only canonical digest, no mutation on read.
    import hashlib

    pinned = v2["pinned"]
    v1 = {
        "schemaVersion": 1,
        "siteId": "education",
        "locale": "zh-CN",
        "pinned": pinned,
        "liveQueries": [],
        "digest": "sha256:" + hashlib.sha256(json.dumps(pinned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest(),
    }
    raw_v1 = json.dumps(v1, ensure_ascii=False)
    _set_manifest(app, release1, raw_v1)
    state1 = app.state.content.release_dependency_manifest(release1)
    assert state1["state"] == "VALID" and state1["manifest"]["schemaVersion"] == 1
    assert client.get("/api/public/content/articles/r2a-compat", headers=EDU).status_code == 200
    stored_raw = app.state.content.conn.execute("SELECT dependency_manifest FROM content_site_releases WHERE release_id = ?", (release1,)).fetchone()[0]
    assert stored_raw == raw_v1  # read never rewrites v1

    # New publication still creates v2 manifest and rollback to v1 release succeeds.
    release2 = _revise_and_publish_article(client, sid, csrf, article_id, "r2a-compat", _article(course_id, slug="r2a-compat", title="R2A 兼容文章第二版"))["currentReleaseId"]
    assert app.state.content.release_dependency_manifest(release2)["manifest"]["schemaVersion"] == 2
    binding = _binding(client, sid, article_id)
    rolled = _post(client, sid, csrf, "/api/admin/sites/education/content/rollback", {"entityId": article_id, "locale": "zh-CN", "revision": 1, "expectedVersion": binding["edit_version"]})
    assert rolled.status_code == 200, rolled.text
    assert "R2A 兼容文章第二版" not in client.get("/api/public/content/articles/r2a-compat", headers=EDU).text

    # Genuine SQL NULL is explicit legacy compatibility; new publishes remain strict v2.
    _set_manifest(app, release1, None)
    legacy = app.state.content.release_dependency_manifest(release1)
    assert legacy["state"] == "LEGACY_NULL" and legacy["manifest"] is None
    assert client.get("/api/public/content/articles/r2a-compat", headers=EDU).status_code == 200
    binding = _binding(client, sid, article_id)
    rebound = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": article_id, "locale": "zh-CN", "pinnedRevision": 2, "slug": "r2a-compat", "expectedVersion": binding["edit_version"]},
    )
    assert rebound.status_code == 200
    republished = _publish_article(client, sid, csrf, article_id)
    assert app.state.content.release_dependency_manifest(republished["currentReleaseId"])["manifest"]["schemaVersion"] == 2


def test_006b01r2a_malformed_manifest_fail_closed_and_rollback_409(settings, article_kind):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    course_id = _create_approved(client, sid, csrf, "education", "course", _course("R2A-C2", "r2a-c2", "R2A 安全课程"), "r2a-c2")
    assert publish_reviewed(client, sid, csrf, "education", course_id).status_code == 200
    article_id = _create_approved(client, sid, csrf, "education", "article", _article(course_id, slug="r2a-invalid"), "r2a-invalid")
    release1 = _publish_article(client, sid, csrf, article_id)["currentReleaseId"]
    valid_raw1 = app.state.content.conn.execute("SELECT dependency_manifest FROM content_site_releases WHERE release_id = ?", (release1,)).fetchone()[0]
    release2 = _revise_and_publish_article(client, sid, csrf, article_id, "r2a-invalid", _article(course_id, slug="r2a-invalid", title="R2A 第二版"))["currentReleaseId"]
    assert release2 != release1
    valid_raw2 = app.state.content.conn.execute("SELECT dependency_manifest FROM content_site_releases WHERE release_id = ?", (release2,)).fetchone()[0]

    def assert_rollback_409_after_release1_tamper() -> None:
        state = app.state.content.release_dependency_manifest(release1)
        assert state["state"] == "INVALID", state
        binding = _binding(client, sid, article_id)
        rolled = _post(client, sid, csrf, "/api/admin/sites/education/content/rollback", {"entityId": article_id, "locale": "zh-CN", "revision": 1, "expectedVersion": binding["edit_version"]})
        assert rolled.status_code == 409, rolled.text

    def assert_public_hidden_for_current_release2() -> None:
        state = app.state.content.release_dependency_manifest(release2)
        assert state["state"] == "INVALID", state
        assert client.get("/api/public/content/articles/r2a-invalid", headers=EDU).status_code == 404
        listed = client.get("/api/public/content/articles", headers=EDU)
        assert listed.status_code == 200 and all(item.get("slug") != "r2a-invalid" for item in listed.json()["items"])
        page = client.get("/api/public/pages", params={"route": "/articles/r2a-invalid"}, headers=EDU)
        assert page.status_code == 404 or "R2A 安全课程" not in page.text

    malformed_values = ["{", "[]", "null", "", "123", "\"text\""]

    def mutate(raw: str, change) -> str:
        manifest = json.loads(raw)
        change(manifest)
        try:
            if manifest.get("schemaVersion") in {1, 2} and isinstance(manifest.get("pinned"), list) and isinstance(manifest.get("liveQueries"), list):
                manifest["digest"] = manifest_digest(manifest)
        except ValueError:
            pass
        return json.dumps(manifest, ensure_ascii=False)

    mutations = [
        lambda m: m.update({"schemaVersion": 9}),
        lambda m: m.update({"siteId": "other-site"}),
        lambda m: m.update({"locale": "en-US"}),
        lambda m: m["pinned"][0].update({"revisionDigest": "sha256:" + "0" * 64}),
        lambda m: m["pinned"][0].update({"targetEntityId": "course-missing"}),
        lambda m: m["pinned"][0].update({"revision": 99}),
        lambda m: m["pinned"][0].update({"resolved": False}),
        lambda m: m["pinned"].append(json.loads(json.dumps(m["pinned"][0]))),
        lambda m: m["pinned"].clear(),
        lambda m: m["pinned"].append({"blockId": "extra", "entityId": "course-missing", "kind": "course", "locale": "zh-CN", "onUnavailable": "omit", "resolved": False}),
        lambda m: m["pinned"][0].update({"unexpected": True}),
        lambda m: m.update({"liveQueries": [{"blockId": "live-x", "allowedKind": "course", "limit": 99, "scope": "current-site-locale", "onlyAuthorizedPublished": True}]}),
    ]

    # Historical release1 tamper: rollback 409; current release2 public read remains valid.
    for raw in malformed_values:
        _set_manifest(app, release1, raw)
        assert_rollback_409_after_release1_tamper()
        assert client.get("/api/public/content/articles/r2a-invalid", headers=EDU).status_code == 200
    bad_digest = json.loads(valid_raw1)
    bad_digest["digest"] = "sha256:" + "0" * 64
    _set_manifest(app, release1, json.dumps(bad_digest, ensure_ascii=False))
    assert_rollback_409_after_release1_tamper()
    for index, change in enumerate(mutations):
        _set_manifest(app, release1, mutate(valid_raw1, change))
        state = app.state.content.release_dependency_manifest(release1)
        assert state["state"] == "INVALID", (index, state)
        assert_rollback_409_after_release1_tamper()
        assert client.get("/api/public/content/articles/r2a-invalid", headers=EDU).status_code == 200
    _set_manifest(app, release1, valid_raw1)
    assert app.state.content.release_dependency_manifest(release1)["state"] == "VALID"

    # Current release2 tamper: malformed/non-object/shape/digest all fail closed publicly (no live fallback).
    for raw in malformed_values:
        _set_manifest(app, release2, raw)
        assert_public_hidden_for_current_release2()
    bad_digest2 = json.loads(valid_raw2)
    bad_digest2["digest"] = "sha256:" + "0" * 64
    _set_manifest(app, release2, json.dumps(bad_digest2, ensure_ascii=False))
    assert_public_hidden_for_current_release2()
    for index, change in enumerate(mutations):
        _set_manifest(app, release2, mutate(valid_raw2, change))
        state = app.state.content.release_dependency_manifest(release2)
        assert state["state"] == "INVALID", (index, state)
        assert_public_hidden_for_current_release2()

    # Missing release row is MISSING (never legacy), and pointer to missing release never serves.
    missing = app.state.content.release_dependency_manifest("rel_missing")
    assert missing["state"] == "MISSING" and missing["manifest"] is None
    assert validate_release_manifest(app.state.content, None, entity_type="article", payload={})["state"] == "MISSING"

    _set_manifest(app, release2, valid_raw2)
    assert app.state.content.release_dependency_manifest(release2)["state"] == "VALID"
    assert client.get("/api/public/content/articles/r2a-invalid", headers=EDU).status_code == 200


def test_006b01r2a_actual_graph_cycle_depth_and_live_query(settings, article_kind):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    course_id = _create_approved(client, sid, csrf, "education", "course", _course("R2A-LC", "r2a-lc", "R2A 活列表课程"), "r2a-lc")
    assert publish_reviewed(client, sid, csrf, "education", course_id).status_code == 200

    def program_payload(pid: str, slug: str, refs: list[str]) -> dict:
        return {
            "id": pid, "slug": slug, "title": f"方案 {pid}", "audience": "合成测试", "hours": 2.0,
            "courseRefs": refs, "courseSelection": "required", "prerequisites": "无", "outcome": "合成成果",
        }

    def published_program(pid: str, slug: str, refs: list[str]) -> str:
        entity = _create_approved(client, sid, csrf, "education", "program", program_payload(pid, slug, refs), slug)
        assert publish_reviewed(client, sid, csrf, "education", entity).status_code == 200
        return entity

    # Depth 5 chain (article -> P1 -> P2 -> P3 -> P4 -> P5) exceeds max_depth 4 on actual publish path.
    p5 = published_program("R2A-P5", "r2a-p5", [course_id])
    p4 = published_program("R2A-P4", "r2a-p4", [p5])
    p3 = published_program("R2A-P3", "r2a-p3", [p4])
    p2 = published_program("R2A-P2", "r2a-p2", [p3])
    p1 = published_program("R2A-P1", "r2a-p1", [p2])
    deep_article = _create_approved(client, sid, csrf, "education", "article", _article(p1, slug="r2a-deep"), "r2a-deep")
    # article ref expectedKind must be program for this payload
    deep_detail = client.get(f"/api/admin/content/{deep_article}", cookies={SESSION_COOKIE: sid}).json()
    deep_payload = _article(p1, slug="r2a-deep")
    deep_payload["blocks"][1]["data"]["expectedKind"] = "program"
    revised = _post(client, sid, csrf, f"/api/admin/content/{deep_article}/revisions", {"expectedEditVersion": deep_detail["editVersion"], "payload": deep_payload})
    assert revised.status_code == 200, revised.text
    sub = _post(client, sid, csrf, f"/api/admin/content/{deep_article}/submit", {"expectedEditVersion": revised.json()["editVersion"]})
    appr = _post(client, sid, csrf, f"/api/admin/content/{deep_article}/approve", {"expectedEditVersion": sub.json()["editVersion"]})
    assert sub.status_code == appr.status_code == 200
    bound = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": deep_article, "locale": "zh-CN", "pinnedRevision": revised.json()["revision"], "slug": "r2a-deep", "expectedVersion": _binding(client, sid, deep_article)["edit_version"]})
    assert bound.status_code == 200, bound.text
    too_deep = publish_reviewed(client, sid, csrf, "education", deep_article)
    assert too_deep.status_code == 409 and "graph" in too_deep.text

    # Cycle P-A -> P-B -> P-A rejected on actual publish path.
    pa = published_program("R2A-PA", "r2a-pa", [p5])  # placeholder, replaced below
    pb = published_program("R2A-PB", "r2a-pb", [pa])
    # Re-point PA to PB via a new revision? Source fields locked for program courseRefs when sourceProgramId set; none set,
    # so direct DB tamper on the published revision payload simulates a corrupted graph for publish/read enforcement.
    conn = app.state.content.conn
    row = conn.execute("SELECT typed_payload FROM content_revisions WHERE entity_id = ? AND revision = 1", (pa,)).fetchone()
    tampered = json.loads(row[0])
    tampered["courseRefs"] = [pb]
    conn.execute("UPDATE content_revisions SET typed_payload = ? WHERE entity_id = ? AND revision = 1", (json.dumps(tampered, ensure_ascii=False), pa))
    conn.commit()
    cycle_article = _create_approved(client, sid, csrf, "education", "article", _article(pa, slug="r2a-cycle"), "r2a-cycle")
    cycle_payload = _article(pa, slug="r2a-cycle")
    cycle_payload["blocks"][1]["data"]["expectedKind"] = "program"
    detail = client.get(f"/api/admin/content/{cycle_article}", cookies={SESSION_COOKIE: sid}).json()
    rev = _post(client, sid, csrf, f"/api/admin/content/{cycle_article}/revisions", {"expectedEditVersion": detail["editVersion"], "payload": cycle_payload})
    sub = _post(client, sid, csrf, f"/api/admin/content/{cycle_article}/submit", {"expectedEditVersion": rev.json()["editVersion"]})
    appr = _post(client, sid, csrf, f"/api/admin/content/{cycle_article}/approve", {"expectedEditVersion": sub.json()["editVersion"]})
    assert sub.status_code == appr.status_code == 200
    bound = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": cycle_article, "locale": "zh-CN", "pinnedRevision": rev.json()["revision"], "slug": "r2a-cycle", "expectedVersion": _binding(client, sid, cycle_article)["edit_version"]})
    assert bound.status_code == 200, bound.text
    cycle = publish_reviewed(client, sid, csrf, "education", cycle_article)
    assert cycle.status_code == 409 and "graph" in cycle.text

    # Read-time graph enforcement: publish a valid program ref article, then corrupt published graph -> 404.
    simple = published_program("R2A-PS", "r2a-ps", [course_id])
    read_article = _create_approved(client, sid, csrf, "education", "article", _article(simple, slug="r2a-read-graph"), "r2a-read-graph")
    read_payload = _article(simple, slug="r2a-read-graph")
    read_payload["blocks"][1]["data"]["expectedKind"] = "program"
    detail = client.get(f"/api/admin/content/{read_article}", cookies={SESSION_COOKIE: sid}).json()
    rev = _post(client, sid, csrf, f"/api/admin/content/{read_article}/revisions", {"expectedEditVersion": detail["editVersion"], "payload": read_payload})
    sub = _post(client, sid, csrf, f"/api/admin/content/{read_article}/submit", {"expectedEditVersion": rev.json()["editVersion"]})
    appr = _post(client, sid, csrf, f"/api/admin/content/{read_article}/approve", {"expectedEditVersion": sub.json()["editVersion"]})
    assert sub.status_code == appr.status_code == 200
    bound = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": read_article, "locale": "zh-CN", "pinnedRevision": rev.json()["revision"], "slug": "r2a-read-graph", "expectedVersion": _binding(client, sid, read_article)["edit_version"]})
    assert bound.status_code == 200, bound.text
    assert publish_reviewed(client, sid, csrf, "education", read_article).status_code == 200
    assert client.get("/api/public/content/articles/r2a-read-graph", headers=EDU).status_code == 200
    simple_row = conn.execute("SELECT typed_payload FROM content_revisions WHERE entity_id = ? AND revision = 1", (simple,)).fetchone()
    simple_payload = json.loads(simple_row[0])
    simple_payload["courseRefs"] = [simple]
    conn.execute("UPDATE content_revisions SET typed_payload = ? WHERE entity_id = ? AND revision = 1", (json.dumps(simple_payload, ensure_ascii=False), simple))
    conn.commit()
    assert client.get("/api/public/content/articles/r2a-read-graph", headers=EDU).status_code == 404
    assert all(item.get("slug") != "r2a-read-graph" for item in client.get("/api/public/content/articles", headers=EDU).json()["items"])
    simple_payload["courseRefs"] = [course_id]
    conn.execute("UPDATE content_revisions SET typed_payload = ? WHERE entity_id = ? AND revision = 1", (json.dumps(simple_payload, ensure_ascii=False), simple))
    conn.commit()
    assert client.get("/api/public/content/articles/r2a-read-graph", headers=EDU).status_code == 200

    # live_query schema + manifest + resolver authorization/site/locale/limit.
    live_payload = {
        "slug": "r2a-live",
        "title": "R2A 活列表演示",
        "summary": "只显示当前站点已发布授权课程。",
        "seo": {"title": "活列表", "description": "隔离测试活列表。"},
        "blocks": [
            {"id": "hero1", "kind": "hero", "data": {"headline": "最新课程", "summary": "活列表演示。"}},
            {"id": "latest", "kind": "live_query", "data": {"allowedKind": "course", "limit": 1}},
        ],
    }
    # Draft course on same site and published course on another site must not appear.
    draft = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "course", "payload": _course("R2A-LD", "r2a-ld", "R2A 草稿课程")})
    assert draft.status_code == 200
    other = _create_approved(client, sid, csrf, "corporate", "course", _course("R2A-LO", "r2a-lo", "R2A 其他站点课程"), "r2a-lo")
    assert publish_reviewed(client, sid, csrf, "corporate", other).status_code == 200
    live_article = _create_approved(client, sid, csrf, "education", "article", live_payload, "r2a-live")
    live_release = _publish_article(client, sid, csrf, live_article)["currentReleaseId"]
    manifest = app.state.content.release_dependency_manifest(live_release)["manifest"]
    assert manifest["liveQueries"] == [{"blockId": "latest", "allowedKind": "course", "limit": 1, "scope": "current-site-locale", "onlyAuthorizedPublished": True}]
    response = client.get("/api/public/content/articles/r2a-live", headers=EDU)
    assert response.status_code == 200
    block = next(item for item in response.json()["payload"]["blocks"] if item["kind"] == "live_query")
    assert len(block["data"]["items"]) == 1
    assert block["data"]["items"][0]["entityId"] == course_id
    assert "R2A 草稿课程" not in response.text and "R2A 其他站点课程" not in response.text

    for bad_index, bad in enumerate((
        {"allowedKind": "article", "limit": 1},
        {"allowedKind": "course", "limit": 13},
        {"allowedKind": "course", "limit": 1, "query": "select *"},
    )):
        bad_payload = json.loads(json.dumps(live_payload, ensure_ascii=False))
        bad_payload["slug"] = f"r2a-live-bad-{bad_index}"
        bad_payload["blocks"][1]["data"] = bad
        rejected = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "article", "payload": bad_payload})
        assert rejected.status_code == 422

    tampered_manifest = json.loads(json.dumps(manifest, ensure_ascii=False))
    tampered_manifest["liveQueries"][0]["limit"] = 99
    tampered_manifest["digest"] = manifest_digest(tampered_manifest)
    _set_manifest(app, live_release, json.dumps(tampered_manifest, ensure_ascii=False))
    assert app.state.content.release_dependency_manifest(live_release)["state"] == "INVALID"
    assert client.get("/api/public/content/articles/r2a-live", headers=EDU).status_code == 404
