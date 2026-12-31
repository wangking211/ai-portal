"""Persistence for typed content entities, revisions, draft bindings, and immutable releases."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any

from .content_authz import (
    CourseOfferSource,
    FacultyGrantSource,
    HttpFacultySource,
    HttpOfferSource,
    SourceDenied,
    SourceUnavailable,
    UnavailableFacultySource,
    UnavailableOfferSource,
    assert_faculty_grant,
    parse_expiry,
    public_payload,
    utc_now,
)
from .content_ids import internal_entity_id, owner_scope, public_alias
from .content_manifest import (
    INVALID,
    LEGACY_NULL,
    MISSING,
    VALID,
    manifest_digest,
    validate_manifest_structure,
    validate_manifest_targets,
    validate_release_manifest,
)
from .content_relations import (
    rebuild_relations as rebuild_relation_index,
    related_entities as query_related_entities,
    relation_impact as query_relation_impact,
    sync_relations,
)
from .content_registry import (
    article_live_queries,
    article_references,
    effective_schema_version,
    is_supported_schema_version,
    schema_version_for,
    validate_payload as registry_validate_payload,
    walk_reference_graph,
)
from .content_types import ENTITY_STATES, payload_digest, validate_override, validate_typed_payload
from .portal_store import utcnow


class ContentConflict(RuntimeError):
    pass


class ContentBusy(RuntimeError):
    """The SQLite writer lock was not acquired within busy_timeout; nothing was written."""


class SourceLocked(ValueError):
    pass


SOURCE_LOCKED = {
    "course": ("sourceCourseId", "sourceRevision", "modules", "hours"),
    "program": ("sourceProgramId", "sourceRevision", "courseRefs"),
    "product": ("registryRef", "sourceRegistryId", "capabilityClaimsState"),
    "faculty_profile": (
        "providerRef", "subjectRef", "grantVersion", "consentGrant", "aiTeacherRef", "courseRevision", "knowledgeRevision",
        "publicDisplayName", "verifiedCredentialClaims", "portraitRef", "expiry", "scope", "verificationRef", "kind", "aiLabeled",
    ),
}


def locked_source_fields(payload: dict[str, Any], entity_type: str) -> set[str]:
    """Once an entity is mapped to an authoritative source, its source facts are read-only in the studio."""
    if entity_type == "faculty_profile":
        return set(SOURCE_LOCKED[entity_type]) if payload.get("subjectRef") else set()
    if entity_type == "product":
        return set(SOURCE_LOCKED[entity_type])
    source_key = {"course": "sourceCourseId", "program": "sourceProgramId"}.get(entity_type)
    if source_key and payload.get(source_key):
        return set(SOURCE_LOCKED[entity_type])
    return set()


def verified_claims_unchanged(entity_type: str, typed: dict[str, Any], current: dict[str, Any]) -> bool:
    """Studio edits may carry verified product claims forward unchanged; they can never mint or alter one."""
    if entity_type != "product":
        return False

    def verified(payload: dict[str, Any]) -> list[tuple[str, Any]]:
        return [
            (str(item.get("text") or ""), item.get("proofRef"))
            for item in payload.get("features") or []
            if isinstance(item, dict) and item.get("claimState") == "verified"
        ]

    claimed = verified(typed)
    if not claimed:
        return False
    existing = verified(current)
    return all(claimed.count(item) <= existing.count(item) for item in claimed)


def _is_busy(exc: sqlite3.OperationalError) -> bool:
    text = str(exc).lower()
    return "database is locked" in text or "database is busy" in text


RESERVED_SLUGS = {
    "admin",
    "api",
    "auth",
    "workspace",
    "preview",
    "static",
    "works",
    "contact",
}
TEMPLATE_SCOPE = "platform:template"
OPEN_CONFLICT_SQL = """
NOT EXISTS (
  SELECT 1 FROM content_scope_conflicts c
  WHERE c.entity_id = p.entity_id AND c.state != 'resolved' AND (c.site_id IS NULL OR c.site_id = p.site_id)
)
"""
OWNER_MATCH_SQL = """
(e.owner_scope = 'platform:template'
 OR (e.tenant_id = s.tenant_id AND (COALESCE(s.organization_id, '') = '' OR e.organization_id = s.organization_id)))
"""


class ContentStore:
    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        faculty_source: FacultyGrantSource | None = None,
        offer_source: CourseOfferSource | None = None,
    ):
        self.conn = conn
        self._local = threading.local()
        self.faculty_source = faculty_source or UnavailableFacultySource()
        self.offer_source = offer_source or UnavailableOfferSource()
        self.migration_report = migrate_content_scope(conn)
        self.ensure_relations()

    def projection_version(self, site_id: str, locale: str) -> str:
        """Stable version for published projections: changes on publish/rollback/unpublish/withdraw."""
        try:
            rows = self.conn.execute(
                "SELECT entity_id, generation, current_release_id, updated_at FROM content_release_pointers "
                "WHERE site_id = ? AND locale = ? ORDER BY entity_id",
                (site_id, locale),
            ).fetchall()
        except sqlite3.OperationalError:
            return "legacy"
        encoded = "|".join(
            f"{row['entity_id']}:{row['generation']}:{row['current_release_id'] or ''}:{row['updated_at']}" for row in rows
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:20]

    def ensure_relations(self) -> None:
        """Backfill the derived relation index once for upgraded databases."""
        try:
            total = self.conn.execute("SELECT COUNT(*) AS n FROM content_relations").fetchone()["n"]
            entities = self.conn.execute("SELECT COUNT(*) AS n FROM content_entities").fetchone()["n"]
        except sqlite3.OperationalError:
            return
        if total == 0 and entities > 0:
            with self._locked():
                rebuild_relation_index(self.conn)

    def rebuild_relations(self) -> int:
        with self._locked():
            return rebuild_relation_index(self.conn)

    def related_entities(self, entity_id: str, *, allowed_owner_scopes: set[str] | None = None) -> list[dict[str, Any]]:
        resolved = self.get_entity(entity_id)
        target = resolved["entity_id"] if resolved else entity_id
        entity = self.get_entity(target)
        if not entity:
            return []
        revision = self.get_revision(entity["entity_id"], int(entity["current_revision"]))
        try:
            payload = json.loads(revision["typed_payload"]) if revision else {}
        except (TypeError, ValueError):
            payload = {}
        return query_related_entities(
            self.conn, entity["entity_id"], entity["entity_type"], payload, allowed_owner_scopes=allowed_owner_scopes
        )

    def relation_impact(self, entity_id: str, *, allowed_owner_scopes: set[str] | None = None) -> dict[str, Any]:
        resolved = self.get_entity(entity_id)
        target = resolved["entity_id"] if resolved else entity_id
        entity = self.get_entity(target)
        if not entity:
            return {"entityId": entity_id, "unresolvedOutgoing": [], "incoming": [], "outgoing": []}
        revision = self.get_revision(entity["entity_id"], int(entity["current_revision"]))
        try:
            payload = json.loads(revision["typed_payload"]) if revision else {}
        except (TypeError, ValueError):
            payload = {}
        return query_relation_impact(
            self.conn, entity["entity_id"], entity["entity_type"], payload, allowed_owner_scopes=allowed_owner_scopes
        )

    @contextmanager
    def _locked(self):
        """The single owner of a write unit: BEGIN IMMEDIATE before any read, commit or roll back as a whole.

        Nested use joins the outer unit. The depth is thread-local, matching the per-thread connection.
        """
        depth = getattr(self._local, "depth", 0)
        if depth:
            self._local.depth = depth + 1
            try:
                yield
            finally:
                self._local.depth = depth
            return
        if self.conn.in_transaction:
            # Only a statement that failed after an implicit BEGIN leaves this behind; never commit it.
            logging.getLogger("ai_portal.content").warning("rolling back an unowned open transaction before a content write")
            self.conn.rollback()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if _is_busy(exc):
                raise ContentBusy("content store busy; retry later") from exc
            raise
        self._local.depth = 1
        try:
            yield
        except BaseException:
            self.conn.rollback()
            raise
        else:
            self.conn.commit()
        finally:
            self._local.depth = 0

    @contextmanager
    def transaction(self):
        with self._locked():
            yield self

    @contextmanager
    def _write(self):
        with self._locked():
            yield self.conn

    def get_entity(self, entity_id: str) -> sqlite3.Row | None:
        row = self.conn.execute("SELECT * FROM content_entities WHERE entity_id = ?", (entity_id,)).fetchone()
        if row:
            return row
        aliases = list(self.conn.execute("SELECT entity_id FROM content_entity_aliases WHERE alias_id = ?", (entity_id,)))
        unique = {item["entity_id"] for item in aliases}
        if len(unique) != 1:
            return None
        return self.conn.execute("SELECT * FROM content_entities WHERE entity_id = ?", (next(iter(unique)),)).fetchone()

    def resolve_for_site(self, site_id: str, entity_id: str) -> sqlite3.Row | None:
        site = self.conn.execute("SELECT tenant_id, organization_id FROM sites WHERE site_id = ?", (site_id,)).fetchone()
        if site:
            owner = owner_scope(site["tenant_id"], site["organization_id"] or "org")
            found = self.resolve_entity(entity_id, owner=owner)
            if found:
                return found
        return self.resolve_entity(entity_id, owner="platform:template")

    def resolve_entity(self, entity_id: str, *, owner: str | None = None) -> sqlite3.Row | None:
        row = self.conn.execute("SELECT * FROM content_entities WHERE entity_id = ?", (entity_id,)).fetchone()
        if row:
            if owner and row["owner_scope"] != owner:
                return None
            return row
        sql = "SELECT entity_id FROM content_entity_aliases WHERE alias_id = ?"
        params: list[Any] = [entity_id]
        if owner:
            sql += " AND owner_scope = ?"
            params.append(owner)
        aliases = list(self.conn.execute(sql, params))
        unique = {item["entity_id"] for item in aliases}
        if len(unique) != 1:
            return None
        return self.conn.execute("SELECT * FROM content_entities WHERE entity_id = ?", (next(iter(unique)),)).fetchone()

    def get_revision(self, entity_id: str, revision: int) -> sqlite3.Row | None:
        entity = self.get_entity(entity_id)
        resolved = entity["entity_id"] if entity else entity_id
        return self.conn.execute(
            "SELECT * FROM content_revisions WHERE entity_id = ? AND revision = ?",
            (resolved, revision),
        ).fetchone()

    def list_entities(
        self,
        *,
        entity_type: str | None = None,
        tenant_id: str | None = None,
        organization_id: str | None = None,
        owner: str | None = None,
        state: str | None = None,
        query: str | None = None,
        include_archived: bool = False,
    ) -> list[sqlite3.Row]:
        sql = "SELECT * FROM content_entities WHERE 1=1"
        params: list[Any] = []
        if not include_archived:
            sql += " AND archived = 0"
        if entity_type:
            sql += " AND entity_type = ?"
            params.append(entity_type)
        if tenant_id:
            sql += " AND tenant_id = ?"
            params.append(tenant_id)
        if organization_id:
            sql += " AND organization_id = ?"
            params.append(organization_id)
        if owner:
            sql += " AND owner_scope = ?"
            params.append(owner)
        if state:
            sql += " AND state = ?"
            params.append(state)
        sql += " ORDER BY entity_type, stable_slug"
        rows = list(self.conn.execute(sql, params))
        if not query:
            return rows
        needle = query.lower()
        matched = []
        for row in rows:
            revision = self.get_revision(row["entity_id"], int(row["current_revision"]))
            haystack = f"{row['entity_id']} {row['public_alias']} {row['stable_slug']} {revision['typed_payload'] if revision else ''}".lower()
            if needle in haystack:
                matched.append(row)
        return matched

    def _catalog_sql(
        self,
        *,
        viewer: dict[str, Any] | None,
        owners: list[str] | None,
        site: dict[str, Any] | None,
        entity_type: str | None,
        state: str | None,
        locale: str | None,
        query: str | None,
        include_archived: bool,
        after: tuple[str, str, str] | None,
    ) -> tuple[str, list[Any]]:
        sql = (
            "SELECT e.*, r.typed_payload AS current_payload FROM content_entities e "
            "LEFT JOIN content_revisions r ON r.entity_id = e.entity_id AND r.revision = e.current_revision WHERE 1=1"
        )
        params: list[Any] = []
        if not include_archived:
            sql += " AND e.archived = 0"
        for column, value in (("entity_type", entity_type), ("state", state), ("locale", locale)):
            if value:
                sql += f" AND e.{column} = ?"
                params.append(value)
        if owners is not None:
            sql += f" AND e.owner_scope IN ({','.join('?' * len(owners))})"
            params.extend(owners)
        if viewer is not None:
            clauses = ["e.owner_scope = ?", "(e.tenant_id = ? AND e.organization_id = ?)"]
            params.extend([TEMPLATE_SCOPE, viewer["tenantId"], viewer["organizationId"]])
            sites = sorted(viewer["siteIds"])
            if sites:
                clauses.append(
                    f"EXISTS (SELECT 1 FROM content_site_bindings b WHERE b.entity_id = e.entity_id AND b.site_id IN ({','.join('?' * len(sites))}))"
                )
                params.extend(sites)
            sql += " AND (" + " OR ".join(clauses) + ")"
        if site is not None:
            site_clause = "e.owner_scope = ? OR EXISTS (SELECT 1 FROM content_site_bindings b WHERE b.entity_id = e.entity_id AND b.site_id = ?) OR (e.tenant_id = ?"
            params.extend([TEMPLATE_SCOPE, site["site_id"], site["tenant_id"]])
            if site["organization_id"]:
                site_clause += " AND e.organization_id = ?"
                params.append(site["organization_id"])
            sql += " AND (" + site_clause + "))"
        if query:
            # instr keeps % and _ literal; lower() folds ASCII only, so fold only ASCII in the needle too.
            needle = "".join(ch.lower() if ch.isascii() else ch for ch in query)
            sql += " AND instr(lower(e.entity_id || ' ' || e.public_alias || ' ' || e.stable_slug || ' ' || coalesce(r.typed_payload, '')), ?) > 0"
            params.append(needle)
        if after is not None:
            sql += " AND (e.entity_type, e.stable_slug, e.entity_id) > (?, ?, ?)"
            params.extend(after)
        sql += " ORDER BY e.entity_type, e.stable_slug, e.entity_id LIMIT ?"
        return sql, params

    def catalog_page(
        self,
        *,
        limit: int,
        viewer: dict[str, Any] | None = None,
        owners: list[str] | None = None,
        site: dict[str, Any] | None = None,
        entity_type: str | None = None,
        state: str | None = None,
        locale: str | None = None,
        query: str | None = None,
        include_archived: bool = False,
        after: tuple[str, str, str] | None = None,
    ) -> tuple[list[dict[str, Any]], bool]:
        """One keyset page in (entity_type, stable_slug, entity_id) order, scope-filtered in SQL.

        viewer=None means unrestricted (platform); otherwise only templates, the viewer's own org, or rows
        bound to one of viewer["siteIds"] qualify. Returns (rows, has_more) with batched payloads and bindings.
        """
        sql, params = self._catalog_sql(
            viewer=viewer, owners=owners, site=site, entity_type=entity_type, state=state, locale=locale,
            query=query, include_archived=include_archived, after=after,
        )
        rows = list(self.conn.execute(sql, [*params, limit + 1]))
        has_more = len(rows) > limit
        rows = rows[:limit]
        bindings: dict[str, list[dict[str, Any]]] = {row["entity_id"]: [] for row in rows}
        if rows:
            ids = list(bindings)
            for binding in self.conn.execute(
                f"""
                SELECT b.*, p.current_release_id FROM content_site_bindings b
                LEFT JOIN content_release_pointers p ON p.site_id = b.site_id AND p.entity_id = b.entity_id AND p.locale = b.locale
                WHERE b.entity_id IN ({','.join('?' * len(ids))})
                ORDER BY b.entity_id, b.site_id, b.locale
                """,
                ids,
            ):
                item = dict(binding)
                item["currentReleaseId"] = item.pop("current_release_id")
                bindings[binding["entity_id"]].append(item)
        page = [
            {"entity": row, "payload": json.loads(row["current_payload"]) if row["current_payload"] else {}, "bindings": bindings[row["entity_id"]]}
            for row in rows
        ]
        return page, has_more

    def explain_catalog(self, **kwargs: Any) -> list[str]:
        defaults: dict[str, Any] = {
            "viewer": None, "owners": None, "site": None, "entity_type": None, "state": None, "locale": None,
            "query": None, "include_archived": True, "after": ("course", "item-00000", "ce_000000000000000000000000"),
        }
        sql, params = self._catalog_sql(**{**defaults, **kwargs})
        return [row[3] for row in self.conn.execute("EXPLAIN QUERY PLAN " + sql, [*params, 51])]

    def upsert_draft(
        self,
        *,
        entity_id: str,
        entity_type: str,
        tenant_id: str,
        organization_id: str,
        locale: str,
        stable_slug: str,
        payload: dict[str, Any],
        actor: str,
        source_owner: str | None = None,
        source_id: str | None = None,
        source_revision: str | None = None,
        import_hash: str | None = None,
        availability: str = "planned",
        expected_generation: int | None = None,
        allow_verified: bool = False,
        platform_template: bool = False,
        must_create: bool = False,
        studio_edit: bool = False,
    ) -> dict[str, Any]:
        """Create or revise a draft in one write unit.

        ``must_create`` rejects an existing entity instead of revising it. ``studio_edit`` requires
        ``expected_generation`` and enforces source locks and verified-claim carry-over against the
        revision current at that generation, read under the same lock.
        """
        if stable_slug in RESERVED_SLUGS:
            raise ValueError("reserved slug")
        if studio_edit and expected_generation is None:
            raise ContentConflict("expected edit generation required")
        if platform_template:
            tenant_id = "platform"
            organization_id = "template"
        with self._locked():
            return self._upsert_draft_locked(
                entity_type=entity_type, tenant_id=tenant_id, organization_id=organization_id, locale=locale,
                stable_slug=stable_slug, payload=payload, actor=actor, source_owner=source_owner, source_id=source_id,
                source_revision=source_revision, import_hash=import_hash, availability=availability,
                expected_generation=expected_generation, allow_verified=allow_verified,
                platform_template=platform_template, must_create=must_create, studio_edit=studio_edit,
            )

    def _upsert_draft_locked(
        self, *, entity_type, tenant_id, organization_id, locale, stable_slug, payload, actor, source_owner, source_id,
        source_revision, import_hash, availability, expected_generation, allow_verified, platform_template, must_create, studio_edit,
    ) -> dict[str, Any]:
        now = utcnow()
        scope = owner_scope(tenant_id, organization_id, platform_template=platform_template)
        alias = public_alias(entity_type, stable_slug)
        internal = internal_entity_id(scope, entity_type, locale, stable_slug)
        existing = self.conn.execute(
            "SELECT * FROM content_entities WHERE owner_scope = ? AND entity_type = ? AND locale = ? AND stable_slug = ?",
            (scope, entity_type, locale, stable_slug),
        ).fetchone()
        if existing and must_create:
            raise ContentConflict("content with this slug already exists in this scope")
        if existing:
            if existing["tenant_id"] != tenant_id or existing["organization_id"] != organization_id:
                raise ContentConflict("owner scope mismatch")
            if expected_generation is not None and int(existing["edit_generation"]) != int(expected_generation):
                raise ContentConflict("edit generation conflict")
        elif studio_edit:
            raise KeyError("entity not found")
        if studio_edit:
            current_row = self.get_revision(existing["entity_id"], int(existing["current_revision"]))
            current_payload = json.loads(current_row["typed_payload"]) if current_row else {}
            if any(payload.get(field) != current_payload.get(field) for field in locked_source_fields(current_payload, entity_type)):
                raise SourceLocked("source-owned fields are read-only; edit marketing fields or site override")
            allow_verified = verified_claims_unchanged(entity_type, payload, current_payload)
        schema_version = schema_version_for(entity_type)
        cleaned = registry_validate_payload(entity_type, payload, schema_version=schema_version, allow_verified=allow_verified)
        digest = payload_digest(cleaned)
        provenance = json.dumps({"source": source_owner or "portal", "digest": digest}, ensure_ascii=False)
        if existing:
            if import_hash and existing["import_hash"] == import_hash:
                return {"entityId": existing["entity_id"], "revision": int(existing["current_revision"]), "unchanged": True, "alias": alias}
            current = self.get_revision(existing["entity_id"], int(existing["current_revision"]))
            if current and current["source_digest"] == digest and current["state"] in {"draft", "submitted", "approved", "published"}:
                if import_hash:
                    with self._write():
                        self.conn.execute(
                            "UPDATE content_entities SET import_hash = ?, updated_at = ? WHERE entity_id = ?",
                            (import_hash, now, existing["entity_id"]),
                        )
                return {"entityId": existing["entity_id"], "revision": int(existing["current_revision"]), "unchanged": True, "alias": alias}
            next_revision = int(existing["current_revision"]) + 1
            next_generation = int(existing["edit_generation"]) + 1
            with self._write():
                self.conn.execute(
                    """
                    INSERT INTO content_revisions (
                      entity_id, revision, edit_version, source_revision, source_digest, schema_version, field_provenance,
                      typed_payload, actor, state, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?)
                    """,
                    (
                        existing["entity_id"],
                        next_revision,
                        next_generation,
                        source_revision,
                        digest,
                        schema_version,
                        provenance,
                        json.dumps(cleaned, ensure_ascii=False),
                        actor,
                        now,
                    ),
                )
                updated = self.conn.execute(
                    """
                    UPDATE content_entities
                    SET current_revision = ?, state = 'draft', import_hash = ?, updated_at = ?, archived = 0,
                        edit_generation = ?
                    WHERE entity_id = ? AND edit_generation = ?
                    """,
                    (next_revision, import_hash, now, next_generation, existing["entity_id"], existing["edit_generation"]),
                )
                if updated.rowcount != 1:
                    raise ContentConflict("edit generation conflict")
                sync_relations(
                    self.conn,
                    entity_id=existing["entity_id"],
                    entity_type=entity_type,
                    payload=cleaned,
                    owner_scope=scope,
                    revision=next_revision,
                    now=now,
                )
            return {"entityId": existing["entity_id"], "revision": next_revision, "unchanged": False, "alias": alias}
        with self._write():
            self.conn.execute(
                """
                INSERT INTO content_entities (
                  entity_id, entity_type, tenant_id, organization_id, locale, stable_slug, source_owner, source_id,
                  current_revision, state, availability, archived, import_hash, created_at, updated_at,
                  owner_scope, edit_generation, public_alias
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 'draft', ?, 0, ?, ?, ?, ?, 1, ?)
                """,
                (
                    internal,
                    entity_type,
                    tenant_id,
                    organization_id,
                    locale,
                    stable_slug,
                    source_owner,
                    source_id,
                    availability if availability in {"planned", "reviewing"} else "planned",
                    import_hash,
                    now,
                    now,
                    scope,
                    alias,
                ),
            )
            self.conn.execute(
                """
                INSERT INTO content_revisions (
                  entity_id, revision, edit_version, source_revision, source_digest, schema_version, field_provenance,
                  typed_payload, actor, state, created_at
                ) VALUES (?, 1, 1, ?, ?, ?, ?, ?, ?, 'draft', ?)
                """,
                (internal, source_revision, digest, schema_version, provenance, json.dumps(cleaned, ensure_ascii=False), actor, now),
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO content_entity_aliases (alias_id, owner_scope, entity_id, created_at) VALUES (?, ?, ?, ?)",
                (alias, scope, internal, now),
            )
            sync_relations(
                self.conn,
                entity_id=internal,
                entity_type=entity_type,
                payload=cleaned,
                owner_scope=scope,
                revision=1,
                now=now,
            )
        return {"entityId": internal, "revision": 1, "unchanged": False, "alias": alias}

    def transition(self, entity_id: str, *, expected_edit_version: int, from_states: set[str], to_state: str) -> dict[str, Any]:
        if to_state not in ENTITY_STATES:
            raise ValueError("invalid state")
        now = utcnow()
        with self._locked():
            entity = self.get_entity(entity_id)
            if not entity:
                raise KeyError("entity not found")
            revision = self.get_revision(entity["entity_id"], int(entity["current_revision"]))
            if not revision:
                raise KeyError("revision not found")
            if revision["state"] not in from_states:
                raise ContentConflict("revision state conflict")
            if int(entity["edit_generation"]) != int(expected_edit_version):
                raise ContentConflict("edit version conflict")
            next_generation = int(entity["edit_generation"]) + 1
            updated = self.conn.execute(
                "UPDATE content_entities SET state = ?, archived = ?, updated_at = ?, edit_generation = ? WHERE entity_id = ? AND edit_generation = ?",
                (to_state, 1 if to_state == "archived" else 0, now, next_generation, entity["entity_id"], entity["edit_generation"]),
            )
            if updated.rowcount != 1:
                raise ContentConflict("edit version conflict")
            self.conn.execute(
                "UPDATE content_revisions SET state = ?, edit_version = ? WHERE entity_id = ? AND revision = ?",
                (to_state, next_generation, entity["entity_id"], revision["revision"]),
            )
        return self.admin_dict(entity["entity_id"])

    def withdraw_site(self, site_id: str, entity_id: str, locale: str, *, expected_version: int) -> dict[str, Any]:
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        now = utcnow()
        with self._locked():
            pointer = self.get_pointer(site_id, entity["entity_id"], locale)
            if not pointer or not pointer["current_release_id"]:
                raise KeyError("release not found")
            binding = self.get_binding(site_id, entity["entity_id"], locale)
            if not binding or int(binding["edit_version"]) != int(expected_version):
                raise ContentConflict("binding version conflict")
            self.conn.execute(
                "UPDATE content_release_pointers SET current_release_id = NULL, generation = generation + 1, updated_at = ? WHERE site_id = ? AND entity_id = ? AND locale = ?",
                (now, site_id, entity["entity_id"], locale),
            )
            self.conn.execute(
                "UPDATE content_site_bindings SET published_pointer = NULL, edit_version = edit_version + 1, updated_at = ? WHERE site_id = ? AND entity_id = ? AND locale = ? AND edit_version = ?",
                (now, site_id, entity["entity_id"], locale, expected_version),
            )
        return self.binding_dict(site_id, entity["entity_id"], locale)

    def withdraw_global(self, entity_id: str, *, expected_edit_version: int, confirm_impact: bool) -> dict[str, Any]:
        if not confirm_impact:
            raise ContentConflict("global withdraw requires impact confirmation")
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        now = utcnow()
        with self._locked():
            self.transition(entity["entity_id"], expected_edit_version=expected_edit_version, from_states={"published", "approved"}, to_state="withdrawn")
            self.conn.execute(
                "UPDATE content_release_pointers SET current_release_id = NULL, generation = generation + 1, updated_at = ? WHERE entity_id = ?",
                (now, entity["entity_id"]),
            )
            self.conn.execute(
                "UPDATE content_site_releases SET revoked = 1 WHERE entity_id = ?",
                (entity["entity_id"],),
            )
            self.conn.execute(
                "UPDATE content_site_bindings SET published_pointer = NULL, edit_version = edit_version + 1, updated_at = ? WHERE entity_id = ?",
                (now, entity["entity_id"]),
            )
        return self.admin_dict(entity["entity_id"])

    def get_binding(self, site_id: str, entity_id: str, locale: str) -> sqlite3.Row | None:
        entity = self.get_entity(entity_id)
        resolved = entity["entity_id"] if entity else entity_id
        return self.conn.execute(
            "SELECT * FROM content_site_bindings WHERE site_id = ? AND entity_id = ? AND locale = ?",
            (site_id, resolved, locale),
        ).fetchone()

    def get_pointer(self, site_id: str, entity_id: str, locale: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM content_release_pointers WHERE site_id = ? AND entity_id = ? AND locale = ?",
            (site_id, entity_id, locale),
        ).fetchone()

    def get_release(self, release_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM content_site_releases WHERE release_id = ?", (release_id,)).fetchone()

    def list_releases(self, site_id: str, entity_id: str, locale: str) -> list[sqlite3.Row]:
        entity = self.get_entity(entity_id)
        resolved = entity["entity_id"] if entity else entity_id
        return list(
            self.conn.execute(
                "SELECT * FROM content_site_releases WHERE site_id = ? AND entity_id = ? AND locale = ? ORDER BY publish_event DESC",
                (site_id, resolved, locale),
            )
        )

    def bind_site(
        self,
        *,
        site_id: str,
        entity_id: str,
        locale: str,
        pinned_revision: int,
        slug: str,
        expected_version: int | None = None,
        override: dict[str, Any] | None = None,
        visible: bool = True,
        ordering: int = 0,
        media_refs: list[str] | None = None,
    ) -> dict[str, Any]:
        if slug in RESERVED_SLUGS:
            raise ValueError("reserved slug")
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        cleaned_override = validate_override(entity["entity_type"], override)
        refs_list = _media_ref_list(media_refs)
        refs = json.dumps(refs_list, ensure_ascii=False)
        now = utcnow()
        with self._locked():
            if not self.get_revision(entity["entity_id"], pinned_revision):
                raise KeyError("revision not found")
            if set(refs_list) - self._site_media(site_id, approved_only=False):
                raise ValueError("media not owned by this site")
            existing = self.get_binding(site_id, entity["entity_id"], locale)
            try:
                return self._write_binding(site_id, entity, locale, pinned_revision, slug, expected_version, cleaned_override, visible, ordering, refs, existing, now)
            except sqlite3.IntegrityError as exc:
                raise ContentConflict("slug already bound on this site") from exc

    def _write_binding(self, site_id, entity, locale, pinned_revision, slug, expected_version, cleaned_override, visible, ordering, refs, existing, now) -> dict[str, Any]:
        if existing:
            if expected_version is None:
                raise ContentConflict("expectedVersion required to overwrite an existing binding")
            if int(existing["edit_version"]) != int(expected_version):
                raise ContentConflict("binding version conflict")
            with self._write():
                updated = self.conn.execute(
                    """
                    UPDATE content_site_bindings
                    SET pinned_revision = ?, draft_override = ?, visible = ?, ordering = ?, slug = ?,
                        media_refs = ?, state = 'draft', edit_version = edit_version + 1, updated_at = ?
                    WHERE site_id = ? AND entity_id = ? AND locale = ? AND edit_version = ?
                    """,
                    (
                        pinned_revision,
                        json.dumps(cleaned_override, ensure_ascii=False),
                        1 if visible else 0,
                        ordering,
                        slug,
                        refs,
                        now,
                        site_id,
                        entity["entity_id"],
                        locale,
                        existing["edit_version"],
                    ),
                )
                if updated.rowcount != 1:
                    raise ContentConflict("binding version conflict")
        else:
            with self._write():
                self.conn.execute(
                    """
                    INSERT INTO content_site_bindings (
                      site_id, entity_id, locale, pinned_revision, published_pointer, approved_override,
                      visible, ordering, slug, edit_version, updated_at, state, approved_digest, media_refs, draft_override
                    ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, 1, ?, 'draft', NULL, ?, ?)
                    """,
                    (
                        site_id,
                        entity["entity_id"],
                        locale,
                        pinned_revision,
                        json.dumps({}, ensure_ascii=False),
                        1 if visible else 0,
                        ordering,
                        slug,
                        now,
                        refs,
                        json.dumps(cleaned_override, ensure_ascii=False),
                    ),
                )
        return self.binding_dict(site_id, entity["entity_id"], locale)

    def _resolved_dependency_manifest(self, site_id: str, locale: str, payload: dict[str, Any]) -> dict[str, Any]:
        pinned: list[dict[str, Any]] = []
        for ref in sorted(article_references(payload), key=lambda item: (item["blockId"], item["entityId"])):
            entry: dict[str, Any] = {
                "blockId": ref["blockId"],
                "entityId": ref["entityId"],
                "kind": ref["expectedKind"],
                "locale": ref["locale"],
                "onUnavailable": "omit",
                "resolved": False,
            }
            target = self.resolve_for_site(site_id, ref["entityId"])
            if target and target["entity_type"] == ref["expectedKind"] and ref["locale"] == locale and not int(target["archived"]) and target["state"] not in {"withdrawn", "archived"}:
                pointer = self.get_pointer(site_id, target["entity_id"], ref["locale"])
                release = self.get_release(pointer["current_release_id"]) if pointer and pointer["current_release_id"] else None
                if release and not int(release["revoked"]) and int(release["visible"]):
                    revision = self.get_revision(target["entity_id"], int(release["entity_revision"]))
                    if revision:
                        schema_version = effective_schema_version(
                            target["entity_type"], revision["schema_version"] if "schema_version" in revision.keys() else None
                        )
                        if schema_version:
                            entry.update(
                                {
                                    "resolved": True,
                                    "targetEntityId": target["entity_id"],
                                    "releaseId": release["release_id"],
                                    "revision": int(release["entity_revision"]),
                                    "schemaVersion": schema_version,
                                    "pointerGeneration": int(pointer["generation"]),
                                    "revisionDigest": revision["source_digest"],
                                }
                            )
            pinned.append(entry)
        live_queries = [
            {
                "blockId": spec["blockId"],
                "allowedKind": spec["allowedKind"],
                "limit": spec["limit"],
                "scope": "current-site-locale",
                "onlyAuthorizedPublished": True,
            }
            for spec in article_live_queries(payload)
        ]
        manifest: dict[str, Any] = {
            "schemaVersion": 2,
            "siteId": site_id,
            "locale": locale,
            "pinned": pinned,
            "liveQueries": live_queries,
        }
        manifest["digest"] = manifest_digest(manifest)
        return manifest

    def release_dependency_manifest(self, release_id: str) -> dict[str, Any]:
        """Typed manifest state: LEGACY_NULL / VALID / INVALID / MISSING.

        Never returns None and never treats malformed/corrupted values as legacy fallback.
        """
        row = self.get_release(release_id)
        if not row:
            return validate_release_manifest(self, None, entity_type="article", payload=None)
        entity = self.get_entity(row["entity_id"])
        if not entity:
            return {"state": MISSING, "manifest": None, "reason": "release entity missing"}
        revision = self.get_revision(entity["entity_id"], int(row["entity_revision"]))
        payload: Any = None
        if revision:
            try:
                payload = json.loads(revision["typed_payload"] or "{}")
            except (TypeError, ValueError):
                payload = None
        return validate_release_manifest(self, row, entity_type=entity["entity_type"], payload=payload)

    def _payload_reference_targets(self, site_id: str, entity_row: sqlite3.Row | None, payload: dict[str, Any]) -> list[str]:
        targets: list[str] = []
        for ref in article_references(payload):
            target = self.resolve_for_site(site_id, ref["entityId"])
            if target:
                targets.append(target["entity_id"])
        for block in payload.get("blocks") or []:
            if isinstance(block, dict) and block.get("type") == "content_ref":
                ref_id = str(block.get("entityId") or "")
                target = self.resolve_for_site(site_id, ref_id) if ref_id else None
                if target:
                    targets.append(target["entity_id"])
        if entity_row is not None and entity_row["entity_type"] == "program":
            for ref in payload.get("courseRefs") or []:
                if isinstance(ref, str) and ref:
                    target = self.resolve_for_site(site_id, ref)
                    if target:
                        targets.append(target["entity_id"])
        return sorted(set(targets))

    def dependency_graph(self, site_id: str, locale: str, entity_id: str, payload: dict[str, Any]) -> tuple[str, dict[str, list[str]]]:
        root_entity = self.get_entity(entity_id)
        root_key = root_entity["entity_id"] if root_entity else entity_id
        graph: dict[str, list[str]] = {root_key: self._payload_reference_targets(site_id, root_entity, payload)}
        queue = list(graph[root_key])
        seen: set[str] = {root_key}
        while queue:
            node = queue.pop(0)
            if node in seen:
                continue
            seen.add(node)
            graph[node] = []
            entity = self.get_entity(node)
            if not entity:
                continue
            pointer = self.get_pointer(site_id, node, locale)
            if not pointer or not pointer["current_release_id"]:
                continue
            release = self.get_release(pointer["current_release_id"])
            if not release or int(release["revoked"]) or not int(release["visible"]):
                continue
            if int(entity["archived"]) or entity["state"] in {"withdrawn", "archived"}:
                continue
            revision = self.get_revision(node, int(release["entity_revision"]))
            if not revision:
                continue
            try:
                child_payload = json.loads(revision["typed_payload"] or "{}")
            except (TypeError, ValueError):
                continue
            if not isinstance(child_payload, dict):
                continue
            edges = self._payload_reference_targets(site_id, entity, child_payload)
            graph[node] = edges
            for edge in edges:
                if edge not in seen:
                    queue.append(edge)
        return root_key, graph

    def article_graph_valid(self, site_id: str, locale: str, entity_id: str, payload: dict[str, Any]) -> bool:
        try:
            root_key, graph = self.dependency_graph(site_id, locale, entity_id, payload)
            walk_reference_graph(graph, root_key, max_depth=4, max_expansion=51)
            return True
        except (ValueError, RecursionError):
            return False

    def _assert_article_graph(self, site_id: str, locale: str, entity_id: str, payload: dict[str, Any]) -> None:
        if not self.article_graph_valid(site_id, locale, entity_id, payload):
            raise ContentConflict("article reference graph limit exceeded")

    def _assert_article_manifest_current(self, site_id: str, entity: sqlite3.Row, release_row: sqlite3.Row, locale: str) -> None:
        if entity["entity_type"] != "article":
            return
        revision = self.get_revision(entity["entity_id"], int(release_row["entity_revision"]))
        payload: Any = None
        if revision:
            try:
                payload = json.loads(revision["typed_payload"] or "{}")
            except (TypeError, ValueError):
                payload = None
        status = validate_release_manifest(self, release_row, entity_type="article", payload=payload)
        state = status["state"]
        if state in {INVALID, MISSING}:
            raise ContentConflict("dependency manifest invalid")
        if state == LEGACY_NULL:
            # Explicit compatibility mode for genuine historical NULL only.
            if revision:
                self._assert_article_refs_publishable(site_id, entity, revision, locale)
            return
        manifest = status["manifest"]
        assert manifest is not None
        assert isinstance(payload, dict)
        self._assert_article_graph(site_id, locale, entity["entity_id"], payload)
        for entry in manifest["pinned"]:
            target = self.resolve_for_site(site_id, entry["entityId"])
            if not target or target["entity_type"] != entry["kind"]:
                raise ContentConflict("article reference unavailable")
            if int(target["archived"]) or target["state"] in {"withdrawn", "archived"}:
                raise ContentConflict("article reference revoked")
            pointer = self.get_pointer(site_id, target["entity_id"], entry["locale"])
            if not pointer or pointer["current_release_id"] != entry["releaseId"]:
                raise ContentConflict("article reference release changed; review again")
            release = self.get_release(pointer["current_release_id"])
            if not release or int(release["revoked"]) or not int(release["visible"]):
                raise ContentConflict("article reference revoked")
            # Current rights/authorization on the exact pinned release (grant/offer/media/role/conflict).
            published = self.published_bindings(site_id, entry["locale"], entity_type=entry["kind"])
            if not any(
                item["entityId"] == target["entity_id"]
                and item.get("releaseId") == entry["releaseId"]
                and int(item.get("revision") or 0) == entry["revision"]
                for item in published
            ):
                raise ContentConflict("article reference unavailable")

    def publish_binding(
        self,
        site_id: str,
        entity_id: str,
        locale: str,
        *,
        expected_version: int,
        reviewer: str,
        candidate_digest: str,
    ) -> dict[str, Any]:
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        now = utcnow()
        release_id = "rel_" + secrets.token_hex(12)
        with self._locked():
            candidate = self.release_candidate(site_id, entity["entity_id"], locale)
            if candidate["bindingVersion"] != int(expected_version):
                raise ContentConflict("binding version conflict")
            if not candidate_digest or candidate["candidateDigest"] != candidate_digest:
                raise ContentConflict("release candidate changed; review again")
            entity = self.get_entity(entity["entity_id"])
            self._assert_publishable(site_id, entity, candidate)
            snapshot = candidate["snapshot"]
            pinned_revision = self.get_revision(entity["entity_id"], int(snapshot["revision"]))
            manifest = candidate.get("dependencyManifest") if entity["entity_type"] == "article" else None
            if entity["entity_type"] == "article":
                if not manifest or any(not entry.get("resolved") for entry in manifest.get("pinned") or []):
                    raise ContentConflict("article reference unavailable")
                payload = json.loads(pinned_revision["typed_payload"] if pinned_revision else "{}")
                if not isinstance(payload, dict):
                    raise ContentConflict("article payload invalid")
                # Recompute resolved manifest inside the publish transaction; target change since review is 409.
                current_manifest = self._resolved_dependency_manifest(site_id, locale, payload)
                if current_manifest.get("digest") != manifest.get("digest"):
                    raise ContentConflict("release candidate changed; review again")
                try:
                    validate_manifest_structure(current_manifest, site_id=site_id, locale=locale, payload=payload)
                    validate_manifest_targets(self, current_manifest, site_id=site_id)
                except ValueError as exc:
                    raise ContentConflict("dependency manifest invalid") from exc
                self._assert_article_graph(site_id, locale, entity["entity_id"], payload)
                manifest = current_manifest
            override = snapshot["override"]
            digest = candidate["candidateDigest"]
            previous = candidate["currentReleaseId"]
            event = candidate["pointerGeneration"] + 1
            self.conn.execute(
                """
                INSERT INTO content_site_releases (
                  release_id, site_id, entity_id, locale, entity_revision, published_override, slug, visible, ordering,
                  media_refs, reviewed_by, reviewed_at, approved_digest, previous_release_id, publish_event, revoked, created_at,
                  dependency_manifest
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    release_id,
                    site_id,
                    entity["entity_id"],
                    locale,
                    snapshot["revision"],
                    json.dumps(override, ensure_ascii=False),
                    snapshot["slug"],
                    snapshot["visible"],
                    snapshot["ordering"],
                    json.dumps(snapshot["mediaRefs"], ensure_ascii=False),
                    reviewer,
                    now,
                    digest,
                    previous,
                    event,
                    now,
                    json.dumps(manifest, ensure_ascii=False) if manifest else None,
                ),
            )
            self.conn.execute(
                """
                INSERT INTO content_release_pointers (site_id, entity_id, locale, current_release_id, generation, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(site_id, entity_id, locale) DO UPDATE SET
                  current_release_id = excluded.current_release_id,
                  generation = excluded.generation,
                  updated_at = excluded.updated_at
                """,
                (site_id, entity["entity_id"], locale, release_id, event, now),
            )
            updated = self.conn.execute(
                """
                UPDATE content_site_bindings
                SET published_pointer = ?, approved_override = ?, state = 'published', approved_digest = ?,
                    edit_version = edit_version + 1, updated_at = ?
                WHERE site_id = ? AND entity_id = ? AND locale = ? AND edit_version = ?
                """,
                (snapshot["revision"], json.dumps(override, ensure_ascii=False), digest, now, site_id, entity["entity_id"], locale, expected_version),
            )
            if updated.rowcount != 1:
                raise ContentConflict("binding version conflict")
            self.conn.execute(
                "UPDATE content_entities SET state = 'published', updated_at = ? WHERE entity_id = ?",
                (now, entity["entity_id"]),
            )
            self.conn.execute(
                "UPDATE content_revisions SET state = 'published' WHERE entity_id = ? AND revision = ?",
                (entity["entity_id"], snapshot["revision"]),
            )
        return self.binding_dict(site_id, entity["entity_id"], locale)

    def rollback_binding(
        self,
        site_id: str,
        entity_id: str,
        locale: str,
        *,
        revision: int = 0,
        release_id: str | None = None,
        expected_version: int,
    ) -> dict[str, Any]:
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        now = utcnow()
        with self._locked():
            entity = self.get_entity(entity["entity_id"])
            binding = self.get_binding(site_id, entity["entity_id"], locale)
            if not binding:
                raise KeyError("binding not found")
            if int(binding["edit_version"]) != int(expected_version):
                raise ContentConflict("binding version conflict")
            target = None
            if release_id:
                target = self.get_release(release_id)
            elif revision:
                rows = [row for row in self.list_releases(site_id, entity["entity_id"], locale) if int(row["entity_revision"]) == int(revision)]
                target = rows[0] if rows else None
            if not target or target["site_id"] != site_id or target["entity_id"] != entity["entity_id"] or target["locale"] != locale:
                raise ContentConflict("rollback release is not a historical published snapshot")
            if int(target["revoked"]):
                raise ContentConflict("revoked release cannot be restored")
            if entity["state"] in {"withdrawn", "archived"}:
                raise ContentConflict("withdrawn source cannot be restored")
            revision_row = self.get_revision(entity["entity_id"], int(target["entity_revision"]))
            if not revision_row or revision_row["state"] not in {"approved", "published"}:
                raise ContentConflict("rollback revision is not approved")
            self._assert_article_manifest_current(site_id, entity, target, locale)
            self._assert_scope_and_media(site_id, entity, json.loads(target["media_refs"] or "[]"))
            self._assert_slug_free(site_id, entity["entity_id"], locale, target["slug"])
            if entity["entity_type"] == "faculty_profile":
                self._assert_faculty_publishable(entity, revision_row, site_id)
            if entity["entity_type"] == "case_study":
                try:
                    case_payload = json.loads(revision_row["typed_payload"]) if revision_row else {}
                except (TypeError, ValueError):
                    case_payload = {}
                if not isinstance(case_payload, dict) or case_payload.get("permissionsStatus") != "approved":
                    raise ContentConflict("case authorization not approved")
            pointer = self.get_pointer(site_id, entity["entity_id"], locale)
            generation = int(pointer["generation"]) + 1 if pointer else 1
            self.conn.execute(
                """
                INSERT INTO content_release_pointers (site_id, entity_id, locale, current_release_id, generation, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(site_id, entity_id, locale) DO UPDATE SET
                  current_release_id = excluded.current_release_id,
                  generation = excluded.generation,
                  updated_at = excluded.updated_at
                """,
                (site_id, entity["entity_id"], locale, target["release_id"], generation, now),
            )
            updated = self.conn.execute(
                """
                UPDATE content_site_bindings
                SET pinned_revision = ?, published_pointer = ?, approved_override = ?, draft_override = ?,
                    visible = ?, ordering = ?, slug = ?, media_refs = ?, edit_version = edit_version + 1, updated_at = ?
                WHERE site_id = ? AND entity_id = ? AND locale = ? AND edit_version = ?
                """,
                (
                    target["entity_revision"],
                    target["entity_revision"],
                    target["published_override"],
                    target["published_override"],
                    target["visible"],
                    target["ordering"],
                    target["slug"],
                    target["media_refs"],
                    now,
                    site_id,
                    entity["entity_id"],
                    locale,
                    expected_version,
                ),
            )
            if updated.rowcount != 1:
                raise ContentConflict("binding version conflict")
        return self.binding_dict(site_id, entity["entity_id"], locale)

    def release_candidate(self, site_id: str, entity_id: str, locale: str) -> dict[str, Any]:
        """Exact site release a reviewer confirms. Any edit to these inputs changes the digest."""
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        binding = self.get_binding(site_id, entity["entity_id"], locale)
        if not binding:
            raise KeyError("binding not found")
        revision = self.get_revision(entity["entity_id"], int(binding["pinned_revision"]))
        if not revision:
            raise KeyError("revision not found")
        pointer = self.get_pointer(site_id, entity["entity_id"], locale)
        current_id = pointer["current_release_id"] if pointer else None
        raw_override = binding["draft_override"] if binding["draft_override"] is not None else binding["approved_override"]
        snapshot = {
            "revision": int(binding["pinned_revision"]),
            "override": json.loads(raw_override or "{}"),
            "slug": binding["slug"],
            "visible": int(binding["visible"]),
            "ordering": int(binding["ordering"]),
            "mediaRefs": json.loads(binding["media_refs"] or "[]"),
            "locale": locale,
        }
        bound = {
            "siteId": site_id,
            "entityId": entity["entity_id"],
            "entityType": entity["entity_type"],
            "locale": locale,
            "revision": snapshot["revision"],
            "revisionState": revision["state"],
            "revisionDigest": revision["source_digest"],
            "schemaVersion": effective_schema_version(entity["entity_type"], revision["schema_version"] if "schema_version" in revision.keys() else None),
            "entityGeneration": int(entity["edit_generation"]),
            "bindingVersion": int(binding["edit_version"]),
            "pointerGeneration": int(pointer["generation"]) if pointer else 0,
            "currentReleaseId": current_id,
            "snapshot": snapshot,
        }
        if entity["entity_type"] == "article":
            try:
                parsed_payload = json.loads(revision["typed_payload"] or "{}")
                if not isinstance(parsed_payload, dict):
                    raise ValueError("payload must be object")
                bound["dependencyManifest"] = self._resolved_dependency_manifest(site_id, locale, parsed_payload)
            except (TypeError, ValueError):
                bound["dependencyManifest"] = {
                    "schemaVersion": 2,
                    "siteId": site_id,
                    "locale": locale,
                    "pinned": [],
                    "liveQueries": [],
                    "digest": "sha256:" + "0" * 64,
                }
        current = self.get_release(current_id) if current_id else None
        return {
            **bound,
            "candidateDigest": payload_digest(bound),
            "currentRelease": _release_summary(current),
            "diff": self._candidate_diff(entity["entity_id"], snapshot, current),
        }

    def _candidate_diff(self, entity_id: str, snapshot: dict[str, Any], current: sqlite3.Row | None) -> list[dict[str, Any]]:
        before_binding = (
            {
                "revision": int(current["entity_revision"]),
                "override": json.loads(current["published_override"] or "{}"),
                "slug": current["slug"],
                "visible": int(current["visible"]),
                "ordering": int(current["ordering"]),
                "mediaRefs": json.loads(current["media_refs"] or "[]"),
            }
            if current
            else {}
        )
        changes: list[dict[str, Any]] = []
        for key in ("revision", "override", "slug", "visible", "ordering", "mediaRefs"):
            if before_binding.get(key) != snapshot[key]:
                changes.append(_change(f"binding.{key}", before_binding.get(key), snapshot[key]))
        after_rev = self.get_revision(entity_id, snapshot["revision"])
        before_rev = self.get_revision(entity_id, int(current["entity_revision"])) if current else None
        after_payload = json.loads(after_rev["typed_payload"]) if after_rev else {}
        before_payload = json.loads(before_rev["typed_payload"]) if before_rev else {}
        for key in sorted(set(after_payload) | set(before_payload)):
            if after_payload.get(key) != before_payload.get(key):
                changes.append(_change(f"payload.{key}", before_payload.get(key), after_payload.get(key)))
        return changes

    def _assert_article_refs_publishable(self, site_id: str, entity: sqlite3.Row, revision: sqlite3.Row, locale: str) -> None:
        if entity["entity_type"] != "article":
            return
        try:
            payload = json.loads(revision["typed_payload"] or "{}")
        except (TypeError, ValueError):
            raise ContentConflict("article payload invalid")
        refs = article_references(payload)
        if len(refs) > 50:
            raise ContentConflict("article reference expansion exceeded")
        for ref in refs:
            if ref["locale"] != locale:
                raise ContentConflict("article reference locale mismatch")
            target = self.resolve_for_site(site_id, ref["entityId"])
            if not target or target["entity_type"] != ref["expectedKind"]:
                raise ContentConflict("article reference unavailable")
            if int(target["archived"]) or target["state"] in {"withdrawn", "archived"}:
                raise ContentConflict("article reference revoked")
            pointer = self.get_pointer(site_id, target["entity_id"], ref["locale"])
            if not pointer or not pointer["current_release_id"]:
                raise ContentConflict("article reference not published")
            release = self.get_release(pointer["current_release_id"])
            if not release or int(release["revoked"]) or not int(release["visible"]):
                raise ContentConflict("article reference revoked")
        self._assert_article_graph(site_id, locale, entity["entity_id"], payload)

    def _assert_publishable(self, site_id: str, entity: sqlite3.Row, candidate: dict[str, Any]) -> None:
        if entity["state"] in {"withdrawn", "archived"} or int(entity["archived"]):
            raise ContentConflict("withdrawn source cannot be published")
        if candidate["revisionState"] not in {"approved", "published"}:
            raise ContentConflict("revision is not approved")
        snapshot = candidate["snapshot"]
        self._assert_scope_and_media(site_id, entity, snapshot["mediaRefs"])
        self._assert_slug_free(site_id, entity["entity_id"], snapshot["locale"], snapshot["slug"])
        if entity["entity_type"] == "faculty_profile":
            revision = self.get_revision(entity["entity_id"], snapshot["revision"])
            self._assert_faculty_publishable(entity, revision, site_id)
        if entity["entity_type"] == "case_study":
            revision = self.get_revision(entity["entity_id"], snapshot["revision"])
            try:
                case_payload = json.loads(revision["typed_payload"]) if revision else {}
            except (TypeError, ValueError):
                case_payload = {}
            if not isinstance(case_payload, dict) or case_payload.get("permissionsStatus") != "approved":
                raise ContentConflict("case authorization not approved")

    def _assert_scope_and_media(self, site_id: str, entity: sqlite3.Row, media_refs: list[str]) -> None:
        site = self.conn.execute("SELECT tenant_id, organization_id FROM sites WHERE site_id = ?", (site_id,)).fetchone()
        if not site:
            raise KeyError("site not found")
        if entity["owner_scope"] != TEMPLATE_SCOPE and (
            entity["tenant_id"] != site["tenant_id"] or (site["organization_id"] and entity["organization_id"] != site["organization_id"])
        ):
            raise ContentConflict("owner scope mismatch")
        if _has_open_conflict(self.conn, entity["entity_id"], site_id):
            raise ContentConflict("scope conflict pending resolution")
        if set(media_refs) - self._site_media(site_id, approved_only=True):
            raise ContentConflict("media not approved and licensed for this site")

    def _assert_slug_free(self, site_id: str, entity_id: str, locale: str, slug: str) -> None:
        clash = self.conn.execute(
            """
            SELECT 1 FROM content_release_pointers p
            JOIN content_site_releases r ON r.release_id = p.current_release_id
            WHERE p.site_id = ? AND p.locale = ? AND p.entity_id != ? AND r.slug = ? AND r.revoked = 0
            """,
            (site_id, locale, entity_id, slug),
        ).fetchone()
        if clash:
            raise ContentConflict("slug already published on this site")

    def media_refs_approved(self, site_id: str, media_refs: list[str]) -> bool:
        """True only when every referenced asset is still approved and licensed for the site."""
        refs = list(media_refs or [])
        return not (set(refs) - self._site_media(site_id, approved_only=True))

    def _site_media(self, site_id: str, *, approved_only: bool) -> set[str]:
        sql = "SELECT asset_id FROM media_assets WHERE site_id = ?"
        if approved_only:
            sql += " AND approval_state = 'approved' AND license != ''"
        return {row["asset_id"] for row in self.conn.execute(sql, (site_id,))}

    def list_conflicts(self, *, include_resolved: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM content_scope_conflicts"
        if not include_resolved:
            sql += " WHERE state != 'resolved'"
        sql += " ORDER BY created_at, conflict_id"
        return [
            {
                "conflictId": row["conflict_id"],
                "entityId": row["entity_id"],
                "siteId": row["site_id"],
                "kind": row["kind"],
                "detail": row["detail"],
                "state": row["state"],
                "resolution": row["resolution"],
                "resolvedBy": row["resolved_by"],
                "resolvedAt": row["resolved_at"],
                "createdAt": row["created_at"],
            }
            for row in self.conn.execute(sql)
        ]

    def resolve_conflict(self, conflict_id: str, *, resolution: str, actor: str) -> dict[str, Any]:
        if resolution not in {"acknowledge", "unbind", "clone_to_site_owner", "archive_entity"}:
            raise ValueError("unknown resolution")
        now = utcnow()
        with self._locked():
            row = self.conn.execute("SELECT * FROM content_scope_conflicts WHERE conflict_id = ?", (conflict_id,)).fetchone()
            if not row:
                raise KeyError("conflict not found")
            if row["state"] == "resolved":
                raise ContentConflict("conflict already resolved")
            entity_id, site_id = row["entity_id"], row["site_id"]
            state = "resolved"
            if resolution == "acknowledge":
                state = "acknowledged"
            elif resolution == "unbind":
                if not site_id:
                    raise ValueError("unbind needs a site-level conflict")
                self._drop_site_binding(entity_id, site_id, now)
            elif resolution == "clone_to_site_owner":
                if row["kind"] != "mixed_scope" or not site_id:
                    raise ValueError("clone needs a mixed-scope site conflict")
                self._clone_bindings_to_site_owner(entity_id, site_id, actor, now)
            else:
                entity = self.conn.execute("SELECT * FROM content_entities WHERE entity_id = ?", (entity_id,)).fetchone()
                if entity:
                    self.conn.execute(
                        "UPDATE content_entities SET state = 'archived', archived = 1, edit_generation = edit_generation + 1, updated_at = ? WHERE entity_id = ?",
                        (now, entity_id),
                    )
                self.conn.execute("UPDATE content_site_releases SET revoked = 1 WHERE entity_id = ?", (entity_id,))
                self.conn.execute(
                    "UPDATE content_release_pointers SET current_release_id = NULL, generation = generation + 1, updated_at = ? WHERE entity_id = ?",
                    (now, entity_id),
                )
            self.conn.execute(
                "UPDATE content_scope_conflicts SET state = ?, resolution = ?, resolved_by = ?, resolved_at = ? WHERE conflict_id = ?",
                (state, resolution, actor, now, conflict_id),
            )
        return next(item for item in self.list_conflicts(include_resolved=True) if item["conflictId"] == conflict_id)

    def _drop_site_binding(self, entity_id: str, site_id: str, now: str) -> None:
        self.conn.execute("UPDATE content_site_releases SET revoked = 1 WHERE entity_id = ? AND site_id = ?", (entity_id, site_id))
        self.conn.execute(
            "UPDATE content_release_pointers SET current_release_id = NULL, generation = generation + 1, updated_at = ? WHERE entity_id = ? AND site_id = ?",
            (now, entity_id, site_id),
        )
        self.conn.execute("DELETE FROM content_site_bindings WHERE entity_id = ? AND site_id = ?", (entity_id, site_id))

    def _clone_bindings_to_site_owner(self, entity_id: str, site_id: str, actor: str, now: str) -> None:
        entity = self.conn.execute("SELECT * FROM content_entities WHERE entity_id = ?", (entity_id,)).fetchone()
        site = self.conn.execute("SELECT tenant_id, organization_id FROM sites WHERE site_id = ?", (site_id,)).fetchone()
        if not entity or not site:
            raise KeyError("entity or site not found")
        organization_id = site["organization_id"] or entity["organization_id"]
        scope = owner_scope(site["tenant_id"], organization_id)
        if self.conn.execute(
            "SELECT 1 FROM content_entities WHERE owner_scope = ? AND entity_type = ? AND locale = ? AND stable_slug = ?",
            (scope, entity["entity_type"], entity["locale"], entity["stable_slug"]),
        ).fetchone():
            raise ContentConflict("site owner already has this slug; resolve manually")
        bindings = list(self.conn.execute("SELECT * FROM content_site_bindings WHERE entity_id = ? AND site_id = ?", (entity_id, site_id)))
        if not bindings:
            raise KeyError("binding not found")
        clones: list[tuple[sqlite3.Row, dict[str, Any]]] = []
        for binding in bindings:
            revision = self.get_revision(entity_id, int(binding["pinned_revision"]))
            if not revision:
                raise KeyError("revision not found")
            clone = self.upsert_draft(
                entity_id="",
                entity_type=entity["entity_type"],
                tenant_id=site["tenant_id"],
                organization_id=organization_id,
                locale=entity["locale"],
                stable_slug=entity["stable_slug"],
                payload=json.loads(revision["typed_payload"]),
                actor=actor,
                source_owner="conflict-clone",
                source_id=entity_id,
            )
            clones.append((binding, clone))
        self._drop_site_binding(entity_id, site_id, now)
        for binding, clone in clones:
            self.bind_site(
                site_id=site_id,
                entity_id=clone["entityId"],
                locale=binding["locale"],
                pinned_revision=clone["revision"],
                slug=binding["slug"],
                visible=bool(binding["visible"]),
                ordering=int(binding["ordering"]),
            )

    _PUBLIC_RELEASE_SQL = f"""
        SELECT r.*, e.entity_type, e.availability, e.state AS entity_state, e.archived, e.tenant_id, e.organization_id,
               p.generation, p.current_release_id
        FROM content_release_pointers p
        JOIN content_site_releases r ON r.release_id = p.current_release_id
             AND r.site_id = p.site_id AND r.entity_id = p.entity_id AND r.locale = p.locale
        JOIN content_entities e ON e.entity_id = p.entity_id
        JOIN sites s ON s.site_id = p.site_id
        WHERE p.site_id = ? AND p.locale = ? AND p.current_release_id IS NOT NULL
          AND r.visible = 1 AND r.revoked = 0 AND e.archived = 0 AND e.state != 'withdrawn'
          AND {OWNER_MATCH_SQL} AND {OPEN_CONFLICT_SQL}
    """

    def published_bindings(self, site_id: str, locale: str, *, entity_type: str | None = None) -> list[dict[str, Any]]:
        """Fresh public projection on every read.

        Static immutable payloads may be cached by a higher layer keyed by release generation,
        but external grant/offer validity, expiry, local policy and conflict/media state must be
        re-evaluated on each read; therefore this method deliberately does not cache final
        visibility decisions or return shared mutable payload objects.
        """
        rows = self.conn.execute(
            self._PUBLIC_RELEASE_SQL + " ORDER BY r.ordering, r.slug",
            (site_id, locale),
        ).fetchall()
        items = []
        for row in rows:
            if entity_type and row["entity_type"] != entity_type:
                continue
            item = self.public_from_release(row, site_id=site_id)
            if item:
                items.append(item)
        return items

    def published_by_slug(self, site_id: str, locale: str, slug: str) -> dict[str, Any] | None:
        rows = self.conn.execute(self._PUBLIC_RELEASE_SQL + " AND r.slug = ?", (site_id, locale, slug)).fetchall()
        if len(rows) != 1:
            return None
        return self.public_from_release(rows[0], site_id=site_id)

    def public_from_release(self, row: sqlite3.Row | None, *, site_id: str) -> dict[str, Any] | None:
        if not row:
            return None
        revision = self.get_revision(row["entity_id"], int(row["entity_revision"]))
        if not revision:
            return None
        stored_schema = revision["schema_version"] if "schema_version" in revision.keys() else None
        if not is_supported_schema_version(row["entity_type"], stored_schema) or effective_schema_version(row["entity_type"], stored_schema) is None:
            return None
        payload = json.loads(revision["typed_payload"])
        override = json.loads(row["published_override"] or "{}")
        payload.update({key: value for key, value in override.items() if value})
        availability = self._public_availability(row["entity_type"], payload, row["availability"], site_id=site_id, row=row)
        # Customer case authorization gate (defense in depth): even if a stale/tampered release exists,
        # a case without explicit customer approval is never projected publicly.
        if row["entity_type"] == "case_study" and payload.get("permissionsStatus") != "approved":
            return None
        if row["entity_type"] == "faculty_profile":
            try:
                grant = self.faculty_source.resolve(str(payload.get("consentGrant") or ""))
                assert_faculty_grant(
                    grant,
                    tenant_id=row["tenant_id"],
                    organization_id=row["organization_id"],
                    site_id=site_id,
                    kind=str(payload.get("kind") or "human"),
                    payload=payload,
                )
            except (SourceDenied, SourceUnavailable, ValueError):
                return None
        return {
            "entityId": row["entity_id"],
            "type": row["entity_type"],
            "slug": row["slug"],
            "revision": int(row["entity_revision"]),
            "releaseId": row["release_id"] if "release_id" in row.keys() else row["current_release_id"],
            "availability": availability,
            "payload": public_payload(row["entity_type"], payload),
            "enrollOpen": False,
        }

    def _public_availability(self, entity_type: str, payload: dict[str, Any], stored: str, *, site_id: str = "", row: Any = None) -> str:
        if entity_type != "course":
            return stored or "planned"
        source_id = payload.get("sourceCourseId")
        if not source_id:
            return "planned"
        try:
            offer = self.offer_source.resolve_offer(str(source_id))
        except (SourceDenied, SourceUnavailable):
            return "planned"
        if row is not None and (
            offer.tenant_id != row["tenant_id"]
            or offer.organization_id != row["organization_id"]
            or site_id not in offer.site_ids
        ):
            return "planned"
        if payload.get("sourceRevision") and str(payload["sourceRevision"]) != offer.source_revision:
            return "unavailable"
        try:
            if not offer.valid_until or parse_expiry(offer.valid_until) <= utc_now():
                return "unavailable"
        except ValueError:
            return "planned"
        if offer.published and offer.available:
            return "available"
        return "unavailable"

    def _assert_faculty_publishable(self, entity: sqlite3.Row, revision: sqlite3.Row, site_id: str) -> None:
        payload = json.loads(revision["typed_payload"])
        if payload.get("kind") == "human" and not payload.get("consentGrant"):
            raise ContentConflict("faculty consent required")
        try:
            grant = self.faculty_source.resolve(str(payload.get("consentGrant") or ""))
            assert_faculty_grant(
                grant,
                tenant_id=entity["tenant_id"],
                organization_id=entity["organization_id"],
                site_id=site_id,
                kind=str(payload.get("kind") or "human"),
                payload=payload,
            )
        except SourceUnavailable as exc:
            raise ContentConflict("faculty grant source unavailable") from exc
        except (SourceDenied, ValueError) as exc:
            raise ContentConflict("faculty consent required") from exc

    def admin_dict(self, entity_id: str) -> dict[str, Any]:
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        revision = self.get_revision(entity["entity_id"], int(entity["current_revision"]))
        bindings = [
            {**dict(row), "currentReleaseId": row["current_release_id"]}
            for row in self.conn.execute(
                """
                SELECT b.*, p.current_release_id FROM content_site_bindings b
                LEFT JOIN content_release_pointers p ON p.site_id = b.site_id AND p.entity_id = b.entity_id AND p.locale = b.locale
                WHERE b.entity_id = ?
                ORDER BY b.site_id, b.locale
                """,
                (entity["entity_id"],),
            )
        ]
        for item in bindings:
            item.pop("current_release_id", None)
        return {
            "entityId": entity["entity_id"],
            "alias": entity["public_alias"],
            "type": entity["entity_type"],
            "tenantId": entity["tenant_id"],
            "organizationId": entity["organization_id"],
            "ownerScope": entity["owner_scope"],
            "locale": entity["locale"],
            "slug": entity["stable_slug"],
            "revision": int(entity["current_revision"]),
            "editVersion": int(entity["edit_generation"]),
            "editGeneration": int(entity["edit_generation"]),
            "state": entity["state"],
            "availability": entity["availability"],
            "archived": bool(entity["archived"]),
            "payload": json.loads(revision["typed_payload"]) if revision else {},
            "digest": revision["source_digest"] if revision else None,
            "schemaVersion": effective_schema_version(
                entity["entity_type"], revision["schema_version"] if revision is not None and "schema_version" in revision.keys() else None
            ) if revision else None,
            "bindings": bindings,
        }

    def binding_dict(self, site_id: str, entity_id: str, locale: str) -> dict[str, Any]:
        row = self.get_binding(site_id, entity_id, locale)
        if not row:
            raise KeyError("binding not found")
        payload = dict(row)
        pointer = self.get_pointer(site_id, row["entity_id"], locale)
        payload["currentReleaseId"] = pointer["current_release_id"] if pointer else None
        payload["releaseGeneration"] = int(pointer["generation"]) if pointer else 0
        return payload

    def save_import_proof(self, dry_run_hash: str, *, site_id: str, tenant_id: str, organization_id: str, locale: str, actor: str, snapshot: dict[str, Any], expires_at: str) -> None:
        with self._write():
            self.conn.execute(
                """
                INSERT OR REPLACE INTO content_import_proofs
                (dry_run_hash, site_id, tenant_id, organization_id, locale, actor, snapshot_json, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (dry_run_hash, site_id, tenant_id, organization_id, locale, actor, json.dumps(snapshot, ensure_ascii=False), expires_at, utcnow()),
            )

    def get_import_proof(self, dry_run_hash: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM content_import_proofs WHERE dry_run_hash = ?", (dry_run_hash,)).fetchone()

    def save_import_receipt(self, key: str, dry_run_hash: str, site_id: str, actor: str, result: dict[str, Any], *, tenant_id: str = "") -> None:
        with self._write():
            self.conn.execute(
                """
                INSERT INTO content_import_receipts_v2
                (tenant_id, site_id, actor, idempotency_key, dry_run_hash, result_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (tenant_id, site_id, actor, key, dry_run_hash, json.dumps(result, ensure_ascii=False), utcnow()),
            )

    def get_import_receipt(self, key: str, *, tenant_id: str = "", site_id: str = "", actor: str = "") -> sqlite3.Row | None:
        if tenant_id and site_id and actor:
            return self.conn.execute(
                "SELECT * FROM content_import_receipts_v2 WHERE tenant_id = ? AND site_id = ? AND actor = ? AND idempotency_key = ?",
                (tenant_id, site_id, actor, key),
            ).fetchone()
        return self.conn.execute("SELECT * FROM content_import_receipts_v2 WHERE idempotency_key = ?", (key,)).fetchone()

    def upsert_org_hall(self, *, slug: str, site_id: str, tenant_id: str, organization_id: str) -> None:
        with self._write():
            self.conn.execute(
                """
                INSERT OR REPLACE INTO showcase_org_halls (slug, site_id, tenant_id, organization_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (slug, site_id, tenant_id, organization_id, utcnow()),
            )

    def get_org_hall(self, slug: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM showcase_org_halls WHERE slug = ?", (slug,)).fetchone()


def build_content_sources(settings) -> dict[str, Any]:
    """Real sources only when configured; otherwise the store keeps its fail-closed defaults."""
    sources: dict[str, Any] = {}
    if getattr(settings, "faculty_source_base", ""):
        sources["faculty_source"] = HttpFacultySource(
            base=settings.faculty_source_base,
            service_token=settings.faculty_source_token,
            allowed_hosts=settings.faculty_allowed_hosts,
        )
    if getattr(settings, "offer_source_base", ""):
        sources["offer_source"] = HttpOfferSource(
            base=settings.offer_source_base,
            service_token=settings.offer_source_token,
            allowed_hosts=settings.offer_allowed_hosts,
        )
    return sources


def _media_ref_list(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 24:
        raise ValueError("mediaRefs invalid")
    refs: list[str] = []
    for item in value:
        text = str(item).strip()
        if not text or len(text) > 80:
            raise ValueError("mediaRefs invalid")
        if text not in refs:
            refs.append(text)
    return refs


def _clip(value: Any) -> Any:
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    return text if len(text) <= 240 else text[:240] + "…"


def _change(field: str, before: Any, after: Any) -> dict[str, Any]:
    """Reviewers must never approve from a clipped value alone, so clipped entries carry the full values."""
    entry = {"field": field, "before": _clip(before), "after": _clip(after), "truncated": False}
    if str(entry["before"]).endswith("…") or str(entry["after"]).endswith("…"):
        entry.update({"truncated": True, "beforeFull": before, "afterFull": after})
    return entry


def _release_summary(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    return {
        "releaseId": row["release_id"],
        "revision": int(row["entity_revision"]),
        "slug": row["slug"],
        "visible": bool(row["visible"]),
        "reviewedBy": row["reviewed_by"],
        "reviewedAt": row["reviewed_at"],
        "approvedDigest": row["approved_digest"],
    }


def _record_conflict(conn, conflict_id: str, entity_id: str, site_id: str | None, kind: str, detail: str, now: str) -> int:
    cursor = conn.execute(
        """
        INSERT OR IGNORE INTO content_scope_conflicts (conflict_id, entity_id, site_id, kind, detail, state, created_at)
        VALUES (?, ?, ?, ?, ?, 'open', ?)
        """,
        (conflict_id, entity_id, site_id, kind, detail, now),
    )
    return cursor.rowcount


def _has_open_conflict(conn, entity_id: str, site_id: str) -> bool:
    row = conn.execute(
        """
        SELECT 1 FROM content_scope_conflicts
        WHERE entity_id = ? AND state != 'resolved' AND (site_id IS NULL OR site_id = ?)
        """,
        (entity_id, site_id),
    ).fetchone()
    return row is not None


def migrate_content_scope(conn: sqlite3.Connection) -> dict[str, int]:
    """Remap legacy IDs and isolate anything whose ownership cannot be proven.

    Conflicts are recorded for a human to resolve; bindings are never merged or rewritten here.
    Safe to rerun: every write is keyed and idempotent.
    """
    report = {"entities": 0, "remapped": 0, "conflicts": 0, "promoted": 0, "skippedPromotion": 0}
    try:
        conn.execute("SELECT owner_scope FROM content_entities LIMIT 1")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(content_scope_conflicts)")}
    except sqlite3.OperationalError:
        return report
    if "site_id" not in columns:
        raise RuntimeError("migration 011 required before content scope migration")
    own_txn = not conn.in_transaction
    if own_txn:
        conn.execute("BEGIN IMMEDIATE")
    try:
        _migrate_content_scope(conn, report)
    except Exception:
        if own_txn:
            conn.rollback()
        raise
    if own_txn:
        conn.commit()
    return report


def _migrate_content_scope(conn, report: dict[str, int]) -> None:
    now = utcnow()
    for legacy in conn.execute("SELECT conflict_id FROM content_scope_conflicts WHERE site_id IS NULL").fetchall():
        conflict_id = legacy["conflict_id"]
        if conflict_id.startswith("collision:"):
            conn.execute("UPDATE content_scope_conflicts SET kind = 'id_collision' WHERE conflict_id = ?", (conflict_id,))
        elif ":" in conflict_id and not conflict_id.startswith(("orphan", "pointer")):
            conn.execute(
                "UPDATE content_scope_conflicts SET site_id = ? WHERE conflict_id = ?",
                (conflict_id.rsplit(":", 1)[1], conflict_id),
            )
    rows = list(conn.execute("SELECT * FROM content_entities ORDER BY created_at, entity_id"))
    report["entities"] = len(rows)
    held = {
        row["entity_id"]
        for row in conn.execute("SELECT entity_id FROM content_scope_conflicts WHERE kind = 'id_collision' AND state != 'resolved'")
    }
    for row in rows:
        scope = row["owner_scope"] or owner_scope(row["tenant_id"], row["organization_id"])
        alias = row["public_alias"] or row["entity_id"]
        target = internal_entity_id(scope, row["entity_type"], row["locale"], row["stable_slug"])
        if row["entity_id"] == target:
            conn.execute(
                "INSERT OR IGNORE INTO content_entity_aliases (alias_id, owner_scope, entity_id, created_at) VALUES (?, ?, ?, ?)",
                (alias, scope, target, now),
            )
            if row["owner_scope"] != scope or row["public_alias"] != alias:
                conn.execute(
                    "UPDATE content_entities SET owner_scope = ?, public_alias = ? WHERE entity_id = ?",
                    (scope, alias, row["entity_id"]),
                )
            continue
        if row["entity_id"] in held:
            continue
        collision = conn.execute("SELECT entity_id FROM content_entities WHERE entity_id = ?", (target,)).fetchone()
        if collision:
            report["conflicts"] += _record_conflict(
                conn, f"collision:{row['entity_id']}", row["entity_id"], None, "id_collision", "target id already exists; left unchanged", now
            )
            continue
        conn.execute("UPDATE content_revisions SET entity_id = ? WHERE entity_id = ?", (target, row["entity_id"]))
        conn.execute("UPDATE content_site_bindings SET entity_id = ? WHERE entity_id = ?", (target, row["entity_id"]))
        conn.execute("UPDATE content_release_pointers SET entity_id = ? WHERE entity_id = ?", (target, row["entity_id"]))
        conn.execute("UPDATE content_site_releases SET entity_id = ? WHERE entity_id = ?", (target, row["entity_id"]))
        conn.execute("UPDATE content_scope_conflicts SET entity_id = ? WHERE entity_id = ?", (target, row["entity_id"]))
        conn.execute(
            "UPDATE content_entities SET entity_id = ?, owner_scope = ?, public_alias = ? WHERE entity_id = ?",
            (target, scope, alias, row["entity_id"]),
        )
        conn.execute("UPDATE content_entity_aliases SET entity_id = ? WHERE entity_id = ?", (target, row["entity_id"]))
        conn.execute(
            "INSERT OR IGNORE INTO content_entity_aliases (alias_id, owner_scope, entity_id, created_at) VALUES (?, ?, ?, ?)",
            (alias, scope, target, now),
        )
        report["remapped"] += 1
    bindings = conn.execute(
        """
        SELECT b.site_id, b.entity_id, b.locale, b.published_pointer,
               e.entity_id AS e_id, e.owner_scope, e.tenant_id AS e_tenant, e.organization_id AS e_org,
               s.site_id AS s_id, s.tenant_id AS s_tenant, s.organization_id AS s_org
        FROM content_site_bindings b
        LEFT JOIN content_entities e ON e.entity_id = b.entity_id
        LEFT JOIN sites s ON s.site_id = b.site_id
        """
    ).fetchall()
    for binding in bindings:
        key = f"{binding['entity_id']}:{binding['site_id']}"
        if binding["e_id"] is None or binding["s_id"] is None:
            report["conflicts"] += _record_conflict(
                conn, f"orphan:{key}:{binding['locale']}", binding["entity_id"], binding["site_id"], "orphan_binding", "binding has no entity or site", now
            )
            continue
        if binding["owner_scope"] == TEMPLATE_SCOPE:
            continue
        site_org = binding["s_org"] or ""
        if binding["e_tenant"] != binding["s_tenant"] or (site_org and binding["e_org"] != site_org):
            report["conflicts"] += _record_conflict(
                conn, key, binding["entity_id"], binding["site_id"], "mixed_scope", "mixed tenant/org binding isolated", now
            )
    for orphan in conn.execute(
        "SELECT DISTINCT r.entity_id FROM content_revisions r LEFT JOIN content_entities e ON e.entity_id = r.entity_id WHERE e.entity_id IS NULL"
    ).fetchall():
        report["conflicts"] += _record_conflict(
            conn, f"orphan_revision:{orphan['entity_id']}", orphan["entity_id"], None, "orphan_revision", "revision rows without entity", now
        )
    published = list(conn.execute("SELECT * FROM content_site_bindings WHERE published_pointer IS NOT NULL"))
    for binding in published:
        pointer = conn.execute(
            "SELECT current_release_id FROM content_release_pointers WHERE site_id = ? AND entity_id = ? AND locale = ?",
            (binding["site_id"], binding["entity_id"], binding["locale"]),
        ).fetchone()
        if pointer and pointer["current_release_id"]:
            continue
        if _has_open_conflict(conn, binding["entity_id"], binding["site_id"]):
            report["skippedPromotion"] += 1
            continue
        revision = conn.execute(
            "SELECT state FROM content_revisions WHERE entity_id = ? AND revision = ?",
            (binding["entity_id"], binding["published_pointer"]),
        ).fetchone()
        if not revision or revision["state"] not in {"approved", "published"}:
            report["conflicts"] += _record_conflict(
                conn,
                f"pointer:{binding['entity_id']}:{binding['site_id']}:{binding['locale']}",
                binding["entity_id"],
                binding["site_id"],
                "unapproved_pointer",
                "009 published pointer targets a missing or unapproved revision",
                now,
            )
            report["skippedPromotion"] += 1
            continue
        release_id = "rel_migrated_" + secrets.token_hex(8)
        override = binding["approved_override"] or "{}"
        conn.execute(
            """
            INSERT INTO content_site_releases (
              release_id, site_id, entity_id, locale, entity_revision, published_override, slug, visible, ordering,
              media_refs, reviewed_by, reviewed_at, approved_digest, previous_release_id, publish_event, revoked, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 'migration', ?, ?, NULL, 1, 0, ?)
            """,
            (
                release_id,
                binding["site_id"],
                binding["entity_id"],
                binding["locale"],
                binding["published_pointer"],
                override,
                binding["slug"],
                binding["visible"],
                binding["ordering"],
                now,
                payload_digest({"migrated": True, "slug": binding["slug"]}),
                now,
            ),
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO content_release_pointers (site_id, entity_id, locale, current_release_id, generation, updated_at)
            VALUES (?, ?, ?, ?, 1, ?)
            """,
            (binding["site_id"], binding["entity_id"], binding["locale"], release_id, now),
        )
        report["promoted"] += 1
