"""Unified release candidates and atomic site activation (006B-01-R3 A02-A05/A09).

Scope = (tenant, organization, siteId, locale). A single `site_activation_roots` row is the
only public read pointer for ISOLATED_UNIFIED scopes; content release rows are immutable
snapshots pinned by exact revision/digest. Legacy CMS/Showcase remain the production authority.
All activation commands require an explicit isolated runtime marker + allowed root + test/dev env.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .content_registry import validate_payload as registry_validate_payload
from .content_schema import CONTROL_RE, iter_block_references, normalize_route
from .content_types import payload_digest
from .db import apply_migrations, connect
from .portal_store import PortalStore, utcnow
from .shadow_migration import SOURCE_TABLES, _schema_digest, _snapshot_digest

R3_ISOLATION_MARKER = "R3_ISOLATED_ACTIVATION"
LEGACY = "LEGACY"
ISOLATED_UNIFIED = "ISOLATED_UNIFIED"
MARKER_ENV = "AI_PORTAL_R3_ISOLATION_MARKER"
ROOT_ENV = "AI_PORTAL_R3_ALLOWED_ROOT"
ALLOWED_ENVS = {"test", "development"}


class ActivationError(RuntimeError):
    def __init__(self, code: str, status_code: int = 409):
        self.code = code
        self.status_code = status_code
        super().__init__(code)


class ActivationConflict(ActivationError):
    def __init__(self, code: str):
        super().__init__(code, 409)


class ActivationForbidden(ActivationError):
    def __init__(self, code: str):
        super().__init__(code, 403)


class ActivationInvalid(ActivationError):
    def __init__(self, code: str, status_code: int = 400):
        super().__init__(code, status_code)


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _sha256(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def scope_key(tenant_id: str, organization_id: str, site_id: str, locale: str) -> str:
    return f"{tenant_id}:{organization_id}|{site_id}|{locale}"


def _runtime_isolation(app_env: str, allowed_root: str | Path | None, isolation_marker: str | None) -> Path:
    if app_env not in ALLOWED_ENVS:
        raise ActivationForbidden("environment_not_isolated")
    if (isolation_marker or os.environ.get(MARKER_ENV)) != R3_ISOLATION_MARKER:
        raise ActivationForbidden("isolation_marker_required")
    raw_root = allowed_root or os.environ.get(ROOT_ENV)
    if not raw_root:
        raise ActivationForbidden("allowed_root_required")
    root = Path(raw_root).resolve()
    if not root.exists() or not root.is_dir():
        raise ActivationForbidden("allowed_root_invalid")
    return root


def _isolated_db_path(target_db: str | Path, allowed_root: Path) -> Path:
    raw = str(target_db)
    lowered = raw.lower()
    if "://" in raw or any(token in lowered for token in ("host=", "dbname=", "postgres", "mysql", "dsn=")):
        raise ActivationForbidden("target_path_rejected")
    raw_path = Path(raw)
    root = allowed_root.resolve()
    # Check symlinks on the unresolved path before resolve() collapses link components.
    lexical = Path(os.path.abspath(raw_path))
    try:
        relative = lexical.relative_to(root)
    except ValueError:
        relative = None
    if raw_path.is_symlink():
        raise ActivationForbidden("symlink_rejected")
    if relative is not None:
        current = root
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise ActivationForbidden("symlink_rejected")
    path = raw_path.resolve()
    name = path.name.lower()
    if "production" in name or name.startswith("live") or "live.db" in name:
        raise ActivationForbidden("target_path_rejected")
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ActivationForbidden("target_outside_allowed_root") from exc
    if path.is_symlink():
        raise ActivationForbidden("symlink_rejected")
    if not path.exists() or not path.is_file():
        raise ActivationInvalid("target_missing", 404)
    try:
        stat = os.stat(path)
        if stat.st_nlink > 1:
            raise ActivationForbidden("hardlink_rejected")
    except OSError as exc:
        raise ActivationInvalid("target_unreadable", 400) from exc
    return path


def _conn(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    apply_migrations(conn, kind="portal")
    return conn


def _site_scope(conn: sqlite3.Connection, site_id: str, locale: str | None) -> dict[str, Any]:
    site = conn.execute("SELECT * FROM sites WHERE site_id = ?", (site_id,)).fetchone()
    if not site:
        raise ActivationConflict("site_missing")
    chosen = locale or site["locale"] or "zh-CN"
    if chosen not in {"zh-CN", "en-US"}:
        raise ActivationConflict("locale_invalid")
    if not site["organization_id"]:
        raise ActivationConflict("site_organization_missing")
    return {
        "siteId": site_id,
        "tenantId": site["tenant_id"],
        "organizationId": site["organization_id"],
        "locale": chosen,
        "scopeKey": scope_key(site["tenant_id"], site["organization_id"], site_id, chosen),
    }


def _assert_authority(
    scope: dict[str, Any], expected: tuple[str, str, str] | None, *, candidate: bool = False
) -> None:
    """Server-derived authority must match after acquiring the write transaction."""
    if expected is not None and (scope["siteId"], scope["tenantId"], scope["organizationId"]) != expected:
        raise ActivationInvalid("candidate_not_found" if candidate else "site_scope_changed", 404)


def _assert_candidate_authority(row: sqlite3.Row | None, expected: tuple[str, str, str] | None) -> None:
    if expected is not None and (
        row is None or (row["site_id"], row["tenant_id"], row["organization_id"]) != expected
    ):
        raise ActivationInvalid("candidate_not_found", 404)


def _root(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM site_activation_roots WHERE scope_key = ?", (key,)).fetchone()


def activation_release_id(scope: str, route: str, entity_id: str, revision: int, revision_digest: str) -> str:
    raw = f"{scope}|{route}|{entity_id}|{revision}|{revision_digest}".encode("utf-8")
    return "rel_r3_" + hashlib.sha256(raw).hexdigest()[:24]


def _normalize_redirects(redirects: Any, active_routes: set[str]) -> list[dict[str, str]]:
    if redirects is None:
        return []
    if not isinstance(redirects, list) or len(redirects) > 100:
        raise ActivationConflict("redirect_invalid")
    cleaned: list[dict[str, str]] = []
    seen_from: set[str] = set()
    graph: dict[str, str] = {}
    for item in redirects:
        if not isinstance(item, dict) or set(item) != {"from", "to"}:
            raise ActivationConflict("redirect_invalid")
        try:
            source = normalize_route(str(item["from"]))
            target = normalize_route(str(item["to"]))
        except ValueError as exc:
            raise ActivationConflict("redirect_invalid") from exc
        if source == target or source in active_routes or source in seen_from:
            raise ActivationConflict("redirect_conflict")
        seen_from.add(source)
        graph[source] = target
        cleaned.append({"from": source, "to": target})
    for start in graph:
        current = start
        seen: set[str] = set()
        while current in graph:
            if current in seen:
                raise ActivationConflict("redirect_cycle")
            seen.add(current)
            current = graph[current]
    return sorted(cleaned, key=lambda entry: entry["from"])


def _site_config(conn: sqlite3.Connection, scope: dict[str, Any]) -> dict[str, Any]:
    published = PortalStore(conn).published_site(scope["siteId"], scope["locale"])
    if not published:
        raise ActivationConflict("legacy_site_unpublished")
    return {
        "brand": published.get("brand"),
        "theme": published.get("theme"),
        "navigation": published.get("navigation") or [],
        "icp": published.get("icp"),
        "copyright": published.get("copyright"),
        "defaultSeo": published.get("defaultSeo"),
        "appOrigin": published.get("appOrigin"),
        "legacySiteVersion": published.get("revision"),
        "schemaVersion": published.get("schemaVersion"),
    }


def _approved_media(conn: sqlite3.Connection, site_id: str) -> set[str]:
    return {
        row["asset_id"]
        for row in conn.execute(
            "SELECT asset_id FROM media_assets WHERE site_id = ? AND approval_state = 'approved' AND license != ''",
            (site_id,),
        )
    }


def _validate_page_payload(payload: Any, approved_media: set[str]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ActivationConflict("page_payload_invalid")
    try:
        cleaned = registry_validate_payload("page", payload, allow_shadow=True)
    except ValueError as exc:
        raise ActivationConflict("page_payload_invalid") from exc
    asset_ids = {value for kind, value, _ in iter_block_references(cleaned["blocks"]) if kind == "assetId"}
    if asset_ids - approved_media:
        raise ActivationConflict("media_not_approved")
    return cleaned


def _validate_showcase_payload(payload: Any) -> dict[str, Any]:
    try:
        return registry_validate_payload("showcase", payload, allow_shadow=True)
    except ValueError as exc:
        raise ActivationConflict("showcase_payload_invalid") from exc


def _content_state_digest(conn: sqlite3.Connection, scope: dict[str, Any]) -> str:
    """Deterministic snapshot of all unified content in this tenant/org/locale scope.

    Used as a clock-independent rollback dirty watermark: any unified create/revise/archive
    changes this digest even when timestamps share the same second/microsecond.
    """
    entities = conn.execute(
        """SELECT entity_id, entity_type, stable_slug, current_revision, state, availability,
                  archived, edit_generation, import_hash, source_owner, source_id, owner_scope,
                  public_alias, created_at, updated_at
           FROM content_entities
           WHERE tenant_id = ? AND organization_id = ? AND locale = ?
           ORDER BY entity_id""",
        (scope["tenantId"], scope["organizationId"], scope["locale"]),
    ).fetchall()
    revisions = conn.execute(
        """SELECT r.entity_id, r.revision, r.edit_version, r.source_revision, r.source_digest,
                  r.schema_version, r.field_provenance, r.typed_payload, r.actor, r.state, r.created_at
           FROM content_revisions r
           JOIN content_entities e ON e.entity_id = r.entity_id
           WHERE e.tenant_id = ? AND e.organization_id = ? AND e.locale = ?
           ORDER BY r.entity_id, r.revision""",
        (scope["tenantId"], scope["organizationId"], scope["locale"]),
    ).fetchall()
    return _sha256({"entities": [list(row) for row in entities], "revisions": [list(row) for row in revisions]})


def _legacy_content_edits_after(conn: sqlite3.Connection, scope: dict[str, Any], activation_created_at: str) -> bool:
    """Fallback for pre-watermark activations: exact datetime comparison, not SQLite julianday."""
    created = _parse_time(activation_created_at)
    revisions = conn.execute(
        """SELECT r.created_at FROM content_revisions r
           JOIN content_entities e ON e.entity_id = r.entity_id
           WHERE e.tenant_id = ? AND e.organization_id = ? AND e.locale = ?""",
        (scope["tenantId"], scope["organizationId"], scope["locale"]),
    ).fetchall()
    if any(_parse_time(row["created_at"]) > created for row in revisions):
        return True
    entities = conn.execute(
        """SELECT updated_at FROM content_entities
           WHERE tenant_id = ? AND organization_id = ? AND locale = ?""",
        (scope["tenantId"], scope["organizationId"], scope["locale"]),
    ).fetchall()
    return any(_parse_time(row["updated_at"]) > created for row in entities)


def _manifest_body(manifest: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in manifest.items() if key != "candidateDigest"}


def _manifest_digest(manifest: dict[str, Any]) -> str:
    return _sha256(_manifest_body(manifest))


def prepare_candidate(
    target_db: str | Path,
    *,
    run_id: str,
    site_id: str,
    locale: str,
    expected_generation: int,
    actor: str,
    allowed_root: str | Path | None = None,
    isolation_marker: str | None = None,
    app_env: str = "production",
    expected_authority: tuple[str, str, str] | None = None,
    redirects: Any = None,
) -> dict[str, Any]:
    root = _runtime_isolation(app_env, allowed_root, isolation_marker)
    path = _isolated_db_path(target_db, root)
    conn = _conn(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        scope = _site_scope(conn, site_id, locale)
        _assert_authority(scope, expected_authority)
        current_root = _root(conn, scope["scopeKey"])
        current_generation = int(current_root["generation"]) if current_root else 0
        if int(expected_generation) != current_generation:
            raise ActivationConflict("stale_generation")
        run = conn.execute("SELECT * FROM shadow_import_runs WHERE run_id = ?", (run_id,)).fetchone()
        if not run or run["status"] != "completed" or run["site_id"] != site_id or run["locale"] != scope["locale"]:
            raise ActivationConflict("shadow_run_invalid")
        if run["schema_digest"] != _schema_digest():
            raise ActivationConflict("schema_drift")
        if _snapshot_digest(conn, SOURCE_TABLES) != run["source_snapshot"]:
            raise ActivationConflict("source_drift")
        bundle_row = conn.execute(
            "SELECT * FROM shadow_site_bundles WHERE run_id = ? AND site_id = ? AND locale = ? ORDER BY created_at DESC LIMIT 1",
            (run_id, site_id, scope["locale"]),
        ).fetchone()
        if not bundle_row:
            raise ActivationConflict("bundle_missing")
        try:
            bundle = json.loads(bundle_row["manifest_json"])
        except (TypeError, ValueError) as exc:
            raise ActivationConflict("bundle_invalid") from exc
        if not isinstance(bundle, dict) or _sha256({k: v for k, v in bundle.items() if k != "bundleDigest"}) != bundle.get("bundleDigest"):
            raise ActivationConflict("bundle_digest_mismatch")
        if bundle.get("bundleDigest") != bundle_row["bundle_digest"] or bundle.get("siteId") != site_id or bundle.get("locale") != scope["locale"]:
            raise ActivationConflict("bundle_scope_mismatch")
        if str(bundle.get("legacySiteVersion")) != str(bundle_row["legacy_version"]) or bundle.get("configDigest") != bundle_row["config_digest"]:
            raise ActivationConflict("bundle_scope_mismatch")
        site_config = _site_config(conn, scope)
        if bundle.get("legacySiteVersion") is not None and str(site_config["legacySiteVersion"]) != str(bundle.get("legacySiteVersion")):
            raise ActivationConflict("legacy_version_drift")
        # Reject incomplete/conflicting run items (any blocked/quarantined item blocks activation).
        bad_items = conn.execute(
            "SELECT COUNT(*) FROM shadow_import_items WHERE run_id = ? AND (status IN ('blocked','quarantined') OR error_code IS NOT NULL AND error_code NOT IN ('state_withdrawn','grant_inactive','minor_unapproved','source_denied','consent_incomplete','grant_stale','purpose_mismatch','review_kind_denied'))",
            (run_id,),
        ).fetchone()[0]
        if bad_items:
            raise ActivationConflict("run_incomplete_or_conflict")
        active_routes_raw = bundle.get("activeRoutes")
        routes_manifest = bundle.get("routes")
        if not isinstance(active_routes_raw, list) or not isinstance(routes_manifest, dict):
            raise ActivationConflict("bundle_invalid")
        if "/" not in active_routes_raw:
            raise ActivationConflict("root_route_missing")
        active_routes: list[dict[str, Any]] = []
        seen_routes: set[str] = set()
        approved_media = _approved_media(conn, site_id)
        for raw_route in active_routes_raw:
            try:
                route = normalize_route(str(raw_route))
            except ValueError as exc:
                raise ActivationConflict("route_invalid") from exc
            if route != raw_route or route in seen_routes:
                raise ActivationConflict("route_duplicate_or_unnormalized")
            seen_routes.add(route)
            mapped = routes_manifest.get(route)
            if not isinstance(mapped, dict) or mapped.get("status") != "mapped" or mapped.get("visibility") != "shadow":
                raise ActivationConflict("active_route_quarantined")
            if mapped.get("kind") != "page" or not mapped.get("targetEntityId") or not mapped.get("targetRevision"):
                raise ActivationConflict("active_route_not_mapped")
            entity_id = str(mapped["targetEntityId"])
            revision_no = int(mapped["targetRevision"])
            entity = conn.execute("SELECT * FROM content_entities WHERE entity_id = ?", (entity_id,)).fetchone()
            if not entity or entity["entity_type"] != "page" or entity["archived"]:
                raise ActivationConflict("target_entity_invalid")
            if entity["tenant_id"] != scope["tenantId"] or entity["organization_id"] != scope["organizationId"] or entity["locale"] != scope["locale"]:
                raise ActivationConflict("cross_scope_reference")
            if entity["owner_scope"] != f"{scope['tenantId']}:{scope['organizationId']}":
                raise ActivationConflict("cross_scope_reference")
            revision = conn.execute(
                "SELECT * FROM content_revisions WHERE entity_id = ? AND revision = ?", (entity_id, revision_no)
            ).fetchone()
            if not revision:
                raise ActivationConflict("target_revision_missing")
            try:
                payload = json.loads(revision["typed_payload"] or "{}")
            except (TypeError, ValueError) as exc:
                raise ActivationConflict("page_payload_invalid") from exc
            cleaned = _validate_page_payload(payload, approved_media)
            digest = payload_digest(cleaned)
            if revision["source_digest"] != digest:
                raise ActivationConflict("revision_digest_mismatch")
            ledger = conn.execute(
                """SELECT * FROM shadow_import_items WHERE run_id = ? AND legacy_kind = 'page' AND stable_key = ? AND target_entity_id = ?
                   AND target_revision = ? AND status = 'done' AND action = 'import' AND visibility = 'shadow' AND error_code IS NULL""",
                (run_id, entity["stable_slug"], entity_id, revision_no),
            ).fetchone()
            if not ledger or ledger["route"] != route or ledger["source_digest"] != mapped.get("sourceDigest"):
                raise ActivationConflict("shadow_item_mismatch")
            revision_digest = str(revision["source_digest"])
            release_id = activation_release_id(scope["scopeKey"], route, entity_id, revision_no, revision_digest)
            active_routes.append(
                {
                    "route": route,
                    "entityId": entity_id,
                    "stableKey": entity["stable_slug"],
                    "revision": revision_no,
                    "releaseId": release_id,
                    "revisionDigest": revision_digest,
                    "payloadDigest": digest,
                    "schemaVersion": "page/v1",
                    "sourceDigest": mapped.get("sourceDigest"),
                }
            )
        active_routes.sort(key=lambda item: item["route"])
        removed_raw = bundle.get("removedRoutes") or []
        removed_routes: list[str] = []
        for raw in removed_raw:
            try:
                route = normalize_route(str(raw))
            except ValueError:
                removed_routes.append(str(raw))
                continue
            if route in seen_routes:
                raise ActivationConflict("removed_route_conflict")
            removed_routes.append(route)
        removed_routes = sorted(set(removed_routes))
        normalized_redirects = _normalize_redirects(redirects, seen_routes)
        # Showcase public refs: only imported shadow items; hidden tombstones stay excluded.
        showcase_refs: list[dict[str, Any]] = []
        showcase_rows = conn.execute(
            """SELECT * FROM shadow_import_items WHERE run_id = ? AND legacy_kind = 'showcase' AND status = 'done'
               AND action = 'import' AND visibility = 'shadow' ORDER BY stable_key, legacy_version""",
            (run_id,),
        ).fetchall()
        latest_showcase: dict[str, sqlite3.Row] = {}
        for item in showcase_rows:
            latest_showcase[item["stable_key"]] = item
        for stable, item in sorted(latest_showcase.items()):
            entity = conn.execute("SELECT * FROM content_entities WHERE entity_id = ?", (item["target_entity_id"],)).fetchone()
            if not entity or entity["entity_type"] != "showcase" or entity["archived"]:
                raise ActivationConflict("target_entity_invalid")
            if entity["tenant_id"] != scope["tenantId"] or entity["organization_id"] != scope["organizationId"] or entity["locale"] != scope["locale"]:
                raise ActivationConflict("cross_scope_reference")
            revision_no = int(item["target_revision"] or 0)
            revision = conn.execute(
                "SELECT * FROM content_revisions WHERE entity_id = ? AND revision = ?", (entity["entity_id"], revision_no)
            ).fetchone()
            if not revision:
                raise ActivationConflict("target_revision_missing")
            try:
                payload = json.loads(revision["typed_payload"] or "{}")
            except (TypeError, ValueError) as exc:
                raise ActivationConflict("showcase_payload_invalid") from exc
            cleaned = _validate_showcase_payload(payload)
            if revision["source_digest"] != payload_digest(cleaned):
                raise ActivationConflict("revision_digest_mismatch")
            revision_digest = str(revision["source_digest"])
            release_id = activation_release_id(scope["scopeKey"], f"showcase:{stable}", entity["entity_id"], revision_no, revision_digest)
            showcase_refs.append(
                {
                    "stableKey": stable,
                    "entityId": entity["entity_id"],
                    "revision": revision_no,
                    "releaseId": release_id,
                    "revisionDigest": revision_digest,
                    "payloadDigest": payload_digest(cleaned),
                    "schemaVersion": "showcase/v1",
                    "sourceDigest": item["source_digest"],
                }
            )
        manifest: dict[str, Any] = {
            "schemaVersion": 1,
            "mode": ISOLATED_UNIFIED,
            "scope": {key: scope[key] for key in ("tenantId", "organizationId", "siteId", "locale")},
            "shadowRunId": run_id,
            "sourceSnapshot": run["source_snapshot"],
            "legacySiteVersion": bundle.get("legacySiteVersion"),
            "configDigest": bundle.get("configDigest"),
            "schemaDigest": run["schema_digest"],
            "bundleDigest": bundle.get("bundleDigest"),
            "targetBaseline": run["target_baseline"],
            "expectedGeneration": int(expected_generation),
            "siteConfig": site_config,
            "activeRoutes": active_routes,
            "removedRoutes": removed_routes,
            "redirects": normalized_redirects,
            "showcaseRefs": showcase_refs,
            "contentStateDigest": _content_state_digest(conn, scope),
        }
        candidate_digest = _manifest_digest(manifest)
        manifest["candidateDigest"] = candidate_digest
        candidate_id = "cand_" + candidate_digest.split(":", 1)[-1][:20]
        existing = conn.execute("SELECT * FROM site_activation_candidates WHERE candidate_id = ?", (candidate_id,)).fetchone()
        if existing:
            if existing["candidate_digest"] != candidate_digest or existing["scope_key"] != scope["scopeKey"]:
                raise ActivationConflict("candidate_conflict")
            return {"candidateId": candidate_id, "digest": candidate_digest, "generation": current_generation, "expectedGeneration": int(expected_generation), "routeCount": len(active_routes), "removedCount": len(removed_routes), "showcaseCount": len(showcase_refs), "state": existing["status"], "unchanged": True}
        now = _now()
        conn.execute(
            """INSERT INTO site_activation_candidates (
                 candidate_id, candidate_digest, scope_key, site_id, tenant_id, organization_id, locale, mode,
                 shadow_run_id, source_snapshot, legacy_site_version, config_digest, schema_digest, bundle_digest,
                 target_baseline, expected_generation, manifest_json, status, created_by, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'prepared', ?, ?)""",
            (
                candidate_id, candidate_digest, scope["scopeKey"], site_id, scope["tenantId"], scope["organizationId"], scope["locale"], ISOLATED_UNIFIED,
                run_id, run["source_snapshot"], str(bundle.get("legacySiteVersion")), str(bundle.get("configDigest")), run["schema_digest"], str(bundle.get("bundleDigest")),
                run["target_baseline"], int(expected_generation), json.dumps(manifest, ensure_ascii=False, sort_keys=True), actor, now,
            ),
        )
        conn.execute(
            "INSERT INTO audit_events (event_id, actor, tenant_id, resource, action, trace_id, occurred_at, detail) VALUES (?, ?, ?, ?, 'r3_candidate_prepared', ?, ?, ?)",
            (str(secrets.token_hex(12)), actor, scope["tenantId"], candidate_id, str(secrets.token_hex(8)), now, json.dumps({"scope": scope["scopeKey"], "digest": candidate_digest})),
        )
        conn.commit()
        return {"candidateId": candidate_id, "digest": candidate_digest, "generation": current_generation, "expectedGeneration": int(expected_generation), "routeCount": len(active_routes), "removedCount": len(removed_routes), "showcaseCount": len(showcase_refs), "state": "prepared"}
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def review_candidate(
    target_db: str | Path,
    *,
    candidate_id: str,
    digest: str,
    actor: str,
    can_review: bool,
    allowed_root: str | Path | None = None,
    isolation_marker: str | None = None,
    app_env: str = "production",
    expected_authority: tuple[str, str, str] | None = None,
    expires_seconds: int = 3600,
) -> dict[str, Any]:
    root = _runtime_isolation(app_env, allowed_root, isolation_marker)
    path = _isolated_db_path(target_db, root)
    if not can_review:
        raise ActivationForbidden("review_permission_denied")
    conn = _conn(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        candidate = conn.execute("SELECT * FROM site_activation_candidates WHERE candidate_id = ?", (candidate_id,)).fetchone()
        _assert_candidate_authority(candidate, expected_authority)
        if not candidate or candidate["candidate_digest"] != digest:
            raise ActivationConflict("candidate_not_found_or_digest_mismatch")
        if candidate["created_by"] == actor:
            raise ActivationForbidden("self_review_forbidden")
        if candidate["status"] == "activated":
            raise ActivationConflict("candidate_already_activated")
        if candidate["status"] not in {"prepared", "approved"}:
            raise ActivationConflict("candidate_state_invalid")
        scope = _site_scope(conn, candidate["site_id"], candidate["locale"])
        _assert_authority(scope, expected_authority, candidate=True)
        current_root = _root(conn, scope["scopeKey"])
        current_generation = int(current_root["generation"]) if current_root else 0
        if candidate["scope_key"] != scope["scopeKey"] or int(candidate["expected_generation"]) != current_generation:
            raise ActivationConflict("stale_generation")
        rows = conn.execute(
            """SELECT * FROM site_activation_approvals
               WHERE candidate_id = ? AND candidate_digest = ? AND decision = 'approved'
               ORDER BY created_at DESC, approval_id DESC""", (candidate_id, digest)
        ).fetchall()
        now_utc = datetime.now(timezone.utc)
        active = [row for row in rows if _parse_time(row["expires_at"]) > now_utc]
        if len(active) > 1:
            raise ActivationConflict("approval_conflict")
        if active:
            existing = active[0]
            conn.rollback()
            return {"approvalRef": existing["approval_id"], "candidateId": candidate_id, "digest": digest, "expiresAt": existing["expires_at"], "actor": existing["actor"], "unchanged": True}
        now_dt = datetime.now(timezone.utc).replace(microsecond=0)
        now = now_dt.isoformat().replace("+00:00", "Z")
        expires = (now_dt + timedelta(seconds=max(1, min(int(expires_seconds), 7200)))).isoformat().replace("+00:00", "Z")
        approval_ref = "apr_" + secrets.token_hex(12)
        conn.execute(
            "INSERT INTO site_activation_approvals (approval_id, candidate_id, candidate_digest, actor, decision, expires_at, created_at) VALUES (?, ?, ?, ?, 'approved', ?, ?)",
            (approval_ref, candidate_id, digest, actor, expires, now),
        )
        conn.execute("UPDATE site_activation_candidates SET status = 'approved' WHERE candidate_id = ? AND candidate_digest = ?", (candidate_id, digest))
        conn.execute(
            "INSERT INTO audit_events (event_id, actor, tenant_id, resource, action, trace_id, occurred_at, detail) VALUES (?, ?, ?, ?, 'r3_candidate_reviewed', ?, ?, ?)",
            (str(secrets.token_hex(12)), actor, candidate["tenant_id"], candidate_id, str(secrets.token_hex(8)), now, json.dumps({"digest": digest, "approvalRef": approval_ref})),
        )
        conn.commit()
        return {"approvalRef": approval_ref, "candidateId": candidate_id, "digest": digest, "expiresAt": expires, "actor": actor}
    except ActivationError:
        conn.rollback()
        raise
    except sqlite3.Error as exc:
        conn.rollback()
        raise ActivationConflict("approval_write_failed") from exc
    finally:
        conn.close()


def _validate_activation_manifest(
    conn: sqlite3.Connection, manifest: dict[str, Any], approval_digest: str, scope: dict[str, Any], *, require_releases: bool = False
) -> None:
    if _manifest_digest(manifest) != approval_digest or manifest.get("candidateDigest") != approval_digest:
        raise ActivationConflict("candidate_digest_mismatch")
    if manifest.get("mode") != ISOLATED_UNIFIED:
        raise ActivationConflict("mode_invalid")
    manifest_scope = manifest.get("scope") or {}
    for key in ("tenantId", "organizationId", "siteId", "locale"):
        if manifest_scope.get(key) != scope[key]:
            raise ActivationConflict("scope_mismatch")
    run = conn.execute("SELECT * FROM shadow_import_runs WHERE run_id = ?", (manifest.get("shadowRunId"),)).fetchone()
    if not run or run["status"] != "completed" or run["source_snapshot"] != manifest.get("sourceSnapshot") or run["site_id"] != scope["siteId"] or run["locale"] != scope["locale"]:
        raise ActivationConflict("shadow_run_invalid")
    bundle = conn.execute(
        "SELECT * FROM shadow_site_bundles WHERE run_id = ? AND site_id = ? AND locale = ?", (manifest.get("shadowRunId"), scope["siteId"], scope["locale"])
    ).fetchone()
    if not bundle or bundle["bundle_digest"] != manifest.get("bundleDigest"):
        raise ActivationConflict("bundle_digest_mismatch")
    active = manifest.get("activeRoutes") or []
    if not any(entry.get("route") == "/" for entry in active):
        raise ActivationConflict("root_route_missing")
    removed = set(manifest.get("removedRoutes") or [])
    if removed & {entry.get("route") for entry in active}:
        raise ActivationConflict("removed_route_conflict")
    _normalize_redirects(manifest.get("redirects") or [], {entry.get("route") for entry in active})
    approved_media = _approved_media(conn, scope["siteId"])
    for entry in active + manifest.get("showcaseRefs", []):
        entity = conn.execute("SELECT * FROM content_entities WHERE entity_id = ?", (entry.get("entityId"),)).fetchone()
        if not entity or entity["archived"] or entity["tenant_id"] != scope["tenantId"] or entity["organization_id"] != scope["organizationId"] or entity["locale"] != scope["locale"]:
            raise ActivationConflict("cross_scope_reference")
        revision = conn.execute(
            "SELECT * FROM content_revisions WHERE entity_id = ? AND revision = ?", (entry.get("entityId"), entry.get("revision"))
        ).fetchone()
        if not revision or revision["source_digest"] != entry.get("revisionDigest"):
            raise ActivationConflict("revision_digest_mismatch")
        try:
            payload = json.loads(revision["typed_payload"] or "{}")
        except (TypeError, ValueError) as exc:
            raise ActivationConflict("payload_invalid") from exc
        if entry.get("schemaVersion") == "page/v1":
            if entity["entity_type"] != "page":
                raise ActivationConflict("target_entity_invalid")
            cleaned = _validate_page_payload(payload, approved_media)
        elif entry.get("schemaVersion") == "showcase/v1":
            if entity["entity_type"] != "showcase":
                raise ActivationConflict("target_entity_invalid")
            cleaned = _validate_showcase_payload(payload)
        else:
            raise ActivationConflict("manifest_invalid")
        if payload_digest(cleaned) != entry.get("payloadDigest"):
            raise ActivationConflict("payload_digest_mismatch")
        release = conn.execute("SELECT * FROM content_site_releases WHERE release_id = ?", (entry.get("releaseId"),)).fetchone()
        if release:
            if (
                release["revoked"]
                or not release["visible"]
                or release["entity_id"] != entry.get("entityId")
                or release["site_id"] != scope["siteId"]
                or release["locale"] != scope["locale"]
                or int(release["entity_revision"]) != int(entry.get("revision"))
            ):
                raise ActivationConflict("release_invalid")
            continue
        if require_releases:
            raise ActivationConflict("release_invalid")
        # Release record not yet written (prepare pins deterministic releaseId; activate writes it atomically).


def _ensure_release_record(conn: sqlite3.Connection, manifest: dict[str, Any], scope: dict[str, Any], actor: str, approved_digest: str, now: str, generation: int) -> None:
    for index, entry in enumerate(list(manifest.get("activeRoutes") or []) + list(manifest.get("showcaseRefs") or [])):
        release_id = entry["releaseId"]
        existing = conn.execute("SELECT * FROM content_site_releases WHERE release_id = ?", (release_id,)).fetchone()
        if existing:
            if existing["revoked"] or not existing["visible"] or existing["entity_id"] != entry["entityId"] or int(existing["entity_revision"]) != int(entry["revision"]) or existing["site_id"] != scope["siteId"] or existing["locale"] != scope["locale"]:
                raise ActivationConflict("release_invalid")
            continue
        entity = conn.execute("SELECT stable_slug FROM content_entities WHERE entity_id = ?", (entry["entityId"],)).fetchone()
        if not entity:
            raise ActivationConflict("target_entity_invalid")
        conn.execute(
            """INSERT INTO content_site_releases (
                 release_id, site_id, entity_id, locale, entity_revision, published_override, slug, visible, ordering,
                 media_refs, reviewed_by, reviewed_at, approved_digest, previous_release_id, publish_event, revoked, created_at
               ) VALUES (?, ?, ?, ?, ?, '{}', ?, 1, ?, '[]', ?, ?, ?, NULL, ?, 0, ?)""",
            (
                release_id, scope["siteId"], entry["entityId"], scope["locale"], int(entry["revision"]), entity["stable_slug"],
                index, actor, now, approved_digest, generation + 1, now,
            ),
        )


def _existing_idempotent(conn: sqlite3.Connection, key: str, idempotency_key: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM site_activations WHERE scope_key = ? AND idempotency_key = ?", (key, idempotency_key)).fetchone()


def _validate_fresh_candidate(
    conn: sqlite3.Connection, candidate: sqlite3.Row, manifest: dict[str, Any], scope: dict[str, Any]
) -> None:
    """Activation-only freshness; never invalidate historical public snapshots for unrelated edits."""
    run = conn.execute(
        "SELECT * FROM shadow_import_runs WHERE run_id = ?", (candidate["shadow_run_id"],)
    ).fetchone()
    if not run or run["status"] != "completed" or run["run_id"] != manifest.get("shadowRunId"):
        raise ActivationConflict("shadow_run_invalid")
    if not (run["schema_digest"] == candidate["schema_digest"] == manifest.get("schemaDigest") == _schema_digest()):
        raise ActivationConflict("schema_drift")
    if not (run["source_snapshot"] == candidate["source_snapshot"] == manifest.get("sourceSnapshot")
            == _snapshot_digest(conn, SOURCE_TABLES)):
        raise ActivationConflict("source_drift")
    if run["target_baseline"] != candidate["target_baseline"] or run["target_baseline"] != manifest.get("targetBaseline"):
        raise ActivationConflict("target_drift")
    bundle = conn.execute(
        "SELECT * FROM shadow_site_bundles WHERE run_id = ? AND site_id = ? AND locale = ?",
        (run["run_id"], scope["siteId"], scope["locale"]),
    ).fetchone()
    if not bundle:
        raise ActivationConflict("bundle_missing")
    try:
        body = json.loads(bundle["manifest_json"])
    except (TypeError, ValueError) as exc:
        raise ActivationConflict("bundle_invalid") from exc
    if not isinstance(body, dict) or _sha256({k: v for k, v in body.items() if k != "bundleDigest"}) != body.get("bundleDigest"):
        raise ActivationConflict("bundle_digest_mismatch")
    if not (body.get("bundleDigest") == bundle["bundle_digest"] == candidate["bundle_digest"] == manifest.get("bundleDigest")):
        raise ActivationConflict("bundle_digest_mismatch")
    if not (body.get("configDigest") == bundle["config_digest"] == candidate["config_digest"] == manifest.get("configDigest")):
        raise ActivationConflict("bundle_scope_mismatch")
    if str(body.get("legacySiteVersion")) != str(bundle["legacy_version"]) or str(bundle["legacy_version"]) != str(candidate["legacy_site_version"]):
        raise ActivationConflict("legacy_version_drift")
    bad_items = conn.execute(
        """SELECT COUNT(*) FROM shadow_import_items WHERE run_id = ? AND
           (status IN ('blocked','quarantined') OR error_code IS NOT NULL AND
            error_code NOT IN ('state_withdrawn','grant_inactive','minor_unapproved','source_denied',
              'consent_incomplete','grant_stale','purpose_mismatch','review_kind_denied'))""",
        (run["run_id"],),
    ).fetchone()[0]
    if bad_items:
        raise ActivationConflict("run_incomplete_or_conflict")


def activate_candidate(
    target_db: str | Path,
    *,
    candidate_id: str,
    digest: str,
    approval_ref: str,
    expected_generation: int,
    idempotency_key: str,
    actor: str,
    can_activate: bool,
    allowed_root: str | Path | None = None,
    isolation_marker: str | None = None,
    app_env: str = "production",
    expected_authority: tuple[str, str, str] | None = None,
) -> dict[str, Any]:
    root = _runtime_isolation(app_env, allowed_root, isolation_marker)
    path = _isolated_db_path(target_db, root)
    if not can_activate:
        raise ActivationForbidden("activate_permission_denied")
    if not idempotency_key or len(idempotency_key) > 160:
        raise ActivationInvalid("idempotency_key_required")
    conn = _conn(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        candidate = conn.execute("SELECT * FROM site_activation_candidates WHERE candidate_id = ?", (candidate_id,)).fetchone()
        _assert_candidate_authority(candidate, expected_authority)
        if not candidate:
            raise ActivationConflict("candidate_not_found")
        if candidate["candidate_digest"] != digest:
            raise ActivationConflict("candidate_digest_mismatch")
        scope = _site_scope(conn, candidate["site_id"], candidate["locale"])
        _assert_authority(scope, expected_authority, candidate=True)
        if scope["scopeKey"] != candidate["scope_key"]:
            raise ActivationConflict("scope_mismatch")
        try:
            manifest = json.loads(candidate["manifest_json"])
        except (TypeError, ValueError) as exc:
            raise ActivationConflict("manifest_invalid") from exc
        if not isinstance(manifest, dict) or _manifest_digest(manifest) != digest or manifest.get("candidateDigest") != digest:
            conn.rollback()
            raise ActivationConflict("candidate_digest_mismatch")
        try:
            prior = _existing_idempotent(conn, scope["scopeKey"], idempotency_key)
            if prior:
                if (
                    prior["kind"] == "activate"
                    and prior["candidate_id"] == candidate_id
                    and prior["manifest_digest"] == digest
                    and prior["approval_ref"] == approval_ref
                    and prior["activated_by"] == actor
                    and int(prior["generation"]) == int(expected_generation) + 1
                ):
                    conn.rollback()
                    return {"activationId": prior["activation_id"], "generation": int(prior["generation"]), "state": prior["writer_mode"], "manifestDigest": prior["manifest_digest"], "unchanged": True}
                raise ActivationConflict("idempotency_conflict")
            current_root = _root(conn, scope["scopeKey"])
            current_generation = int(current_root["generation"]) if current_root else 0
            if int(expected_generation) != current_generation:
                raise ActivationConflict("stale_generation")
            if not isinstance(manifest, dict):
                raise ActivationConflict("manifest_invalid")
            if (int(candidate["expected_generation"]) != current_generation
                    or manifest.get("expectedGeneration") != current_generation):
                raise ActivationConflict("stale_generation")
            approval = conn.execute(
                "SELECT * FROM site_activation_approvals WHERE approval_id = ? AND candidate_id = ? AND candidate_digest = ?",
                (approval_ref, candidate_id, digest),
            ).fetchone()
            if not approval or approval["decision"] != "approved":
                raise ActivationConflict("approval_invalid")
            if approval["actor"] == candidate["created_by"] and approval["actor"] == actor:
                raise ActivationForbidden("self_approval_forbidden")
            if approval["actor"] == candidate["created_by"]:
                raise ActivationForbidden("self_review_forbidden")
            approval_now = datetime.now(timezone.utc)
            if _parse_time(approval["expires_at"]) <= approval_now:
                raise ActivationConflict("approval_expired")
            active_approvals = conn.execute(
                "SELECT expires_at FROM site_activation_approvals WHERE candidate_id=? AND candidate_digest=? AND decision='approved'",
                (candidate_id, digest),
            ).fetchall()
            if sum(_parse_time(row["expires_at"]) > approval_now for row in active_approvals) != 1:
                raise ActivationConflict("approval_conflict")
            if candidate["status"] not in {"prepared", "approved"}:
                raise ActivationConflict("candidate_state_invalid")
            _validate_activation_manifest(conn, manifest, digest, scope)
            _validate_fresh_candidate(conn, candidate, manifest, scope)
            now = utcnow()
            generation = current_generation + 1
            _ensure_release_record(conn, manifest, scope, str(approval["actor"]), digest, now, generation)
            activation_id = "act_" + secrets.token_hex(12)
            conn.execute(
                """INSERT INTO site_activations (
                     activation_id, scope_key, site_id, tenant_id, organization_id, locale, generation, kind, prior_activation_id,
                     candidate_id, approval_ref, idempotency_key, reason, writer_mode, manifest_json, manifest_digest,
                     config_digest, schema_digest, source_snapshot, legacy_site_version, bundle_digest, activated_by, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, 'activate', ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    activation_id, scope["scopeKey"], scope["siteId"], scope["tenantId"], scope["organizationId"], scope["locale"],
                    generation, None, candidate_id, approval_ref, idempotency_key, ISOLATED_UNIFIED,
                    json.dumps(manifest, ensure_ascii=False, sort_keys=True), digest, candidate["config_digest"], candidate["schema_digest"],
                    candidate["source_snapshot"], candidate["legacy_site_version"], candidate["bundle_digest"], actor, now,
                ),
            )
            conn.execute(
                """INSERT INTO site_activation_roots (scope_key, site_id, tenant_id, organization_id, locale, writer_mode, generation, activation_id, manifest_digest, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(scope_key) DO UPDATE SET writer_mode = excluded.writer_mode, generation = excluded.generation,
                     activation_id = excluded.activation_id, manifest_digest = excluded.manifest_digest, updated_at = excluded.updated_at""",
                (scope["scopeKey"], scope["siteId"], scope["tenantId"], scope["organizationId"], scope["locale"], ISOLATED_UNIFIED, generation, activation_id, digest, now),
            )
            conn.execute("UPDATE site_activation_candidates SET status = 'activated' WHERE candidate_id = ?", (candidate_id,))
            conn.execute(
                "INSERT INTO audit_events (event_id, actor, tenant_id, resource, action, trace_id, occurred_at, detail) VALUES (?, ?, ?, ?, 'r3_activation_activate', ?, ?, ?)",
                (str(secrets.token_hex(12)), actor, scope["tenantId"], activation_id, str(secrets.token_hex(8)), now, json.dumps({"scope": scope["scopeKey"], "generation": generation, "manifestDigest": digest})),
            )
            conn.commit()
            return {"activationId": activation_id, "generation": generation, "state": ISOLATED_UNIFIED, "manifestDigest": digest, "candidateId": candidate_id, "approvalRef": approval_ref}
        except ActivationError:
            conn.rollback()
            raise
        except sqlite3.Error as exc:
            conn.rollback()
            raise ActivationConflict("activation_write_failed") from exc
    finally:
        conn.close()


def rollback_activation(
    target_db: str | Path,
    *,
    site_id: str,
    locale: str,
    prior_activation_id: str,
    expected_generation: int,
    reason: str,
    idempotency_key: str,
    actor: str,
    allowed_root: str | Path | None = None,
    isolation_marker: str | None = None,
    app_env: str = "production",
    expected_authority: tuple[str, str, str] | None = None,
) -> dict[str, Any]:
    root = _runtime_isolation(app_env, allowed_root, isolation_marker)
    path = _isolated_db_path(target_db, root)
    if not idempotency_key or len(idempotency_key) > 160:
        raise ActivationInvalid("idempotency_key_required")
    if not str(reason or "").strip():
        raise ActivationInvalid("reason_required")
    conn = _conn(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        scope = _site_scope(conn, site_id, locale)
        _assert_authority(scope, expected_authority)
        try:
            existing = _existing_idempotent(conn, scope["scopeKey"], idempotency_key)
            if existing:
                same_target = (
                    (existing["kind"] == "rollback_legacy" and prior_activation_id == LEGACY)
                    or (existing["kind"] == "rollback" and existing["prior_activation_id"] == prior_activation_id)
                )
                same_request = (
                    same_target
                    and existing["activated_by"] == actor
                    and int(existing["generation"]) == int(expected_generation) + 1
                    and existing["reason"] == reason
                )
                if same_request:
                    conn.rollback()
                    return {"activationId": existing["activation_id"], "generation": int(existing["generation"]), "state": existing["writer_mode"], "manifestDigest": existing["manifest_digest"], "unchanged": True}
                raise ActivationConflict("idempotency_conflict")
            current_root = _root(conn, scope["scopeKey"])
            if not current_root:
                raise ActivationConflict("activation_root_missing")
            if int(current_root["generation"]) != int(expected_generation):
                raise ActivationConflict("stale_generation")
            current_activation = conn.execute("SELECT * FROM site_activations WHERE activation_id = ?", (current_root["activation_id"],)).fetchone()
            if not current_activation:
                raise ActivationConflict("activation_missing")
            now = utcnow()
            generation = int(current_root["generation"]) + 1
            if prior_activation_id == LEGACY:
                # Reject direct legacy rollback if unified content changed after the pinned snapshot.
                # Prefer clock-independent content-state digest; older activations fall back to exact
                # datetime comparison (SQLite julianday loses sub-millisecond precision).
                try:
                    current_manifest = json.loads(current_activation["manifest_json"])
                except (TypeError, ValueError) as exc:
                    raise ActivationConflict("manifest_invalid") from exc
                pinned_state = current_manifest.get("contentStateDigest") if isinstance(current_manifest, dict) else None
                if isinstance(pinned_state, str) and pinned_state:
                    dirty = _content_state_digest(conn, scope) != pinned_state
                else:
                    dirty = _legacy_content_edits_after(conn, scope, current_activation["created_at"])
                if dirty:
                    raise ActivationConflict("unified_edits_present_manual_reconcile_required")
                activation_id = "act_" + secrets.token_hex(12)
                legacy_digest = _sha256({"mode": LEGACY, "scope": scope["scopeKey"], "priorActivationId": current_activation["activation_id"]})
                conn.execute(
                    """INSERT INTO site_activations (
                         activation_id, scope_key, site_id, tenant_id, organization_id, locale, generation, kind, prior_activation_id,
                         candidate_id, approval_ref, idempotency_key, reason, writer_mode, manifest_json, manifest_digest,
                         config_digest, schema_digest, source_snapshot, legacy_site_version, bundle_digest, activated_by, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, 'rollback_legacy', ?, ?, ?, ?, ?, ?, '{}', ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        activation_id, scope["scopeKey"], scope["siteId"], scope["tenantId"], scope["organizationId"], scope["locale"],
                        generation, current_activation["activation_id"], current_activation["candidate_id"], current_activation["approval_ref"], idempotency_key, reason, LEGACY, legacy_digest,
                        current_activation["config_digest"], current_activation["schema_digest"], current_activation["source_snapshot"], current_activation["legacy_site_version"], current_activation["bundle_digest"], actor, now,
                    ),
                )
                conn.execute(
                    """INSERT INTO site_activation_roots (scope_key, site_id, tenant_id, organization_id, locale, writer_mode, generation, activation_id, manifest_digest, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(scope_key) DO UPDATE SET writer_mode = excluded.writer_mode, generation = excluded.generation,
                         activation_id = excluded.activation_id, manifest_digest = excluded.manifest_digest, updated_at = excluded.updated_at""",
                    (scope["scopeKey"], scope["siteId"], scope["tenantId"], scope["organizationId"], scope["locale"], LEGACY, generation, activation_id, legacy_digest, now),
                )
                conn.execute(
                    "INSERT INTO audit_events (event_id, actor, tenant_id, resource, action, trace_id, occurred_at, detail) VALUES (?, ?, ?, ?, 'r3_activation_rollback_legacy', ?, ?, ?)",
                    (str(secrets.token_hex(12)), actor, scope["tenantId"], activation_id, str(secrets.token_hex(8)), now, json.dumps({"scope": scope["scopeKey"], "generation": generation, "reason": reason})),
                )
                conn.commit()
                return {"activationId": activation_id, "generation": generation, "state": LEGACY, "manifestDigest": legacy_digest}
            prior = conn.execute("SELECT * FROM site_activations WHERE activation_id = ? AND scope_key = ?", (prior_activation_id, scope["scopeKey"])).fetchone()
            if not prior or prior["writer_mode"] != ISOLATED_UNIFIED or prior["kind"] != "activate":
                raise ActivationConflict("prior_activation_invalid")
            try:
                manifest = json.loads(prior["manifest_json"])
            except (TypeError, ValueError) as exc:
                raise ActivationConflict("manifest_invalid") from exc
            _validate_activation_manifest(conn, manifest, prior["manifest_digest"], scope, require_releases=True)
            _ensure_release_record(conn, manifest, scope, actor, prior["manifest_digest"], now, generation)
            activation_id = "act_" + secrets.token_hex(12)
            conn.execute(
                """INSERT INTO site_activations (
                     activation_id, scope_key, site_id, tenant_id, organization_id, locale, generation, kind, prior_activation_id,
                     candidate_id, approval_ref, idempotency_key, reason, writer_mode, manifest_json, manifest_digest,
                     config_digest, schema_digest, source_snapshot, legacy_site_version, bundle_digest, activated_by, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, 'rollback', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    activation_id, scope["scopeKey"], scope["siteId"], scope["tenantId"], scope["organizationId"], scope["locale"],
                    generation, prior["activation_id"], prior["candidate_id"], prior["approval_ref"], idempotency_key, reason, ISOLATED_UNIFIED,
                    json.dumps(manifest, ensure_ascii=False, sort_keys=True), prior["manifest_digest"], prior["config_digest"], prior["schema_digest"],
                    prior["source_snapshot"], prior["legacy_site_version"], prior["bundle_digest"], actor, now,
                ),
            )
            conn.execute(
                """INSERT INTO site_activation_roots (scope_key, site_id, tenant_id, organization_id, locale, writer_mode, generation, activation_id, manifest_digest, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(scope_key) DO UPDATE SET writer_mode = excluded.writer_mode, generation = excluded.generation,
                     activation_id = excluded.activation_id, manifest_digest = excluded.manifest_digest, updated_at = excluded.updated_at""",
                (scope["scopeKey"], scope["siteId"], scope["tenantId"], scope["organizationId"], scope["locale"], ISOLATED_UNIFIED, generation, activation_id, prior["manifest_digest"], now),
            )
            conn.execute(
                "INSERT INTO audit_events (event_id, actor, tenant_id, resource, action, trace_id, occurred_at, detail) VALUES (?, ?, ?, ?, 'r3_activation_rollback', ?, ?, ?)",
                (str(secrets.token_hex(12)), actor, scope["tenantId"], activation_id, str(secrets.token_hex(8)), now, json.dumps({"scope": scope["scopeKey"], "generation": generation, "priorActivationId": prior["activation_id"], "reason": reason})),
            )
            conn.commit()
            return {"activationId": activation_id, "generation": generation, "state": ISOLATED_UNIFIED, "manifestDigest": prior["manifest_digest"], "priorActivationId": prior["activation_id"]}
        except ActivationError:
            conn.rollback()
            raise
        except sqlite3.Error as exc:
            conn.rollback()
            raise ActivationConflict("rollback_write_failed") from exc
    finally:
        conn.close()


def writer_mode_for_site(conn: sqlite3.Connection, site_id: str, locale: str | None = None) -> str:
    from .legacy_writer_guard import writer_mode_for_scope
    return writer_mode_for_scope(conn, site_id, locale)


def activation_status(
    conn: sqlite3.Connection, site_id: str, locale: str, *,
    expected_authority: tuple[str, str, str] | None = None,
) -> dict[str, Any]:
    scope = _site_scope(conn, site_id, locale)
    _assert_authority(scope, expected_authority)
    root = _root(conn, scope["scopeKey"])
    if not root:
        return {"scope": scope, "writerMode": LEGACY, "generation": 0, "activationId": None, "manifestDigest": None}
    return {
        "scope": scope,
        "writerMode": root["writer_mode"],
        "generation": int(root["generation"]),
        "activationId": root["activation_id"],
        "manifestDigest": root["manifest_digest"],
        "updatedAt": root["updated_at"],
    }


def read_public_snapshot(conn: sqlite3.Connection, site_id: str, locale: str, *, app_env: str = "production") -> dict[str, Any]:
    """Pin one snapshot for a public request. Invalid ISOLATED_UNIFIED root fails closed (503)."""
    try:
        scope = _site_scope(conn, site_id, locale)
    except ActivationError as exc:
        raise ActivationInvalid("scope_invalid", 404) from exc
    root = _root(conn, scope["scopeKey"])
    if not root:
        return {"writerMode": LEGACY, "generation": 0, "scope": scope}
    if root["writer_mode"] == LEGACY:
        return {"writerMode": LEGACY, "generation": int(root["generation"]), "scope": scope}
    if app_env not in ALLOWED_ENVS:
        raise ActivationInvalid("isolated_activation_not_allowed", 503)
    if root["writer_mode"] != ISOLATED_UNIFIED or not root["activation_id"]:
        raise ActivationInvalid("activation_root_invalid", 503)
    activation = conn.execute("SELECT * FROM site_activations WHERE activation_id = ?", (root["activation_id"],)).fetchone()
    if not activation or activation["scope_key"] != scope["scopeKey"] or activation["writer_mode"] != ISOLATED_UNIFIED:
        raise ActivationInvalid("activation_root_invalid", 503)
    try:
        manifest = json.loads(activation["manifest_json"])
    except (TypeError, ValueError) as exc:
        raise ActivationInvalid("activation_manifest_invalid", 503) from exc
    if not isinstance(manifest, dict) or _manifest_digest(manifest) != activation["manifest_digest"] or root["manifest_digest"] != activation["manifest_digest"]:
        raise ActivationInvalid("activation_manifest_invalid", 503)
    try:
        _validate_activation_manifest(conn, manifest, activation["manifest_digest"], scope, require_releases=True)
    except ActivationError as exc:
        raise ActivationInvalid("activation_manifest_invalid", 503) from exc
    return {
        "writerMode": ISOLATED_UNIFIED,
        "generation": int(root["generation"]),
        "activationId": activation["activation_id"],
        "manifestDigest": activation["manifest_digest"],
        "manifest": manifest,
        "scope": scope,
    }


def resolve_public_page(conn: sqlite3.Connection, snapshot: dict[str, Any], route: str) -> dict[str, Any] | None:
    if snapshot.get("writerMode") != ISOLATED_UNIFIED:
        return None
    manifest = snapshot["manifest"]
    if route in set(manifest.get("removedRoutes") or []):
        return None
    entry = next((item for item in manifest.get("activeRoutes") or [] if item.get("route") == route), None)
    if not entry:
        return None
    revision = conn.execute(
        "SELECT * FROM content_revisions WHERE entity_id = ? AND revision = ?", (entry["entityId"], entry["revision"])
    ).fetchone()
    if not revision or revision["source_digest"] != entry["revisionDigest"]:
        raise ActivationInvalid("activation_revision_invalid", 503)
    try:
        payload = json.loads(revision["typed_payload"] or "{}")
    except (TypeError, ValueError) as exc:
        raise ActivationInvalid("activation_payload_invalid", 503) from exc
    approved_media = _approved_media(conn, snapshot["scope"]["siteId"])
    try:
        cleaned = _validate_page_payload(payload, approved_media)
    except ActivationError as exc:
        raise ActivationInvalid("activation_payload_invalid", 503) from exc
    if payload_digest(cleaned) != entry["payloadDigest"]:
        raise ActivationInvalid("activation_payload_invalid", 503)
    release = conn.execute("SELECT * FROM content_site_releases WHERE release_id = ?", (entry["releaseId"],)).fetchone()
    if (
        not release
        or release["revoked"]
        or not release["visible"]
        or release["entity_id"] != entry["entityId"]
        or release["site_id"] != snapshot["scope"]["siteId"]
        or release["locale"] != snapshot["scope"]["locale"]
        or int(release["entity_revision"]) != int(entry["revision"])
    ):
        raise ActivationInvalid("activation_release_invalid", 503)
    return {
        "page": {"seo": cleaned["seo"], "blocks": cleaned["blocks"], "schemaVersion": "portal.cms/v2"},
        "siteConfig": manifest.get("siteConfig") or {},
        "entry": entry,
        "manifestDigest": snapshot["manifestDigest"],
        "generation": snapshot["generation"],
    }


def active_showcase_listing(conn: sqlite3.Connection, snapshot: dict[str, Any], entry: dict[str, Any]) -> sqlite3.Row | None:
    """Immutable activation selects candidates; live legacy listing is a withdrawal veto.
    No mutation of pinned historical release/manifest is needed to hide a work.
    """
    ledger = conn.execute(
        """SELECT * FROM shadow_import_items WHERE run_id = ? AND legacy_kind = 'showcase'
           AND stable_key = ? AND target_entity_id = ? AND target_revision = ?
           AND status = 'done' AND action = 'import' AND visibility = 'shadow'""",
        (snapshot["manifest"].get("shadowRunId"), entry["stableKey"], entry["entityId"], entry["revision"]),
    ).fetchone()
    if not ledger:
        return None
    try:
        provenance = json.loads(ledger["provenance_json"] or "{}")
        key = provenance["legacyKey"]
        trusted = provenance["trustedSource"]
        scope = snapshot["scope"]
        if not isinstance(key, list) or len(key) != 4 or key[0] != scope["siteId"]:
            return None
        row = conn.execute("SELECT * FROM showcase_listings WHERE listing_id = ? AND site_id = ?", (key[1], scope["siteId"])).fetchone()
        if (not row or row["state"] != "published" or row["tenant_id"] != scope["tenantId"]
                or row["organization_id"] != scope["organizationId"] or row["revision_id"] != key[2]
                or int(row["edit_version"]) != int(key[3])):
            return None
        if any(row[k] != trusted.get(k) for k in ("owner_product", "work_id", "revision_id", "digest", "grant_ref", "grant_version")):
            return None
        release = conn.execute("SELECT * FROM content_site_releases WHERE release_id = ?", (entry["releaseId"],)).fetchone()
        if (not release or release["revoked"] or not release["visible"]
                or release["entity_id"] != entry["entityId"] or int(release["entity_revision"]) != int(entry["revision"])
                or release["site_id"] != scope["siteId"] or release["locale"] != scope["locale"]):
            return None
        return row
    except (TypeError, ValueError, KeyError, IndexError):
        return None


def showcase_listing_allowlist(conn: sqlite3.Connection, site_id: str, locale: str, *, app_env: str) -> set[str] | None:
    """None means legacy authority; empty set means no unified showcase entries."""
    from .legacy_writer_guard import writer_mode_for_scope, LEGACY
    if writer_mode_for_scope(conn, site_id, locale) == LEGACY:
        return None
    snapshot = read_public_snapshot(conn, site_id, locale, app_env=app_env)
    if snapshot.get("writerMode") != ISOLATED_UNIFIED:
        raise ActivationInvalid("activation_root_invalid", 503)
    rows = (active_showcase_listing(conn, snapshot, entry) for entry in snapshot["manifest"].get("showcaseRefs", []))
    return {row["listing_id"] for row in rows if row is not None}


def verify_showcase_refs(conn: sqlite3.Connection, snapshot: dict[str, Any], showcase_source: Any) -> list[dict[str, Any]]:
    """Dynamic showcase authorization recheck for a pinned unified snapshot (never cached static rights)."""
    from .showcase_source import SourceDenied, SourceUnavailable, assert_showcase_grant

    if snapshot.get("writerMode") != ISOLATED_UNIFIED or showcase_source is None:
        return []
    manifest = snapshot["manifest"]
    items: list[dict[str, Any]] = []
    for entry in manifest.get("showcaseRefs") or []:
        if active_showcase_listing(conn, snapshot, entry) is None:
            continue
        ledger = conn.execute(
            """SELECT * FROM shadow_import_items WHERE run_id = ? AND legacy_kind = 'showcase' AND stable_key = ? AND target_entity_id = ? AND target_revision = ?""",
            (manifest.get("shadowRunId"), entry["stableKey"], entry["entityId"], entry["revision"]),
        ).fetchone()
        if not ledger:
            continue
        try:
            provenance = json.loads(ledger["provenance_json"] or "{}")
            trusted = provenance.get("trustedSource") or {}
            projection = showcase_source.resolve_publishable(
                owner_product=str(trusted.get("owner_product") or ""),
                work_id=str(trusted.get("work_id") or ""),
                revision_id=str(trusted.get("revision_id") or ""),
                purpose="public_showcase",
            )
            if (projection.tenant_ref != snapshot["scope"]["tenantId"]
                    or projection.owner_product != trusted.get("owner_product")
                    or projection.work_id != trusted.get("work_id")
                    or projection.revision_id != trusted.get("revision_id")):
                continue
            assert_showcase_grant(
                projection,
                purpose="public_showcase",
                digest=str(trusted.get("digest") or ""),
                grant_ref=str(trusted.get("grant_ref") or ""),
                grant_version=int(trusted.get("grant_version") or 0),
            )
        except (SourceDenied, SourceUnavailable, TypeError, ValueError):
            continue
        revision = conn.execute(
            "SELECT * FROM content_revisions WHERE entity_id = ? AND revision = ?", (entry["entityId"], entry["revision"])
        ).fetchone()
        if not revision or revision["source_digest"] != entry["revisionDigest"]:
            continue
        try:
            payload = json.loads(revision["typed_payload"] or "{}")
        except (TypeError, ValueError):
            continue
        if payload_digest(payload) != entry["payloadDigest"]:
            continue
        if active_showcase_listing(conn, snapshot, entry) is not None:
            items.append({"payload": payload, "entry": entry})
    return items
