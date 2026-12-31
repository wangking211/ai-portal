"""Validate and apply the 知习行官网 V1.0 configuration bundle as a CMS draft.

Reuses the same strict importer (`validate_bundle`) and draft writer
(`PortalStore.apply_draft_changes`) as the admin import API. Never publishes;
an editor/reviewer still completes review and publication through the CMS.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .cms_import import MAX_BUNDLE_BYTES, load_candidate_products, validate_bundle
from .content_schema import SCHEMA_V2
from .paths import REPO_ROOT
from .portal_store import PortalStore

DEFAULT_BUNDLE = REPO_ROOT / "content" / "website-v1" / "bundle.json"


def load_website_bundle(path: Path | str | None = None) -> dict[str, Any]:
    bundle_path = Path(path) if path else DEFAULT_BUNDLE
    raw = bundle_path.read_bytes()
    if len(raw) > MAX_BUNDLE_BYTES:
        raise ValueError("bundle too large")
    bundle = json.loads(raw.decode("utf-8"))
    if not isinstance(bundle, dict):
        raise ValueError("bundle must be an object")
    return bundle


def validate_website_bundle(
    store: PortalStore,
    bundle: dict[str, Any],
    *,
    site_id: str = "corporate",
    locale: str = "zh-CN",
) -> dict[str, Any]:
    current = store.draft_site(site_id, locale) or store.published_site(site_id, locale)
    return validate_bundle(
        bundle,
        site_id=site_id,
        media_ids=store.media_ids(site_id),
        known_products=load_candidate_products(),
        existing_pages=(current or {}).get("pages", {}),
    )


def apply_website_bundle(
    conn: sqlite3.Connection,
    bundle: dict[str, Any],
    *,
    site_id: str = "corporate",
    locale: str = "zh-CN",
    mode: str = "replace",
    dry_run: bool = True,
    base_published_revision: int | None = None,
    expected_edit_version: int | None = None,
) -> dict[str, Any]:
    if mode not in {"merge", "replace"}:
        raise ValueError("mode must be merge or replace")
    store = PortalStore(conn)
    result = validate_website_bundle(store, bundle, site_id=site_id, locale=locale)
    if not result["ok"]:
        return {"ok": False, "errors": result["errors"], "diff": result["diff"]}
    outcome: dict[str, Any] = {
        "ok": True,
        "dryRun": dry_run,
        "mode": mode,
        "summary": {key: value for key, value in result["summary"].items() if key != "products"},
        "diff": {key: value for key, value in result["diff"].items() if key in {"added", "changed", "removed"}},
        "removed": result["diff"]["removed"],
    }
    if dry_run:
        return outcome
    site_data = result["site"]
    changes = [{"action": "upsert", "route": route, "page": page} for route, page in result["pages"].items()]
    config = {
        "brand": site_data["brand"],
        "theme": site_data["theme"],
        "navigation": site_data["navigation"],
    }
    row = conn.execute("SELECT tenant_id FROM sites WHERE site_id = ?", (site_id,)).fetchone()
    tenant_id = row["tenant_id"] if row is not None else None
    version, edit_version = store.apply_draft_changes(
        site_id,
        locale,
        changes,
        expected_edit_version=expected_edit_version,
        base_published_revision=base_published_revision,
        config=config,
        mode=mode,
        replace_confirm=mode == "replace",
        schema_version=SCHEMA_V2,
        known_products=load_candidate_products(),
        audit={"actor": "cli:apply_website_bundle", "tenant_id": tenant_id, "resource": site_id, "action": "import_draft"},
    )
    outcome["revision"] = version
    outcome["editVersion"] = edit_version
    return outcome
