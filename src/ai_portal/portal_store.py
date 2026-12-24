from __future__ import annotations

import json
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from .hosts import ALLOWED_BLOCK_TYPES, HostBinding


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class PortalStore:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def binding_for_host(self, host: str) -> HostBinding | None:
        row = self.conn.execute(
            """
            SELECT d.host, d.site_id, d.surface, s.tenant_id, s.locale, s.theme, s.status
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
            published = self.published_site(site_id, locale)
            return published
        pages = self.conn.execute(
            "SELECT route, seo, blocks FROM page_revisions WHERE site_id = ? AND locale = ? AND revision = ?",
            (site_id, locale, row["version"]),
        ).fetchall()
        config = json.loads(row["configuration"])
        return {
            "siteId": site_id,
            "locale": locale,
            "theme": config.get("theme"),
            "navigation": config.get("navigation") or [],
            "brand": config.get("brand"),
            "revision": row["version"],
            "state": "draft",
            "pages": {
                page["route"]: {"seo": json.loads(page["seo"]), "blocks": json.loads(page["blocks"])}
                for page in pages
            },
        }

    def save_draft(self, site_id: str, locale: str, route: str, seo: dict, blocks: list) -> int:
        for block in blocks:
            if block.get("type") not in ALLOWED_BLOCK_TYPES:
                raise ValueError(f"unsupported block type: {block.get('type')}")
        published = self.published_site(site_id, locale)
        current_draft = self.conn.execute(
            "SELECT MAX(version) AS version FROM site_revisions WHERE site_id = ? AND locale = ? AND state = 'draft'",
            (site_id, locale),
        ).fetchone()
        if current_draft and current_draft["version"]:
            version = int(current_draft["version"])
        else:
            version = int((published or {}).get("revision") or 0) + 1
            base = published or {"theme": "brand", "navigation": [], "brand": site_id, "tenantId": ""}
            config = {
                "siteId": site_id,
                "tenantId": base.get("tenantId"),
                "locale": locale,
                "theme": base.get("theme"),
                "navigation": base.get("navigation"),
                "revision": version,
                "brand": base.get("brand"),
            }
            self.conn.execute(
                """
                INSERT INTO site_revisions (site_id, version, state, locale, configuration, published_at)
                VALUES (?, ?, 'draft', ?, ?, NULL)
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
        return version

    def publish(self, site_id: str, locale: str, revision: int) -> None:
        row = self.conn.execute(
            "SELECT * FROM site_revisions WHERE site_id = ? AND locale = ? AND version = ?",
            (site_id, locale, revision),
        ).fetchone()
        if not row:
            raise KeyError("revision not found")
        pointer = self.conn.execute(
            "SELECT version FROM published_pointers WHERE site_id = ? AND locale = ?",
            (site_id, locale),
        ).fetchone()
        if pointer and int(pointer["version"]) > revision:
            raise RuntimeError("revision conflict")
        with self.conn:
            self.conn.execute(
                "UPDATE site_revisions SET state = 'published', published_at = ? WHERE site_id = ? AND locale = ? AND version = ?",
                (utcnow(), site_id, locale, revision),
            )
            self.conn.execute(
                "INSERT OR REPLACE INTO published_pointers (site_id, locale, version) VALUES (?, ?, ?)",
                (site_id, locale, revision),
            )

    def rollback(self, site_id: str, locale: str, revision: int) -> None:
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

    def create_session(self, *, subject_id: str, tenant_id: str, organization_id: str, id_token: str | None) -> str:
        session_id = uuid.uuid4().hex
        self.conn.execute(
            """
            INSERT INTO portal_sessions (session_id, subject_id, tenant_id, organization_id, id_token, expires_at, revoked)
            VALUES (?, ?, ?, ?, ?, ?, 0)
            """,
            (session_id, subject_id, tenant_id, organization_id, id_token, int(time.time()) + 8 * 3600),
        )
        self.conn.commit()
        return session_id

    def get_session(self, session_id: str | None) -> sqlite3.Row | None:
        if not session_id:
            return None
        row = self.conn.execute(
            "SELECT * FROM portal_sessions WHERE session_id = ? AND revoked = 0 AND expires_at > ?",
            (session_id, int(time.time())),
        ).fetchone()
        return row

    def revoke_session(self, session_id: str | None) -> None:
        if not session_id:
            return
        self.conn.execute("UPDATE portal_sessions SET revoked = 1 WHERE session_id = ?", (session_id,))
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
            INSERT INTO oidc_login_states (state, nonce, code_verifier, client_id, redirect_uri, return_to, expires_at)
            VALUES (:state, :nonce, :code_verifier, :client_id, :redirect_uri, :return_to, :expires_at)
            """,
            kwargs,
        )
        self.conn.commit()

    def pop_login_state(self, state: str) -> sqlite3.Row | None:
        row = self.conn.execute("SELECT * FROM oidc_login_states WHERE state = ?", (state,)).fetchone()
        if row:
            self.conn.execute("DELETE FROM oidc_login_states WHERE state = ?", (state,))
            self.conn.commit()
        if row and row["expires_at"] < int(time.time()):
            return None
        return row
