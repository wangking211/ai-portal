from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from .config import Settings
from .passwords import hash_password
from .paths import resource_dir


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def seed_identity(conn: sqlite3.Connection, settings: Settings) -> None:
    if not settings.demo_seed:
        return
    users = json.loads((resource_dir("fixtures") / "users.json").read_text(encoding="utf-8"))
    password_hash = hash_password(settings.demo_password)
    for user in users:
        conn.execute(
            """
            INSERT OR IGNORE INTO users (
              subject_id, username, password_hash, display_name, email, tenant_id, status, roles, entitlements, organizations
            ) VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
            """,
            (
                user["subject_id"],
                user["username"],
                password_hash,
                user["display_name"],
                user.get("email"),
                user["tenant_id"],
                json.dumps(user["roles"], ensure_ascii=False),
                json.dumps(user["entitlements"], ensure_ascii=False),
                json.dumps(user["organizations"], ensure_ascii=False),
            ),
        )
    conn.commit()


def seed_portal(conn: sqlite3.Connection, settings: Settings | None = None) -> None:
    if settings is not None and not settings.demo_seed:
        return
    sites = json.loads((resource_dir("fixtures") / "sites.json").read_text(encoding="utf-8"))
    pages = json.loads((resource_dir("fixtures") / "pages.json").read_text(encoding="utf-8"))
    extra_hosts = {
        "corporate": [
            ("127.0.0.1", "public"),
            ("localhost", "public"),
            ("testserver", "public"),
            ("www.portal.test", "public"),
        ],
        "education": [
            ("edu.portal.test", "public"),
        ],
        "lab": [
            ("lab.portal.test", "public"),
        ],
    }
    surfaces = {
        "app.example.test": ("corporate", "workspace"),
        "admin.example.test": ("corporate", "admin"),
        "app.portal.test": ("corporate", "workspace"),
        "admin.portal.test": ("corporate", "admin"),
    }
    for site in sites:
        conn.execute(
            "INSERT OR IGNORE INTO sites (site_id, tenant_id, slug, status, locale, theme, canonical_base, organization_id) VALUES (?, ?, ?, 'active', ?, ?, ?, ?)",
            (
                site["siteId"],
                site["tenantId"],
                site["siteId"],
                site["locale"],
                site["theme"],
                site.get("canonicalBase"),
                site.get("organizationId"),
            ),
        )
        if site.get("organizationId"):
            conn.execute(
                "UPDATE sites SET organization_id = ? WHERE site_id = ? AND (organization_id IS NULL OR organization_id = '')",
                (site["organizationId"], site["siteId"]),
            )
        for host in site["hosts"]:
            conn.execute(
                "INSERT OR IGNORE INTO site_domains (host, site_id, verified_at, is_primary, surface) VALUES (?, ?, ?, 1, 'public')",
                (host, site["siteId"], _now()),
            )
        for host, surface in extra_hosts.get(site["siteId"], []):
            conn.execute(
                "INSERT OR IGNORE INTO site_domains (host, site_id, verified_at, is_primary, surface) VALUES (?, ?, ?, 0, ?)",
                (host, site["siteId"], _now(), surface),
            )
        brand = {"corporate": "知习行", "education": "知习行教育", "lab": "知行实验室"}.get(site["siteId"], site["siteId"])
        config = {
            "siteId": site["siteId"],
            "tenantId": site["tenantId"],
            "hosts": site["hosts"],
            "locale": site["locale"],
            "theme": site["theme"],
            "navigation": site["navigation"],
            "revision": site["revision"],
            "brand": brand,
            "icp": "备案信息待配置",
        }
        conn.execute(
            """
            INSERT OR IGNORE INTO site_revisions (site_id, version, state, locale, configuration, published_at)
            VALUES (?, ?, 'published', ?, ?, ?)
            """,
            (site["siteId"], site["revision"], site["locale"], json.dumps(config, ensure_ascii=False), _now()),
        )
        conn.execute(
            "INSERT OR IGNORE INTO published_pointers (site_id, locale, version) VALUES (?, ?, ?)",
            (site["siteId"], site["locale"], site["revision"]),
        )
        for route, page in pages[site["siteId"]].items():
            conn.execute(
                """
                INSERT OR IGNORE INTO page_revisions (site_id, route, revision, locale, seo, blocks)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    site["siteId"],
                    route,
                    site["revision"],
                    site["locale"],
                    json.dumps(page["seo"], ensure_ascii=False),
                    json.dumps(page["blocks"], ensure_ascii=False),
                ),
            )
    for host, (site_id, surface) in surfaces.items():
        conn.execute(
            "INSERT OR IGNORE INTO site_domains (host, site_id, verified_at, is_primary, surface) VALUES (?, ?, ?, 0, ?)",
            (host, site_id, _now(), surface),
        )
    conn.commit()
