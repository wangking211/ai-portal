"""知习行官网 V1.0（任务包 mizhike.com）配置包与展示层契约测试。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from ai_portal.cms_import import load_candidate_assets, load_candidate_products, validate_bundle
from ai_portal.lead_handoff import purge_expired_leads
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from ai_portal.website_config import apply_website_bundle, load_website_bundle
from ai_portal.website_redirects import load_redirect_map, redirect_target, validate_redirect_map
from tests.helpers import bind_session, csrf_token

ROOT = Path(__file__).resolve().parents[1]
BUNDLE_PATH = ROOT / "content" / "website-v1" / "bundle.json"
CSS_PATH = ROOT / "frontend" / "app" / "globals.css"

PRODUCT_ROUTES = [
    "/products/mindos",
    "/products/reading-intelligence",
    "/products/deeptutor",
    "/products/aicourse",
    "/products/assessment",
    "/products/aitalent",
    "/products/career-platform",
    "/products/content-intelligence",
    "/products/device-control",
    "/products/robot",
]
SOLUTION_ROUTES = [
    "/solutions/education",
    "/solutions/enterprise-learning",
    "/solutions/enterprise-ai",
    "/solutions/knowledge-intelligence",
    "/solutions/commerce",
]
INSIGHT_ROUTES = [
    "/insights/knowledge-to-capability",
    "/insights/role-capability-learning-path",
    "/insights/enterprise-ai-collaboration-path",
    "/insights/assessment-to-action",
    "/insights/content-workflow-human-review",
]
BASE_ROUTES = ["/", "/about", "/products", "/solutions", "/industries", "/cases", "/insights", "/contact", "/downloads", "/privacy", "/terms"]
NAV_LABELS = ["首页", "产品", "解决方案", "行业应用", "客户案例", "新闻洞察", "关于我们", "预约演示"]


def _bundle() -> dict:
    return json.loads(BUNDLE_PATH.read_text(encoding="utf-8"))


def _contrast(hex_a: str, hex_b: str) -> float:
    def luminance(value: str) -> float:
        channels = [int(value[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    high, low = sorted((luminance(hex_a), luminance(hex_b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_website_v1_bundle_matches_task_pack_scope():
    bundle = _bundle()
    result = validate_bundle(
        bundle,
        site_id="corporate",
        media_ids={item["id"] for item in load_candidate_assets()},
        known_products=load_candidate_products(),
    )
    assert result["ok"], result["errors"]
    site = bundle["sites"][0]
    assert site["proposedDomain"] == "mizhike.com"
    assert site["theme"] == "mizhike-blue"
    assert site["state"] == "draft"
    assert [item["label"] for item in site["navigation"]] == NAV_LABELS
    pages = site["pages"]
    assert set(pages) == set(BASE_ROUTES + PRODUCT_ROUTES + SOLUTION_ROUTES + INSIGHT_ROUTES)
    assert len(pages) == 31
    # 首页主文案与主 CTA 按任务包落地
    home_blocks = pages["/"]["blocks"]
    hero = home_blocks[0]
    assert hero["title"] == "让 AI 连接知识、学习、人才与业务"
    assert [action["label"] for action in hero["actions"]] == ["预约产品演示", "了解解决方案"]
    assert [action["href"] for action in hero["actions"]] == ["/contact", "/solutions"]
    titles: dict[str, str] = {}
    for route, page in pages.items():
        assert len(page["seo"]["title"]) <= 120 and page["seo"]["description"], route
        assert page["seo"]["title"] not in titles, f"duplicate seo title: {route} == {titles.get(page['seo']['title'])}"
        titles[page["seo"]["title"]] = route
        ids = [block["id"] for block in page["blocks"]]
        assert len(ids) == len(set(ids)), f"duplicate block id in {route}"
        assert sum(1 for block in page["blocks"] if block["type"] == "hero") == 1, route
        if route != "/":
            assert len(page["blocks"]) >= 2, route
    # 产品详情按统一模板：痛点 / 能力 / 流程 / 场景 / 协同 / CTA
    for route in PRODUCT_ROUTES:
        types = [block["type"] for block in pages[route]["blocks"]]
        assert types == ["hero", "feature_list", "feature_list", "timeline", "cards", "cards", "feature_list", "cta"], route
        pains = pages[route]["blocks"][1]
        assert len(pains["items"]) == 3 and pages[route]["blocks"][1]["title"] == "客户痛点", route
        faq = pages[route]["blocks"][-2]
        assert faq["title"] == "常见问题" and len(faq["items"]) == 3, route
    # 解决方案按“挑战 → 路径 → 产品组合 → 流程 → 衡量建议 → CTA”
    for route in SOLUTION_ROUTES:
        types = [block["type"] for block in pages[route]["blocks"]]
        assert types == ["hero", "feature_list", "cards", "timeline", "feature_list", "cards", "feature_list", "cta"], route
        assert pages[route]["blocks"][-2]["title"] == "常见问题", route
        product_block = pages[route]["blocks"][2]
        hrefs = {item.get("href") for item in product_block["items"]}
        assert hrefs and hrefs <= set(PRODUCT_ROUTES), route
    # 联系页使用现有线索表单；未授权案例不伪装成客户案例；洞察为实践方法文章而非虚构新闻
    assert pages["/contact"]["blocks"][1]["type"] == "lead_form"
    assert pages["/contact"]["blocks"][-1]["type"] == "feature_list"
    cases_text = json.dumps(pages["/cases"], ensure_ascii=False)
    assert "非客户案例" in cases_text and "授权" in cases_text
    insights_index = pages["/insights"]
    assert insights_index["blocks"][1]["type"] == "cards"
    insight_hrefs = {item.get("href") for item in insights_index["blocks"][1]["items"]}
    assert insight_hrefs == set(INSIGHT_ROUTES)
    for route in INSIGHT_ROUTES:
        insight_text = json.dumps(pages[route], ensure_ascii=False)
        assert "实践方法" in insight_text
        types = [block["type"] for block in pages[route]["blocks"]]
        assert types == ["hero", "feature_list", "timeline", "feature_split", "feature_list", "feature_list", "cta"], route
        assert "常见误区" in insight_text and "自查清单" in insight_text and "常见问题" in insight_text
    assert "效果承诺" in json.dumps(pages["/solutions/enterprise-ai"], ensure_ascii=False)
    # 未核准的产品外链、截图素材与虚构数据不得出现
    raw = json.dumps(bundle, ensure_ascii=False)
    assert "assetId" not in raw
    # 仅允许文案中提及本站域名 https://www.mizhike.com（如隐私政策/用户协议），不允许任何其他外链
    assert not re.search(r"https?://", raw.replace("https://www.mizhike.com", ""))
    assert not re.search(r"\d+\s*%", raw)
    assert not re.search(r"(行业第一|领先全球|百分百|颠覆)", raw)


def test_website_v1_import_submit_publish_and_public_render(settings):
    # settings fixture initializes a fresh DB seeded with rev1 published pages.
    app_bundle = _bundle()
    app, editor, _row, _sid = bind_session(settings, "editor")
    reviewer_app, reviewer, _row, _sid = bind_session(settings, "reviewer")
    client = TestClient(app)
    csrf = csrf_token(app, editor)
    replace_payload = {
        "bundle": app_bundle,
        "mode": "replace",
        "confirmReplace": True,
        "basePublishedRevision": 1,
    }
    imported = client.post(
        "/api/admin/sites/corporate/imports/draft",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json=replace_payload,
    )
    assert imported.status_code == 200, imported.text
    body = imported.json()
    assert body["state"] == "draft"
    assert body["summary"]["pages"] == 31
    assert body["diff"]["removed"], "replace mode should list legacy 004a routes as removed"
    draft = client.get("/api/admin/sites/corporate/revisions", cookies={SESSION_COOKIE: editor}).json()["draft"]
    assert draft["theme"] == "mizhike-blue"
    assert [item["label"] for item in draft["navigation"]] == NAV_LABELS
    # Anonymous public site stays on the previous published revision until review publishes.
    public_before = client.get("/api/public/site", headers={"Host": "www.example.test"}).json()
    assert public_before["theme"] != "mizhike-blue"
    assert client.get("/api/public/pages", params={"route": "/products/mindos"}, headers={"Host": "www.example.test"}).status_code == 404
    # 新站未发布前旧路由保持原样：/partners 仍由 rev1 提供，不提前 301
    assert client.get("/partners", headers={"Host": "www.example.test"}, follow_redirects=False).status_code == 200
    submitted = client.post(
        "/api/admin/sites/corporate/submit",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": csrf},
        json={
            "locale": "zh-CN",
            "revision": draft["revision"],
            "expectedEditVersion": draft["editVersion"],
            "basePublishedRevision": 1,
        },
    )
    assert submitted.status_code == 200, submitted.text
    reviewer_client = TestClient(reviewer_app)
    published = reviewer_client.post(
        "/api/admin/sites/corporate/publish",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": csrf_token(reviewer_app, reviewer)},
        json={"locale": "zh-CN", "revision": draft["revision"], "expectedPointer": 1},
    )
    assert published.status_code == 200, published.text
    public_site = reviewer_client.get("/api/public/site", headers={"Host": "www.example.test"}).json()
    assert public_site["theme"] == "mizhike-blue"
    assert len(public_site["pages"]) == 31
    home = reviewer_client.get("/api/public/pages", params={"route": "/"}, headers={"Host": "www.example.test"}).json()
    assert home["page"]["blocks"][0]["title"] == "让 AI 连接知识、学习、人才与业务"
    for route in ("/products/mindos", "/solutions/commerce", "/privacy", "/terms", "/industries", "/cases", "/insights", *INSIGHT_ROUTES):
        response = reviewer_client.get("/api/public/pages", params={"route": route}, headers={"Host": "www.example.test"})
        assert response.status_code == 200, route
    assert reviewer_client.get("/api/public/pages", params={"route": "/products/ai-course"}, headers={"Host": "www.example.test"}).status_code == 404
    sitemap = reviewer_client.get("/sitemap.xml", headers={"Host": "www.example.test"}).text
    assert "www.example.test/products/mindos</loc>" in sitemap
    assert "www.example.test/privacy</loc>" in sitemap
    assert "www.example.test/insights/knowledge-to-capability</loc>" in sitemap
    robots = reviewer_client.get("/robots.txt", headers={"Host": "www.example.test"}).text
    assert "sitemap" in robots.lower()
    # 新站发布后旧路由 301 到对应新路由（仅当旧路由已下线且目标路由已发布）
    for source, target in (
        ("/partners", "/contact"),
        ("/products/ai-course", "/products/aicourse"),
        ("/products/mind-os", "/products/mindos"),
        ("/products/deeptutor-platform", "/products/deeptutor"),
        ("/products/ai-talent", "/products/aitalent"),
        ("/products/skillseekers", "/products"),
        ("/solutions/k12", "/solutions/education"),
        ("/solutions/enterprise-talent", "/solutions/enterprise-learning"),
        ("/solutions/knowledge-ai", "/solutions/knowledge-intelligence"),
    ):
        legacy = reviewer_client.get(source, headers={"Host": "www.example.test"}, follow_redirects=False)
        assert legacy.status_code == 301, (source, legacy.status_code)
        assert legacy.headers["location"] == target, (source, legacy.headers["location"])
    # 301 只作用于官网主题站点；教育站不受影响（未知路径仍 404）
    edu = reviewer_client.get("/products/ai-course", headers={"Host": "edu.example.test"}, follow_redirects=False)
    assert edu.status_code == 404
    # Next.js 生产路由经 /api/public/canonical 发起跳转（旧路由 -> 新目标绝对地址）
    canonical = reviewer_client.get("/api/public/canonical", params={"path": "/products/ai-course"}, headers={"Host": "www.example.test"})
    assert canonical.json()["location"] == "http://www.example.test/products/aicourse"
    canonical_old = reviewer_client.get("/api/public/canonical", params={"path": "/partners"}, headers={"Host": "www.example.test"})
    assert canonical_old.json()["location"] == "http://www.example.test/contact"
    assert reviewer_client.get("/api/public/canonical", params={"path": "/products/mindos"}, headers={"Host": "www.example.test"}).json()["location"] is None


def test_website_v1_config_module_dry_run_and_apply(settings):
    bundle = load_website_bundle(BUNDLE_PATH)
    app = create_portal_app(settings)
    conn = app.state.db.raw
    dry = apply_website_bundle(conn, bundle, site_id="corporate", locale="zh-CN", mode="replace", dry_run=True)
    assert dry["ok"] and dry["dryRun"]
    assert dry["summary"]["pages"] == 31 and dry["summary"]["navigation"] == 8
    applied = apply_website_bundle(
        conn,
        bundle,
        site_id="corporate",
        locale="zh-CN",
        mode="replace",
        dry_run=False,
        base_published_revision=1,
    )
    assert applied["ok"] and applied["revision"] >= 2 and applied["editVersion"] >= 1
    draft = app.state.store.draft_site("corporate", "zh-CN")
    assert draft is not None and len(draft["pages"]) == 31
    assert draft["theme"] == "mizhike-blue"
    # 应用后仍未发布：公开站点保持 rev1
    public_before = app.state.store.published_site("corporate", "zh-CN")
    assert public_before is not None and public_before["theme"] != "mizhike-blue"


def test_website_v1_structured_lead_fields_migration_and_retention(settings):
    app, _editor, _row, _sid = bind_session(settings, "editor")
    client = TestClient(app)
    host = {"Host": "www.example.test"}

    def post(key: str, **extra):
        body = {
            "contact": "website-lead@example.com",
            "purpose": "希望了解 MindOS 产品演示",
            "consent": True,
            "noticeVersion": "portal-privacy-v1",
        }
        body.update(extra)
        return client.post("/api/public/leads", headers={**host, "Idempotency-Key": key}, json=body)

    structured = post(
        "website-lead-1",
        fullName="测试用户",
        organization="测试机构",
        interests=["企业 AI", "合作伙伴", "企业 AI"],
    )
    assert structured.status_code == 202, structured.text
    lead_id = structured.json()["leadId"]
    row = app.state.db.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
    assert row["full_name"] == "测试用户"
    assert row["organization"] == "测试机构"
    assert json.loads(row["interests"]) == ["企业 AI", "合作伙伴"]
    assert row["purpose"] == "希望了解 MindOS 产品演示"
    assert row["consent_state"] == "granted"

    # 同 key 同 payload 幂等返回；同 key 不同结构化字段判定冲突
    assert post(
        "website-lead-1",
        fullName="测试用户",
        organization="测试机构",
        interests=["企业 AI", "合作伙伴", "企业 AI"],
    ).json()["leadId"] == lead_id
    assert post("website-lead-1", fullName="其他姓名", organization="测试机构", interests=["企业 AI"]).status_code == 409

    # 字段校验：关注方向白名单/类型、姓名类型
    assert post("website-lead-2", interests=["不存在的方向"]).status_code == 400
    assert post("website-lead-3", interests="企业 AI").status_code == 400
    assert post("website-lead-4", fullName=123).status_code == 400

    # 旧协议（不带结构化字段）保持兼容
    legacy = post("website-lead-5", contact="legacy-lead@example.com")
    assert legacy.status_code == 202
    legacy_row = app.state.db.execute("SELECT * FROM leads WHERE lead_id = ?", (legacy.json()["leadId"],)).fetchone()
    assert legacy_row["full_name"] is None and legacy_row["organization"] is None and legacy_row["interests"] is None

    # 管理端线索列表返回结构化字段（供运营跟进）
    operator_app, operator, _row, _sid = bind_session(settings, "operator")
    listed = TestClient(operator_app).get("/api/admin/leads", cookies={SESSION_COOKIE: operator}).json()["leads"]
    item = next(entry for entry in listed if entry["lead_id"] == lead_id)
    assert item["full_name"] == "测试用户" and item["organization"] == "测试机构"
    assert item["interests"] == ["企业 AI", "合作伙伴"]

    # 保留期清理同样清除结构化个人字段
    app.state.db.execute("UPDATE lead_outbox SET state = 'resolved' WHERE lead_id = ?", (lead_id,))
    app.state.db.execute(
        "UPDATE leads SET status = 'resolved', retention_expires_at = '2000-01-01T00:00:00Z' WHERE lead_id = ?",
        (lead_id,),
    )
    app.state.db.commit()
    purged = purge_expired_leads(app.state.db, now=datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert lead_id in purged["leadIds"]
    cleaned = app.state.db.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
    assert cleaned["contact_encrypted"] == "" and cleaned["purpose"] == ""
    assert cleaned["full_name"] is None and cleaned["organization"] is None and cleaned["interests"] is None


def test_website_v1_theme_tokens_and_public_contract_sources():
    css = CSS_PATH.read_text(encoding="utf-8")
    theme = re.search(r"\.site-shell\.theme-mizhike-blue\s*\{(.*?)\}", css, re.S)
    assert theme, "theme-mizhike-blue scope missing"
    body = theme.group(1)
    for token in ("#102B59", "#0B5BFF", "#F3F8FF", "#334155", "#DCE8F7", "#00B2FF", "#6AD4FF", "#FF8A00", "#FFFFFF"):
        assert token.lower() in body.lower(), token
    # WCAG AA：主按钮/标题与正文配色（文字对底色）
    assert _contrast("#FFFFFF", "#0B5BFF") >= 4.5
    assert _contrast("#102B59", "#FFFFFF") >= 7.0
    assert _contrast("#334155", "#FFFFFF") >= 7.0
    assert _contrast("#334155", "#F3F8FF") >= 7.0
    assert _contrast("#FFFFFF", "#102B59") >= 10.0
    editor = (ROOT / "frontend" / "components" / "CmsEditor.tsx").read_text(encoding="utf-8")
    assert 'value="mizhike-blue"' in editor
    chrome = (ROOT / "frontend" / "components" / "SiteChrome.tsx").read_text(encoding="utf-8")
    assert 'item.path === "/contact"' in chrome and "primaryCta" in chrome and "footerLinks" in chrome
    home = (ROOT / "frontend" / "app" / "page.tsx").read_text(encoding="utf-8")
    route = (ROOT / "frontend" / "app" / "[...route]" / "page.tsx").read_text(encoding="utf-8")
    helper = (ROOT / "frontend" / "lib" / "structuredData.ts").read_text(encoding="utf-8")
    assert "application/ld+json" in home and "application/ld+json" in route
    assert "buildStructuredData" in helper and '"@type": "Organization"' in helper and '"@type": "BreadcrumbList"' in helper
    assert "\\u003c" in helper
    assert "fetchPublicSite" in route and '"/privacy"' in route and '"/terms"' in route
    assert "ogLocale(payload.locale)" in home and "ogLocale(payload.locale)" in route
    assert "twitter:" in home and "twitter:" in route and "ogLocale" in helper and '"zh_CN"' in helper
    # 官网品牌主题的联系页只保留留资表单，不再混入教育向的公开咨询匹配模块
    assert 'payload.site.theme !== "mizhike-blue"' in route and "showPublicConsult" in route
    # 官网联系表单按任务包补齐字段（姓名/公司/关注方向/需求说明），默认主题表单不变
    lead_form = (ROOT / "frontend" / "components" / "LeadForm.tsx").read_text(encoding="utf-8")
    for field in ('name="fullName"', 'name="organization"', 'name="interests"', "WEBSITE_INTERESTS", "fullName: String", "organization: String", "interests: data.getAll", 'data-variant={variant}'):
        assert field in lead_form, field
    blocks = (ROOT / "frontend" / "components" / "Blocks.tsx").read_text(encoding="utf-8")
    assert "theme = \"\"" in blocks and "theme?: string" in blocks
    assert 'variant={theme === "mizhike-blue" ? "website" : "default"}' in blocks
    assert 'theme={payload.site.theme}' in home and 'theme={payload.site.theme}' in route
    lead_css = (ROOT / "frontend" / "app" / "lead-form.css").read_text(encoding="utf-8")
    assert ".lead .lead-interest" in lead_css and "min-height: 44px" in lead_css
    assert 'import "./lead-form.css"' in (ROOT / "frontend" / "app" / "layout.tsx").read_text(encoding="utf-8")
    # 旧路由 301 映射：仅 corporate 站点配置，拒绝循环/链式/非法路径
    redirects = load_redirect_map()
    assert "/products/ai-course" in redirects["corporate"] and "education" not in redirects
    assert redirect_target("corporate", "/products/ai-course") == "/products/aicourse"
    assert redirect_target("corporate", "/products/ai-course/") == "/products/aicourse"
    assert redirect_target("education", "/products/ai-course") is None
    for bad in (
        {"schemaVersion": "x", "sites": {}},
        {"schemaVersion": "portal.redirects/v1", "sites": {"corporate": {"/a": "/a"}}},
        {"schemaVersion": "portal.redirects/v1", "sites": {"corporate": {"/a": "/b", "/b": "/c"}}},
        {"schemaVersion": "portal.redirects/v1", "sites": {"corporate": {"/admin/x": "/b"}}},
        {"schemaVersion": "portal.redirects/v1", "sites": {"corporate": {"/a": "https://evil.example/"}}},
    ):
        try:
            validate_redirect_map(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid redirect map accepted: {bad}")
    # 官网品牌 SVG 资产包（知习行 LOGO SVG 官网使用资产包 V1.0）
    brand_dir = ROOT / "frontend" / "public" / "assets" / "brand"
    expected_hashes = {
        "zhixixing-logo-horizontal.svg": "87cec06207681a173e350260254896385174b4bcd36f010b10b3162ebbdebe9f",
        "zhixixing-logo-compact.svg": "f59b7c71357eb611009d0ef4c32f59d014c2e7129396ef306fc15c2479887f5d",
        "zhixixing-symbol.svg": "f04551a068d9e955f96df735dd2b166049786ec7eb7537b6fffd11057308a066",
        "zhixixing-app-icon.svg": "a99ffc471ddc520d39a0be5a9b2393971851e7adc83ddb21e478d9ab88b7da15",
        "zhixixing-logo-reversed.svg": "13bd236101c47f72de668dd26623b177a08b8ae3b411dfc0db6bc7298fdb1a39",
        "zhixixing-logo-monochrome.svg": "c7226ced3ad49d045ba836607eea0e583359d9796d6da76e9ee0862746d33d86",
    }
    import hashlib

    for name, digest in expected_hashes.items():
        raw = (brand_dir / name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == digest, name
        svg = raw.decode("utf-8")
        assert "<svg" in svg and "aria-label=" in svg
        lowered = svg.lower()
        assert "<script" not in lowered and "javascript:" not in lowered and " onload=" not in lowered
        assert "<image" not in lowered and "href=\"http" not in lowered
    assert "/assets/brand/zhixixing-logo-compact.svg" in chrome
    assert "/assets/brand/zhixixing-symbol.svg" in chrome
    assert "/assets/brand/zhixixing-logo-reversed.svg" in chrome
    assert 'site.theme === "mizhike-blue"' in chrome and "officialBrand" in chrome
    brand_css = (ROOT / "frontend" / "app" / "site-brand.css").read_text(encoding="utf-8")
    assert ".site-brand-logo" in brand_css and "height: 44px" in brand_css and ".site-footer-logo" in brand_css
    assert 'import "./site-brand.css"' in (ROOT / "frontend" / "app" / "layout.tsx").read_text(encoding="utf-8")
    # 中文标题占位字取前两个汉字（避免“企业 AI 与智能协作”显示为“企A”）
    for rel in ("frontend/components/public/ContentCards.tsx", "frontend/components/public/CatalogDirectory.tsx"):
        source = (ROOT / rel).read_text(encoding="utf-8")
        assert "cjkChars" in source and "\\u3400-\\u9fff" in source
    assert "logo:" in helper and "/assets/brand/zhixixing-app-icon-512.png" in helper
    # 结构化数据：FAQPage / Article / Product
    for token in ('"@type": "FAQPage"', '"@type": "Question"', '"@type": "Article"', '"@type": "Product"', "faqsFromBlocks"):
        assert token in helper, token
    assert "faqsFromBlocks(payload.page.blocks)" in home and "faqsFromBlocks(pageBlocks)" in route
    assert "article," in route and "product," in route and "/^\\/insights\\/[^/]+$/" in route and "/^\\/products\\/[^/]+$/" in route
    icon512 = ROOT / "frontend" / "public" / "assets" / "brand" / "zhixixing-app-icon-512.png"
    apple_icon = ROOT / "frontend" / "app" / "apple-icon.png"
    for png in (icon512, apple_icon):
        assert png.is_file() and png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and png.stat().st_size > 3000
    # 页脚产品入口与桌面 5 卡平衡布局/悬浮反馈
    assert "OFFICIAL_FOOTER_PRODUCTS" in chrome and "site-footer-products" in chrome and 'path: "/products/robot"' in chrome
    assert "site-footer-products" in brand_css and "site-footer-product-links" in brand_css
    assert ":has(> :nth-child(5):last-child)" in brand_css
    assert "translateY(-3px)" in brand_css
    # 站点图标已替换为资产包中的应用图标
    icon = (ROOT / "frontend" / "app" / "icon.svg").read_text(encoding="utf-8")
    assert "<svg" in icon and "#0B5BFF" in icon and "zhixixing-app-icon" not in icon
    assert hashlib.sha256((ROOT / "frontend" / "app" / "icon.svg").read_bytes()).hexdigest() == expected_hashes["zhixixing-app-icon.svg"]
    assert (ROOT / "docs" / "website" / "brand" / "README.md").is_file()
    # 官网移动端快捷导航必须来自官网已发布路由（不能沿用教育站 /programs、/courses）
    assert "officialMobileNav" in chrome and 'path: "/products"' in chrome and 'label: "预约演示"' in chrome
    assert "site-brand-mobile-name" in chrome and 'officialBrand' in chrome
    # Hero 品牌装饰图形（官方 symbol，仅在无图片的官网主题显示）
    hero_src = (ROOT / "frontend" / "components" / "public" / "PublicHero.tsx").read_text(encoding="utf-8")
    blocks_src = (ROOT / "frontend" / "components" / "Blocks.tsx").read_text(encoding="utf-8")
    assert "site-hero-motif" in hero_src and "zhixixing-symbol.svg" in hero_src and "officialMotif" in hero_src
    assert "theme={theme}" in blocks_src and "theme?: string" in blocks_src
    # 默认 OG 分享图与摘要卡片
    og_png = ROOT / "frontend" / "public" / "assets" / "brand" / "og-default.png"
    assert og_png.is_file() and og_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and og_png.stat().st_size > 10000
    assert "ogImagePath" in helper and "ogImagePath(\"/\")" in home and "ogImagePath(path)" in route
    assert "summary_large_image" in home and "summary_large_image" in route
    # 每个非首页路由都有独立 OG JPEG（首页用 og-default.png）
    og_dir = ROOT / "frontend" / "public" / "assets" / "brand" / "og"
    bundle_pages = json.loads(BUNDLE_PATH.read_text(encoding="utf-8"))["sites"][0]["pages"]
    assert len(bundle_pages) == 31
    for route in bundle_pages:
        if route == "/":
            continue
        slug = route.strip("/").replace("/", "-")
        jpg = og_dir / f"{slug}.jpg"
        assert jpg.is_file(), slug
        raw_jpg = jpg.read_bytes()
        assert raw_jpg[:2] == b"\xff\xd8" and len(raw_jpg) > 8000, slug
    assert (ROOT / "scripts" / "generate_og_images.mjs").is_file()
    # 品牌化 404 页面
    not_found = (ROOT / "frontend" / "app" / "not-found.tsx").read_text(encoding="utf-8")
    assert "页面未找到" in not_found and 'href="/"' in not_found and 'href="/products"' in not_found and 'href="/contact"' in not_found
    assert "not-found-main" in brand_css
    # 五大能力域统一几何占位图标 + 联系表单按钮对比度修复
    glyph = (ROOT / "frontend" / "components" / "public" / "CategoryGlyph.tsx").read_text(encoding="utf-8")
    for token in ("企业智能与协作", "知识与内容智能", "学习与教育", "人才与职业发展", "产业与商业应用", "hasCategoryGlyph", "aria-hidden"):
        assert token in glyph, token
    for rel in ("frontend/components/public/ContentCards.tsx", "frontend/components/public/CatalogDirectory.tsx"):
        source = (ROOT / rel).read_text(encoding="utf-8")
        assert "CategoryGlyph" in source and "site-glyph" in source
    assert ".site-glyph" in brand_css and "site-glyph svg" in brand_css
    lead_css = (ROOT / "frontend" / "app" / "lead-form.css").read_text(encoding="utf-8")
    assert '.lead[data-variant="website"] .btn' in lead_css and "#0b5bff" in lead_css.lower()

    # 站内搜索、资料下载、解决方案架构图、键盘焦点样式
    search = (ROOT / "frontend" / "app" / "search" / "page.tsx").read_text(encoding="utf-8")
    for token in ("searchPages", "站内搜索", "method=\"get\"", "action=\"/search\"", "找到", "site-search-results"):
        assert token in search or token.replace("\\", "") in search, token
    assert 'href="/search"' in chrome and "site-search-link" in chrome and "tabIndex={-1}" in chrome
    assert ".site-search-row" in brand_css and ".site-search-link" in brand_css
    route_src = (ROOT / "frontend" / "app" / "[...route]" / "page.tsx").read_text(encoding="utf-8")
    assert "/downloads" in (ROOT / "frontend" / "app" / "page.tsx").read_text(encoding="utf-8")
    assert "/downloads" in route_src
    blueprint = (ROOT / "frontend" / "components" / "public" / "SolutionBlueprint.tsx").read_text(encoding="utf-8")
    for token in ("education", "enterprise-learning", "enterprise-ai", "knowledge-intelligence", "commerce", "方案架构示意", "非具体项目交付图"):
        assert token in blueprint, token
    blocks_now = (ROOT / "frontend" / "components" / "Blocks.tsx").read_text(encoding="utf-8")
    assert "SolutionBlueprint" in blocks_now and "theme === \"mizhike-blue\"" in blocks_now and "path?: string" in blocks_now
    assert "path={path}" in route_src
    assert ".blueprint-layers" in brand_css and ".blueprint-layer" in brand_css
    assert ".site-shell a:focus-visible" in brand_css and "outline-color: #ffffff" in brand_css
    # 内容卡片去除重复“面向：面向”
    raw_bundle = BUNDLE_PATH.read_text(encoding="utf-8")
    assert '"面向：面向' not in raw_bundle
