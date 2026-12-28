"""Isolated draft-only seed for the AP-PORTAL-005R5 eight-site planning configs.

Creates a brand-new SQLite database under an explicit work directory, registers the
8 planning sites on `<siteId>.r5.portal.test` hosts (never production domains) and
writes one minimal draft home page + contact page per site from the planning draft
JSON. Nothing is published, no verified production domain is created, and the
script refuses to touch an existing database or any non-.r5.portal.test host.

Usage: python scripts/r5_isolated_seed.py --workdir <empty dir> [--out report.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_portal.cms_import import load_candidate_products  # noqa: E402
from ai_portal.content_schema import SCHEMA_V2  # noqa: E402
from ai_portal.db import apply_migrations, connect  # noqa: E402
from ai_portal.portal_store import PortalStore  # noqa: E402
from ai_portal.talent_profiles import profile_for_site  # noqa: E402

CONFIG = ROOT / "content" / "005r5" / "config"
ISOLATED_SUFFIX = ".r5.portal.test"
TENANT = "r5-isolated"
ORG = "r5-isolated-org"


def _home_page(draft: dict[str, Any]) -> dict[str, Any]:
    cta = draft.get("primaryCta") or {}
    label = str(cta.get("label") or "咨询规划")[:40]
    sections = [str(item) for item in draft.get("sections") or [] if str(item).strip()][:8] or ["内容规划"]
    return {
        "seo": {
            "title": str(draft.get("seoTitle") or draft.get("heroTitle") or draft.get("brand"))[:120],
            "description": str(draft.get("seoDescription") or draft.get("heroDescription") or "规划草稿，待审核。")[:300],
        },
        "blocks": [
            {
                "id": "b01",
                "type": "hero",
                "kicker": str(draft.get("brand") or "")[:80],
                "title": str(draft.get("heroTitle") or draft.get("brand"))[:160],
                "body": str(draft.get("heroDescription") or "规划草稿，待审核后发布。")[:2000],
                "variant": "split",
                "actions": [{"label": label, "href": "/contact"}],
            },
            {
                "id": "b02",
                "type": "feature_list",
                "title": "规划内容",
                "items": [{"title": item, "body": "规划草稿，待内容审核补充。"} for item in sections],
            },
            {
                "id": "b03",
                "type": "cta",
                "title": "咨询与方案交流",
                "body": "当前为隔离规划草稿，未发布；请通过咨询入口了解后续安排。",
                "href": "/contact",
                "label": label,
            },
        ],
    }


def _contact_page(draft: dict[str, Any]) -> dict[str, Any]:
    brand = str(draft.get("brand") or "规划站点")
    return {
        "seo": {"title": f"咨询 · {brand}"[:120], "description": f"{brand} 规划咨询页面。"[:300]},
        "blocks": [
            {
                "id": "b01",
                "type": "hero",
                "title": "咨询与需求沟通",
                "body": "规划草稿页面，仅用于隔离环境验证。",
                "variant": "split",
                "actions": [],
            },
            {"id": "b02", "type": "lead_form"},
        ],
    }


def seed_isolated(workdir: Path, *, config_dir: Path = CONFIG) -> dict[str, Any]:
    workdir.mkdir(parents=True, exist_ok=True)
    db_path = workdir / "portal.sqlite"
    if db_path.exists():
        raise RuntimeError("isolated seed requires a new empty workdir (portal.sqlite already exists)")
    drafts = json.loads((config_dir / "portal_content_drafts.json").read_text(encoding="utf-8"))
    launch = json.loads((config_dir / "site_launch.json").read_text(encoding="utf-8"))
    reserved = {str(item).lower() for item in launch.get("reservedProductHosts") or []}
    sites = drafts.get("sites") or []
    if len(sites) != 8:
        raise ValueError("expected 8 planning sites")

    conn = connect(db_path)
    try:
        apply_migrations(conn, kind="portal")
        store = PortalStore(conn)
        known_products = load_candidate_products()
        reports = []
        for draft in sites:
            site_id = str(draft.get("siteId") or "")
            host = f"{site_id}{ISOLATED_SUFFIX}"
            if not site_id or not host.endswith(ISOLATED_SUFFIX) or host in reserved:
                raise ValueError(f"unsafe isolated host for {site_id!r}")
            profile = profile_for_site(site_id) or {}
            theme = str(profile.get("theme") or "education-blue")
            brand = str(draft.get("brand") or site_id)
            store.create_site(
                site_id=site_id,
                tenant_id=TENANT,
                locale="zh-CN",
                theme=theme,
                host=host,
                brand=brand,
                organization_id=ORG,
                activate=False,
            )
            pages = {"/": _home_page(draft), "/contact": _contact_page(draft)}
            changes = [{"action": "upsert", "route": route, "page": page} for route, page in pages.items()]
            version, edit_version = store.apply_draft_changes(
                site_id,
                "zh-CN",
                changes,
                expected_edit_version=1,
                base_published_revision=0,
                config={
                    "brand": brand,
                    "theme": theme,
                    "navigation": [
                        {"label": "首页", "path": "/"},
                        {"label": "咨询", "path": "/contact"},
                    ],
                    "defaultSeo": pages["/"]["seo"],
                },
                mode="merge",
                schema_version=SCHEMA_V2,
                known_products=known_products,
            )
            reports.append(
                {
                    "siteId": site_id,
                    "isolatedHost": host,
                    "theme": theme,
                    "brand": brand,
                    "revision": version,
                    "editVersion": edit_version,
                    "draftPages": sorted(pages),
                    "published": False,
                    "mediaRefs": 0,
                }
            )
        published = conn.execute("SELECT COUNT(*) FROM published_pointers").fetchone()[0]
        verified_domains = conn.execute("SELECT COUNT(*) FROM site_domains WHERE verification_state = 'verified'").fetchone()[0]
        site_count = conn.execute("SELECT COUNT(*) FROM sites").fetchone()[0]
        return {
            "schemaVersion": "portal.r5-isolated-seed/v1",
            "mode": "isolated draft-only seed; production DNS/auth/flags untouched",
            "database": str(db_path),
            "sites": reports,
            "summary": {
                "sites": site_count,
                "draftPages": sum(len(item["draftPages"]) for item in reports),
                "publishedPointers": published,
                "verifiedDomains": verified_domains,
                "isolatedHostSuffix": ISOLATED_SUFFIX,
                "productionHostsTouched": [],
            },
        }
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        report = seed_isolated(args.workdir)
    except (RuntimeError, ValueError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    ok = (
        report["summary"]["sites"] == 8
        and report["summary"]["publishedPointers"] == 0
        and report["summary"]["verifiedDomains"] == 0
        and all(item["published"] is False and item["isolatedHost"].endswith(ISOLATED_SUFFIX) for item in report["sites"])
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
