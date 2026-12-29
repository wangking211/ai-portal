from __future__ import annotations

from fastapi.testclient import TestClient

from ai_portal.content_registry import CONTENT_TYPES, registry_snapshot, type_definition
from ai_portal.content_types import ENTITY_TYPES
from ai_portal.portal_app import SESSION_COOKIE
from tests.helpers import publish_reviewed
from tests.test_005 import EDU, _admin
from tests.test_005r1 import COURSE
from tests.test_005r2 import _binding, _create_approved, _post

FAQ = {
    "id": "FAQ-R3-1",
    "slug": "r3-faq-1",
    "question": "合成 FAQ：课程如何咨询？",
    "approvedAnswer": "请通过咨询表单提交，具体开班与费用以授权源为准。",
    "sourceRefs": [{"sourceId": "AICourse", "revision": "rev-1", "publicUrl": "https://source.example.invalid/courses/gen-101"}],
    "approvedAt": "2026-01-01T00:00:00Z",
    "expiry": "2099-01-01T00:00:00Z",
    "reviewStatus": "approved",
}
EXPIRED_FAQ = {
    **FAQ,
    "id": "FAQ-R3-2",
    "slug": "r3-faq-expired",
    "approvedAt": "2020-01-01T00:00:00Z",
    "expiry": "2021-01-01T00:00:00Z",
}


def _publish(client: TestClient, sid: str, csrf: str, site_id: str, entity_id: str, slug: str):
    binding = _binding(client, sid, entity_id, site_id=site_id)
    bound = _post(
        client, sid, csrf, f"/api/admin/sites/{site_id}/content/bind",
        {"entityId": entity_id, "pinnedRevision": 1, "slug": slug, "locale": "zh-CN", "expectedVersion": binding["edit_version"]},
    )
    assert bound.status_code == 200, bound.text
    published = publish_reviewed(client, sid, csrf, site_id, entity_id)
    assert published.status_code == 200, published.text


def test_006a_r3_content_registry_metadata_and_admin_types_api(settings):
    assert set(CONTENT_TYPES) == set(ENTITY_TYPES)
    assert {"faq", "consult_rule"} <= set(CONTENT_TYPES)
    snapshot = registry_snapshot()
    assert {item["type"] for item in snapshot} == set(ENTITY_TYPES)
    for item in snapshot:
        assert item["schemaVersion"] == "portal.content/v1"
        assert isinstance(item["overrides"], list)
        assert item["label"]
    assert type_definition("faq")["publicPath"] == "/faq/{slug}"
    assert type_definition("consult_rule")["publicPath"] is None
    assert type_definition("course")["overrides"] == ["audience", "description"]
    assert type_definition("faq")["overrides"] == []

    app, sid, client, _csrf = _admin(settings, "platformadmin")
    response = client.get("/api/admin/content/types", cookies={SESSION_COOKIE: sid})
    assert response.status_code == 200
    body = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert {item["type"] for item in body["items"]} == set(ENTITY_TYPES)
    assert next(item for item in body["items"] if item["type"] == "faq")["publicPath"] == "/faq/{slug}"
    # Anonymous access is rejected.
    assert TestClient(app).get("/api/admin/content/types").status_code in {401, 403}


def test_006a_r3_faq_uses_existing_content_envelope_and_expiry_visibility(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    faq_id = _create_approved(client, sid, csrf, "education", "faq", FAQ, "r3-faq-1")
    _publish(client, sid, csrf, "education", faq_id, "r3-faq-1")
    expired_id = _create_approved(client, sid, csrf, "education", "faq", EXPIRED_FAQ, "r3-faq-expired")
    _publish(client, sid, csrf, "education", expired_id, "r3-faq-expired")

    listed = client.get("/api/public/content/faqs", headers=EDU)
    assert listed.status_code == 200, listed.text
    ids = [item["entityId"] for item in listed.json()["items"]]
    assert faq_id in ids and expired_id not in ids
    item = next(entry for entry in listed.json()["items"] if entry["entityId"] == faq_id)
    assert item["payload"]["question"] == FAQ["question"]
    assert item["payload"]["sourceRefs"][0]["sourceId"] == "AICourse"
    assert client.get("/api/public/content/faqs/r3-faq-1", headers=EDU).status_code == 200
    assert client.get("/api/public/content/faqs/r3-faq-expired", headers=EDU).status_code == 404

    page = client.get("/api/public/pages", params={"route": "/faq"}, headers=EDU)
    assert page.status_code == 200
    assert page.json()["typed"]["kind"] == "faq_list"
    assert [entry["slug"] for entry in page.json()["typed"]["items"]] == ["r3-faq-1"]
    detail = client.get("/api/public/pages", params={"route": "/faq/r3-faq-1"}, headers=EDU)
    assert detail.status_code == 200 and detail.json()["typed"]["kind"] == "faq"

    # Validation fails closed for missing source citations and missing expiry.
    bad = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "faq", "payload": {k: v for k, v in FAQ.items() if k != "sourceRefs"} | {"slug": "r3-faq-bad", "id": "FAQ-BAD"}})
    assert bad.status_code == 422
    bad_expiry = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "faq", "payload": {**FAQ, "slug": "r3-faq-bad2", "id": "FAQ-BAD2", "expiry": "2025-01-01T00:00:00Z"}})
    assert bad_expiry.status_code == 422


def test_006a_r3_consult_rule_published_in_envelope_drives_public_consult(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    course_payload = {
        **COURSE,
        "id": "R3-C1",
        "slug": "r3-ai-data",
        "title": "AI data 合成课程",
        "description": "AI data 合成说明",
        "audience": "内部",
        "hours": 4,
        "modules": [{"id": "m1", "title": "AI data 基础", "hours": 4, "summary": "合成章节"}],
    }
    course_id = _create_approved(client, sid, csrf, "education", "course", course_payload, "r3-ai-data")
    _publish(client, sid, csrf, "education", course_id, "r3-ai-data")

    rule_payload = {
        "id": "RULE-R3-1",
        "slug": "r3-rule-1",
        "title": "R3 合成咨询规则",
        "version": "r3-rule-v2",
        "audience": ["内部"],
        "goal": "AI data",
        "prerequisites": [],
        "publishedEntityRefs": [{"entityId": course_id, "revision": 1}],
        "exclusions": [],
    }
    rule_id = _create_approved(client, sid, csrf, "education", "consult_rule", rule_payload, "r3-rule-1")
    _publish(client, sid, csrf, "education", rule_id, "r3-rule-1")

    response = client.post(
        "/api/public/consult/recommendations",
        headers=EDU,
        json={"goal": "AI data", "audience": "内部", "availableHours": 10, "siteId": "corporate"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ruleSource"] == "published-content"
    assert body["ruleVersion"] == "r3-rule-v2"
    assert body["consultOnly"] is True and body["requiresContact"] is False
    assert [item["entityId"] for item in body["candidates"]] == [course_id]
    assert body["candidates"][0]["revision"] == 1
    assert body["candidates"][0]["publicPath"] == "/courses/r3-ai-data"
    # The rule is not exposed through public content APIs.
    assert client.get("/api/public/content/consult_rules", headers=EDU).status_code == 404
    assert client.get("/api/public/content/consult_rules/r3-rule-1", headers=EDU).status_code == 404
    # Invalid rule payloads are rejected by the existing content validator.
    bad = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "consult_rule", "payload": {"id": "RULE-BAD", "slug": "r3-rule-bad", "version": "v1", "audience": ["内部"]}})
    assert bad.status_code == 422
