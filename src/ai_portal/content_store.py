"""Persistence for typed content entities, revisions, and site bindings."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .content_types import ENTITY_STATES, payload_digest, validate_override, validate_typed_payload
from .portal_store import utcnow


class ContentConflict(RuntimeError):
    pass


class ContentStore:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._autocommit = True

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
        return self.conn.execute("SELECT * FROM content_entities WHERE entity_id = ?", (entity_id,)).fetchone()

    def get_revision(self, entity_id: str, revision: int) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM content_revisions WHERE entity_id = ? AND revision = ?",
            (entity_id, revision),
        ).fetchone()

    def list_entities(
        self,
        *,
        entity_type: str | None = None,
        tenant_id: str | None = None,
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
            haystack = f"{row['entity_id']} {row['stable_slug']} {revision['typed_payload'] if revision else ''}".lower()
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
    ) -> dict[str, Any]:
        cleaned = validate_typed_payload(entity_type, payload)
        digest = payload_digest(cleaned)
        now = utcnow()
        existing = self.get_entity(entity_id)
        provenance = json.dumps({"source": source_owner or "portal", "digest": digest}, ensure_ascii=False)
        if existing:
            if import_hash and existing["import_hash"] == import_hash:
                return {"entityId": entity_id, "revision": int(existing["current_revision"]), "unchanged": True}
            current = self.get_revision(entity_id, int(existing["current_revision"]))
            if current and current["source_digest"] == digest and current["state"] in {"draft", "submitted", "approved", "published"}:
                if import_hash:
                    with self._write():
                        self.conn.execute(
                            "UPDATE content_entities SET import_hash = ?, updated_at = ? WHERE entity_id = ?",
                            (import_hash, now, entity_id),
                        )
                return {"entityId": entity_id, "revision": int(existing["current_revision"]), "unchanged": True}
            next_revision = int(existing["current_revision"]) + 1
            with self._write():
                self.conn.execute(
                    """
                    INSERT INTO content_revisions (
                      entity_id, revision, edit_version, source_revision, source_digest, field_provenance,
                      typed_payload, actor, state, created_at
                    ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, 'draft', ?)
                    """,
                    (entity_id, next_revision, source_revision, digest, provenance, json.dumps(cleaned, ensure_ascii=False), actor, now),
                )
                self.conn.execute(
                    """
                    UPDATE content_entities
                    SET current_revision = ?, state = 'draft', availability = ?, import_hash = ?, updated_at = ?, archived = 0
                    WHERE entity_id = ?
                    """,
                    (next_revision, availability, import_hash, now, entity_id),
                )
            return {"entityId": entity_id, "revision": next_revision, "unchanged": False}
        with self._write():
            self.conn.execute(
                """
                INSERT INTO content_entities (
                  entity_id, entity_type, tenant_id, organization_id, locale, stable_slug, source_owner, source_id,
                  current_revision, state, availability, archived, import_hash, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 'draft', ?, 0, ?, ?, ?)
                """,
                (
                    entity_id,
                    entity_type,
                    tenant_id,
                    organization_id,
                    locale,
                    stable_slug,
                    source_owner,
                    source_id,
                    availability,
                    import_hash,
                    now,
                    now,
                ),
            )
            self.conn.execute(
                """
                INSERT INTO content_revisions (
                  entity_id, revision, edit_version, source_revision, source_digest, field_provenance,
                  typed_payload, actor, state, created_at
                ) VALUES (?, 1, 1, ?, ?, ?, ?, ?, 'draft', ?)
                """,
                (entity_id, source_revision, digest, provenance, json.dumps(cleaned, ensure_ascii=False), actor, now),
            )
        return {"entityId": entity_id, "revision": 1, "unchanged": False}

    def transition(self, entity_id: str, *, expected_edit_version: int, from_states: set[str], to_state: str) -> dict[str, Any]:
        if to_state not in ENTITY_STATES:
            raise ValueError("invalid state")
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        revision = self.get_revision(entity_id, int(entity["current_revision"]))
        if not revision:
            raise KeyError("revision not found")
        if revision["state"] not in from_states:
            raise ContentConflict("revision state conflict")
        if int(revision["edit_version"]) != int(expected_edit_version):
            raise ContentConflict("edit version conflict")
        now = utcnow()
        with self._write():
            self.conn.execute(
                "UPDATE content_revisions SET state = ?, edit_version = edit_version + 1 WHERE entity_id = ? AND revision = ?",
                (to_state, entity_id, revision["revision"]),
            )
            archived = 1 if to_state == "archived" else 0
            self.conn.execute(
                "UPDATE content_entities SET state = ?, archived = ?, updated_at = ? WHERE entity_id = ?",
                (to_state, archived, now, entity_id),
            )
            if to_state in {"withdrawn", "archived"}:
                self.conn.execute(
                    "UPDATE content_site_bindings SET published_pointer = NULL, updated_at = ? WHERE entity_id = ?",
                    (now, entity_id),
                )
        return self.admin_dict(entity_id)

    def get_binding(self, site_id: str, entity_id: str, locale: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM content_site_bindings WHERE site_id = ? AND entity_id = ? AND locale = ?",
            (site_id, entity_id, locale),
        ).fetchone()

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
    ) -> dict[str, Any]:
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        revision = self.get_revision(entity_id, pinned_revision)
        if not revision:
            raise KeyError("revision not found")
        cleaned_override = validate_override(entity["entity_type"], override)
        existing = self.conn.execute(
            "SELECT * FROM content_site_bindings WHERE site_id = ? AND entity_id = ? AND locale = ?",
            (site_id, entity_id, locale),
        ).fetchone()
        now = utcnow()
        if existing:
            if expected_version is not None and int(existing["edit_version"]) != int(expected_version):
                raise ContentConflict("binding version conflict")
            with self._write():
                self.conn.execute(
                    """
                    UPDATE content_site_bindings
                    SET pinned_revision = ?, approved_override = ?, visible = ?, ordering = ?, slug = ?,
                        edit_version = edit_version + 1, updated_at = ?
                    WHERE site_id = ? AND entity_id = ? AND locale = ?
                    """,
                    (
                        pinned_revision,
                        json.dumps(cleaned_override, ensure_ascii=False),
                        1 if visible else 0,
                        ordering,
                        slug,
                        now,
                        site_id,
                        entity_id,
                        locale,
                    ),
                )
        else:
            with self._write():
                self.conn.execute(
                    """
                    INSERT INTO content_site_bindings (
                      site_id, entity_id, locale, pinned_revision, published_pointer, approved_override,
                      visible, ordering, slug, edit_version, updated_at
                    ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        site_id,
                        entity_id,
                        locale,
                        pinned_revision,
                        json.dumps(cleaned_override, ensure_ascii=False),
                        1 if visible else 0,
                        ordering,
                        slug,
                        now,
                    ),
                )
        return self.binding_dict(site_id, entity_id, locale)

    def publish_binding(self, site_id: str, entity_id: str, locale: str, *, expected_version: int) -> dict[str, Any]:
        binding = self.conn.execute(
            "SELECT * FROM content_site_bindings WHERE site_id = ? AND entity_id = ? AND locale = ?",
            (site_id, entity_id, locale),
        ).fetchone()
        if not binding:
            raise KeyError("binding not found")
        if int(binding["edit_version"]) != int(expected_version):
            raise ContentConflict("binding version conflict")
        entity = self.get_entity(entity_id)
        revision = self.get_revision(entity_id, int(binding["pinned_revision"]))
        if not entity or not revision:
            raise KeyError("revision not found")
        if entity["state"] not in {"approved", "published"} or revision["state"] not in {"approved", "published"}:
            raise ContentConflict("revision is not approved")
        if entity["entity_type"] == "faculty_profile":
            payload = json.loads(revision["typed_payload"])
            if payload.get("kind") == "human" and not payload.get("consentGrant"):
                raise ContentConflict("faculty consent required")
        with self._write():
            self.conn.execute(
                """
                UPDATE content_site_bindings
                SET published_pointer = pinned_revision, edit_version = edit_version + 1, updated_at = ?
                WHERE site_id = ? AND entity_id = ? AND locale = ?
                """,
                (utcnow(), site_id, entity_id, locale),
            )
            self.conn.execute(
                "UPDATE content_entities SET state = 'published', updated_at = ? WHERE entity_id = ?",
                (utcnow(), entity_id),
            )
            self.conn.execute(
                "UPDATE content_revisions SET state = 'published' WHERE entity_id = ? AND revision = ?",
                (entity_id, binding["pinned_revision"]),
            )
        return self.binding_dict(site_id, entity_id, locale)

    def rollback_binding(self, site_id: str, entity_id: str, locale: str, *, revision: int, expected_version: int) -> dict[str, Any]:
        binding = self.conn.execute(
            "SELECT * FROM content_site_bindings WHERE site_id = ? AND entity_id = ? AND locale = ?",
            (site_id, entity_id, locale),
        ).fetchone()
        if not binding:
            raise KeyError("binding not found")
        if int(binding["edit_version"]) != int(expected_version):
            raise ContentConflict("binding version conflict")
        target = self.get_revision(entity_id, revision)
        if not target or target["state"] not in {"approved", "published"}:
            raise ContentConflict("rollback revision is not publishable")
        with self._write():
            self.conn.execute(
                """
                UPDATE content_site_bindings
                SET pinned_revision = ?, published_pointer = ?, edit_version = edit_version + 1, updated_at = ?
                WHERE site_id = ? AND entity_id = ? AND locale = ?
                """,
                (revision, revision, utcnow(), site_id, entity_id, locale),
            )
        return self.binding_dict(site_id, entity_id, locale)

    def published_bindings(self, site_id: str, locale: str, *, entity_type: str | None = None) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT b.*, e.entity_type, e.availability, e.state AS entity_state, e.archived
            FROM content_site_bindings b
            JOIN content_entities e ON e.entity_id = b.entity_id
            WHERE b.site_id = ? AND b.locale = ? AND b.visible = 1 AND b.published_pointer IS NOT NULL AND e.archived = 0
            ORDER BY b.ordering, b.slug
            """,
            (site_id, locale),
        ).fetchall()
        items = []
        for row in rows:
            if entity_type and row["entity_type"] != entity_type:
                continue
            item = self.public_from_binding(row)
            if item:
                items.append(item)
        return items

    def published_by_slug(self, site_id: str, locale: str, slug: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT b.*, e.entity_type, e.availability, e.state AS entity_state, e.archived
            FROM content_site_bindings b
            JOIN content_entities e ON e.entity_id = b.entity_id
            WHERE b.site_id = ? AND b.locale = ? AND b.slug = ? AND b.visible = 1 AND b.published_pointer IS NOT NULL AND e.archived = 0
            """,
            (site_id, locale, slug),
        ).fetchone()
        return self.public_from_binding(row) if row else None

    def public_from_binding(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        revision = self.get_revision(row["entity_id"], int(row["published_pointer"]))
        if not revision:
            return None
        payload = json.loads(revision["typed_payload"])
        override = json.loads(row["approved_override"] or "{}")
        payload.update({key: value for key, value in override.items() if value})
        if row["entity_type"] == "faculty_profile":
            if payload.get("expiry") and payload["expiry"] < utcnow()[:10]:
                return None
        return {
            "entityId": row["entity_id"],
            "type": row["entity_type"],
            "slug": row["slug"],
            "revision": int(row["published_pointer"]),
            "availability": row["availability"],
            "payload": payload,
        }

    def admin_dict(self, entity_id: str) -> dict[str, Any]:
        entity = self.get_entity(entity_id)
        if not entity:
            raise KeyError("entity not found")
        revision = self.get_revision(entity_id, int(entity["current_revision"]))
        bindings = [
            dict(row)
            for row in self.conn.execute("SELECT * FROM content_site_bindings WHERE entity_id = ?", (entity_id,))
        ]
        return {
            "entityId": entity["entity_id"],
            "type": entity["entity_type"],
            "tenantId": entity["tenant_id"],
            "organizationId": entity["organization_id"],
            "locale": entity["locale"],
            "slug": entity["stable_slug"],
            "revision": int(entity["current_revision"]),
            "editVersion": int(revision["edit_version"]) if revision else 1,
            "state": entity["state"],
            "availability": entity["availability"],
            "archived": bool(entity["archived"]),
            "payload": json.loads(revision["typed_payload"]) if revision else {},
            "digest": revision["source_digest"] if revision else None,
            "bindings": bindings,
        }

    def binding_dict(self, site_id: str, entity_id: str, locale: str) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT * FROM content_site_bindings WHERE site_id = ? AND entity_id = ? AND locale = ?",
            (site_id, entity_id, locale),
        ).fetchone()
        if not row:
            raise KeyError("binding not found")
        return dict(row)

    def save_import_receipt(self, key: str, dry_run_hash: str, site_id: str, actor: str, result: dict[str, Any]) -> None:
        with self._write():
            self.conn.execute(
                """
                INSERT OR REPLACE INTO content_import_receipts (idempotency_key, dry_run_hash, site_id, actor, result_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (key, dry_run_hash, site_id, actor, json.dumps(result, ensure_ascii=False), utcnow()),
            )

    def get_import_receipt(self, key: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM content_import_receipts WHERE idempotency_key = ?", (key,)).fetchone()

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
