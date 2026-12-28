"""Build an isolated, browser-fixture-only 005R5A portal dataset.

This script is deliberately test-fixture-only. It requires ``APP_ENV=test`` and the
separate ``AI_PORTAL_R5A_FIXTURE=1`` opt-in, refuses non-empty/existing databases and
only accepts the allowlisted ``<siteId>.r5.portal.test`` hosts. It publishes the eight
reviewed CMS templates and typed catalog bindings through the normal store review,
pointer, domain verification and activation transitions so the browser suite sees
the same gates as production. Local HTTP is a fixture transport and never claims TLS.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_portal.cms_import import load_candidate_products, validate_bundle  # noqa: E402
from ai_portal.config import Settings, load_settings  # noqa: E402
from ai_portal.content_ids import public_alias  # noqa: E402
from ai_portal.content_import import import_catalog_draft  # noqa: E402
from ai_portal.content_schema import SCHEMA_V2, validate_locale  # noqa: E402
from ai_portal.content_store import ContentStore  # noqa: E402
from ai_portal.db import apply_migrations, connect  # noqa: E402
from ai_portal.media_upload import generate_image_variants, inspect_image, sha256_hex, store_blob  # noqa: E402
from ai_portal.passwords import hash_password  # noqa: E402
from ai_portal.portal_store import PortalStore  # noqa: E402

CONFIG = ROOT / "content" / "005r5a" / "config"
CONTENT_004A = ROOT / "content" / "004a"
CONTENT_004B = ROOT / "content" / "004b"
ISOLATED_SUFFIX = ".r5.portal.test"
ADMIN_HOST = "admin.r5.portal.test"
WORKSPACE_HOST = "app.r5.portal.test"
TENANT = "r5a-fixture-tenant"
ORG = "r5a-fixture-org"
FOREIGN_TENANT = "r5a-foreign-tenant"
FOREIGN_ORG = "r5a-foreign-org"
SECOND_ORG = "r5a-second-org"
LOCALE = "zh-CN"
RUN_MARKER = "r5a-fixture-run.json"
# Exact allowlist: the matrix is authoritative, not a suffix-only check.
ALLOWED_SITES = (
    "education",
    "ai-engineer",
    "college-talent",
    "enterprise-ai",
    "career-skills",
    "educator-ai",
    "global-education",
    "youth-ai",
)
HOST_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
ISOLATED_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.r5\.portal\.test$")
DENY_HOST_FRAGMENTS = ("mizhike.com", "zxixing.com", "example.com", "example.test", "portal.test")
FIXTURE_USERS = (
    ("r5a-platform-admin", "r5a_platformadmin", "R5A Fixture Platform Admin", "platform_admin", TENANT, ORG),
    ("r5a-tenant-admin", "r5a_tenantadmin", "R5A Fixture Tenant Admin", "tenant_admin", TENANT, ORG),
    ("r5a-editor", "r5a_editor", "R5A Fixture Site Editor", "site_editor", TENANT, ORG),
    ("r5a-reviewer", "r5a_reviewer", "R5A Fixture Site Reviewer", "site_reviewer", TENANT, ORG),
    ("r5a-operator", "r5a_operator", "R5A Fixture Lead Operator", "operator", TENANT, ORG),
    ("r5a-learner", "r5a_learner", "R5A Fixture Learner", "learner", TENANT, ORG),
    ("r5a-foreign-editor", "r5a_foreign_editor", "R5A Fixture Foreign Tenant Editor", "site_editor", FOREIGN_TENANT, FOREIGN_ORG),
    ("r5a-second-org-editor", "r5a_second_org_editor", "R5A Fixture Second Org Editor", "site_editor", TENANT, SECOND_ORG),
)
ROLE_ENTITLEMENTS = {"learner": ["aicourse.access"], "tenant_admin": ["aicourse.access"]}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def assert_isolated_host(host: str) -> str:
    """Accept only a single-label-isolated ``*.r5.portal.test`` fixture host."""
    value = (host or "").strip().lower()
    if value != host or not value:
        raise ValueError(f"fixture host must be canonical lowercase: {host!r}")
    if value in {"r5.portal.test", "admin.r5.portal.test", "app.r5.portal.test"}:
        # Surfaces are separate from the seven public hosts but still isolated.
        if value == "r5.portal.test":
            raise ValueError("bare r5.portal.test host is not allowed")
        return value
    if not value.endswith(ISOLATED_SUFFIX):
        raise ValueError(f"host outside isolated suffix: {host!r}")
    if any(fragment in value for fragment in DENY_HOST_FRAGMENTS if fragment != "portal.test"):
        raise ValueError(f"production/real host rejected: {host!r}")
    if not ISOLATED_HOST_RE.fullmatch(value):
        raise ValueError(f"invalid fixture host: {host!r}")
    labels = value.split(".")
    if any(not HOST_LABEL_RE.fullmatch(label) for label in labels):
        raise ValueError(f"invalid fixture host label: {host!r}")
    return value


def assert_allowlisted_site(site_id: str, host: str) -> None:
    if site_id not in ALLOWED_SITES:
        raise ValueError(f"siteId not allowlisted: {site_id!r}")
    assert_isolated_host(host)
    expected = f"{site_id}{ISOLATED_SUFFIX}"
    if host != expected:
        raise ValueError(f"host {host!r} does not exactly match allowlisted site {site_id!r} ({expected})")
    if host.count(ISOLATED_SUFFIX) != 1 or not host.startswith(f"{site_id}."):
        raise ValueError(f"host is not an isolated single-suffix host for {site_id!r}")


def _check_loopback(settings: Settings) -> None:
    loopback = {"127.0.0.1", "localhost", "::1"}
    if settings.auth_host not in loopback or settings.portal_host not in loopback:
        raise RuntimeError("R5A fixture binds only loopback auth/portal hosts")
    for origin in settings.frontend_origins:
        host = origin.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
        if not (host in loopback or host == ADMIN_HOST or host == WORKSPACE_HOST or host.endswith(ISOLATED_SUFFIX)):
            raise RuntimeError(f"non-fixture frontend origin rejected: {origin}")
        if host.endswith(ISOLATED_SUFFIX):
            assert_isolated_host(host)


def _check_fresh_dir(data_dir: Path, identity_dir: Path) -> None:
    data_dir = data_dir.resolve()
    identity_dir = identity_dir.resolve()
    if data_dir == ROOT or data_dir == (ROOT / "data") or ROOT in data_dir.parents and (ROOT / "data") in data_dir.parents:
        raise RuntimeError("refusing to use repository/production data directory")
    if identity_dir == data_dir:
        raise RuntimeError("identity directory must be separate from portal data directory")
    try:
        identity_dir.relative_to(data_dir)
    except ValueError as exc:
        raise RuntimeError("identity directory must stay inside the fresh fixture directory") from exc
    if data_dir.exists() and any(data_dir.iterdir()):
        raise RuntimeError("fixture requires a fresh empty data directory; existing files/DB rejected")
    if identity_dir.exists() and any(identity_dir.iterdir()):
        raise RuntimeError("fixture identity directory is not empty")


def load_fixture_config() -> tuple[dict[str, Any], list[dict[str, str]], dict[str, dict[str, str]]]:
    matrix = json.loads((CONFIG / "site_fixture_matrix.json").read_text(encoding="utf-8"))
    sites = matrix.get("sites") or []
    site_ids = [str(item.get("siteId") or "") for item in sites]
    if tuple(site_ids) != ALLOWED_SITES or len(sites) != 8:
        raise ValueError("site_fixture_matrix must contain exactly the 8 allowlisted siteIds in order")
    by_site: dict[str, dict[str, str]] = {}
    for item in sites:
        site_id = str(item["siteId"])
        host = assert_isolated_host(str(item.get("isolatedHost") or ""))
        assert_allowlisted_site(site_id, host)
        if item.get("realEnrollment") is not False or item.get("productionActivation") is True:
            raise ValueError(f"site {site_id} matrix must be fixture-only / no real enrollment")
        if not str(item.get("heroTitle") or "").strip():
            raise ValueError(f"site {site_id} heroTitle missing")
        by_site[site_id] = {"host": host, "heroTitle": str(item["heroTitle"]), "wave": str(item.get("wave"))}
    rows: list[dict[str, str]] = []
    with (CONFIG / "route_matrix.csv").open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            site_id = str(row.get("siteId") or "")
            host = assert_isolated_host(str(row.get("host") or ""))
            assert_allowlisted_site(site_id, host)
            if host != by_site[site_id]["host"]:
                raise ValueError(f"route matrix host mismatch for {site_id}")
            if str(row.get("width") or "") not in {"320", "390", "768", "1440"}:
                raise ValueError(f"unexpected route matrix width: {row}")
            rows.append(dict(row))
    if len(rows) != 128 or {row["siteId"] for row in rows} != set(ALLOWED_SITES):
        raise ValueError("route_matrix.csv must cover 8 sites x 4 widths x 4 routes (128 rows)")
    for site_id in ALLOWED_SITES:
        if sum(1 for row in rows if row["siteId"] == site_id) != 16:
            raise ValueError(f"route_matrix rows incomplete for {site_id}")
    return matrix, rows, by_site


def _load_site_template(site_id: str) -> dict[str, Any]:
    if site_id == "education":
        bundle = json.loads((CONTENT_004A / "config" / "draft_bundle.json").read_text(encoding="utf-8"))
        matches = [site for site in bundle.get("sites") or [] if site.get("id") == "education"]
        if len(matches) != 1:
            raise ValueError("education template missing from 004a draft bundle")
        return matches[0]
    path = CONTENT_004B / "bundles" / f"{site_id}.json"
    bundle = json.loads(path.read_text(encoding="utf-8"))
    sites = bundle.get("sites") or []
    if len(sites) != 1 or sites[0].get("id") != site_id:
        raise ValueError(f"004b bundle template mismatch for {site_id}")
    return sites[0]


def _bundle_for_validation(template: dict[str, Any]) -> dict[str, Any]:
    return {"schemaVersion": "portal.cms/v2", "publicationState": "draft", "sites": [template]}


def _normalised_navigation(template: dict[str, Any]) -> list[dict[str, str]]:
    navigation = []
    for item in template.get("navigation") or []:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            label, path = item
        elif isinstance(item, dict):
            label, path = item.get("label"), item.get("path")
        else:
            raise ValueError("invalid template navigation item")
        label_text, path_text = str(label).strip(), str(path).strip()
        if not label_text or not path_text.startswith("/"):
            raise ValueError("invalid template navigation label/path")
        navigation.append({"label": label_text, "path": path_text})
    if not navigation:
        raise ValueError("template navigation missing")
    return navigation


def _synthetic_media_source() -> str:
    return "R5A synthetic fixture scene illustration; not a real photo, faculty, student work or client case"


def _synthetic_media_license() -> str:
    return "R5A-TEST-FIXTURE-ONLY: synthetic illustration approved solely for isolated .r5.portal.test browser fixtures"


def _register_media(settings: Settings, store: PortalStore, site_id: str) -> list[str]:
    assets = json.loads((CONTENT_004A / "config" / "assets.json").read_text(encoding="utf-8"))
    registered: list[str] = []
    for asset in assets:
        asset_id = str(asset.get("id") or "")
        rel = str(asset.get("path") or "")
        if not asset_id or not rel.startswith("assets/"):
            raise ValueError(f"invalid fixture asset entry: {asset!r}")
        source_path = (CONTENT_004A / rel).resolve()
        if CONTENT_004A.resolve() not in source_path.parents or not source_path.is_file():
            raise ValueError(f"fixture asset missing: {rel}")
        data = source_path.read_bytes()
        mime, ext, width, height = inspect_image(data)
        storage_path = store_blob(settings.data_dir, site_id, asset_id, ext, data)
        try:
            variants = generate_image_variants(settings.data_dir, site_id, asset_id, data)
        except Exception:
            variants = {}
        store.register_media(
            site_id=site_id,
            tenant_id=TENANT,
            asset_id=asset_id,
            filename=source_path.name,
            mime=mime,
            size=len(data),
            sha256=sha256_hex(data),
            width=width,
            height=height,
            alt=str(asset.get("alt") or ""),
            source=_synthetic_media_source(),
            license=_synthetic_media_license(),
            storage_path=storage_path,
            created_by="r5a-editor",
            approval_state="pending",
            variants=variants,
        )
        if not store.approve_media(site_id, asset_id, actor="r5a-reviewer"):
            raise RuntimeError(f"fixture media approval failed for {site_id}/{asset_id}")
        registered.append(asset_id)
    return registered


def _insert_fixture_users(conn, password: str) -> list[dict[str, Any]]:
    if len(password) < 12 or password == "PortalDemo!23":
        raise ValueError("fixture password must be at least 12 characters and not the demo password")
    records: list[dict[str, Any]] = []
    for subject_id, username, display_name, role, tenant_id, org_id in FIXTURE_USERS:
        # Each synthetic account gets its own salt/hash even though the fixture password is shared.
        password_hash = hash_password(password)
        organizations = [{"organization_id": org_id, "name": "R5A Fixture Organization"}]
        if subject_id == "r5a-tenant-admin":
            organizations.append({"organization_id": SECOND_ORG, "name": "R5A Fixture Second Org"})
        entitlements = ROLE_ENTITLEMENTS.get(role, [])
        conn.execute(
            """
            INSERT INTO users (
              subject_id, username, password_hash, display_name, email, tenant_id, status, roles, entitlements, organizations
            ) VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
            """,
            (
                subject_id,
                username,
                password_hash,
                display_name,
                f"{username.replace('_', '-')}@example.test",
                tenant_id,
                json.dumps([role], ensure_ascii=False),
                json.dumps(entitlements, ensure_ascii=False),
                json.dumps(organizations, ensure_ascii=False),
            ),
        )
        records.append(
            {
                "subjectId": subject_id,
                "username": username,
                "displayName": display_name,
                "roles": [role],
                "tenantId": tenant_id,
                "organizationIds": [item["organization_id"] for item in organizations],
            }
        )
    conn.commit()
    return records


def _publish_site_revision(store: PortalStore, site_id: str, locale: str) -> tuple[int, int]:
    draft = store.draft_site(site_id, locale)
    if not draft:
        raise RuntimeError(f"draft missing for {site_id}")
    version = int(draft["revision"])
    edit_version = int(draft.get("editVersion") or 1)
    issues = store.publish_issues(site_id, locale, version)
    if issues:
        raise RuntimeError(f"publish issues for {site_id}: {issues}")
    store.submit_for_review(
        site_id,
        locale,
        version,
        expected_edit_version=edit_version,
        base_published_revision=store.published_revision(site_id, locale) or 0,
    )
    store.publish(site_id, locale, version, expected_pointer=store.published_revision(site_id, locale) or 0, reviewer="r5a-reviewer")
    pointer = store.published_revision(site_id, locale)
    if pointer != version:
        raise RuntimeError(f"published pointer mismatch for {site_id}")
    return version, edit_version


def _publish_typed_entity(
    content_store: ContentStore,
    *,
    site_id: str,
    entity_id: str,
    locale: str,
    reviewer: str = "r5a-reviewer",
) -> dict[str, Any]:
    entity = content_store.get_entity(entity_id)
    if not entity:
        raise KeyError(f"entity not found: {entity_id}")
    resolved_id = entity["entity_id"]
    binding = content_store.get_binding(site_id, resolved_id, locale)
    if not binding:
        raise KeyError(f"binding not found: {site_id}/{resolved_id}")
    revision = content_store.get_revision(resolved_id, int(binding["pinned_revision"]))
    if not revision:
        raise KeyError(f"revision not found: {site_id}/{resolved_id}")
    state = revision["state"]
    if state == "draft":
        content_store.transition(
            resolved_id,
            expected_edit_version=int(entity["edit_generation"]),
            from_states={"draft"},
            to_state="submitted",
        )
        entity = content_store.get_entity(resolved_id)
        revision = content_store.get_revision(resolved_id, int(binding["pinned_revision"]))
        state = revision["state"]
    if state == "submitted":
        content_store.transition(
            resolved_id,
            expected_edit_version=int(entity["edit_generation"]),
            from_states={"submitted"},
            to_state="approved",
        )
        entity = content_store.get_entity(resolved_id)
        revision = content_store.get_revision(resolved_id, int(binding["pinned_revision"]))
        state = revision["state"]
    if state not in {"approved", "published"}:
        raise RuntimeError(f"entity {resolved_id} not publishable from state {state}")
    candidate = content_store.release_candidate(site_id, resolved_id, locale)
    published = content_store.publish_binding(
        site_id,
        resolved_id,
        locale,
        expected_version=candidate["bindingVersion"],
        reviewer=reviewer,
        candidate_digest=candidate["candidateDigest"],
    )
    return {
        "candidateDigest": candidate["candidateDigest"],
        "bindingVersion": candidate["bindingVersion"],
        "state": published.get("state"),
    }


def _synthetic_project_template(site_id: str, matrix_row: dict[str, Any], brand: str) -> dict[str, Any]:
    slug = f"project-{site_id}"
    return {
        "id": f"R5A-PROJECT-{site_id.upper()}",
        "slug": slug,
        "title": f"合成项目模板｜{brand} AI 应用实践",
        "brief": "R5A 隔离 fixture 合成项目模板：用于验证任务步骤、交付物、证据与量规，不是真实学员作品、客户案例、招生承诺或就业结果。",
        "courseRefs": list(matrix_row.get("courseRefs") or []),
        "audience": "R5A 隔离 fixture 评审与演示（非真实招生）",
        "programRefs": list(matrix_row.get("programRefs") or []),
        "taskSteps": [
            "明确目标、范围与数据边界，只使用合成材料",
            "按任务拆解完成方案或原型，并记录待核验假设",
            "整理交付物与证据清单，说明未验证部分",
            "按量规自评并接受 fixture reviewer 审核",
        ],
        "deliverables": "合成任务说明、方案或原型、证据清单与复盘记录（仅用于 fixture）",
        "evidenceRequirements": "仅使用合成数据；标注计划或待核验状态；不得宣称真实成果、客户案例、录取或就业承诺",
        "rubric": [
            {"criterion": "目标与边界", "description": "说明问题、范围以及不使用真实个人数据的边界。"},
            {"criterion": "过程与证据", "description": "列出任务步骤、关键假设与可核验的合成证据。"},
            {"criterion": "交付与复盘", "description": "提交可审阅的合成交付物并说明改进点。"},
        ],
    }


def _typed_href(entity_type: str, slug: str) -> str:
    return {
        "course": f"/courses/{slug}",
        "program": f"/programs/{slug}",
        "product": f"/products/{slug}",
        "faculty_role": f"/faculty/{slug}",
        "faculty_profile": f"/faculty/{slug}",
        "project_template": f"/projects/{slug}",
    }.get(entity_type, f"/{slug}")


def _publish_catalog_and_template(
    content_store: ContentStore,
    *,
    site_id: str,
    matrix_row: dict[str, Any],
    brand: str,
    approved_media: set[str],
) -> dict[str, list[dict[str, Any]]]:
    preview = import_catalog_draft(
        content_store,
        site_id=site_id,
        tenant_id=TENANT,
        organization_id=ORG,
        actor="r5a-editor",
        locale=LOCALE,
        media_ids=approved_media,
    )
    if not preview.get("ok"):
        raise RuntimeError(f"catalog import failed for {site_id}: {preview.get('errors')} {preview.get('missingRefs')} {preview.get('missingMedia')}")
    imported_ids = [str(item["entityId"]) for item in preview.get("imported") or []]
    if not imported_ids:
        raise RuntimeError(f"catalog import produced no entities for {site_id}")

    project_payload = _synthetic_project_template(site_id, matrix_row, brand)
    project_slug = project_payload["slug"]
    project_alias = public_alias("project_template", project_slug)
    project_result = content_store.upsert_draft(
        entity_id=project_alias,
        entity_type="project_template",
        tenant_id=TENANT,
        organization_id=ORG,
        locale=LOCALE,
        stable_slug=project_slug,
        payload=project_payload,
        actor="r5a-editor",
        source_owner="r5a-fixture",
        source_id=project_payload["id"],
        source_revision="r5a-fixture-v1",
        availability="planned",
        must_create=False,
    )
    existing_project_binding = content_store.get_binding(site_id, project_result["entityId"], LOCALE)
    content_store.bind_site(
        site_id=site_id,
        entity_id=project_result["entityId"],
        locale=LOCALE,
        pinned_revision=int(project_result["revision"]),
        slug=project_slug,
        expected_version=int(existing_project_binding["edit_version"]) if existing_project_binding else None,
        ordering=1000,
    )
    imported_ids.append(str(project_result["entityId"]))

    for entity_id in imported_ids:
        _publish_typed_entity(content_store, site_id=site_id, entity_id=entity_id, locale=LOCALE)

    grouped: dict[str, list[dict[str, Any]]] = {
        "courses": [],
        "programs": [],
        "products": [],
        "faculty": [],
        "projects": [],
    }
    mapping = {
        "course": "courses",
        "program": "programs",
        "product": "products",
        "faculty_role": "faculty",
        "project_template": "projects",
    }
    for item in content_store.published_bindings(site_id, LOCALE):
        entity_type = item["type"]
        if entity_type not in mapping:
            continue
        payload = item["payload"]
        slug = item["slug"]
        grouped[mapping[entity_type]].append(
            {
                "entityId": item["entityId"],
                "slug": slug,
                "title": payload.get("title") or payload.get("name") or slug,
                "href": _typed_href(entity_type, slug),
                "availability": item.get("availability") or "planned",
                "enrollOpen": bool(item.get("enrollOpen")),
            }
        )
    for key in grouped:
        grouped[key].sort(key=lambda entry: entry["slug"])
    if len(grouped["courses"]) < 2:
        raise RuntimeError(f"site {site_id} has fewer than 2 published courses")
    if not grouped["programs"] or not grouped["products"] or not grouped["faculty"] or not grouped["projects"]:
        raise RuntimeError(f"site {site_id} is missing a required published typed entity: { {k: len(v) for k, v in grouped.items()} }")
    if any(entry["enrollOpen"] for entry in grouped["courses"]):
        raise RuntimeError(f"site {site_id} exposes a real enrollment flag")
    return grouped


def _ensure_surfaces(conn, *, site_id: str, now: str) -> None:
    for host, surface in ((ADMIN_HOST, "admin"), (WORKSPACE_HOST, "workspace")):
        assert_isolated_host(host)
        existing = conn.execute("SELECT site_id, surface FROM site_domains WHERE host = ?", (host,)).fetchone()
        if existing:
            if existing["site_id"] != site_id or existing["surface"] != surface:
                raise RuntimeError(f"fixture surface host conflict: {host}")
            continue
        conn.execute(
            """
            INSERT INTO site_domains (
              host, site_id, verified_at, is_primary, surface, owner, verification_state, tls_state,
              canonical_origin, last_checked_at, redirect_policy
            ) VALUES (?, ?, ?, 0, ?, ?, 'verified', 'ready', NULL, ?, 'none')
            """,
            (host, site_id, now, surface, ORG, now),
        )
    conn.commit()


def _build_site(
    *,
    settings: Settings,
    conn,
    store: PortalStore,
    content_store: ContentStore,
    matrix_row: dict[str, Any],
    bundle_row: dict[str, Any],
    route_rows: list[dict[str, str]],
    media_ids: set[str],
) -> dict[str, Any]:
    site_id = str(matrix_row["siteId"])
    host = str(bundle_row["host"])
    assert_allowlisted_site(site_id, host)
    template = _load_site_template(site_id)
    navigation = _normalised_navigation(template)
    template_routes = set((template.get("pages") or {}).keys())
    bundle = _bundle_for_validation(template)
    validation = validate_bundle(bundle, site_id=site_id, media_ids=media_ids, existing_pages={"/": {"seo": {"title": "x", "description": "x"}, "blocks": []}})
    if not validation.get("ok"):
        raise RuntimeError(f"template validation failed for {site_id}: {validation.get('errors')}")
    unknown_nav = [item["path"] for item in navigation if item["path"] not in template_routes]
    if unknown_nav:
        raise RuntimeError(f"template navigation references missing routes for {site_id}: {unknown_nav}")

    brand = str(template.get("brand") or site_id)
    theme = str(template.get("theme") or "education-blue")
    locale = validate_locale(str(template.get("locale") or LOCALE))
    if locale != LOCALE:
        raise RuntimeError(f"unexpected template locale for {site_id}: {locale}")

    changes: list[dict[str, Any]] = []
    for route, page in (template.get("pages") or {}).items():
        page_copy = json.loads(json.dumps(page, ensure_ascii=False))
        blocks = page_copy.get("blocks") or []
        if route == "/":
            heroes = [block for block in blocks if isinstance(block, dict) and block.get("type") == "hero"]
            if len(heroes) != 1:
                raise RuntimeError(f"home template for {site_id} must contain exactly one hero")
            heroes[0]["title"] = str(matrix_row["heroTitle"])
        changes.append({"action": "upsert", "route": route, "seo": page_copy.get("seo"), "blocks": blocks})
    home_seo = (template.get("pages") or {}).get("/", {}).get("seo") or {}
    config = {
        "brand": brand,
        "theme": theme,
        "navigation": navigation,
        "icp": "R5A 隔离测试站点（非公网）",
        "copyright": f"© 2026 {brand} · R5A fixture-only",
        "defaultSeo": {
            "title": str(home_seo.get("title") or brand)[:120],
            "description": str(home_seo.get("description") or f"{brand} R5A 隔离 fixture 站点")[:300],
        },
    }

    store.create_site(
        site_id=site_id,
        tenant_id=TENANT,
        locale=locale,
        theme=theme,
        host=host,
        brand=brand,
        organization_id=ORG,
        activate=False,
    )
    _register_media(settings, store, site_id)
    approved_media = store.approved_media_ids(site_id)
    if approved_media != media_ids:
        raise RuntimeError(f"approved fixture media mismatch for {site_id}: {sorted(approved_media)}")

    version, edit_version = store.apply_draft_changes(
        site_id,
        locale,
        changes,
        expected_edit_version=1,
        base_published_revision=0,
        config=config,
        mode="merge",
        schema_version=SCHEMA_V2,
        known_products=load_candidate_products(),
        allowed_external_hosts=set(),
    )
    published_version, published_edit = _publish_site_revision(store, site_id, locale)

    # Normal fixture domain flow: request -> verify -> TLS-ready fixture state -> activate.
    request = store.request_domain(site_id, host, owner=ORG)
    if request.get("verificationState") != "pending":
        raise RuntimeError(f"domain request did not enter pending for {site_id}")
    store.verify_domain(site_id, host, txt_value=None, preauthorized=True)
    store.mark_tls_ready(site_id, host)
    activated = store.activate_domain(site_id, host, canonical_origin=f"http://{host}:3010", primary=True)
    if activated.get("status") != "active":
        raise RuntimeError(f"domain activation failed for {site_id}")
    binding = store.binding_for_host(host)
    if not binding or binding.site_id != site_id or binding.surface != "public":
        raise RuntimeError(f"public host binding not active for {site_id}")
    domains = store.list_domains(site_id)
    public_domain = next((item for item in domains if item["host"] == host), None)
    if not public_domain or public_domain.get("verification_state") != "verified" or public_domain.get("tls_state") != "ready":
        raise RuntimeError(f"domain state invalid for {site_id}: {domains}")

    typed = _publish_catalog_and_template(
        content_store,
        site_id=site_id,
        matrix_row=matrix_row,
        brand=brand,
        approved_media=approved_media,
    )
    released = store.published_site(site_id, locale)
    if not released or released.get("revision") != published_version:
        raise RuntimeError(f"published site state mismatch for {site_id}")
    if published_version != version or published_edit != edit_version:
        raise RuntimeError(f"published revision/edit version mismatch for {site_id}")

    published_routes = sorted((released.get("pages") or {}).keys())
    if published_routes != sorted(template_routes):
        raise RuntimeError(f"published routes mismatch for {site_id}: {published_routes} vs {sorted(template_routes)}")
    # Every distance-matrix anchor course must resolve through a real published binding.
    anchor_codes = sorted({row["courseCode"] for row in route_rows if row.get("courseCode")})
    by_code = {}
    catalog_courses = {item["payload"]["id"]: item for item in content_store.published_bindings(site_id, locale, entity_type="course")}
    for code in anchor_codes:
        if code not in catalog_courses:
            raise RuntimeError(f"route matrix anchor course {code} not published for {site_id}")
        by_code[code] = catalog_courses[code]["slug"]

    return {
        "siteId": site_id,
        "host": host,
        "urlBase": f"http://{host}:3010",
        "canonical": f"http://{host}:3010/",
        "wave": int(matrix_row.get("wave") or 0),
        "theme": theme,
        "brand": brand,
        "locale": locale,
        "revision": published_version,
        "publishedPointer": store.published_revision(site_id, locale),
        "pages": published_routes,
        "heroTitle": str(matrix_row["heroTitle"]),
        "accentProposal": str(matrix_row.get("themeAccentProposal") or ""),
        "routeAnchors": by_code,
        "courses": typed["courses"],
        "programs": typed["programs"],
        "products": typed["products"],
        "faculty": typed["faculty"],
        "projects": typed["projects"],
        "media": sorted(approved_media),
        "domain": {
            "verificationState": public_domain.get("verification_state"),
            "tlsState": public_domain.get("tls_state"),
            "tlsFixtureOnly": True,
            "activation": "isolated-fixture-only",
            "canonicalOrigin": public_domain.get("canonical_origin"),
            "redirectPolicy": public_domain.get("redirect_policy"),
        },
    }


def bootstrap_fixture(
    settings: Settings,
    *,
    password: str,
    run_id: str,
    manifest_path: Path | None = None,
    opt_in: bool | None = None,
) -> dict[str, Any]:
    enabled = os.environ.get("AI_PORTAL_R5A_FIXTURE") == "1" if opt_in is None else bool(opt_in)
    if not enabled:
        raise RuntimeError("R5A fixture bootstrap requires explicit AI_PORTAL_R5A_FIXTURE=1 opt-in")
    if settings.app_env != "test":
        raise RuntimeError("R5A fixture bootstrap requires APP_ENV=test")
    if settings.demo_seed or settings.catalog_seed:
        raise RuntimeError("R5A fixture bootstrap refuses DEMO_SEED / AI_PORTAL_CATALOG_SEED")
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", run_id or ""):
        raise ValueError("runId must be 8-80 safe random characters")
    _check_loopback(settings)
    data_dir = settings.data_dir.resolve()
    identity_dir = settings.identity_data_dir.resolve()
    _check_fresh_dir(data_dir, identity_dir)
    if settings.portal_db.exists() or settings.identity_db.exists():
        raise RuntimeError("existing portal/identity DB rejected; fixture requires fresh databases")
    matrix, route_rows, bundle_rows = load_fixture_config()
    matrix_by_site = {str(item["siteId"]): item for item in matrix["sites"]}

    data_dir.mkdir(parents=True, exist_ok=True)
    marker = {
        "mode": "TEST_FIXTURE_ONLY",
        "runId": run_id,
        "createdAt": _now(),
        "fixture": "AP-PORTAL-005R5A",
        "security": {
            "appEnv": settings.app_env,
            "loopbackOnly": True,
            "isolatedHostSuffix": ISOLATED_SUFFIX,
            "productionHostsTouched": [],
            "realTlsClaimed": False,
        },
    }
    marker_path = data_dir / RUN_MARKER
    marker_path.write_text(json.dumps(marker, ensure_ascii=False, indent=2), encoding="utf-8")

    identity_conn = connect(settings.identity_db)
    portal_conn = connect(settings.portal_db)
    try:
        apply_migrations(identity_conn, kind="identity")
        apply_migrations(portal_conn, kind="portal")
        users = _insert_fixture_users(identity_conn, password)
        store = PortalStore(portal_conn)
        content_store = ContentStore(portal_conn)
        assets = json.loads((CONTENT_004A / "config" / "assets.json").read_text(encoding="utf-8"))
        all_media_ids = {str(asset["id"]) for asset in assets}

        sites: list[dict[str, Any]] = []
        for site_id in ALLOWED_SITES:
            bundle_row = bundle_rows[site_id]
            site_rows = [row for row in route_rows if row["siteId"] == site_id]
            sites.append(
                _build_site(
                    settings=settings,
                    conn=portal_conn,
                    store=store,
                    content_store=content_store,
                    matrix_row=matrix_by_site[site_id],
                    bundle_row=bundle_row,
                    route_rows=site_rows,
                    media_ids=all_media_ids,
                )
            )
        _ensure_surfaces(portal_conn, site_id="education", now=_now())
        content_store.upsert_org_hall(slug=ORG, site_id="education", tenant_id=TENANT, organization_id=ORG)

        # Assertions over final persisted state, not only in-memory values.
        if portal_conn.execute("SELECT COUNT(*) AS n FROM sites").fetchone()["n"] != 8:
            raise RuntimeError("fixture must contain exactly 8 sites")
        if portal_conn.execute("SELECT COUNT(*) AS n FROM site_revisions WHERE state = 'published'").fetchone()["n"] < 8:
            raise RuntimeError("published revisions missing")
        if portal_conn.execute("SELECT COUNT(*) AS n FROM published_pointers").fetchone()["n"] != 8:
            raise RuntimeError("published pointers must cover exactly 8 sites")
        verified_hosts = [
            row["host"]
            for row in portal_conn.execute(
                "SELECT host FROM site_domains WHERE surface = 'public' AND verification_state = 'verified' AND tls_state = 'ready'"
            ).fetchall()
        ]
        if sorted(verified_hosts) != sorted(f"{site}{ISOLATED_SUFFIX}" for site in ALLOWED_SITES):
            raise RuntimeError(f"verified fixture hosts mismatch: {verified_hosts}")
        surfaces = portal_conn.execute("SELECT host, site_id, surface FROM site_domains WHERE surface IN ('admin','workspace') ORDER BY host").fetchall()
        produced = {(row["host"], row["site_id"], row["surface"]) for row in surfaces}
        if produced != {(ADMIN_HOST, "education", "admin"), (WORKSPACE_HOST, "education", "workspace")}:
            raise RuntimeError(f"admin/workspace surfaces missing: {sorted(produced)}")
        for site in sites:
            counts = {
                "courses": len(site["courses"]),
                "programs": len(site["programs"]),
                "products": len(site["products"]),
                "faculty": len(site["faculty"]),
                "projects": len(site["projects"]),
            }
            if counts["courses"] < 2 or min(counts["programs"], counts["products"], counts["faculty"], counts["projects"]) < 1:
                raise RuntimeError(f"typed minimums not met for {site['siteId']}: {counts}")

        manifest = {
            "mode": "TEST_FIXTURE_ONLY",
            "fixture": "AP-PORTAL-005R5A",
            "runId": run_id,
            "generatedAt": _now(),
            "productionActivation": False,
            "realEnrollment": False,
            "realTlsClaimed": False,
            "tlsTransport": "local HTTP fixture only; TLS-ready domain state is fixture-only and not real TLS",
            "isolatedHostSuffix": ISOLATED_SUFFIX,
            "tenantId": TENANT,
            "organizationId": ORG,
            "surfaces": {
                "adminHost": ADMIN_HOST,
                "workspaceHost": WORKSPACE_HOST,
                "authAuthority": settings.auth_issuer,
                "portalBase": settings.portal_public_base,
                "frontendPort": settings.frontend_port,
            },
            "users": users,
            "sites": sites,
            "syntheticProjectTemplates": [
                {"siteId": site["siteId"], "slug": site["projects"][0]["slug"], "fixtureOnly": True} for site in sites
            ],
            "showcase": {
                "enabled": os.environ.get("AI_PORTAL_SHOWCASE_ENABLED", "").lower() in {"1", "true", "yes", "on"},
                "fixtureOnly": True,
                "orgHallSlug": ORG,
                "profileSlug": "r5a-fixture-learner",
                "adultWorkId": "r5a-work-adult",
                "adultRevisionId": "rev-1",
                "adultSlug": "r5a-synthetic-work",
                "realSourcesClosed": True,
            },
            "routeMatrixRows": len(route_rows),
            "reviewer": "r5a-reviewer",
            "editor": "r5a-editor",
            "warnings": [
                "All users, organizations, media approvals and project templates are synthetic test fixtures.",
                "No real enrollment, offers, entitlements, faculty profiles, student works or client cases are present.",
            ],
        }
        if manifest_path is not None:
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest
    finally:
        identity_conn.close()
        portal_conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build isolated 005R5A browser-fixture portal data")
    parser.add_argument("--data-dir", default=os.environ.get("AI_PORTAL_DATA", ""))
    parser.add_argument("--identity-dir", default=os.environ.get("AI_PORTAL_IDENTITY_DATA", ""))
    parser.add_argument("--run-id", default="")
    parser.add_argument("--manifest", default="")
    args = parser.parse_args(argv)
    if not args.data_dir or not args.identity_dir:
        raise SystemExit("--data-dir and --identity-dir are required")
    if not os.environ.get("AI_PORTAL_FIXTURE_PASSWORD"):
        raise SystemExit("AI_PORTAL_FIXTURE_PASSWORD is required for synthetic fixture users")
    os.environ["AI_PORTAL_DATA"] = str(Path(args.data_dir).resolve())
    os.environ["AI_PORTAL_IDENTITY_DATA"] = str(Path(args.identity_dir).resolve())
    if not os.environ.get("APP_ENV"):
        os.environ["APP_ENV"] = "test"
    settings = load_settings()
    run_id = args.run_id or secrets.token_hex(8)
    manifest = bootstrap_fixture(
        settings,
        password=os.environ["AI_PORTAL_FIXTURE_PASSWORD"],
        run_id=run_id,
        manifest_path=Path(args.manifest).resolve() if args.manifest else None,
    )
    summary = {
        "ok": True,
        "mode": manifest["mode"],
        "runId": manifest["runId"],
        "sites": len(manifest["sites"]),
        "hosts": [site["host"] for site in manifest["sites"]],
        "publishedPointers": len(manifest["sites"]),
        "realTlsClaimed": False,
        "manifest": str(Path(args.manifest).resolve()) if args.manifest else None,
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
