from __future__ import annotations

import json
import re
import secrets
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .audit import write_audit
from .content_schema import (
    ID_RE,
    RESERVED_ROUTE_PREFIXES,
    SCHEMA_V1,
    SCHEMA_V2,
    iter_block_references,
    normalize_route,
    normalize_legacy_blocks,
    validate_blocks,
    validate_locale,
    validate_seo,
)
from .hosts import HostBinding
from .legacy_writer_guard import assert_legacy_writer


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class PublishBlocked(RuntimeError):
    def __init__(self, issues: list[str]):
        self.issues = issues
        super().__init__("publish blocked")


CONFIG_KEYS = {"siteId", "tenantId", "hosts", "locale", "theme", "navigation", "revision", "brand", "icp", "copyright", "defaultSeo"}
THEME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


class PortalStore:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def _audit(self, audit: dict[str, Any] | None) -> None:
        """Append an audit row in the caller's open write transaction."""
        if audit:
            write_audit(self.conn, commit=False, **audit)

    def binding_for_host(self, host: str) -> HostBinding | None:
        row = self.conn.execute(
            """
            SELECT d.host, d.site_id, d.surface, s.tenant_id, s.locale, s.theme, s.status, s.canonical_base,
                   d.verified_at, d.is_primary, d.canonical_origin, d.redirect_policy,
                   d.verification_state, d.tls_state
            FROM site_domains d
            JOIN sites s ON s.site_id = d.site_id
            WHERE d.host = ?
            """,
            (host,),
        ).fetchone()
        if not row:
            return None
        keys = row.keys()
        verification = row["verification_state"] if "verification_state" in keys else ("verified" if row["verified_at"] else "unverified")
        tls_state = row["tls_state"] if "tls_state" in keys else "ready"
        if row["status"] != "active" or not row["verified_at"] or verification in {"pending", "proposed", "disabled"}:
            return None
        if verification == "verified" and tls_state != "ready":
            return None
        canonical_origin = row["canonical_origin"] if "canonical_origin" in keys else None
        return HostBinding(
            host=row["host"],
            site_id=row["site_id"],
            surface=row["surface"],
            tenant_id=row["tenant_id"],
            locale=row["locale"],
            theme=row["theme"],
            canonical_base=canonical_origin or row["canonical_base"],
            canonical_origin=canonical_origin or row["canonical_base"],
            redirect_policy=(row["redirect_policy"] if "redirect_policy" in keys else "none") or "none",
            is_primary=bool(row["is_primary"]) if "is_primary" in keys else True,
        )

    def published_revision(self, site_id: str, locale: str) -> int | None:
        pointer = self.conn.execute(
            "SELECT version FROM published_pointers WHERE site_id = ? AND locale = ?",
            (site_id, locale),
        ).fetchone()
        return int(pointer["version"]) if pointer else None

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
            "SELECT route, seo, blocks, schema_version FROM page_revisions WHERE site_id = ? AND locale = ? AND revision = ?",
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
            "copyright": config.get("copyright"),
            "defaultSeo": config.get("defaultSeo"),
            "appOrigin": config.get("appOrigin"),
            "schemaVersion": revision["schema_version"] if "schema_version" in revision.keys() else SCHEMA_V1,
            "revision": pointer["version"],
            "pages": {
                page["route"]: {
                    "seo": json.loads(page["seo"]),
                    "blocks": json.loads(page["blocks"]),
                    "schemaVersion": page["schema_version"] if "schema_version" in page.keys() else SCHEMA_V1,
                }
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
            "SELECT route, seo, blocks, schema_version FROM page_revisions WHERE site_id = ? AND locale = ? AND revision = ?",
            (site_id, locale, revision),
        ).fetchall()
        config = json.loads(row["configuration"])
        return {
            "siteId": site_id,
            "locale": locale,
            "theme": config.get("theme"),
            "navigation": config.get("navigation") or [],
            "brand": config.get("brand"),
            "icp": config.get("icp"),
            "copyright": config.get("copyright"),
            "defaultSeo": config.get("defaultSeo"),
            "appOrigin": config.get("appOrigin"),
            "schemaVersion": row["schema_version"] if "schema_version" in row.keys() else SCHEMA_V1,
            "revision": row["version"],
            "editVersion": int(row["edit_version"]) if "edit_version" in row.keys() and row["edit_version"] is not None else 1,
            "state": row["state"],
            "reviewNote": row["review_note"] if "review_note" in row.keys() else None,
            "pages": {
                page["route"]: {
                    "seo": json.loads(page["seo"]),
                    "blocks": json.loads(page["blocks"]),
                    "schemaVersion": page["schema_version"] if "schema_version" in page.keys() else SCHEMA_V1,
                }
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

    def _prepare_blocks_for_save(
        self,
        blocks: list,
        schema_version: str | None,
        *,
        current_v2: bool,
        media_ids: set[str] | None = None,
        known_routes: set[str] | None = None,
        known_products: set[str] | None = None,
        allowed_external_hosts: set[str] | None = None,
    ) -> tuple[list[dict[str, Any]], str]:
        kwargs = {
            "media_ids": media_ids,
            "known_routes": known_routes,
            "known_products": known_products,
            "allowed_external_hosts": allowed_external_hosts or set(),
        }
        explicit = schema_version if schema_version in {SCHEMA_V1, SCHEMA_V2} else None
        if explicit:
            payload = normalize_legacy_blocks(blocks) if explicit == SCHEMA_V2 else blocks
            return validate_blocks(payload, schema_version=explicit, **kwargs), explicit
        if current_v2:
            payload = normalize_legacy_blocks(blocks)
            try:
                return validate_blocks(payload, schema_version=SCHEMA_V2, **kwargs), SCHEMA_V2
            except ValueError as exc:
                message = str(exc)
                if "stable id required" not in message and "duplicate block id" not in message:
                    raise
                migrated = validate_blocks(blocks, schema_version=SCHEMA_V1)
                return validate_blocks(normalize_legacy_blocks(migrated), schema_version=SCHEMA_V2, **kwargs), SCHEMA_V2
        inferred_v2 = any(
            isinstance(block, dict)
            and ("id" in block or block.get("type") in {"feature_split", "feature_list", "timeline"})
            for block in blocks
        )
        chosen = SCHEMA_V2 if inferred_v2 else SCHEMA_V1
        return validate_blocks(blocks, schema_version=chosen, **kwargs), chosen

    def _ensure_draft_tx(
        self,
        site_id: str,
        locale: str,
        *,
        expected_edit_version: int | None,
        base_published_revision: int | None,
        schema_version: str = SCHEMA_V1,
    ) -> tuple[int, int]:
        reviewing = self.conn.execute(
            "SELECT version FROM site_revisions WHERE site_id = ? AND locale = ? AND state = 'in_review'",
            (site_id, locale),
        ).fetchone()
        if reviewing:
            raise RuntimeError("revision is in review")
        current_draft = self.conn.execute(
            "SELECT version, edit_version, schema_version FROM site_revisions WHERE site_id = ? AND locale = ? AND state = 'draft' ORDER BY version DESC LIMIT 1",
            (site_id, locale),
        ).fetchone()
        if current_draft and current_draft["version"]:
            version = int(current_draft["version"])
            current_edit = int(current_draft["edit_version"] or 1)
            if expected_edit_version is None:
                raise ValueError("expectedEditVersion required")
            if int(expected_edit_version) != current_edit:
                raise RuntimeError("revision conflict")
            edit_version = current_edit + 1
            next_schema = schema_version if schema_version == SCHEMA_V2 else (current_draft["schema_version"] or SCHEMA_V1)
            self.conn.execute(
                "UPDATE site_revisions SET edit_version = ?, schema_version = ? WHERE site_id = ? AND locale = ? AND version = ? AND state = 'draft'",
                (edit_version, next_schema, site_id, locale, version),
            )
            return version, edit_version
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
            "navigation": base.get("navigation") or [],
            "revision": version,
            "brand": base.get("brand"),
            "icp": base.get("icp"),
        }
        for key in ("copyright", "defaultSeo"):
            if base.get(key) is not None:
                config[key] = base.get(key)
        self.conn.execute(
            """
            INSERT INTO site_revisions (site_id, version, state, locale, configuration, published_at, edit_version, schema_version)
            VALUES (?, ?, 'draft', ?, ?, NULL, 1, ?)
            """,
            (site_id, version, locale, json.dumps(config, ensure_ascii=False), schema_version),
        )
        if published:
            known_routes = set(published["pages"])
            for existing_route, page in published["pages"].items():
                blocks = page["blocks"]
                page_schema = page.get("schemaVersion") or SCHEMA_V1
                if schema_version == SCHEMA_V2:
                    try:
                        blocks = validate_blocks(
                            normalize_legacy_blocks(blocks),
                            schema_version=SCHEMA_V2,
                            media_ids=self.media_ids(site_id),
                            known_routes=known_routes,
                        )
                        page_schema = SCHEMA_V2
                    except ValueError:
                        page_schema = page.get("schemaVersion") or SCHEMA_V1
                self.conn.execute(
                    """
                    INSERT OR REPLACE INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        site_id,
                        existing_route,
                        version,
                        locale,
                        json.dumps(page["seo"], ensure_ascii=False),
                        json.dumps(blocks, ensure_ascii=False),
                        page_schema,
                    ),
                )
        return version, 1

    def _merge_validated_config(self, existing: dict[str, Any], patch: dict[str, Any], routes: set[str]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            raise ValueError("config must be an object")
        allowed = {"brand", "theme", "navigation", "icp", "copyright", "defaultSeo"}
        unknown = set(patch) - allowed
        if unknown:
            raise ValueError(f"unknown config field: {sorted(unknown)}")
        out = dict(existing)
        if "brand" in patch:
            brand = patch["brand"]
            if not isinstance(brand, str) or not brand.strip() or len(brand.strip()) > 80 or "\x00" in brand:
                raise ValueError("invalid brand")
            out["brand"] = brand.strip()
        if "theme" in patch:
            theme = patch["theme"]
            if not isinstance(theme, str) or not THEME_RE.fullmatch(theme):
                raise ValueError("invalid theme")
            out["theme"] = theme
        for key, limit in (("icp", 120), ("copyright", 160)):
            if key in patch:
                value = patch[key]
                if not isinstance(value, str) or len(value.strip()) > limit:
                    raise ValueError(f"invalid {key}")
                out[key] = value.strip()
        if "defaultSeo" in patch:
            seo_patch = patch["defaultSeo"]
            if isinstance(seo_patch, dict) and not str(seo_patch.get("title") or "").strip() and not str(seo_patch.get("description") or "").strip():
                out.pop("defaultSeo", None)
            else:
                out["defaultSeo"] = validate_seo(seo_patch)
        if "navigation" in patch:
            navigation = patch["navigation"]
            if not isinstance(navigation, list) or not navigation or len(navigation) > 12:
                raise ValueError("navigation must contain 1-12 items")
            cleaned_nav: list[dict[str, str]] = []
            for index, item in enumerate(navigation):
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    label, path = item
                elif isinstance(item, dict) and set(item) <= {"label", "path"}:
                    label, path = item.get("label"), item.get("path")
                else:
                    raise ValueError(f"invalid navigation item {index}")
                if not isinstance(label, str) or not label.strip() or len(label.strip()) > 40:
                    raise ValueError(f"invalid navigation label {index}")
                if not isinstance(path, str):
                    raise ValueError(f"invalid navigation path {index}")
                normalized = normalize_route(path)
                if normalized not in routes:
                    raise ValueError(f"navigation route missing: {normalized}")
                cleaned_nav.append({"label": label.strip(), "path": normalized})
            out["navigation"] = cleaned_nav
        return out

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
        schema_version: str | None = None,
        audit: dict[str, Any] | None = None,
    ) -> tuple[int, int]:
        locale = validate_locale(locale)
        assert_legacy_writer(self.conn, site_id, locale)
        route = normalize_route(route)
        seo = validate_seo(seo)
        current = self.draft_site(site_id, locale)
        current_v2 = bool(current and current.get("schemaVersion") == SCHEMA_V2)
        chosen_media = self.media_ids(site_id)
        cleaned, chosen_schema = self._prepare_blocks_for_save(
            blocks,
            schema_version,
            current_v2=current_v2,
            media_ids=chosen_media,
        )
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            assert_legacy_writer(self.conn, site_id, locale)
            version, edit_version = self._ensure_draft_tx(
                site_id,
                locale,
                expected_edit_version=expected_edit_version,
                base_published_revision=base_published_revision,
                schema_version=chosen_schema,
            )
            self.conn.execute(
                """
                INSERT OR REPLACE INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    site_id,
                    route,
                    version,
                    locale,
                    json.dumps(seo, ensure_ascii=False),
                    json.dumps(cleaned, ensure_ascii=False),
                    chosen_schema,
                ),
            )
            self._audit(audit)
            self.conn.commit()
            return version, edit_version
        except Exception:
            self.conn.rollback()
            raise

    def apply_draft_changes(
        self,
        site_id: str,
        locale: str,
        changes: list[dict[str, Any]],
        *,
        expected_edit_version: int | None = None,
        base_published_revision: int | None = None,
        config: dict[str, Any] | None = None,
        mode: str = "merge",
        replace_confirm: bool = False,
        schema_version: str = SCHEMA_V2,
        known_products: set[str] | None = None,
        allowed_external_hosts: set[str] | None = None,
        audit: dict[str, Any] | None = None,
    ) -> tuple[int, int]:
        locale = validate_locale(locale)
        assert_legacy_writer(self.conn, site_id, locale)
        if not isinstance(changes, list) or len(changes) > 200:
            raise ValueError("changes must be a list of at most 200 entries")
        if mode not in {"merge", "replace"}:
            raise ValueError("mode must be merge or replace")
        if mode == "replace" and not replace_confirm:
            raise ValueError("replace confirmation required")
        current = self.draft_site(site_id, locale) or self.published_site(site_id, locale)
        base_routes = set((current or {}).get("pages", {}).keys())
        upserts: dict[str, dict[str, Any]] = {}
        deletes: list[str] = []
        for index, change in enumerate(changes):
            if not isinstance(change, dict):
                raise ValueError(f"change[{index}] must be an object")
            action = change.get("action") or "upsert"
            route = normalize_route(change.get("route"))
            if action == "delete":
                if route == "/":
                    raise ValueError("home page cannot be deleted")
                deletes.append(route)
            elif action == "upsert":
                page_payload = change.get("page") if isinstance(change.get("page"), dict) else change
                seo = validate_seo(page_payload.get("seo"))
                upserts[route] = {"seo": seo, "blocks": page_payload.get("blocks")}
            else:
                raise ValueError(f"change[{index}] unsupported action")
        final_routes = set(upserts) if mode == "replace" else (base_routes - set(deletes)) | set(upserts)
        if "/" not in final_routes:
            raise ValueError("home page required")
        media_ids = self.media_ids(site_id)
        selected_schema = SCHEMA_V2 if schema_version == SCHEMA_V2 else SCHEMA_V1
        for route, page in list(upserts.items()):
            cleaned, chosen = self._prepare_blocks_for_save(
                page["blocks"],
                selected_schema,
                current_v2=True,
                media_ids=media_ids,
                known_routes=final_routes,
                known_products=known_products,
                allowed_external_hosts=allowed_external_hosts,
            )
            page["blocks"] = cleaned
            page["schemaVersion"] = chosen
        config_patch = config if config is not None else {}
        existing_config: dict[str, Any] = {}
        if current:
            existing_config = {
                "siteId": site_id,
                "tenantId": current.get("tenantId"),
                "locale": locale,
                "theme": current.get("theme"),
                "navigation": current.get("navigation") or [],
                "brand": current.get("brand"),
                "icp": current.get("icp"),
            }
            for key in ("copyright", "defaultSeo"):
                if current.get(key) is not None:
                    existing_config[key] = current.get(key)
        merged_config = self._merge_validated_config(existing_config, config_patch, final_routes) if config is not None else None
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            assert_legacy_writer(self.conn, site_id, locale)
            version, edit_version = self._ensure_draft_tx(
                site_id,
                locale,
                expected_edit_version=expected_edit_version,
                base_published_revision=base_published_revision,
                schema_version=SCHEMA_V2,
            )
            if mode == "replace":
                self.conn.execute(
                    "DELETE FROM page_revisions WHERE site_id = ? AND locale = ? AND revision = ?",
                    (site_id, locale, version),
                )
            else:
                for route in set(deletes):
                    self.conn.execute(
                        "DELETE FROM page_revisions WHERE site_id = ? AND locale = ? AND revision = ? AND route = ?",
                        (site_id, locale, version, route),
                    )
            for route, page in upserts.items():
                self.conn.execute(
                    """
                    INSERT OR REPLACE INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        site_id,
                        route,
                        version,
                        locale,
                        json.dumps(page["seo"], ensure_ascii=False),
                        json.dumps(page["blocks"], ensure_ascii=False),
                        page.get("schemaVersion") or SCHEMA_V2,
                    ),
                )
            if merged_config is not None:
                merged_config["revision"] = version
                self.conn.execute(
                    "UPDATE site_revisions SET configuration = ?, schema_version = ? WHERE site_id = ? AND locale = ? AND version = ?",
                    (json.dumps(merged_config, ensure_ascii=False), SCHEMA_V2, site_id, locale, version),
                )
            self._audit(audit)
            self.conn.commit()
            return version, edit_version
        except Exception:
            self.conn.rollback()
            raise

    def save_site_config(
        self,
        site_id: str,
        locale: str,
        config: dict[str, Any],
        *,
        expected_edit_version: int | None = None,
        base_published_revision: int | None = None,
        known_products: set[str] | None = None,
        audit: dict[str, Any] | None = None,
    ) -> tuple[int, int]:
        return self.apply_draft_changes(
            site_id,
            locale,
            [],
            expected_edit_version=expected_edit_version,
            base_published_revision=base_published_revision,
            config=config,
            known_products=known_products,
            audit=audit,
        )

    def media_ids(self, site_id: str) -> set[str]:
        rows = self.conn.execute("SELECT asset_id FROM media_assets WHERE site_id = ?", (site_id,)).fetchall()
        return {row["asset_id"] for row in rows}

    def approved_media_ids(self, site_id: str) -> set[str]:
        rows = self.conn.execute(
            "SELECT asset_id FROM media_assets WHERE site_id = ? AND approval_state = 'approved'",
            (site_id,),
        ).fetchall()
        return {row["asset_id"] for row in rows}

    def list_media(self, site_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT site_id, asset_id, tenant_id, filename, mime, size, sha256, width, height, alt, source, license,
                   approval_state, created_by, approved_by, approved_at, created_at
            FROM media_assets WHERE site_id = ? ORDER BY created_at DESC, asset_id
            """,
            (site_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_media(self, site_id: str, asset_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM media_assets WHERE site_id = ? AND asset_id = ?",
            (site_id, asset_id),
        ).fetchone()
        return dict(row) if row else None

    def register_media(
        self,
        *,
        site_id: str,
        tenant_id: str,
        asset_id: str,
        filename: str,
        mime: str,
        size: int,
        sha256: str,
        width: int,
        height: int,
        alt: str,
        source: str,
        license: str,
        storage_path: str,
        created_by: str | None = None,
        approval_state: str = "pending",
        approved_by: str | None = None,
        approved_at: str | None = None,
        variants: dict[str, Any] | None = None,
        audit: dict[str, Any] | None = None,
    ) -> None:
        if not ID_RE.fullmatch(asset_id):
            raise ValueError("invalid assetId")
        if not isinstance(storage_path, str) or not storage_path or ".." in storage_path or Path(storage_path).is_absolute():
            raise ValueError("invalid media storage path")
        existing = self.conn.execute(
            "SELECT sha256, approval_state FROM media_assets WHERE site_id = ? AND asset_id = ?",
            (site_id, asset_id),
        ).fetchone()
        if existing and existing["sha256"] != sha256 and existing["approval_state"] == "approved":
            raise ValueError("approved media asset is immutable")
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO media_assets (
                  site_id, asset_id, tenant_id, filename, mime, size, sha256, width, height, alt, source, license,
                  approval_state, created_by, approved_by, approved_at, created_at, storage_path, variants
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(site_id, asset_id) DO UPDATE SET
                  filename = excluded.filename, mime = excluded.mime, size = excluded.size, sha256 = excluded.sha256,
                  width = excluded.width, height = excluded.height, alt = excluded.alt, source = excluded.source,
                  license = excluded.license, storage_path = excluded.storage_path, variants = excluded.variants
                """,
                (
                    site_id,
                    asset_id,
                    tenant_id,
                    filename,
                    mime,
                    int(size),
                    sha256,
                    int(width),
                    int(height),
                    alt,
                    source,
                    license,
                    approval_state,
                    created_by,
                    approved_by,
                    approved_at,
                    utcnow(),
                    storage_path,
                    json.dumps(variants or {}, ensure_ascii=False, separators=(",", ":")),
                ),
            )
            self._audit(audit)

    def update_media_variants(self, site_id: str, asset_id: str, variants: dict[str, Any]) -> bool:
        with self.conn:
            cursor = self.conn.execute(
                "UPDATE media_assets SET variants = ? WHERE site_id = ? AND asset_id = ?",
                (json.dumps(variants, ensure_ascii=False, separators=(",", ":")), site_id, asset_id),
            )
        return cursor.rowcount > 0

    def approve_media(self, site_id: str, asset_id: str, actor: str, *, audit: dict[str, Any] | None = None) -> bool:
        with self.conn:
            cursor = self.conn.execute(
                "UPDATE media_assets SET approval_state = 'approved', approved_by = ?, approved_at = ? WHERE site_id = ? AND asset_id = ?",
                (actor, utcnow(), site_id, asset_id),
            )
            if cursor.rowcount > 0:
                self._audit(audit)
        return cursor.rowcount > 0

    def publish_issues(self, site_id: str, locale: str, revision: int) -> list[str]:
        row = self.conn.execute(
            "SELECT * FROM site_revisions WHERE site_id = ? AND locale = ? AND version = ?",
            (site_id, locale, revision),
        ).fetchone()
        if not row:
            return ["revision not found"]
        pages = self.conn.execute(
            "SELECT route, seo, blocks, schema_version FROM page_revisions WHERE site_id = ? AND locale = ? AND revision = ? ORDER BY route",
            (site_id, locale, revision),
        ).fetchall()
        routes = {page["route"] for page in pages}
        issues: list[str] = []
        config = json.loads(row["configuration"])
        revision_schema = row["schema_version"] if "schema_version" in row.keys() else SCHEMA_V1
        if revision_schema == SCHEMA_V2:
            for item in config.get("navigation") or []:
                try:
                    path = normalize_route(item.get("path"))
                except (ValueError, AttributeError):
                    issues.append(f"navigation: invalid path {item!r}")
                    continue
                if path not in routes:
                    issues.append(f"navigation: missing route {path}")
        if "/" not in routes:
            issues.append("missing home page")
        approved = self.approved_media_ids(site_id)
        seen_titles: dict[str, str] = {}
        for page in pages:
            if (page["schema_version"] if "schema_version" in page.keys() else SCHEMA_V1) != SCHEMA_V2:
                continue
            route = page["route"]
            try:
                seo = json.loads(page["seo"])
                blocks = json.loads(page["blocks"])
            except json.JSONDecodeError:
                issues.append(f"{route}: malformed page content")
                continue
            if not isinstance(blocks, list):
                issues.append(f"{route}: blocks must be a list")
                continue
            for kind, value, location in iter_block_references(blocks):
                if kind == "assetId" and value not in approved:
                    issues.append(f"{route}.{location}: media not approved ({value})")
            try:
                validate_blocks(
                    blocks,
                    schema_version=SCHEMA_V2,
                    media_ids=None,
                    known_routes=routes,
                    allowed_external_hosts=set(),
                )
            except ValueError as exc:
                issues.append(f"{route}: {exc}")
            if sum(1 for block in blocks if isinstance(block, dict) and block.get("type") == "hero") != 1:
                issues.append(f"{route}: exactly one hero block required")
            title = str((seo or {}).get("title") or "").strip()
            if title:
                if title in seen_titles:
                    issues.append(f"{route}: duplicate SEO title with {seen_titles[title]}")
                else:
                    seen_titles[title] = route
        return issues

    def publish(self, site_id: str, locale: str, revision: int, *, expected_pointer: int | None = None, reviewer: str | None = None, audit: dict[str, Any] | None = None) -> None:
        locale = validate_locale(locale)
        assert_legacy_writer(self.conn, site_id, locale)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            assert_legacy_writer(self.conn, site_id, locale)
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
            issues = self.publish_issues(site_id, locale, revision)
            if issues:
                raise PublishBlocked(issues)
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
            self._audit(audit)
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def submit_for_review(self, site_id: str, locale: str, revision: int, *, expected_edit_version: int | None = None, base_published_revision: int | None = None, audit: dict[str, Any] | None = None) -> None:
        locale = validate_locale(locale)
        assert_legacy_writer(self.conn, site_id, locale)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            assert_legacy_writer(self.conn, site_id, locale)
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
            self._audit(audit)
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def reject_review(self, site_id: str, locale: str, revision: int, reason: str, reviewer: str | None = None, *, audit: dict[str, Any] | None = None) -> None:
        locale = validate_locale(locale)
        assert_legacy_writer(self.conn, site_id, locale)
        note = (reason or "").strip()
        if not note:
            raise ValueError("reject reason required")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            assert_legacy_writer(self.conn, site_id, locale)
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
            self._audit(audit)
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def rollback(self, site_id: str, locale: str, revision: int, *, expected_pointer: int | None = None, audit: dict[str, Any] | None = None) -> None:
        locale = validate_locale(locale)
        if expected_pointer is None:
            raise ValueError("expectedPointer required")
        assert_legacy_writer(self.conn, site_id, locale)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            assert_legacy_writer(self.conn, site_id, locale)
            pointer = self.conn.execute(
                "SELECT version FROM published_pointers WHERE site_id = ? AND locale = ?",
                (site_id, locale),
            ).fetchone()
            current = int(pointer["version"]) if pointer else 0
            if current != int(expected_pointer):
                raise RuntimeError("revision conflict")
            row = self.conn.execute(
                """SELECT 1 FROM site_revisions
                   WHERE site_id = ? AND locale = ? AND version = ? AND state = 'published'""",
                (site_id, locale, revision),
            ).fetchone()
            if not row:
                raise KeyError("published revision not found")
            self.conn.execute(
                "INSERT OR REPLACE INTO published_pointers (site_id, locale, version) VALUES (?, ?, ?)",
                (site_id, locale, revision),
            )
            self._audit(audit)
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def create_site(
        self,
        *,
        site_id: str,
        tenant_id: str,
        locale: str,
        theme: str,
        host: str | None,
        brand: str,
        organization_id: str,
        activate: bool = True,
        proposed_host: str | None = None,
        audit: dict[str, Any] | None = None,
    ) -> None:
        if not organization_id:
            raise ValueError("organization_id required")
        locale = validate_locale(locale)
        bind_host = host or proposed_host
        if bind_host:
            existing = self.conn.execute("SELECT 1 FROM site_domains WHERE host = ?", (bind_host,)).fetchone()
            if existing:
                raise RuntimeError("duplicate host")
        now = utcnow()
        status = "active" if activate else "draft"
        revision_state = "published" if activate else "draft"
        with self.conn:
            self.conn.execute(
                "INSERT INTO sites (site_id, tenant_id, slug, status, locale, theme, organization_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (site_id, tenant_id, site_id, status, locale, theme, organization_id),
            )
            if bind_host:
                if activate:
                    self.conn.execute(
                        """
                        INSERT INTO site_domains (
                          host, site_id, verified_at, is_primary, surface, verification_state, tls_state, last_checked_at
                        ) VALUES (?, ?, ?, 1, 'public', 'verified', 'ready', ?)
                        """,
                        (bind_host, site_id, now, now),
                    )
                else:
                    self.conn.execute(
                        """
                        INSERT INTO site_domains (
                          host, site_id, verified_at, is_primary, surface, owner, verification_state, tls_state, redirect_policy
                        ) VALUES (?, ?, NULL, 1, 'public', ?, 'proposed', 'pending', 'none')
                        """,
                        (bind_host, site_id, organization_id),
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
                INSERT INTO site_revisions (site_id, version, state, locale, configuration, published_at, schema_version)
                VALUES (?, 1, ?, ?, ?, ?, 'portal.cms/v2')
                """,
                (site_id, revision_state, locale, json.dumps(config, ensure_ascii=False), now if activate else None),
            )
            if activate:
                self.conn.execute(
                    "INSERT INTO published_pointers (site_id, locale, version) VALUES (?, ?, 1)",
                    (site_id, locale),
                )
            self.conn.execute(
                """
                INSERT INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version)
                VALUES (?, '/', 1, ?, ?, ?, 'portal.cms/v2')
                """,
                (
                    site_id,
                    locale,
                    json.dumps({"title": brand, "description": brand}, ensure_ascii=False),
                    json.dumps(
                        [{"id": "b01", "type": "hero", "kicker": brand, "title": brand, "body": "新站点已创建，内容待编辑发布。", "variant": "split", "actions": []}],
                        ensure_ascii=False,
                    ),
                ),
            )
            self._audit(audit)

    def list_domains(self, site_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT host, site_id, verified_at, is_primary, surface, owner, verification_state, challenge_expires_at,
                   tls_state, canonical_origin, last_checked_at, redirect_policy
            FROM site_domains WHERE site_id = ? ORDER BY is_primary DESC, host
            """,
            (site_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def list_published_talent_portals(self, *, scheme: str) -> list[dict[str, Any]]:
        from .talent_profiles import list_profiles, profile_for_site

        items: list[dict[str, Any]] = []
        for profile in list_profiles():
            site_id = str(profile.get("siteId") or "")
            if not site_id:
                continue
            site_row = self.conn.execute(
                "SELECT status, locale FROM sites WHERE site_id = ?",
                (site_id,),
            ).fetchone()
            if not site_row or site_row["status"] != "active":
                continue
            published = self.published_site(site_id, site_row["locale"] or "zh-CN")
            if not published:
                continue
            domains = self.conn.execute(
                """
                SELECT host, canonical_origin, is_primary, verified_at, verification_state, tls_state
                FROM site_domains
                WHERE site_id = ? AND surface = 'public'
                ORDER BY is_primary DESC, host
                """,
                (site_id,),
            ).fetchall()
            chosen = None
            for domain in domains:
                binding = self.binding_for_host(domain["host"])
                if binding and binding.site_id == site_id:
                    chosen = domain
                    break
            if not chosen:
                continue
            origin = chosen["canonical_origin"] or f"{scheme}://{chosen['host']}"
            design = profile_for_site(site_id) or {}
            items.append(
                {
                    "siteId": site_id,
                    "brand": published.get("brand") or profile.get("brand") or site_id,
                    "theme": published.get("theme") or design.get("theme"),
                    "href": origin.rstrip("/") + "/",
                    "phase": profile.get("phase"),
                }
            )
        return items

    def request_domain(self, site_id: str, host: str, *, owner: str, audit: dict[str, Any] | None = None) -> dict[str, Any]:
        from .domains import canonicalize_public_host, new_challenge

        host = canonicalize_public_host(host)
        existing = self.conn.execute("SELECT * FROM site_domains WHERE host = ?", (host,)).fetchone()
        if existing and existing["site_id"] != site_id:
            raise RuntimeError("duplicate host")
        token, challenge_hash, expires = new_challenge()
        with self.conn:
            if existing:
                self.conn.execute(
                    """
                    UPDATE site_domains
                    SET owner = ?, verification_state = 'pending', challenge_hash = ?, challenge_expires_at = ?,
                        tls_state = CASE WHEN tls_state = 'ready' THEN tls_state ELSE 'pending' END, last_checked_at = ?
                    WHERE host = ? AND site_id = ?
                    """,
                    (owner, challenge_hash, expires, utcnow(), host, site_id),
                )
            else:
                self.conn.execute(
                    """
                    INSERT INTO site_domains (
                      host, site_id, verified_at, is_primary, surface, owner, verification_state,
                      challenge_hash, challenge_expires_at, tls_state, redirect_policy, last_checked_at
                    ) VALUES (?, ?, NULL, 0, 'public', ?, 'pending', ?, ?, 'pending', 'none', ?)
                    """,
                    (host, site_id, owner, challenge_hash, expires, utcnow()),
                )
            self._audit(audit)
        return {"host": host, "challenge": token, "expiresAt": expires, "recordName": f"_ai-portal.{host}", "verificationState": "pending"}

    def verify_domain(self, site_id: str, host: str, *, txt_value: str | None, preauthorized: bool, audit: dict[str, Any] | None = None) -> dict[str, Any]:
        from .domains import canonicalize_public_host, hash_challenge, utcnow as domain_now

        host = canonicalize_public_host(host)
        row = self.conn.execute("SELECT * FROM site_domains WHERE host = ? AND site_id = ?", (host, site_id)).fetchone()
        if not row:
            raise KeyError("domain not found")
        if row["verification_state"] == "verified" and row["verified_at"]:
            return {"host": host, "verificationState": "verified"}
        expires = row["challenge_expires_at"]
        if expires and expires < domain_now().isoformat() and not preauthorized:
            raise ValueError("challenge expired")
        matched = False
        if preauthorized:
            matched = True
        elif txt_value and row["challenge_hash"] and hash_challenge(txt_value.strip()) == row["challenge_hash"]:
            matched = True
        if not matched:
            with self.conn:
                self.conn.execute(
                    "UPDATE site_domains SET last_checked_at = ? WHERE host = ?",
                    (utcnow(), host),
                )
            raise ValueError("verification mismatch")
        now = utcnow()
        with self.conn:
            self.conn.execute(
                """
                UPDATE site_domains
                SET verification_state = 'verified', verified_at = ?, challenge_hash = NULL, last_checked_at = ?
                WHERE host = ? AND site_id = ?
                """,
                (now, now, host, site_id),
            )
            self._audit(audit)
        return {"host": host, "verificationState": "verified", "tlsState": row["tls_state"]}

    def mark_tls_ready(self, site_id: str, host: str) -> None:
        from .domains import canonicalize_public_host

        host = canonicalize_public_host(host)
        row = self.conn.execute("SELECT 1 FROM site_domains WHERE host = ? AND site_id = ?", (host, site_id)).fetchone()
        if not row:
            raise KeyError("domain not found")
        with self.conn:
            self.conn.execute(
                "UPDATE site_domains SET tls_state = 'ready', last_checked_at = ? WHERE host = ? AND site_id = ?",
                (utcnow(), host, site_id),
            )

    def activate_domain(self, site_id: str, host: str, *, canonical_origin: str | None = None, primary: bool = False, audit: dict[str, Any] | None = None) -> dict[str, Any]:
        from .domains import canonicalize_public_host

        host = canonicalize_public_host(host)
        row = self.conn.execute("SELECT * FROM site_domains WHERE host = ? AND site_id = ?", (host, site_id)).fetchone()
        if not row:
            raise KeyError("domain not found")
        if row["verification_state"] != "verified" or not row["verified_at"]:
            raise ValueError("domain is not verified")
        if row["tls_state"] != "ready":
            raise ValueError("tls is not ready")
        site = self.conn.execute("SELECT status FROM sites WHERE site_id = ?", (site_id,)).fetchone()
        if not site:
            raise KeyError("site not found")
        pointer = self.conn.execute(
            "SELECT version FROM published_pointers WHERE site_id = ?",
            (site_id,),
        ).fetchone()
        if not pointer:
            raise ValueError("published revision required before domain activation")
        origin = canonical_origin or f"https://{host}"
        with self.conn:
            if primary:
                self.conn.execute("UPDATE site_domains SET is_primary = 0 WHERE site_id = ?", (site_id,))
            self.conn.execute(
                """
                UPDATE site_domains
                SET is_primary = CASE WHEN ? THEN 1 ELSE is_primary END,
                    canonical_origin = ?, redirect_policy = CASE WHEN ? THEN 'none' ELSE 'canonical' END,
                    last_checked_at = ?
                WHERE host = ? AND site_id = ?
                """,
                (1 if primary or row["is_primary"] else 0, origin, 1 if primary or row["is_primary"] else 0, utcnow(), host, site_id),
            )
            self.conn.execute("UPDATE sites SET status = 'active' WHERE site_id = ?", (site_id,))
            self._audit(audit)
        return {"host": host, "status": "active", "canonicalOrigin": origin}

    def disable_domain(self, site_id: str, host: str, *, audit: dict[str, Any] | None = None) -> dict[str, Any]:
        from .domains import canonicalize_public_host

        host = canonicalize_public_host(host)
        row = self.conn.execute("SELECT * FROM site_domains WHERE host = ? AND site_id = ?", (host, site_id)).fetchone()
        if not row:
            raise KeyError("domain not found")
        with self.conn:
            self.conn.execute(
                """
                UPDATE site_domains
                SET verification_state = 'disabled', verified_at = NULL, tls_state = 'pending', last_checked_at = ?
                WHERE host = ? AND site_id = ?
                """,
                (utcnow(), host, site_id),
            )
            self._audit(audit)
        return {"host": host, "verificationState": "disabled"}

    def _insert_session(
        self,
        *,
        subject_id: str,
        tenant_id: str,
        organization_id: str,
        id_token: str | None,
        expires_at: int,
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
                expires_at,
                secrets.token_urlsafe(24),
                issuer,
                sid,
                surface,
                host,
                client_id,
            ),
        )
        return session_id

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
        session_id = self._insert_session(
            subject_id=subject_id,
            tenant_id=tenant_id,
            organization_id=organization_id,
            id_token=id_token,
            expires_at=int(time.time()) + 8 * 3600,
            issuer=issuer,
            sid=sid,
            surface=surface,
            host=host,
            client_id=client_id,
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

    def rotate_session(self, session_id: str, organization_id: str, *, audit: dict[str, Any] | None = None) -> str | None:
        """Atomically revoke the old session and issue a new id/CSRF session.

        The conditional UPDATE is the concurrency fence: only one caller can
        rotate a still-active session; every other concurrent caller gets None
        and must be rejected. Audit failure rolls back the whole rotation.
        """
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM portal_sessions WHERE session_id = ? AND revoked = 0 AND expires_at > ?",
                (session_id, int(time.time())),
            ).fetchone()
            if not row:
                self.conn.rollback()
                return None
            revoked = self.conn.execute(
                "UPDATE portal_sessions SET revoked = 1 WHERE session_id = ? AND revoked = 0",
                (session_id,),
            )
            if revoked.rowcount != 1:
                self.conn.rollback()
                return None
            new_session_id = self._insert_session(
                subject_id=row["subject_id"],
                tenant_id=row["tenant_id"],
                organization_id=organization_id,
                id_token=row["id_token"],
                expires_at=row["expires_at"],
                issuer=row["issuer"] if "issuer" in row.keys() else None,
                sid=row["sid"] if "sid" in row.keys() else None,
                surface=row["surface"] if "surface" in row.keys() else None,
                host=row["host"] if "host" in row.keys() else None,
                client_id=row["client_id"] if "client_id" in row.keys() else None,
            )
            self._audit(audit)
            self.conn.commit()
            return new_session_id
        except Exception:
            self.conn.rollback()
            raise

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

    def record_launch(self, subject_id: str, organization_id: str, product_id: str, *, audit: dict[str, Any] | None = None) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO recent_launches (subject_id, organization_id, product_id, launched_at)
            VALUES (?, ?, ?, ?)
            """,
            (subject_id, organization_id, product_id, utcnow()),
        )
        self._audit(audit)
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
