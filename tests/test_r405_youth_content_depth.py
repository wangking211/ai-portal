from __future__ import annotations

import json
from pathlib import Path

from ai_portal.cms_import import load_candidate_assets, load_candidate_products, validate_bundle

ROOT = Path(__file__).resolve().parents[1]


def _bundle() -> dict:
    return json.loads((ROOT / "content/004b/bundles/youth-ai.json").read_text(encoding="utf-8"))


def _page(route: str) -> dict:
    pages = _bundle()["sites"][0]["pages"]
    assert route in pages, route
    return pages[route]


def _block_items_with_body(page: dict) -> int:
    total = 0
    for block in page["blocks"]:
        for entry in block.get("items") or []:
            if isinstance(entry, dict) and isinstance(entry.get("body"), str) and len(entry["body"].strip()) >= 20:
                total += 1
    return total


def test_r405_youth_bundle_remains_valid_and_draft_only():
    bundle = _bundle()
    assert bundle["publicationState"] == "draft"
    assert bundle["sites"][0]["id"] == "youth-ai"
    result = validate_bundle(
        bundle,
        site_id="youth-ai",
        media_ids={item["id"] for item in load_candidate_assets() if item.get("id")},
        known_products=load_candidate_products(),
    )
    assert result["ok"], result["errors"]


def test_r405_youth_programs_courses_products_have_detailed_introductions():
    expectations = {
        "/programs/ai-literacy": 6,
        "/programs/creative-project": 5,
        "/programs": 4,
        "/courses": 5,
        "/courses/k12-literacy": 7,
        "/products": 4,
        "/products/ai-course": 5,
        "/products/deeptutor-platform": 5,
        "/products/assessment": 5,
        "/products/reading-intelligence": 5,
        "/parents": 6,
    }
    for route, minimum_blocks in expectations.items():
        page = _page(route)
        assert len(page["blocks"]) >= minimum_blocks, route
        assert _block_items_with_body(page) >= 3, route
        # Detailed pages must carry clear scope/status caveats for unapproved youth content.
        text = json.dumps(page, ensure_ascii=False)
        assert ("待审核" in text) or ("规划" in text), route
        assert "TODO" not in text and "undefined" not in text

    # Every product detail must explain role, capabilities, service flow, FAQ and boundary.
    for route in [r for r in expectations if r.startswith("/products/")]:
        page = _page(route)
        titles = {block.get("title") for block in page["blocks"]}
        assert {"在本培养门户中的角色", "产品能力方向", "服务流程", "常见问题", "使用边界与接入说明"} <= titles, route

    # Program/course detail should not contain price truth or ordering fields.
    for route in ("/programs/ai-literacy", "/courses/k12-literacy"):
        page = _page(route)
        serialized = json.dumps(page, ensure_ascii=False)
        for forbidden in ('"price"', '"orderId"', '"checkoutUrl"', "保证录取", "保证就业", "保证获奖"):
            assert forbidden not in serialized, (route, forbidden)
        for required in ("学生", "教师", "隐私", "家长"):
            assert required in serialized, (route, required)
