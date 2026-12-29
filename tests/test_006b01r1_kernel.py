from __future__ import annotations

import csv
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from ai_portal.content_registry import (
    ARTICLE_SCHEMA_VERSION,
    article_enabled,
    dependency_manifest,
    register_fixture_article,
    registry_snapshot,
    validate_payload,
    walk_reference_graph,
)
from ai_portal.content_store import SOURCE_LOCKED
from ai_portal.portal_app import SESSION_COOKIE
from tests.helpers import bind_session, publish_reviewed
from tests.test_005 import EDU, _admin
from tests.test_005r1 import COURSE
from tests.test_005r2 import _binding, _create_approved, _post

ROOT = Path(__file__).resolve().parents[1]
ARTICLE_EXAMPLE = json.loads((ROOT / "content/006b01-r1/examples/article.json").read_text(encoding="utf-8")) if (ROOT / "content/006b01-r1/examples/article.json").exists() else {
    "title": "高校 AI 人才培养实践（测试样例）",
    "summary": "用一套通用内容模型验证文章与课程引用。",
    "seo": {"title": "高校 AI 培养实践", "description": "隔离测试内容，不作为真实宣传。"},
    "blocks": [
        {"id": "hero1", "kind": "hero", "data": {"headline": "从课堂走向实践", "summary": "测试通用编辑和渲染。"}},
        {"id": "body1", "kind": "rich_text", "data": {"paragraphs": ["测试正文，不代表已批准的培养方案。"]}},
        {"id": "ref1", "kind": "content_ref", "data": {"entityId": "fixture-course", "expectedKind": "course", "locale": "zh-CN"}},
        {"id": "cta1", "kind": "cta", "data": {"label": "咨询", "href": "/contact"}},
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
    return {**COURSE, "id": pid, "slug": slug, "title": title}


def _article_payload(course_entity_id: str, *, slug: str = "r1-article", title: str = "R1 测试文章", ref_kind: str = "course") -> dict:
    payload = json.loads(json.dumps(ARTICLE_EXAMPLE, ensure_ascii=False))
    payload["title"] = title
    for block in payload["blocks"]:
        if block["kind"] == "content_ref":
            block["data"] = {"entityId": course_entity_id, "expectedKind": ref_kind, "locale": "zh-CN"}
    return payload


def test_006b01r1_registry_versions_article_strict_schema_and_blocks(settings, article_kind):
    assert article_enabled() is True
    snapshot = {item["type"]: item for item in registry_snapshot()}
    assert {"article", "course", "faq", "consult_rule", "faculty_profile"} <= set(snapshot)
    article = snapshot["article"]
    assert article["schemaVersion"] == ARTICLE_SCHEMA_VERSION == "article/v1"
    assert article["status"] == "fixture_only" and article["renderKey"] == "generic-blocks"
    assert article["routePolicy"] == {"prefix": "/articles", "collision": "reject"}
    assert article["references"]["allowedKinds"] == ["course", "product", "program"]
    assert article["blockPolicy"]["allowed"] == ["hero", "rich_text", "content_ref", "cta", "live_query"]
    assert article["liveQueryPolicy"]["allowedKinds"] == ["course", "product", "program"] and article["liveQueryPolicy"]["maxLimit"] == 12
    assert article["lockedSourceFields"] == [] and "blocks" not in article["siteOverrideFields"]
    assert snapshot["course"]["schemaVersion"] == "portal.content/v1" and snapshot["course"]["versions"] == ["portal.content/v1"]
    assert set(snapshot["course"]["lockedSourceFields"]) == set(SOURCE_LOCKED["course"])

    with pytest.raises(ValueError, match="unsupported schema version"):
        validate_payload("article", _article_payload("x"), schema_version="article/v9")
    # Unknown fields, bad kind, missing required SEO and unsafe content are rejected by strict schema/semantics.
    bad = _article_payload("x")
    bad["unknownField"] = True
    with pytest.raises(ValueError, match="article schema"):
        validate_payload("article", bad)
    bad_kind = _article_payload("x")
    bad_kind["blocks"][0]["kind"] = "raw_html"
    with pytest.raises(ValueError, match="article schema"):
        validate_payload("article", bad_kind)
    missing_seo = _article_payload("x")
    del missing_seo["seo"]
    with pytest.raises(ValueError, match="article schema"):
        validate_payload("article", missing_seo)
    dup = _article_payload("x")
    dup["blocks"][1]["id"] = "hero1"
    with pytest.raises(ValueError, match="duplicate block id"):
        validate_payload("article", dup)
    unsafe_cta = _article_payload("x")
    unsafe_cta["blocks"][-1]["data"]["href"] = "javascript:alert(1)"
    with pytest.raises(ValueError, match="unsafe href"):
        validate_payload("article", unsafe_cta)
    html_body = _article_payload("x")
    html_body["blocks"][1]["data"]["paragraphs"] = ["<script>alert(1)</script>"]
    with pytest.raises(ValueError, match="invalid"):
        validate_payload("article", html_body)
    too_many = _article_payload("x")
    too_many["blocks"] = [{"id": f"b{i}", "kind": "rich_text", "data": {"paragraphs": ["x"]}} for i in range(41)]
    with pytest.raises(ValueError, match="article schema"):
        validate_payload("article", too_many)

    app, sid, client, _csrf = _admin(settings, "platformadmin")
    types = client.get("/api/admin/content/types", cookies={SESSION_COOKIE: sid})
    assert types.status_code == 200 and "article" in {item["type"] for item in types.json()["items"]}
    schema_response = client.get("/api/admin/content/schema/article", cookies={SESSION_COOKIE: sid})
    assert schema_response.status_code == 200
    body = schema_response.json()
    assert body["definition"]["kind" if "kind" in body["definition"] else "type"] == "article"
    assert body["schema"]["additionalProperties"] is False
    assert schema_response.headers["cache-control"] == "no-store"
    assert client.get("/api/admin/content/schema/article", params={"schemaVersion": "article/v9"}, cookies={SESSION_COOKIE: sid}).status_code == 400
    assert client.get("/api/admin/content/schema/unknown", cookies={SESSION_COOKIE: sid}).status_code == 404
    assert client.get("/api/admin/content/schema/article").status_code in {401, 403}

    # Graph limits: deterministic cycle/depth/expansion guards.
    assert walk_reference_graph({"a": ["b"], "b": []}, "a", max_depth=2, max_expansion=5) == ["a", "b"]
    with pytest.raises(ValueError, match="cycle"):
        walk_reference_graph({"a": ["b"], "b": ["a"]}, "a")
    with pytest.raises(ValueError, match="depth"):
        walk_reference_graph({"a": ["b"], "b": ["c"], "c": []}, "a", max_depth=1)
    with pytest.raises(ValueError, match="expansion"):
        walk_reference_graph({"a": ["b", "c"], "b": [], "c": []}, "a", max_expansion=2)


def test_006b01r1_migration_016_upgrade_legacy_and_unknown_version(settings, tmp_path, article_kind):
    # Isolated additive upgrade/rollback drill: 015-era copy -> apply 016 -> legacy mutation unchanged -> restore.
    sys.path.insert(0, str(ROOT / "scripts"))
    import content_migration_drill as drill
    import migration_drill_012 as drill12
    from ai_portal.db import apply_migrations, connect

    live = tmp_path / "portal-015.sqlite"
    backup = tmp_path / "portal-015.backup.sqlite"
    drill.build_009_fixture(live)
    conn = connect(live)
    drill12._apply_until(conn, "016_portal.sql")
    assert "schema_version" not in {row[1] for row in conn.execute("PRAGMA table_info(content_revisions)")}
    pre_rows = [tuple(row) for row in conn.execute("SELECT entity_id, revision, source_digest, typed_payload FROM content_revisions ORDER BY entity_id, revision")]
    conn.close()
    drill.backup(live, backup)
    conn = connect(live)
    apply_migrations(conn, kind="portal")
    columns = {row[1] for row in conn.execute("PRAGMA table_info(content_revisions)")}
    assert "schema_version" in columns
    assert [tuple(row) for row in conn.execute("SELECT entity_id, revision, source_digest, typed_payload FROM content_revisions ORDER BY entity_id, revision")] == pre_rows
    apply_migrations(conn, kind="portal")
    conn.close()
    restored = tmp_path / "portal-restored.sqlite"
    restored.write_bytes(backup.read_bytes())
    rconn = connect(restored)
    assert "schema_version" not in {row[1] for row in rconn.execute("PRAGMA table_info(content_revisions)")}
    rconn.close()

    app, sid, client, csrf = _admin(settings, "platformadmin")
    course_payload = _course("GEN-R1-LEGACY", "r1-legacy", "版本兼容课程")
    entity_id = _create_approved(client, sid, csrf, "education", "course", course_payload, "r1-legacy")
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    conn = app.state.content.conn
    rev = conn.execute("SELECT schema_version FROM content_revisions WHERE entity_id = ? AND revision = 1", (entity_id,)).fetchone()
    assert rev["schema_version"] == "portal.content/v1"
    assert client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()["schemaVersion"] == "portal.content/v1"

    # Legacy NULL version reads as registered legacy version and never mutates the stored payload/digest.
    original = conn.execute("SELECT source_digest, typed_payload FROM content_revisions WHERE entity_id = ? AND revision = 1", (entity_id,)).fetchone()
    conn.execute("UPDATE content_revisions SET schema_version = NULL WHERE entity_id = ? AND revision = 1", (entity_id,))
    conn.commit()
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    assert detail["schemaVersion"] == "portal.content/v1"
    assert conn.execute("SELECT source_digest, typed_payload FROM content_revisions WHERE entity_id = ? AND revision = 1", (entity_id,)).fetchone()["source_digest"] == original["source_digest"]
    assert client.get("/api/public/content/courses/r1-legacy", headers=EDU).status_code == 200
    revised = _post(
        client, sid, csrf, f"/api/admin/content/{entity_id}/revisions",
        {"expectedEditVersion": detail["editVersion"], "payload": {**course_payload, "description": "新版本显式修订"}},
    )
    assert revised.status_code == 200, revised.text
    rev2 = conn.execute("SELECT schema_version FROM content_revisions WHERE entity_id = ? AND revision = 2", (entity_id,)).fetchone()
    assert rev2["schema_version"] == "portal.content/v1"

    # Unknown stored schema version fails closed for public projection (no draft fallback/leak).
    # The published release still pins revision 1 while revision 2 is a draft.
    conn.execute("UPDATE content_revisions SET schema_version = 'unknown/v9' WHERE entity_id = ? AND revision = 1", (entity_id,))
    conn.commit()
    assert client.get("/api/public/content/courses/r1-legacy", headers=EDU).status_code == 404
    assert all(item["entityId"] != entity_id for item in client.get("/api/public/content/courses", headers=EDU).json()["items"])
    conn.execute("UPDATE content_revisions SET schema_version = NULL WHERE entity_id = ? AND revision = 1", (entity_id,))
    conn.commit()
    assert client.get("/api/public/content/courses/r1-legacy", headers=EDU).status_code == 200


def test_006b01r1_article_generic_lifecycle_refs_rollback_and_disabled_default(settings, article_kind):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    ref_course1 = _create_approved(client, sid, csrf, "education", "course", _course("R1-REF1", "r1-ref1", "引用课程一"), "r1-ref1")
    ref_course2 = _create_approved(client, sid, csrf, "education", "course", _course("R1-REF2", "r1-ref2", "引用课程二"), "r1-ref2")
    # Reference target must be published before article publication (draft target allowed in draft only).
    article_payload = _article_payload(ref_course1)
    created = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "article", "payload": article_payload})
    assert created.status_code == 200, created.text
    article_id = created.json()["entityId"]

    # Draft is never public; unresolved/unpublished refs block publish.
    assert client.get("/api/public/content/articles/r1-article", headers=EDU).status_code == 404
    assert client.get("/api/public/articles/r1-article", headers=EDU).status_code == 404
    submitted = _post(client, sid, csrf, f"/api/admin/content/{article_id}/submit", {"expectedEditVersion": created.json()["editVersion"]})
    assert submitted.status_code == 200, submitted.text
    approved = _post(client, sid, csrf, f"/api/admin/content/{article_id}/approve", {"expectedEditVersion": submitted.json()["editVersion"]})
    assert approved.status_code == 200, approved.text
    bind = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": article_id, "locale": "zh-CN", "pinnedRevision": 1, "slug": "r1-article"},
    )
    assert bind.status_code == 200, bind.text
    blocked_publish = publish_reviewed(client, sid, csrf, "education", article_id)
    assert blocked_publish.status_code == 409, blocked_publish.text
    assert client.get("/api/public/content/articles/r1-article", headers=EDU).status_code == 404

    # Publish referenced course then article succeeds via generic endpoints.
    assert publish_reviewed(client, sid, csrf, "education", ref_course1).status_code == 200
    binding = _binding(client, sid, article_id)
    preview = _post(client, sid, csrf, f"/api/admin/sites/education/content/{article_id}/preview", {"locale": "zh-CN", "revision": 1, "bindingVersion": binding["edit_version"]})
    assert preview.status_code == 200 and "handle" in preview.json()
    handle = preview.json()["handle"]
    preview_read = client.get(f"/api/admin/content-preview/{handle}", cookies={SESSION_COOKIE: sid})
    assert preview_read.status_code == 200 and preview_read.json()["draft"] is True
    assert client.get(f"/api/admin/content-preview/{handle}").status_code in {401, 403}
    # Stale CAS revision and missing CSRF are rejected.
    stale = _post(client, sid, csrf, f"/api/admin/content/{article_id}/revisions", {"expectedEditVersion": 0, "payload": article_payload})
    assert stale.status_code == 409
    no_csrf = client.post(f"/api/admin/content/{article_id}/revisions", cookies={SESSION_COOKIE: sid}, json={"expectedEditVersion": binding["edit_version"], "payload": article_payload})
    assert no_csrf.status_code == 403

    published = publish_reviewed(client, sid, csrf, "education", article_id)
    assert published.status_code == 200, published.text
    public = client.get("/api/public/content/articles/r1-article", headers=EDU)
    assert public.status_code == 200, public.text
    body = public.json()
    assert body["type"] == "article" and body["payload"]["title"] == article_payload["title"]
    ref_block = next(block for block in body["payload"]["blocks"] if block["kind"] == "content_ref")
    assert ref_block["data"]["resolved"]["entityId"] == ref_course1
    assert ref_block["data"]["resolved"]["href"] == "/courses/r1-ref1" and ref_block["data"]["resolved"]["title"] == "引用课程一"
    page = client.get("/api/public/pages", params={"route": "/articles/r1-article"}, headers=EDU)
    assert page.status_code == 200 and page.json()["typed"]["kind"] == "article"
    listing_page = client.get("/api/public/pages", params={"route": "/articles"}, headers=EDU)
    assert listing_page.status_code == 200 and listing_page.json()["typed"]["kind"] == "article_list"
    assert "/articles/r1-article" in client.get("/sitemap.xml", headers=EDU).text
    detail = client.get(f"/api/admin/content/{article_id}", cookies={SESSION_COOKIE: sid}).json()
    assert detail["schemaVersion"] == "article/v1"
    candidate = client.get(f"/api/admin/sites/education/content/{article_id}/candidate", cookies={SESSION_COOKIE: sid}).json()
    pinned = candidate["dependencyManifest"]["pinned"][0]
    assert pinned["entityId"] == ref_course1 and pinned["resolved"] is True
    assert pinned["releaseId"] and pinned["revision"] == 1 and pinned["revisionDigest"].startswith("sha256:")
    assert candidate["dependencyManifest"]["digest"].startswith("sha256:")

    # Publish revision 2 referencing course2, then rollback to revision 1 requires course1 still published.
    assert publish_reviewed(client, sid, csrf, "education", ref_course2).status_code == 200
    detail = client.get(f"/api/admin/content/{article_id}", cookies={SESSION_COOKIE: sid}).json()
    revised = _post(
        client, sid, csrf, f"/api/admin/content/{article_id}/revisions",
        {"expectedEditVersion": detail["editVersion"], "payload": _article_payload(ref_course2, title="R1 测试文章 v2")},
    )
    assert revised.status_code == 200, revised.text
    sub2 = _post(client, sid, csrf, f"/api/admin/content/{article_id}/submit", {"expectedEditVersion": revised.json()["editVersion"]})
    app2 = _post(client, sid, csrf, f"/api/admin/content/{article_id}/approve", {"expectedEditVersion": sub2.json()["editVersion"]})
    assert sub2.status_code == app2.status_code == 200
    bind2 = _binding(client, sid, article_id)
    rebind = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": article_id, "locale": "zh-CN", "pinnedRevision": 2, "slug": "r1-article", "expectedVersion": bind2["edit_version"]},
    )
    assert rebind.status_code == 200
    pub2 = publish_reviewed(client, sid, csrf, "education", article_id)
    assert pub2.status_code == 200, pub2.text
    resolved2 = next(b for b in client.get("/api/public/content/articles/r1-article", headers=EDU).json()["payload"]["blocks"] if b["kind"] == "content_ref")
    assert resolved2["data"]["resolved"]["entityId"] == ref_course2

    current = _binding(client, sid, article_id)
    rolled = _post(
        client, sid, csrf, "/api/admin/sites/education/content/rollback",
        {"entityId": article_id, "locale": "zh-CN", "revision": 1, "expectedVersion": current["edit_version"]},
    )
    assert rolled.status_code == 200, rolled.text
    resolved_rb = next(b for b in client.get("/api/public/content/articles/r1-article", headers=EDU).json()["payload"]["blocks"] if b["kind"] == "content_ref")
    assert resolved_rb["data"]["resolved"]["entityId"] == ref_course1
    # Withdraw course1 then rollback to revision 2 fails; current rev1 public article omits unresolved block and never leaks title.
    conn = app.state.content.conn
    course_detail = client.get(f"/api/admin/content/{ref_course1}", cookies={SESSION_COOKIE: sid}).json()
    # Unpublish course1 from education via existing withdraw-site endpoint.
    unpub = _post(client, sid, csrf, "/api/admin/sites/education/content/unpublish", {"entityId": ref_course1, "locale": "zh-CN", "expectedVersion": _binding(client, sid, ref_course1)["edit_version"]})
    assert unpub.status_code == 200, unpub.text
    public_after = client.get("/api/public/content/articles/r1-article", headers=EDU)
    assert public_after.status_code == 200
    assert all(block["kind"] != "content_ref" or "resolved" not in block.get("data", {}) for block in public_after.json()["payload"]["blocks"])
    assert "引用课程一" not in public_after.text
    # Re-publishing revision 2 (references course2) works; then rollback to revision 1 (references unpublished course1) is rejected.
    rebind2 = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": article_id, "locale": "zh-CN", "pinnedRevision": 2, "slug": "r1-article", "expectedVersion": _binding(client, sid, article_id)["edit_version"]},
    )
    assert rebind2.status_code == 200
    candidate_rev2 = client.get(f"/api/admin/sites/education/content/{article_id}/candidate", params={"locale": "zh-CN"}, cookies={SESSION_COOKIE: sid}).json()
    pub_rev2 = _post(
        client, sid, csrf, "/api/admin/sites/education/content/publish",
        {"entityId": article_id, "expectedVersion": candidate_rev2["bindingVersion"], "candidateDigest": candidate_rev2["candidateDigest"], "locale": "zh-CN"},
    )
    assert pub_rev2.status_code == 200, pub_rev2.text
    blocked_rollback = _post(
        client, sid, csrf, "/api/admin/sites/education/content/rollback",
        {"entityId": article_id, "locale": "zh-CN", "revision": 1, "expectedVersion": _binding(client, sid, article_id)["edit_version"]},
    )
    assert blocked_rollback.status_code == 409
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert not any("article" in name for name in tables)
    assert conn.execute("SELECT COUNT(*) AS n FROM content_entities WHERE entity_type = 'article'").fetchone()["n"] == 1

    # Default production-facing behavior: article kind is opt-in only and disappears when disabled.
    register_fixture_article(False)
    assert article_enabled() is False
    assert client.get("/api/public/content/articles", headers=EDU).status_code == 404
    assert client.get("/api/admin/content/schema/article", cookies={SESSION_COOKIE: sid}).status_code == 404
    rejected = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "article", "payload": _article_payload(ref_course1)})
    assert rejected.status_code == 422


def test_006b01r1_article_cross_org_reference_publish_rejected(settings, article_kind):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    # Publish a course in corporate (tenant demo-tenant-a), then try an education article referencing it.
    corp_course = _create_approved(client, sid, csrf, "corporate", "course", _course("R1-CORP", "r1-corp", "企业课程"), "r1-corp")
    assert publish_reviewed(client, sid, csrf, "corporate", corp_course).status_code == 200
    article = _article_payload(corp_course, slug="r1-cross")
    created = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "article", "payload": article})
    assert created.status_code == 200, created.text
    article_id = created.json()["entityId"]
    # Relation extraction records unresolved cross-scope reference (not resolved to corporate entity title).
    rel = app.state.content.conn.execute(
        "SELECT to_entity_id FROM content_relations WHERE from_entity_id = ? AND relation_type = 'block:ref1'", (article_id,)
    ).fetchone()
    assert rel is not None and rel["to_entity_id"] is None
    sub = _post(client, sid, csrf, f"/api/admin/content/{article_id}/submit", {"expectedEditVersion": created.json()["editVersion"]})
    appr = _post(client, sid, csrf, f"/api/admin/content/{article_id}/approve", {"expectedEditVersion": sub.json()["editVersion"]})
    assert appr.status_code == 200
    bind = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": article_id, "locale": "zh-CN", "pinnedRevision": 1, "slug": "r1-cross"})
    assert bind.status_code == 200
    # Cross-org reference keeps publish blocked and draft/public hidden.
    assert publish_reviewed(client, sid, csrf, "education", article_id).status_code == 409
    assert client.get("/api/public/content/articles/r1-cross", headers=EDU).status_code == 404
    # Referenced site teacher/editor with only org-a cannot discover corporate target via education relation detail.
    ed_app, editor, _row, _sid = bind_session(settings, "editor")
    from fastapi.testclient import TestClient

    ed_detail = TestClient(ed_app).get(f"/api/admin/content/{article_id}", cookies={SESSION_COOKIE: editor})
    if ed_detail.status_code == 200:
        assert all(item.get("entityId") != corp_course for item in ed_detail.json()["related"] if not item.get("unresolved"))
