"""Strict, side-effect free validation for CMS v2 catalog imports (dry-run + draft)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .content_schema import (
    ID_RE,
    SCHEMA_V2,
    normalize_route,
    validate_blocks,
    validate_locale,
    validate_seo,
)
from .paths import REPO_ROOT

ALLOWED_BUNDLE_KEYS = {"schemaVersion", "publicationState", "sites"}
ALLOWED_SITE_KEYS = {"id", "brand", "theme", "locale", "proposedDomain", "navigation", "state", "pages"}
ALLOWED_PAGE_KEYS = {"seo", "blocks", "schemaVersion"}
MAX_SITES = 4
MAX_PAGES = 400
MAX_BUNDLE_BYTES = 2 * 1024 * 1024


def load_candidate_products() -> set[str]:
    path = REPO_ROOT / "content" / "004a" / "config" / "products.json"
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    return {str(item["id"]) for item in items if isinstance(item, dict) and item.get("id")}


def load_candidate_assets() -> list[dict[str, Any]]:
    path = REPO_ROOT / "content" / "004a" / "config" / "assets.json"
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [item for item in items if isinstance(item, dict)]


def _canonical(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def diff_pages(existing: dict[str, Any] | None, incoming: dict[str, Any]) -> dict[str, list[str]]:
    existing = existing or {}
    added = sorted(route for route in incoming if route not in existing)
    removed = sorted(route for route in existing if route not in incoming)
    changed = sorted(
        route
        for route in incoming
        if route in existing
        and _canonical({"seo": existing[route].get("seo"), "blocks": existing[route].get("blocks")})
        != _canonical({"seo": incoming[route].get("seo"), "blocks": incoming[route].get("blocks")})
    )
    unchanged = sorted(route for route in incoming if route in existing and route not in changed)
    return {"added": added, "changed": changed, "removed": removed, "unchanged": unchanged}


def validate_bundle(
    bundle: Any,
    *,
    site_id: str,
    media_ids: set[str] | None,
    known_products: set[str] | None = None,
    existing_pages: dict[str, Any] | None = None,
    allowed_external_hosts: set[str] | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    if known_products is None:
        known_products = load_candidate_products()
    if not isinstance(bundle, dict):
        return {
            "ok": False,
            "errors": ["bundle must be an object"],
            "pages": {},
            "site": None,
            "summary": {"pages": 0, "blocks": 0, "mediaRefs": 0},
            "diff": {"added": [], "changed": [], "removed": [], "unchanged": []},
            "warnings": [],
        }
    unknown_bundle = set(bundle) - ALLOWED_BUNDLE_KEYS
    if unknown_bundle:
        errors.append(f"bundle: unknown fields {sorted(unknown_bundle)}")
    if bundle.get("schemaVersion") not in {"portal.cms/v2", "portal.cms/v2-proposal"}:
        errors.append("bundle: schemaVersion must be portal.cms/v2")
    if bundle.get("publicationState") != "draft":
        errors.append("bundle: publicationState must be draft")
    sites = bundle.get("sites")
    if not isinstance(sites, list) or not sites or len(sites) > MAX_SITES:
        errors.append("bundle: sites must contain 1-4 site objects")
        sites = sites if isinstance(sites, list) else []
    matches = [item for item in sites if isinstance(item, dict) and item.get("id") == site_id]
    if len(matches) != 1:
        errors.append(f"bundle: exactly one site matching {site_id} is required")
        return {
            "ok": False,
            "errors": errors,
            "pages": {},
            "site": None,
            "summary": {"pages": 0, "blocks": 0, "mediaRefs": 0},
            "diff": diff_pages(existing_pages, {}),
            "warnings": [],
        }
    raw_site = matches[0]
    unknown_site = set(raw_site) - ALLOWED_SITE_KEYS
    if unknown_site:
        errors.append(f"site: unknown fields {sorted(unknown_site)}")
    brand = raw_site.get("brand")
    if not isinstance(brand, str) or not brand.strip() or len(brand.strip()) > 80:
        errors.append("site.brand: invalid")
        brand = ""
    theme = raw_site.get("theme")
    if not isinstance(theme, str) or not theme or len(theme) > 40 or any(char not in "abcdefghijklmnopqrstuvwxyz0123456789-" for char in theme):
        errors.append("site.theme: invalid")
        theme = "brand"
    locale = raw_site.get("locale") or "zh-CN"
    try:
        locale = validate_locale(str(locale))
    except ValueError:
        errors.append("site.locale: unsupported")
        locale = "zh-CN"
    if raw_site.get("state") != "draft":
        errors.append("site.state: must be draft")
    pages_raw = raw_site.get("pages")
    if not isinstance(pages_raw, dict) or not pages_raw or len(pages_raw) > MAX_PAGES:
        errors.append(f"site.pages: must contain 1-{MAX_PAGES} pages")
        pages_raw = {}
    normalized_pages: dict[str, dict[str, Any]] = {}
    normalized_routes: set[str] = set()
    existing_routes: set[str] = set()
    for existing_route in (existing_pages or {}):
        if isinstance(existing_route, str):
            try:
                existing_routes.add(normalize_route(existing_route))
            except ValueError:
                continue
    for raw_route, raw_page in pages_raw.items():
        if not isinstance(raw_route, str):
            errors.append("site.pages: route key must be text")
            continue
        try:
            route = normalize_route(raw_route)
        except ValueError as exc:
            errors.append(f"{raw_route}: {exc}")
            continue
        if route != raw_route:
            errors.append(f"{raw_route}: non-canonical route")
            continue
        normalized_routes.add(route)
    known_routes = normalized_routes | existing_routes
    total_blocks = 0
    media_refs = 0
    for raw_route, raw_page in pages_raw.items():
        try:
            route = normalize_route(raw_route)
        except ValueError:
            continue
        loc = f"{site_id}{route}"
        if not isinstance(raw_page, dict):
            errors.append(f"{loc}: page must be an object")
            continue
        unknown_page = set(raw_page) - ALLOWED_PAGE_KEYS
        if unknown_page:
            errors.append(f"{loc}: unknown page fields {sorted(unknown_page)}")
        try:
            seo = validate_seo(raw_page.get("seo"))
        except ValueError as exc:
            errors.append(f"{loc}: {exc}")
            seo = {"title": "", "description": ""}
        raw_blocks = raw_page.get("blocks")
        try:
            cleaned_blocks = validate_blocks(
                raw_blocks,
                schema_version=SCHEMA_V2,
                media_ids=media_ids,
                known_routes=known_routes,
                known_products=known_products,
                allowed_external_hosts=allowed_external_hosts or set(),
            )
        except ValueError as exc:
            errors.append(f"{loc}.blocks: {exc}")
            cleaned_blocks = raw_blocks if isinstance(raw_blocks, list) else []
        if not cleaned_blocks:
            errors.append(f"{loc}.blocks: at least one block required")
        elif sum(1 for block in cleaned_blocks if isinstance(block, dict) and block.get("type") == "hero") != 1:
            errors.append(f"{loc}.blocks: exactly one hero block required")
        if len(cleaned_blocks) < 2 and route != "/":
            errors.append(f"{loc}.blocks: detail pages need at least two blocks")
        total_blocks += len(cleaned_blocks) if isinstance(cleaned_blocks, list) else 0
        if isinstance(cleaned_blocks, list):
            for block in cleaned_blocks:
                if not isinstance(block, dict):
                    continue
                if block.get("assetId"):
                    media_refs += 1
                for item in block.get("items") or []:
                    if isinstance(item, dict) and item.get("assetId"):
                        media_refs += 1
        normalized_pages[route] = {"seo": seo, "blocks": cleaned_blocks, "schemaVersion": SCHEMA_V2}
    navigation_raw = raw_site.get("navigation")
    navigation: list[dict[str, str]] = []
    if not isinstance(navigation_raw, list) or not navigation_raw or len(navigation_raw) > 12:
        errors.append("site.navigation: must contain 1-12 entries")
    else:
        for index, item in enumerate(navigation_raw):
            if isinstance(item, (list, tuple)) and len(item) == 2:
                label, path = item
            elif isinstance(item, dict) and set(item) <= {"label", "path"}:
                label, path = item.get("label"), item.get("path")
            else:
                errors.append(f"site.navigation[{index}]: invalid entry")
                continue
            if not isinstance(label, str) or not label.strip() or len(label.strip()) > 40:
                errors.append(f"site.navigation[{index}]: invalid label")
                continue
            if not isinstance(path, str):
                errors.append(f"site.navigation[{index}]: invalid path")
                continue
            try:
                normalized = normalize_route(path)
            except ValueError:
                errors.append(f"site.navigation[{index}]: invalid path")
                continue
            if normalized not in known_routes:
                errors.append(f"site.navigation[{index}]: missing route {normalized}")
                continue
            navigation.append({"label": label.strip(), "path": normalized})
    if "/" not in normalized_routes:
        errors.append("site.pages: home route / required")
    if not isinstance(raw_site.get("proposedDomain", ""), str):
        errors.append("site.proposedDomain: must be text")
    diff = diff_pages(existing_pages, normalized_pages)
    result = {
        "ok": not errors,
        "errors": errors,
        "site": {
            "id": site_id,
            "brand": brand,
            "theme": theme,
            "locale": locale,
            "navigation": navigation,
            "pages": normalized_pages,
        },
        "pages": normalized_pages,
        "summary": {
            "pages": len(normalized_pages),
            "blocks": total_blocks,
            "mediaRefs": media_refs,
            "navigation": len(navigation),
            "products": len(known_products),
        },
        "diff": diff,
        "warnings": ["proposedDomain is advisory only and never applied to host registry"],
    }
    return result
