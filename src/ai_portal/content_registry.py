"""Single metadata/schema registry for Portal content types (006B-01 R1).

Built-in eight kinds stay compatible through the existing typed validators. New kinds
must be declared as versioned, allowlisted packaged schemas validated by JSON Schema
plus semantic hooks; they use the existing content envelope tables and generic API.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from functools import lru_cache
from typing import Any

from . import content_types
from .content_types import validate_typed_payload
from .content_schema import CONTROL_RE, HTML_TAG_RE, SCHEMA_V1, SCHEMA_V2, normalize_legacy_blocks, normalize_route, validate_blocks, validate_seo
from .paths import resource_dir

SCHEMA_VERSION = "portal.content/v1"
ARTICLE_SCHEMA_VERSION = "article/v1"
ARTICLE_KIND = "article"
PAGE_SCHEMA_VERSION = "page/v1"
PAGE_KIND = "page"
SHOWCASE_SCHEMA_VERSION = "showcase/v1"
SHOWCASE_KIND = "showcase"
SHADOW_KINDS = (PAGE_KIND, SHOWCASE_KIND)

SOURCE_LOCKED = {
    "course": ("sourceCourseId", "sourceRevision", "modules", "hours"),
    "program": ("sourceProgramId", "sourceRevision", "courseRefs"),
    "product": ("registryRef", "sourceRegistryId", "capabilityClaimsState"),
    "faculty_profile": (
        "providerRef", "subjectRef", "grantVersion", "consentGrant", "aiTeacherRef", "courseRevision", "knowledgeRevision",
        "publicDisplayName", "verifiedCredentialClaims", "portraitRef", "expiry", "scope", "verificationRef", "kind", "aiLabeled",
    ),
}

CONTENT_TYPES: dict[str, dict[str, Any]] = {
    "course": {
        "label": "课程",
        "description": "课程目录、章节、学时与学习成果（权威字段由 AICourse 投影或审核发布）。",
        "publicPath": "/courses/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["course"]),
        "renderKey": "course-detail",
    },
    "program": {
        "label": "培养方案",
        "description": "引用已发布课程的培养方案组合。",
        "publicPath": "/programs/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["program"]),
        "renderKey": "program-detail",
    },
    "product": {
        "label": "产品",
        "description": "Portal 品牌产品/解决方案介绍，能力声明须可核验。",
        "publicPath": "/products/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["product"]),
        "renderKey": "product-detail",
    },
    "faculty_role": {
        "label": "师资角色",
        "description": "真人/AI 教学角色模板，不虚构真人档案。",
        "publicPath": "/faculty/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["faculty_role"]),
        "renderKey": "faculty-role",
    },
    "faculty_profile": {
        "label": "师资档案",
        "description": "经授权与有效期审核的公开师资档案。",
        "publicPath": "/faculty/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["faculty_profile"]),
        "renderKey": "faculty-profile",
    },
    "project_template": {
        "label": "项目模板",
        "description": "教学任务与量规模板，不是学员作品。",
        "publicPath": "/projects/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["project_template"]),
        "renderKey": "project-template",
    },
    "faq": {
        "label": "FAQ",
        "description": "带来源引用、审核状态与有效期的品牌/教育 FAQ，复用统一内容信封与发布流程。",
        "publicPath": "/faq/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["faq"]),
        "renderKey": "faq-detail",
    },
    "consult_rule": {
        "label": "咨询规则",
        "description": "公开咨询的确定性规则（版本/受众/目标/先修/候选引用/排除项），复用统一发布与回滚。",
        "publicPath": None,
        "overrides": sorted(content_types.OVERRIDE_FIELDS["consult_rule"]),
        "renderKey": None,
        "internalOnly": True,
    },
    "service_offer": {
        "label": "服务套餐",
        "description": "可配置服务详情展示（内容、对象、学习路径、课程大纲、交付标准、咨询入口）；不含价格、订单、支付或权益字段，正式交易由 AICourse 等权威模块负责。",
        "publicPath": "/services/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["service_offer"]),
        "renderKey": "service-offer-detail",
    },
    "case_study": {
        "label": "客户案例",
        "description": "经客户授权确认的案例展示；仅 permissionsStatus=approved 的案例可发布与公开，未授权案例不会出现在公开页面或 API。",
        "publicPath": "/cases/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["case_study"]),
        "renderKey": "case-study-detail",
    },
    "insight": {
        "label": "新闻与洞察",
        "description": "官网新闻、行业观察与实践方法文章：分类、摘要、正文分节、标签、发布/更新日期与 SEO 字段；仅审核发布后公开。",
        "publicPath": "/insights/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["insight"]),
        "renderKey": "insight-detail",
    },
}

ARTICLE_METADATA: dict[str, Any] = {
    "label": "文章",
    "description": "006B-01 R1 fixture 文章类型：严格 schema + 通用 block/SEO，仅隔离测试/开发显式开启。",
    "publicPath": "/articles/{slug}",
    "overrides": ["seo", "summary", "title"],
    "renderKey": "generic-blocks",
    "status": "fixture_only",
    "schemaVersion": ARTICLE_SCHEMA_VERSION,
    "schemaPath": "schemas/article-v1.schema.json",
    "publicFields": ["title", "summary", "seo", "blocks"],
    "lockedSourceFields": [],
    "siteOverrideFields": ["title", "summary", "seo"],
    "routePolicy": {"prefix": "/articles", "collision": "reject"},
    "references": {"allowedKinds": ["course", "product", "program"], "maxDepth": 4, "maxExpansion": 50},
    "blockPolicy": {"allowed": ["hero", "rich_text", "content_ref", "cta", "live_query"], "maxBlocks": 40, "maxDepth": 4, "maxExpansion": 50},
    "liveQueryPolicy": {"allowedKinds": ["course", "product", "program"], "maxLimit": 12, "scope": "current-site-locale", "onlyAuthorizedPublished": True},
    "form": {
        "title": {"widget": "text"},
        "summary": {"widget": "textarea"},
        "seo": {"widget": "object", "fields": {"title": {"widget": "text"}, "description": {"widget": "textarea"}}},
        "blocks": {"widget": "block-list", "allowed": ["hero", "rich_text", "content_ref", "cta", "live_query"]},
    },
    "internalOnly": False,
}

def _builtin_definition(entity_type: str) -> dict[str, Any]:
    meta = CONTENT_TYPES[entity_type]
    definition = {
        "type": entity_type,
        "schemaVersion": SCHEMA_VERSION,
        "versions": [SCHEMA_VERSION],
        "status": "active",
        "schemaPath": None,
        "localized": True,
        "lockedSourceFields": list(SOURCE_LOCKED.get(entity_type, ())),
        "siteOverrideFields": meta["overrides"],
        "routePolicy": {"prefix": (meta.get("publicPath") or "").split("{")[0].rstrip("/") or None, "collision": "reject"} if meta.get("publicPath") else None,
        "references": {"allowedKinds": [], "maxDepth": 0, "maxExpansion": 0},
        "blockPolicy": None,
        "internalOnly": bool(meta.get("internalOnly", False)),
    }
    definition.update(meta)
    try:
        from .content_authz import PUBLIC_FIELDS

        definition["publicFields"] = sorted(PUBLIC_FIELDS.get(entity_type, {}).keys())
    except Exception:
        definition["publicFields"] = []
    return definition


@lru_cache(maxsize=1)
def _article_validator():
    from jsonschema import Draft202012Validator

    schema = json.loads((resource_dir("schemas") / "article-v1.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema), schema


def article_schema() -> dict[str, Any]:
    return copy.deepcopy(_article_validator()[1])


@lru_cache(maxsize=4)
def _schema_validator(filename: str):
    from jsonschema import Draft202012Validator

    schema = json.loads((resource_dir("schemas") / filename).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema), schema


def schema_for(entity_type: str) -> dict[str, Any] | None:
    if entity_type == ARTICLE_KIND:
        return copy.deepcopy(_article_validator()[1])
    if entity_type == PAGE_KIND and _SHADOW_ENABLED:
        return copy.deepcopy(_schema_validator("page-v1.schema.json")[1])
    if entity_type == SHOWCASE_KIND and _SHADOW_ENABLED:
        return copy.deepcopy(_schema_validator("showcase-v1.schema.json")[1])
    return None


def shadow_enabled() -> bool:
    return _SHADOW_ENABLED


def register_fixture_shadow_content(enabled: bool = True) -> None:
    """Opt-in registration of shadow-only page/showcase kinds (never public production).

    Shadow kinds are used only by the isolated importer/reconciler; they are hidden from public
    projections because the importer never creates bindings/releases/pointers. Routes/renderers
    for shadow reads use a separate test-only adapter, not public endpoints.
    """
    global _SHADOW_ENABLED
    from .content_authz import PUBLIC_FIELDS, _page_blocks, _seo_object, _showcase_public

    if enabled:
        _SHADOW_ENABLED = True
        for kind, meta in ((PAGE_KIND, PAGE_METADATA), (SHOWCASE_KIND, SHOWCASE_METADATA)):
            content_types.ENTITY_TYPES.add(kind)
            content_types.OVERRIDE_FIELDS[kind] = set()
            CONTENT_TYPES[kind] = meta
        PUBLIC_FIELDS[PAGE_KIND] = {"title": str, "seo": _seo_object, "blocks": _page_blocks, "sourceSchema": str}
        PUBLIC_FIELDS[SHOWCASE_KIND] = {
            "slug": str, "title": str, "summary": str, "category": str, "creators": list, "preview": lambda value: value if isinstance(value, dict) else None,
            "review_kind": str, "institution_display_name": str, "published_at": str, "commercial_availability": lambda value: "not_for_sale",
            "profile_slug": str,
        }
    else:
        _SHADOW_ENABLED = False
        for kind in SHADOW_KINDS:
            content_types.ENTITY_TYPES.discard(kind)
            content_types.OVERRIDE_FIELDS.pop(kind, None)
            CONTENT_TYPES.pop(kind, None)
            PUBLIC_FIELDS.pop(kind, None)


def article_enabled() -> bool:
    return _ARTICLE_ENABLED


def register_fixture_article(enabled: bool = True) -> None:
    """Opt-in registration of the fixture article kind in the existing content envelope.

    Callers must gate this to non-production environments; no physical table/route module is added.
    """
    global _ARTICLE_ENABLED
    from .content_authz import PUBLIC_FIELDS, _article_blocks, _seo_object

    if enabled:
        _ARTICLE_ENABLED = True
        content_types.ENTITY_TYPES.add(ARTICLE_KIND)
        content_types.OVERRIDE_FIELDS[ARTICLE_KIND] = {"title", "summary", "seo"}
        CONTENT_TYPES[ARTICLE_KIND] = ARTICLE_METADATA
        PUBLIC_FIELDS[ARTICLE_KIND] = {
            "title": str,
            "summary": str,
            "seo": _seo_object,
            "blocks": _article_blocks,
        }
    else:
        _ARTICLE_ENABLED = False
        content_types.ENTITY_TYPES.discard(ARTICLE_KIND)
        content_types.OVERRIDE_FIELDS.pop(ARTICLE_KIND, None)
        CONTENT_TYPES.pop(ARTICLE_KIND, None)
        PUBLIC_FIELDS.pop(ARTICLE_KIND, None)


_ARTICLE_ENABLED = False
_SHADOW_ENABLED = False

PAGE_METADATA: dict[str, Any] = {
    "label": "页面（shadow）",
    "description": "006B-01-R2A shadow page: 复用既有 CMS block 语义与 site-bound route 元数据，不新增页面表/公开路由。",
    "publicPath": None,
    "overrides": [],
    "renderKey": "cms-page",
    "status": "shadow_fixture_only",
    "schemaVersion": PAGE_SCHEMA_VERSION,
    "schemaPath": "schemas/page-v1.schema.json",
    "publicFields": ["title", "seo", "blocks", "sourceSchema"],
    "lockedSourceFields": ["seo", "blocks", "sourceSchema"],
    "siteOverrideFields": [],
    "routePolicy": {"prefix": None, "collision": "reject", "siteBound": True, "rootAllowed": True},
    "references": {"allowedKinds": ["course", "product", "program"], "maxDepth": 4, "maxExpansion": 50},
    "blockPolicy": {"allowed": ["hero", "cards", "product_matrix", "solutions", "course_catalog", "feature_split", "feature_list", "timeline", "cta", "lead_form", "content_ref"], "maxBlocks": 80, "maxDepth": 4, "maxExpansion": 50},
    "form": {"seo": {"widget": "object"}, "blocks": {"widget": "block-list"}},
    "internalOnly": True,
    "shadowOnly": True,
}

SHOWCASE_METADATA: dict[str, Any] = {
    "label": "作品展示（shadow）",
    "description": "006B-01-R2A shadow showcase public projection；源 listing 仍是权威，私密字段不入 payload。",
    "publicPath": None,
    "overrides": [],
    "renderKey": "showcase-projection",
    "status": "shadow_fixture_only",
    "schemaVersion": SHOWCASE_SCHEMA_VERSION,
    "schemaPath": "schemas/showcase-v1.schema.json",
    "publicFields": ["slug", "title", "summary", "category", "creators", "preview", "review_kind", "institution_display_name", "published_at", "commercial_availability", "profile_slug"],
    "lockedSourceFields": ["owner_product", "work_id", "revision_id", "digest", "grant_ref", "grant_version", "author_subject_id", "review_note", "evidence", "transaction"],
    "siteOverrideFields": [],
    "routePolicy": {"prefix": "/works", "collision": "reject", "siteBound": True},
    "references": {"allowedKinds": [], "maxDepth": 0, "maxExpansion": 0},
    "blockPolicy": None,
    "form": {"slug": {"widget": "text"}, "title": {"widget": "text"}, "summary": {"widget": "textarea"}, "category": {"widget": "select"}},
    "internalOnly": True,
    "shadowOnly": True,
}


def registry_types() -> tuple[str, ...]:
    return tuple(CONTENT_TYPES)


def supported_versions(entity_type: str) -> set[str]:
    if entity_type not in CONTENT_TYPES:
        return set()
    if entity_type == ARTICLE_KIND:
        return {ARTICLE_SCHEMA_VERSION}
    if entity_type == PAGE_KIND:
        return {PAGE_SCHEMA_VERSION} if _SHADOW_ENABLED else set()
    if entity_type == SHOWCASE_KIND:
        return {SHOWCASE_SCHEMA_VERSION} if _SHADOW_ENABLED else set()
    return {SCHEMA_VERSION}


def schema_version_for(entity_type: str) -> str:
    if entity_type not in CONTENT_TYPES:
        raise ValueError("unsupported content type")
    if entity_type == ARTICLE_KIND:
        return ARTICLE_SCHEMA_VERSION
    if entity_type == PAGE_KIND:
        return PAGE_SCHEMA_VERSION
    if entity_type == SHOWCASE_KIND:
        return SHOWCASE_SCHEMA_VERSION
    return SCHEMA_VERSION


def is_supported_schema_version(entity_type: str, schema_version: str | None) -> bool:
    if schema_version in {None, ""}:
        return True
    return schema_version in supported_versions(entity_type)


def effective_schema_version(entity_type: str, stored: str | None) -> str | None:
    if stored in {None, ""}:
        if entity_type in {ARTICLE_KIND, PAGE_KIND, SHOWCASE_KIND}:
            return None
        return SCHEMA_VERSION if entity_type in CONTENT_TYPES else None
    return stored if stored in supported_versions(entity_type) else None


def type_definition(entity_type: str) -> dict[str, Any]:
    if entity_type not in CONTENT_TYPES:
        raise ValueError("unsupported content type")
    if entity_type == ARTICLE_KIND:
        return {"type": ARTICLE_KIND, **copy.deepcopy(ARTICLE_METADATA)}
    if entity_type == PAGE_KIND:
        return {"type": PAGE_KIND, **copy.deepcopy(PAGE_METADATA)}
    if entity_type == SHOWCASE_KIND:
        return {"type": SHOWCASE_KIND, **copy.deepcopy(SHOWCASE_METADATA)}
    return _builtin_definition(entity_type)


def registry_snapshot() -> list[dict[str, Any]]:
    return [type_definition(entity_type) for entity_type in CONTENT_TYPES]


def _safe_text(value: Any, context: str, *, max_length: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{context} must be text")
    text = value.strip()
    if not text or len(text) > max_length or CONTROL_RE.search(text) or HTML_TAG_RE.search(text):
        raise ValueError(f"{context} invalid")
    return text


def _article_blocks_public(value: Any) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for block in value if isinstance(value, list) else []:
        if not isinstance(block, dict):
            continue
        kind = block.get("kind")
        data = block.get("data")
        if not isinstance(kind, str) or not isinstance(data, dict) or not isinstance(block.get("id"), str):
            continue
        if kind == "hero":
            blocks.append({"id": block["id"], "kind": kind, "data": {"headline": str(data.get("headline") or ""), "summary": str(data.get("summary") or "")}})
        elif kind == "rich_text":
            blocks.append({"id": block["id"], "kind": kind, "data": {"paragraphs": [str(item) for item in data.get("paragraphs") or []]}})
        elif kind == "content_ref":
            blocks.append({"id": block["id"], "kind": kind, "data": {"entityId": str(data.get("entityId") or ""), "expectedKind": str(data.get("expectedKind") or ""), "locale": str(data.get("locale") or "")}})
        elif kind == "cta":
            blocks.append({"id": block["id"], "kind": kind, "data": {"label": str(data.get("label") or ""), "href": str(data.get("href") or "")}})
    return blocks


def _validate_semantics(entity_type: str, payload: dict[str, Any]) -> None:
    if entity_type != ARTICLE_KIND:
        return
    seen: set[str] = set()
    for index, block in enumerate(payload.get("blocks") or []):
        block_id = block.get("id")
        if block_id in seen:
            raise ValueError(f"blocks[{index}]: duplicate block id")
        seen.add(block_id)
        kind = block.get("kind")
        data = block.get("data") or {}
        if kind == "hero":
            _safe_text(data.get("headline"), f"blocks[{index}].headline", max_length=160)
            _safe_text(data.get("summary"), f"blocks[{index}].summary", max_length=1200)
        elif kind == "rich_text":
            paragraphs = data.get("paragraphs") or []
            if not isinstance(paragraphs, list) or not paragraphs:
                raise ValueError(f"blocks[{index}]: paragraphs required")
            for p_index, paragraph in enumerate(paragraphs):
                _safe_text(paragraph, f"blocks[{index}].paragraphs[{p_index}]", max_length=1800)
        elif kind == "content_ref":
            entity_id = data.get("entityId")
            if not isinstance(entity_id, str) or not entity_id.strip() or len(entity_id) > 160 or CONTROL_RE.search(entity_id):
                raise ValueError(f"blocks[{index}]: content_ref entityId invalid")
            if data.get("expectedKind") not in {"course", "product", "program"}:
                raise ValueError(f"blocks[{index}]: content_ref kind not allowed")
            if data.get("locale") not in {"zh-CN", "en-US"}:
                raise ValueError(f"blocks[{index}]: content_ref locale invalid")
        elif kind == "cta":
            _safe_text(data.get("label"), f"blocks[{index}].label", max_length=80)
            href = data.get("href")
            if not isinstance(href, str) or not href.startswith("/") or href.startswith("//") or "\\" in href or CONTROL_RE.search(href):
                raise ValueError(f"blocks[{index}]: unsafe href")
            try:
                if normalize_route(href) != href:
                    raise ValueError("not normalized")
            except ValueError as exc:
                raise ValueError(f"blocks[{index}]: unsafe href") from exc
        elif kind == "live_query":
            if data.get("allowedKind") not in {"course", "product", "program"}:
                raise ValueError(f"blocks[{index}]: live_query kind not allowed")
            limit = data.get("limit")
            if type(limit) is not int or not (1 <= limit <= 12):
                raise ValueError(f"blocks[{index}]: live_query limit invalid")
    if payload.get("slug") is not None:
        _safe_text(payload.get("slug"), "slug", max_length=64)
    seo = payload.get("seo") or {}
    _safe_text(seo.get("title"), "seo.title", max_length=160)
    _safe_text(seo.get("description"), "seo.description", max_length=320)


def _scan_unsafe_strings(value: Any, context: str = "payload") -> None:
    if isinstance(value, str):
        if CONTROL_RE.search(value) or HTML_TAG_RE.search(value) or "javascript:" in value.lower():
            raise ValueError(f"{context}: unsafe text or markup")
    elif isinstance(value, dict):
        for key, child in value.items():
            _scan_unsafe_strings(child, f"{context}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _scan_unsafe_strings(child, f"{context}[{index}]")


FORBIDDEN_SHOWCASE_KEYS = {
    "owner_product", "work_id", "revision_id", "digest", "grant_ref", "grant_version",
    "author_subject_id", "review_note", "evidence", "transaction", "contributor_subject_ids",
    "tenant_ref", "minor", "adult", "age_verified", "team_consents_complete",
}


def _scan_forbidden_keys(value: Any, context: str = "payload") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if key in FORBIDDEN_SHOWCASE_KEYS:
                raise ValueError(f"{context}: private field not allowed: {key}")
            _scan_forbidden_keys(child, f"{context}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _scan_forbidden_keys(child, f"{context}[{index}]")


def _validate_page_semantics(payload: dict[str, Any]) -> dict[str, Any]:
    seo = validate_seo(payload.get("seo"))
    blocks = payload.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("page blocks required")
    _scan_unsafe_strings(blocks, "page.blocks")
    cleaned = validate_blocks(blocks, schema_version=SCHEMA_V2, allowed_external_hosts=set())
    out: dict[str, Any] = {"seo": seo, "blocks": cleaned, "sourceSchema": payload["sourceSchema"]}
    if payload.get("title") is not None:
        _safe_text(payload.get("title"), "page.title", max_length=160)
        out["title"] = str(payload.get("title")).strip()
    return out


def _validate_showcase_semantics(payload: dict[str, Any]) -> dict[str, Any]:
    _scan_forbidden_keys(payload, "showcase")
    _scan_unsafe_strings(payload, "showcase")
    from .showcase_store import CATEGORIES

    if payload.get("commercial_availability") != "not_for_sale":
        raise ValueError("showcase commercial_availability must be not_for_sale")
    if payload.get("category") not in CATEGORIES:
        raise ValueError("showcase category invalid")
    slug = payload.get("slug")
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", slug):
        raise ValueError("showcase slug invalid")
    preview = payload.get("preview")
    if preview is not None:
        media_id = preview.get("media_id") if isinstance(preview, dict) else None
        if not isinstance(media_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", media_id):
            raise ValueError("showcase preview invalid")
    return {
        "slug": slug,
        "title": payload["title"],
        "summary": payload["summary"],
        "category": payload["category"],
        "creators": copy.deepcopy(payload["creators"]),
        "preview": copy.deepcopy(preview),
        "review_kind": payload["review_kind"],
        "institution_display_name": payload["institution_display_name"],
        "published_at": payload["published_at"],
        "commercial_availability": "not_for_sale",
        "profile_slug": payload["profile_slug"],
    }


def validate_custom_payload(
    entity_type: str, payload: dict[str, Any], *, allow_shadow: bool = False
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    if entity_type == ARTICLE_KIND and _ARTICLE_ENABLED:
        validator, _schema = _article_validator()
        errors = sorted(validator.iter_errors(payload), key=lambda err: list(err.absolute_path))
        if errors:
            first = errors[0]
            location = ".".join(str(item) for item in first.absolute_path) or "payload"
            raise ValueError(f"article schema {location}: {first.message[:200]}")
        _validate_semantics(entity_type, payload)
        return copy.deepcopy(payload)
    if entity_type == PAGE_KIND and (_SHADOW_ENABLED or allow_shadow):
        validator, _schema = _schema_validator("page-v1.schema.json")
        errors = sorted(validator.iter_errors(payload), key=lambda err: list(err.absolute_path))
        if errors:
            first = errors[0]
            location = ".".join(str(item) for item in first.absolute_path) or "payload"
            raise ValueError(f"page schema {location}: {first.message[:200]}")
        return _validate_page_semantics(payload)
    if entity_type == SHOWCASE_KIND and (_SHADOW_ENABLED or allow_shadow):
        validator, _schema = _schema_validator("showcase-v1.schema.json")
        errors = sorted(validator.iter_errors(payload), key=lambda err: list(err.absolute_path))
        if errors:
            first = errors[0]
            location = ".".join(str(item) for item in first.absolute_path) or "payload"
            raise ValueError(f"showcase schema {location}: {first.message[:200]}")
        return _validate_showcase_semantics(payload)
    raise ValueError("unsupported content type")


def adapter_page_payload(*, seo: Any, blocks: Any, schema_version: str, title: Any = None) -> dict[str, Any]:
    """Explicit legacy CMS v1/v2 adapter: normalize legacy blocks then apply strict page/v1."""
    if schema_version not in {SCHEMA_V1, SCHEMA_V2}:
        raise ValueError("unsupported legacy page schema version")
    if not _SHADOW_ENABLED:
        raise ValueError("shadow content kind not enabled")
    payload: dict[str, Any] = {
        "seo": seo,
        "blocks": normalize_legacy_blocks(blocks),
        "sourceSchema": schema_version,
    }
    if isinstance(title, str) and title.strip():
        payload["title"] = title.strip()
    return validate_custom_payload(PAGE_KIND, payload)


def adapter_showcase_payload(public: dict[str, Any]) -> dict[str, Any]:
    """Strict public whitelist adapter from ShowcaseStore.public_dict; private/source fields are never copied."""
    if not _SHADOW_ENABLED:
        raise ValueError("shadow content kind not enabled")
    if not isinstance(public, dict):
        raise ValueError("showcase projection must be object")
    payload = {key: copy.deepcopy(public[key]) for key in SHOWCASE_METADATA["publicFields"] if key in public}
    return validate_custom_payload(SHOWCASE_KIND, payload)


_SHADOW_SCHEMA_VERSIONS = {PAGE_KIND: PAGE_SCHEMA_VERSION, SHOWCASE_KIND: SHOWCASE_SCHEMA_VERSION}


def validate_payload(
    entity_type: str,
    payload: dict[str, Any],
    *,
    schema_version: str | None = None,
    allow_verified: bool = False,
    allow_shadow: bool = False,
) -> dict[str, Any]:
    """Validate a payload; ``allow_shadow`` validates page/showcase without toggling global state.

    Activation/public-read paths and other concurrent callers must not mutate the process-global
    shadow registration while validating. They pass explicit ``allow_shadow=True`` instead.
    """
    shadow_allowed = allow_shadow and entity_type in SHADOW_KINDS
    if entity_type not in CONTENT_TYPES and not shadow_allowed:
        raise ValueError("unsupported content type")
    if schema_version is not None:
        versions = supported_versions(entity_type)
        if shadow_allowed:
            versions = versions | {_SHADOW_SCHEMA_VERSIONS[entity_type]}
        if schema_version not in versions:
            raise ValueError("unsupported schema version")
    if entity_type in {ARTICLE_KIND, PAGE_KIND, SHOWCASE_KIND}:
        return validate_custom_payload(entity_type, payload, allow_shadow=allow_shadow)
    return validate_typed_payload(entity_type, payload, allow_verified=allow_verified)


def public_path(entity_type: str, slug: str) -> str | None:
    template = CONTENT_TYPES.get(entity_type, {}).get("publicPath")
    return template.format(slug=slug) if template else None


def preview_path(entity_type: str, slug: str) -> str:
    path = public_path(entity_type, slug)
    if path:
        return path
    if entity_type == "faculty_profile":
        return f"/faculty/{slug}"
    return "/contact" if entity_type == "consult_rule" else "/"


def article_references(payload: dict[str, Any]) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []
    for block in payload.get("blocks") or []:
        if isinstance(block, dict) and block.get("kind") == "content_ref" and isinstance(block.get("data"), dict):
            data = block["data"]
            refs.append(
                {
                    "entityId": str(data.get("entityId") or ""),
                    "expectedKind": str(data.get("expectedKind") or ""),
                    "locale": str(data.get("locale") or ""),
                    "blockId": str(block.get("id") or ""),
                }
            )
    return refs


def article_live_queries(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Strict live-query blocks: explicit allowlisted kind + bounded limit, no raw query/filter."""
    specs: list[dict[str, Any]] = []
    for block in payload.get("blocks") or []:
        if not isinstance(block, dict) or block.get("kind") != "live_query" or not isinstance(block.get("data"), dict):
            continue
        data = block["data"]
        allowed_kind = data.get("allowedKind")
        limit = data.get("limit")
        if allowed_kind not in {"course", "product", "program"} or type(limit) is not int:
            continue
        specs.append(
            {
                "blockId": str(block.get("id") or ""),
                "allowedKind": str(allowed_kind),
                "limit": max(1, min(int(limit), 12)),
            }
        )
    return sorted(specs, key=lambda item: item["blockId"])


def dependency_manifest(payload: dict[str, Any]) -> dict[str, Any]:
    refs = sorted(article_references(payload), key=lambda item: (item["blockId"], item["entityId"]))
    encoded = json.dumps(refs, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {"references": refs, "digest": "sha256:" + hashlib.sha256(encoded).hexdigest()}


def walk_reference_graph(dependencies: dict[str, list[str]], start: str, *, max_depth: int = 4, max_expansion: int = 50) -> list[str]:
    """Deterministic graph walk with cycle, depth and expansion caps (for publication dependency checks)."""
    order: list[str] = []
    stack: set[str] = set()

    def visit(node: str, depth: int) -> None:
        if node in stack:
            raise ValueError("reference cycle")
        if depth > max_depth:
            raise ValueError("reference depth exceeded")
        if len(order) >= max_expansion and node not in order:
            raise ValueError("reference expansion exceeded")
        stack.add(node)
        if node not in order:
            order.append(node)
        for child in sorted(dependencies.get(node, [])):
            visit(child, depth + 1)
        stack.remove(node)

    visit(start, 0)
    return order
