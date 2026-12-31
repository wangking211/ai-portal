"""Controlled legacy-route redirects for the 知习行官网 V1.0 migration.

Maps removed `content/004a` corporate routes to their new task-pack routes.
The public router only applies a redirect when the old route is gone from the
published site AND the new target route is published, so existing rev1/rev2
content stays reachable until the new website revision is actually published.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .content_schema import normalize_route
from .paths import REPO_ROOT

DEFAULT_REDIRECTS_PATH = REPO_ROOT / "content" / "website-v1" / "redirects.json"
MAX_REDIRECTS_PER_SITE = 200


def validate_redirect_map(data: object) -> dict[str, dict[str, str]]:
    if not isinstance(data, dict) or data.get("schemaVersion") != "portal.redirects/v1":
        raise ValueError("redirects schemaVersion must be portal.redirects/v1")
    sites = data.get("sites")
    if not isinstance(sites, dict):
        raise ValueError("redirects sites must be an object")
    cleaned: dict[str, dict[str, str]] = {}
    for site_id, mapping in sites.items():
        if not isinstance(site_id, str) or not site_id or len(site_id) > 64:
            raise ValueError("invalid redirect site id")
        if not isinstance(mapping, dict) or len(mapping) > MAX_REDIRECTS_PER_SITE:
            raise ValueError(f"invalid redirect map for {site_id}")
        out: dict[str, str] = {}
        for source, target in mapping.items():
            if not isinstance(source, str) or not isinstance(target, str):
                raise ValueError(f"redirect entries for {site_id} must be text")
            source_route = normalize_route(source)
            target_route = normalize_route(target)
            if source_route != source or target_route != target:
                raise ValueError(f"redirect routes must be normalized: {source}")
            if source_route == target_route:
                raise ValueError(f"redirect loop: {source}")
            out[source_route] = target_route
        for target in out.values():
            if target in out:
                raise ValueError(f"redirect chain not allowed: {target}")
        cleaned[site_id] = out
    return cleaned


@lru_cache(maxsize=8)
def _load_cached(path_str: str) -> dict[str, dict[str, str]]:
    path = Path(path_str)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    try:
        return validate_redirect_map(data)
    except ValueError:
        return {}


def load_redirect_map(path: str | Path | None = None) -> dict[str, dict[str, str]]:
    target = Path(path) if path is not None else DEFAULT_REDIRECTS_PATH
    return _load_cached(str(target.resolve()))


def redirect_target(site_id: str, path: str) -> str | None:
    try:
        normalized = normalize_route(path)
    except ValueError:
        return None
    mapping = load_redirect_map().get(site_id) or {}
    return mapping.get(normalized)
