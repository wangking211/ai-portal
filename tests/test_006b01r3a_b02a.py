"""Product-level regressions for the 006B-01-R3A-B02A CMS writer fence."""
import sqlite3
from contextlib import closing

import pytest

from ai_portal.db import apply_migrations, connect
from ai_portal.legacy_writer_guard import (
    LegacyWriterError,
    assert_legacy_writer,
    assert_no_isolated_roots,
)
from ai_portal.portal_store import PortalStore
from ai_portal.unified_activation import ActivationInvalid, read_public_snapshot
from tests.test_006b01r3_activation import _setup_target, _prepare, _review, _activate, SITE, LOCALE


def test_cms_writer_fence_and_isolation(tmp_path, monkeypatch):
    _, target, _, _ = _setup_target(tmp_path, monkeypatch)
    cand = _prepare(target, tmp_path)
    approval = _review(target, cand["candidateId"], cand["digest"], tmp_path)
    _activate(target, cand["candidateId"], cand["digest"], approval["approvalRef"], tmp_path)
    with closing(connect(target)) as conn:
        store = PortalStore(conn)
        with pytest.raises(LegacyWriterError, match="legacy_writer_disabled_in_unified_mode"):
            store.save_draft(SITE, LOCALE, "/", {}, [])
        for table in ("site_revisions", "page_revisions", "published_pointers"):
            before = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE site_id=? AND locale=?", (SITE, LOCALE)).fetchone()[0]
            assert before > 0
            with pytest.raises(sqlite3.IntegrityError, match="legacy_writer_disabled_in_unified_mode"):
                conn.execute(f"DELETE FROM {table} WHERE site_id=? AND locale=?", (SITE, LOCALE))
            conn.rollback()
            assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE site_id=? AND locale=?", (SITE, LOCALE)).fetchone()[0] == before
        other_locale = "en-US" if LOCALE != "en-US" else "zh-CN"
        assert_legacy_writer(conn, SITE, other_locale)
        assert_legacy_writer(conn, "independent-site", LOCALE)
        with pytest.raises(LegacyWriterError, match="isolated_activation_not_allowed"):
            assert_no_isolated_roots(conn, SITE)
        assert read_public_snapshot(conn, SITE, LOCALE, app_env="test")["generation"] == 1
        for env in ("staging", "production", "unknown"):
            with pytest.raises(ActivationInvalid, match="isolated_activation_not_allowed"):
                read_public_snapshot(conn, SITE, LOCALE, app_env=env)


def _seed_legacy_scope(conn: sqlite3.Connection, site_id: str, locale: str) -> None:
    conn.execute(
        "INSERT INTO site_revisions (site_id, version, state, locale, configuration, schema_version) VALUES (?, 1, 'published', ?, '{}', 'portal.cms/v2')",
        (site_id, locale),
    )
    conn.execute(
        "INSERT INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version) VALUES (?, '/', 1, ?, '{}', '[]', 'portal.cms/v2')",
        (site_id, locale),
    )
    conn.execute("INSERT INTO published_pointers (site_id, locale, version) VALUES (?, ?, 1)", (site_id, locale))


def _insert_root(conn: sqlite3.Connection, site_id: str, locale: str, mode: str) -> None:
    conn.execute(
        """INSERT INTO site_activation_roots
           (scope_key, site_id, tenant_id, organization_id, locale, writer_mode, generation, activation_id, manifest_digest, updated_at)
           VALUES (?, ?, 't', 'o', ?, ?, 1, NULL, NULL, '2026-01-01T00:00:00Z')""",
        (f"t:o|{site_id}|{locale}", site_id, locale, mode),
    )


def test_trigger_fence_all_dml_modes_scope_isolation_and_unknown_authority(tmp_path):
    path = tmp_path / "fence.sqlite"
    with closing(connect(path)) as conn:
        apply_migrations(conn, kind="portal")
        apply_migrations(conn, kind="portal")  # idempotent re-apply
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name LIKE 'r3a_%'").fetchone()[0] == 14
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE filename = '021_portal.sql'").fetchone()
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE filename = '022_portal.sql'").fetchone()
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE filename = '023_portal.sql'").fetchone()
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 23
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0] == 40
        for site_id, locale in (("a", "zh-CN"), ("a", "en-US"), ("b", "zh-CN")):
            _seed_legacy_scope(conn, site_id, locale)
        _insert_root(conn, "a", "zh-CN", "ISOLATED_UNIFIED")
        _insert_root(conn, "a", "en-US", "LEGACY")
        _insert_root(conn, "b", "zh-CN", "LEGACY")
        conn.commit()

        with pytest.raises(LegacyWriterError) as exc:
            assert_legacy_writer(conn, "a", "zh-CN")
        assert exc.value.code == "legacy_writer_disabled_in_unified_mode"
        assert_legacy_writer(conn, "a", "en-US")
        assert_legacy_writer(conn, "b", "zh-CN")
        with pytest.raises(LegacyWriterError) as exc:
            assert_no_isolated_roots(conn, "a")
        assert exc.value.code == "isolated_activation_not_allowed"

        protected = {
            "site_revisions": [
                "INSERT INTO site_revisions (site_id, version, state, locale, configuration, schema_version) VALUES ('a', 2, 'draft', 'zh-CN', '{}', 'portal.cms/v2')",
                "UPDATE site_revisions SET state = 'draft' WHERE site_id = 'a' AND locale = 'zh-CN'",
                "DELETE FROM site_revisions WHERE site_id = 'a' AND locale = 'zh-CN'",
                "INSERT OR REPLACE INTO site_revisions (site_id, version, state, locale, configuration, schema_version) VALUES ('a', 1, 'draft', 'zh-CN', '{}', 'portal.cms/v2')",
                "UPDATE site_revisions SET locale = 'zh-CN' WHERE site_id = 'a' AND locale = 'en-US'",
                "UPDATE site_revisions SET locale = 'en-US' WHERE site_id = 'a' AND locale = 'zh-CN'",
            ],
            "page_revisions": [
                "INSERT INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version) VALUES ('a', '/new', 1, 'zh-CN', '{}', '[]', 'portal.cms/v2')",
                "UPDATE page_revisions SET seo = '{\"title\":\"x\"}' WHERE site_id = 'a' AND locale = 'zh-CN'",
                "DELETE FROM page_revisions WHERE site_id = 'a' AND locale = 'zh-CN'",
                "INSERT OR REPLACE INTO page_revisions (site_id, route, revision, locale, seo, blocks, schema_version) VALUES ('a', '/', 1, 'zh-CN', '{}', '[]', 'portal.cms/v2')",
                "UPDATE page_revisions SET locale = 'zh-CN' WHERE site_id = 'a' AND locale = 'en-US'",
                "UPDATE page_revisions SET locale = 'en-US' WHERE site_id = 'a' AND locale = 'zh-CN'",
            ],
            "published_pointers": [
                "INSERT OR REPLACE INTO published_pointers (site_id, locale, version) VALUES ('a', 'zh-CN', 2)",
                "UPDATE published_pointers SET version = 2 WHERE site_id = 'a' AND locale = 'zh-CN'",
                "DELETE FROM published_pointers WHERE site_id = 'a' AND locale = 'zh-CN'",
                "INSERT INTO published_pointers (site_id, locale, version) VALUES ('a', 'zh-CN', 2)",
                "UPDATE published_pointers SET locale = 'zh-CN' WHERE site_id = 'a' AND locale = 'en-US'",
                "UPDATE published_pointers SET locale = 'en-US' WHERE site_id = 'a' AND locale = 'zh-CN'",
            ],
        }
        for table, statements in protected.items():
            for statement in statements:
                with pytest.raises(sqlite3.IntegrityError, match="legacy_writer_disabled_in_unified_mode"):
                    conn.execute(statement)
                conn.rollback()

        # Independent scopes remain writable; protected unified rows stay unchanged.
        conn.execute("UPDATE page_revisions SET seo = '{\"title\":\"allowed\"}' WHERE (site_id = 'a' AND locale = 'en-US') OR (site_id = 'b' AND locale = 'zh-CN')")
        conn.execute("UPDATE published_pointers SET version = 9 WHERE (site_id = 'a' AND locale = 'en-US') OR (site_id = 'b' AND locale = 'zh-CN')")
        conn.commit()
        assert conn.execute("SELECT seo FROM page_revisions WHERE site_id = 'a' AND locale = 'zh-CN'").fetchone()[0] == "{}"
        assert conn.execute("SELECT version FROM published_pointers WHERE site_id = 'a' AND locale = 'zh-CN'").fetchone()[0] == 1

        # Unknown authority fails closed at application and SQL layers.
        conn.execute("UPDATE site_activation_roots SET writer_mode = 'UNKNOWN' WHERE site_id = 'a' AND locale = 'zh-CN'")
        conn.commit()
        with pytest.raises(LegacyWriterError) as exc:
            assert_legacy_writer(conn, "a", "zh-CN")
        assert exc.value.code == "writer_authority_invalid"
        with pytest.raises(sqlite3.IntegrityError, match="legacy_writer_disabled_in_unified_mode"):
            conn.execute("DELETE FROM page_revisions WHERE site_id = 'a' AND locale = 'zh-CN'")
        conn.rollback()

        # Explicit rollback to LEGACY reopens only that scope.
        conn.execute("UPDATE site_activation_roots SET writer_mode = 'LEGACY' WHERE site_id = 'a' AND locale = 'zh-CN'")
        conn.commit()
        assert_no_isolated_roots(conn)
        assert_legacy_writer(conn, "a", "zh-CN")
        conn.execute("UPDATE page_revisions SET seo = '{\"title\":\"restored\"}' WHERE site_id = 'a' AND locale = 'zh-CN'")
        conn.commit()

    unavailable = sqlite3.connect(":memory:")
    unavailable.row_factory = sqlite3.Row
    try:
        for fn in (lambda: assert_legacy_writer(unavailable, "a", "zh-CN"), lambda: assert_no_isolated_roots(unavailable, "a")):
            with pytest.raises(LegacyWriterError) as exc:
                fn()
            assert exc.value.code == "writer_authority_unavailable"
    finally:
        unavailable.close()


def test_two_connection_writer_lock_and_post_commit_visibility(tmp_path):
    path = tmp_path / "two-connections.sqlite"
    with closing(connect(path)) as owner:
        apply_migrations(owner, kind="portal")
        _seed_legacy_scope(owner, "a", "zh-CN")
        _insert_root(owner, "a", "zh-CN", "LEGACY")
        owner.commit()
        contender = sqlite3.connect(path, timeout=0)
        contender.row_factory = sqlite3.Row
        try:
            assert_legacy_writer(contender, "a", "zh-CN")
            owner.execute("BEGIN IMMEDIATE")
            owner.execute(
                "UPDATE site_activation_roots SET writer_mode = 'ISOLATED_UNIFIED' WHERE site_id = 'a' AND locale = 'zh-CN'"
            )
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                contender.execute(
                    "UPDATE page_revisions SET seo = '{\"title\":\"x\"}' WHERE site_id = 'a' AND locale = 'zh-CN'"
                )
            contender.rollback()
            owner.commit()
            with pytest.raises(sqlite3.IntegrityError, match="legacy_writer_disabled_in_unified_mode"):
                contender.execute(
                    "UPDATE page_revisions SET seo = '{\"title\":\"x\"}' WHERE site_id = 'a' AND locale = 'zh-CN'"
                )
            contender.rollback()
            assert contender.execute(
                "SELECT seo FROM page_revisions WHERE site_id = 'a' AND locale = 'zh-CN'"
            ).fetchone()[0] == "{}"
        finally:
            contender.close()
