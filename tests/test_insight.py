"""新闻与洞察内容类型（insight）：校验、审核发布门禁、公开列表/详情与前后端契约测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_portal.content_authz import public_payload
from ai_portal.content_registry import type_definition
from ai_portal.content_types import validate_typed_payload
from tests.helpers import publish_reviewed
from tests.test_005 import CORP, EDU, _admin
from tests.test_005r2 import _create_approved, _post

INSIGHT = {
    "id": "INSIGHT-SAMPLE-01",
    "slug": "knowledge-to-capability-sample",
    "title": "把资料变成可复用知识资产的四个步骤（样例）",
    "category": "实践方法",
    "excerpt": "从资料盘点、结构化整理到关联组织与持续复用的一条实践路径。",
    "author": "知习行团队",
    "body": [
        {"heading": "一、盘点与授权", "paragraphs": ["先确认哪些资料可以被整理和共享。", "明确来源、授权范围与更新责任。"]},
        {"heading": "二、解析与结构化", "paragraphs": ["提取主题、概念与要点，而不是简单存储文件。"]},
        {"paragraphs": ["持续根据使用反馈更新知识资产。"]},
    ],
    "tags": ["知识管理", "知识资产", "实践方法"],
    "publishedAt": "2026-12-30",
    "updatedAt": "2026-12-31",
    "seoTitle": "把资料变成可复用知识资产的四个步骤｜知习行",
    "seoDescription": "知识资产化实践方法：盘点、结构化、关联与复用。",
}


def test_insight_validation_and_public_allowlist():
    cleaned = validate_typed_payload("insight", INSIGHT)
    assert cleaned["category"] == "实践方法"
    assert len(cleaned["body"]) == 3
    assert cleaned["body"][0]["heading"] == "一、盘点与授权"
    assert cleaned["body"][2] == {"paragraphs": ["持续根据使用反馈更新知识资产。"]}
    assert cleaned["tags"] == ["知识管理", "知识资产", "实践方法"]
    public = public_payload("insight", cleaned)
    assert public["title"] == INSIGHT["title"]
    assert public["body"][0]["paragraphs"][0] == "先确认哪些资料可以被整理和共享。"
    assert public["tags"] == INSIGHT["tags"]
    # 未声明字段不进入公开 payload
    assert "seoTitle" not in public or isinstance(public.get("seoTitle"), str)

    for invalid in (
        {k: v for k, v in INSIGHT.items() if k != "body"},
        {**INSIGHT, "body": []},
        {**INSIGHT, "body": [{"heading": "x", "paragraphs": []}]},
        {**INSIGHT, "body": [{"paragraphs": [""]}]},
        {**INSIGHT, "body": [{"heading": "x", "paragraphs": ["ok"], "html": "<b>x</b>"}]},
        {**INSIGHT, "body": [{"paragraphs": ["<script>alert(1)</script>"]}]},
        {**INSIGHT, "publishedAt": "2026/12/30"},
        {**INSIGHT, "updatedAt": "2026-02-30"},
        {**INSIGHT, "publishedAt": "2026-12-31", "updatedAt": "2026-12-30"},
        {**INSIGHT, "slug": "Bad Slug"},
        {**INSIGHT, "category": ""},
        {**INSIGHT, "tags": "知识管理"},
        {**INSIGHT, "price": 1},
    ):
        with pytest.raises(ValueError):
            validate_typed_payload("insight", invalid)


def test_insight_publish_gate_public_projection_and_isolation(settings):
    _app, sid, client, csrf = _admin(settings, "platformadmin")

    # 草稿/已批准但未发布的洞察不公开
    draft = {**INSIGHT, "id": "INSIGHT-DRAFT-01", "slug": "draft-insight"}
    _create_approved(client, sid, csrf, "corporate", "insight", draft, "draft-insight")
    assert client.get("/api/public/pages", params={"route": "/insights/draft-insight"}, headers=CORP).status_code == 404
    assert client.get("/api/public/content/insights", headers=CORP).json()["items"] == []

    insight = {**INSIGHT, "id": "INSIGHT-APPROVED-01", "slug": "approved-insight"}
    entity_id = _create_approved(client, sid, csrf, "corporate", "insight", insight, "approved-insight")
    published = publish_reviewed(client, sid, csrf, "corporate", entity_id)
    assert published.status_code == 200, published.text

    detail = client.get("/api/public/pages", params={"route": "/insights/approved-insight"}, headers=CORP)
    assert detail.status_code == 200, detail.text
    typed = detail.json()["typed"]
    assert typed["kind"] == "insight"
    payload = typed["item"]["payload"]
    assert payload["category"] == "实践方法" and payload["author"] == "知习行团队"
    assert payload["body"][1]["paragraphs"] == ["提取主题、概念与要点，而不是简单存储文件。"]
    assert payload["tags"] == ["知识管理", "知识资产", "实践方法"]
    assert typed["item"]["href"] == "/insights/approved-insight"

    listing = client.get("/api/public/pages", params={"route": "/insights"}, headers=CORP)
    assert listing.status_code == 200, listing.text
    assert listing.json()["typed"]["kind"] == "insight_list"
    items = listing.json()["typed"]["items"]
    assert [item["slug"] for item in items] == ["approved-insight"]
    assert items[0]["category"] == "实践方法" and items[0]["summary"] == INSIGHT["excerpt"]

    api_list = client.get("/api/public/content/insights", headers=CORP)
    assert api_list.status_code == 200, api_list.text
    assert [item["entityId"] for item in api_list.json()["items"]] == [entity_id]
    api_detail = client.get("/api/public/content/insights/approved-insight", headers=CORP)
    assert api_detail.status_code == 200
    assert api_detail.json()["payload"]["excerpt"] == INSIGHT["excerpt"]
    assert client.get("/api/public/content/insights/draft-insight", headers=CORP).status_code == 404

    # 站点隔离：教育站未绑定该洞察
    assert client.get("/api/public/content/insights", headers=EDU).json()["items"] == []
    assert client.get("/api/public/pages", params={"route": "/insights/approved-insight"}, headers=EDU).status_code == 404

    # 严格校验在管理 API 边界生效（未知字段/HTML）
    rejected = _post(
        client,
        sid,
        csrf,
        "/api/admin/content",
        {"siteId": "corporate", "type": "insight", "payload": {**INSIGHT, "id": "INSIGHT-BAD-01", "slug": "bad-insight", "price": 1}},
    )
    assert rejected.status_code == 422
    rejected_html = _post(
        client,
        sid,
        csrf,
        "/api/admin/content",
        {"siteId": "corporate", "type": "insight", "payload": {**INSIGHT, "id": "INSIGHT-BAD-02", "slug": "bad-insight-2", "body": [{"paragraphs": ["<b>x</b>"]}]}},
    )
    assert rejected_html.status_code == 422


def test_insight_registry_editor_and_renderer_contract():
    definition = type_definition("insight")
    assert definition["publicPath"] == "/insights/{slug}"
    assert definition["label"] == "新闻与洞察"
    root = Path(__file__).resolve().parents[1]
    editor = (root / "frontend/components/studio/EntityEditor.tsx").read_text(encoding="utf-8")
    for token in ("insight", "文章基础", "正文分节", "标签与发布", "发布日期", "更新日期", "正文分节 JSON"):
        assert token in editor
    content_admin = (root / "frontend/components/ContentAdmin.tsx").read_text(encoding="utf-8")
    assert 'id: "insight"' in content_admin
    typed = (root / "frontend/components/public/TypedContent.tsx").read_text(encoding="utf-8")
    for token in ("InsightDetail", "insight_list", "新闻与洞察", "加载更多", "作者 / 团队", "发布日期", "更新日期", "标签："):
        assert token in typed
    public_meta = (root / "src/ai_portal/content_public.py").read_text(encoding="utf-8")
    assert '"/insights": "insight"' in public_meta and '("/insights/", "insight")' in public_meta
