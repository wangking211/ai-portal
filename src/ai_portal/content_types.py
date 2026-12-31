"""Typed payload validation for the 005 content library. No I/O."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from .consult import validate_faq, validate_rule
from .content_schema import HTML_TAG_RE, ID_RE, normalize_route, validate_locale
from .sanitize import sanitize_text

ENTITY_TYPES = {
    "product", "course", "program", "faculty_role", "faculty_profile", "project_template",
    # Unified content envelope: FAQ and deterministic consultation rules are registered content
    # types stored in the existing content_entity/revision/binding/release tables (no new tables).
    "faq", "consult_rule", "service_offer", "case_study", "insight",
}
ENTITY_STATES = {"draft", "submitted", "approved", "published", "withdrawn", "archived"}
AVAILABILITY = {"planned", "reviewing", "available", "unavailable", "retired"}
OVERRIDE_FIELDS = {
    "product": {"summary", "scenario", "faq"},
    "course": {"description", "audience"},
    "program": {"audience", "outcome"},
    "faculty_role": {"expertise"},
    "faculty_profile": {"approvedBio"},
    "project_template": {"brief"},
    "faq": set(),
    "consult_rule": set(),
    "service_offer": {"summary"},
    "case_study": set(),
    "insight": set(),
}


def payload_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _text(value: Any, field: str, *, max_length: int = 400, required: bool = False) -> str:
    text = sanitize_text("" if value is None else str(value), max_length=max_length)
    if required and not text:
        raise ValueError(f"{field} required")
    return text


def _hours(value: Any, field: str) -> float:
    try:
        hours = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} invalid") from exc
    if hours < 0 or hours > 400:
        raise ValueError(f"{field} invalid")
    return hours


def _id_list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{field} invalid")
    items: list[str] = []
    for item in value:
        text = str(item).strip()
        if not text or len(text) > 64:
            raise ValueError(f"{field} invalid")
        items.append(text)
    return items


def validate_typed_payload(entity_type: str, payload: dict[str, Any], *, allow_verified: bool = False) -> dict[str, Any]:
    if entity_type not in ENTITY_TYPES:
        raise ValueError("unsupported entity type")
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    if entity_type == "course":
        return _course(payload)
    if entity_type == "program":
        return _program(payload)
    if entity_type == "product":
        return _product(payload, allow_verified=allow_verified)
    if entity_type == "faculty_role":
        return _faculty_role(payload)
    if entity_type == "faculty_profile":
        return _faculty_profile(payload, allow_verified=allow_verified)
    if entity_type == "faq":
        return _faq_record(payload)
    if entity_type == "service_offer":
        return _service_offer(payload)
    if entity_type == "case_study":
        return _case_study(payload)
    if entity_type == "insight":
        return _insight(payload)
    if entity_type == "consult_rule":
        return _consult_rule_record(payload)
    if entity_type == "article":
        from .content_registry import validate_custom_payload

        return validate_custom_payload(entity_type, payload)
    return _project_template(payload)


def validate_override(entity_type: str, override: dict[str, Any] | None) -> dict[str, Any]:
    if not override:
        return {}
    allowed = OVERRIDE_FIELDS[entity_type]
    extra = set(override) - allowed
    if extra:
        raise ValueError("override field not allowed")
    cleaned: dict[str, Any] = {}
    for key, value in override.items():
        if key == "faq":
            cleaned[key] = _faq(value)
        elif key == "seo":
            if not isinstance(value, dict):
                raise ValueError("seo override invalid")
            if set(value) - {"title", "description"}:
                raise ValueError("seo override field not allowed")
            cleaned[key] = {
                "title": _text(value.get("title"), "seo.title", max_length=160, required=True),
                "description": _text(value.get("description"), "seo.description", max_length=320, required=True),
            }
        else:
            cleaned[key] = _text(value, key, max_length=800, required=True)
    return cleaned


def _faq(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list) or len(value) > 12:
        raise ValueError("faq invalid")
    items = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError("faq invalid")
        items.append(
            {
                "q": _text(item.get("q"), f"faq[{index}].q", max_length=160, required=True),
                "a": _text(item.get("a"), f"faq[{index}].a", max_length=400, required=True),
            }
        )
    return items


def _text_list(value: Any, field: str, *, max_items: int = 12, max_length: int = 200) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > max_items:
        raise ValueError(f"{field} invalid")
    return [_text(item, f"{field}[{index}]", max_length=max_length, required=True) for index, item in enumerate(value)]


def _course(payload: dict[str, Any]) -> dict[str, Any]:
    modules_in = payload.get("modules")
    if not isinstance(modules_in, list) or not modules_in or len(modules_in) > 60:
        raise ValueError("modules required")
    modules = []
    seen: set[str] = set()
    total = 0.0
    for index, module in enumerate(modules_in):
        if not isinstance(module, dict):
            raise ValueError("module invalid")
        module_id = _text(module.get("id"), f"modules[{index}].id", max_length=40, required=True)
        if module_id in seen:
            raise ValueError("duplicate module")
        seen.add(module_id)
        hours = _hours(module.get("hours"), f"modules[{index}].hours")
        total += hours
        entry = {
            "id": module_id,
            "title": _text(module.get("title"), f"modules[{index}].title", max_length=160, required=True),
            "hours": hours,
            "summary": _text(module.get("summary"), f"modules[{index}].summary", max_length=400, required=True),
        }
        objectives = _text_list(module.get("objectives"), f"modules[{index}].objectives", max_items=8)
        if objectives:
            entry["objectives"] = objectives
        practice = _text(module.get("practice") or "", f"modules[{index}].practice", max_length=400)
        if practice:
            entry["practice"] = practice
        modules.append(entry)
    total = round(total, 2)
    hours = total if payload.get("hours") in (None, "") else _hours(payload.get("hours"), "hours")
    if abs(total - hours) > 0.01:
        raise ValueError("module hours must equal course hours")
    slug = _text(payload.get("slug") or str(payload.get("id") or "").lower(), "slug", max_length=64, required=True)
    if not ID_RE.fullmatch(slug):
        raise ValueError("invalid slug")
    return {
        "id": _text(payload.get("id"), "id", max_length=40, required=True),
        "slug": slug,
        "title": _text(payload.get("title"), "title", max_length=160, required=True),
        "hours": hours,
        "priority": _text(payload.get("priority") or "", "priority", max_length=8),
        "description": _text(payload.get("description"), "description", max_length=800, required=True),
        "audience": _text(payload.get("audience"), "audience", max_length=240, required=True),
        "prerequisites": _text(payload.get("prerequisites"), "prerequisites", max_length=240, required=True),
        "teachingMode": _text(payload.get("teachingMode") or payload.get("production") or "规划教学", "teachingMode", max_length=240),
        "modules": modules,
        "outcome": _text(payload.get("outcome"), "outcome", max_length=400, required=True),
        "acceptance": _text(payload.get("acceptance"), "acceptance", max_length=400, required=True),
        "evaluation": _text(payload.get("evaluation"), "evaluation", max_length=400, required=True),
        "aiTutorRole": _text(payload.get("aiTutorRole"), "aiTutorRole", max_length=600, required=True),
        "sourceCourseId": payload.get("sourceCourseId"),
        "sourceRevision": payload.get("sourceRevision"),
        "teacherRefs": _id_list(payload.get("teacherRefs"), "teacherRefs"),
        "relatedProgramRefs": _id_list(payload.get("relatedProgramRefs"), "relatedProgramRefs"),
        "projectRefs": _id_list(payload.get("projectRefs"), "projectRefs"),
        "direction": slug.split("-")[0],
        **_optional(
            level=_text(payload.get("level") or "", "level", max_length=40),
            stage=_text(payload.get("stage") or "", "stage", max_length=80),
            objectives=_text_list(payload.get("objectives"), "objectives"),
        ),
    }


def _optional(**fields: Any) -> dict[str, Any]:
    """Studio-only fields are stored only when set, so legacy payload digests stay stable."""
    return {key: value for key, value in fields.items() if value not in (None, "", [], {})}


def _program(payload: dict[str, Any]) -> dict[str, Any]:
    slug = _text(payload.get("slug") or str(payload.get("id") or "").lower(), "slug", max_length=64, required=True)
    if not ID_RE.fullmatch(slug):
        raise ValueError("invalid slug")
    selection = payload.get("courseSelection") or "required"
    if selection not in {"required", "elective"}:
        raise ValueError("courseSelection invalid")
    course_refs = _id_list(payload.get("courseRefs"), "courseRefs")
    if not course_refs:
        raise ValueError("courseRefs required")
    return {
        "id": _text(payload.get("id"), "id", max_length=40, required=True),
        "slug": slug,
        "title": _text(payload.get("title"), "title", max_length=160, required=True),
        "audience": _text(payload.get("audience"), "audience", max_length=240, required=True),
        "hours": _hours(payload.get("hours"), "hours"),
        "courseRefs": course_refs,
        "courseSelection": selection,
        "prerequisites": _text(payload.get("prerequisites"), "prerequisites", max_length=240, required=True),
        "outcome": _text(payload.get("outcome"), "outcome", max_length=400, required=True),
        "sourceProgramId": payload.get("sourceProgramId"),
        "sourceRevision": payload.get("sourceRevision"),
        **_optional(
            stages=_stages(payload.get("stages"), set(course_refs)),
            projectRefs=_id_list(payload.get("projectRefs"), "projectRefs"),
            facultyRoleRefs=_id_list(payload.get("facultyRoleRefs"), "facultyRoleRefs"),
        ),
    }


def _stages(value: Any, course_refs: set[str]) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 12:
        raise ValueError("stages invalid")
    stages = []
    seen: set[str] = set()
    for index, stage in enumerate(value):
        if not isinstance(stage, dict):
            raise ValueError("stages invalid")
        stage_id = _text(stage.get("id"), f"stages[{index}].id", max_length=40, required=True)
        if stage_id in seen:
            raise ValueError("duplicate stage")
        seen.add(stage_id)
        refs = _id_list(stage.get("courseRefs"), f"stages[{index}].courseRefs")
        if set(refs) - course_refs:
            raise ValueError("stage course must be in courseRefs")
        stages.append(
            {
                "id": stage_id,
                "title": _text(stage.get("title"), f"stages[{index}].title", max_length=120, required=True),
                "goal": _text(stage.get("goal") or "", f"stages[{index}].goal", max_length=240),
                "courseRefs": refs,
                "required": bool(stage.get("required", True)),
            }
        )
    return stages


def _product(payload: dict[str, Any], *, allow_verified: bool = False) -> dict[str, Any]:
    slug = _text(payload.get("slug") or payload.get("id"), "slug", max_length=64, required=True)
    if not ID_RE.fullmatch(slug):
        raise ValueError("invalid slug")
    features = payload.get("features") or []
    if not isinstance(features, list) or not features:
        raise ValueError("features required")
    claims = []
    for index, feature in enumerate(features):
        if isinstance(feature, dict):
            claim_state = feature.get("claimState") if feature.get("claimState") in {"planned", "verified"} else "planned"
            if claim_state == "verified" and not allow_verified:
                raise ValueError("verified claims require source verification")
            claims.append(
                {
                    "text": _text(feature.get("text") or feature.get("name"), f"features[{index}]", max_length=160, required=True),
                    "claimState": claim_state if allow_verified else "planned",
                    "proofRef": feature.get("proofRef") if allow_verified else None,
                }
            )
        else:
            claims.append({"text": _text(feature, f"features[{index}]", max_length=160, required=True), "claimState": "planned", "proofRef": None})
    workflow = [_text(item, "workflow", max_length=120, required=True) for item in (payload.get("workflow") or [])]
    return {
        "id": _text(payload.get("id"), "id", max_length=64, required=True),
        "slug": slug,
        "name": _text(payload.get("name"), "name", max_length=120, required=True),
        "tagline": _text(payload.get("tagline") or "", "tagline", max_length=160),
        "summary": _text(payload.get("summary"), "summary", max_length=800, required=True),
        "audience": _text(payload.get("audience") or "", "audience", max_length=240),
        "problem": _text(payload.get("problem") or "", "problem", max_length=240),
        "scenario": _text(payload.get("scenario") or "", "scenario", max_length=400),
        "deliverables": _text(payload.get("deliverables") or "", "deliverables", max_length=240),
        "features": claims,
        "workflow": workflow,
        "faq": _faq(payload.get("faq") or []),
        "cta": {"kind": "consult", "label": _text((payload.get("cta") or {}).get("label") or "咨询应用方案", "cta", max_length=40)},
        "registryRef": payload.get("sourceRegistryId") or payload.get("registryRef"),
        "capabilityClaimsState": payload.get("capabilityClaimsState") or "review_required",
        "relatedSiteIds": _id_list(payload.get("relatedSiteIds"), "relatedSiteIds"),
        "asset": _text(payload.get("asset") or "", "asset", max_length=40),
    }


def _faculty_role(payload: dict[str, Any]) -> dict[str, Any]:
    slug = _text(payload.get("slug") or payload.get("id"), "slug", max_length=64, required=True)
    if not ID_RE.fullmatch(slug):
        raise ValueError("invalid slug")
    kind = payload.get("kind")
    if kind not in {"human_role_template", "ai_role_template"}:
        raise ValueError("faculty role kind invalid")
    if payload.get("profileRefs"):
        raise ValueError("role templates cannot invent profiles")
    return {
        "id": _text(payload.get("id"), "id", max_length=64, required=True),
        "slug": slug,
        "title": _text(payload.get("title"), "title", max_length=120, required=True),
        "kind": kind,
        "expertise": _text(payload.get("expertise"), "expertise", max_length=240, required=True),
        "verificationRequired": _text(payload.get("verificationRequired"), "verificationRequired", max_length=240, required=True),
        "profileRefs": [],
        "publicProfileAllowed": False,
        "aiLabeled": kind == "ai_role_template",
    }


def _faculty_profile(payload: dict[str, Any], *, allow_verified: bool = False) -> dict[str, Any]:
    slug = _text(payload.get("slug"), "slug", max_length=64, required=True)
    if not ID_RE.fullmatch(slug):
        raise ValueError("invalid slug")
    display = _text(payload.get("publicDisplayName"), "publicDisplayName", max_length=80, required=True)
    if payload.get("kind") == "ai" and not payload.get("aiLabeled"):
        raise ValueError("AI profile must be labeled")
    forbidden = {"idNumber", "phone", "studentRelation", "credentialNumber"}
    if forbidden & set(payload):
        raise ValueError("private credential fields are not allowed")
    return {
        "slug": slug,
        "publicDisplayName": display,
        "kind": payload.get("kind") if payload.get("kind") in {"human", "ai"} else "human",
        "aiLabeled": bool(payload.get("aiLabeled")),
        "roleRefs": _id_list(payload.get("roleRefs"), "roleRefs"),
        "approvedBio": _text(payload.get("approvedBio"), "approvedBio", max_length=800, required=True),
        "fields": _id_list(payload.get("fields"), "fields"),
        "verifiedCredentialClaims": _text_list(payload.get("verifiedCredentialClaims"), "verifiedCredentialClaims", max_items=8, max_length=80),
        "courseRefs": _id_list(payload.get("courseRefs"), "courseRefs"),
        "providerRef": _text(payload.get("providerRef"), "providerRef", max_length=80, required=True),
        "subjectRef": _text(payload.get("subjectRef"), "subjectRef", max_length=120, required=True),
        "grantVersion": _text(payload.get("grantVersion"), "grantVersion", max_length=40, required=True),
        "portraitRef": _text(payload.get("portraitRef") or "", "portraitRef", max_length=80) or None,
        "consentGrant": _text(payload.get("consentGrant"), "consentGrant", max_length=80, required=True),
        "expiry": _utc_expiry(payload.get("expiry")),
        "scope": _id_list(payload.get("scope"), "scope"),
        "verificationRef": _text(payload.get("verificationRef"), "verificationRef", max_length=80, required=True),
        "aiTeacherRef": payload.get("aiTeacherRef"),
        "courseRevision": payload.get("courseRevision"),
        "knowledgeRevision": payload.get("knowledgeRevision"),
    }


SERVICE_OFFER_FIELDS = {
    "id", "slug", "title", "summary", "audience", "durationText", "format",
    "outcomes", "learningPath", "modules", "deliverables", "serviceComponents",
    "prerequisites", "consultHref", "offerRef", "offerVersion", "purchaseMode",
}
_SERVICE_PRODUCT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_SERVICE_COMPONENT_TYPE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SERVICE_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _service_internal_href(value: Any, field: str) -> str:
    href = _text(value or "/contact", field, max_length=200, required=True)
    try:
        if normalize_route(href) != href:
            raise ValueError("not normalized")
    except ValueError as exc:
        raise ValueError(f"{field} invalid") from exc
    return href


def _service_learning_path(value: Any) -> list[dict[str, str]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 16:
        raise ValueError("learningPath invalid")
    items: list[dict[str, str]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"learningPath[{index}] invalid")
        extra = set(item) - {"stage", "title", "summary"}
        if extra:
            raise ValueError(f"learningPath[{index}] invalid fields")
        entry = {
            "stage": _text(item.get("stage") or "", f"learningPath[{index}].stage", max_length=60),
            "title": _text(item.get("title"), f"learningPath[{index}].title", max_length=120, required=True),
            "summary": _text(item.get("summary"), f"learningPath[{index}].summary", max_length=400, required=True),
        }
        items.append(entry)
    return items


def _service_modules(value: Any) -> list[dict[str, str]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 24:
        raise ValueError("modules invalid")
    items: list[dict[str, str]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"modules[{index}] invalid")
        extra = set(item) - {"title", "summary"}
        if extra:
            raise ValueError(f"modules[{index}] invalid fields")
        items.append(
            {
                "title": _text(item.get("title"), f"modules[{index}].title", max_length=160, required=True),
                "summary": _text(item.get("summary"), f"modules[{index}].summary", max_length=500, required=True),
            }
        )
    return items


def _service_components(value: Any) -> list[dict[str, str]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 12:
        raise ValueError("serviceComponents invalid")
    items: list[dict[str, str]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"serviceComponents[{index}] invalid")
        extra = set(item) - {"product", "componentType", "title", "summary"}
        if extra:
            raise ValueError(f"serviceComponents[{index}] invalid fields")
        product = _text(item.get("product"), f"serviceComponents[{index}].product", max_length=64, required=True)
        if not _SERVICE_PRODUCT_RE.fullmatch(product):
            raise ValueError(f"serviceComponents[{index}].product invalid")
        component_type = _text(item.get("componentType"), f"serviceComponents[{index}].componentType", max_length=64, required=True)
        if not _SERVICE_COMPONENT_TYPE_RE.fullmatch(component_type):
            raise ValueError(f"serviceComponents[{index}].componentType invalid")
        items.append(
            {
                "product": product,
                "componentType": component_type,
                "title": _text(item.get("title"), f"serviceComponents[{index}].title", max_length=160, required=True),
                "summary": _text(item.get("summary"), f"serviceComponents[{index}].summary", max_length=400, required=True),
            }
        )
    return items


def _service_offer(payload: dict[str, Any]) -> dict[str, Any]:
    """Configurable service display content only.

    Price, payment, order, checkout, entitlement and grant fields are
    deliberately not part of this CMS type; those remain authoritative in
    AICourse and future integration modules.
    """
    unknown = set(payload) - SERVICE_OFFER_FIELDS
    if unknown:
        raise ValueError(f"unsupported service offer fields: {sorted(unknown)}")
    if payload.get("purchaseMode") not in {None, "consult_only"}:
        raise ValueError("service offer purchaseMode must be consult_only")
    slug = _text(payload.get("slug"), "slug", max_length=64, required=True)
    if not ID_RE.fullmatch(slug):
        raise ValueError("invalid slug")
    offer_ref = _text(payload.get("offerRef") or "", "offerRef", max_length=128)
    if offer_ref and not _SERVICE_REF_RE.fullmatch(offer_ref):
        raise ValueError("offerRef invalid")
    offer_version = _text(payload.get("offerVersion") or "", "offerVersion", max_length=64)
    if offer_version and not offer_ref:
        raise ValueError("offerVersion requires offerRef")
    return {
        "id": _text(payload.get("id"), "id", max_length=64, required=True),
        "slug": slug,
        "title": _text(payload.get("title"), "title", max_length=160, required=True),
        "summary": _text(payload.get("summary"), "summary", max_length=800, required=True),
        "audience": _text(payload.get("audience"), "audience", max_length=240, required=True),
        "durationText": _text(payload.get("durationText") or "", "durationText", max_length=80),
        "format": _text(payload.get("format") or "", "format", max_length=80),
        "outcomes": _text_list(payload.get("outcomes"), "outcomes", max_items=12, max_length=240),
        "learningPath": _service_learning_path(payload.get("learningPath")),
        "modules": _service_modules(payload.get("modules")),
        "deliverables": _text_list(payload.get("deliverables"), "deliverables", max_items=12, max_length=240),
        "serviceComponents": _service_components(payload.get("serviceComponents")),
        "prerequisites": _text(payload.get("prerequisites") or "", "prerequisites", max_length=300),
        "consultHref": _service_internal_href(payload.get("consultHref"), "consultHref"),
        "offerRef": offer_ref or None,
        "offerVersion": offer_version or None,
        "purchaseMode": "consult_only",
    }


CASE_STUDY_FIELDS = {
    "id", "slug", "title", "summary", "clientName", "industry", "challenge", "solution",
    "productRefs", "outcomes", "quote", "permissionsStatus", "publishedAt", "seoTitle", "seoDescription",
}
CASE_PERMISSION_STATES = {"pending", "approved", "withdrawn"}
CASE_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _case_study(payload: dict[str, Any]) -> dict[str, Any]:
    """Authorized customer case display content.

    `permissionsStatus` is the customer-authorization gate: only `approved` cases can be
    published and projected publicly. Client names, outcomes and quotes are supplied by
    the business owner after customer confirmation; the CMS never invents them.
    """
    unknown = set(payload) - CASE_STUDY_FIELDS
    if unknown:
        raise ValueError(f"unsupported case study fields: {sorted(unknown)}")
    slug = _text(payload.get("slug"), "slug", max_length=64, required=True)
    if not ID_RE.fullmatch(slug):
        raise ValueError("invalid slug")
    permissions = payload.get("permissionsStatus")
    if permissions not in CASE_PERMISSION_STATES:
        raise ValueError("permissionsStatus must be pending, approved or withdrawn")
    product_refs_raw = payload.get("productRefs")
    product_refs: list[str] = []
    if product_refs_raw is not None:
        if not isinstance(product_refs_raw, list) or len(product_refs_raw) > 12:
            raise ValueError("productRefs invalid")
        for index, item in enumerate(product_refs_raw):
            ref = _text(item, f"productRefs[{index}]", max_length=64, required=True)
            if not ID_RE.fullmatch(ref):
                raise ValueError(f"productRefs[{index}] invalid")
            if ref not in product_refs:
                product_refs.append(ref)
    published_at = _text(payload.get("publishedAt") or "", "publishedAt", max_length=10)
    if published_at:
        if not CASE_DATE_RE.fullmatch(published_at):
            raise ValueError("publishedAt invalid")
        try:
            from datetime import date

            date.fromisoformat(published_at)
        except ValueError as exc:
            raise ValueError("publishedAt invalid") from exc
    seo_title = _text(payload.get("seoTitle") or "", "seoTitle", max_length=160)
    seo_description = _text(payload.get("seoDescription") or "", "seoDescription", max_length=300)
    return {
        "id": _text(payload.get("id"), "id", max_length=64, required=True),
        "slug": slug,
        "title": _text(payload.get("title"), "title", max_length=160, required=True),
        "summary": _text(payload.get("summary"), "summary", max_length=400, required=True),
        "clientName": _text(payload.get("clientName"), "clientName", max_length=120, required=True),
        "industry": _text(payload.get("industry"), "industry", max_length=80, required=True),
        "challenge": _text(payload.get("challenge"), "challenge", max_length=2000, required=True),
        "solution": _text(payload.get("solution"), "solution", max_length=3000, required=True),
        "productRefs": product_refs,
        "outcomes": _text_list(payload.get("outcomes"), "outcomes", max_items=10, max_length=300),
        "quote": _text(payload.get("quote") or "", "quote", max_length=600),
        "permissionsStatus": permissions,
        "publishedAt": published_at,
        "seoTitle": seo_title,
        "seoDescription": seo_description,
    }


INSIGHT_FIELDS = {
    "id", "slug", "title", "category", "excerpt", "author", "body", "tags",
    "publishedAt", "updatedAt", "seoTitle", "seoDescription",
}


def _insight_date(value: Any, field: str) -> str:
    text = _text(value or "", field, max_length=10)
    if not text:
        return ""
    if not CASE_DATE_RE.fullmatch(text):
        raise ValueError(f"{field} invalid")
    try:
        from datetime import date

        date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field} invalid") from exc
    return text


def _insight_text(value: Any, field: str, *, max_length: int, required: bool = False) -> str:
    raw = "" if value is None else str(value)
    if HTML_TAG_RE.search(raw):
        raise ValueError(f"{field} html markup not allowed")
    return _text(value, field, max_length=max_length, required=required)


def _insight(payload: dict[str, Any]) -> dict[str, Any]:
    """News & insight article content (知习行官网 /insights)."""
    unknown = set(payload) - INSIGHT_FIELDS
    if unknown:
        raise ValueError(f"unsupported insight fields: {sorted(unknown)}")
    slug = _text(payload.get("slug"), "slug", max_length=64, required=True)
    if not ID_RE.fullmatch(slug):
        raise ValueError("invalid slug")
    raw_sections = payload.get("body")
    if not isinstance(raw_sections, list) or not (1 <= len(raw_sections) <= 30):
        raise ValueError("body must contain 1-30 sections")
    sections: list[dict[str, Any]] = []
    for index, section in enumerate(raw_sections):
        if not isinstance(section, dict):
            raise ValueError(f"body[{index}] invalid")
        if set(section) - {"heading", "paragraphs"}:
            raise ValueError(f"body[{index}] invalid fields")
        heading = _insight_text(section.get("heading") or "", f"body[{index}].heading", max_length=160)
        raw_paragraphs = section.get("paragraphs")
        if not isinstance(raw_paragraphs, list) or not (1 <= len(raw_paragraphs) <= 20):
            raise ValueError(f"body[{index}].paragraphs must contain 1-20 paragraphs")
        paragraphs = [
            _insight_text(paragraph, f"body[{index}].paragraphs[{p_index}]", max_length=2000, required=True)
            for p_index, paragraph in enumerate(raw_paragraphs)
        ]
        entry: dict[str, Any] = {"paragraphs": paragraphs}
        if heading:
            entry["heading"] = heading
        sections.append(entry)
    published_at = _insight_date(payload.get("publishedAt"), "publishedAt")
    updated_at = _insight_date(payload.get("updatedAt"), "updatedAt")
    if published_at and updated_at and updated_at < published_at:
        raise ValueError("updatedAt must not be earlier than publishedAt")
    for index, tag in enumerate(payload.get("tags") or [] if isinstance(payload.get("tags"), list) else []):
        if HTML_TAG_RE.search(str(tag)):
            raise ValueError(f"tags[{index}] html markup not allowed")
    return {
        "id": _text(payload.get("id"), "id", max_length=64, required=True),
        "slug": slug,
        "title": _insight_text(payload.get("title"), "title", max_length=160, required=True),
        "category": _insight_text(payload.get("category"), "category", max_length=40, required=True),
        "excerpt": _insight_text(payload.get("excerpt"), "excerpt", max_length=400, required=True),
        "author": _insight_text(payload.get("author") or "", "author", max_length=80),
        "body": sections,
        "tags": _text_list(payload.get("tags"), "tags", max_items=8, max_length=30),
        "publishedAt": published_at,
        "updatedAt": updated_at,
        "seoTitle": _insight_text(payload.get("seoTitle") or "", "seoTitle", max_length=160),
        "seoDescription": _insight_text(payload.get("seoDescription") or "", "seoDescription", max_length=300),
    }


def _project_template(payload: dict[str, Any]) -> dict[str, Any]:
    slug = _text(payload.get("slug") or payload.get("id"), "slug", max_length=64, required=True)
    if not ID_RE.fullmatch(slug):
        raise ValueError("invalid slug")
    return {
        "id": _text(payload.get("id"), "id", max_length=64, required=True),
        "slug": slug,
        "title": _text(payload.get("title"), "title", max_length=160, required=True),
        "brief": _text(payload.get("brief"), "brief", max_length=800, required=True),
        "courseRefs": _id_list(payload.get("courseRefs"), "courseRefs"),
        "audience": _text(payload.get("audience") or "", "audience", max_length=240),
        **_optional(
            programRefs=_id_list(payload.get("programRefs"), "programRefs"),
            taskSteps=_text_list(payload.get("taskSteps"), "taskSteps", max_items=12, max_length=240),
            deliverables=_text(payload.get("deliverables") or "", "deliverables", max_length=400),
            evidenceRequirements=_text(payload.get("evidenceRequirements") or "", "evidenceRequirements", max_length=400),
            rubric=_rubric(payload.get("rubric")),
        ),
    }


def _faq_record(payload: dict[str, Any]) -> dict[str, Any]:
    """Portal-authored FAQ stored as a normal content entity; source citations are validated by consult.validate_faq."""
    slug = _text(payload.get("slug") or str(payload.get("id") or "").lower(), "slug", max_length=64, required=True)
    if not ID_RE.fullmatch(slug):
        raise ValueError("invalid slug")
    record = {
        "id": _text(payload.get("id"), "id", max_length=64, required=True),
        "siteId": "portal-content",
        "locale": "zh-CN",
        "question": _text(payload.get("question"), "question", max_length=160, required=True),
        "approvedAnswer": _text(payload.get("approvedAnswer"), "approvedAnswer", max_length=800, required=True),
        "sourceRefs": payload.get("sourceRefs"),
        "approvedAt": payload.get("approvedAt"),
        "expiry": payload.get("expiry"),
        "reviewStatus": payload.get("reviewStatus") or "draft",
    }
    try:
        validated = validate_faq(record)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"faq invalid: {exc}") from exc
    return {
        "id": record["id"],
        "slug": slug,
        "question": record["question"],
        "approvedAnswer": record["approvedAnswer"],
        "sourceRefs": validated["sourceRefs"],
        "approvedAt": validated["approvedAt"],
        "expiry": validated["expiry"],
        "reviewStatus": validated["reviewStatus"],
    }


def _consult_rule_record(payload: dict[str, Any]) -> dict[str, Any]:
    """Deterministic consultation rule stored in the content envelope; no second recommendation engine."""
    slug = _text(payload.get("slug") or str(payload.get("id") or "").lower(), "slug", max_length=64, required=True)
    if not ID_RE.fullmatch(slug):
        raise ValueError("invalid slug")
    rule = {
        "version": _text(payload.get("version"), "version", max_length=64, required=True),
        "siteId": "portal-content",
        "locale": "zh-CN",
        "audience": payload.get("audience"),
        "goal": _text(payload.get("goal"), "goal", max_length=120, required=True),
        "prerequisites": payload.get("prerequisites") if payload.get("prerequisites") is not None else [],
        "publishedEntityRefs": payload.get("publishedEntityRefs") if payload.get("publishedEntityRefs") is not None else [],
        "exclusions": payload.get("exclusions") if payload.get("exclusions") is not None else [],
    }
    try:
        validated = validate_rule(rule)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"consult_rule invalid: {exc}") from exc
    return {
        "id": _text(payload.get("id"), "id", max_length=64, required=True),
        "slug": slug,
        "title": _text(payload.get("title") or payload.get("version"), "title", max_length=120, required=True),
        "version": validated["version"],
        "audience": validated["audience"],
        "goal": validated["goal"],
        "prerequisites": validated["prerequisites"],
        "publishedEntityRefs": validated["publishedEntityRefs"],
        "exclusions": validated["exclusions"],
    }


def _rubric(value: Any) -> list[dict[str, str]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 10:
        raise ValueError("rubric invalid")
    items = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError("rubric invalid")
        items.append(
            {
                "criterion": _text(item.get("criterion"), f"rubric[{index}].criterion", max_length=120, required=True),
                "description": _text(item.get("description"), f"rubric[{index}].description", max_length=400, required=True),
            }
        )
    return items


def _utc_expiry(value: Any) -> str:
    text = _text(value, "expiry", max_length=40, required=True)
    if "T" not in text or not (text.endswith("Z") or text.endswith("+00:00")):
        raise ValueError("expiry must be UTC timestamp")
    return text


def public_entity_id(entity_type: str, slug: str) -> str:
    validate_locale("zh-CN")
    return f"{entity_type.replace('_', '-')}-{slug}"
