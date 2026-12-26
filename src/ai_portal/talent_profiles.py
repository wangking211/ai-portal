from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .paths import REPO_ROOT

CONTENT_ROOT = REPO_ROOT / "content" / "004b"


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_portal_profiles() -> dict[str, Any]:
    return _read_json(CONTENT_ROOT / "config" / "portal_profiles.json")


@lru_cache(maxsize=1)
def load_design_profiles() -> dict[str, Any]:
    return _read_json(CONTENT_ROOT / "config" / "design_profiles.json")


@lru_cache(maxsize=1)
def load_mobile_profiles() -> dict[str, Any]:
    return _read_json(CONTENT_ROOT / "config" / "mobile_profiles.json")


def list_profiles() -> list[dict[str, Any]]:
    portal = load_portal_profiles()
    design = load_design_profiles().get("profiles") or {}
    items: list[dict[str, Any]] = []
    for profile in portal.get("profiles") or []:
        site_id = profile.get("siteId")
        item = dict(profile)
        item["design"] = design.get(site_id) or {}
        items.append(item)
    return items


def profile_for_site(site_id: str) -> dict[str, Any] | None:
    design = (load_design_profiles().get("profiles") or {}).get(site_id)
    portal = next((item for item in (load_portal_profiles().get("profiles") or []) if item.get("siteId") == site_id), None)
    if not design and not portal:
        return None
    mobile_labels = (design or {}).get("mobileNav") or ["首页", "培养", "课程", "咨询"]
    special = (design or {}).get("special") or []
    special_route = special[0]["route"] if special else "/programs"
    paths = ["/", "/programs", special_route, "/contact"]
    mobile_nav = [{"label": label, "path": path} for label, path in zip(mobile_labels, paths)]
    return {
        "siteId": site_id,
        "theme": (design or {}).get("theme"),
        "layout": (design or {}).get("layout") or "institutional",
        "palette": (design or {}).get("palette") or {},
        "mobileNav": mobile_nav,
        "proposedDomain": (portal or {}).get("domain"),
        "phase": (portal or {}).get("phase"),
        "brand": (portal or {}).get("brand"),
    }


def profile_for_theme(theme: str) -> dict[str, Any] | None:
    for site_id, design in (load_design_profiles().get("profiles") or {}).items():
        if design.get("theme") == theme:
            return profile_for_site(site_id)
    return None


def bundle_path(site_id: str) -> Path:
    return CONTENT_ROOT / "bundles" / f"{site_id}.json"
