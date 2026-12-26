from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from ai_portal.content_import import catalog_bundle, catalog_hash, dry_run_catalog
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from tests.helpers import bind_session, csrf_token

EDU = {"Host": "edu.example.test"}
CORP = {"Host": "www.example.test"}
CATALOG = Path(__file__).resolve().parents[1] / "content" / "005" / "config"


def _load(name: str):
    return json.loads((CATALOG / f"{name}.json").read_text(encoding="utf-8"))


def test_catalog_counts_and_draft_policy():
    courses = {item["id"]: item for item in _load("courses")}
    programs = {item["id"]: item for item in _load("programs")}
    products = _load("products")
    roles = _load("faculty_roles")
    samples = _load("work_samples")
    sites = _load("site_relations")
    assert len(courses) == 57
    assert sum(item["hours"] for item in courses.values()) == 634
    assert sum(len(item["modules"]) for item in courses.values()) == 236
    assert len(programs) == 23
    assert programs["PR-22"]["courseSelection"] == "elective"
    assert len(products) == 12
    assert len(roles) == 8
    assert len(samples) == 7
    assert all(not item["publicAllowed"] and item["sourceRef"] is None for item in samples)
    assert all(not item["profileRefs"] and not item["publicProfileAllowed"] for item in roles)
    assert len(sites) == 8
    preview = dry_run_catalog(site_id="education")
    assert preview["ok"] is True
    assert preview["summary"]["courses"] == 57
    assert preview["summary"]["modules"] == 236
    assert preview["summary"]["hours"] == 634
    assert preview["summary"]["programs"] == 23
    assert preview["summary"]["products"] == 12
    assert preview["summary"]["facultyRoles"] == 8
    assert preview["summary"]["workSamplesImported"] == 0
    assert preview["publication"] == "draft_only"
    assert catalog_bundle()["legacyMapping"]["mappings"][0]["oldSlug"] == "gen-101"


def _admin(settings, username: str):
    app, session_id, _row, _sid = bind_session(settings, username)
    return app, session_id, TestClient(app), csrf_token(app, session_id)


def _import_education(client: TestClient, session_id: str, csrf: str):
    preview = client.post(
        "/api/admin/content/import/validate",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education"},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    imported = client.post(
        "/api/admin/content/import/draft",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education", "dryRunHash": body["dryRunHash"], "idempotencyKey": "edu-005-1"},
    )
    assert imported.status_code == 200, imported.text
    return imported.json()


def _publish_entity(client: TestClient, session_id: str, csrf: str, entity_id: str):
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: session_id})
    assert detail.status_code == 200, detail.text
    item = detail.json()
    submitted = client.post(
        f"/api/admin/content/{entity_id}/submit",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": item["editVersion"]},
    )
    assert submitted.status_code == 200, submitted.text
    approved = client.post(
        f"/api/admin/content/{entity_id}/approve",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": submitted.json()["editVersion"]},
    )
    assert approved.status_code == 200, approved.text
    binding = next(entry for entry in approved.json()["bindings"] if entry["site_id"] == "education")
    published = client.post(
        "/api/admin/sites/education/content/publish",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"entityId": entity_id, "expectedVersion": binding["edit_version"], "locale": "zh-CN"},
    )
    assert published.status_code == 200, published.text
    return published.json()


def test_import_stays_draft_and_is_idempotent(settings):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    first = _import_education(client, session_id, csrf)
    assert first["published"] is False
    assert first["summary"]["workSamplesImported"] == 0
    second = client.post(
        "/api/admin/content/import/draft",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education", "dryRunHash": first["dryRunHash"], "idempotencyKey": "edu-005-1"},
    )
    assert second.status_code == 200
    listed = client.get("/api/admin/content?siteId=education&type=course", cookies={SESSION_COOKIE: session_id})
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 57
    public = client.get("/api/public/content/courses", headers=EDU)
    assert public.status_code == 200
    assert public.json()["items"] == []
    cms = client.get("/api/public/pages", params={"route": "/courses"}, headers=EDU)
    assert cms.status_code == 200
    assert "typed" not in cms.json()
    unpublished_detail = client.get("/api/public/pages", params={"route": "/courses/gen-101"}, headers=EDU)
    assert unpublished_detail.status_code == 404
    faculty = client.get("/api/public/pages", params={"route": "/faculty"}, headers=EDU)
    assert faculty.status_code == 404
    rows = client.app.state.content.list_entities()
    assert all(row["entity_type"] != "work" for row in rows)
    assert all("rag-demo" not in row["entity_id"] for row in rows)
    listed_item = listed.json()["items"][0]
    assert "payload" not in listed_item
    detail = client.get(f"/api/admin/content/{listed_item['entityId']}", cookies={SESSION_COOKIE: session_id})
    assert detail.status_code == 200
    assert detail.json()["previewPath"].startswith("/")
    rejected = client.post(
        f"/api/admin/content/{listed_item['entityId']}/submit",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": listed_item["editVersion"]},
    )
    assert rejected.status_code == 200
    back = client.post(
        f"/api/admin/content/{listed_item['entityId']}/reject",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": rejected.json()["editVersion"], "reason": "资料待补"},
    )
    assert back.status_code == 200
    archived = client.post(
        f"/api/admin/content/{listed_item['entityId']}/archive",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": back.json()["editVersion"]},
    )
    assert archived.status_code == 200
    assert archived.json()["state"] == "archived"


def test_editor_cannot_import_other_tenant_or_skip_csrf(settings):
    _app, editor, client, csrf = _admin(settings, "editor")
    denied = client.post(
        "/api/admin/content/import/validate",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={"siteId": "education"},
    )
    assert denied.status_code == 403
    _app, admin, client, csrf = _admin(settings, "platformadmin")
    missing = client.post(
        "/api/admin/content/import/validate",
        cookies={SESSION_COOKIE: admin},
        json={"siteId": "education"},
    )
    assert missing.status_code == 403
    reviewer_app, reviewer, _row, _sid = bind_session(settings, "reviewer")
    reviewer_client = TestClient(reviewer_app)
    reviewer_denied = reviewer_client.post(
        "/api/admin/content/import/draft",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(reviewer_app, reviewer)},
        json={"siteId": "education", "dryRunHash": catalog_hash(), "idempotencyKey": "nope"},
    )
    assert reviewer_denied.status_code == 403


def test_publish_pins_revision_and_keeps_legacy_direction_urls(settings):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, session_id, csrf)
    stale = client.post(
        "/api/admin/content/course-gen-101/submit",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": 99},
    )
    assert stale.status_code == 409
    editor_app, editor, _row, _sid = bind_session(settings, "editor")
    # editor is another tenant; publishing education must stay forbidden
    editor_publish = TestClient(editor_app).post(
        "/api/admin/sites/education/content/publish",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf_token(editor_app, editor)},
        json={"entityId": "course-gen-101", "expectedVersion": 1, "locale": "zh-CN"},
    )
    assert editor_publish.status_code == 403
    _publish_entity(client, session_id, csrf, "course-gen-101")
    page = client.get("/api/public/pages", params={"route": "/courses/gen-101"}, headers=EDU)
    assert page.status_code == 200
    typed = page.json()["typed"]
    assert typed["kind"] == "course"
    assert typed["item"]["consultOnly"] is True
    assert typed["item"]["payload"]["hours"] == 8
    assert len(typed["item"]["payload"]["modules"]) == 4
    listing = client.get("/api/public/pages", params={"route": "/courses"}, headers=EDU)
    assert listing.json()["typed"]["kind"] == "course_list"
    legacy = client.get("/api/public/pages", params={"route": "/courses/aigc-101"}, headers=EDU)
    assert legacy.status_code == 404
    assert client.get("/api/public/content/courses/aigc-101", headers=EDU).status_code == 404
    detail = client.get("/api/admin/content/course-gen-101", cookies={SESSION_COOKIE: session_id}).json()
    revised_payload = dict(detail["payload"])
    revised_payload["description"] = "共享课程更新后形成新草稿，不改已发布指针。"
    revised = client.post(
        "/api/admin/content/course-gen-101/revisions",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": detail["editVersion"], "payload": revised_payload},
    )
    assert revised.status_code == 200, revised.text
    still = client.get("/api/public/content/courses/gen-101", headers=EDU)
    assert still.status_code == 200
    assert still.json()["revision"] == 1
    assert still.json()["payload"]["description"] != revised_payload["description"]


def test_faculty_roles_have_no_invented_names(settings):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, session_id, csrf)
    _publish_entity(client, session_id, csrf, "faculty-role-engineering-mentor")
    _publish_entity(client, session_id, csrf, "faculty-role-ai-course-tutor")
    page = client.get("/api/public/pages", params={"route": "/faculty"}, headers=EDU)
    assert page.status_code == 200
    blob = json.dumps(page.json(), ensure_ascii=False)
    assert "师资安排待确认" in blob
    assert "AI" in blob
    for banned in ("张老师", "李教授", "avatar", "身份证"):
        assert banned not in blob
    role = client.get("/api/public/pages", params={"route": "/faculty/ai-course-tutor"}, headers=EDU)
    assert role.status_code == 200
    assert role.json()["typed"]["item"]["aiLabeled"] is True


def test_program_and_product_public_after_publish(settings):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, session_id, csrf)
    _publish_entity(client, session_id, csrf, "program-pr-22")
    _publish_entity(client, session_id, csrf, "product-ai-course")
    program = client.get("/api/public/pages", params={"route": "/programs/pr-22"}, headers=EDU)
    assert program.status_code == 200
    assert program.json()["typed"]["item"]["payload"]["courseSelection"] == "elective"
    product = client.get("/api/public/pages", params={"route": "/products/ai-course"}, headers=EDU)
    assert product.status_code == 200
    claims = product.json()["typed"]["item"]["payload"]["features"]
    assert claims and all(item["claimState"] == "planned" for item in claims)
    corporate = client.get("/api/public/pages", params={"route": "/products/ai-course"}, headers=CORP)
    assert corporate.status_code in {200, 404}


def test_content_ref_requires_pinned_published_revision(settings):
    _app, session_id, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, session_id, csrf)
    from tests.helpers import cms_cas

    rejected = client.post(
        "/api/admin/sites/education/draft",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={
            **cms_cas(client, session_id, site_id="education"),
            "route": "/about-005",
            "seo": {"title": "引用测试", "description": "未固定版本应拒绝"},
            "blocks": [{"id": "ref1", "type": "content_ref", "entityId": "course-gen-101"}],
            "schemaVersion": "portal.cms/v2",
        },
    )
    assert rejected.status_code in {400, 428}
    assert "pin required" in rejected.text
    saved = client.post(
        "/api/admin/sites/education/draft",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={
            **cms_cas(client, session_id, site_id="education"),
            "route": "/about-005",
            "seo": {"title": "引用测试", "description": "固定已发布 revision"},
            "blocks": [{"id": "ref1", "type": "content_ref", "entityId": "course-gen-101", "revision": 1, "title": "通识课"}],
            "schemaVersion": "portal.cms/v2",
        },
    )
    assert saved.status_code == 200, saved.text


def test_showcase_org_hall_and_profile_grant_recheck(settings, monkeypatch):
    monkeypatch.setenv("AI_PORTAL_SHOWCASE_ENABLED", "true")
    from ai_portal.config import load_settings
    from ai_portal.showcase_source import MemoryShowcaseSource, PublicProfileProjection
    from tests.test_innovation_ap01 import _projection

    loaded = load_settings()
    memory = MemoryShowcaseSource()
    memory.put(_projection())
    memory.put_profile(
        PublicProfileProjection(
            slug="demo-author",
            display_name="示例作者",
            headline="公开简介",
            work_slugs=("env-monitor",),
            works=({"title": "未授权作品", "summary": "不应出现", "category": "software", "role": "作者"},),
        )
    )
    app, alice, _row, _sid = bind_session(loaded, "alice")
    app.state.showcase_source = memory
    client = TestClient(app)
    created = client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf_token(app, alice)},
        json={"siteId": "corporate", "workId": "work-1", "revisionId": "rev-1", "slug": "env-monitor"},
    )
    listing = created.json()
    client.post(
        f"/api/workspace/works/{listing['listingId']}/submit",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf_token(app, alice)},
        json={"expectedEditVersion": listing["editVersion"]},
    )
    reviewer_app, reviewer, *_ = bind_session(loaded, "reviewer")
    reviewer_app.state.showcase_source = memory
    reviewer_client = TestClient(reviewer_app)
    submitted = reviewer_client.get("/api/admin/works", cookies={SESSION_COOKIE: reviewer}).json()["items"][0]
    approved = reviewer_client.post(
        f"/api/admin/works/{listing['listingId']}/approve",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(reviewer_app, reviewer)},
        json={"expectedEditVersion": submitted["editVersion"]},
    )
    published = reviewer_client.post(
        f"/api/admin/works/{listing['listingId']}/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(reviewer_app, reviewer)},
        json={"expectedEditVersion": approved.json()["editVersion"]},
    )
    assert published.status_code == 200, published.text
    public_app = create_portal_app(loaded)
    public_app.state.showcase_source = memory
    public_app.state.content.upsert_org_hall(slug="org-a-hall", site_id="corporate", tenant_id="demo-tenant-a", organization_id="org-a")
    public = TestClient(public_app)
    guessed = public.get("/api/public/orgs/other-org/works", headers=CORP)
    assert guessed.status_code == 404
    hall = public.get("/api/public/orgs/org-a-hall/works", headers=CORP)
    assert hall.status_code == 200
    assert hall.json()["items"]
    profile = public.get("/api/public/profiles/demo-author", headers=CORP)
    assert profile.status_code == 200
    assert profile.json()["career_works"] == []
    paged = public.get("/api/public/works", params={"limit": 1, "cursor": 0}, headers=CORP)
    assert paged.status_code == 200
    assert len(paged.json()["items"]) <= 1
