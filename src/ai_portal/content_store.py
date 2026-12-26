"""Persistence for typed content entities, revisions, draft bindings, and immutable releases."""

from __future__ import annotations

import json
import secrets
import sqlite3
from typing import Any

from .content_authz import (
    CourseOfferSource,
    FacultyGrantSource,
    SourceDenied,
    SourceUnavailable,
    UnavailableFacultySource,
    UnavailableOfferSource,
    assert_faculty_grant,
    sanitize_public_payload,
)
from .content_ids import internal_entity_id, owner_scope, public_alias
from .content_types import ENTITY_STATES, payload_digest, validate_override, validate_typed_payload
from .portal_store import utcnow


class ContentConflict(RuntimeError):
    pass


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


class ContentStore:
    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        faculty_source: FacultyGrantSource | None = None,
        offer_source: CourseOfferSource | None = None,
    ):
        self.conn = conn
        self._autocommit = True
        self.faculty_source = faculty_source or UnavailableFacultySource()
        self.offer_source = offer_source or UnavailableOfferSource()
        migrate_content_scope(conn)

    def transaction(self):
        store = self

        class _Txn:
            def __enter__(self_inner):
                store._autocommit = False
                return store

            def __exit__(self_inner, exc_type, exc, tb):
                try:
                    if exc_type:
                        store.conn.rollback()
                    else:
                        store.conn.commit()
                finally:
                    store._autocommit = True
                return False

        return _Txn()

    def _write(self):
        store = self

        class _Write:
            def __enter__(self_inner):
                return store.conn

            def __exit__(self_inner, exc_type, exc, tb):
                if exc_type:
                    if store._autocommit:
                        store.conn.rollback()
                    return False
                if store._autocommit:
                    store.conn.commit()
                return False

        return _Write()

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
    ) -> dict[str, Any]:
        if stable_slug in RESERVED_SLUGS:
            raise ValueError("reserved slug")
        cleaned = validate_typed_payload(entity_type, payload, allow_verified=allow_verified)
        digest = payload_digest(cleaned)
        now = utcnow()
        if platform_template:
            tenant_id = "platform"
            organization_id = "template"
        scope = owner_scope(tenant_id, organization_id, platform_template=platform_template)
        alias = public_alias(entity_type, stable_slug)
        internal = internal_entity_id(scope, entity_type, locale, stable_slug)
        existing = self.conn.execute(
            "SELECT * FROM content_entities WHERE owner_scope = ? AND entity_type = ? AND locale = ? AND stable_slug = ?",
            (scope, entity_type, locale, stable_slug),
        ).fetchone()
        provenance = json.dumps({"source": source_owner or "portal", "digest": digest}, ensure_ascii=False)
        if existing:
            if existing["tenant_id"] != tenant_id or existing["organization_id"] != organization_id:
                raise ContentConflict("owner scope mismatch")
            if expected_generation is not None and int(existing["edit_generation"]) != int(expected_generation):
                raise ContentConflict("edit generation conflict")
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
                      entity_id, revision, edit_version, source_revision, source_digest, field_provenance,
                      typed_payload, actor, state, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?)
                    """,
                    (
                        existing["entity_id"],
                        next_revision,
                        next_generation,
                        source_revision,
                        digest,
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
                  entity_id, revision, edit_version, source_revision, source_digest, field_provenance,
                  typed_payload, actor, state, created_at
                ) VALUES (?, 1, 1, ?, ?, ?, ?, ?, 'draft', ?)
                """,
                (internal, source_revision, digest, provenance, json.dumps(cleaned, ensure_ascii=False), actor, now),
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO content_entity_aliases (alias_id, owner_scope, entity_id, created_at) VALUES (?, ?, ?, ?)",
                (alias, scope, internal, now),
            )
        return {"entityId": internal, "revision": 1, "unchanged": False, "alias": alias}

    def transition(self, entity_id: str, *, expected_edit_version: int, from_states: set[str], to_state: str) -> dict[str, Any]:
        if to_state not in ENTITY_STATES:
            raise ValueError("invalid state")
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
        now = utcnow()
        next_generation = int(entity["edit_generation"]) + 1
        with self._write():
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
        pointer = self.get_pointer(site_id, entity["entity_id"], locale)
        if not pointer or not pointer["current_release_id"]:
            raise KeyError("release not found")
        if int(pointer["generation"]) != int(expected_version) and expected_version:
            # binding edit_version remains the public CAS token for compatibility
            binding = self.get_binding(site_id, entity["entity_id"], locale)
            if not binding or int(binding["edit_version"]) != int(expected_version):
                raise ContentConflict("binding version conflict")
        now = utcnow()
        with self._write():
            self.conn.execute(
                "UPDATE content_release_pointers SET current_release_id = NULL, generation = generation + 1, updated_at = ? WHERE site_id = ? AND entity_id = ? AND locale = ?",
                (now, site_id, entity["entity_id"], locale),
            )
            self.conn.execute(
                "UPDATE content_site_bindings SET published_pointer = NULL, edit_version = edit_version + 1, updated_at = ? WHERE site_id = ? AND entity_id = ? AND locale = ?",
                (now, site_id, entity["entity_id"], locale),
            )
        return self.binding_dict(site_id, entity["entity_id"], locale)

    def withdraw_global(self, entity_id: str, *, expected_edit_version: int, confirm_impact: bool) -> dict[str, Any]:
        if not confirm_impact:
            raise ContentConflict("global withdraw requires impact confirmation")
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        result = self.transition(entity["entity_id"], expected_edit_version=expected_edit_version, from_states={"published", "approved"}, to_state="withdrawn")
        now = utcnow()
        with self._write():
            self.conn.execute(
                "UPDATE content_release_pointers SET current_release_id = NULL, generation = generation + 1, updated_at = ? WHERE entity_id = ?",
                (now, entity["entity_id"]),
            )
            self.conn.execute(
                "UPDATE content_site_releases SET revoked = 1 WHERE entity_id = ?",
                (entity["entity_id"],),
            )
            self.conn.execute(
                "UPDATE content_site_bindings SET published_pointer = NULL, updated_at = ? WHERE entity_id = ?",
                (now, entity["entity_id"]),
            )
        return result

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
        revision = self.get_revision(entity["entity_id"], pinned_revision)
        if not revision:
            raise KeyError("revision not found")
        cleaned_override = validate_override(entity["entity_type"], override)
        existing = self.get_binding(site_id, entity["entity_id"], locale)
        now = utcnow()
        refs = json.dumps(media_refs or [], ensure_ascii=False)
        if existing:
            if expected_version is not None and int(existing["edit_version"]) != int(expected_version):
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

    def publish_binding(
        self,
        site_id: str,
        entity_id: str,
        locale: str,
        *,
        expected_version: int,
        reviewer: str,
        site_tenant_id: str,
        site_organization_id: str,
    ) -> dict[str, Any]:
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        binding = self.get_binding(site_id, entity["entity_id"], locale)
        if not binding:
            raise KeyError("binding not found")
        if int(binding["edit_version"]) != int(expected_version):
            raise ContentConflict("binding version conflict")
        revision = self.get_revision(entity["entity_id"], int(binding["pinned_revision"]))
        if not revision:
            raise KeyError("revision not found")
        if entity["state"] not in {"approved", "published"} or revision["state"] not in {"approved", "published", "draft"}:
            if revision["state"] not in {"approved", "published"}:
                raise ContentConflict("revision is not approved")
        if revision["state"] not in {"approved", "published"}:
            raise ContentConflict("revision is not approved")
        if entity["entity_type"] == "faculty_profile":
            self._assert_faculty_publishable(entity, revision, site_id)
        override = json.loads(binding["draft_override"] or binding["approved_override"] or "{}")
        snapshot = {
            "revision": int(binding["pinned_revision"]),
            "override": override,
            "slug": binding["slug"],
            "visible": int(binding["visible"]),
            "ordering": int(binding["ordering"]),
            "mediaRefs": json.loads(binding["media_refs"] or "[]"),
            "locale": locale,
        }
        digest = payload_digest(snapshot)
        now = utcnow()
        release_id = "rel_" + secrets.token_hex(12)
        pointer = self.get_pointer(site_id, entity["entity_id"], locale)
        previous = pointer["current_release_id"] if pointer else None
        event = int(pointer["generation"]) + 1 if pointer else 1
        with self._write():
            self.conn.execute(
                """
                INSERT INTO content_site_releases (
                  release_id, site_id, entity_id, locale, entity_revision, published_override, slug, visible, ordering,
                  media_refs, reviewed_by, reviewed_at, approved_digest, previous_release_id, publish_event, revoked, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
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
        site_tenant_id: str,
        site_organization_id: str,
    ) -> dict[str, Any]:
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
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
        if entity["entity_type"] == "faculty_profile" and revision_row:
            self._assert_faculty_publishable(entity, revision_row, site_id)
        now = utcnow()
        with self._write():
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

    def published_bindings(self, site_id: str, locale: str, *, entity_type: str | None = None) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT r.*, e.entity_type, e.availability, e.state AS entity_state, e.archived, e.tenant_id, e.organization_id,
                   p.generation, p.current_release_id
            FROM content_release_pointers p
            JOIN content_site_releases r ON r.release_id = p.current_release_id
            JOIN content_entities e ON e.entity_id = p.entity_id
            WHERE p.site_id = ? AND p.locale = ? AND p.current_release_id IS NOT NULL
              AND r.visible = 1 AND r.revoked = 0 AND e.archived = 0 AND e.state != 'withdrawn'
            ORDER BY r.ordering, r.slug
            """,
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
        row = self.conn.execute(
            """
            SELECT r.*, e.entity_type, e.availability, e.state AS entity_state, e.archived, e.tenant_id, e.organization_id,
                   p.generation, p.current_release_id
            FROM content_release_pointers p
            JOIN content_site_releases r ON r.release_id = p.current_release_id
            JOIN content_entities e ON e.entity_id = p.entity_id
            WHERE p.site_id = ? AND p.locale = ? AND r.slug = ? AND p.current_release_id IS NOT NULL
              AND r.visible = 1 AND r.revoked = 0 AND e.archived = 0 AND e.state != 'withdrawn'
            """,
            (site_id, locale, slug),
        ).fetchone()
        return self.public_from_release(row, site_id=site_id) if row else None

    def public_from_release(self, row: sqlite3.Row | None, *, site_id: str) -> dict[str, Any] | None:
        if not row:
            return None
        revision = self.get_revision(row["entity_id"], int(row["entity_revision"]))
        if not revision:
            return None
        payload = json.loads(revision["typed_payload"])
        override = json.loads(row["published_override"] or "{}")
        payload.update({key: value for key, value in override.items() if value})
        availability = self._public_availability(row["entity_type"], payload, row["availability"])
        if row["entity_type"] == "faculty_profile":
            try:
                grant = self.faculty_source.resolve(str(payload.get("consentGrant") or ""))
                assert_faculty_grant(
                    grant,
                    tenant_id=row["tenant_id"],
                    organization_id=row["organization_id"],
                    site_id=site_id,
                    kind=str(payload.get("kind") or "human"),
                )
            except (SourceDenied, SourceUnavailable, ValueError):
                return None
        public_payload = sanitize_public_payload(payload)
        return {
            "entityId": row["entity_id"],
            "type": row["entity_type"],
            "slug": row["slug"],
            "revision": int(row["entity_revision"]),
            "releaseId": row["release_id"] if "release_id" in row.keys() else row["current_release_id"],
            "availability": availability,
            "payload": public_payload,
            "enrollOpen": False,
        }

    def public_from_binding(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        site_id = row["site_id"] if "site_id" in row.keys() else ""
        pointer = self.get_pointer(site_id, row["entity_id"], row["locale"] if "locale" in row.keys() else "zh-CN") if site_id else None
        if not pointer or not pointer["current_release_id"]:
            return None
        release = self.get_release(pointer["current_release_id"])
        if not release:
            return None
        entity = self.get_entity(row["entity_id"])
        merged = dict(release)
        if entity:
            merged["entity_type"] = entity["entity_type"]
            merged["availability"] = entity["availability"]
            merged["tenant_id"] = entity["tenant_id"]
            merged["organization_id"] = entity["organization_id"]
        return self.public_from_release(_Row(merged), site_id=site_id)

    def _public_availability(self, entity_type: str, payload: dict[str, Any], stored: str) -> str:
        if entity_type != "course":
            return stored or "planned"
        source_id = payload.get("sourceCourseId")
        if not source_id:
            return "planned"
        try:
            offer = self.offer_source.resolve_offer(str(source_id))
        except (SourceDenied, SourceUnavailable):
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
        bindings = [dict(row) for row in self.conn.execute("SELECT * FROM content_site_bindings WHERE entity_id = ?", (entity["entity_id"],))]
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
                INSERT OR REPLACE INTO content_import_receipts_v2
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


class _Row(dict):
    def keys(self):
        return dict.keys(self)


def migrate_content_scope(conn: sqlite3.Connection) -> None:
    try:
        conn.execute("SELECT owner_scope FROM content_entities LIMIT 1")
    except sqlite3.OperationalError:
        return
    rows = list(conn.execute("SELECT * FROM content_entities"))
    now = utcnow()
    for row in rows:
        scope = row["owner_scope"] or owner_scope(row["tenant_id"], row["organization_id"])
        alias = row["public_alias"] or row["entity_id"]
        target = internal_entity_id(scope, row["entity_type"], row["locale"], row["stable_slug"])
        mixed = list(
            conn.execute(
                """
                SELECT b.site_id, s.tenant_id, s.organization_id
                FROM content_site_bindings b
                LEFT JOIN sites s ON s.site_id = b.site_id
                WHERE b.entity_id = ?
                """,
                (row["entity_id"],),
            )
        )
        for binding in mixed:
            if binding["tenant_id"] and (binding["tenant_id"] != row["tenant_id"] or (binding["organization_id"] and binding["organization_id"] != row["organization_id"])):
                conn.execute(
                    "INSERT OR IGNORE INTO content_scope_conflicts (conflict_id, entity_id, detail, created_at) VALUES (?, ?, ?, ?)",
                    (f"{row['entity_id']}:{binding['site_id']}", row["entity_id"], "mixed tenant/org binding isolated", now),
                )
        conn.execute(
            "INSERT OR IGNORE INTO content_entity_aliases (alias_id, owner_scope, entity_id, created_at) VALUES (?, ?, ?, ?)",
            (alias, scope, row["entity_id"] if row["entity_id"] == target else target, now),
        )
        if row["entity_id"] == target:
            if row["owner_scope"] != scope or row["public_alias"] != alias:
                conn.execute(
                    "UPDATE content_entities SET owner_scope = ?, public_alias = ? WHERE entity_id = ?",
                    (scope, alias, row["entity_id"]),
                )
            continue
        collision = conn.execute("SELECT entity_id FROM content_entities WHERE entity_id = ?", (target,)).fetchone()
        if collision:
            conn.execute(
                "INSERT OR IGNORE INTO content_scope_conflicts (conflict_id, entity_id, detail, created_at) VALUES (?, ?, ?, ?)",
                (f"collision:{row['entity_id']}", row["entity_id"], "target id already exists; left unchanged", now),
            )
            continue
        conn.execute("UPDATE content_revisions SET entity_id = ? WHERE entity_id = ?", (target, row["entity_id"]))
        conn.execute("UPDATE content_site_bindings SET entity_id = ? WHERE entity_id = ?", (target, row["entity_id"]))
        conn.execute("UPDATE content_release_pointers SET entity_id = ? WHERE entity_id = ?", (target, row["entity_id"]))
        conn.execute("UPDATE content_site_releases SET entity_id = ? WHERE entity_id = ?", (target, row["entity_id"]))
        conn.execute(
            "UPDATE content_entities SET entity_id = ?, owner_scope = ?, public_alias = ? WHERE entity_id = ?",
            (target, scope, alias, row["entity_id"]),
        )
        conn.execute(
            "UPDATE content_entity_aliases SET entity_id = ? WHERE entity_id = ?",
            (target, row["entity_id"]),
        )
    # Promote already published 009 pointers into immutable releases once.
    published = list(conn.execute("SELECT * FROM content_site_bindings WHERE published_pointer IS NOT NULL"))
    for binding in published:
        pointer = conn.execute(
            "SELECT current_release_id FROM content_release_pointers WHERE site_id = ? AND entity_id = ? AND locale = ?",
            (binding["site_id"], binding["entity_id"], binding["locale"]),
        ).fetchone()
        if pointer and pointer["current_release_id"]:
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
    conn.commit()
