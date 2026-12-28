from __future__ import annotations

import logging

from ai_portal.content_store import verified_claims_unchanged as _verified_claims_unchanged
from ai_portal.log_redact import AccessLogRedactFilter, redact_target
from ai_portal.portal_app import SESSION_COOKIE
from tests.helpers import publish_reviewed
from tests.test_005 import _admin, _import_education
from tests.test_005r1 import COURSE
from tests.test_005r2 import FACULTY, _binding, _create_approved, _post

HANDLE = "eyJzIjoiYWJjIiwiZXhwIjoxfQ." + "a" * 64


# --- R3-01 publish alignment ------------------------------------------------------------------


def test_bind_overwrite_requires_expected_version(settings):
    _app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", COURSE, "gen-101")
    binding = _binding(client, sid, entity_id)
    blind = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": entity_id, "pinnedRevision": 1, "slug": "gen-101-x", "locale": "zh-CN"})
    assert blind.status_code == 409
    assert _binding(client, sid, entity_id)["slug"] == "gen-101"
    explicit = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": entity_id, "pinnedRevision": 1, "slug": "gen-101-x", "locale": "zh-CN", "expectedVersion": binding["edit_version"]},
    )
    assert explicit.status_code == 200, explicit.text
    other_locale = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": entity_id, "pinnedRevision": 1, "slug": "gen-101-en", "locale": "en-US"})
    assert other_locale.status_code == 200, other_locale.text


def test_binding_rows_expose_current_release_and_long_diffs_carry_full_values(settings):
    _app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", COURSE, "gen-101")
    assert _binding(client, sid, entity_id)["currentReleaseId"] is None
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    binding = _binding(client, sid, entity_id)
    assert binding["currentReleaseId"]
    long_text = "长" * 600
    _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": entity_id, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": binding["edit_version"], "override": {"description": long_text}},
    )
    candidate = client.get(f"/api/admin/sites/education/content/{entity_id}/candidate", cookies={SESSION_COOKIE: sid}).json()
    assert candidate["currentRelease"]["releaseId"] == binding["currentReleaseId"]
    change = next(item for item in candidate["diff"] if item["field"] == "binding.override")
    assert change["truncated"] is True
    assert change["afterFull"] == {"description": long_text}
    assert all("afterFull" not in item for item in candidate["diff"] if not item["truncated"])


# --- R3-04 source-owned facts are read-only in the studio ------------------------------------


def test_product_registry_and_verified_claims_are_locked(settings):
    _app, sid, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, sid, csrf)
    detail = client.get("/api/admin/content/product-ai-course", cookies={SESSION_COOKIE: sid}).json()
    assert {"registryRef", "sourceRegistryId", "capabilityClaimsState"} <= set(detail["sourceLocked"])
    url = f"/api/admin/content/{detail['entityId']}/revisions"
    registry = _post(client, sid, csrf, url, {"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], "registryRef": "forged"}})
    assert registry.status_code == 422
    claims = _post(client, sid, csrf, url, {"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], "capabilityClaimsState": "verified"}})
    assert claims.status_code == 422
    minted = {**detail["payload"], "features": [{"text": "自证能力", "claimState": "verified", "proofRef": "proof-x"}]}
    assert _post(client, sid, csrf, url, {"expectedEditVersion": detail["editVersion"], "payload": minted}).status_code == 422
    marketing = _post(client, sid, csrf, url, {"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], "summary": "运营可改的产品摘要"}})
    assert marketing.status_code == 200, marketing.text


def test_verified_claims_may_only_be_carried_forward():
    current = {"features": [{"text": "A", "claimState": "verified", "proofRef": "p1"}, {"text": "B", "claimState": "planned"}]}
    assert _verified_claims_unchanged("product", {"features": [{"text": "A", "claimState": "verified", "proofRef": "p1"}]}, current)
    assert not _verified_claims_unchanged("product", {"features": [{"text": "A2", "claimState": "verified", "proofRef": "p1"}]}, current)
    assert not _verified_claims_unchanged("product", {"features": [{"text": "A", "claimState": "verified", "proofRef": "p2"}]}, current)
    duplicated = {"features": [{"text": "A", "claimState": "verified", "proofRef": "p1"}] * 2}
    assert not _verified_claims_unchanged("product", duplicated, current)
    assert not _verified_claims_unchanged("course", {"features": current["features"]}, current)


def test_faculty_source_facts_are_read_only(settings):
    _app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "faculty_profile", FACULTY, "mentor-r2")
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    assert {"publicDisplayName", "verifiedCredentialClaims", "kind", "subjectRef"} <= set(detail["sourceLocked"])
    url = f"/api/admin/content/{entity_id}/revisions"
    for field, forged in (("publicDisplayName", "冒名"), ("verifiedCredentialClaims", ["教授"]), ("kind", "ai"), ("scope", ["corporate"])):
        response = _post(client, sid, csrf, url, {"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], field: forged}})
        assert response.status_code == 422, field
    bio = _post(client, sid, csrf, url, {"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], "approvedBio": "运营修订后的简介"}})
    assert bio.status_code == 200, bio.text


# --- R3-02 private preview for every typed entity --------------------------------------------

PROJECT = {
    "id": "PRJ-R3", "slug": "prj-r3", "title": "项目模板", "brief": "项目说明", "courseRefs": ["GEN-101"],
    "taskSteps": ["拆解任务", "交付成果"], "deliverables": "报告", "rubric": [{"criterion": "完整", "description": "覆盖任务"}],
}


def _approve(client, sid, csrf, entity_id):
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    submitted = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/submit", {"expectedEditVersion": detail["editVersion"]})
    assert submitted.status_code == 200, submitted.text
    approved = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/approve", {"expectedEditVersion": submitted.json()["editVersion"]})
    assert approved.status_code == 200, approved.text
    return approved.json()["revision"]


def test_private_preview_covers_all_six_types_and_expires(settings, monkeypatch):
    _app, sid, client, csrf = _admin(settings, "platformadmin")
    _import_education(client, sid, csrf)
    entities = {}
    for entity_type in ("course", "program", "product", "faculty_role"):
        listed = client.get("/api/admin/content", params={"type": entity_type, "siteId": "education", "locale": "zh-CN", "limit": 1}, cookies={SESSION_COOKIE: sid}).json()
        entities[entity_type] = listed["items"][0]["entityId"]
        _approve(client, sid, csrf, entities[entity_type])
    entities["faculty_profile"] = _create_approved(client, sid, csrf, "education", "faculty_profile", FACULTY, "mentor-r2")
    entities["project_template"] = _create_approved(client, sid, csrf, "education", "project_template", PROJECT, "prj-r3")
    handles = {}
    for entity_type, entity_id in entities.items():
        binding = _binding(client, sid, entity_id)
        created = _post(client, sid, csrf, f"/api/admin/sites/education/content/{entity_id}/preview", {"locale": "zh-CN", "revision": binding["pinned_revision"], "bindingVersion": binding["edit_version"]})
        assert created.status_code == 200, (entity_type, created.text)
        handle = created.json()["handle"]
        preview = client.get(f"/api/admin/content-preview/{handle}", cookies={SESSION_COOKIE: sid})
        assert preview.status_code == 200, (entity_type, preview.text)
        assert preview.headers["cache-control"] == "private, no-store", entity_type
        assert preview.headers["x-robots-tag"] == "noindex, nofollow", entity_type
        body = preview.json()
        assert body["draft"] is True and body["page"]["typed"]["draft"] is True, entity_type
        assert body["page"]["typed"]["kind"] and body["page"]["typed"]["item"]["entityId"] == entity_id, entity_type
        assert all(action.get("disabled") for block in body["page"]["blocks"] for action in block.get("actions") or []), entity_type
        handles[entity_type] = handle
    import ai_portal.content_routes as routes

    real_time = routes.time.time
    monkeypatch.setattr(routes.time, "time", lambda: real_time() + routes.PREVIEW_TTL_SECONDS + 5)
    assert client.get(f"/api/admin/content-preview/{handles['course']}", cookies={SESSION_COOKIE: sid}).status_code == 404


# --- R3-02 preview handle never reaches access logs ------------------------------------------


def test_access_log_redacts_preview_handle_and_query():
    assert redact_target(f"/api/admin/content-preview/{HANDLE}") == "/api/admin/content-preview/[redacted]"
    assert redact_target("/api/public/pages?route=/x&token=secret") == "/api/public/pages"
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1", "GET", f"/api/admin/content-preview/{HANDLE}?x=1", "1.1", 200), None,
    )
    assert AccessLogRedactFilter().filter(record) is True
    assert HANDLE not in record.getMessage() and "[redacted]" in record.getMessage()
