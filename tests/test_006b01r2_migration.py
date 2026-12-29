from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import content_migration_drill as drill  # noqa: E402
import migration_drill_012 as drill12  # noqa: E402
from ai_portal.db import apply_migrations, connect  # noqa: E402

OLD_TABLES = drill12.TABLES


def _snapshot(conn):
    columns = {table: drill12._columns(conn, table) for table in OLD_TABLES}
    return columns, drill12.digest_columns(conn, columns)


def test_006b01r2_m00_exact_011_012_bounded_tamper_and_restore(tmp_path):
    report = drill12.run_drill(tmp_path / "drill012")
    assert report["upgrade"]["boundedTo012"] is True
    assert "012_portal.sql" in report["upgrade"]["first"]["migrations"]
    assert not any(name >= "013" for name in report["upgrade"]["first"]["migrations"])
    assert report["upgrade"]["oldColumnsPreserved"] is True
    assert report["upgrade"]["dataUnchanged"] is True
    assert report["upgrade"]["idempotent"] is True
    assert report["restore"]["schemaIs011"] is True
    assert report["restore"]["columns"] == report["pre"]["columns"]
    assert report["restore"]["matchesPreMigration"] is True

    # Simulated tampering of an old column must make the same digest comparison fail (guard is not vacuous).
    live = tmp_path / "tamper.sqlite"
    drill.build_009_fixture(live)
    conn = connect(live)
    drill12._apply_until(conn, "012_portal.sql")
    columns, before = _snapshot(conn)
    conn.execute("UPDATE content_entities SET stable_slug = stable_slug || '-tampered' WHERE rowid = (SELECT MIN(rowid) FROM content_entities)")
    conn.commit()
    after = drill12.digest_columns(conn, columns)
    assert after != before
    conn.close()


def test_006b01r2_m00_011_to_latest_and_015_to_latest_old_columns_and_new_defaults(tmp_path):
    # 011 -> latest (012..016)
    live = tmp_path / "upgrade-latest.sqlite"
    backup = tmp_path / "upgrade-latest.backup.sqlite"
    restored = tmp_path / "upgrade-latest.restored.sqlite"
    drill.build_009_fixture(live)
    conn = connect(live)
    drill12._apply_until(conn, "012_portal.sql")
    columns, before = _snapshot(conn)
    pre_counts = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in OLD_TABLES}
    pre_history = [tuple(row) for row in conn.execute("SELECT entity_id, revision, source_digest, typed_payload FROM content_revisions ORDER BY entity_id, revision")]
    conn.close()
    drill.backup(live, backup)
    conn = connect(live)
    apply_migrations(conn, kind="portal")
    columns_after = {table: drill12._columns(conn, table) for table in OLD_TABLES}
    after = drill12.digest_columns(conn, columns)
    for table, old_columns in columns.items():
        assert columns_after[table][: len(old_columns)] == old_columns, f"old columns changed for {table}"
    added = {table: columns_after[table][len(old_columns):] for table, old_columns in columns.items() if columns_after[table] != old_columns}
    assert "schema_version" in added.get("content_revisions", []), "016 should add only schema_version to content_revisions"
    assert after == before, "old column digests must be unchanged by latest migrations"
    assert {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in OLD_TABLES} == pre_counts
    assert [tuple(row) for row in conn.execute("SELECT entity_id, revision, source_digest, typed_payload FROM content_revisions ORDER BY entity_id, revision")] == pre_history
    # New additive structures exist and are null/default for historical rows.
    revision_cols = {row[1] for row in conn.execute("PRAGMA table_info(content_revisions)")}
    assert "schema_version" in revision_cols
    assert all(row[0] is None for row in conn.execute("SELECT schema_version FROM content_revisions"))
    lead_cols = {row[1] for row in conn.execute("PRAGMA table_info(leads)")}
    assert {"consent_id", "consent_version", "retention_expires_at"} <= lead_cols
    outbox_cols = {row[1] for row in conn.execute("PRAGMA table_info(lead_outbox)")}
    assert {"lease_owner", "lease_expires_at", "fencing_token"} <= outbox_cols
    attempt_cols = {row[1] for row in conn.execute("PRAGMA table_info(handoff_attempts)")}
    assert {"event_id", "operation"} <= attempt_cols
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "content_relations" in tables
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    migrations_first = drill12._migrations(conn)
    apply_migrations(conn, kind="portal")
    assert drill12._migrations(conn) == migrations_first
    assert drill12.digest_columns(conn, columns) == before
    conn.close()
    shutil.copyfile(backup, restored)
    rconn = connect(restored)
    assert "016_portal.sql" not in drill12._migrations(rconn)
    assert "schema_version" not in {row[1] for row in rconn.execute("PRAGMA table_info(content_revisions)")}
    assert drill12.digest_columns(rconn, columns) == before
    rconn.close()

    # 015 -> latest (016 only)
    live2 = tmp_path / "upgrade-015.sqlite"
    backup2 = tmp_path / "upgrade-015.backup.sqlite"
    restored2 = tmp_path / "upgrade-015.restored.sqlite"
    drill.build_009_fixture(live2)
    conn = connect(live2)
    drill12._apply_until(conn, "016_portal.sql")
    assert "015_portal.sql" in drill12._migrations(conn) and "016_portal.sql" not in drill12._migrations(conn)
    columns2, before2 = _snapshot(conn)
    conn.close()
    drill.backup(live2, backup2)
    conn = connect(live2)
    apply_migrations(conn, kind="portal")
    assert "016_portal.sql" in drill12._migrations(conn)
    assert drill12._columns(conn, "content_revisions") == columns2["content_revisions"] + ["schema_version"]
    assert drill12.digest_columns(conn, columns2) == before2
    assert all(row[0] is None for row in conn.execute("SELECT schema_version FROM content_revisions"))
    apply_migrations(conn, kind="portal")
    assert drill12.digest_columns(conn, columns2) == before2
    conn.close()
    shutil.copyfile(backup2, restored2)
    rconn = connect(restored2)
    assert "schema_version" not in {row[1] for row in rconn.execute("PRAGMA table_info(content_revisions)")}
    assert drill12.digest_columns(rconn, columns2) == before2
    rconn.close()
