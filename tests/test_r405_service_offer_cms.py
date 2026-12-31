from __future__ import annotations

from pathlib import Path

import pytest

from ai_portal.content_authz import public_payload
from ai_portal.content_types import validate_typed_payload
from tests.helpers import publish_reviewed
from tests.test_005 import CORP, EDU, _admin
from tests.test_005r2 import _binding, _create_approved, _post

OFFER = {
    "id": "OFFER-R405-01",
    "slug": "ai-developer-8w",
    "title": "AI 应用开发工程师入门（配置样例）",
    "summary": "面向成人学习者的配置型服务详情样例；价格与开通以官方渠道为准。",
    "audience": "大学生 / 职校学习者（成人）",
    "durationText": "8 周",
    "format": "课程学习 + 项目辅导",
    "outcomes": ["完成一个可运行的小应用", "形成技术说明与演示材料"],
    "learningPath": [
        {"stage": "第 1-2 周", "title": "基础与边界", "summary": "理解生成式 AI 与工作流基础。"},
        {"stage": "第 3-6 周", "title": "项目实践", "summary": "完成 API、知识库与 Agent 小项目。"},
    ],
    "modules": [
        {"title": "AI 基础与负责任使用", "summary": "能力边界、安全测试与工作流。"},
        {"title": "Python 与开发工具", "summary": "环境、数据结构与 API 基础。"},
    ],
    "deliverables": ["可运行原型", "项目演示与复盘说明"],
    "serviceComponents": [
        {"product": "aicourse", "componentType": "course_package", "title": "课程包", "summary": "课程内容与学习任务。"},
        {"product": "deeptutor", "componentType": "tutoring", "title": "项目辅导", "summary": "项目实践阶段的学习辅导。"},
    ],
    "prerequisites": "零基础可入门，具备基本电脑操作能力。",
    "consultHref": "/contact",
    "offerRef": "AC-OFFER-R405-01",
    "offerVersion": "v1",
}


def test_service_offer_validation_forbids_price_order_and_entitlement_fields():
    cleaned = validate_typed_payload("service_offer", OFFER)
    assert cleaned["purchaseMode"] == "consult_only"
    assert cleaned["serviceComponents"][0]["product"] == "aicourse"
    assert cleaned["offerRef"] == "AC-OFFER-R405-01"
    public = public_payload("service_offer", cleaned)
    assert public["title"] == OFFER["title"]
    assert "offerRef" not in public and "offerVersion" not in public
    assert public["learningPath"][0]["title"] == "基础与边界"
    assert "price" not in public and "orderId" not in public

    for forbidden in (
        {"price": 1999},
        {"amount": "1999.00"},
        {"currency": "CNY"},
        {"orderId": "ORD-1"},
        {"checkoutUrl": "https://pay.example/checkout"},
        {"entitlement": "aicourse.access"},
        {"purchaseMode": "direct"},
    ):
        with pytest.raises(ValueError):
            validate_typed_payload("service_offer", {**OFFER, **forbidden})
    with pytest.raises(ValueError):
        validate_typed_payload("service_offer", {**OFFER, "purchaseMode": "paid"})
    with pytest.raises(ValueError):
        validate_typed_payload("service_offer", {**OFFER, "consultHref": "https://evil.example/apply"})
    with pytest.raises(ValueError):
        validate_typed_payload("service_offer", {**OFFER, "offerVersion": "v2", "offerRef": ""})
    with pytest.raises(ValueError):
        validate_typed_payload("service_offer", {**OFFER, "serviceComponents": [{**OFFER["serviceComponents"][0], "price": 1}]})


def test_service_offer_admin_publish_public_projection_and_site_isolation(settings):
    _app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "service_offer", OFFER, OFFER["slug"])
    binding = _binding(client, sid, entity_id)
    bound = _post(
        client,
        sid,
        csrf,
        "/api/admin/sites/education/content/bind",
        {"entityId": entity_id, "pinnedRevision": 1, "slug": OFFER["slug"], "locale": "zh-CN", "expectedVersion": binding["edit_version"]},
    )
    assert bound.status_code == 200, bound.text
    published = publish_reviewed(client, sid, csrf, "education", entity_id)
    assert published.status_code == 200, published.text

    detail = client.get("/api/public/pages", params={"route": f"/services/{OFFER['slug']}"}, headers=EDU)
    assert detail.status_code == 200, detail.text
    typed = detail.json()["typed"]
    assert typed["kind"] == "service_offer"
    payload = typed["item"]["payload"]
    assert payload["purchaseMode"] == "consult_only"
    assert payload["serviceComponents"][0]["componentType"] == "course_package"
    assert "offerRef" not in payload and "price" not in payload and "orderId" not in payload
    assert typed["item"]["consultOnly"] is True

    listing = client.get("/api/public/pages", params={"route": "/services"}, headers=EDU)
    assert listing.status_code == 200, listing.text
    assert listing.json()["typed"]["kind"] == "service_offer_list"
    assert [item["slug"] for item in listing.json()["typed"]["items"]] == [OFFER["slug"]]

    api_list = client.get("/api/public/content/services", headers=EDU)
    assert api_list.status_code == 200, api_list.text
    assert [item["entityId"] for item in api_list.json()["items"]] == [entity_id]
    api_detail = client.get(f"/api/public/content/services/{OFFER['slug']}", headers=EDU)
    assert api_detail.status_code == 200
    assert api_detail.json()["payload"]["title"] == OFFER["title"]
    assert "offerRef" not in api_detail.json()["payload"]

    # Same content bound only to education must not leak on another site.
    other_site = client.get("/api/public/pages", params={"route": f"/services/{OFFER['slug']}"}, headers=CORP)
    assert other_site.status_code == 404
    assert client.get("/api/public/content/services", headers=CORP).json()["items"] == []

    # Price/order fields are rejected at the admin API boundary too.
    rejected = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "service_offer", "payload": {**OFFER, "slug": "bad-offer", "id": "BAD-OFFER", "price": 1}})
    assert rejected.status_code == 422


def test_service_offer_admin_editor_and_public_renderer_contract():
    root = Path(__file__).resolve().parents[1]
    editor = (root / "frontend/components/studio/EntityEditor.tsx").read_text(encoding="utf-8")
    for token in ("service_offer", "基本与服务对象", "至少配置一个服务组成", "offerRef", "价格、订单、支付、退款与权益字段不允许写入"):
        assert token in editor
    content_admin = (root / "frontend/components/ContentAdmin.tsx").read_text(encoding="utf-8")
    assert 'id: "service_offer"' in content_admin
    typed = (root / "frontend/components/public/TypedContent.tsx").read_text(encoding="utf-8")
    for token in ("ServiceOfferDetail", "service_offer_list", "服务组成", "学习路径", "交付标准", "不含价格、订单或权益配置"):
        assert token in typed
    registry_api = (root / "src/ai_portal/content_registry.py").read_text(encoding="utf-8")
    assert '"service_offer"' in registry_api and "/services/{slug}" in registry_api
