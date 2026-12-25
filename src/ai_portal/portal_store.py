from __future__ import annotations

import json
import secrets
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from .content_schema import normalize_route, validate_blocks, validate_locale, validate_seo
from .hosts import HostBinding


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class PortalStore:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def binding_for_host(self, host: str) -> HostBinding | None:
        row = self.conn.execute(
            """
            SELECT d.host, d.site_id, d.surface, s.tenant_id, s.locale, s.theme, s.status, s.canonical_base
            FROM site_domains d
            JOIN sites s ON s.site_id = d.site_id
            WHERE d.host = ? AND s.status = 'active'
            """,
            (host,),
        ).fetchone()
        if not row:
            return None
        return HostBinding(
            host=row["host"],
            site_id=row["site_id"],
            surface=row["surface"],
            tenant_id=row["tenant_id"],
            locale=row["locale"],
            theme=row["theme"],
            canonical_base=row["canonical_base"],
        )

    def published_site(self, site_id: str, locale: str) -> dict[str, Any] | None:
        pointer = self.conn.execute(
            "SELECT version FROM published_pointers WHERE site_id = ? AND locale = ?",
            (site_id, locale),
        ).fetchone()
        if not pointer:
            return None
        revision = self.conn.execute(
            """
            SELECT * FROM site_revisions
            WHERE site_id = ? AND locale = ? AND version = ? AND state = 'published'
            """,
            (site_id, locale, pointer["version"]),
        ).fetchone()
        if not revision:
            return None
        pages = self.conn.execute(
            "SELECT route, seo, blocks FROM page_revisions WHERE site_id = ? AND locale = ? AND revision = ?",
            (site_id, locale, pointer["version"]),
        ).fetchall()
        config = json.loads(revision["configuration"])
        return {
            "siteId": site_id,
            "tenantId": config.get("tenantId"),
            "locale": locale,
            "theme": config.get("theme"),
            "navigation": config.get("navigation") or [],
            "brand": config.get("brand"),
            "icp": config.get("icp"),
            "revision": pointer["version"],
            "pages": {
                page["route"]: {"seo": json.loads(page["seo"]), "blocks": json.loads(page["blocks"])}
                for page in pages
            },
        }

    def draft_site(self, site_id: str, locale: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT * FROM site_revisions
            WHERE site_id = ? AND locale = ? AND state = 'draft'
            ORDER BY version DESC LIMIT 1
            """,
            (site_id, locale),
        ).fetchone()
        if not row:
            reviewing = self.conn.execute(
                """
                SELECT * FROM site_revisions
                WHERE site_id = ? AND locale = ? AND state = 'in_review'
                ORDER BY version DESC LIMIT 1
                """,
                (site_id, locale),
            ).fetchone()
            if reviewing:
                return self.revision_site(site_id, locale, int(reviewing["version"]))
            return None
        return self.revision_site(site_id, locale, int(row["version"]))

    def revision_site(self, site_id: str, locale: str, revision: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT * FROM site_revisions
            WHERE site_id = ? AND locale = ? AND version = ?
            """,
            (site_id, locale, revision),
        ).fetchone()
        if not row:
            return None
        pages = self.conn.execute(
            "SELECT route, seo, blocks FROM page_revisions WHERE site_id = ? AND locale = ? AND revision = ?",
            (site_id, locale, revision),
        ).fetchall()
        config = json.loads(row["configuration"])
        return {
            "siteId": site_id,
            "locale": locale,
            "theme": config.get("theme"),
            "navigation": config.get("navigation") or [],
            "brand": config.get("brand"),
            "revision": row["version"],
            "editVersion": int(row["edit_version"]) if "edit_version" in row.keys() and row["edit_version"] is not None else 1,
            "state": row["state"],
            "reviewNote": row["review_note"] if "review_note" in row.keys() else None,
            "pages": {
                page["route"]: {"seo": json.loads(page["seo"]), "blocks": json.loads(page["blocks"])}
                for page in pages
            },
        }

    def list_revisions(self, site_id: str, locale: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT version, state, published_at, reviewer, review_note
            FROM site_revisions WHERE site_id = ? AND locale = ?
            ORDER BY version DESC
            """,
            (site_id, locale),
        ).fetchall()
        return [dict(row) for row in rows]

    def save_draft(
        self,
        site_id: str,
        locale: str,
        route: str,
        seo: dict,
        blocks: list,
        *,
        expected_version: int | None = None,
        expected_edit_version: int | None = None,
        base_published_revision: int | None = None,
    ) -> tuple[int, int]:
        locale = validate_locale(locale)
        route = normalize_route(route)
        seo = validate_seo(seo)
        blocks = validate_blocks(blocks)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            reviewing = self.conn.execute(
                "SELECT version FROM site_revisions WHERE site_id = ? AND locale = ? AND state = 'in_review'",
                (site_id, locale),
            ).fetchone()
            if reviewing:
                raise RuntimeError("revision is in review")
            current_draft = self.conn.execute(
                "SELECT version, edit_version FROM site_revisions WHERE site_id = ? AND locale = ? AND state = 'draft' ORDER BY version DESC LIMIT 1",
                (site_id, locale),
            ).fetchone()
            edit_version = 1
            if current_draft and current_draft["version"]:
                version = int(current_draft["version"])
                current_edit = int(current_draft["edit_version"] or 1)
                if expected_edit_version is None:
                    raise ValueError("expectedEditVersion required")
                if int(expected_edit_version) != current_edit:
                    raise RuntimeError("revision conflict")
                edit_version = current_edit + 1
                self.conn.execute(
                    "UPDATE site_revisions SET edit_version = ? WHERE site_id = ? AND locale = ? AND version = ? AND state = 'draft'",
                    (edit_version, site_id, locale, version),
                )
            else:
                pointer = self.conn.execute(
                    "SELECT version FROM published_pointers WHERE site_id = ? AND locale = ?",
                    (site_id, locale),
                ).fetchone()
                current_pointer = int(pointer["version"]) if pointer else 0
                if base_published_revision is None:
                    raise ValueError("basePublishedRevision required")
                if int(base_published_revision) != current_pointer:
                    raise RuntimeError("revision conflict")
                max_row = self.conn.execute(
                    "SELECT MAX(version) AS version FROM site_revisions WHERE site_id = ? AND locale = ?",
                    (site_id, locale),
                ).fetchone()
                version = int(max_row["version"] or 0) + 1
                published = self.published_site(site_id, locale)
                base = published or {"theme": "brand", "navigation": [], "brand": site_id, "tenantId": ""}
                config = {
                    "siteId": site_id,
                    "tenantId": base.get("tenantId"),
                    "locale": locale,
                    "theme": base.get("theme"),
                    "navigation": base.get("navigation"),
                    "revision": version,
                    "brand": base.get("brand"),
                    "icp": base.get("icp"),
                }
                self.conn.execute(
                    """
                    INSERT INTO site_revisions (site_id, version, state, locale, configuration, published_at, edit_version)
                    VALUES (?, ?, 'draft', ?, ?, NULL, 1)
                    """,
                    (site_id, version, locale, json.dumps(config, ensure_ascii=False)),
                )
                if published:
                    for existing_route, page in published["pages"].items():
                        self.conn.execute(
                            """
                            INSERT OR REPLACE INTO page_revisions (site_id, route, revision, locale, seo, blocks)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                site_id,
                                existing_route,
                                version,
                                locale,
                                json.dumps(page["seo"], ensure_ascii=False),
                                json.dumps(page["blocks"], ensure_ascii=False),
                            ),
                        )
            self.conn.execute(
                """
                INSERT OR REPLACE INTO page_revisions (site_id, route, revision, locale, seo, blocks)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (site_id, route, version, locale, json.dumps(seo, ensure_ascii=False), json.dumps(blocks, ensure_ascii=False)),
            )
            self.conn.commit()
            return version, edit_version
        except Exception:
            self.conn.rollback()
            raise

    def publish(self, site_id: str, locale: str, revision: int, *, expected_pointer: int | None = None, reviewer: str | None = None) -> None:
        locale = validate_locale(locale)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM site_revisions WHERE site_id = ? AND locale = ? AND version = ?",
                (site_id, locale, revision),
            ).fetchone()
            if not row:
                raise KeyError("revision not found")
            if row["state"] != "in_review":
                raise RuntimeError("revision is not in review")
            pointer = self.conn.execute(
                "SELECT version FROM published_pointers WHERE site_id = ? AND locale = ?",
                (site_id, locale),
            ).fetchone()
            current = int(pointer["version"]) if pointer else 0
            if expected_pointer is None:
                raise ValueError("expectedPointer required")
            if expected_pointer != current:
                raise RuntimeError("revision conflict")
            if pointer and current > revision:
                raise RuntimeError("revision conflict")
            self.conn.execute(
                """
                UPDATE site_revisions
                SET state = 'published', published_at = ?, reviewer = ?
                WHERE site_id = ? AND locale = ? AND version = ? AND state = 'in_review'
                """,
                (utcnow(), reviewer, site_id, locale, revision),
            )
            self.conn.execute(
                "INSERT OR REPLACE INTO published_pointers (site_id, locale, version) VALUES (?, ?, ?)",
                (site_id, locale, revision),
            )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def submit_for_review(self, site_id: str, locale: str, revision: int, *, expected_edit_version: int | None = None, base_published_revision: int | None = None) -> None:
        locale = validate_locale(locale)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM site_revisions WHERE site_id = ? AND locale = ? AND version = ?",
                (site_id, locale, revision),
            ).fetchone()
            if not row:
                raise KeyError("revision not found")
            if row["state"] != "draft":
                raise RuntimeError("revision is not a draft")
            current_edit = int(row["edit_version"] or 1) if "edit_version" in row.keys() else 1
            if expected_edit_version is None:
                raise ValueError("expectedEditVersion required")
            if int(expected_edit_version) != current_edit:
                raise RuntimeError("revision conflict")
            pointer = self.conn.execute(
                "SELECT version FROM published_pointers WHERE site_id = ? AND locale = ?",
                (site_id, locale),
            ).fetchone()
            current_pointer = int(pointer["version"]) if pointer else 0
            if base_published_revision is None or int(base_published_revision) != current_pointer:
                raise RuntimeError("revision conflict")
            self.conn.execute(
                "UPDATE site_revisions SET state = 'in_review', review_note = NULL WHERE site_id = ? AND locale = ? AND version = ? AND state = 'draft' AND edit_version = ?",
                (site_id, locale, revision, current_edit),
            )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def reject_review(self, site_id: str, locale: str, revision: int, reason: str, reviewer: str | None = None) -> None:
        locale = validate_locale(locale)
        note = (reason or "").strip()
        if not note:
            raise ValueError("reject reason required")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM site_revisions WHERE site_id = ? AND locale = ? AND version = ?",
                (site_id, locale, revision),
            ).fetchone()
            if not row:
                raise KeyError("revision not found")
            if row["state"] != "in_review":
                raise RuntimeError("revision is not in review")
            self.conn.execute(
                """
                UPDATE site_revisions
                SET state = 'draft', review_note = ?, reviewer = ?, edit_version = COALESCE(edit_version, 1) + 1
                WHERE site_id = ? AND locale = ? AND version = ?
                """,
                (note, reviewer, site_id, locale, revision),
            )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def rollback(self, site_id: str, locale: str, revision: int, *, expected_pointer: int | None = None) -> None:
        locale = validate_locale(locale)
        if expected_pointer is None:
            raise ValueError("expectedPointer required")
        pointer = self.conn.execute(
            "SELECT version FROM published_pointers WHERE site_id = ? AND locale = ?",
            (site_id, locale),
        ).fetchone()
        current = int(pointer["version"]) if pointer else 0
        if current != int(expected_pointer):
            raise RuntimeError("revision conflict")
        row = self.conn.execute(
            """
            SELECT 1 FROM site_revisions
            WHERE site_id = ? AND locale = ? AND version = ? AND state = 'published'
            """,
            (site_id, locale, revision),
        ).fetchone()
        if not row:
            raise KeyError("published revision not found")
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO published_pointers (site_id, locale, version) VALUES (?, ?, ?)",
                (site_id, locale, revision),
            )

    def create_site(
        self,
        *,
        site_id: str,
        tenant_id: str,
        locale: str,
        theme: str,
        host: str,
        brand: str,
        organization_id: str,
    ) -> None:
        if not organization_id:
            raise ValueError("organization_id required")
        locale = validate_locale(locale)
        existing = self.conn.execute("SELECT 1 FROM site_domains WHERE host = ?", (host,)).fetchone()
        if existing:
            raise RuntimeError("duplicate host")
        with self.conn:
            self.conn.execute(
                "INSERT INTO sites (site_id, tenant_id, slug, status, locale, theme, organization_id) VALUES (?, ?, ?, 'active', ?, ?, ?)",
                (site_id, tenant_id, site_id, locale, theme, organization_id),
            )
            self.conn.execute(
                "INSERT INTO site_domains (host, site_id, verified_at, is_primary, surface) VALUES (?, ?, ?, 1, 'public')",
                (host, site_id, utcnow()),
            )
            config = {
                "siteId": site_id,
                "tenantId": tenant_id,
                "locale": locale,
                "theme": theme,
                "navigation": [{"label": "首页", "path": "/"}],
                "revision": 1,
                "brand": brand,
                "icp": "备案信息待配置",
            }
            self.conn.execute(
                """
                INSERT INTO site_revisions (site_id, version, state, locale, configuration, published_at)
                VALUES (?, 1, 'published', ?, ?, ?)
                """,
                (site_id, locale, json.dumps(config, ensure_ascii=False), utcnow()),
            )
            self.conn.execute(
                "INSERT INTO published_pointers (site_id, locale, version) VALUES (?, ?, 1)",
                (site_id, locale),
            )
            self.conn.execute(
                """
                INSERT INTO page_revisions (site_id, route, revision, locale, seo, blocks)
                VALUES (?, '/', 1, ?, ?, ?)
                """,
                (
                    site_id,
                    locale,
                    json.dumps({"title": brand, "description": brand}, ensure_ascii=False),
                    json.dumps([{"type": "hero", "kicker": brand, "title": brand, "body": "新站点已创建，内容待编辑发布。"}], ensure_ascii=False),
                ),
            )

    def create_session(
        self,
        *,
        subject_id: str,
        tenant_id: str,
        organization_id: str,
        id_token: str | None,
        issuer: str | None = None,
        sid: str | None = None,
        surface: str | None = None,
        host: str | None = None,
        client_id: str | None = None,
    ) -> str:
        session_id = uuid.uuid4().hex
        self.conn.execute(
            """
            INSERT INTO portal_sessions (
              session_id, subject_id, tenant_id, organization_id, id_token, expires_at, revoked, csrf_token, issuer, sid, surface, host, client_id
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                subject_id,
                tenant_id,
                organization_id,
                id_token,
                int(time.time()) + 8 * 3600,
                secrets.token_urlsafe(24),
                issuer,
                sid,
                surface,
                host,
                client_id,
            ),
        )
        self.conn.commit()
        return session_id

    def get_session(self, session_id: str | None) -> sqlite3.Row | None:
        if not session_id:
            return None
        return self.conn.execute(
            "SELECT * FROM portal_sessions WHERE session_id = ? AND revoked = 0 AND expires_at > ?",
            (session_id, int(time.time())),
        ).fetchone()

    def revoke_session(self, session_id: str | None) -> None:
        if not session_id:
            return
        self.conn.execute("UPDATE portal_sessions SET revoked = 1 WHERE session_id = ?", (session_id,))
        self.conn.commit()

    def revoke_subject_sessions(self, subject_id: str) -> None:
        self.conn.execute("UPDATE portal_sessions SET revoked = 1 WHERE subject_id = ?", (subject_id,))
        self.conn.commit()

    def switch_organization(self, session_id: str, organization_id: str) -> None:
        self.conn.execute(
            "UPDATE portal_sessions SET organization_id = ? WHERE session_id = ?",
            (organization_id, session_id),
        )
        self.conn.commit()

    def save_login_state(self, **kwargs: Any) -> None:
        self.conn.execute(
            """
            INSERT INTO oidc_login_states (
              state, nonce, code_verifier, client_id, redirect_uri, return_to, expires_at, host, surface, browser_id
            ) VALUES (
              :state, :nonce, :code_verifier, :client_id, :redirect_uri, :return_to, :expires_at, :host, :surface, :browser_id
            )
            """,
            kwargs,
        )
        self.conn.commit()

    def consume_login_state(self, state: str, *, browser_id: str | None, host: str, client_id: str) -> sqlite3.Row | None:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute("SELECT * FROM oidc_login_states WHERE state = ?", (state,)).fetchone()
            if row:
                self.conn.execute("DELETE FROM oidc_login_states WHERE state = ?", (state,))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        if not row:
            return None
        if row["expires_at"] < int(time.time()):
            return None
        if row["client_id"] != client_id:
            return None
        if row["host"] and row["host"] != host:
            return None
        if row["browser_id"] and browser_id and row["browser_id"] != browser_id:
            return None
        if row["browser_id"] and not browser_id:
            return None
        return row

    def pop_login_state(self, state: str) -> sqlite3.Row | None:
        return self.consume_login_state(state, browser_id=None, host="", client_id="")

    def record_launch(self, subject_id: str, organization_id: str, product_id: str) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO recent_launches (subject_id, organization_id, product_id, launched_at)
            VALUES (?, ?, ?, ?)
            """,
            (subject_id, organization_id, product_id, utcnow()),
        )
        self.conn.commit()

    def recent_launches(self, subject_id: str, organization_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT product_id, launched_at FROM recent_launches
            WHERE subject_id = ? AND organization_id = ?
            ORDER BY launched_at DESC LIMIT 8
            """,
            (subject_id, organization_id),
        ).fetchall()
        return [dict(row) for row in rows]
