"""Dry-run and draft import for the 005 typed catalog. Never publishes."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .content_store import ContentStore
from .content_types import payload_digest, public_entity_id, validate_typed_payload
from .paths import REPO_ROOT

CATALOG_ROOT = REPO_ROOT / "content" / "005" / "config"
WORK_SAMPLES_BLOCKED = "work samples are offline illustrations and cannot be imported"


def _load(name: str) -> Any:
    return json.loads((CATALOG_ROOT / f"{name}.json").read_text(encoding="utf-8"))


def catalog_bundle() -> dict[str, Any]:
    return {
        "courses": _load("courses"),
        "programs": _load("programs"),
        "products": _load("products"),
        "facultyRoles": _load("faculty_roles"),
        "siteRelations": _load("site_relations"),
        "legacyMapping": _load("legacy_mapping"),
        "workSamples": _load("work_samples"),
    }


def catalog_hash(bundle: dict[str, Any] | None = None) -> str:
    data = bundle or catalog_bundle()
    encoded = json.dumps(
        {key: data[key] for key in ("courses", "programs", "products", "facultyRoles", "siteRelations", "legacyMapping")},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _site_relation(site_id: str, bundle: dict[str, Any]) -> dict[str, Any] | None:
    return next((item for item in bundle["siteRelations"] if item.get("siteId") == site_id), None)


def dry_run_catalog(*, site_id: str, store: ContentStore | None = None, media_ids: set[str] | None = None) -> dict[str, Any]:
    bundle = catalog_bundle()
    relation = _site_relation(site_id, bundle)
    errors: list[str] = []
    warnings: list[str] = []
    created: list[str] = []
    unchanged: list[str] = []
    conflicts: list[str] = []
    missing_refs: list[str] = []
    missing_media: list[str] = []
    unverified: list[str] = []
    if not relation:
        errors.append(f"unknown site relation {site_id}")
        return _result(False, site_id, errors, warnings, created, unchanged, conflicts, missing_refs, missing_media, unverified)
    courses = {item["id"]: item for item in bundle["courses"]}
    programs = {item["id"]: item for item in bundle["programs"]}
    products = {item["id"]: item for item in bundle["products"]}
    roles = {item["id"]: item for item in bundle["facultyRoles"]}
    for course_id in relation["courseRefs"]:
        if course_id not in courses:
            missing_refs.append(course_id)
    for program_id in relation["programRefs"]:
        program = programs.get(program_id)
        if not program:
            missing_refs.append(program_id)
            continue
        missing_courses = [course_id for course_id in program["courseRefs"] if course_id not in courses]
        for course_id in missing_courses:
            missing_refs.append(f"{program_id}:{course_id}")
        if not missing_courses and abs(sum(courses[item]["hours"] for item in program["courseRefs"]) - program["hours"]) > 0.01:
            errors.append(f"{program_id} hours mismatch")
    for product_id in relation["productRefs"]:
        product = products.get(product_id)
        if not product:
            missing_refs.append(product_id)
            continue
        asset = product.get("asset")
        if asset and media_ids is not None and asset not in media_ids:
            missing_media.append(f"{product_id}:{asset}")
        if product.get("capabilityClaimsState") != "verified":
            unverified.append(product_id)
    for role_id in relation["facultyRoleRefs"]:
        role = roles.get(role_id)
        if not role:
            missing_refs.append(role_id)
        elif role.get("profileRefs"):
            errors.append(f"{role_id} invented profile refs")
        else:
            unverified.append(role_id)
    for sample in bundle["workSamples"]:
        if sample.get("publicAllowed") or sample.get("sourceRef"):
            errors.append("work sample attempted public import")
    planned = (
        [("course", courses[item]) for item in relation["courseRefs"] if item in courses]
        + [("program", programs[item]) for item in relation["programRefs"] if item in programs]
        + [("product", products[item]) for item in relation["productRefs"] if item in products]
        + [("faculty_role", roles[item]) for item in relation["facultyRoleRefs"] if item in roles]
    )
    for entity_type, payload in planned:
        try:
            cleaned = validate_typed_payload(entity_type, payload)
        except ValueError as exc:
            errors.append(f"{entity_type}:{payload.get('id')}: {exc}")
            continue
        entity_id = public_entity_id(entity_type, cleaned["slug"])
        if store:
            existing = store.get_entity(entity_id)
            if existing:
                revision = store.get_revision(entity_id, int(existing["current_revision"]))
                if revision and revision["source_digest"] == payload_digest(cleaned):
                    unchanged.append(entity_id)
                else:
                    conflicts.append(entity_id)
            else:
                created.append(entity_id)
        else:
            created.append(entity_id)
        if entity_type == "course" and not payload.get("sourceCourseId"):
            unverified.append(payload["id"])
    warnings.append(WORK_SAMPLES_BLOCKED)
    ok = not errors and not missing_refs
    return _result(ok, site_id, errors, warnings, created, unchanged, conflicts, missing_refs, missing_media, unverified)


def _result(ok, site_id, errors, warnings, created, unchanged, conflicts, missing_refs, missing_media, unverified) -> dict[str, Any]:
    summary = {
        "siteId": site_id,
        "courses": 0,
        "programs": 0,
        "products": 0,
        "facultyRoles": 0,
        "workSamplesImported": 0,
    }
    relation = _site_relation(site_id, catalog_bundle())
    if relation:
        courses = {item["id"]: item for item in catalog_bundle()["courses"]}
        selected = [courses[item] for item in relation["courseRefs"] if item in courses]
        summary.update(
            {
                "courses": len(relation["courseRefs"]),
                "modules": sum(len(item.get("modules") or []) for item in selected),
                "hours": sum(item.get("hours") or 0 for item in selected),
                "programs": len(relation["programRefs"]),
                "products": len(relation["productRefs"]),
                "facultyRoles": len(relation["facultyRoleRefs"]),
            }
        )
    body = {
        "ok": ok,
        "siteId": site_id,
        "dryRunHash": catalog_hash(),
        "summary": summary,
        "created": created,
        "unchanged": unchanged,
        "conflicts": conflicts,
        "missingRefs": missing_refs,
        "missingMedia": missing_media,
        "unverified": unverified,
        "errors": errors,
        "warnings": warnings,
        "publication": "draft_only",
    }
    return body


def import_catalog_draft(
    store: ContentStore,
    *,
    site_id: str,
    tenant_id: str,
    organization_id: str,
    actor: str,
    locale: str = "zh-CN",
    media_ids: set[str] | None = None,
) -> dict[str, Any]:
    preview = dry_run_catalog(site_id=site_id, store=store, media_ids=media_ids)
    if not preview["ok"]:
        return preview
    bundle = catalog_bundle()
    relation = _site_relation(site_id, bundle)
    assert relation is not None
    digest = catalog_hash(bundle)
    try:
        with store.transaction():
            return _import_catalog_draft_locked(
                store,
                site_id=site_id,
                tenant_id=tenant_id,
                organization_id=organization_id,
                actor=actor,
                locale=locale,
                preview=preview,
                bundle=bundle,
                relation=relation,
                digest=digest,
            )
    except Exception:
        raise


def _import_catalog_draft_locked(
    store: ContentStore,
    *,
    site_id: str,
    tenant_id: str,
    organization_id: str,
    actor: str,
    locale: str,
    preview: dict[str, Any],
    bundle: dict[str, Any],
    relation: dict[str, Any],
    digest: str,
) -> dict[str, Any]:
    courses = {item["id"]: item for item in bundle["courses"]}
    programs = {item["id"]: item for item in bundle["programs"]}
    products = {item["id"]: item for item in bundle["products"]}
    roles = {item["id"]: item for item in bundle["facultyRoles"]}
    imported = []
    sequence = (
        [("course", courses[item], index) for index, item in enumerate(relation["courseRefs"])]
        + [("program", programs[item], index) for index, item in enumerate(relation["programRefs"])]
        + [("product", products[item], index) for index, item in enumerate(relation["productRefs"])]
        + [("faculty_role", roles[item], index) for index, item in enumerate(relation["facultyRoleRefs"])]
    )
    for entity_type, payload, ordering in sequence:
        cleaned = validate_typed_payload(entity_type, payload)
        entity_id = public_entity_id(entity_type, cleaned["slug"])
        result = store.upsert_draft(
            entity_id=entity_id,
            entity_type=entity_type,
            tenant_id=tenant_id,
            organization_id=organization_id,
            locale=locale,
            stable_slug=cleaned["slug"],
            payload=payload,
            actor=actor,
            source_owner="curriculum-plan" if entity_type in {"course", "program"} else "portal-catalog",
            source_id=str(payload.get("id")),
            source_revision=(payload.get("sourceRef") or {}).get("version") if isinstance(payload.get("sourceRef"), dict) else None,
            import_hash=digest,
        )
        existing_binding = store.get_binding(site_id, entity_id, locale)
        if not existing_binding or int(existing_binding["pinned_revision"]) != int(result["revision"]):
            store.bind_site(
                site_id=site_id,
                entity_id=entity_id,
                locale=locale,
                pinned_revision=int(result["revision"]),
                slug=cleaned["slug"],
                expected_version=int(existing_binding["edit_version"]) if existing_binding else None,
                ordering=ordering,
            )
        imported.append({"entityId": entity_id, "revision": result["revision"], "unchanged": result["unchanged"]})
    preview["imported"] = imported
    preview["published"] = False
    return preview


def legacy_mapping() -> dict[str, Any]:
    return _load("legacy_mapping")
