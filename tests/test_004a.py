from __future__ import annotations

import base64
import json
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.cms_import import load_candidate_assets, load_candidate_products, validate_bundle
from ai_portal.portal_app import ADMIN_COOKIE, SESSION_COOKIE, create_portal_app
from tests.helpers import bind_session, cms_cas, csrf_token

ROOT = Path(__file__).resolve().parents[1]
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGMQTzgOAAHQAT/mlJu5AAAAAElFTkSuQmCC"
)


def _bundle(site_id: str) -> dict:
    return json.loads((ROOT / "content" / "004a" / "config" / "draft_bundle.json").read_text(encoding="utf-8"))


def _seeded(settings):
    return replace(settings, catalog_seed=True)


def _mini_bundle(*, site_id: str = "corporate", extra_block: dict | None = None) -> dict:
    blocks = [
        {"id": "b01", "type": "hero", "title": "导入新首页", "body": "草稿导入测试", "variant": "split", "actions": [{"label": "查看新页", "href": "/campaign"}]},
        {"id": "b02", "type": "cta", "title": "预约交流", "body": "请联系我们", "href": "/contact", "label": "提交咨询"},
    ]
    if extra_block:
        blocks.append(extra_block)
    return {
        "schemaVersion": "portal.cms/v2",
        "publicationState": "draft",
        "sites": [
            {
                "id": site_id,
                "brand": "知习行测试",
                "theme": "corporate-blue",
                "locale": "zh-CN",
                "proposedDomain": "attacker.example",
                "state": "draft",
                "navigation": [["首页", "/"], ["新活动", "/campaign"]],
                "pages": {
                    "/": {"seo": {"title": "导入首页｜知习行", "description": "导入首页描述"}, "blocks": blocks},
                    "/campaign": {
                        "seo": {"title": "新活动｜知习行", "description": "新活动描述"},
                        "blocks": [
                            {"id": "c01", "type": "hero", "title": "新活动", "body": "活动说明", "variant": "split", "actions": []},
                            {"id": "c02", "type": "feature_split", "title": "活动详情", "body": "详细说明"},
                        ],
                    },
                },
            }
        ],
    }


def test_offline_bundle_is_complete_and_valid():
    products = load_candidate_products()
    assets = load_candidate_assets()
    bundle = _bundle("corporate")
    media_ids = {item["id"] for item in assets}
    assert len(products) == 12
    assert len(media_ids) == 6
    counts = {}
    for site_id in ("corporate", "education"):
        result = validate_bundle(bundle, site_id=site_id, media_ids=media_ids, known_products=products)
        assert result["ok"], result["errors"]
        counts[site_id] = result["summary"]["pages"]
    assert counts == {"corporate": 25, "education": 16}
    assert sum(counts.values()) == 41
    for item in assets:
        assert (ROOT / "content" / "004a" / item["path"]).is_file()
    courses = json.loads((ROOT / "content" / "004a" / "config" / "courses.json").read_text(encoding="utf-8"))
    solutions = json.loads((ROOT / "content" / "004a" / "config" / "solutions.json").read_text(encoding="utf-8"))
    assert len(courses) == 7 and len(solutions) == 7


def test_seeded_v2_drafts_preview_publish_gate_and_public_pages(settings):
    seeded = _seeded(settings)
    app, editor, _row, _sid = bind_session(seeded, "editor")
    app, reviewer, _row, _sid = bind_session(seeded, "reviewer")
    app, platform, _row, _sid = bind_session(seeded, "platformadmin")
    client = TestClient(app)
    zh = client.get("/api/admin/sites/corporate/revisions", params={"locale": "zh-CN"}, cookies={SESSION_COOKIE: editor})
    assert zh.status_code == 200
    payload = zh.json()
    assert payload["published"]["revision"] == 1
    assert payload["draft"]["revision"] == 2
    assert payload["draft"]["schemaVersion"] == "portal.cms/v2"
    assert len(payload["draft"]["pages"]) == 25
    assert len(payload["published"]["pages"]) == 6
    edu = client.get("/api/admin/sites/education/revisions", cookies={SESSION_COOKIE: platform}).json()
    assert len(edu["draft"]["pages"]) == 16
    assert edu["draft"]["pages"]["/courses/gen-101"]["blocks"][0]["title"]

    public_before = client.get("/api/public/site", headers={"Host": "www.example.test"}).json()
    assert public_before["revision"] == 1
    assert "/products/ai-course" not in public_before["pages"]
    assert "imported" not in json.dumps(public_before).lower()

    preview = client.get(
        "/api/admin/sites/corporate/preview",
        params={"route": "/", "locale": "zh-CN"},
        cookies={SESSION_COOKIE: editor},
    )
    assert preview.status_code == 200
    assert preview.headers["cache-control"] == "no-store"
    assert "hero" in preview.json()["media"] and preview.json()["media"]["hero"]["url"].endswith("preview=1")
    anon_media = client.get("/media/hero?preview=1", headers={"Host": "admin.example.test"})
    assert anon_media.status_code in {401, 404}
    editor_media = client.get("/media/hero?preview=1", headers={"Host": "testserver"}, cookies={SESSION_COOKIE: editor})
    assert editor_media.status_code == 200 and editor_media.headers["content-type"] == "image/png"
    assert client.get("/media/hero", headers={"Host": "www.example.test"}).status_code == 404

    draft = payload["draft"]
    submitted = client.post(
        "/api/admin/sites/corporate/submit",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf_token(app, editor)},
        json={"locale": "zh-CN", "revision": 2, "expectedEditVersion": draft["editVersion"], "basePublishedRevision": 1},
    )
    assert submitted.status_code == 200
    blocked = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(app, reviewer)},
        json={"locale": "zh-CN", "revision": 2, "expectedPointer": 1},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "publish blocked"
    assert any("media not approved" in issue for issue in blocked.json()["issues"])

    reviewer_rejected = client.post(
        "/api/admin/sites/corporate/reject",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(app, reviewer)},
        json={"locale": "zh-CN", "revision": 2, "reason": "请先批准素材"},
    )
    assert reviewer_rejected.status_code == 200
    after_reject = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()["draft"]
    media_list = client.get("/api/admin/sites/corporate/media", cookies={SESSION_COOKIE: reviewer}).json()["media"]
    assert len(media_list) == 6
    for item in media_list:
        assert item["approvalState"] == "review_required"
        approved = client.post(
            f"/api/admin/sites/corporate/media/{item['assetId']}/approve",
            cookies={SESSION_COOKIE: reviewer},
            headers={"X-CSRF-Token": csrf_token(app, reviewer)},
        )
        assert approved.status_code == 200
    resubmitted = client.post(
        "/api/admin/sites/corporate/submit",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf_token(app, editor)},
        json={"locale": "zh-CN", "revision": 2, "expectedEditVersion": after_reject["editVersion"], "basePublishedRevision": 1},
    )
    assert resubmitted.status_code == 200
    published = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(app, reviewer)},
        json={"locale": "zh-CN", "revision": 2, "expectedPointer": 1},
    )
    assert published.status_code == 200

    public_site = client.get("/api/public/site", headers={"Host": "www.example.test"}).json()
    assert public_site["revision"] == 2
    assert len(public_site["pages"]) == 25
    assert "hero" in public_site["media"]
    page = client.get("/api/public/pages", params={"route": "/products/ai-course"}, headers={"Host": "www.example.test"})
    assert page.status_code == 200
    assert page.json()["page"]["blocks"][0]["title"].startswith("AICourse")
    assert client.get("/api/public/pages", params={"route": "/products/unknown"}, headers={"Host": "www.example.test"}).status_code == 404
    assert client.get("/media/hero", headers={"Host": "www.example.test"}).status_code == 200
    # public JSON never includes unpublished/private fields
    assert "approvalState" not in json.dumps(public_site)
    sitemap = client.get("/sitemap.xml", headers={"Host": "www.example.com".replace("com", "test")}).text
    assert "/products/ai-course" in sitemap
    revisions = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()["revisions"]
    assert {item["version"] for item in revisions} >= {1, 2}


def test_seeded_education_draft_publishes_after_media_approval(settings):
    seeded = _seeded(settings)
    app, platform, _row, _sid = bind_session(seeded, "platformadmin")
    client = TestClient(app)
    csrf = csrf_token(app, platform)
    revisions = client.get("/api/admin/sites/education/revisions", cookies={SESSION_COOKIE: platform}).json()
    draft = revisions["draft"]
    assert draft["revision"] == 2 and len(draft["pages"]) == 16
    for item in client.get("/api/admin/sites/education/media", cookies={SESSION_COOKIE: platform}).json()["media"]:
        approved = client.post(
            f"/api/admin/sites/education/media/{item['assetId']}/approve",
            cookies={SESSION_COOKIE: platform},
            headers={"X-CSRF-Token": csrf},
        )
        assert approved.status_code == 200
    submitted = client.post(
        "/api/admin/sites/education/submit",
        cookies={SESSION_COOKIE: platform},
        headers={"X-CSRF-Token": csrf},
        json={"locale": "zh-CN", "revision": 2, "expectedEditVersion": draft["editVersion"], "basePublishedRevision": 1},
    )
    assert submitted.status_code == 200
    published = client.post(
        "/api/admin/sites/education/publish",
        cookies={SESSION_COOKIE: platform},
        headers={"X-CSRF-Token": csrf},
        json={"locale": "zh-CN", "revision": 2, "expectedPointer": 1},
    )
    assert published.status_code == 200, published.text
    page = client.get("/api/public/pages", params={"route": "/courses/gen-101"}, headers={"Host": "edu.example.test"})
    assert page.status_code == 200
    assert page.json()["page"]["blocks"][0]["title"].startswith("AI 通识")
    assert len(client.get("/api/public/site", headers={"Host": "edu.example.test"}).json()["pages"]) == 16


def test_import_validate_draft_merge_replace_and_publication_gate(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    app, reviewer, _row, _sid = bind_session(settings, "reviewer")
    client = TestClient(app)
    editor_csrf = csrf_token(app, editor)
    bundle = _mini_bundle()
    valid = client.post(
        "/api/admin/sites/corporate/imports/validate",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json=bundle,
    )
    assert valid.status_code == 200, valid.text
    result = valid.json()
    assert result["ok"] and result["summary"]["pages"] == 2
    assert "/campaign" in result["diff"]["added"]

    # CSRF and tenant/organization scope are enforced on imports
    no_csrf = client.post("/api/admin/sites/corporate/imports/validate", cookies={SESSION_COOKIE: editor}, json=bundle)
    assert no_csrf.status_code == 403
    bob_app, bob, _row, _sid = bind_session(settings, "bob")
    denied = TestClient(bob_app).post(
        "/api/admin/sites/corporate/imports/draft",
        cookies={SESSION_COOKIE: bob},
        headers={"X-CSRF-Token": csrf_token(bob_app, bob)},
        json={"bundle": bundle, "basePublishedRevision": 1},
    )
    assert denied.status_code == 403
    reviewer_denied = client.post(
        "/api/admin/sites/corporate/imports/draft",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(app, reviewer), "X-CSRF-Token": csrf_token(app, reviewer)},
        json={"bundle": bundle, "basePublishedRevision": 1},
    )
    assert reviewer_denied.status_code == 403

    missing_cas = client.post(
        "/api/admin/sites/corporate/imports/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"bundle": bundle},
    )
    assert missing_cas.status_code == 428
    imported = client.post(
        "/api/admin/sites/corporate/imports/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"bundle": bundle, "basePublishedRevision": 1},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["state"] == "draft"
    revisions = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()
    assert revisions["draft"]["pages"]["/"]["blocks"][0]["title"] == "导入新首页"
    assert "/campaign" in revisions["draft"]["pages"]
    # merge keeps existing pages
    assert "/about" in revisions["draft"]["pages"]
    assert revisions["published"]["pages"]["/"]["blocks"][0]["title"] != "导入新首页"
    # replace requires explicit confirmation and lists deletions
    replace_denied = client.post(
        "/api/admin/sites/corporate/imports/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"bundle": bundle, "mode": "replace", "expectedEditVersion": imported.json()["editVersion"], "basePublishedRevision": 1},
    )
    assert replace_denied.status_code == 400
    # malformed groups are rejected with field-level errors
    bad = _mini_bundle(extra_block={"id": "x1", "type": "cards", "title": "坏链接", "variant": "grid", "items": [{"title": "x", "href": "/missing"}]})
    bad_result = client.post(
        "/api/admin/sites/corporate/imports/validate",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json=bad,
    )
    assert bad_result.status_code == 400
    assert any("dead internal href" in item for item in bad_result.json()["errors"])
    xss = _mini_bundle(extra_block={"id": "x2", "type": "cta", "title": "x", "href": "javascript:alert(1)", "label": "x"})
    assert client.post(
        "/api/admin/sites/corporate/imports/validate",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json=xss,
    ).status_code == 400
    unknown_field = _mini_bundle(extra_block={"id": "x3", "type": "cta", "title": "x", "href": "/contact", "label": "x", "html": "<script>alert(1)</script>"})
    assert client.post(
        "/api/admin/sites/corporate/imports/validate",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json=unknown_field,
    ).status_code == 400

    # submitted imported draft publishes only after reviewer action
    draft = revisions["draft"]
    submitted = client.post(
        "/api/admin/sites/corporate/submit",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"locale": "zh-CN", "revision": draft["revision"], "expectedEditVersion": draft["editVersion"], "basePublishedRevision": 1},
    )
    assert submitted.status_code == 200
    published = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(app, reviewer)},
        json={"locale": "zh-CN", "revision": draft["revision"], "expectedPointer": 1},
    )
    assert published.status_code == 200, published.text
    public_site = client.get("/api/public/site", headers={"Host": "www.example.test"}).json()
    assert public_site["pages"]["/"]["blocks"][0]["title"] == "导入新首页"
    assert public_site["pages"]["/campaign"]["seo"]["title"] == "新活动｜知习行"
    assert public_site["brand"] == "知习行测试"


def test_media_upload_validation_approval_and_publish_gate(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    app, reviewer, _row, _sid = bind_session(settings, "reviewer")
    client = TestClient(app)
    editor_csrf = csrf_token(app, editor)
    reviewer_csrf = csrf_token(app, reviewer)
    files = {"file": ("pixel.png", PNG_1X1, "image/png")}
    uploaded = client.post(
        "/api/admin/sites/corporate/media",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        data={"alt": "测试像素", "source": "单元测试", "license": "self"},
        files=files,
    )
    assert uploaded.status_code == 201, uploaded.text
    asset_id = uploaded.json()["assetId"]
    assert uploaded.json()["approvalState"] == "pending"
    assert client.get(f"/media/{asset_id}", headers={"Host": "www.example.test"}).status_code == 404
    # SVG / HTML are rejected even when declared as an image
    svg = client.post(
        "/api/admin/sites/corporate/media",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        files={"file": ("x.svg", b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "image/svg+xml")},
    )
    assert svg.status_code == 400
    html = client.post(
        "/api/admin/sites/corporate/media",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        files={"file": ("x.html", b"<html><script>alert(1)</script></html>" * 4, "text/html")},
    )
    assert html.status_code == 400
    too_large = client.post(
        "/api/admin/sites/corporate/media",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        files={"file": ("big.png", b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024 + 10), "image/png")},
    )
    assert too_large.status_code == 413
    # reviewer cannot upload (needs site.draft), editor cannot approve (needs site.publish)
    assert client.post(
        "/api/admin/sites/corporate/media",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
        files=files,
    ).status_code == 403
    assert client.post(
        f"/api/admin/sites/corporate/media/{asset_id}/approve",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
    ).status_code == 403

    draft = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={
            **cms_cas(TestClient(app), editor),
            "route": "/media-test",
            "schemaVersion": "portal.cms/v2",
            "seo": {"title": "素材测试｜知习行", "description": "素材发布测试"},
            "blocks": [
                {"id": "m01", "type": "hero", "title": "素材测试", "body": "待审核素材", "variant": "split", "assetId": asset_id, "actions": []},
                {"id": "m02", "type": "cta", "title": "咨询", "body": "联系", "href": "/contact", "label": "提交"},
            ],
        },
    )
    assert draft.status_code == 200, draft.text
    revision = draft.json()["revision"]
    submitted = client.post(
        "/api/admin/sites/corporate/submit",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"locale": "zh-CN", "revision": revision, **cms_cas(TestClient(app), editor)},
    )
    assert submitted.status_code == 200
    blocked = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"locale": "zh-CN", "revision": revision, "expectedPointer": 1},
    )
    assert blocked.status_code == 409
    assert any(asset_id in issue for issue in blocked.json()["issues"])
    approved = client.post(
        f"/api/admin/sites/corporate/media/{asset_id}/approve",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
    )
    assert approved.status_code == 200
    published = client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"locale": "zh-CN", "revision": revision, "expectedPointer": 1},
    )
    assert published.status_code == 200, published.text
    public_media = client.get(f"/media/{asset_id}", headers={"Host": "www.example.test"})
    assert public_media.status_code == 200 and public_media.headers["content-type"] == "image/png"
    public_site = client.get("/api/public/site", headers={"Host": "www.example.test"}).json()
    assert public_site["media"][asset_id]["url"].startswith(f"/media/{asset_id}")


def test_site_config_validation_persistence_and_rbac(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    client = TestClient(app)
    csrf = csrf_token(app, editor)
    cas = cms_cas(client, editor)
    saved = client.post(
        "/api/admin/sites/corporate/config",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={
            **cas,
            "config": {
                "brand": "知习行新品牌",
                "theme": "education-blue",
                "navigation": [{"label": "首页", "path": "/"}, {"label": "关于", "path": "/about"}],
                "icp": "粤ICP备测试",
                "copyright": "© 测试",
                "defaultSeo": {"title": "默认标题", "description": "默认描述"},
            },
        },
    )
    assert saved.status_code == 200, saved.text
    draft = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()["draft"]
    assert draft["brand"] == "知习行新品牌"
    assert draft["theme"] == "education-blue"
    assert [item["path"] for item in draft["navigation"]] == ["/", "/about"]
    assert draft["defaultSeo"]["title"] == "默认标题"
    # unknown privileged fields and missing navigation routes are rejected
    bad = client.post(
        "/api/admin/sites/corporate/config",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={"locale": "zh-CN", "expectedEditVersion": saved.json()["editVersion"], "basePublishedRevision": 1, "config": {"tenantId": "evil"}},
    )
    assert bad.status_code == 400
    missing_nav = client.post(
        "/api/admin/sites/corporate/config",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={"locale": "zh-CN", "expectedEditVersion": saved.json()["editVersion"], "basePublishedRevision": 1, "config": {"navigation": [{"label": "坏", "path": "/does-not-exist"}]}},
    )
    assert missing_nav.status_code == 400


def test_migration_005_media_schema_and_backup_restore(tmp_path):
    from ai_portal.db import apply_migrations, connect

    db = tmp_path / "portal.sqlite"
    conn = connect(db)
    apply_migrations(conn, kind="portal")
    revision_columns = {row[1] for row in conn.execute("PRAGMA table_info(site_revisions)")}
    page_columns = {row[1] for row in conn.execute("PRAGMA table_info(page_revisions)")}
    media_columns = {row[1] for row in conn.execute("PRAGMA table_info(media_assets)")}
    assert "schema_version" in revision_columns and "schema_version" in page_columns
    assert {"site_id", "asset_id", "sha256", "approval_state", "storage_path"} <= media_columns
    conn.execute(
        "INSERT INTO media_assets (site_id, asset_id, tenant_id, filename, mime, size, sha256, width, height, storage_path, created_at) VALUES ('corporate','m-test','demo-tenant-a','a.png','image/png',10,'abc',1,1,'media/corporate/a.png','2026-01-01')"
    )
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    snapshot = tmp_path / "portal.sqlite.bak"
    snapshot.write_bytes(db.read_bytes())
    mutated = connect(db)
    mutated.execute("DELETE FROM media_assets")
    mutated.commit()
    mutated.close()
    db.write_bytes(snapshot.read_bytes())
    restored = connect(db)
    assert restored.execute("SELECT COUNT(*) AS n FROM media_assets WHERE asset_id = 'm-test'").fetchone()["n"] == 1
    restored.close()


def test_cms_batch_create_delete_and_conflict(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    client = TestClient(app)
    csrf = csrf_token(app, editor)
    page = {
        "seo": {"title": "新页面｜知习行", "description": "新页面描述"},
        "blocks": [
            {"id": "n01", "type": "hero", "title": "新页面", "body": "正文", "variant": "split", "actions": []},
            {"id": "n02", "type": "cta", "title": "咨询", "body": "联系", "href": "/contact", "label": "提交咨询"},
        ],
    }
    created = client.post(
        "/api/admin/sites/corporate/pages/batch",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={"locale": "zh-CN", "basePublishedRevision": 1, "changes": [{"action": "upsert", "route": "/campaign", "page": page}]},
    )
    assert created.status_code == 200, created.text
    edit_version = created.json()["editVersion"]
    draft = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()["draft"]
    assert draft["pages"]["/campaign"]["blocks"][0]["title"] == "新页面"
    # Stale editVersion is rejected with 409 and does not write.
    stale = client.post(
        "/api/admin/sites/corporate/pages/batch",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={"locale": "zh-CN", "expectedEditVersion": edit_version - 1, "basePublishedRevision": 1, "changes": [{"action": "upsert", "route": "/campaign", "page": page}]},
    )
    assert stale.status_code == 409
    # Home cannot be deleted; soft delete removes only the target draft page.
    home_delete = client.post(
        "/api/admin/sites/corporate/pages/batch",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={"locale": "zh-CN", "expectedEditVersion": edit_version, "basePublishedRevision": 1, "changes": [{"action": "delete", "route": "/"}]},
    )
    assert home_delete.status_code == 400
    deleted = client.post(
        "/api/admin/sites/corporate/pages/batch",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={"locale": "zh-CN", "expectedEditVersion": edit_version, "basePublishedRevision": 1, "changes": [{"action": "delete", "route": "/campaign"}]},
    )
    assert deleted.status_code == 200
    after = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()
    assert "/campaign" not in after["draft"]["pages"]
    assert after["published"]["pages"]["/"]["seo"]["title"]


def test_v2_schema_rejects_unsafe_fields_and_reserved_routes(settings):
    app, editor, _row, _sid = bind_session(settings, "editor")
    client = TestClient(app)
    csrf = csrf_token(app, editor)
    cas = cms_cas(client, editor)
    base = {"id": "h01", "type": "hero", "title": "安全测试", "body": "正文", "variant": "split", "actions": []}
    for bad_block in [
        {**base, "rawHtml": "<script>alert(1)</script>"},
        {**base, "title": "x" * 500},
        {**base, "actions": [{"label": "bad", "href": "javascript:alert(1)"}]},
        {**base, "actions": [{"label": "bad", "href": "https://evil.example/x"}]},
        {**base, "assetId": "../secret"},
        {"type": "feature_split", "id": "f01", "title": "x", "body": "<b>raw</b>"},
    ]:
        response = client.post(
            "/api/admin/sites/corporate/draft",
            cookies={SESSION_COOKIE: editor},
            headers={"X-CSRF-Token": csrf},
            json={**cas, "route": "/safe-test", "schemaVersion": "portal.cms/v2", "seo": {"title": "安全", "description": "安全"}, "blocks": [bad_block]},
        )
        assert response.status_code == 400, (bad_block, response.text)
    reserved = client.post(
        "/api/admin/sites/corporate/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={**cas, "route": "/admin/evil", "seo": {"title": "x", "description": "y"}, "blocks": [base]},
    )
    assert reserved.status_code == 400
