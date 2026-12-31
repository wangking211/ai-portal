from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

THEME_MAP = {
    "education-blue": ("#123665", "#205ab2", "#f5f8fc", "institutional"),
    "talent-engineer": ("#102843", "#087380", "#eff5f8", "technical"),
    "talent-college": ("#154f5b", "#087c72", "#f0f8f6", "academic"),
    "talent-youth": ("#185d59", "#9a5b0c", "#fff8ee", "warm"),
    "talent-career": ("#293262", "#4e46c8", "#f6f5ff", "practical"),
    "talent-global": ("#24366d", "#4c5b9c", "#f7f6f2", "international"),
    "talent-enterprise": ("#152f48", "#176e95", "#eff4f7", "executive"),
    "talent-educator": ("#1c5a51", "#087961", "#f2faf6", "editorial"),
}


def _luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]

    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(channel) for channel in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(first: str, second: str) -> float:
    a, b = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def test_r402_design_system_tokens_are_scoped_and_contrast_safe():
    css = (ROOT / "frontend" / "app" / "globals.css").read_text(encoding="utf-8")
    section = css.split("/* ---------- R4-02 public site-shell design system", 1)
    assert len(section) == 2, "R4-02 CSS section missing"
    scoped = section[1]
    for token in ("--p-max: 1200px", "--p-radius-sm: 8px", "--p-radius: 16px", "--p-radius-hero: 24px", "--p-tap: 44px"):
        assert token in scoped
    assert "font-family: var(--p-font-body)" in scoped
    assert ".site-shell .site-brand { min-height: var(--p-tap); }" in scoped
    assert "position: fixed" in scoped
    assert ".site-shell .typed-aside { position: static; bottom: auto" in scoped
    assert "scroll-margin-bottom: 84px" in scoped
    assert "[data-preview-inert" in scoped

    for theme, (primary, accent, surface, _layout) in THEME_MAP.items():
        pattern = rf"\.site-shell\.theme-{re.escape(theme)}\s*\{{[^}}]*--p-primary:\s*{re.escape(primary)};[^}}]*--p-accent:\s*{re.escape(accent)};[^}}]*--p-surface:\s*{re.escape(surface)};"
        assert re.search(pattern, scoped, re.IGNORECASE | re.DOTALL), f"theme tokens mismatch: {theme}"
        assert _contrast(accent, "#ffffff") >= 4.5, f"accent button contrast below 4.5: {theme}"
        assert _contrast(accent, surface) >= 4.5, f"accent link contrast below 4.5: {theme}"
        assert _contrast(primary, "#ffffff") >= 4.5, f"hero contrast below 4.5: {theme}"
    for layout in sorted({value[3] for value in THEME_MAP.values()}):
        assert f".site-shell.layout-{layout}" in scoped, f"layout missing: {layout}"
    assert _contrast("#465a72", "#ffffff") >= 4.5
    assert _contrast("#a9c0dd", "#122845") >= 4.5
    assert _contrast("#d7e6ff", "#102843") >= 4.5


def test_r402_public_components_preserve_locale_and_inert_preview():
    public_link = (ROOT / "frontend/components/public/PublicLink.tsx").read_text(encoding="utf-8")
    assert "localeHref(value, locale)" in public_link
    assert 'data-preview-inert="true"' in public_link
    assert 'aria-disabled="true"' in public_link
    assert 'target.external ? { target: "_blank", rel: "noopener noreferrer" }' in public_link

    blocks = (ROOT / "frontend/components/Blocks.tsx").read_text(encoding="utf-8")
    assert "previewMode = false" in blocks
    assert "locale = \"zh-CN\"" in blocks
    assert "草稿预览模式不提供咨询提交" in blocks
    assert "<PublicLink className=\"site-btn\" href={resolved.href} {...linkProps}>" in blocks

    chrome = (ROOT / "frontend/components/SiteChrome.tsx").read_text(encoding="utf-8")
    assert "previewMode = false" in chrome
    assert "previewMode ? null : <a className=\"skip-link\"" in chrome
    assert "{previewMode ? null : (" in chrome
    assert "isActive(item.path, currentPath)" in chrome

    mobile = (ROOT / "frontend/components/SiteMobileNav.tsx").read_text(encoding="utf-8")
    assert 'document.body.style.overflow = "hidden"' in mobile
    assert "closeAndReturnFocus" in mobile
    assert 'aria-label="收起导航"' in mobile
    assert "Escape" in mobile

    preview_page = (ROOT / "frontend/app/admin/preview/page.tsx").read_text(encoding="utf-8")
    assert "previewMode" in preview_page
    assert "locale={payload.locale}" in preview_page
    assert "鉴权预览" in preview_page and "不可交互" in preview_page

    typed = (ROOT / "frontend/components/public/TypedContent.tsx").read_text(encoding="utf-8")
    assert "CATALOG_FILTER_PREFIX" in typed
    assert "sessionStorage" in typed
    assert "全部展开" in typed and "全部折叠" in typed
    assert "plannedHours" in typed
    assert 'return course && !course.unpublished && course.slug ? course.title : "待发布课程";' in typed
    assert 'course.unpublished || !course.slug ?' in typed
    assert "typed-empty" in typed and "显示 {filtered.length} / {items.length} 条" in typed

    catalog = (ROOT / "frontend/components/public/CatalogDirectory.tsx").read_text(encoding="utf-8")
    assert "previewMode" in catalog and "locale" in catalog
    assert "查看全部条目" in catalog
    assert "显示 {visible.length} / {items.length} 项" in catalog


def test_r402_keeps_scope_no_new_migrations_dependencies_or_public_data():
    package = json.loads((ROOT / "frontend/package.json").read_text(encoding="utf-8"))
    assert set(package["dependencies"]) == {"next", "react", "react-dom"}
    migrations = sorted(path.name for path in (ROOT / "src/ai_portal/migrations").glob("*.sql"))
    assert len(migrations) == 26
    assert migrations[-1] == "023_portal.sql"
    assert not list((ROOT / "src/ai_portal/migrations").glob("024_*"))
    css = (ROOT / "frontend/app/globals.css").read_text(encoding="utf-8")
    assert css.count("theme-talent-youth") >= 2
    editorial = json.loads((ROOT / "content/005/editorial/site_solution_pages.json").read_text(encoding="utf-8"))
    assert len(editorial) == 8
    assert all(item["status"] == "draft_only" and item["cta"]["enabled"] is False and item["publicWorksEnabled"] is False for item in editorial)
    assert not (ROOT / "content/005/design_system.json").exists()
    assert not (ROOT / "frontend/public/design_system.json").exists()


def test_r402_browser_suite_is_registered_in_runner_scanner_and_ci():
    runner = (ROOT / "scripts/run_e2e.py").read_text(encoding="utf-8")
    assert '"e2e_r402.mjs": ("r402-", "r402")' in runner
    assert 'is_r402 = script == "e2e_r402.mjs"' in runner
    assert '"r402-fixture-manifest.json"' in runner
    scanner = (ROOT / "scripts/scan_evidence.py").read_text(encoding="utf-8")
    assert "def validate_r402_evidence" in scanner
    assert '"r402": R402_REQUIRED' in scanner
    assert "R402_REQUIRED_RESULT_IDS" in scanner
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "AI_PORTAL_E2E_SCRIPT: e2e_r402.mjs" in ci
    assert "scan_evidence.py --profile r402" in ci
    assert "steps.e2er402.outcome" in ci and "steps.scanr402.outcome" in ci
    fixture = json.loads((ROOT / "content/005r5a/config/site_fixture_matrix.json").read_text(encoding="utf-8"))
    expected_sites = {item["siteId"] for item in fixture["sites"]}
    assert expected_sites == {
        "education",
        "ai-engineer",
        "college-talent",
        "youth-ai",
        "career-skills",
        "global-education",
        "enterprise-ai",
        "educator-ai",
    }
    script = (ROOT / "scripts/e2e_r402.mjs").read_text(encoding="utf-8")
    for site_id in expected_sites:
        assert f'"{site_id}"' in script
    for width in ("360", "390", "430", "768", "1280", "1440"):
        assert f"width: {width}" in script
    assert "largest-contentful-paint" in script and "layout-shift" in script
    assert "not a production device/network or SLA measurement" in script
    assert "[data-preview-inert" in script
    assert "catalog-filter-empty-return" in script
    assert "catalog-236-modules" in script
