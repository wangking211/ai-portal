"""Read-only parity comparator: legacy public projections vs isolated shadow store (006B-01-R2A SH07).

Only emits counts, digests, stable IDs/route hashes and error codes; never raw titles/PII.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .content_registry import adapter_page_payload, adapter_showcase_payload
from .content_types import payload_digest
from .shadow_migration import _canonical, _legacy_key_hash, _read_source, _ro_connect, _sha256, _stable_page_key, _stable_showcase_key, shadow_registration
from .showcase_source import SourceDenied, SourceUnavailable, assert_showcase_grant
from .showcase_store import ShowcaseStore


def _legacy_active_pages(data: dict[str, Any], site_id: str, locale: str) -> dict[str, Any]:
    site_revisions = {
        int(row["version"]): row
        for row in data["site_revisions"]
        if row.get("site_id") == site_id and row.get("locale") == locale
    }
    pointer = next(
        (row for row in data["published_pointers"] if row.get("site_id") == site_id and row.get("locale") == locale),
        None,
    )
    pointer_version = int(pointer["version"]) if pointer else None
    active_version = pointer_version if pointer_version in site_revisions and site_revisions[pointer_version].get("state") == "published" else None
    pages: dict[str, dict[str, Any]] = {}
    all_routes: set[str] = set()
    for row in data["page_revisions"]:
        if row.get("site_id") != site_id or row.get("locale") != locale:
            continue
        route = str(row.get("route") or "")
        all_routes.add(route)
        if active_version is None or int(row.get("revision") or 0) != active_version:
            continue
        site_rev = site_revisions.get(active_version) or {}
        source_schema = str(row.get("schema_version") or site_rev.get("schema_version") or "portal.cms/v1")
        try:
            seo = json.loads(row.get("seo") or "{}")
            blocks = json.loads(row.get("blocks") or "[]")
            payload = adapter_page_payload(seo=seo, blocks=blocks, schema_version=source_schema)
        except (TypeError, ValueError):
            pages[route] = {"errorCode": "invalid_schema"}
            continue
        pages[route] = {
            "payload": payload,
            "payloadDigest": payload_digest(payload),
            "sourceSchema": source_schema,
        }
    return {
        "activeVersion": active_version,
        "pages": pages,
        "activeRoutes": sorted(pages),
        "removedRoutes": sorted(all_routes - set(pages)),
    }


def _shadow_bundle(target_conn: sqlite3.Connection, site_id: str, locale: str, run_id: str | None) -> dict[str, Any] | None:
    if run_id:
        row = target_conn.execute(
            "SELECT manifest_json FROM shadow_site_bundles WHERE site_id = ? AND locale = ? AND run_id = ? ORDER BY created_at DESC LIMIT 1",
            (site_id, locale, run_id),
        ).fetchone()
    else:
        row = target_conn.execute(
            """
            SELECT b.manifest_json FROM shadow_site_bundles b
            JOIN shadow_import_runs r ON r.run_id = b.run_id
            WHERE b.site_id = ? AND b.locale = ? AND r.status = 'completed'
            ORDER BY r.updated_at DESC LIMIT 1
            """,
            (site_id, locale),
        ).fetchone()
    if not row:
        return None
    try:
        value = json.loads(row["manifest_json"])
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _shadow_payload(target_conn: sqlite3.Connection, entity_id: str, revision: int) -> dict[str, Any] | None:
    row = target_conn.execute(
        "SELECT typed_payload FROM content_revisions WHERE entity_id = ? AND revision = ?",
        (entity_id, revision),
    ).fetchone()
    if not row:
        return None
    try:
        value = json.loads(row["typed_payload"] or "{}")
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def compare_shadow_pages(
    source_db: str | Path,
    target_db: str | Path,
    *,
    site_id: str,
    locale: str,
    run_id: str | None = None,
) -> dict[str, Any]:
    source = _read_source(Path(source_db))
    data = source["tables"]
    with shadow_registration():
        legacy = _legacy_active_pages(data, site_id, locale)
    target_conn = _ro_connect(Path(target_db))
    try:
        bundle = _shadow_bundle(target_conn, site_id, locale, run_id)
        if not bundle:
            return {"status": "BLOCKED", "error": "bundle_missing", "siteId": site_id, "locale": locale}
        diffs: list[dict[str, Any]] = []
        route_manifest = bundle.get("routes") or {}
        shadow_active = sorted((bundle.get("activeRoutes") or []))
        shadow_removed = sorted((bundle.get("removedRoutes") or []))
        if shadow_active != legacy["activeRoutes"]:
            diffs.append({"code": "active_routes_mismatch", "legacyCount": len(legacy["activeRoutes"]), "shadowCount": len(shadow_active)})
        if shadow_removed != legacy["removedRoutes"]:
            diffs.append({"code": "removed_routes_mismatch", "legacyCount": len(legacy["removedRoutes"]), "shadowCount": len(shadow_removed)})
        matched = 0
        semantic_parts: list[str] = []
        for route in legacy["activeRoutes"]:
            legacy_page = legacy["pages"][route]
            route_key = _sha256(route)[:16]
            if "errorCode" in legacy_page:
                diffs.append({"code": "legacy_invalid_schema", "routeHash": route_key})
                continue
            mapped = route_manifest.get(route)
            if not mapped or not mapped.get("targetEntityId") or not mapped.get("targetRevision"):
                diffs.append({"code": "route_not_mapped", "routeHash": route_key})
                continue
            payload = _shadow_payload(target_conn, str(mapped["targetEntityId"]), int(mapped["targetRevision"]))
            if payload is None:
                diffs.append({"code": "shadow_revision_missing", "routeHash": route_key})
                continue
            if payload != legacy_page["payload"]:
                diffs.append({"code": "payload_mismatch", "routeHash": route_key})
                continue
            matched += 1
            semantic_parts.append(_canonical({"route": route, "payloadDigest": legacy_page["payloadDigest"]}))
        # Root/nested route presence and hidden-public guard.
        root_present = "/" in legacy["activeRoutes"] and "/" in shadow_active
        nested_count = sum(1 for route in legacy["activeRoutes"] if route != "/")
        shadow_entity_ids = [entry.get("targetEntityId") for entry in route_manifest.values() if entry.get("targetEntityId")]
        public_pointers = 0
        for entity_id in shadow_entity_ids:
            public_pointers += target_conn.execute(
                "SELECT COUNT(*) AS n FROM content_release_pointers WHERE entity_id = ? AND current_release_id IS NOT NULL",
                (entity_id,),
            ).fetchone()["n"]
        if public_pointers:
            diffs.append({"code": "shadow_public_pointer_present", "count": public_pointers})
        return {
            "status": "PASS_FIXTURE" if not diffs else "FAIL",
            "siteId": site_id,
            "locale": locale,
            "counts": {
                "legacyActiveRoutes": len(legacy["activeRoutes"]),
                "shadowActiveRoutes": len(shadow_active),
                "legacyRemovedRoutes": len(legacy["removedRoutes"]),
                "shadowRemovedRoutes": len(shadow_removed),
                "matchedRoutes": matched,
                "nestedRoutes": nested_count,
                "rootPresent": root_present,
                "mismatches": len(diffs),
            },
            "digests": {
                "sourceSnapshot": source["snapshot"],
                "bundleDigest": bundle.get("bundleDigest"),
                "semanticDigest": _sha256(sorted(semantic_parts)),
            },
            "publicShadowPointers": public_pointers,
            "diffs": diffs,
        }
    finally:
        target_conn.close()


def compare_shadow_showcase(
    source_db: str | Path,
    target_db: str | Path,
    *,
    site_id: str,
    showcase_source: Any = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    source = _read_source(Path(source_db))
    data = source["tables"]
    store = ShowcaseStore(None)  # type: ignore[arg-type]
    expected_public: dict[str, dict[str, Any]] = {}
    with shadow_registration():
        for row in data["showcase_listings"]:
            if row.get("site_id") != site_id:
                continue
            stable = _stable_showcase_key(site_id, str(row.get("listing_id") or ""))
            if row.get("state") != "published" or showcase_source is None:
                continue
            try:
                projection = showcase_source.resolve_publishable(
                    owner_product=str(row.get("owner_product") or ""),
                    work_id=str(row.get("work_id") or ""),
                    revision_id=str(row.get("revision_id") or ""),
                    purpose="public_showcase",
                )
                assert_showcase_grant(
                    projection,
                    purpose="public_showcase",
                    digest=str(row.get("digest") or ""),
                    grant_ref=str(row.get("grant_ref") or ""),
                    grant_version=int(row.get("grant_version") or 0),
                )
                if (
                    projection.owner_product != str(row.get("owner_product") or "")
                    or projection.work_id != str(row.get("work_id") or "")
                    or projection.revision_id != str(row.get("revision_id") or "")
                    or projection.tenant_ref != str(row.get("tenant_id") or "")
                ):
                    continue
                payload = adapter_showcase_payload(store.public_dict(row))
            except (SourceDenied, SourceUnavailable, TypeError, ValueError):
                continue
            expected_public[stable] = {"payloadDigest": payload_digest(payload), "payload": payload}
    target_conn = _ro_connect(Path(target_db))
    try:
        if run_id:
            rows = target_conn.execute(
                "SELECT i.* FROM shadow_import_items i JOIN shadow_import_runs r ON r.run_id = i.run_id WHERE i.legacy_kind = 'showcase' AND i.run_id = ? ORDER BY i.stable_key, i.legacy_version",
                (run_id,),
            ).fetchall()
        else:
            rows = target_conn.execute(
                """
                SELECT i.* FROM shadow_import_items i
                JOIN shadow_import_runs r ON r.run_id = i.run_id
                WHERE i.legacy_kind = 'showcase' AND r.site_id = ? AND r.status = 'completed'
                ORDER BY i.stable_key, i.legacy_version
                """,
                (site_id,),
            ).fetchall()
        latest_by_stable: dict[str, sqlite3.Row] = {}
        for row in rows:
            latest_by_stable[row["stable_key"]] = row
        diffs: list[dict[str, Any]] = []
        shadow_public_stable: set[str] = set()
        tombstones = blocked = quarantined = 0
        for stable, row in sorted(latest_by_stable.items()):
            if row["status"] == "blocked":
                blocked += 1
                continue
            if row["status"] == "quarantined":
                quarantined += 1
                continue
            if row["action"] == "tombstone":
                tombstones += 1
                # Hidden tombstone must not have public pointers/releases.
                pointer_count = target_conn.execute(
                    "SELECT COUNT(*) AS n FROM content_release_pointers WHERE entity_id = ? AND current_release_id IS NOT NULL",
                    (row["target_entity_id"],),
                ).fetchone()["n"]
                if pointer_count:
                    diffs.append({"code": "tombstone_public", "stableKey": stable})
                continue
            if row["action"] == "import" and row["visibility"] == "shadow":
                shadow_public_stable.add(stable)
                expected = expected_public.get(stable)
                if not expected:
                    diffs.append({"code": "unauthorized_shadow_work", "stableKey": stable})
                    continue
                payload = _shadow_payload(target_conn, str(row["target_entity_id"]), int(row["target_revision"] or 0))
                if payload != expected["payload"]:
                    diffs.append({"code": "showcase_payload_mismatch", "stableKey": stable})
        missing_public = sorted(set(expected_public) - shadow_public_stable)
        for stable in missing_public:
            diffs.append({"code": "authorized_work_missing_shadow", "stableKey": stable})
        return {
            "status": "PASS_FIXTURE" if not diffs else "FAIL",
            "siteId": site_id,
            "counts": {
                "legacyAuthorizedPublic": len(expected_public),
                "shadowPublic": len(shadow_public_stable),
                "tombstones": tombstones,
                "blocked": blocked,
                "quarantined": quarantined,
                "mismatches": len(diffs),
            },
            "digests": {
                "sourceSnapshot": source["snapshot"],
                "legacyAuthorizedDigest": _sha256(sorted((stable, data["payloadDigest"]) for stable, data in expected_public.items())),
            },
            "diffs": diffs,
        }
    finally:
        target_conn.close()
