from __future__ import annotations

import json
from typing import Any

from .cms_import import load_candidate_assets, load_candidate_products, validate_bundle
from .content_schema import SCHEMA_V2
from .media_upload import generate_image_variants, inspect_image, sha256_hex, store_blob
from .paths import REPO_ROOT
from .portal_store import PortalStore
from .talent_profiles import bundle_path, profile_for_site


def register_profile_media(store: PortalStore, settings, site_id: str, tenant_id: str, actor: str) -> list[str]:
    registered: list[str] = []
    assets = load_candidate_assets()
    content = REPO_ROOT / "content" / "004a"
    for asset in assets:
        asset_id = str(asset.get("id") or "")
        rel = str(asset.get("path") or "")
        if not asset_id or not rel.startswith("assets/"):
            continue
        if store.get_media(site_id, asset_id):
            registered.append(asset_id)
            continue
        source_path = content / rel
        if not source_path.is_file():
            continue
        data = source_path.read_bytes()
        mime, ext, width, height = inspect_image(data)
        storage_path = store_blob(settings.data_dir, site_id, asset_id, ext, data)
        try:
            variants = generate_image_variants(settings.data_dir, site_id, asset_id, data)
        except Exception:
            variants = {}
        store.conn.execute(
            """
            INSERT OR IGNORE INTO media_assets (
              site_id, asset_id, tenant_id, filename, mime, size, sha256, width, height, alt, source, license,
              approval_state, created_by, approved_by, approved_at, created_at, storage_path, variants
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'review_required', ?, NULL, NULL, datetime('now'), ?, ?)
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
                actor,
                storage_path,
                json.dumps(variants, ensure_ascii=False, separators=(",", ":")),
            ),
        )
        registered.append(asset_id)
    store.conn.commit()
    return registered


def create_talent_draft(
    store: PortalStore,
    settings,
    *,
    site_id: str,
    tenant_id: str,
    organization_id: str,
    actor: str,
    locale: str = "zh-CN",
    copy_from: str | None = None,
) -> dict[str, Any]:
    if site_id in {"education", "corporate", "lab"}:
        raise ValueError("education and existing demo sites cannot be rebuilt from talent templates")
    profile = profile_for_site(copy_from or site_id)
    if not profile:
        raise ValueError("unknown talent profile")
    bundle_file = bundle_path(copy_from or site_id)
    if not bundle_file.is_file():
        raise ValueError("talent bundle missing")
    existing = store.conn.execute("SELECT 1 FROM sites WHERE site_id = ?", (site_id,)).fetchone()
    if existing:
        raise RuntimeError("duplicate site")
    store.create_site(
        site_id=site_id,
        tenant_id=tenant_id,
        locale=locale,
        theme=str(profile.get("theme") or "brand"),
        host=None,
        brand=str(profile.get("brand") or site_id),
        organization_id=organization_id,
        activate=False,
        proposed_host=None,
    )
    register_profile_media(store, settings, site_id, tenant_id, actor)
    bundle = json.loads(bundle_file.read_text(encoding="utf-8"))
    result = validate_bundle(
        bundle,
        site_id=copy_from or site_id,
        media_ids=store.media_ids(site_id),
        existing_pages={"/": {"seo": {"title": site_id, "description": site_id}, "blocks": []}},
    )
    if copy_from and copy_from != site_id:
        # Copied templates keep content, but the target site id must match the authorized draft site.
        bundle = dict(bundle)
        sites = []
        for item in bundle.get("sites") or []:
            next_item = dict(item)
            next_item["id"] = site_id
            sites.append(next_item)
        bundle["sites"] = sites
        result = validate_bundle(
            bundle,
            site_id=site_id,
            media_ids=store.media_ids(site_id),
            existing_pages={"/": {"seo": {"title": site_id, "description": site_id}, "blocks": []}},
        )
    if not result["ok"]:
        raise ValueError("; ".join(result["errors"][:8]))
    site_data = result["site"]
    changes = [{"action": "upsert", "route": route, "page": page} for route, page in result["pages"].items()]
    version, edit_version = store.apply_draft_changes(
        site_id,
        locale,
        changes,
        expected_edit_version=1,
        base_published_revision=0,
        config={"brand": site_data["brand"], "theme": site_data["theme"], "navigation": site_data["navigation"]},
        mode="merge",
        schema_version=SCHEMA_V2,
        known_products=load_candidate_products(),
    )
    return {
        "siteId": site_id,
        "status": "draft",
        "revision": version,
        "editVersion": edit_version,
        "pages": result["summary"]["pages"],
        "proposedDomain": profile.get("proposedDomain"),
        "published": False,
        "domainActivated": False,
    }
