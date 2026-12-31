"""Portal-owned showcase listings. Source works stay in the origin product."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from .audit import write_audit
from .content_schema import ID_RE
from .portal_store import utcnow
from .legacy_writer_guard import LegacyWriterError, writer_mode_for_scope, LEGACY
from .sanitize import sanitize_text
from .showcase_source import PublishableProjection

LISTING_STATES = {"draft", "in_review", "approved", "published", "withdrawn", "rejected"}
CATEGORIES = {"software", "hardware", "design", "research", "content"}


class ShowcaseConflict(RuntimeError):
    pass


class ShowcaseStore:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def _assert_writer(self, site_id: str) -> None:
        # Showcase listings have no locale: any non-legacy locale freezes normal
        # mutations for this site only. Safety withdrawals are separate.
        if writer_mode_for_scope(self.conn, site_id) != LEGACY:
            raise LegacyWriterError("legacy_writer_disabled_in_unified_mode", 409)

    def get(self, listing_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM showcase_listings WHERE listing_id = ?", (listing_id,)).fetchone()

    def get_by_slug(self, site_id: str, slug: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM showcase_listings WHERE site_id = ? AND slug = ?",
            (site_id, slug),
        ).fetchone()

    def list_for_site(self, site_id: str, *, states: tuple[str, ...] | None = None) -> list[sqlite3.Row]:
        if states:
            placeholders = ",".join("?" for _ in states)
            return list(
                self.conn.execute(
                    f"SELECT * FROM showcase_listings WHERE site_id = ? AND state IN ({placeholders}) ORDER BY featured DESC, sort_order ASC, published_at DESC",
                    (site_id, *states),
                )
            )
        return list(
            self.conn.execute(
                "SELECT * FROM showcase_listings WHERE site_id = ? ORDER BY updated_at DESC",
                (site_id,),
            )
        )

    def list_for_author(self, subject_id: str) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM showcase_listings WHERE author_subject_id = ? ORDER BY updated_at DESC",
                (subject_id,),
            )
        )

    def create_draft(
        self,
        *,
        site_id: str,
        tenant_id: str,
        organization_id: str,
        slug: str,
        projection: PublishableProjection,
        author_subject_id: str,
        created_by: str,
        title: str | None = None,
        summary: str | None = None,
        audit: dict[str, Any] | None = None,
    ) -> sqlite3.Row:
        if not ID_RE.fullmatch(slug):
            raise ValueError("invalid slug")
        category = projection.category if projection.category in CATEGORIES else "content"
        now = utcnow()
        listing_id = str(uuid.uuid4())
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self._assert_writer(site_id)
            self.conn.execute(
                """
                INSERT INTO showcase_listings (
                  listing_id, site_id, tenant_id, organization_id, slug, state, title, summary, category,
                  owner_product, work_id, revision_id, digest, grant_ref, grant_version, author_subject_id,
                  public_profile_slug, institution_display_name, review_kind, preview_media_id, preview_alt,
                  creators_json, featured, sort_order, edit_version, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 1, ?, ?, ?)
                """,
                (
                    listing_id,
                    site_id,
                    tenant_id,
                    organization_id,
                    slug,
                    sanitize_text(title or projection.title, max_length=120),
                    sanitize_text(summary or projection.summary, max_length=400),
                    category,
                    projection.owner_product,
                    projection.work_id,
                    projection.revision_id,
                    projection.digest,
                    projection.grant_ref,
                    projection.grant_version,
                    author_subject_id,
                    projection.public_profile_slug,
                    projection.institution_display_name,
                    projection.review_kind,
                    projection.preview_media_id,
                    projection.preview_alt,
                    json.dumps(projection.creators, ensure_ascii=False),
                    created_by,
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            # A failed INSERT must release its implicit transaction before lookups/other writers.
            self.conn.rollback()
            if "showcase_source_grant_revoked" in str(exc):
                raise ShowcaseConflict("source grant revoked") from exc
            existing = self.conn.execute(
                """
                SELECT * FROM showcase_listings
                WHERE site_id = ? AND owner_product = ? AND work_id = ? AND revision_id = ?
                """,
                (site_id, projection.owner_product, projection.work_id, projection.revision_id),
            ).fetchone()
            if existing:
                if existing["state"] == "withdrawn":
                    raise ShowcaseConflict("withdrawn listing cannot be recreated") from exc
                return existing
            raise ShowcaseConflict("slug already used") from exc
        except Exception:
            self.conn.rollback()
            raise
        try:
            if audit:
                audit_payload = dict(audit)
                if not audit_payload.get("resource"):
                    audit_payload["resource"] = listing_id
                write_audit(self.conn, commit=False, **audit_payload)
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        row = self.get(listing_id)
        assert row is not None
        return row

    def update_listing(
        self,
        listing_id: str,
        *,
        expected_version: int,
        title: str,
        summary: str,
        category: str,
        audit: dict[str, Any] | None = None,
    ) -> sqlite3.Row:
        """Edit author-owned presentation metadata before submission or after rejection.

        Source identity, revision, digest, grant reference and state are never
        changed here. A published row stays pinned to its reviewed revision and
        must go through a new listing/revision for any textual change.
        """
        clean_title = sanitize_text(str(title or ""), max_length=120)
        if not clean_title:
            raise ValueError("title required")
        clean_summary = sanitize_text(str(summary or ""), max_length=400)
        if category not in CATEGORIES:
            raise ValueError("invalid category")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.get(listing_id)
            if not row:
                raise KeyError("listing not found")
            self._assert_writer(row["site_id"])
            if row["state"] not in {"draft", "rejected"}:
                raise ShowcaseConflict("listing not editable")
            if int(row["edit_version"]) != expected_version:
                raise ShowcaseConflict("stale listing")
            now = utcnow()
            cursor = self.conn.execute(
                """
                UPDATE showcase_listings
                SET title = ?, summary = ?, category = ?, edit_version = edit_version + 1, updated_at = ?
                WHERE listing_id = ? AND edit_version = ? AND state IN ('draft', 'rejected')
                """,
                (clean_title, clean_summary, category, now, listing_id, expected_version),
            )
            if cursor.rowcount != 1:
                raise ShowcaseConflict("stale listing")
            updated = self.get(listing_id)
            assert updated is not None
            if audit:
                write_audit(self.conn, commit=False, **audit)
            self.conn.commit()
            return updated
        except Exception:
            self.conn.rollback()
            raise

    def transition(
        self,
        listing_id: str,
        *,
        expected_version: int,
        from_states: set[str],
        to_state: str,
        review_note: str | None = None,
        published: bool = False,
        audit: dict[str, Any] | None = None,
    ) -> sqlite3.Row:
        if to_state not in LISTING_STATES:
            raise ValueError("invalid state")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.get(listing_id)
            if not row:
                raise KeyError("listing not found")
            if to_state == "withdrawn" and row["state"] == "withdrawn":
                if audit:
                    write_audit(self.conn, commit=False, **audit)
                self.conn.commit()
                return row
            if to_state != "withdrawn":
                self._assert_writer(row["site_id"])
            if int(row["edit_version"]) != expected_version:
                raise ShowcaseConflict("stale listing")
            if row["state"] not in from_states:
                raise ShowcaseConflict("invalid transition")
            now = utcnow()
            published_at = now if published else row["published_at"]
            if to_state == "withdrawn":
                published_at = None
            cursor = self.conn.execute(
                """
                UPDATE showcase_listings
                SET state = ?, review_note = ?, edit_version = edit_version + 1, updated_at = ?, published_at = ?
                WHERE listing_id = ? AND edit_version = ?
                """,
                (to_state, review_note, now, published_at, listing_id, expected_version),
            )
            if cursor.rowcount != 1:
                raise ShowcaseConflict("stale listing")
            updated = self.get(listing_id)
            assert updated is not None
            if audit:
                write_audit(self.conn, commit=False, **audit)
            self.conn.commit()
            return updated
        except sqlite3.IntegrityError as exc:
            self.conn.rollback()
            if "showcase_source_grant_revoked" in str(exc):
                raise ShowcaseConflict("source grant revoked") from exc
            raise
        except Exception:
            self.conn.rollback()
            raise

    def public_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        creators = json.loads(row["creators_json"] or "[]")
        safe_creators = []
        for item in creators:
            if not isinstance(item, dict):
                continue
            safe_creators.append(
                {
                    "display_name": item.get("display_name") or "",
                    "profile_slug": item.get("profile_slug") or "",
                    "role": item.get("role") or "",
                }
            )
        preview = None
        if row["preview_media_id"]:
            preview = {"media_id": row["preview_media_id"], "alt": row["preview_alt"] or "作品预览"}
        return {
            "schema_version": "innovation.showcase-public/v1",
            "slug": row["slug"],
            "title": row["title"],
            "summary": row["summary"],
            "category": row["category"],
            "creators": safe_creators,
            "preview": preview,
            "review_kind": row["review_kind"],
            "institution_display_name": row["institution_display_name"],
            "published_at": row["published_at"],
            "commercial_availability": "not_for_sale",
            "profile_slug": row["public_profile_slug"],
        }

    def admin_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        payload = self.public_dict(row)
        payload.update(
            {
                "listingId": row["listing_id"],
                "siteId": row["site_id"],
                "state": row["state"],
                "editVersion": row["edit_version"],
                "reviewNote": row["review_note"],
                "ownerProduct": row["owner_product"],
                "workId": row["work_id"],
                "revisionId": row["revision_id"],
                "digest": row["digest"],
                "grantRef": row["grant_ref"],
                "grantVersion": row["grant_version"],
                "authorSubjectId": row["author_subject_id"],
                "featured": bool(row["featured"]),
                "sortOrder": row["sort_order"],
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"],
                "publishedAt": row["published_at"],
            }
        )
        return payload
