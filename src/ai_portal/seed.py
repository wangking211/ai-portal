from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from .config import Settings
from .media_upload import generate_image_variants, inspect_image, sha256_hex, store_blob
from .passwords import hash_password
from .paths import REPO_ROOT, resource_dir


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
                "INSERT OR IGNORE INTO site_domains (host, site_id, verified_at, is_primary, surface, verification_state, tls_state, last_checked_at) VALUES (?, ?, ?, 1, 'public', 'verified', 'ready', ?)",
                (host, site["siteId"], _now(), _now()),
            )
        for host, surface in extra_hosts.get(site["siteId"], []):
            conn.execute(
                "INSERT OR IGNORE INTO site_domains (host, site_id, verified_at, is_primary, surface, verification_state, tls_state, last_checked_at) VALUES (?, ?, ?, 0, ?, 'verified', 'ready', ?)",
                (host, site["siteId"], _now(), surface, _now()),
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
            "INSERT OR IGNORE INTO site_domains (host, site_id, verified_at, is_primary, surface, verification_state, tls_state, last_checked_at) VALUES (?, ?, ?, 0, ?, 'verified', 'ready', ?)",
            (host, site_id, _now(), surface, _now()),
        )
    conn.commit()
    if settings is not None and settings.catalog_seed:
        seed_catalog_drafts(conn, settings)


def seed_catalog_drafts(conn: sqlite3.Connection, settings: Settings) -> None:
    """Seed AP-PORTAL-004A candidate drafts without touching published pointers or existing revisions.

    Only runs when AI_PORTAL_CATALOG_SEED is explicitly enabled (default in local development).
    Existing sites that already have revisions beyond the initial seed are left untouched.
    Media is registered as review_required; publishing remains blocked until a reviewer approves it.
    """
    content = REPO_ROOT / "content" / "004a"
    bundle_path = content / "config" / "draft_bundle.json"
    assets_path = content / "config" / "assets.json"
    if not bundle_path.exists() or not assets_path.exists():
        return
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    assets = json.loads(assets_path.read_text(encoding="utf-8"))
    for site in bundle.get("sites", []):
        site_id = site.get("id")
        if not site_id:
            continue
        row = conn.execute("SELECT * FROM sites WHERE site_id = ?", (site_id,)).fetchone()
        if not row or not row["organization_id"]:
            continue
        tenant_id = row["tenant_id"]
        locale = site.get("locale") or row["locale"]
        for asset in assets:
            asset_id = str(asset.get("id") or "")
            rel = str(asset.get("path") or "")
            if not asset_id or not rel.startswith("assets/"):
                continue
            source_path = content / rel
            if not source_path.is_file():
                continue
            data = source_path.read_bytes()
            try:
                mime, ext, width, height = inspect_image(data)
            except ValueError:
                continue
            storage_path = store_blob(settings.data_dir, site_id, asset_id, ext, data)
            try:
                variants = generate_image_variants(settings.data_dir, site_id, asset_id, data)
            except Exception:
                variants = {}
            conn.execute(
                """
                INSERT OR IGNORE INTO media_assets (
                  site_id, asset_id, tenant_id, filename, mime, size, sha256, width, height, alt, source, license,
                  approval_state, created_by, approved_by, approved_at, created_at, storage_path, variants
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'review_required', 'seed', NULL, NULL, ?, ?, ?)
                """,
                (
                    site_id,
                    asset_id,
                    tenant_id,
                    source_path.name,
                    mime,
                    len(data),
                    sha256_hex(data),
                    width,
                    height,
                    str(asset.get("alt") or ""),
                    str(asset.get("source") or ""),
                    str(asset.get("license") or ""),
                    _now(),
                    storage_path,
                    json.dumps(variants, ensure_ascii=False, separators=(",", ":")),
                ),
            )
        existing = conn.execute(
            "SELECT MAX(version) AS max_version FROM site_revisions WHERE site_id = ? AND locale = ?",
            (site_id, locale),
        ).fetchone()
        if existing and int(existing["max_version"] or 0) > 1:
            continue
        published = conn.execute(
            "SELECT * FROM site_revisions WHERE site_id = ? AND locale = ? ORDER BY version ASC LIMIT 1",
            (site_id, locale),
        ).fetchone()
        if not published:
            continue
        config = json.loads(published["configuration"])
        config["brand"] = site.get("brand") or config.get("brand")
        config["theme"] = site.get("theme") or config.get("theme")
        config["navigation"] = [
            {"label": item[0], "path": item[1]} if isinstance(item, (list, tuple)) else item
            for item in (site.get("navigation") or [])
        ]
        home = (site.get("pages") or {}).get("/") or {}
        if home.get("seo"):
            config["defaultSeo"] = home["seo"]
        hosts = [
            item["host"]
            for item in conn.execute("SELECT host FROM site_domains WHERE site_id = ?", (site_id,)).fetchall()
        ]
        preferred_app_host = None
        if any(str(host).endswith(".portal.test") for host in hosts):
            preferred_app_host = "app.portal.test"
        elif any(str(host).endswith(".example.test") for host in hosts):
            preferred_app_host = "app.example.test"
        for origin in settings.frontend_origins:
            if not origin.startswith(("http://app.", "https://app.")):
                continue
            if preferred_app_host and preferred_app_host not in origin:
                continue
            config["appOrigin"] = origin.rstrip("/")
            break
        config["revision"] = 2
        conn.execute(
            """
            INSERT OR IGNORE INTO site_revisions (site_id, version, state, locale, configuration, published_at, edit_version, schema_version)
            VALUES (?, 2, 'draft', ?, ?, NULL, 1, 'portal.cms/v2')
            """,
            (site_id, locale, json.dumps(config, ensure_ascii=False)),
        )
        for route, page in (site.get("pages") or {}).items():
            conn.execute(
                """
                INSERT OR IGNORE INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version)
                VALUES (?, ?, 2, ?, ?, ?, 'portal.cms/v2')
                """,
                (
                    site_id,
                    route,
                    locale,
                    json.dumps(page.get("seo") or {}, ensure_ascii=False),
                    json.dumps(page.get("blocks") or [], ensure_ascii=False),
                ),
            )
    conn.commit()
