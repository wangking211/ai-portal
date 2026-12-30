"""Isolated shadow migration for legacy CMS pages and showcase public projections (006B-01-R2A).

Design constraints:
- Source DB is opened read-only (`mode=ro`, `query_only=ON`, single read transaction).
- Plan/apply/reconcile output only counts, digests, legacy IDs and error codes (no titles/PII).
- Apply writes only to an explicitly marked isolated target copy (local filesystem path, marker
  SHADOW_ISOLATED_COPY, optional allowed root); never accepts URLs/DSNs and never touches a live DB.
- Legacy CMS/showcase remain the sole write authority. Imported shadow revisions are drafts only:
  no binding, no release pointer, no release row, no public route.
- Deterministic identities/revisions and durable checkpoint/ledger make replay idempotent and
  crash resume safe; source drift or target conflicts abort without overwriting.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .content_ids import internal_entity_id, owner_scope
from .content_registry import (
    PAGE_KIND,
    PAGE_SCHEMA_VERSION,
    SHOWCASE_KIND,
    SHOWCASE_SCHEMA_VERSION,
    adapter_page_payload,
    adapter_showcase_payload,
    register_fixture_shadow_content,
    shadow_enabled,
)
from .content_schema import iter_block_references, normalize_route
from .content_store import ContentStore
from .content_types import payload_digest
from .paths import resource_dir
from .portal_store import utcnow
from .showcase_source import SourceDenied, SourceUnavailable, assert_showcase_grant
from .showcase_store import ShowcaseStore

PLAN_STATUS = "SHADOW_PLAN_V1"
ISOLATION_MARKER = "SHADOW_ISOLATED_COPY"
SHADOW_ACTOR = "shadow-import"
SOURCE_TABLES = ("sites", "site_revisions", "published_pointers", "page_revisions", "showcase_listings", "media_assets")
CONTENT_TABLES = (
    "content_entities",
    "content_revisions",
    "content_site_bindings",
    "content_site_releases",
    "content_release_pointers",
    "shadow_import_runs",
    "shadow_import_items",
    "shadow_site_bundles",
)
TYPED_ROUTE_PREFIXES = ("/courses", "/programs", "/products", "/projects", "/faculty", "/faq", "/articles", "/contact")


class ShadowConflict(RuntimeError):
    pass


_SHADOW_REGISTRATION_LOCK = threading.RLock()
_SHADOW_REGISTRATION_DEPTH = 0
_SHADOW_REGISTRATION_RESTORE = False


def _begin_shadow_registration() -> None:
    """Reference-counted global registration for shadow adapters.

    Activation/public-read validation uses explicit ``allow_shadow`` and never touches this state.
    Reference counting keeps concurrent/nested shadow imports from unregistering kinds while
    another import is still running.
    """
    global _SHADOW_REGISTRATION_DEPTH, _SHADOW_REGISTRATION_RESTORE
    with _SHADOW_REGISTRATION_LOCK:
        if _SHADOW_REGISTRATION_DEPTH == 0:
            _SHADOW_REGISTRATION_RESTORE = shadow_enabled()
            if not _SHADOW_REGISTRATION_RESTORE:
                register_fixture_shadow_content(True)
        _SHADOW_REGISTRATION_DEPTH += 1


def _end_shadow_registration() -> None:
    global _SHADOW_REGISTRATION_DEPTH
    with _SHADOW_REGISTRATION_LOCK:
        if _SHADOW_REGISTRATION_DEPTH <= 0:
            raise RuntimeError("shadow registration release without acquire")
        _SHADOW_REGISTRATION_DEPTH -= 1
        if _SHADOW_REGISTRATION_DEPTH == 0:
            register_fixture_shadow_content(_SHADOW_REGISTRATION_RESTORE)


@contextmanager
def shadow_registration() -> Iterator[None]:
    """Temporarily register shadow page/showcase kinds for validation adapters; restore state after."""
    _begin_shadow_registration()
    try:
        yield
    finally:
        _end_shadow_registration()


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _sha256(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _digest_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _ro_connect(path: Path) -> sqlite3.Connection:
    uri = "file:" + path.resolve().as_posix() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    conn.execute("BEGIN")
    return conn


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone())


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def _table_rows(conn: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    if not _table_exists(conn, table):
        return []
    rows = conn.execute(f"SELECT * FROM {table}").fetchall()
    return [{key: row[key] for key in row.keys()} for row in rows]


def _snapshot_digest(conn: sqlite3.Connection, tables: tuple[str, ...]) -> str:
    parts: list[str] = []
    for table in sorted(tables):
        if not _table_exists(conn, table):
            parts.append(_canonical({"table": table, "exists": False}))
            continue
        columns = _columns(conn, table)
        rows = [
            _canonical({column: row[column] for column in columns})
            for row in conn.execute(f"SELECT {', '.join(columns)} FROM {table}").fetchall()
        ]
        parts.append(_canonical({"table": table, "exists": True, "columns": columns, "rows": sorted(rows)}))
    return _digest_text("\n".join(parts))


def _read_target_baseline(path: Path) -> str:
    if not path.exists():
        return "sha256:" + "0" * 64
    conn = _ro_connect(path)
    try:
        return _snapshot_digest(conn, CONTENT_TABLES)
    finally:
        conn.close()


def _schema_digest() -> str:
    schema_dir = resource_dir("schemas")
    payload = {
        "page": json.loads((schema_dir / "page-v1.schema.json").read_text(encoding="utf-8")),
        "showcase": json.loads((schema_dir / "showcase-v1.schema.json").read_text(encoding="utf-8")),
    }
    return _sha256(payload)


def _read_source(path: Path) -> dict[str, Any]:
    conn = _ro_connect(path)
    try:
        snapshot = _snapshot_digest(conn, SOURCE_TABLES)
        data = {table: _table_rows(conn, table) for table in SOURCE_TABLES}
        return {"snapshot": snapshot, "tables": data}
    finally:
        conn.close()


def _legacy_key_hash(legacy_key: list[Any]) -> str:
    return _sha256(legacy_key)


def _showcase_reason(exc: Exception) -> str:
    message = str(exc).lower()
    if "age gate" in message or "minor" in message:
        return "minor_unapproved"
    if "consent" in message:
        return "consent_incomplete"
    if "grant inactive" in message:
        return "grant_inactive"
    if "stale grant" in message or "grant version" in message:
        return "grant_stale"
    if "purpose" in message:
        return "purpose_mismatch"
    if "review kind" in message:
        return "review_kind_denied"
    return "source_denied"


def _stable_page_key(site_id: str, locale: str, route: str) -> str:
    return "page-" + hashlib.sha256(f"{site_id}|{locale}|{route}".encode("utf-8")).hexdigest()[:16]


def _stable_showcase_key(site_id: str, listing_id: str) -> str:
    return "showcase-" + hashlib.sha256(f"{site_id}|{listing_id}".encode("utf-8")).hexdigest()[:16]


def _site_ref(data: dict[str, Any], site_id: str) -> dict[str, Any] | None:
    return next((row for row in data["sites"] if row.get("site_id") == site_id), None)


def _page_route_conflicts(route: str, seen_routes: set[str]) -> str | None:
    if route in TYPED_ROUTE_PREFIXES:
        return "route_collision"
    for prefix in TYPED_ROUTE_PREFIXES:
        if route.startswith(prefix + "/"):
            return "route_collision"
    if route in seen_routes:
        return "route_collision"
    return None


def _build_page_entries(
    data: dict[str, Any],
    *,
    site_id: str,
    locale: str,
    site: dict[str, Any],
    owner: str,
    showcase_routes_present: set[str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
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
    active_revision = site_revisions.get(active_version) if active_version is not None else None
    if active_revision:
        config_digest = _sha256(
            {
                "configuration": json.loads(active_revision.get("configuration") or "{}"),
                "schemaVersion": active_revision.get("schema_version"),
                "version": active_version,
                "siteTheme": site.get("theme"),
                "siteStatus": site.get("status"),
            }
        )
    else:
        config_digest = _sha256({"siteId": site_id, "locale": locale, "activeVersion": None})

    approved_assets = {
        row["asset_id"]
        for row in data["media_assets"]
        if row.get("site_id") == site_id and row.get("approval_state") == "approved" and row.get("license")
    }
    active_routes: set[str] = set()
    all_routes: set[str] = set()
    entries: list[dict[str, Any]] = []
    seen_active_routes: set[str] = set()
    page_rows = sorted(
        (
            row
            for row in data["page_revisions"]
            if row.get("site_id") == site_id and row.get("locale") == locale
        ),
        key=lambda row: (int(row.get("revision") or 0), str(row.get("route") or "")),
    )
    for row in page_rows:
        version = int(row.get("revision") or 0)
        raw_route = str(row.get("route") or "")
        site_rev = site_revisions.get(version)
        legacy_key = [site_id, locale, raw_route, version]
        legacy_hash = _legacy_key_hash(legacy_key)
        all_routes.add(raw_route)
        entry: dict[str, Any] = {
            "legacyKey": legacy_key,
            "legacyKeyHash": legacy_hash,
            "legacyKind": "page",
            "stableKey": _stable_page_key(site_id, locale, raw_route),
            "targetEntityId": internal_entity_id(owner, PAGE_KIND, locale, _stable_page_key(site_id, locale, raw_route)),
            "legacyVersion": str(version),
            "legacyOrder": [version, raw_route],
            "route": raw_route,
            "schemaVersion": PAGE_SCHEMA_VERSION,
            "sourceSchema": None,
            "sourceDigest": _sha256({"page": row, "siteRevision": site_rev}),
            "visibility": "hidden",
            "action": "quarantine",
            "errorCode": None,
            "targetRevision": None,
            "payloadDigest": None,
        }
        try:
            route = normalize_route(raw_route)
        except ValueError:
            entry["errorCode"] = "invalid_route"
            entries.append(entry)
            continue
        entry["route"] = route
        if version == active_version:
            active_routes.add(route)
        if not site_rev:
            entry["errorCode"] = "orphan_page_revision"
            entries.append(entry)
            continue
        source_schema = str(row.get("schema_version") or site_rev.get("schema_version") or "portal.cms/v1")
        if version == active_version:
            conflict = _page_route_conflicts(route, seen_active_routes | showcase_routes_present)
            if conflict:
                entry["errorCode"] = conflict
                entries.append(entry)
                continue
        try:
            blocks = json.loads(row.get("blocks") or "[]")
            seo = json.loads(row.get("seo") or "{}")
            payload = adapter_page_payload(seo=seo, blocks=blocks, schema_version=source_schema)
        except (TypeError, ValueError):
            entry["errorCode"] = "invalid_schema"
            entries.append(entry)
            continue
        asset_ids = {value for kind, value, _ in iter_block_references(payload["blocks"]) if kind == "assetId"}
        if asset_ids - approved_assets:
            entry["errorCode"] = "media_not_approved"
            entries.append(entry)
            continue
        entry["sourceSchema"] = source_schema
        entry["payloadDigest"] = payload_digest(payload)
        entry["originalState"] = site_rev.get("state")
        entry["originalReviewer"] = site_rev.get("reviewer")
        entry["originalPublishedAt"] = site_rev.get("published_at")
        entry["configDigest"] = config_digest
        if version == active_version:
            seen_active_routes.add(route)
            entry["visibility"] = "shadow"
            entry["action"] = "import"
        else:
            entry["visibility"] = "hidden"
            entry["action"] = "tombstone"
        entries.append(entry)

    removed_routes = sorted(all_routes - active_routes)
    bundle: dict[str, Any] = {
        "schemaVersion": 1,
        "siteId": site_id,
        "locale": locale,
        "legacySiteVersion": active_version,
        "configDigest": config_digest,
        "activeRoutes": sorted(active_routes),
        "removedRoutes": removed_routes,
        "routes": {},
        "removed": [],
        "atomic": True,
        "activationBlockedUntilR3": True,
    }
    return entries, bundle


def _build_showcase_entries(
    data: dict[str, Any],
    *,
    site_id: str,
    locale: str,
    owner: str,
    tenant_id: str,
    showcase_source: Any,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    store = ShowcaseStore(None)  # type: ignore[arg-type]
    rows = sorted(
        (row for row in data["showcase_listings"] if row.get("site_id") == site_id),
        key=lambda row: (str(row.get("listing_id") or ""), int(row.get("edit_version") or 0), str(row.get("revision_id") or "")),
    )
    for row in rows:
        listing_id = str(row.get("listing_id") or "")
        revision_id = str(row.get("revision_id") or "")
        edit_version = int(row.get("edit_version") or 0)
        legacy_key = [site_id, listing_id, revision_id, edit_version]
        legacy_hash = _legacy_key_hash(legacy_key)
        stable_key = _stable_showcase_key(site_id, listing_id)
        entry: dict[str, Any] = {
            "legacyKey": legacy_key,
            "legacyKeyHash": legacy_hash,
            "legacyKind": "showcase",
            "stableKey": stable_key,
            "targetEntityId": internal_entity_id(owner, SHOWCASE_KIND, locale, stable_key),
            "legacyVersion": f"{edit_version}:{revision_id}",
            "legacyOrder": [edit_version, revision_id],
            "route": f"/works/{row.get('slug') or ''}",
            "schemaVersion": SHOWCASE_SCHEMA_VERSION,
            "sourceSchema": "innovation.showcase-public/v1",
            "sourceDigest": _sha256({"listing": row}),
            "visibility": "hidden",
            "action": "quarantine",
            "errorCode": None,
            "targetRevision": None,
            "payloadDigest": None,
            "originalState": row.get("state"),
            "originalPublishedAt": row.get("published_at"),
        }
        try:
            public = store.public_dict(row)
            payload = adapter_showcase_payload(public)
        except (TypeError, ValueError):
            entry["errorCode"] = "invalid_schema"
            entries.append(entry)
            continue
        entry["payloadDigest"] = payload_digest(payload)
        state = str(row.get("state") or "")
        if state != "published":
            entry["visibility"] = "hidden"
            entry["action"] = "tombstone"
            entry["errorCode"] = f"state_{state or 'unknown'}"
            entries.append(entry)
            continue
        if showcase_source is None:
            entry["visibility"] = "hidden"
            entry["action"] = "blocked"
            entry["errorCode"] = "source_unavailable"
            entries.append(entry)
            continue
        try:
            projection = showcase_source.resolve_publishable(
                owner_product=str(row.get("owner_product") or ""),
                work_id=str(row.get("work_id") or ""),
                revision_id=revision_id,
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
                or projection.revision_id != revision_id
                or projection.tenant_ref != tenant_id
            ):
                raise SourceDenied("tenant or source identity mismatch")
        except SourceUnavailable:
            entry["visibility"] = "hidden"
            entry["action"] = "blocked"
            entry["errorCode"] = "source_unavailable"
        except SourceDenied as exc:
            entry["visibility"] = "hidden"
            entry["action"] = "tombstone"
            entry["errorCode"] = _showcase_reason(exc)
        else:
            entry["visibility"] = "shadow"
            entry["action"] = "import"
        entries.append(entry)
    return entries


def _derive_plan(
    source_db: Path,
    target_db: Path,
    *,
    site_id: str,
    locale: str,
    showcase_source: Any = None,
) -> dict[str, Any]:
    with shadow_registration():
        return _derive_plan_inner(source_db, target_db, site_id=site_id, locale=locale, showcase_source=showcase_source)


def _derive_plan_inner(
    source_db: Path,
    target_db: Path,
    *,
    site_id: str,
    locale: str,
    showcase_source: Any = None,
) -> dict[str, Any]:
    source = _read_source(source_db)
    data = source["tables"]
    target_baseline = _read_target_baseline(target_db)
    site = _site_ref(data, site_id)
    entries: list[dict[str, Any]] = []
    payloads: dict[str, dict[str, Any]] = {}
    provenance: dict[str, dict[str, Any]] = {}
    errors = {"site_missing": 0}
    bundle: dict[str, Any] = {
        "schemaVersion": 1,
        "siteId": site_id,
        "locale": locale,
        "legacySiteVersion": None,
        "configDigest": _sha256({"siteId": site_id, "locale": locale, "activeVersion": None}),
        "activeRoutes": [],
        "removedRoutes": [],
        "routes": {},
        "removed": [],
        "atomic": True,
        "activationBlockedUntilR3": True,
    }
    if not site:
        errors = {"site_missing": 1}
    else:
        errors = {}
        owner = owner_scope(str(site.get("tenant_id") or ""), str(site.get("organization_id") or ""))
        # Showcase route collisions with page routes: collect works route slugs.
        showcase_routes = {
            f"/works/{row.get('slug')}"
            for row in data["showcase_listings"]
            if row.get("site_id") == site_id and row.get("slug")
        }
        page_entries, bundle = _build_page_entries(
            data,
            site_id=site_id,
            locale=locale,
            site=site,
            owner=owner,
            showcase_routes_present=showcase_routes,
        )
        showcase_entries = _build_showcase_entries(
            data,
            site_id=site_id,
            locale=locale,
            owner=owner,
            tenant_id=str(site.get("tenant_id") or ""),
            showcase_source=showcase_source,
        )
        entries = page_entries + showcase_entries

    # Deterministic order and revision simulation per stableKey.
    entries.sort(key=lambda item: (item["legacyKind"], item["stableKey"], item["legacyOrder"], item["route"]))
    current_digest: dict[str, str | None] = {}
    current_revision: dict[str, int] = {}
    for entry in entries:
        if entry["action"] in {"quarantine", "blocked"}:
            entry["targetRevision"] = None
            continue
        stable = entry["stableKey"]
        digest = entry.get("payloadDigest")
        if stable not in current_revision:
            current_revision[stable] = 0
            current_digest[stable] = None
        if digest and digest != current_digest[stable]:
            current_revision[stable] += 1
            current_digest[stable] = digest
        entry["targetRevision"] = current_revision[stable] or None

    # Attach payloads/provenance privately (never written to plan output).
    by_hash = {entry["legacyKeyHash"]: entry for entry in entries}
    if site:
        site_rev_by_version = {
            int(row["version"]): row
            for row in data["site_revisions"]
            if row.get("site_id") == site_id and row.get("locale") == locale
        }
        pointer = next(
            (row for row in data["published_pointers"] if row.get("site_id") == site_id and row.get("locale") == locale),
            None,
        )
        active_version = int(pointer["version"]) if pointer else None
        page_rows = {
            (str(row.get("route") or ""), int(row.get("revision") or 0)): row
            for row in data["page_revisions"]
            if row.get("site_id") == site_id and row.get("locale") == locale
        }
        listing_rows = {str(row.get("listing_id") or ""): row for row in data["showcase_listings"] if row.get("site_id") == site_id}
        showcase_store = ShowcaseStore(None)  # type: ignore[arg-type]
        for entry in entries:
            legacy_hash = entry["legacyKeyHash"]
            if entry["action"] not in {"import", "tombstone"}:
                continue
            try:
                if entry["legacyKind"] == "page":
                    raw_route, version = entry["legacyKey"][2], int(entry["legacyKey"][3])
                    row = page_rows[(raw_route, version)]
                    site_rev = site_rev_by_version.get(version)
                    source_schema = str(row.get("schema_version") or (site_rev or {}).get("schema_version") or "portal.cms/v1")
                    payload = adapter_page_payload(
                        seo=json.loads(row.get("seo") or "{}"),
                        blocks=json.loads(row.get("blocks") or "[]"),
                        schema_version=source_schema,
                    )
                    provenance[legacy_hash] = {
                        "legacyKind": "page",
                        "legacyKey": entry["legacyKey"],
                        "legacyVersion": version,
                        "route": entry["route"],
                        "sourceDigest": entry["sourceDigest"],
                        "sourceSchema": source_schema,
                        "originalState": (site_rev or {}).get("state"),
                        "originalReviewer": (site_rev or {}).get("reviewer"),
                        "originalPublishedAt": (site_rev or {}).get("published_at"),
                        "configDigest": bundle.get("configDigest"),
                        "visibility": entry["visibility"],
                    }
                else:
                    listing_id = entry["legacyKey"][1]
                    row = listing_rows[listing_id]
                    public = showcase_store.public_dict(row)
                    payload = adapter_showcase_payload(public)
                    provenance[legacy_hash] = {
                        "legacyKind": "showcase",
                        "legacyKey": entry["legacyKey"],
                        "legacyVersion": entry["legacyVersion"],
                        "route": entry["route"],
                        "sourceDigest": entry["sourceDigest"],
                        "originalState": row.get("state"),
                        "originalPublishedAt": row.get("published_at"),
                        "visibility": entry["visibility"],
                        "trustedSource": {
                            "owner_product": row.get("owner_product"),
                            "work_id": row.get("work_id"),
                            "revision_id": row.get("revision_id"),
                            "digest": row.get("digest"),
                            "grant_ref": row.get("grant_ref"),
                            "grant_version": row.get("grant_version"),
                        },
                    }
                payloads[legacy_hash] = payload
            except (TypeError, ValueError, KeyError):
                # Defensive: plan entry marked import/tombstone must be derivable.
                entry["action"] = "quarantine"
                entry["errorCode"] = "invalid_schema"
                entry["targetRevision"] = None

    # Bundle mapping for active page routes (complete route set).
    if site:
        active_version = bundle.get("legacySiteVersion")
        active_entries = {
            entry["route"]: entry
            for entry in entries
            if entry["legacyKind"] == "page" and active_version is not None and int(entry["legacyKey"][3]) == int(active_version)
        }
        routes_manifest: dict[str, Any] = {}
        for route in bundle["activeRoutes"]:
            entry = active_entries.get(route)
            if not entry:
                routes_manifest[route] = {"kind": "page", "status": "quarantined", "errorCode": "missing_active_entry"}
                continue
            routes_manifest[route] = {
                "kind": "page",
                "status": "quarantined" if entry["action"] == "quarantine" else "mapped",
                "errorCode": entry["errorCode"],
                "stableKey": entry["stableKey"],
                "targetEntityId": entry["targetEntityId"],
                "legacyVersion": entry["legacyKey"][3],
                "targetRevision": entry["targetRevision"],
                "sourceDigest": entry["sourceDigest"],
                "sourceSchema": entry["sourceSchema"],
                "visibility": entry["visibility"],
                "releaseId": None,
            }
        bundle["routes"] = routes_manifest
        bundle["removed"] = [
            {
                "route": route,
                "entries": [
                    {
                        "legacyVersion": entry["legacyKey"][3],
                        "stableKey": entry["stableKey"],
                        "targetEntityId": entry["targetEntityId"],
                        "targetRevision": entry["targetRevision"],
                        "sourceDigest": entry["sourceDigest"],
                        "action": entry["action"],
                        "errorCode": entry["errorCode"],
                    }
                    for entry in entries
                    if entry["legacyKind"] == "page" and entry["route"] == route and int(entry["legacyKey"][3]) != int(active_version or -1)
                ],
            }
            for route in bundle["removedRoutes"]
        ]
    bundle_body = {key: bundle[key] for key in bundle if key != "bundleDigest"}
    bundle["bundleDigest"] = _sha256(bundle_body)

    error_codes: dict[str, int] = {}
    for entry in entries:
        if entry.get("errorCode"):
            error_codes[entry["errorCode"]] = error_codes.get(entry["errorCode"], 0) + 1
    if not site:
        error_codes["site_missing"] = 1
    counts = {
        "pages": len({entry["stableKey"] for entry in entries if entry["legacyKind"] == "page"}),
        "pageVersions": sum(1 for entry in entries if entry["legacyKind"] == "page"),
        "showcases": sum(1 for entry in entries if entry["legacyKind"] == "showcase"),
        "shadow": sum(1 for entry in entries if entry["visibility"] == "shadow"),
        "hidden": sum(1 for entry in entries if entry["visibility"] == "hidden"),
        "imported": sum(1 for entry in entries if entry["action"] == "import"),
        "tombstones": sum(1 for entry in entries if entry["action"] == "tombstone"),
        "blocked": sum(1 for entry in entries if entry["action"] == "blocked"),
        "quarantined": sum(1 for entry in entries if entry["action"] == "quarantine"),
        "revisions": sum(1 for entry in entries if entry.get("targetRevision")),
        "removedRoutes": len(bundle["removedRoutes"]),
    }
    public_entries = []
    for entry in entries:
        item = {
            "legacyKey": entry["legacyKey"],
            "legacyKeyHash": entry["legacyKeyHash"],
            "legacyKind": entry["legacyKind"],
            "stableKey": entry["stableKey"],
            "targetEntityId": entry["targetEntityId"],
            "legacyVersion": entry["legacyVersion"],
            "route": entry["route"],
            "schemaVersion": entry["schemaVersion"],
            "sourceSchema": entry["sourceSchema"],
            "sourceDigest": entry["sourceDigest"],
            "payloadDigest": entry["payloadDigest"],
            "visibility": entry["visibility"],
            "action": entry["action"],
            "errorCode": entry["errorCode"],
            "targetRevision": entry["targetRevision"],
            "originalState": entry.get("originalState"),
            "originalPublishedAt": entry.get("originalPublishedAt"),
        }
        public_entries.append(item)
    plan_body: dict[str, Any] = {
        "status": PLAN_STATUS,
        "sourceSnapshot": source["snapshot"],
        "targetBaseline": target_baseline,
        "schemaDigest": _schema_digest(),
        "siteId": site_id,
        "locale": locale,
        "counts": counts,
        "errorCodes": dict(sorted(error_codes.items())),
        "bundle": bundle,
        "entries": public_entries,
    }
    plan = {**plan_body, "planHash": _sha256(plan_body)}
    return {"plan": plan, "payloads": payloads, "provenance": provenance, "bundle": bundle, "site": site, "sourceSnapshot": source["snapshot"]}


def public_plan_summary(plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": plan.get("status"),
        "planHash": plan.get("planHash"),
        "sourceSnapshot": plan.get("sourceSnapshot"),
        "targetBaseline": plan.get("targetBaseline"),
        "schemaDigest": plan.get("schemaDigest"),
        "siteId": plan.get("siteId"),
        "locale": plan.get("locale"),
        "counts": plan.get("counts"),
        "errorCodes": plan.get("errorCodes"),
        "bundleDigest": (plan.get("bundle") or {}).get("bundleDigest"),
    }


def plan_shadow_import(
    source_db: str | Path,
    target_db: str | Path,
    *,
    site_id: str,
    locale: str,
    showcase_source: Any = None,
) -> dict[str, Any]:
    derived = _derive_plan(Path(source_db), Path(target_db), site_id=site_id, locale=locale, showcase_source=showcase_source)
    plan = derived["plan"]
    return {**plan, "publicSummary": public_plan_summary(plan)}


def _validate_local_path(value: str | Path, *, role: str) -> Path:
    raw = str(value)
    lowered = raw.lower()
    if "://" in raw or any(token in lowered for token in ("host=", "dbname=", "postgres", "mysql", "dsn=")):
        raise ValueError(f"{role} must be a local SQLite file path, not a URL/DSN")
    path = Path(raw).resolve()
    name = path.name.lower()
    if role == "target" and ("production" in name or name in {"portal.sqlite", "portal.db"} or "live.db" in name):
        raise ValueError("target path looks like a live/production database")
    return path


def _validate_isolation(source_db: Path, target_db: Path, target_role_root: Path | None) -> None:
    if source_db == target_db:
        raise ValueError("source and target must be different files")
    if target_role_root is not None:
        try:
            target_db.relative_to(target_role_root.resolve())
        except ValueError as exc:
            raise ValueError("target database is outside allowed isolation root") from exc


def apply_shadow_plan(
    source_db: str | Path,
    target_db: str | Path,
    plan: dict[str, Any],
    *,
    expected_hash: str,
    isolation_marker: str,
    allowed_root: str | Path | None = None,
    batch_size: int = 50,
    showcase_source: Any = None,
) -> dict[str, Any]:
    if isolation_marker != ISOLATION_MARKER:
        raise ValueError("explicit isolation marker required")
    if not isinstance(plan, dict) or plan.get("status") != PLAN_STATUS:
        raise ValueError("invalid shadow plan")
    if expected_hash != plan.get("planHash"):
        raise ValueError("plan hash mismatch")
    if batch_size < 1 or batch_size > 500:
        raise ValueError("batch size out of range")
    source_path = _validate_local_path(source_db, role="source")
    target_path = _validate_local_path(target_db, role="target")
    root = Path(allowed_root) if allowed_root is not None else None
    _validate_isolation(source_path, target_path, root)
    if not source_path.exists():
        raise ValueError("source database not found")
    if not target_path.exists():
        raise ValueError("isolated target copy must exist")

    # Derive first (including any fixture showcase source recheck) outside the SQLite writer lock.
    derived = _derive_plan(
        source_path,
        target_path,
        site_id=str(plan["siteId"]),
        locale=str(plan["locale"]),
        showcase_source=showcase_source,
    )
    fresh = derived["plan"]
    if fresh["sourceSnapshot"] != plan.get("sourceSnapshot"):
        return {"status": "aborted", "error": "source_drift", "wrote": False, "planHash": plan.get("planHash")}
    if fresh["schemaDigest"] != plan.get("schemaDigest"):
        return {"status": "aborted", "error": "schema_drift", "wrote": False, "planHash": plan.get("planHash")}
    fresh_by_hash = {entry["legacyKeyHash"]: entry for entry in fresh["entries"]}
    planned_by_hash = {entry["legacyKeyHash"]: entry for entry in plan.get("entries") or []}
    if set(fresh_by_hash) != set(planned_by_hash):
        return {"status": "aborted", "error": "source_drift", "wrote": False, "planHash": plan.get("planHash")}
    for legacy_hash, planned in planned_by_hash.items():
        current = fresh_by_hash[legacy_hash]
        for key in ("sourceDigest", "payloadDigest", "visibility", "action", "errorCode", "stableKey", "targetEntityId", "schemaVersion", "route", "legacyVersion"):
            if current.get(key) != planned.get(key):
                error = "grant_drift" if current["legacyKind"] == "showcase" and key in {"visibility", "action", "errorCode"} else "source_drift"
                return {"status": "aborted", "error": error, "wrote": False, "planHash": plan.get("planHash")}
    if (fresh.get("bundle") or {}).get("bundleDigest") != (plan.get("bundle") or {}).get("bundleDigest"):
        return {"status": "aborted", "error": "source_drift", "wrote": False, "planHash": plan.get("planHash")}

    from .db import apply_migrations, connect

    site = derived["site"]
    if not site:
        return {"status": "aborted", "error": "site_missing", "wrote": False, "planHash": plan.get("planHash")}
    tenant_id = str(site.get("tenant_id") or "")
    organization_id = str(site.get("organization_id") or "")
    run_id = "shr_" + hashlib.sha256(str(plan["planHash"]).encode("utf-8")).hexdigest()[:16]
    conn = connect(target_path)
    try:
        apply_migrations(conn, kind="portal")
        run = conn.execute("SELECT * FROM shadow_import_runs WHERE run_id = ?", (run_id,)).fetchone()
        if run:
            if (
                run["plan_hash"] != plan["planHash"]
                or run["source_snapshot"] != plan["sourceSnapshot"]
                or run["schema_digest"] != plan["schemaDigest"]
            ):
                return {"status": "aborted", "error": "run_conflict", "wrote": False, "runId": run_id}
            if run["status"] == "completed":
                return {
                    "status": "already_applied",
                    "wrote": False,
                    "runId": run_id,
                    "planHash": plan["planHash"],
                    "checkpoint": int(run["checkpoint_index"]),
                    "counts": json.loads(run["counts_json"] or "{}"),
                }
            start_index = int(run["checkpoint_index"] or 0)
            resumed = True
        else:
            baseline = _read_target_baseline(target_path)
            if baseline != plan.get("targetBaseline"):
                return {"status": "aborted", "error": "target_drift", "wrote": False, "runId": run_id}
            start_index = 0
            resumed = False
        store = ContentStore(conn)
        entries = list(plan["entries"])
        payloads = derived["payloads"]
        provenance = derived["provenance"]
        now = utcnow()
        _begin_shadow_registration()
        try:
            with store._locked():
                if not run:
                    conn.execute(
                        """
                        INSERT INTO shadow_import_runs (
                          run_id, plan_hash, source_snapshot, target_baseline, schema_digest, site_id, locale,
                          status, checkpoint_index, total_items, counts_json, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'running', 0, ?, '{}', ?, ?)
                        """,
                        (
                            run_id,
                            plan["planHash"],
                            plan["sourceSnapshot"],
                            plan["targetBaseline"],
                            plan["schemaDigest"],
                            plan["siteId"],
                            plan["locale"],
                            len(entries),
                            now,
                            now,
                        ),
                    )
            for batch_start in range(start_index, len(entries), batch_size):
                batch = entries[batch_start : batch_start + batch_size]
                batch_end = batch_start + len(batch)
                with store._locked():
                    for entry in batch:
                        legacy_hash = entry["legacyKeyHash"]
                        existing_item = conn.execute(
                            "SELECT status FROM shadow_import_items WHERE run_id = ? AND legacy_key_hash = ?",
                            (run_id, legacy_hash),
                        ).fetchone()
                        if existing_item and existing_item["status"] != "pending":
                            continue
                        action = entry["action"]
                        if action in {"quarantine", "blocked"}:
                            conn.execute(
                                """
                                INSERT OR REPLACE INTO shadow_import_items (
                                  run_id, legacy_key_hash, legacy_kind, stable_key, target_entity_id, legacy_version,
                                  source_digest, target_revision, action, status, error_code, visibility, route,
                                  provenance_json, updated_at
                                ) VALUES (?, ?, ?, ?, NULL, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    run_id,
                                    legacy_hash,
                                    entry["legacyKind"],
                                    entry["stableKey"],
                                    entry["legacyVersion"],
                                    entry["sourceDigest"],
                                    action,
                                    "quarantined" if action == "quarantine" else "blocked",
                                    entry.get("errorCode"),
                                    entry["visibility"],
                                    entry["route"],
                                    _canonical({"errorCode": entry.get("errorCode"), "legacyKind": entry["legacyKind"]}),
                                    utcnow(),
                                ),
                            )
                            continue
                        payload = payloads.get(legacy_hash)
                        if payload is None:
                            raise ShadowConflict("payload missing")
                        source_owner = "legacy-cms" if entry["legacyKind"] == "page" else "legacy-showcase"
                        result = store.upsert_draft(
                            entity_id="",
                            entity_type=entry["legacyKind"],
                            tenant_id=tenant_id,
                            organization_id=organization_id,
                            locale=str(plan["locale"]),
                            stable_slug=entry["stableKey"],
                            payload=payload,
                            actor=SHADOW_ACTOR,
                            source_owner=source_owner,
                            source_id=legacy_hash,
                            source_revision=entry["legacyVersion"],
                            import_hash=None,
                            availability="planned",
                        )
                        if result["entityId"] != entry["targetEntityId"] or int(result["revision"]) != int(entry["targetRevision"] or 0):
                            raise ShadowConflict("target_conflict")
                        entity_row = conn.execute("SELECT state FROM content_entities WHERE entity_id = ?", (result["entityId"],)).fetchone()
                        if not entity_row or entity_row["state"] != "draft":
                            raise ShadowConflict("shadow entity must remain draft")
                        rev_row = conn.execute(
                            "SELECT field_provenance FROM content_revisions WHERE entity_id = ? AND revision = ?",
                            (result["entityId"], result["revision"]),
                        ).fetchone()
                        provenance_payload = provenance.get(legacy_hash) or {}
                        try:
                            current_prov = json.loads(rev_row["field_provenance"] or "{}") if rev_row else {}
                        except (TypeError, ValueError):
                            current_prov = {}
                        current_prov["shadow"] = provenance_payload
                        conn.execute(
                            "UPDATE content_revisions SET field_provenance = ? WHERE entity_id = ? AND revision = ?",
                            (json.dumps(current_prov, ensure_ascii=False), result["entityId"], result["revision"]),
                        )
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO shadow_import_items (
                              run_id, legacy_key_hash, legacy_kind, stable_key, target_entity_id, legacy_version,
                              source_digest, target_revision, action, status, error_code, visibility, route,
                              provenance_json, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'done', ?, ?, ?, ?, ?)
                            """,
                            (
                                run_id,
                                legacy_hash,
                                entry["legacyKind"],
                                entry["stableKey"],
                                result["entityId"],
                                entry["legacyVersion"],
                                entry["sourceDigest"],
                                int(result["revision"]),
                                action,
                                entry.get("errorCode"),
                                entry["visibility"],
                                entry["route"],
                                _canonical(provenance_payload),
                                utcnow(),
                            ),
                        )
                    done_counts = _counts_from_entries(entries[:batch_end])
                    conn.execute(
                        """
                        UPDATE shadow_import_runs
                        SET checkpoint_index = ?, status = 'running', counts_json = ?, updated_at = ?
                        WHERE run_id = ?
                        """,
                        (batch_end, json.dumps(done_counts, ensure_ascii=False, sort_keys=True), utcnow(), run_id),
                    )
            final_counts = _counts_from_entries(entries)
            bundle = dict(derived["bundle"])
            with store._locked():
                conn.execute(
                    """
                    INSERT OR REPLACE INTO shadow_site_bundles (
                      site_id, locale, legacy_version, config_digest, bundle_digest, manifest_json, run_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(bundle["siteId"]),
                        str(bundle["locale"]),
                        str(bundle["legacySiteVersion"]),
                        str(bundle["configDigest"]),
                        str(bundle["bundleDigest"]),
                        json.dumps(bundle, ensure_ascii=False, sort_keys=True),
                        run_id,
                        utcnow(),
                    ),
                )
                conn.execute(
                    """
                    UPDATE shadow_import_runs
                    SET status = 'completed', checkpoint_index = ?, total_items = ?, counts_json = ?, updated_at = ?
                    WHERE run_id = ?
                    """,
                    (len(entries), len(entries), json.dumps(final_counts, ensure_ascii=False, sort_keys=True), utcnow(), run_id),
                )
            public_counts = _public_counts(conn)
            return {
                "status": "resumed" if resumed else "applied",
                "wrote": True,
                "runId": run_id,
                "planHash": plan["planHash"],
                "sourceSnapshot": plan["sourceSnapshot"],
                "bundleDigest": bundle["bundleDigest"],
                "checkpoint": len(entries),
                "counts": final_counts,
                "ledger": public_counts,
            }
        except ShadowConflict as exc:
            return {
                "status": "aborted",
                "error": str(exc),
                "wrote": False,
                "runId": run_id,
                "checkpoint": _run_checkpoint(conn, run_id),
            }
        except sqlite3.Error:
            return {
                "status": "failed",
                "error": "write_failed",
                "wrote": False,
                "runId": run_id,
                "checkpoint": _run_checkpoint(conn, run_id),
            }
        finally:
            _end_shadow_registration()
    finally:
        conn.close()


def _run_checkpoint(conn: sqlite3.Connection, run_id: str) -> int:
    row = conn.execute("SELECT checkpoint_index FROM shadow_import_runs WHERE run_id = ?", (run_id,)).fetchone()
    return int(row["checkpoint_index"]) if row else 0


def _counts_from_entries(entries: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "total": len(entries),
        "done": sum(1 for entry in entries if entry["action"] in {"import", "tombstone"}),
        "imported": sum(1 for entry in entries if entry["action"] == "import"),
        "tombstones": sum(1 for entry in entries if entry["action"] == "tombstone"),
        "blocked": sum(1 for entry in entries if entry["action"] == "blocked"),
        "quarantined": sum(1 for entry in entries if entry["action"] == "quarantine"),
        "shadow": sum(1 for entry in entries if entry["visibility"] == "shadow"),
        "hidden": sum(1 for entry in entries if entry["visibility"] == "hidden"),
    }


def _public_counts(conn: sqlite3.Connection) -> dict[str, Any]:
    items = conn.execute("SELECT COUNT(*) AS n FROM shadow_import_items").fetchone()["n"]
    pointers = conn.execute(
        "SELECT COUNT(*) AS n FROM content_release_pointers p JOIN content_entities e ON e.entity_id = p.entity_id WHERE e.entity_type IN ('page','showcase')"
    ).fetchone()["n"]
    releases = conn.execute(
        "SELECT COUNT(*) AS n FROM content_site_releases r JOIN content_entities e ON e.entity_id = r.entity_id WHERE e.entity_type IN ('page','showcase')"
    ).fetchone()["n"]
    bindings = conn.execute(
        "SELECT COUNT(*) AS n FROM content_site_bindings b JOIN content_entities e ON e.entity_id = b.entity_id WHERE e.entity_type IN ('page','showcase')"
    ).fetchone()["n"]
    return {"items": items, "shadowPointers": pointers, "shadowReleases": releases, "shadowBindings": bindings}


def reconcile_shadow_import(
    target_db: str | Path,
    run_id: str,
    *,
    source_db: str | Path | None = None,
) -> dict[str, Any]:
    target_path = _validate_local_path(target_db, role="target")
    if not target_path.exists():
        return {"status": "error", "error": "target_missing", "runId": run_id}
    conn = _ro_connect(target_path)
    try:
        run = conn.execute("SELECT * FROM shadow_import_runs WHERE run_id = ?", (run_id,)).fetchone()
        if not run:
            return {"status": "error", "error": "run_not_found", "runId": run_id}
        items = conn.execute("SELECT * FROM shadow_import_items WHERE run_id = ? ORDER BY legacy_kind, stable_key, legacy_version", (run_id,)).fetchall()
        bundles = conn.execute("SELECT * FROM shadow_site_bundles WHERE run_id = ? ORDER BY site_id, locale", (run_id,)).fetchall()
        by_status: dict[str, int] = {}
        by_action: dict[str, int] = {}
        by_kind: dict[str, int] = {}
        errors: dict[str, int] = {}
        for item in items:
            by_status[item["status"]] = by_status.get(item["status"], 0) + 1
            by_action[item["action"]] = by_action.get(item["action"], 0) + 1
            by_kind[item["legacy_kind"]] = by_kind.get(item["legacy_kind"], 0) + 1
            if item["error_code"]:
                errors[item["error_code"]] = errors.get(item["error_code"], 0) + 1
        item_rows = [
            {
                "legacyKeyHash": row["legacy_key_hash"],
                "legacyKind": row["legacy_kind"],
                "stableKey": row["stable_key"],
                "targetEntityId": row["target_entity_id"],
                "legacyVersion": row["legacy_version"],
                "sourceDigest": row["source_digest"],
                "targetRevision": row["target_revision"],
                "action": row["action"],
                "status": row["status"],
                "errorCode": row["error_code"],
                "visibility": row["visibility"],
                "route": row["route"],
            }
            for row in items
        ]
        entity_count = conn.execute(
            "SELECT COUNT(*) AS n FROM content_entities WHERE entity_type IN ('page','showcase')"
        ).fetchone()["n"]
        revision_count = conn.execute(
            "SELECT COUNT(*) AS n FROM content_revisions r JOIN content_entities e ON e.entity_id = r.entity_id WHERE e.entity_type IN ('page','showcase')"
        ).fetchone()["n"]
        public_ledger = _public_counts(conn)
        source_unchanged = None
        if source_db is not None:
            source_path = _validate_local_path(source_db, role="source")
            source_data = _read_source(source_path)
            source_unchanged = source_data["snapshot"] == run["source_snapshot"]
        bundle_rows = [
            {"siteId": row["site_id"], "locale": row["locale"], "legacyVersion": row["legacy_version"], "configDigest": row["config_digest"], "bundleDigest": row["bundle_digest"]}
            for row in bundles
        ]
        return {
            "status": "completed" if run["status"] == "completed" else run["status"],
            "runId": run_id,
            "planHash": run["plan_hash"],
            "sourceSnapshot": run["source_snapshot"],
            "sourceUnchanged": source_unchanged,
            "schemaDigest": run["schema_digest"],
            "checkpoint": int(run["checkpoint_index"] or 0),
            "totalItems": int(run["total_items"] or 0),
            "counts": {"byStatus": by_status, "byAction": by_action, "byKind": by_kind, "errorCodes": errors},
            "itemsDigest": _sha256(item_rows),
            "bundleDigest": _sha256(bundle_rows),
            "bundles": bundle_rows,
            "content": {"entities": entity_count, "revisions": revision_count},
            "publicPointers": public_ledger["shadowPointers"],
            "publicReleases": public_ledger["shadowReleases"],
            "publicBindings": public_ledger["shadowBindings"],
            "noPublicShadow": public_ledger["shadowPointers"] == 0 and public_ledger["shadowReleases"] == 0 and public_ledger["shadowBindings"] == 0,
        }
    finally:
        conn.close()
