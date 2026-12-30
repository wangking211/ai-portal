"""Product-level regressions; copy to repository tests/ after patch + migration."""
import sqlite3
from contextlib import closing
import pytest
from ai_portal.db import connect
from ai_portal.legacy_writer_guard import LegacyWriterError, assert_legacy_writer, assert_no_isolated_roots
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
