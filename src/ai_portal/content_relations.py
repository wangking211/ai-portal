"""Derived content relation index (AP-PORTAL-006A/R3 P0).

Extracts outgoing references from typed content payloads into ``content_relations``
so backlinks and unpublish/revocation impact can be queried without full-table scans.
The table is a rebuildable projection of current content revisions; no source data is
stored or copied here.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any


def _str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def extract_relations(entity_type: str, payload: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Return ordered unique (relation_type, target_type, to_ref) tuples."""
    if not isinstance(payload, dict):
        return []
    relations: list[tuple[str, str, str]] = []

    def add(relation_type: str, target_type: str, refs: Any) -> None:
        for ref in _str_list(refs):
            relations.append((relation_type, target_type, ref))

    if entity_type == "course":
        add("teacherRefs", "faculty_profile", payload.get("teacherRefs"))
        add("relatedProgramRefs", "program", payload.get("relatedProgramRefs"))
        add("projectRefs", "project_template", payload.get("projectRefs"))
    elif entity_type == "program":
        add("courseRefs", "course", payload.get("courseRefs"))
        for stage in payload.get("stages") or []:
            if isinstance(stage, dict):
                add("courseRefs", "course", stage.get("courseRefs"))
        add("projectRefs", "project_template", payload.get("projectRefs"))
        add("facultyRoleRefs", "faculty_role", payload.get("facultyRoleRefs"))
    elif entity_type == "project_template":
        add("courseRefs", "course", payload.get("courseRefs"))
        add("programRefs", "program", payload.get("programRefs"))
    elif entity_type == "faculty_profile":
        add("roleRefs", "faculty_role", payload.get("roleRefs"))
        add("courseRefs", "course", payload.get("courseRefs"))
    elif entity_type == "consult_rule":
        refs: list[str] = []
        for item in payload.get("publishedEntityRefs") or []:
            if isinstance(item, str) and item.strip():
                refs.append(item.strip())
            elif isinstance(item, dict) and isinstance(item.get("entityId"), str) and item["entityId"].strip():
                refs.append(item["entityId"].strip())
        add("publishedEntityRefs", "entity", refs)
    elif entity_type == "article":
        for block in payload.get("blocks") or []:
            if isinstance(block, dict) and block.get("kind") == "content_ref" and isinstance(block.get("data"), dict):
                data = block["data"]
                entity_id = data.get("entityId")
                expected_kind = data.get("expectedKind")
                if isinstance(entity_id, str) and entity_id.strip() and isinstance(expected_kind, str) and expected_kind.strip():
                    relations.append((f"block:{block.get('id') or 'ref'}", expected_kind, entity_id.strip()))
    seen: set[tuple[str, str, str]] = set()
    unique: list[tuple[str, str, str]] = []
    for relation in relations:
        if relation not in seen:
            seen.add(relation)
            unique.append(relation)
    return unique


def resolve_target(conn: sqlite3.Connection, owner_scope: str, target_type: str, to_ref: str) -> str | None:
    """Resolve a reference deterministically within the source owner scope (+ shared platform template).

    Never matches another tenant/org and never uses LIMIT 1 to pick randomly among ambiguous matches.
    """
    if target_type == "entity":
        row = conn.execute(
            "SELECT entity_id, owner_scope FROM content_entities WHERE entity_id = ?",
            (to_ref,),
        ).fetchone()
        if not row:
            return None
        if row["owner_scope"] not in {owner_scope, "platform:template"}:
            return None
        return row["entity_id"]
    rows = conn.execute(
        """
        SELECT e.entity_id, e.owner_scope FROM content_entities e
        JOIN content_revisions r ON r.entity_id = e.entity_id AND r.revision = e.current_revision
        WHERE e.entity_type = ? AND e.owner_scope IN (?, 'platform:template')
          AND (
            lower(e.stable_slug) = lower(?)
            OR json_extract(r.typed_payload, '$.id') = ?
          )
        ORDER BY e.entity_id
        """,
        (target_type, owner_scope, to_ref, to_ref),
    ).fetchall()
    same_scope = [row["entity_id"] for row in rows if row["owner_scope"] == owner_scope]
    if len(same_scope) == 1:
        return same_scope[0]
    if len(same_scope) > 1:
        return None
    templates = [row["entity_id"] for row in rows if row["owner_scope"] == "platform:template"]
    if len(templates) == 1:
        return templates[0]
    return None


def sync_relations(
    conn: sqlite3.Connection,
    *,
    entity_id: str,
    entity_type: str,
    payload: dict[str, Any],
    owner_scope: str,
    revision: int,
    now: str,
) -> int:
    try:
        conn.execute("DELETE FROM content_relations WHERE from_entity_id = ?", (entity_id,))
    except sqlite3.OperationalError:
        # Legacy 009-era fixtures may run ContentStore before migration 015; relation index is optional there.
        return 0
    rows = extract_relations(entity_type, payload)
    for relation_type, target_type, to_ref in rows:
        to_entity_id = resolve_target(conn, owner_scope, target_type, to_ref)
        conn.execute(
            """
            INSERT OR REPLACE INTO content_relations
              (from_entity_id, relation_type, target_type, to_ref, to_entity_id, owner_scope, revision, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (entity_id, relation_type, target_type, to_ref, to_entity_id, owner_scope, int(revision), now),
        )
    return len(rows)


def rebuild_relations(conn: sqlite3.Connection, *, now: str | None = None) -> int:
    from .portal_store import utcnow

    stamp = now or utcnow()
    rows = conn.execute(
        """
        SELECT e.entity_id, e.entity_type, e.owner_scope, e.current_revision, r.typed_payload
        FROM content_entities e
        JOIN content_revisions r ON r.entity_id = e.entity_id AND r.revision = e.current_revision
        ORDER BY e.created_at, e.entity_id
        """
    ).fetchall()
    conn.execute("DELETE FROM content_relations")
    total = 0
    for row in rows:
        try:
            payload = json.loads(row["typed_payload"] or "{}")
        except (TypeError, ValueError):
            payload = {}
        total += sync_relations(
            conn,
            entity_id=row["entity_id"],
            entity_type=row["entity_type"],
            payload=payload,
            owner_scope=row["owner_scope"],
            revision=int(row["current_revision"]),
            now=stamp,
        )
    return total


def _entity_title(payload: dict[str, Any], slug: str) -> str:
    return str(payload.get("title") or payload.get("name") or payload.get("publicDisplayName") or payload.get("question") or slug)


def _scope_allowed(owner_scope: str, allowed: set[str] | None) -> bool:
    if allowed is None:
        return True
    return owner_scope in allowed or owner_scope == "platform:template"


def related_entities(
    conn: sqlite3.Connection,
    entity_id: str,
    entity_type: str,
    payload: dict[str, Any],
    *,
    allowed_owner_scopes: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Return outgoing/incoming relation items filtered by the viewer's owner scopes.

    ``None`` means unrestricted (platform admin); otherwise only entities in allowed
    tenant/org scopes (and shared platform templates) are resolved or shown. Incoming
    links rely on the revision-bound ``to_entity_id`` and never match another scope's
    same slug/business id.
    """
    related: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    outgoing = conn.execute(
        "SELECT relation_type, target_type, to_ref, to_entity_id FROM content_relations WHERE from_entity_id = ? ORDER BY relation_type, to_ref",
        (entity_id,),
    ).fetchall()
    for row in outgoing:
        target = None
        hidden_target = False
        if row["to_entity_id"]:
            target = conn.execute(
                """
                SELECT e.entity_id, e.entity_type, e.stable_slug, e.owner_scope, r.typed_payload
                FROM content_entities e JOIN content_revisions r ON r.entity_id = e.entity_id AND r.revision = e.current_revision
                WHERE e.entity_id = ?
                """,
                (row["to_entity_id"],),
            ).fetchone()
            if target and not _scope_allowed(target["owner_scope"], allowed_owner_scopes):
                hidden_target = True
                target = None
        if hidden_target:
            continue
        if target:
            try:
                target_payload = json.loads(target["typed_payload"] or "{}")
            except (TypeError, ValueError):
                target_payload = {}
            key = ("out", target["entity_id"])
            if key not in seen:
                seen.add(key)
                related.append(
                    {
                        "entityId": target["entity_id"],
                        "type": target["entity_type"],
                        "title": _entity_title(target_payload, target["stable_slug"]),
                        "slug": target["stable_slug"],
                        "relation": f"references:{row['relation_type']}",
                    }
                )
        else:
            key = ("out-ref", f"{row['relation_type']}:{row['to_ref']}")
            if key not in seen:
                seen.add(key)
                related.append(
                    {
                        "entityId": row["to_ref"],
                        "type": row["target_type"],
                        "title": row["to_ref"],
                        "relation": f"unresolved:{row['relation_type']}",
                        "unresolved": True,
                    }
                )
    incoming = conn.execute(
        """
        SELECT DISTINCT r.from_entity_id, r.relation_type
        FROM content_relations r
        WHERE r.from_entity_id != ?
          AND r.target_type IN (?, 'entity')
          AND r.to_entity_id = ?
        ORDER BY r.from_entity_id
        """,
        (entity_id, entity_type, entity_id),
    ).fetchall()
    for row in incoming:
        source = conn.execute(
            """
            SELECT e.entity_id, e.entity_type, e.stable_slug, e.owner_scope, r.typed_payload
            FROM content_entities e JOIN content_revisions r ON r.entity_id = e.entity_id AND r.revision = e.current_revision
            WHERE e.entity_id = ?
            """,
            (row["from_entity_id"],),
        ).fetchone()
        if not source or not _scope_allowed(source["owner_scope"], allowed_owner_scopes):
            continue
        try:
            source_payload = json.loads(source["typed_payload"] or "{}")
        except (TypeError, ValueError):
            source_payload = {}
        key = ("in", source["entity_id"])
        if key not in seen:
            seen.add(key)
            related.append(
                {
                    "entityId": source["entity_id"],
                    "type": source["entity_type"],
                    "title": _entity_title(source_payload, source["stable_slug"]),
                    "slug": source["stable_slug"],
                    "relation": f"referencedBy:{row['relation_type']}",
                }
            )
    return related


def relation_impact(
    conn: sqlite3.Connection,
    entity_id: str,
    entity_type: str,
    payload: dict[str, Any],
    *,
    allowed_owner_scopes: set[str] | None = None,
) -> dict[str, Any]:
    """Summarize unresolved outgoing refs and incoming dependents for editorial review."""
    items = related_entities(conn, entity_id, entity_type, payload, allowed_owner_scopes=allowed_owner_scopes)
    return {
        "entityId": entity_id,
        "unresolvedOutgoing": [item for item in items if item.get("unresolved")],
        "incoming": [item for item in items if str(item.get("relation", "")).startswith("referencedBy:")],
        "outgoing": [item for item in items if str(item.get("relation", "")).startswith("references:")],
    }
