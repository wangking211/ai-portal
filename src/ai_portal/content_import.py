"""Dry-run and draft import for the 005 typed catalog. Never publishes."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from .content_ids import owner_scope, public_alias
from .content_store import ContentConflict, ContentStore
from .content_types import payload_digest, validate_typed_payload
from .paths import REPO_ROOT

CATALOG_ROOT = REPO_ROOT / "content" / "005" / "config"
WORK_SAMPLES_BLOCKED = "work samples are offline illustrations and cannot be imported"
SCHEMA_VERSION = "portal.content/r1"
PROOF_TTL_SECONDS = 900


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


def snapshot_versions(store: ContentStore | None, *, tenant_id: str, organization_id: str, locale: str, site_id: str) -> list[dict[str, Any]]:
    if not store:
        return []
    scope = owner_scope(tenant_id, organization_id)
    items = []
    for row in store.list_entities(owner=scope, include_archived=True):
        binding = store.get_binding(site_id, row["entity_id"], locale)
        items.append(
            {
                "entityId": row["entity_id"],
                "generation": int(row["edit_generation"]),
                "revision": int(row["current_revision"]),
                "bindingVersion": int(binding["edit_version"]) if binding else 0,
            }
        )
    return items


def scoped_dry_run_hash(
    *,
    catalog: str,
    site_id: str,
    tenant_id: str,
    organization_id: str,
    locale: str,
    actor: str,
    versions: list[dict[str, Any]],
    expires_at: str,
) -> str:
    payload = {
        "catalog": catalog,
        "siteId": site_id,
        "tenantId": tenant_id,
        "organizationId": organization_id,
        "locale": locale,
        "actor": actor,
        "schemaVersion": SCHEMA_VERSION,
        "versions": versions,
        "expiresAt": expires_at,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def dry_run_catalog(
    *,
    site_id: str,
    store: ContentStore | None = None,
    media_ids: set[str] | None = None,
    tenant_id: str = "",
    organization_id: str = "",
    locale: str = "zh-CN",
    actor: str = "",
) -> dict[str, Any]:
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
        failed = _result(False, site_id, errors, warnings, created, unchanged, conflicts, missing_refs, missing_media, unverified)
        failed["expiresAt"] = (datetime.now(timezone.utc) + timedelta(seconds=PROOF_TTL_SECONDS)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        return failed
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
    scope = owner_scope(tenant_id, organization_id) if tenant_id and organization_id else ""
    for entity_type, payload in planned:
        try:
            cleaned = validate_typed_payload(entity_type, payload)
        except ValueError as exc:
            errors.append(f"{entity_type}:{payload.get('id')}: {exc}")
            continue
        alias = public_alias(entity_type, cleaned["slug"])
        if store and scope:
            existing = store.conn.execute(
                "SELECT * FROM content_entities WHERE owner_scope = ? AND entity_type = ? AND locale = ? AND stable_slug = ?",
                (scope, entity_type, locale, cleaned["slug"]),
            ).fetchone()
            if existing:
                revision = store.get_revision(existing["entity_id"], int(existing["current_revision"]))
                if revision and revision["source_digest"] == payload_digest(cleaned):
                    unchanged.append(alias)
                else:
                    conflicts.append(alias)
            else:
                created.append(alias)
        else:
            created.append(alias)
        if entity_type == "course" and not payload.get("sourceCourseId"):
            unverified.append(payload["id"])
    warnings.append(WORK_SAMPLES_BLOCKED)
    if conflicts:
        warnings.append("conflicts require explicit keep-local or new-draft decision")
    ok = not errors and not missing_refs
    result = _result(ok, site_id, errors, warnings, created, unchanged, conflicts, missing_refs, missing_media, unverified)
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=PROOF_TTL_SECONDS)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    versions = snapshot_versions(store, tenant_id=tenant_id or "unknown", organization_id=organization_id or "unknown", locale=locale, site_id=site_id) if tenant_id and organization_id else []
    result["expiresAt"] = expires_at
    result["schemaVersion"] = SCHEMA_VERSION
    result["locale"] = locale
    result["catalogHash"] = catalog_hash(bundle)
    result["snapshot"] = versions
    if tenant_id and organization_id and actor:
        result["dryRunHash"] = scoped_dry_run_hash(
            catalog=result["catalogHash"],
            site_id=site_id,
            tenant_id=tenant_id,
            organization_id=organization_id,
            locale=locale,
            actor=actor,
            versions=versions,
            expires_at=expires_at,
        )
    return result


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
    return {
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
        "conflictPolicy": "block",
    }


def import_catalog_draft(
    store: ContentStore,
    *,
    site_id: str,
    tenant_id: str,
    organization_id: str,
    actor: str,
    locale: str = "zh-CN",
    media_ids: set[str] | None = None,
    conflict_policy: str = "block",
    receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    preview = dry_run_catalog(
        site_id=site_id,
        store=store,
        media_ids=media_ids,
        tenant_id=tenant_id,
        organization_id=organization_id,
        locale=locale,
        actor=actor,
    )
    if not preview["ok"]:
        return preview
    if preview["conflicts"] and conflict_policy == "block":
        preview["ok"] = False
        preview["errors"] = list(preview["errors"]) + ["import conflicts blocked"]
        return preview
    bundle = catalog_bundle()
    relation = _site_relation(site_id, bundle)
    assert relation is not None
    digest = catalog_hash(bundle)
    fail_after = os.environ.get("AI_PORTAL_TEST_IMPORT_FAIL_AFTER")
    try:
        with store.transaction():
            result = _import_catalog_draft_locked(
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
                conflict_policy=conflict_policy,
                fail_after=int(fail_after) if fail_after and os.environ.get("APP_ENV", "") == "test" else None,
            )
            if receipt:
                result["dryRunHash"] = receipt["dryRunHash"]
                store.save_import_receipt(
                    receipt["key"],
                    receipt["dryRunHash"],
                    site_id,
                    actor,
                    result,
                    tenant_id=tenant_id,
                )
            return result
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
    conflict_policy: str,
    fail_after: int | None,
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
    for index, (entity_type, payload, ordering) in enumerate(sequence, start=1):
        cleaned = validate_typed_payload(entity_type, payload)
        alias = public_alias(entity_type, cleaned["slug"])
        if alias in preview["conflicts"] and conflict_policy == "keep_local":
            imported.append({"entityId": alias, "revision": None, "unchanged": True, "keptLocal": True})
            continue
        result = store.upsert_draft(
            entity_id=alias,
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
        existing_binding = store.get_binding(site_id, result["entityId"], locale)
        pointer = store.get_pointer(site_id, result["entityId"], locale)
        if pointer and pointer["current_release_id"] and existing_binding and int(existing_binding["pinned_revision"]) != int(result["revision"]):
            # Draft import may pin a new draft revision but must not rewrite the live release.
            store.bind_site(
                site_id=site_id,
                entity_id=result["entityId"],
                locale=locale,
                pinned_revision=int(result["revision"]),
                slug=cleaned["slug"],
                expected_version=int(existing_binding["edit_version"]),
                ordering=ordering,
            )
        elif not existing_binding or int(existing_binding["pinned_revision"]) != int(result["revision"]):
            store.bind_site(
                site_id=site_id,
                entity_id=result["entityId"],
                locale=locale,
                pinned_revision=int(result["revision"]),
                slug=cleaned["slug"],
                expected_version=int(existing_binding["edit_version"]) if existing_binding else None,
                ordering=ordering,
            )
        imported.append({"entityId": result["entityId"], "alias": alias, "revision": result["revision"], "unchanged": result["unchanged"]})
        if fail_after is not None and index >= fail_after:
            raise ContentConflict("injected import failure")
    preview["imported"] = imported
    preview["published"] = False
    return preview


def legacy_mapping() -> dict[str, Any]:
    return _load("legacy_mapping")
