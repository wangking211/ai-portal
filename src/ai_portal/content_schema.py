from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

ALLOWED_LOCALES = {"zh-CN", "en-US"}
ALLOWED_BLOCK_TYPES = {
    "hero",
    "cards",
    "product_matrix",
    "cta",
    "lead_form",
    "faq",
    "course_catalog",
    "program_path",
    "solutions",
}
ROUTE_RE = re.compile(r"^/(?:[a-z0-9]+(?:-[a-z0-9]+)*)?(?:/(?:[a-z0-9]+(?:-[a-z0-9]+)*))*$")
SAFE_INTERNAL = re.compile(r"^/(?!/)(?!api(?:/|$))(?!auth(?:/|$))(?!admin(?:/|$))[A-Za-z0-9/_-]*$")


def normalize_route(route: str | None) -> str:
    value = (route or "/").strip() or "/"
    if not value.startswith("/"):
        value = "/" + value
    if value != "/" and value.endswith("/"):
        value = value[:-1]
    if not ROUTE_RE.match(value):
        raise ValueError("invalid route")
    return value


def validate_locale(locale: str) -> str:
    if locale not in ALLOWED_LOCALES:
        raise ValueError("unsupported locale")
    return locale


def _safe_href(value: str) -> str:
    href = (value or "").strip()
    if href.startswith("/") and SAFE_INTERNAL.match(href):
        return href
    parsed = urlparse(href)
    if parsed.scheme in {"https"} and parsed.netloc and not parsed.username:
        return href
    raise ValueError("unsafe uri")


def validate_blocks(blocks: list[Any]) -> list[dict[str, Any]]:
    if not isinstance(blocks, list):
        raise ValueError("blocks must be a list")
    cleaned: list[dict[str, Any]] = []
    for block in blocks:
        if not isinstance(block, dict):
            raise ValueError("block must be an object")
        block_type = block.get("type")
        if block_type not in ALLOWED_BLOCK_TYPES:
            raise ValueError(f"unsupported block type: {block_type}")
        item = dict(block)
        if "href" in item:
            item["href"] = _safe_href(str(item["href"]))
        if block_type in {"cards", "product_matrix", "faq", "course_catalog", "program_path", "solutions"}:
            items = item.get("items") or []
            if not isinstance(items, list):
                raise ValueError("items must be a list")
            for entry in items:
                if isinstance(entry, dict) and entry.get("href"):
                    entry["href"] = _safe_href(str(entry["href"]))
        cleaned.append(item)
    return cleaned


def validate_seo(seo: dict[str, Any] | None) -> dict[str, str]:
    payload = seo or {}
    title = str(payload.get("title") or "").strip()
    description = str(payload.get("description") or "").strip()
    if not title or not description:
        raise ValueError("seo title and description required")
    if len(title) > 120 or len(description) > 300:
        raise ValueError("seo too long")
    return {"title": title, "description": description}
