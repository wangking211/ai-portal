from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from ai_portal.content_registry import (
    adapter_page_payload,
    adapter_showcase_payload,
    register_fixture_article,
    register_fixture_shadow_content,
    registry_snapshot,
    shadow_enabled,
    validate_payload,
)
from ai_portal.content_schema import normalize_route
from ai_portal.content_store import ContentStore
from ai_portal.db import apply_migrations, connect
from ai_portal.portal_app import create_portal_app
from ai_portal.shadow_migration import (
    ISOLATION_MARKER,
    apply_shadow_plan,
    plan_shadow_import,
    public_plan_summary,
    reconcile_shadow_import,
)
from ai_portal.shadow_parity import compare_shadow_pages, compare_shadow_showcase
from ai_portal.showcase_source import MemoryShowcaseSource, PublishableProjection
from ai_portal.showcase_store import ShowcaseStore

SITE = "fixture-campus"
LOCALE = "zh-CN"
TENANT = "tenant-x"
ORG = "org-x"


@pytest.fixture()
def shadow_kind():
    was_shadow = shadow_enabled()
    register_fixture_shadow_content(True)
    try:
        yield
    finally:
        register_fixture_shadow_content(was_shadow)


def _digest(ch: str) -> str:
    return "sha256:" + ch * 64


def _projection(work_id: str, revision_id: str, *, digest: str, grant_ref: str, title: str, summary: str, grant_state: str = "granted", minor: bool = False) -> PublishableProjection:
    return PublishableProjection(
        owner_product="ai-course",
        work_id=work_id,
        revision_id=revision_id,
        digest=digest,
        grant_ref=grant_ref,
        grant_purpose="public_showcase",
        grant_state=grant_state,
        grant_version=1,
        tenant_ref=TENANT,
        title=title,
        summary=summary,
        category="software",
        creators=[{"display_name": "合成作者", "profile_slug": "creator-1", "role": "作者"}],
        contributor_subject_ids=("sub-1",),
        review_kind="teacher_review",
        institution_display_name="合成学院",
        preview_media_id=None,
        preview_alt="作品预览",
        public_profile_slug="profile-1",
        adult=True,
        minor=minor,
        age_verified=True,
        team_consents_complete=True,
    )


def _showcase_source() -> MemoryShowcaseSource:
    source = MemoryShowcaseSource()
    source.put(_projection("work-1", "rev-1", digest=_digest("a"), grant_ref="grant-l1", title="作品一", summary="合成作品摘要"))
    source.put(_projection("work-2", "rev-2", digest=_digest("b"), grant_ref="grant-l2", title="作品二", summary="撤权作品", grant_state="revoked"))
    source.put(_projection("work-3", "rev-3", digest=_digest("c"), grant_ref="grant-l3", title="作品三", summary="未成年未批准", minor=True))
    return source


def _hero(block_id: str, title: str, body: str, *, actions: list | None = None) -> dict:
    return {"id": block_id, "type": "hero", "title": title, "body": body, "variant": "split", "actions": actions or []}


def _insert_listing(conn, *, listing_id: str, slug: str, state: str, title: str, summary: str, digest: str, grant_ref: str, edit_version: int, revision_id: str, work_id: str, published_at: str | None) -> None:
    conn.execute(
        """
        INSERT INTO showcase_listings (
          listing_id, site_id, tenant_id, organization_id, slug, state, title, summary, category,
          owner_product, work_id, revision_id, digest, grant_ref, grant_version, author_subject_id,
          public_profile_slug, institution_display_name, review_kind, preview_media_id, preview_alt,
          creators_json, featured, sort_order, edit_version, review_note, created_by, created_at, updated_at, published_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'software', 'ai-course', ?, ?, ?, ?, 1, 'secret-author-1', 'profile-1', '合成学院',
          'teacher_review', NULL, '作品预览', ?, 0, 0, ?, 'private-review-note', 'fixture-author', ?, ?, ?)
        """,
        (
            listing_id, SITE, TENANT, ORG, slug, state, title, summary, work_id, revision_id, digest, grant_ref,
            json.dumps([{"display_name": "合成作者", "profile_slug": "creator-1", "role": "作者"}], ensure_ascii=False),
            edit_version, "2026-01-01T00:00:00Z", "2026-02-02T00:00:00Z", published_at,
        ),
    )


def _make_source(path) -> None:
    conn = connect(path)
    apply_migrations(conn, kind="portal")
    conn.execute(
        "INSERT INTO sites (site_id, tenant_id, slug, status, locale, theme, organization_id) VALUES (?, ?, ?, 'active', ?, 'education', ?)",
        (SITE, TENANT, SITE, LOCALE, ORG),
    )
    old_config = {"siteId": SITE, "tenantId": TENANT, "locale": LOCALE, "theme": "education", "brand": "旧校区", "navigation": [{"label": "首页", "path": "/"}, {"label": "旧页", "path": "/old"}], "revision": 6}
    new_config = {"siteId": SITE, "tenantId": TENANT, "locale": LOCALE, "theme": "education", "brand": "合成校区", "navigation": [{"label": "首页", "path": "/"}, {"label": "培训", "path": "/training/ai"}], "revision": 7}
    conn.execute(
        "INSERT INTO site_revisions (site_id, version, state, locale, configuration, published_at, reviewer, schema_version) VALUES (?, 6, 'published', ?, ?, '2026-01-01T00:00:00Z', 'legacy-reviewer-6', 'portal.cms/v2')",
        (SITE, LOCALE, json.dumps(old_config, ensure_ascii=False)),
    )
    conn.execute(
        "INSERT INTO site_revisions (site_id, version, state, locale, configuration, published_at, reviewer, schema_version) VALUES (?, 7, 'published', ?, ?, '2026-02-01T00:00:00Z', 'legacy-reviewer-7', 'portal.cms/v2')",
        (SITE, LOCALE, json.dumps(new_config, ensure_ascii=False)),
    )
    conn.execute("INSERT INTO published_pointers (site_id, locale, version) VALUES (?, ?, 7)", (SITE, LOCALE))
    pages = [
        (
            "/", 6, {"title": "旧首页", "description": "旧首页描述"}, [_hero("h1", "旧首页", "旧主题内容")], "portal.cms/v2",
        ),
        (
            "/old", 6, {"title": "已删除页面", "description": "旧版页面描述"},
            [{"type": "hero", "title": "已删除页面", "body": "旧版页面内容", "actions": []}, {"type": "faq", "items": [{"name": "旧问题", "summary": "旧回答"}]}],
            "portal.cms/v1",
        ),
        (
            "/", 7, {"title": "合成首页", "description": "合成首页描述"}, [_hero("h1", "合成首页", "欢迎来到合成校区", actions=[{"label": "咨询", "href": "/contact"}])], "portal.cms/v2",
        ),
        (
            "/training/ai", 7, {"title": "AI 培训", "description": "培训描述"},
            [_hero("h2", "AI 培训", "培训内容"), {"id": "c1", "type": "cards", "title": "培训要点", "variant": "grid", "items": [{"title": "要点一", "body": "说明一"}]}],
            "portal.cms/v2",
        ),
    ]
    for route, revision, seo, blocks, schema in pages:
        conn.execute(
            "INSERT INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (SITE, route, revision, LOCALE, json.dumps(seo, ensure_ascii=False), json.dumps(blocks, ensure_ascii=False), schema),
        )
    _insert_listing(conn, listing_id="list-1", slug="work-one", state="published", title="作品一", summary="合成作品摘要", digest=_digest("a"), grant_ref="grant-l1", edit_version=3, revision_id="rev-1", work_id="work-1", published_at="2026-02-02T00:00:00Z")
    _insert_listing(conn, listing_id="list-2", slug="work-two", state="published", title="作品二", summary="撤权作品", digest=_digest("b"), grant_ref="grant-l2", edit_version=2, revision_id="rev-2", work_id="work-2", published_at="2026-02-03T00:00:00Z")
    _insert_listing(conn, listing_id="list-3", slug="work-three", state="published", title="作品三", summary="未成年未批准", digest=_digest("c"), grant_ref="grant-l3", edit_version=1, revision_id="rev-3", work_id="work-3", published_at="2026-02-04T00:00:00Z")
    _insert_listing(conn, listing_id="list-4", slug="work-four", state="withdrawn", title="作品四", summary="已撤回作品", digest=_digest("d"), grant_ref="grant-l4", edit_version=4, revision_id="rev-4", work_id="work-4", published_at=None)
    _insert_listing(conn, listing_id="list-5", slug="work-five", state="published", title="作品五", summary="无授权投影", digest=_digest("e"), grant_ref="grant-l5", edit_version=1, revision_id="rev-5", work_id="work-5", published_at="2026-02-05T00:00:00Z")
    conn.commit()
    conn.close()


def _make_target(path) -> None:
    conn = connect(path)
    apply_migrations(conn, kind="portal")
    conn.close()


def _fixture_paths(tmp_path):
    source = tmp_path / "legacy-source.sqlite"
    target = tmp_path / "target-copy.sqlite"
    _make_source(source)
    _make_target(target)
    return source, target


def _apply_fixture(tmp_path, *, batch_size: int = 2):
    source, target = _fixture_paths(tmp_path)
    showcase = _showcase_source()
    plan = plan_shadow_import(source, target, site_id=SITE, locale=LOCALE, showcase_source=showcase)
    result = apply_shadow_plan(
        source,
        target,
        plan,
        expected_hash=plan["planHash"],
        isolation_marker=ISOLATION_MARKER,
        allowed_root=tmp_path,
        batch_size=batch_size,
        showcase_source=showcase,
    )
    assert result["status"] == "applied", result
    return source, target, showcase, plan, result


def test_006b01r2a_sh02_registry_schemas_adapters_and_no_per_kind_tables(tmp_path, shadow_kind):
    register_fixture_article(True)
    try:
        snapshot = {item["type"]: item for item in registry_snapshot()}
    finally:
        register_fixture_article(False)
    assert {"course", "program", "product", "faculty_role", "faculty_profile", "project_template", "faq", "consult_rule", "article", "page", "showcase"} <= set(snapshot)
    assert snapshot["page"]["schemaVersion"] == "page/v1" and snapshot["showcase"]["schemaVersion"] == "showcase/v1"
    assert snapshot["page"]["status"] == "shadow_fixture_only" and snapshot["showcase"]["status"] == "shadow_fixture_only"
    assert snapshot["page"]["blockPolicy"]["maxBlocks"] == 80
    assert snapshot["showcase"]["publicFields"] and "owner_product" not in snapshot["showcase"]["publicFields"]
    assert "author_subject_id" in snapshot["showcase"]["lockedSourceFields"]

    # Strict page schema: unknown fields / raw html / script / reserved route rejected; root allowed.
    page = adapter_page_payload(
        seo={"title": "首页", "description": "合成页面"},
        blocks=[_hero("h1", "首页", "正文"), {"id": "c1", "type": "cards", "title": "卡片", "variant": "grid", "items": [{"title": "项", "body": "述"}]}],
        schema_version="portal.cms/v2",
    )
    assert page["sourceSchema"] == "portal.cms/v2" and page["blocks"][0]["id"] == "h1"
    with pytest.raises(ValueError):
        adapter_page_payload(seo={"title": "x", "description": "y"}, blocks=[_hero("h1", "x", "<script>alert(1)</script>")], schema_version="portal.cms/v2")
    with pytest.raises(ValueError):
        validate_payload("page", {**page, "unknown": True})
    with pytest.raises(ValueError):
        adapter_page_payload(seo={"title": "x", "description": "y"}, blocks=[{"id": "b1", "type": "raw_html", "title": "x", "body": "y"}], schema_version="portal.cms/v2")
    assert normalize_route("/") == "/"
    for reserved in ("/admin/x", "/api/x", "/works/x", "/u/x", "/org/x", "/market/x"):
        with pytest.raises(ValueError):
            normalize_route(reserved)

    # Legacy v1/v2 adapter preserves semantics (faq/program_path normalized, deterministic ids).
    v1 = adapter_page_payload(
        seo={"title": "旧页", "description": "旧版"},
        blocks=[{"type": "hero", "title": "旧", "body": "旧正文"}, {"type": "faq", "items": [{"name": "问", "summary": "答"}]}],
        schema_version="portal.cms/v1",
    )
    assert v1["sourceSchema"] == "portal.cms/v1"
    assert [block["type"] for block in v1["blocks"]] == ["hero", "feature_list"]
    assert v1["blocks"][1]["items"] == [{"title": "问", "body": "答"}]

    # Showcase strict schema and private-field separation.
    public = ShowcaseStore(None).public_dict(
        {
            "slug": "work-one", "title": "作品一", "summary": "摘要", "category": "software", "creators_json": "[]",
            "preview_media_id": None, "preview_alt": "", "review_kind": "teacher_review", "institution_display_name": "学院",
            "published_at": "2026-02-02T00:00:00Z", "public_profile_slug": "profile-1", "listing_id": "l1", "site_id": SITE,
            "state": "published", "edit_version": 1, "review_note": "secret", "owner_product": "ai-course", "work_id": "w1",
            "revision_id": "r1", "digest": _digest("a"), "grant_ref": "g1", "grant_version": 1, "author_subject_id": "secret-author-1",
        }
    )
    showcase = adapter_showcase_payload(public)
    assert showcase["commercial_availability"] == "not_for_sale"
    assert not {"owner_product", "work_id", "revision_id", "digest", "grant_ref", "grant_version", "author_subject_id"} & set(showcase)
    with pytest.raises(ValueError):
        validate_payload("showcase", {**showcase, "owner_product": "ai-course"})
    with pytest.raises(ValueError):
        validate_payload("showcase", {**showcase, "commercial_availability": "for_sale"})
    with pytest.raises(ValueError):
        validate_payload("showcase", {**showcase, "extra": "x"})

    # Default flags off: unregister removes shadow kinds/public paths, no per-kind physical tables exist.
    register_fixture_shadow_content(False)
    assert not shadow_enabled() and "page" not in {item["type"] for item in registry_snapshot()}
    with pytest.raises(ValueError):
        validate_payload("page", page)
    conn = connect(tmp_path / "schema-check.sqlite")
    apply_migrations(conn, kind="portal")
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not any(name in {"pages", "page_entities", "showcase_entities", "showcase_items"} for name in tables)
    assert {"shadow_import_runs", "shadow_import_items", "shadow_site_bundles"} <= tables
    conn.close()


def test_006b01r2a_sh03_sh06_plan_apply_idempotent_reconcile_and_private_separation(tmp_path, shadow_kind):
    source, target = _fixture_paths(tmp_path)
    source_hash_before = hashlib.sha256(source.read_bytes()).hexdigest()
    showcase = _showcase_source()
    plan = plan_shadow_import(source, target, site_id=SITE, locale=LOCALE, showcase_source=showcase)
    summary = public_plan_summary(plan)
    assert plan["status"] == "SHADOW_PLAN_V1" and summary["planHash"] == plan["planHash"]
    assert summary["counts"]["pages"] == 3 and summary["counts"]["pageVersions"] == 4
    assert summary["counts"]["showcases"] == 5
    assert summary["counts"]["imported"] == 3 and summary["counts"]["tombstones"] == 6
    assert summary["counts"]["blocked"] == 0 and summary["counts"]["quarantined"] == 0
    assert summary["counts"]["revisions"] == 9 and summary["counts"]["removedRoutes"] == 1
    assert summary["errorCodes"] == {"grant_inactive": 1, "minor_unapproved": 1, "source_denied": 1, "state_withdrawn": 1}
    bundle = plan["bundle"]
    assert bundle["legacySiteVersion"] == 7 and bundle["activeRoutes"] == ["/", "/training/ai"] and bundle["removedRoutes"] == ["/old"]
    assert set(bundle["routes"]) == {"/", "/training/ai"}
    for route in ("/", "/training/ai"):
        mapped = bundle["routes"][route]
        assert mapped["status"] == "mapped" and mapped["targetEntityId"].startswith("ce_") and mapped["targetRevision"] >= 1
        assert mapped["sourceDigest"].startswith("sha256:") and mapped["visibility"] == "shadow"
    assert bundle["removed"] and bundle["removed"][0]["route"] == "/old"
    assert bundle["activationBlockedUntilR3"] is True

    # Deterministic across runs; dry-run writes nothing; plan output has no titles/private refs.
    plan_again = plan_shadow_import(source, target, site_id=SITE, locale=LOCALE, showcase_source=showcase)
    assert plan_again["planHash"] == plan["planHash"] and plan_again["sourceSnapshot"] == plan["sourceSnapshot"]
    assert plan_again["bundle"]["bundleDigest"] == bundle["bundleDigest"]
    serialized_plan = json.dumps(plan, ensure_ascii=False)
    for secret in ("合成首页", "AI 培训", "合成作品摘要", "作品一", "secret-author-1", "private-review-note", "合成作者"):
        assert secret not in serialized_plan
    assert "entries" not in summary
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash_before
    conn = connect(target)
    assert conn.execute("SELECT COUNT(*) FROM content_entities").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM shadow_import_runs").fetchone()[0] == 0
    conn.close()

    # Guard rails: marker/hash/root/path/DSN validation.
    with pytest.raises(ValueError):
        apply_shadow_plan(source, target, plan, expected_hash=plan["planHash"], isolation_marker="WRONG", allowed_root=tmp_path)
    with pytest.raises(ValueError):
        apply_shadow_plan(source, target, plan, expected_hash="sha256:bad", isolation_marker=ISOLATION_MARKER, allowed_root=tmp_path)
    with pytest.raises(ValueError):
        apply_shadow_plan(source, target, plan, expected_hash=plan["planHash"], isolation_marker=ISOLATION_MARKER, allowed_root=tmp_path / "other")
    with pytest.raises(ValueError):
        apply_shadow_plan(source, source, plan, expected_hash=plan["planHash"], isolation_marker=ISOLATION_MARKER, allowed_root=tmp_path)
    with pytest.raises(ValueError):
        apply_shadow_plan("https://prod.example/db", target, plan, expected_hash=plan["planHash"], isolation_marker=ISOLATION_MARKER, allowed_root=tmp_path)

    result = apply_shadow_plan(
        source, target, plan, expected_hash=plan["planHash"], isolation_marker=ISOLATION_MARKER,
        allowed_root=tmp_path, batch_size=2, showcase_source=showcase,
    )
    assert result["status"] == "applied" and result["wrote"] is True and result["checkpoint"] == 9
    assert result["bundleDigest"] == bundle["bundleDigest"]
    run_id = result["runId"]
    assert result["ledger"] == {"items": 9, "shadowPointers": 0, "shadowReleases": 0, "shadowBindings": 0}

    # Idempotent replay returns already_applied with same ids/revisions and no duplicate rows.
    again = apply_shadow_plan(
        source, target, plan, expected_hash=plan["planHash"], isolation_marker=ISOLATION_MARKER,
        allowed_root=tmp_path, batch_size=2, showcase_source=showcase,
    )
    assert again["status"] == "already_applied" and again["wrote"] is False and again["runId"] == run_id

    conn = connect(target)
    try:
        assert conn.execute("SELECT COUNT(*) FROM content_entities WHERE entity_type IN ('page','showcase')").fetchone()[0] == 8
        assert conn.execute(
            "SELECT COUNT(*) FROM content_revisions r JOIN content_entities e ON e.entity_id = r.entity_id WHERE e.entity_type IN ('page','showcase')"
        ).fetchone()[0] == 9
        states = {row[0] for row in conn.execute("SELECT state FROM content_entities WHERE entity_type IN ('page','showcase')")}
        rev_states = {row[0] for row in conn.execute("SELECT r.state FROM content_revisions r JOIN content_entities e ON e.entity_id = r.entity_id WHERE e.entity_type IN ('page','showcase')")}
        assert states == {"draft"} and rev_states == {"draft"}
        # No public bindings/releases/pointers for shadow kinds.
        assert ContentStore(conn).published_bindings(SITE, LOCALE) == []
        ledger = {row["legacy_key_hash"]: dict(row) for row in conn.execute("SELECT * FROM shadow_import_items")}
        assert len(ledger) == 9
        # Provenance exact (reviewer/state/publishedAt) and never synthesized approval.
        page_items = [row for row in ledger.values() if row["legacy_kind"] == "page" and row["action"] == "import"]
        assert len(page_items) == 2
        for row in page_items:
            prov = json.loads(row["provenance_json"])
            assert prov["originalState"] == "published" and prov["originalReviewer"] == "legacy-reviewer-7"
            assert prov["originalPublishedAt"] == "2026-02-01T00:00:00Z" and prov["configDigest"] == bundle["configDigest"]
        old_prov = next(json.loads(row["provenance_json"]) for row in ledger.values() if row["legacy_kind"] == "page" and row["route"] == "/old")
        assert old_prov["sourceSchema"] == "portal.cms/v1" and old_prov["originalReviewer"] == "legacy-reviewer-6"
        # Prior version preserved as earlier revision on same entity.
        revs = conn.execute(
            """SELECT r.revision FROM content_revisions r JOIN content_entities e ON e.entity_id = r.entity_id
               WHERE e.entity_type='page' AND e.stable_slug = ? ORDER BY r.revision""",
            (page_items[0]["stable_key"] if page_items[0]["route"] == "/" else page_items[1]["stable_key"],),
        ).fetchall()
        assert [int(row[0]) for row in revs] == [1, 2]
        # Showcase payload whitelist excludes trusted/private fields and private strings.
        for row in conn.execute(
            """SELECT r.typed_payload, r.field_provenance FROM content_revisions r JOIN content_entities e ON e.entity_id = r.entity_id
               WHERE e.entity_type='showcase'"""
        ):
            payload = json.loads(row["typed_payload"])
            assert set(payload) <= {
                "slug", "title", "summary", "category", "creators", "preview", "review_kind",
                "institution_display_name", "published_at", "commercial_availability", "profile_slug",
            }
            assert payload["commercial_availability"] == "not_for_sale"
            serialized = json.dumps(payload, ensure_ascii=False)
            assert "secret-author-1" not in serialized and "private-review-note" not in serialized and "owner_product" not in serialized
        showcase_item = next(row for row in ledger.values() if row["legacy_kind"] == "showcase" and row["action"] == "import")
        prov = json.loads(showcase_item["provenance_json"])
        assert prov["trustedSource"]["work_id"] == "work-1" and prov["trustedSource"]["digest"] == _digest("a")
        assert prov["trustedSource"]["owner_product"] == "ai-course" and prov["trustedSource"]["grant_ref"] == "grant-l1"
        bundle_row = conn.execute("SELECT * FROM shadow_site_bundles WHERE run_id = ?", (run_id,)).fetchone()
        assert bundle_row["bundle_digest"] == bundle["bundleDigest"] and bundle_row["legacy_version"] == "7"
        assert bundle_row["config_digest"] == bundle["configDigest"]
    finally:
        conn.close()

    # Reconcile output has only counts/digests/IDs and proves completeness + no public shadow.
    reconcile = reconcile_shadow_import(target, run_id, source_db=source)
    assert reconcile["status"] == "completed" and reconcile["checkpoint"] == 9 and reconcile["totalItems"] == 9
    assert reconcile["sourceUnchanged"] is True and reconcile["noPublicShadow"] is True
    assert reconcile["publicPointers"] == reconcile["publicReleases"] == reconcile["publicBindings"] == 0
    assert reconcile["content"] == {"entities": 8, "revisions": 9}
    assert reconcile["counts"]["byStatus"] == {"done": 9}
    assert reconcile["counts"]["byAction"] == {"import": 3, "tombstone": 6}
    assert reconcile["counts"]["byKind"] == {"page": 4, "showcase": 5}
    assert reconcile["counts"]["errorCodes"] == {"grant_inactive": 1, "minor_unapproved": 1, "source_denied": 1, "state_withdrawn": 1}
    assert "合成首页" not in json.dumps(reconcile, ensure_ascii=False)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash_before


def test_006b01r2a_sh06_source_grant_target_drift_and_crash_resume(tmp_path, shadow_kind):
    source, target = _fixture_paths(tmp_path)
    showcase = _showcase_source()
    plan = plan_shadow_import(source, target, site_id=SITE, locale=LOCALE, showcase_source=showcase)

    # 1) Source drift after plan: abort without any write.
    conn = connect(source)
    conn.execute("UPDATE page_revisions SET seo = ? WHERE route = '/training/ai' AND revision = 7", (json.dumps({"title": "漂移标题", "description": "漂移"}, ensure_ascii=False),))
    conn.commit()
    conn.close()
    drifted = apply_shadow_plan(source, target, plan, expected_hash=plan["planHash"], isolation_marker=ISOLATION_MARKER, allowed_root=tmp_path, showcase_source=showcase)
    assert drifted["status"] == "aborted" and drifted["error"] == "source_drift" and drifted["wrote"] is False
    conn = connect(target)
    assert conn.execute("SELECT COUNT(*) FROM content_entities").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM shadow_import_runs").fetchone()[0] == 0
    conn.close()

    # Fresh fixture for remaining sub-cases.
    sub = tmp_path / "case2"
    sub.mkdir()
    source2, target2 = _fixture_paths(sub)
    plan2 = plan_shadow_import(source2, target2, site_id=SITE, locale=LOCALE, showcase_source=showcase)
    # 2) Grant drift: authorized public work revoked after plan -> abort.
    showcase.put(_projection("work-1", "rev-1", digest=_digest("a"), grant_ref="grant-l1", title="作品一", summary="合成作品摘要", grant_state="revoked"))
    grant_drift = apply_shadow_plan(source2, target2, plan2, expected_hash=plan2["planHash"], isolation_marker=ISOLATION_MARKER, allowed_root=sub, showcase_source=showcase)
    assert grant_drift["status"] == "aborted" and grant_drift["error"] == "grant_drift" and grant_drift["wrote"] is False
    conn = connect(target2)
    assert conn.execute("SELECT COUNT(*) FROM content_entities").fetchone()[0] == 0
    conn.close()

    # 3) Target conflict (baseline changed before apply) rejects without overwrite.
    conn = connect(target2)
    conn.execute(
        """INSERT INTO content_entities (entity_id, entity_type, tenant_id, organization_id, locale, stable_slug, current_revision, state, availability, archived, created_at, updated_at, owner_scope, public_alias)
           VALUES ('ce_conflict', 'course', ?, ?, ?, 'conflict-slug', 1, 'draft', 'planned', 0, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', ?, 'course-conflict-slug')""",
        (TENANT, ORG, LOCALE, f"{TENANT}:{ORG}"),
    )
    conn.commit()
    conn.close()
    # restore grant so plan derivation matches plan2
    showcase.put(_projection("work-1", "rev-1", digest=_digest("a"), grant_ref="grant-l1", title="作品一", summary="合成作品摘要"))
    target_drift = apply_shadow_plan(source2, target2, plan2, expected_hash=plan2["planHash"], isolation_marker=ISOLATION_MARKER, allowed_root=sub, showcase_source=showcase)
    assert target_drift["status"] == "aborted" and target_drift["error"] == "target_drift" and target_drift["wrote"] is False

    # 4) Crash resume: batch 1 commits checkpoint 2; fault in batch 2 rolls back that batch, resume completes without duplicates.
    sub3 = tmp_path / "case3"
    sub3.mkdir()
    source3, target3 = _fixture_paths(sub3)
    plan3 = plan_shadow_import(source3, target3, site_id=SITE, locale=LOCALE, showcase_source=showcase)
    first_batch_keys = {entry["stableKey"] for entry in plan3["entries"][:2]}
    third_stable = next(entry["stableKey"] for entry in plan3["entries"][2:4] if entry["stableKey"] not in first_batch_keys)
    conn = connect(target3)
    conn.execute(
        f"CREATE TRIGGER inject_shadow_fault BEFORE INSERT ON shadow_import_items WHEN NEW.stable_key = '{third_stable}' BEGIN SELECT RAISE(ABORT, 'injected shadow fault'); END"
    )
    conn.commit()
    conn.close()
    failed = apply_shadow_plan(source3, target3, plan3, expected_hash=plan3["planHash"], isolation_marker=ISOLATION_MARKER, allowed_root=sub3, batch_size=2, showcase_source=showcase)
    assert failed["status"] == "failed" and failed["error"] == "write_failed" and failed["checkpoint"] == 2
    conn = connect(target3)
    try:
        assert conn.execute("SELECT status, checkpoint_index FROM shadow_import_runs").fetchone()[:] == ("running", 2)
        assert conn.execute("SELECT COUNT(*) FROM shadow_import_items").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM shadow_site_bundles").fetchone()[0] == 0
        # No orphan for the faulted batch item.
        assert conn.execute("SELECT COUNT(*) FROM content_entities WHERE entity_type='showcase'").fetchone()[0] == 0
        conn.execute("DROP TRIGGER inject_shadow_fault")
        conn.commit()
    finally:
        conn.close()
    resumed = apply_shadow_plan(source3, target3, plan3, expected_hash=plan3["planHash"], isolation_marker=ISOLATION_MARKER, allowed_root=sub3, batch_size=2, showcase_source=showcase)
    assert resumed["status"] == "resumed" and resumed["wrote"] is True and resumed["checkpoint"] == 9
    recon = reconcile_shadow_import(target3, resumed["runId"], source_db=source3)
    assert recon["status"] == "completed" and recon["content"] == {"entities": 8, "revisions": 9}
    assert recon["counts"]["byAction"] == {"import": 3, "tombstone": 6}
    assert recon["noPublicShadow"] is True


def test_006b01r2a_sh03_quarantine_reserved_route_invalid_schema_media_and_missing_site(tmp_path, shadow_kind):
    source, target = _fixture_paths(tmp_path)
    conn = connect(source)
    conn.execute(
        "INSERT INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version) VALUES (?, '/admin/x', 7, ?, ?, ?, 'portal.cms/v2')",
        (SITE, LOCALE, json.dumps({"title": "保留路由", "description": "不应进入 shadow"}, ensure_ascii=False), json.dumps([_hero("h9", "保留路由", "保留内容")], ensure_ascii=False)),
    )
    conn.execute(
        "INSERT INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version) VALUES (?, '/bad-html', 7, ?, ?, ?, 'portal.cms/v2')",
        (SITE, LOCALE, json.dumps({"title": "坏页面", "description": "含脚本"}, ensure_ascii=False), json.dumps([_hero("h8", "坏页面", "<script>alert(1)</script>")], ensure_ascii=False)),
    )
    conn.execute(
        "INSERT INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version) VALUES (?, '/media-missing', 7, ?, ?, ?, 'portal.cms/v2')",
        (SITE, LOCALE, json.dumps({"title": "缺媒体", "description": "未批准资产"}, ensure_ascii=False), json.dumps([{"id": "h7", "type": "hero", "title": "缺媒体", "body": "内容", "variant": "split", "actions": [], "assetId": "asset-missing"}], ensure_ascii=False)),
    )
    _insert_listing(conn, listing_id="list-bad", slug="work-bad", state="published", title="坏分类作品", summary="未知分类", digest=_digest("f"), grant_ref="grant-lb", edit_version=1, revision_id="rev-b", work_id="work-b", published_at="2026-02-06T00:00:00Z")
    conn.execute("UPDATE showcase_listings SET category = 'unknown' WHERE listing_id = 'list-bad'")
    conn.commit()
    conn.close()
    plan = plan_shadow_import(source, target, site_id=SITE, locale=LOCALE)
    assert plan["counts"]["quarantined"] == 4
    assert plan["errorCodes"]["invalid_route"] == 1
    assert plan["errorCodes"]["invalid_schema"] == 2
    assert plan["errorCodes"]["media_not_approved"] == 1
    quarantined = [entry for entry in plan["entries"] if entry["action"] == "quarantine"]
    assert {entry["errorCode"] for entry in quarantined} == {"invalid_route", "invalid_schema", "media_not_approved"}
    # Reserved route never becomes an active shadow route; quarantined active route stays marked in bundle.
    assert "/admin/x" not in plan["bundle"]["activeRoutes"] and "/admin/x" in plan["bundle"]["removedRoutes"]
    assert plan["bundle"]["routes"]["/bad-html"]["status"] == "quarantined"
    assert plan["bundle"]["routes"]["/media-missing"]["status"] == "quarantined"
    result = apply_shadow_plan(source, target, plan, expected_hash=plan["planHash"], isolation_marker=ISOLATION_MARKER, allowed_root=tmp_path, batch_size=4)
    assert result["status"] == "applied", result
    reconcile = reconcile_shadow_import(target, result["runId"], source_db=source)
    assert reconcile["counts"]["byStatus"]["quarantined"] == 4
    assert reconcile["counts"]["byStatus"]["blocked"] == 4
    assert reconcile["counts"]["errorCodes"] == {
        "invalid_route": 1, "invalid_schema": 2, "media_not_approved": 1, "source_unavailable": 4, "state_withdrawn": 1,
    }
    conn = connect(target)
    try:
        # Quarantined entries never create content entities/pointers.
        for entry in quarantined:
            assert conn.execute("SELECT COUNT(*) FROM content_entities WHERE entity_id = ?", (entry["targetEntityId"],)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM shadow_import_items WHERE status = 'quarantined'").fetchone()[0] == 4
        assert reconcile["noPublicShadow"] is True
    finally:
        conn.close()

    missing_plan = plan_shadow_import(source, target, site_id="no-such-site", locale=LOCALE)
    assert missing_plan["errorCodes"] == {"site_missing": 1} and missing_plan["entries"] == []
    missing_apply = apply_shadow_plan(source, target, missing_plan, expected_hash=missing_plan["planHash"], isolation_marker=ISOLATION_MARKER, allowed_root=tmp_path)
    assert missing_apply["status"] == "aborted" and missing_apply["error"] == "site_missing" and missing_apply["wrote"] is False


def test_006b01r2a_sh05_source_unavailable_blocked_not_fake(tmp_path, shadow_kind):
    source, target = _fixture_paths(tmp_path)
    unavailable = MemoryShowcaseSource()
    unavailable.unavailable = True
    plan = plan_shadow_import(source, target, site_id=SITE, locale=LOCALE, showcase_source=unavailable)
    # Published showcase entries are blocked (source unavailable), never fake-granted; withdrawn stays hidden tombstone.
    showcase_entries = {entry["route"]: entry for entry in plan["entries"] if entry["legacyKind"] == "showcase"}
    for route in ("/works/work-one", "/works/work-two", "/works/work-three", "/works/work-five"):
        assert showcase_entries[route]["action"] == "blocked" and showcase_entries[route]["errorCode"] == "source_unavailable"
        assert showcase_entries[route]["visibility"] == "hidden"
    assert showcase_entries["/works/work-four"]["action"] == "tombstone"
    assert plan["counts"]["blocked"] == 4 and plan["errorCodes"]["source_unavailable"] == 4
    result = apply_shadow_plan(
        source, target, plan, expected_hash=plan["planHash"], isolation_marker=ISOLATION_MARKER,
        allowed_root=tmp_path, batch_size=3, showcase_source=unavailable,
    )
    assert result["status"] == "applied"
    reconcile = reconcile_shadow_import(target, result["runId"], source_db=source)
    assert reconcile["counts"]["byStatus"] == {"blocked": 4, "done": 5}
    # Only withdrawn tombstone showcase entity exists; blocked rows created no content entity/release.
    assert reconcile["content"] == {"entities": 4, "revisions": 5}
    assert reconcile["noPublicShadow"] is True
    conn = connect(target)
    try:
        blocked_rows = conn.execute("SELECT COUNT(*) FROM shadow_import_items WHERE status = 'blocked' AND action = 'blocked'").fetchone()[0]
        assert blocked_rows == 4
        assert ContentStore(conn).published_bindings(SITE, LOCALE) == []
    finally:
        conn.close()


def test_006b01r2a_sh08_backup_restore_and_no_legacy_mutation(tmp_path, shadow_kind, settings):
    source, target, showcase, plan, result = _apply_fixture(tmp_path)
    run_id = result["runId"]
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    before = reconcile_shadow_import(target, run_id, source_db=source)
    restored = tmp_path / "restored-copy.sqlite"
    src = sqlite3.connect(target)
    dst = sqlite3.connect(restored)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    after = reconcile_shadow_import(restored, run_id, source_db=source)
    for key in ("status", "itemsDigest", "bundleDigest", "content", "counts", "noPublicShadow", "checkpoint", "totalItems"):
        assert after[key] == before[key], key
    assert after["sourceUnchanged"] is True and hashlib.sha256(source.read_bytes()).hexdigest() == source_hash
    # Source snapshot semantic digest unchanged after apply (read-only legacy source).
    replan = plan_shadow_import(source, target, site_id=SITE, locale=LOCALE, showcase_source=showcase)
    assert replan["sourceSnapshot"] == plan["sourceSnapshot"]
    conn = connect(restored)
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()

    # Public HTTP guard on a restored copy: legacy CMS still serves, shadow page/showcase is unreachable.
    appdata = tmp_path / "appdata"
    appdata.mkdir()
    app_db = appdata / "portal.sqlite"
    shutil.copyfile(restored, app_db)
    conn = connect(app_db)
    conn.execute(
        """INSERT INTO site_domains (host, site_id, verified_at, is_primary, surface, verification_state, tls_state)
           VALUES ('fixture.example.test', ?, '2026-01-01T00:00:00Z', 1, 'public', 'verified', 'ready')""",
        (SITE,),
    )
    conn.commit()
    conn.close()
    app = create_portal_app(replace(settings, data_dir=appdata))
    client = TestClient(app)
    headers = {"Host": "fixture.example.test"}
    home = client.get("/api/public/pages", params={"route": "/"}, headers=headers)
    assert "合成首页" not in home.text
    assert home.status_code in {200, 404}
    # Legacy source CMS itself is byte/semantic unchanged and still serves the published site snapshot.
    from ai_portal.portal_store import PortalStore

    legacy_conn = connect(source)
    try:
        legacy_published = PortalStore(legacy_conn).published_site(SITE, LOCALE)
        assert legacy_published and "/" in legacy_published["pages"] and "/training/ai" in legacy_published["pages"]
        assert "合成首页" in json.dumps(legacy_published, ensure_ascii=False)
    finally:
        legacy_conn.close()
    assert client.get("/api/public/content/page", headers=headers).status_code == 404
    assert client.get("/api/public/content/page/home", headers=headers).status_code == 404
    assert client.get("/api/public/content/showcase", headers=headers).status_code == 404
    assert client.get("/api/public/content/articles/r2a-unknown", headers=headers).status_code == 404
    # Even if shadow kinds are explicitly enabled in a test app, no release/pointer exists so public projection stays empty.
    register_fixture_shadow_content(True)
    try:
        with connect(app_db) as check_conn:
            assert ContentStore(check_conn).published_bindings(SITE, LOCALE, entity_type="page") == []
            assert ContentStore(check_conn).published_bindings(SITE, LOCALE, entity_type="showcase") == []
    finally:
        register_fixture_shadow_content(False)


def test_006b01r2a_sh07_parity_pages_showcase_and_128_route_fixture(tmp_path, shadow_kind):
    source, target, showcase, plan, result = _apply_fixture(tmp_path)
    pages = compare_shadow_pages(source, target, site_id=SITE, locale=LOCALE, run_id=result["runId"])
    assert pages["status"] == "PASS_FIXTURE" and pages["diffs"] == []
    assert pages["counts"]["legacyActiveRoutes"] == 2 and pages["counts"]["matchedRoutes"] == 2
    assert pages["counts"]["shadowActiveRoutes"] == 2 and pages["counts"]["rootPresent"] is True
    assert pages["counts"]["legacyRemovedRoutes"] == 1 and pages["counts"]["shadowRemovedRoutes"] == 1
    assert pages["counts"]["nestedRoutes"] == 1 and pages["publicShadowPointers"] == 0
    assert pages["digests"]["bundleDigest"] == plan["bundle"]["bundleDigest"]
    works = compare_shadow_showcase(source, target, site_id=SITE, showcase_source=showcase, run_id=result["runId"])
    assert works["status"] == "PASS_FIXTURE" and works["diffs"] == []
    assert works["counts"]["legacyAuthorizedPublic"] == 1 and works["counts"]["shadowPublic"] == 1
    assert works["counts"]["tombstones"] == 4 and works["counts"]["blocked"] == 0 and works["counts"]["quarantined"] == 0
    assert "作品一" not in json.dumps(works, ensure_ascii=False)

    # 128-route synthetic fixture matrix: 8 sites x 16 routes (root + 15 nested), isolated target per site.
    matrix_dir = tmp_path / "matrix"
    matrix_dir.mkdir()
    source_matrix = matrix_dir / "source-128.sqlite"
    conn = connect(source_matrix)
    apply_migrations(conn, kind="portal")
    expected_routes = 0
    for site_index in range(8):
        site_id = f"site-{site_index}"
        conn.execute(
            "INSERT INTO sites (site_id, tenant_id, slug, status, locale, theme, organization_id) VALUES (?, ?, ?, 'active', ?, 'education', ?)",
            (site_id, TENANT, site_id, LOCALE, ORG),
        )
        config = {"siteId": site_id, "tenantId": TENANT, "locale": LOCALE, "theme": "education", "brand": f"站点 {site_index}", "navigation": [{"label": "首页", "path": "/"}], "revision": 1}
        conn.execute(
            "INSERT INTO site_revisions (site_id, version, state, locale, configuration, published_at, reviewer, schema_version) VALUES (?, 1, 'published', ?, ?, '2026-01-01T00:00:00Z', 'legacy-reviewer', 'portal.cms/v2')",
            (site_id, LOCALE, json.dumps(config, ensure_ascii=False)),
        )
        conn.execute("INSERT INTO published_pointers (site_id, locale, version) VALUES (?, ?, 1)", (site_id, LOCALE))
        routes = ["/"] + [f"/track-{site_index}-{route_index}" for route_index in range(1, 16)]
        expected_routes += len(routes)
        for route in routes:
            title = f"路线 {route}"
            blocks = [_hero("h1", title, f"内容 {route}")]
            conn.execute(
                "INSERT INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version) VALUES (?, ?, 1, ?, ?, ?, 'portal.cms/v2')",
                (site_id, route, LOCALE, json.dumps({"title": title, "description": f"描述 {route}"}, ensure_ascii=False), json.dumps(blocks, ensure_ascii=False)),
            )
    conn.commit()
    conn.close()
    assert expected_routes == 128
    total_matched = 0
    total_mismatches = 0
    for site_index in range(8):
        site_id = f"site-{site_index}"
        target_site = matrix_dir / f"target-{site_index}.sqlite"
        _make_target(target_site)
        plan_site = plan_shadow_import(source_matrix, target_site, site_id=site_id, locale=LOCALE)
        assert plan_site["counts"]["pageVersions"] == 16
        applied = apply_shadow_plan(
            source_matrix, target_site, plan_site, expected_hash=plan_site["planHash"], isolation_marker=ISOLATION_MARKER,
            allowed_root=matrix_dir, batch_size=8,
        )
        assert applied["status"] == "applied", applied
        comparison = compare_shadow_pages(source_matrix, target_site, site_id=site_id, locale=LOCALE, run_id=applied["runId"])
        assert comparison["status"] == "PASS_FIXTURE" and comparison["diffs"] == []
        assert comparison["counts"]["rootPresent"] is True and comparison["publicShadowPointers"] == 0
        total_matched += comparison["counts"]["matchedRoutes"]
        total_mismatches += comparison["counts"]["mismatches"]
    assert total_matched == 128 and total_mismatches == 0
