from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.db import connect
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from tests.helpers import bind_session, csrf_token, publish_reviewed

ROOT = Path(__file__).resolve().parents[1]
SITES = [
    "education",
    "ai-engineer",
    "college-talent",
    "enterprise-ai",
    "career-skills",
    "educator-ai",
    "global-education",
    "youth-ai",
]
TENANT = "demo-tenant-a"
ORG = "org-a"
LOCALE = "zh-CN"


def _seed_eight_sites(settings) -> None:
    create_auth_app(settings)
    create_portal_app(settings)
    conn = connect(settings.portal_db)
    try:
        for site_id in SITES:
            conn.execute(
                "INSERT INTO sites (site_id, tenant_id, slug, status, locale, theme, canonical_base, organization_id) "
                "VALUES (?, ?, ?, 'active', ?, 'brand', NULL, ?) "
                "ON CONFLICT(site_id) DO UPDATE SET tenant_id = excluded.tenant_id, organization_id = excluded.organization_id, status = 'active'",
                (site_id, TENANT, f"ops-{site_id}", LOCALE, ORG),
            )
            conn.execute(
                "INSERT OR IGNORE INTO site_domains (host, site_id, verified_at, is_primary, surface) VALUES (?, ?, '2026-12-29T00:00:00Z', 1, 'public')",
                (f"{site_id}.ops.test", site_id),
            )
        conn.commit()
    finally:
        conn.close()


def _course_payload(site_id: str, index: int) -> dict:
    slug = f"ops-{site_id}-course"
    return {
        "id": f"OPS-C{index:02d}",
        "slug": slug,
        "title": f"合成运营课程 {site_id}",
        "hours": 2,
        "description": f"{site_id} 合成课程初版说明",
        "audience": "合成运营测试",
        "prerequisites": "无",
        "modules": [{"id": "m1", "title": "合成章节", "hours": 2, "summary": "合成内容，不代表真实课程"}],
        "outcome": "完成合成练习",
        "acceptance": "提交合成说明",
        "evaluation": "合成评审",
        "aiTutorRole": "合成辅助答疑",
    }


def _program_payload(site_id: str, index: int, course_id: str) -> dict:
    return {
        "id": f"OPS-P{index:02d}",
        "slug": f"ops-{site_id}-program",
        "title": f"合成培养方案 {site_id}",
        "audience": "合成运营测试",
        "hours": 2,
        "courseRefs": [course_id],
        "courseSelection": "required",
        "prerequisites": "无",
        "outcome": "完成合成方案",
    }


def _post(client: TestClient, sid: str, csrf: str, url: str, body: dict | None = None):
    return client.post(url, cookies={SESSION_COOKIE: sid}, headers={"X-CSRF-Token": csrf}, json=body or {})


def test_006a_eight_site_sixteen_operations_and_batch_precheck(settings):
    _seed_eight_sites(settings)
    editor_app, editor_sid, editor_row, _ = bind_session(settings, "editor")
    reviewer_app, reviewer_sid, reviewer_row, _ = bind_session(settings, "reviewer")
    editor = TestClient(editor_app)
    reviewer = TestClient(reviewer_app)
    editor_csrf = csrf_token(editor_app, editor_sid)
    reviewer_csrf = csrf_token(reviewer_app, reviewer_sid)
    assert "site_editor" in editor_row["roles"]
    assert "site_reviewer" in reviewer_row["roles"]
    assert editor_row["subject_id"] != reviewer_row["subject_id"]

    records = []
    for index, site_id in enumerate(SITES, start=1):
        host = {"Host": f"{site_id}.ops.test"}
        course = _course_payload(site_id, index)
        program = _program_payload(site_id, index, course["id"])
        for kind, payload, route_kind in (
            ("course", course, "courses"),
            ("program", program, "programs"),
        ):
            started = time.perf_counter()
            errors: list[str] = []
            created = _post(editor, editor_sid, editor_csrf, "/api/admin/content", {"type": kind, "siteId": site_id, "payload": payload})
            assert created.status_code == 200, created.text
            entity_id = created.json()["entityId"]
            binding = _post(
                editor, editor_sid, editor_csrf, f"/api/admin/sites/{site_id}/content/bind",
                {"entityId": entity_id, "locale": LOCALE, "pinnedRevision": 1, "slug": payload["slug"]},
            )
            assert binding.status_code == 200, binding.text
            binding_version = binding.json()["edit_version"]
            preview = _post(
                editor, editor_sid, editor_csrf, f"/api/admin/sites/{site_id}/content/{entity_id}/preview",
                {"locale": LOCALE, "revision": 1, "bindingVersion": binding_version},
            )
            assert preview.status_code == 200, preview.text
            preview_read = editor.get(f"/api/admin/content-preview/{preview.json()['handle']}", cookies={SESSION_COOKIE: editor_sid})
            assert preview_read.status_code == 200 and preview_read.json()["draft"] is True and preview_read.json()["page"]["typed"]["draft"] is True
            preview_ok = preview_read.status_code == 200
            detail = editor.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: editor_sid}).json()
            submitted = _post(editor, editor_sid, editor_csrf, f"/api/admin/content/{entity_id}/submit", {"expectedEditVersion": detail["editVersion"]})
            assert submitted.status_code == 200, submitted.text
            approved = _post(reviewer, reviewer_sid, reviewer_csrf, f"/api/admin/content/{entity_id}/approve", {"expectedEditVersion": submitted.json()["editVersion"]})
            assert approved.status_code == 200, approved.text
            published = publish_reviewed(reviewer, reviewer_sid, reviewer_csrf, site_id, entity_id, LOCALE)
            assert published.status_code == 200, published.text
            release_id = published.json().get("currentReleaseId") or published.json().get("releaseId")
            public = editor.get(f"/api/public/content/{route_kind}/{payload['slug']}", headers=host)
            assert public.status_code == 200, public.text
            public_check = public.json()["payload"]["title"] == payload["title"]

            # Second revision, publish, then roll back to revision 1 and verify public projection follows.
            current_detail = editor.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: editor_sid}).json()
            revised = _post(
                editor, editor_sid, editor_csrf, f"/api/admin/content/{entity_id}/revisions",
                {"expectedEditVersion": current_detail["editVersion"], "payload": {**payload, "title": payload["title"] + "（修订）"}},
            )
            assert revised.status_code == 200, revised.text
            detail2 = editor.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: editor_sid}).json()
            submitted2 = _post(editor, editor_sid, editor_csrf, f"/api/admin/content/{entity_id}/submit", {"expectedEditVersion": detail2["editVersion"]})
            assert submitted2.status_code == 200, submitted2.text
            approved2 = _post(reviewer, reviewer_sid, reviewer_csrf, f"/api/admin/content/{entity_id}/approve", {"expectedEditVersion": submitted2.json()["editVersion"]})
            assert approved2.status_code == 200, approved2.text
            binding2 = next(
                item for item in editor.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: editor_sid}).json()["bindings"] if item["site_id"] == site_id
            )
            rebound = _post(
                editor, editor_sid, editor_csrf, f"/api/admin/sites/{site_id}/content/bind",
                {"entityId": entity_id, "locale": LOCALE, "pinnedRevision": 2, "slug": payload["slug"], "expectedVersion": binding2["edit_version"]},
            )
            assert rebound.status_code == 200, rebound.text
            published2 = publish_reviewed(reviewer, reviewer_sid, reviewer_csrf, site_id, entity_id, LOCALE)
            assert published2.status_code == 200, published2.text
            after_publish = editor.get(f"/api/public/content/{route_kind}/{payload['slug']}", headers=host)
            assert after_publish.status_code == 200 and after_publish.json()["revision"] == 2
            current_binding = next(
                item for item in editor.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: editor_sid}).json()["bindings"] if item["site_id"] == site_id
            )
            rolled = _post(
                reviewer, reviewer_sid, reviewer_csrf, f"/api/admin/sites/{site_id}/content/rollback",
                {"entityId": entity_id, "locale": LOCALE, "revision": 1, "expectedVersion": current_binding["edit_version"]},
            )
            assert rolled.status_code == 200, rolled.text
            after_rollback = editor.get(f"/api/public/content/{route_kind}/{payload['slug']}", headers=host)
            rollback_check = after_rollback.status_code == 200 and after_rollback.json()["revision"] == 1 and after_rollback.json()["payload"]["title"] == payload["title"]
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            records.append(
                {
                    "siteId": site_id,
                    "contentType": kind,
                    "entityId": entity_id,
                    "beforeRevision": 1,
                    "afterRevision": 2,
                    "editorRole": "site_editor",
                    "reviewerRole": "site_reviewer",
                    "previewCheck": preview_ok,
                    "releaseId": release_id,
                    "publicCheck": public_check,
                    "rollbackCheck": rollback_check,
                    "duration": duration_ms,
                    "errors": errors,
                    "feedback": "synthetic fixture workflow",
                    "evidenceRef": "tests/test_006a_ops.py::test_006a_eight_site_sixteen_operations_and_batch_precheck",
                }
            )
    assert len(records) == 16
    assert {(row["siteId"], row["contentType"]) for row in records} == {(site, kind) for site in SITES for kind in ("course", "program")}
    required = {
        "siteId", "contentType", "entityId", "beforeRevision", "afterRevision", "editorRole", "reviewerRole",
        "previewCheck", "releaseId", "publicCheck", "rollbackCheck", "duration", "errors", "feedback", "evidenceRef",
    }
    assert all(required <= set(row) for row in records)
    assert all(not row["errors"] for row in records)
    assert all(row["previewCheck"] and row["publicCheck"] and row["rollbackCheck"] and row["releaseId"] for row in records)
    summary = {
        "mode": "TEST_FIXTURE_ONLY",
        "productionActivation": False,
        "testedSha": None,
        "sites": len(SITES),
        "operations": len(records),
        "records": records,
    }
    out = ROOT / "evidence" / "006a-multisite-ops.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    # Batch draft precheck: per-row validation, no writes, and batch publish is forbidden.
    before = editor.get("/api/admin/content", params={"siteId": "education"}, cookies={SESSION_COOKIE: editor_sid}).json()["items"]
    precheck = _post(
        editor, editor_sid, editor_csrf, "/api/admin/sites/education/content/batch-precheck",
        {
            "locale": LOCALE,
            "items": [
                {"type": "course", "payload": _course_payload("education", 90) | {"slug": "precheck-ok", "id": "PRE-OK"}},
                {"type": "course", "payload": {"slug": "bad", "id": "PRE-BAD", "title": "缺少章节"}},
                {"type": "unknown", "payload": {}},
                {"type": "course", "payload": _course_payload("education", 91) | {"slug": "precheck-ok", "id": "PRE-DUP"}},
            ],
        },
    )
    assert precheck.status_code == 200, precheck.text
    body = precheck.json()
    assert body["publishAllowed"] is False and body["ok"] is False
    rows = body["items"]
    assert rows[0]["ok"] is True and rows[0]["errors"] == []
    assert rows[1]["ok"] is False and rows[1]["errors"]
    assert rows[2]["ok"] is False and rows[2]["errors"]
    assert rows[3]["ok"] is False and any("duplicate" in err["message"] for err in rows[3]["errors"])
    after = editor.get("/api/admin/content", params={"siteId": "education"}, cookies={SESSION_COOKIE: editor_sid}).json()["items"]
    assert len(after) == len(before)
    forbidden = _post(editor, editor_sid, editor_csrf, "/api/admin/sites/education/content/batch-precheck", {"publish": True, "items": [{"type": "course", "payload": _course_payload("education", 92)}]})
    assert forbidden.status_code == 400
    forbidden_mode = _post(editor, editor_sid, editor_csrf, "/api/admin/sites/education/content/batch-precheck", {"mode": "publish", "items": [{"type": "course", "payload": _course_payload("education", 92)}]})
    assert forbidden_mode.status_code == 400
    reviewer_denied = _post(reviewer, reviewer_sid, reviewer_csrf, "/api/admin/sites/education/content/batch-precheck", {"items": [{"type": "course", "payload": _course_payload("education", 93)}]})
    assert reviewer_denied.status_code == 403
