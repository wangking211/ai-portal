"""Single metadata registry for Portal content types (AP-PORTAL-006A/R3 P0).

The registry does not introduce new tables: every registered type is stored in the
existing content_entities / content_revisions / content_site_bindings /
content_site_releases envelope. Adding a type should be a registry entry + validator,
not a new table/route/schema stack.
"""

from __future__ import annotations

from typing import Any

from . import content_types
from .content_types import validate_typed_payload

SCHEMA_VERSION = "portal.content/v1"

CONTENT_TYPES: dict[str, dict[str, Any]] = {
    "course": {
        "label": "课程",
        "description": "课程目录、章节、学时与学习成果（权威字段由 AICourse 投影或审核发布）。",
        "publicPath": "/courses/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["course"]),
    },
    "program": {
        "label": "培养方案",
        "description": "引用已发布课程的培养方案组合。",
        "publicPath": "/programs/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["program"]),
    },
    "product": {
        "label": "产品",
        "description": "Portal 品牌产品/解决方案介绍，能力声明须可核验。",
        "publicPath": "/products/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["product"]),
    },
    "faculty_role": {
        "label": "师资角色",
        "description": "真人/AI 教学角色模板，不虚构真人档案。",
        "publicPath": "/faculty/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["faculty_role"]),
    },
    "faculty_profile": {
        "label": "师资档案",
        "description": "经授权与有效期审核的公开师资档案。",
        "publicPath": "/faculty/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["faculty_profile"]),
    },
    "project_template": {
        "label": "项目模板",
        "description": "教学任务与量规模板，不是学员作品。",
        "publicPath": "/projects/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["project_template"]),
    },
    "faq": {
        "label": "FAQ",
        "description": "带来源引用、审核状态与有效期的品牌/教育 FAQ，复用统一内容信封与发布流程。",
        "publicPath": "/faq/{slug}",
        "overrides": sorted(content_types.OVERRIDE_FIELDS["faq"]),
    },
    "consult_rule": {
        "label": "咨询规则",
        "description": "公开咨询的确定性规则（版本/受众/目标/先修/候选引用/排除项），复用统一发布与回滚。",
        "publicPath": None,
        "overrides": sorted(content_types.OVERRIDE_FIELDS["consult_rule"]),
    },
}
# Ensure the registry never silently contains a type the validator does not know.
assert set(CONTENT_TYPES) == set(content_types.ENTITY_TYPES)


def registry_types() -> tuple[str, ...]:
    return tuple(CONTENT_TYPES)


def type_definition(entity_type: str) -> dict[str, Any]:
    if entity_type not in CONTENT_TYPES:
        raise ValueError("unsupported content type")
    return {
        "type": entity_type,
        "schemaVersion": SCHEMA_VERSION,
        **CONTENT_TYPES[entity_type],
    }


def registry_snapshot() -> list[dict[str, Any]]:
    return [type_definition(entity_type) for entity_type in CONTENT_TYPES]


def validate_payload(entity_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    if entity_type not in CONTENT_TYPES:
        raise ValueError("unsupported content type")
    return validate_typed_payload(entity_type, payload)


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
