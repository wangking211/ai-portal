from __future__ import annotations

from fastapi.testclient import TestClient

from ai_portal.portal_app import SESSION_COOKIE
from tests.helpers import publish_reviewed
from tests.test_005 import EDU, _admin
from tests.test_005r1 import COURSE
from tests.test_005r2 import _binding, _create_approved, _post

CORP = {"Host": "www.example.test"}
CONSULT = "/api/public/consult/recommendations"


def _course(index: int, *, hours: int = 4, audience: str = "内部") -> dict:
    return {
        **COURSE,
        "id": f"CONSULT-C{index}",
        "slug": f"consult-ai-data-{index}",
        "title": f"AI data 合成课程 {index}",
        "description": "AI data 合成课程说明，用于匿名咨询推荐测试",
        "hours": hours,
        "audience": audience,
        "modules": [{"id": "m1", "title": "AI data 基础", "hours": hours, "summary": "合成章节"}],
    }


def _publish(client: TestClient, sid: str, csrf: str, site_id: str, entity_id: str):
    binding = _binding(client, sid, entity_id, site_id=site_id)
    _post(
        client, sid, csrf, f"/api/admin/sites/{site_id}/content/bind",
        {"entityId": entity_id, "pinnedRevision": 1, "slug": _binding_slug(client, sid, entity_id), "locale": "zh-CN", "expectedVersion": binding["edit_version"]},
    )
    response = publish_reviewed(client, sid, csrf, site_id, entity_id)
    assert response.status_code == 200, response.text


def _binding_slug(client: TestClient, sid: str, entity_id: str) -> str:
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    return detail["payload"]["slug"]


def test_006a_r1_public_consultation_published_only_no_contact_and_host_scope(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    published_ids = []
    for index, hours in ((1, 4), (2, 4), (3, 6), (4, 8)):
        entity_id = _create_approved(client, sid, csrf, "education", "course", _course(index, hours=hours), f"consult-ai-data-{index}")
        _publish(client, sid, csrf, "education", entity_id)
        published_ids.append(entity_id)
    # An approved-but-unpublished course (smaller hours) must never appear.
    draft_id = _create_approved(client, sid, csrf, "education", "course", _course(9, hours=1), "consult-ai-data-9")
    assert draft_id
    # A published course on another site must never leak across hosts.
    other_site = _create_approved(client, sid, csrf, "corporate", "course", _course(10, hours=1), "consult-ai-data-10")
    _publish(client, sid, csrf, "corporate", other_site)

    response = client.post(
        CONSULT,
        headers=EDU,
        json={"goal": "AI data", "audience": "内部", "availableHours": 10, "siteId": "corporate", "locale": "en-US", "tenantId": "other"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["siteId"] == "education" and body["locale"] == "zh-CN"
    assert body["consultOnly"] is True and body["requiresContact"] is False and body["uncertain"] is False
    assert body["ruleVersion"].startswith("portal-fallback-v1:education:zh-CN")
    assert len(body["candidates"]) == 3
    ids = [item["entityId"] for item in body["candidates"]]
    assert draft_id not in ids and other_site not in ids and len(set(ids)) == 3
    for item in body["candidates"]:
        assert set(item) >= {"entityId", "revision", "title", "reason", "sourceRef", "publicPath"}
        assert item["revision"] == 1
        assert item["sourceRef"] == f"portal-content:{item['entityId']}@1"
        assert item["publicPath"].startswith("/courses/consult-ai-data-")
    assert "receiptToken" not in body and "leadId" not in body
    assert all("contact" not in item for item in body["candidates"])

    # Hours limit excludes too-long candidates; no fit falls back to consultOnly with no candidates.
    limited = client.post(CONSULT, headers=EDU, json={"goal": "AI data", "audience": "内部", "availableHours": 2})
    assert limited.status_code == 200
    assert limited.json()["uncertain"] is True and limited.json()["candidates"] == []
    assert limited.json()["message"] == "不确定，建议咨询" and limited.json()["consultOnly"] is True

    # Unsafe fee/admission promises degrade without inventing prices or admissions.
    unsafe = client.post(CONSULT, headers=EDU, json={"goal": "学费多少钱 保证录取", "audience": "内部"})
    assert unsafe.status_code == 200
    assert unsafe.json()["consultOnly"] is True and unsafe.json()["uncertain"] is True and unsafe.json()["candidates"] == []
    assert "不确定，建议咨询" in unsafe.json()["message"]

    # Validation errors.
    assert client.post(CONSULT, headers=EDU, json={}).status_code == 422
    assert client.post(CONSULT, headers=EDU, json={"goal": "AI data", "availableHours": "many"}).status_code == 422
    # Unknown host stays 404.
    assert client.post(CONSULT, headers={"Host": "unknown.example.test"}, json={"goal": "AI data"}).status_code == 404


def test_006a_r1_public_consultation_degrades_when_content_source_unavailable(settings, monkeypatch):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", _course(1, hours=4), "consult-ai-data-1")
    _publish(client, sid, csrf, "education", entity_id)

    def unavailable(*args, **kwargs):
        raise RuntimeError("published projection unavailable")

    monkeypatch.setattr(app.state.content, "published_bindings", unavailable)
    response = client.post(CONSULT, headers=EDU, json={"goal": "AI data", "audience": "内部"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["consultOnly"] is True and body["requiresContact"] is False
    assert body["uncertain"] is True and body["candidates"] == [] and body["degraded"] is True
    assert body["message"] == "不确定，建议咨询"
