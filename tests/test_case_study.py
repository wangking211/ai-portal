"""客户案例内容类型：字段校验、授权门禁（发布 + 公开双层）与公开投影测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_portal.content_authz import public_payload
from ai_portal.content_registry import type_definition
from ai_portal.content_types import validate_typed_payload
from tests.helpers import publish_reviewed
from tests.test_005 import CORP, EDU, _admin
from tests.test_005r2 import _create_approved, _post

CASE = {
    "id": "CASE-SAMPLE-01",
    "slug": "sample-case",
    "title": "某制造企业知识资产化实践（合成样例）",
    "summary": "将分散的产品资料整理为可检索、可复用的知识资产。",
    "clientName": "合成客户 A",
    "industry": "制造业",
    "challenge": "产品资料分散在多个系统与个人目录，检索和复用成本高。",
    "solution": "以 Reading Intelligence 梳理资料结构，并结合 MindOS 建立团队协作入口。",
    "productRefs": ["reading-intelligence", "mind-os"],
    "outcomes": ["资料检索时间缩短（客户确认口径）", "新员工可引用统一知识说明"],
    "quote": "资料终于能被团队直接复用。",
    "permissionsStatus": "approved",
    "publishedAt": "2026-12-31",
    "seoTitle": "某制造企业知识资产化实践｜知习行",
    "seoDescription": "客户授权公开案例：产品资料知识资产化实践。",
}


def test_case_study_validation_and_public_allowlist():
    cleaned = validate_typed_payload("case_study", CASE)
    assert cleaned["permissionsStatus"] == "approved"
    assert cleaned["productRefs"] == ["reading-intelligence", "mind-os"]
    assert cleaned["outcomes"] == CASE["outcomes"]
    public = public_payload("case_study", cleaned)
    assert public["clientName"] == "合成客户 A" and public["industry"] == "制造业"
    assert public["challenge"].startswith("产品资料分散")
    # 授权状态是门禁字段，不进入公开 payload
    assert "permissionsStatus" not in public

    for invalid in (
        {**CASE, "permissionsStatus": "public"},
        {k: v for k, v in CASE.items() if k != "permissionsStatus"},
        {**CASE, "price": 100},
        {**CASE, "slug": "Bad Slug"},
        {**CASE, "productRefs": "mind-os"},
        {**CASE, "productRefs": ["INVALID REF"]},
        {**CASE, "publishedAt": "2026/12/31"},
        {**CASE, "publishedAt": "2026-02-30"},
        {**CASE, "outcomes": "ok"},
        {**CASE, "challenge": ""},
    ):
        with pytest.raises(ValueError):
            validate_typed_payload("case_study", invalid)


def test_case_study_authorization_gate_and_public_projection(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")

    pending = {**CASE, "id": "CASE-PENDING-01", "slug": "pending-case", "permissionsStatus": "pending"}
    pending_id = _create_approved(client, sid, csrf, "corporate", "case_study", pending, "pending-case")
    blocked = publish_reviewed(client, sid, csrf, "corporate", pending_id)
    assert blocked.status_code == 409
    assert "case authorization not approved" in blocked.text
    assert client.get("/api/public/pages", params={"route": "/cases/pending-case"}, headers=CORP).status_code == 404

    approved = {**CASE, "id": "CASE-APPROVED-01", "slug": "approved-case"}
    approved_id = _create_approved(client, sid, csrf, "corporate", "case_study", approved, "approved-case")
    published = publish_reviewed(client, sid, csrf, "corporate", approved_id)
    assert published.status_code == 200, published.text

    detail = client.get("/api/public/pages", params={"route": "/cases/approved-case"}, headers=CORP)
    assert detail.status_code == 200, detail.text
    typed = detail.json()["typed"]
    assert typed["kind"] == "case_study"
    payload = typed["item"]["payload"]
    assert payload["clientName"] == "合成客户 A" and payload["industry"] == "制造业"
    assert payload["solution"].startswith("以 Reading Intelligence")
    assert "permissionsStatus" not in payload
    assert typed["item"]["href"] == "/cases/approved-case"

    listing = client.get("/api/public/pages", params={"route": "/cases"}, headers=CORP)
    assert listing.status_code == 200, listing.text
    assert listing.json()["typed"]["kind"] == "case_study_list"
    assert [item["slug"] for item in listing.json()["typed"]["items"]] == ["approved-case"]

    api_list = client.get("/api/public/content/cases", headers=CORP)
    assert api_list.status_code == 200, api_list.text
    assert [item["entityId"] for item in api_list.json()["items"]] == [approved_id]
    api_detail = client.get("/api/public/content/cases/approved-case", headers=CORP)
    assert api_detail.status_code == 200
    assert api_detail.json()["payload"]["title"] == CASE["title"]
    assert "permissionsStatus" not in api_detail.json()["payload"]
    # 未授权（待发布）案例不进入公开 API
    assert all(item["entityId"] != pending_id for item in api_list.json()["items"])
    assert client.get("/api/public/content/cases/pending-case", headers=CORP).status_code == 404
    # 站点隔离：教育站没有绑定该案例
    assert client.get("/api/public/content/cases", headers=EDU).json()["items"] == []
    assert client.get("/api/public/pages", params={"route": "/cases/approved-case"}, headers=EDU).status_code == 404

    # 防御纵深：即使已发布 release 对应的修订被改为未授权状态，公开投影仍 fail-closed
    app.state.db.execute(
        "UPDATE content_revisions SET typed_payload = ? WHERE entity_id = ?",
        (json.dumps({**validate_typed_payload("case_study", approved), "permissionsStatus": "pending"}, ensure_ascii=False), approved_id),
    )
    app.state.db.commit()
    assert client.get("/api/public/pages", params={"route": "/cases/approved-case"}, headers=CORP).status_code == 404
    assert client.get("/api/public/content/cases", headers=CORP).json()["items"] == []

    # 拒绝未授权字段/状态在管理 API 边界生效
    rejected = _post(
        client,
        sid,
        csrf,
        "/api/admin/content",
        {"siteId": "corporate", "type": "case_study", "payload": {**CASE, "id": "CASE-BAD-01", "slug": "bad-case", "permissionsStatus": "public"}},
    )
    assert rejected.status_code == 422


def test_case_study_registry_editor_and_renderer_contract():
    definition = type_definition("case_study")
    assert definition["publicPath"] == "/cases/{slug}"
    assert definition["label"] == "客户案例"
    root = Path(__file__).resolve().parents[1]
    editor = (root / "frontend/components/studio/EntityEditor.tsx").read_text(encoding="utf-8")
    for token in ("case_study", "案例基础", "挑战与方案", "成果与授权", "客户授权状态", "仅 permissionsStatus=approved 的案例可发布与公开"):
        assert token in editor
    content_admin = (root / "frontend/components/ContentAdmin.tsx").read_text(encoding="utf-8")
    assert 'id: "case_study"' in content_admin
    typed = (root / "frontend/components/public/TypedContent.tsx").read_text(encoding="utf-8")
    for token in ("CaseStudyDetail", "case_study_list", "业务挑战", "解决方案", "客户评价", "咨询类似方案"):
        assert token in typed
    public_meta = (root / "src/ai_portal/content_public.py").read_text(encoding="utf-8")
    assert '"/cases": "case_study"' in public_meta and '("/cases/", "case_study")' in public_meta
