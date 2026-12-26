from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

ALLOWED_LOCALES = {"zh-CN", "en-US"}
SCHEMA_V1 = "portal.cms/v1"
SCHEMA_V2 = "portal.cms/v2"
SCHEMA_VERSION = SCHEMA_V2

V2_BLOCK_TYPES = {
    "hero",
    "cards",
    "product_matrix",
    "solutions",
    "course_catalog",
    "feature_split",
    "feature_list",
    "timeline",
    "cta",
    "lead_form",
    "content_ref",
}
LEGACY_BLOCK_TYPES = {"faq", "program_path"}
ALLOWED_BLOCK_TYPES = V2_BLOCK_TYPES | LEGACY_BLOCK_TYPES
RESERVED_ROUTE_PREFIXES = {"api", "auth", "admin", "workspace", "rp", "preview", "static", "_next"}
SHOWCASE_ROUTE_PREFIXES = {"works", "u", "org", "market"}

ROUTE_RE = re.compile(r"^/(?:[a-z0-9]+(?:-[a-z0-9]+)*)?(?:/(?:[a-z0-9]+(?:-[a-z0-9]+)*))*$")
SAFE_INTERNAL = re.compile(r"^/(?!/)(?!api(?:/|$))(?!auth(?:/|$))(?!admin(?:/|$))[A-Za-z0-9/_-]*$")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
BLOCK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
HTML_TAG_RE = re.compile(r"<\s*/?\s*[A-Za-z!]")

CARD_TYPES = {"cards", "product_matrix", "solutions", "course_catalog"}
LIST_TYPES = {"feature_list", "timeline"}
CARD_VARIANTS = {"grid", "featured", "compact", "editorial", "directory"}
ITEM_FIELDS = {"title", "body", "category", "status", "assetId", "href", "productId"}
TYPE_FIELDS: dict[str, set[str]] = {
    "hero": {"id", "type", "title", "body", "kicker", "assetId", "variant", "actions"},
    "cards": {"id", "type", "title", "variant", "items"},
    "product_matrix": {"id", "type", "title", "variant", "items"},
    "solutions": {"id", "type", "title", "variant", "items"},
    "course_catalog": {"id", "type", "title", "variant", "items"},
    "feature_split": {"id", "type", "title", "body", "assetId"},
    "feature_list": {"id", "type", "title", "items"},
    "timeline": {"id", "type", "title", "items"},
    "cta": {"id", "type", "title", "body", "href", "label"},
    "lead_form": {"id", "type"},
    "content_ref": {"id", "type", "entityId", "revision", "releaseId", "title"},
    # legacy v1 blocks remain recognized for historical revisions
    "faq": {"id", "type", "title", "items"},
    "program_path": {"id", "type", "title", "items"},
}
ACTION_FIELDS = {"label", "href"}


def normalize_route(route: str | None) -> str:
    value = (route or "/").strip() or "/"
    if not value.startswith("/"):
        value = "/" + value
    if value != "/" and value.endswith("/"):
        value = value[:-1]
    if len(value) > 200 or "\\" in value or "%" in value or "//" in value or CONTROL_RE.search(value):
        raise ValueError("invalid route")
    if not ROUTE_RE.match(value):
        raise ValueError("invalid route")
    segments = [item for item in value.split("/") if item]
    if any(item in {".", ".."} for item in segments):
        raise ValueError("invalid route")
    if segments and segments[0] in RESERVED_ROUTE_PREFIXES | SHOWCASE_ROUTE_PREFIXES:
        raise ValueError("reserved route")
    return value


def validate_locale(locale: str) -> str:
    if locale not in ALLOWED_LOCALES:
        raise ValueError("unsupported locale")
    return locale


def _safe_href(value: str) -> str:
    href = (value or "").strip()
    if CONTROL_RE.search(href) or "\\" in href:
        raise ValueError("unsafe uri")
    if href.startswith("/") and SAFE_INTERNAL.match(href):
        path = href.split("?", 1)[0].split("#", 1)[0]
        segments = [item for item in path.split("/") if item]
        if not segments or segments[0] not in RESERVED_ROUTE_PREFIXES:
            return href
    parsed = urlparse(href)
    if parsed.scheme.lower() in {"https"} and parsed.netloc and not parsed.username and not parsed.password:
        return href
    raise ValueError("unsafe uri")


def _safe_href_v2(
    value: str,
    *,
    known_routes: set[str] | None,
    allowed_external_hosts: set[str],
) -> str:
    href = (value or "").strip()
    if not href or len(href) > 500 or CONTROL_RE.search(href) or "\\" in href or href.startswith("//"):
        raise ValueError("unsafe uri")
    if href.startswith("#"):
        raise ValueError("unsafe uri")
    if href.startswith("/"):
        if "%" in href or "?" in href or "#" in href:
            raise ValueError("unsafe uri")
        path = normalize_route(href)
        if path != href:
            raise ValueError("unsafe uri")
        if path == "/" or ROUTE_RE.fullmatch(path):
            if known_routes is not None and path not in known_routes:
                raise ValueError("dead internal href")
            return path
        raise ValueError("unsafe uri")
    parsed = urlparse(href)
    if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("unsafe uri")
    if parsed.port not in {None, 443}:
        raise ValueError("unsafe uri")
    if (parsed.hostname or "").lower() not in allowed_external_hosts:
        raise ValueError("external uri host not allowlisted")
    return href


def _text(value: Any, context: str, *, max_length: int, required: bool = False) -> str:
    if value is None:
        text = ""
    elif isinstance(value, str):
        text = value.strip()
    else:
        raise ValueError(f"{context} must be text")
    if required and not text:
        raise ValueError(f"{context} required")
    if len(text) > max_length:
        raise ValueError(f"{context} too long")
    if CONTROL_RE.search(text):
        raise ValueError(f"{context} contains control characters")
    if HTML_TAG_RE.search(text):
        raise ValueError(f"{context} html markup not allowed")
    return text


def _asset_id(value: Any, context: str) -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise ValueError(f"{context} invalid assetId")
    return value


def _deterministic_id(block: dict[str, Any], index: int) -> str:
    existing = block.get("id")
    if isinstance(existing, str) and BLOCK_ID_RE.fullmatch(existing):
        return existing
    return f"b{index + 1:02d}"


def _validate_v2_block(
    block: dict[str, Any],
    index: int,
    *,
    media_ids: set[str] | None,
    known_routes: set[str] | None,
    known_products: set[str] | None,
    allowed_external_hosts: set[str],
) -> dict[str, Any]:
    block_type = block.get("type")
    if block_type not in V2_BLOCK_TYPES:
        raise ValueError(f"unsupported block type: {block_type}")
    context = f"block[{index}]:{block_type}"
    block_id = block.get("id")
    if not isinstance(block_id, str) or not BLOCK_ID_RE.fullmatch(block_id):
        raise ValueError(f"{context} stable id required")
    allowed = TYPE_FIELDS[block_type]
    unknown = set(block) - allowed
    if unknown:
        raise ValueError(f"{context} unknown fields: {sorted(unknown)}")
    out: dict[str, Any] = {"id": block_id, "type": block_type}

    def check_media(value: Any, ctx: str) -> str:
        asset_id = _asset_id(value, ctx)
        if media_ids is not None and asset_id not in media_ids:
            raise ValueError(f"{ctx} unknown asset")
        return asset_id

    def check_href(value: Any, ctx: str) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{ctx} href must be text")
        return _safe_href_v2(
            value,
            known_routes=known_routes,
            allowed_external_hosts=allowed_external_hosts,
        )

    if block_type == "hero":
        out["title"] = _text(block.get("title"), f"{context}.title", max_length=160, required=True)
        out["body"] = _text(block.get("body"), f"{context}.body", max_length=1200)
        if block.get("kicker") is not None:
            out["kicker"] = _text(block.get("kicker"), f"{context}.kicker", max_length=80)
        if block.get("assetId") is not None:
            out["assetId"] = check_media(block.get("assetId"), f"{context}.assetId")
        variant = block.get("variant", "split")
        if variant != "split":
            raise ValueError(f"{context}.variant invalid")
        out["variant"] = variant
        actions = block.get("actions") or []
        if not isinstance(actions, list) or len(actions) > 2:
            raise ValueError(f"{context}.actions invalid")
        cleaned_actions: list[dict[str, str]] = []
        for action_index, action in enumerate(actions):
            if not isinstance(action, dict) or set(action) - ACTION_FIELDS:
                raise ValueError(f"{context}.actions[{action_index}] invalid fields")
            cleaned_actions.append(
                {
                    "label": _text(action.get("label"), f"{context}.actions[{action_index}].label", max_length=40, required=True),
                    "href": check_href(action.get("href"), f"{context}.actions[{action_index}].href"),
                }
            )
        out["actions"] = cleaned_actions
        return out

    if block_type in CARD_TYPES:
        out["title"] = _text(block.get("title"), f"{context}.title", max_length=160, required=True)
        variant = block.get("variant", "grid")
        if not isinstance(variant, str) or variant not in CARD_VARIANTS:
            raise ValueError(f"{context}.variant invalid")
        out["variant"] = variant
        items = block.get("items")
        if not isinstance(items, list) or not items or len(items) > 60:
            raise ValueError(f"{context}.items invalid")
        cleaned_items: list[dict[str, str]] = []
        for item_index, item in enumerate(items):
            item_ctx = f"{context}.items[{item_index}]"
            if not isinstance(item, dict) or set(item) - ITEM_FIELDS:
                raise ValueError(f"{item_ctx} invalid fields")
            entry: dict[str, str] = {
                "title": _text(item.get("title"), f"{item_ctx}.title", max_length=120, required=True),
            }
            if item.get("body") is not None:
                entry["body"] = _text(item.get("body"), f"{item_ctx}.body", max_length=800)
            if item.get("category") is not None:
                entry["category"] = _text(item.get("category"), f"{item_ctx}.category", max_length=40)
            if item.get("status") is not None:
                entry["status"] = _text(item.get("status"), f"{item_ctx}.status", max_length=40)
            if item.get("assetId") is not None:
                entry["assetId"] = check_media(item.get("assetId"), f"{item_ctx}.assetId")
            if item.get("href") is not None:
                entry["href"] = check_href(item.get("href"), f"{item_ctx}.href")
            if item.get("productId") is not None:
                product_id = item.get("productId")
                if not isinstance(product_id, str) or not ID_RE.fullmatch(product_id):
                    raise ValueError(f"{item_ctx}.productId invalid")
                if known_products is not None and product_id not in known_products:
                    raise ValueError(f"{item_ctx}.productId unregistered")
                entry["productId"] = product_id
            cleaned_items.append(entry)
        out["items"] = cleaned_items
        return out

    if block_type == "feature_split":
        out["title"] = _text(block.get("title"), f"{context}.title", max_length=160, required=True)
        out["body"] = _text(block.get("body"), f"{context}.body", max_length=2000)
        if block.get("assetId") is not None:
            out["assetId"] = check_media(block.get("assetId"), f"{context}.assetId")
        return out

    if block_type in LIST_TYPES:
        out["title"] = _text(block.get("title"), f"{context}.title", max_length=160, required=True)
        items = block.get("items")
        if not isinstance(items, list) or not items or len(items) > 24:
            raise ValueError(f"{context}.items invalid")
        cleaned_list: list[dict[str, str]] = []
        for item_index, item in enumerate(items):
            item_ctx = f"{context}.items[{item_index}]"
            if not isinstance(item, dict) or set(item) - {"title", "body"}:
                raise ValueError(f"{item_ctx} invalid fields")
            entry = {"title": _text(item.get("title"), f"{item_ctx}.title", max_length=160, required=True)}
            if item.get("body") is not None:
                entry["body"] = _text(item.get("body"), f"{item_ctx}.body", max_length=800)
            cleaned_list.append(entry)
        out["items"] = cleaned_list
        return out

    if block_type == "cta":
        out["title"] = _text(block.get("title"), f"{context}.title", max_length=160, required=True)
        if block.get("body") is not None:
            out["body"] = _text(block.get("body"), f"{context}.body", max_length=800)
        out["href"] = check_href(block.get("href"), f"{context}.href")
        out["label"] = _text(block.get("label"), f"{context}.label", max_length=40, required=True)
        return out

    if block_type == "lead_form":
        return out

    if block_type == "content_ref":
        entity_id = _text(block.get("entityId"), f"{context}.entityId", max_length=80, required=True)
        if not entity_id.replace("-", "").replace("_", "").isalnum():
            raise ValueError(f"{context}.entityId invalid")
        revision = block.get("revision")
        release_id = block.get("releaseId")
        if release_id is not None:
            release_id = _text(release_id, f"{context}.releaseId", max_length=80, required=True)
        if (not isinstance(revision, int) or revision < 1) and not release_id:
            raise ValueError(f"{context}.revision pin required")
        out["entityId"] = entity_id
        if isinstance(revision, int) and revision >= 1:
            out["revision"] = revision
        if release_id:
            out["releaseId"] = release_id
        if block.get("title") is not None:
            out["title"] = _text(block.get("title"), f"{context}.title", max_length=160)
        return out

    raise ValueError(f"unsupported block type: {block_type}")


CARD_TITLE_DEFAULTS = {
    "cards": "内容",
    "product_matrix": "产品",
    "solutions": "方案",
    "course_catalog": "课程",
}
LIST_TITLE_DEFAULTS = {
    "feature_list": "要点",
    "timeline": "流程",
    "faq": "常见问题",
    "program_path": "培养路径",
}


def normalize_legacy_blocks(blocks: list[Any]) -> list[Any]:
    """Map historical v1 snapshot fields onto CMS v2 before draft save.

    Import bundles stay strict. This only lets editors save already-published
    snapshots that still use name/summary, untitled card groups, or legacy
    faq/program_path blocks.
    """
    if not isinstance(blocks, list):
        return blocks
    normalized: list[Any] = []
    for index, block in enumerate(blocks):
        if not isinstance(block, dict):
            normalized.append(block)
            continue
        item = dict(block)
        block_type = item.get("type")
        if not item.get("id"):
            item["id"] = _deterministic_id(item, index)
        if block_type == "faq":
            item["type"] = "feature_list"
            block_type = "feature_list"
        elif block_type == "program_path":
            item["type"] = "timeline"
            block_type = "timeline"
        if block_type in CARD_TYPES:
            if not str(item.get("title") or "").strip():
                item["title"] = CARD_TITLE_DEFAULTS.get(str(block_type), "内容")
            item.setdefault("variant", "grid")
            cleaned_items: list[Any] = []
            for entry in item.get("items") or []:
                if not isinstance(entry, dict):
                    cleaned_items.append(entry)
                    continue
                next_item = dict(entry)
                if not str(next_item.get("title") or "").strip() and next_item.get("name"):
                    next_item["title"] = next_item.get("name")
                next_item.pop("name", None)
                if next_item.get("body") is None and next_item.get("summary") is not None:
                    next_item["body"] = next_item.get("summary")
                next_item.pop("summary", None)
                cleaned_items.append(next_item)
            item["items"] = cleaned_items
        elif block_type in {"feature_list", "timeline"}:
            if not str(item.get("title") or "").strip():
                item["title"] = LIST_TITLE_DEFAULTS.get(str(block.get("type") or block_type), "要点")
            cleaned_list: list[Any] = []
            for entry in item.get("items") or []:
                if not isinstance(entry, dict):
                    cleaned_list.append(entry)
                    continue
                next_item = {"title": entry.get("title") or entry.get("name") or ""}
                body = entry.get("body") if entry.get("body") is not None else entry.get("summary")
                if body is not None:
                    next_item["body"] = body
                cleaned_list.append(next_item)
            item["items"] = cleaned_list
        elif block_type == "hero":
            item.setdefault("variant", "split")
            item.setdefault("actions", item.get("actions") or [])
        normalized.append(item)
    return normalized


def validate_blocks(
    blocks: list[Any],
    *,
    schema_version: str | None = None,
    media_ids: set[str] | None = None,
    known_routes: set[str] | None = None,
    known_products: set[str] | None = None,
    allowed_external_hosts: set[str] | None = None,
) -> list[dict[str, Any]]:
    if not isinstance(blocks, list):
        raise ValueError("blocks must be a list")
    if len(blocks) > 80:
        raise ValueError("too many blocks")
    is_v2 = schema_version == SCHEMA_V2
    if schema_version not in {None, SCHEMA_V1, SCHEMA_V2}:
        raise ValueError("unsupported schemaVersion")
    if schema_version is None:
        is_v2 = any(
            isinstance(block, dict)
            and ("id" in block or block.get("type") in {"feature_split", "feature_list", "timeline"})
            for block in blocks
        )
    cleaned: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, block in enumerate(blocks):
        if not isinstance(block, dict):
            raise ValueError("block must be an object")
        block_type = block.get("type")
        if block_type not in ALLOWED_BLOCK_TYPES:
            raise ValueError(f"unsupported block type: {block_type}")
        if is_v2:
            cleaned_block = _validate_v2_block(
                block,
                index,
                media_ids=media_ids,
                known_routes=known_routes,
                known_products=known_products,
                allowed_external_hosts=allowed_external_hosts or set(),
            )
            block_id = cleaned_block["id"]
            if block_id in seen_ids:
                raise ValueError(f"duplicate block id: {block_id}")
            seen_ids.add(block_id)
            cleaned.append(cleaned_block)
            continue
        # v1 compatibility: preserve unknown fields but validate known links and add deterministic IDs.
        item = dict(block)
        item["id"] = _deterministic_id(block, index)
        if item["id"] in seen_ids:
            raise ValueError(f"duplicate block id: {item['id']}")
        seen_ids.add(item["id"])
        if "href" in item:
            item["href"] = _safe_href(str(item["href"]))
        if block_type in {"cards", "product_matrix", "faq", "course_catalog", "program_path", "solutions", "feature_list", "timeline"}:
            items = item.get("items") or []
            if not isinstance(items, list):
                raise ValueError("items must be a list")
            next_items: list[Any] = []
            for entry in items:
                if isinstance(entry, dict):
                    entry = dict(entry)
                    if entry.get("href"):
                        entry["href"] = _safe_href(str(entry["href"]))
                next_items.append(entry)
            item["items"] = next_items
        actions = item.get("actions")
        if isinstance(actions, list):
            next_actions = []
            for action in actions:
                if isinstance(action, dict):
                    action = dict(action)
                    if action.get("href"):
                        action["href"] = _safe_href(str(action["href"]))
                next_actions.append(action)
            item["actions"] = next_actions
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


def iter_block_references(blocks: list[Any]):
    """Yield (kind, value, location) for media/product/href references."""
    if not isinstance(blocks, list):
        return
    for block_index, block in enumerate(blocks):
        if not isinstance(block, dict):
            continue
        location = f"block[{block_index}]:{block.get('type')}"
        if block.get("assetId"):
            yield "assetId", block["assetId"], f"{location}.assetId"
        if block.get("productId"):
            yield "productId", block["productId"], f"{location}.productId"
        if block.get("href"):
            yield "href", block["href"], f"{location}.href"
        for item_index, item in enumerate(block.get("items") or []):
            if not isinstance(item, dict):
                continue
            item_ctx = f"{location}.items[{item_index}]"
            if item.get("assetId"):
                yield "assetId", item["assetId"], f"{item_ctx}.assetId"
            if item.get("productId"):
                yield "productId", item["productId"], f"{item_ctx}.productId"
            if item.get("href"):
                yield "href", item["href"], f"{item_ctx}.href"
        for action_index, action in enumerate(block.get("actions") or []):
            if isinstance(action, dict) and action.get("href"):
                yield "href", action["href"], f"{location}.actions[{action_index}].href"
