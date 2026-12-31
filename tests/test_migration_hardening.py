from __future__ import annotations

import hashlib
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import pytest

from ai_portal import db as db_module
from ai_portal.db import MigrationChecksumError, apply_migrations, connect


def _migration_dir(tmp_path: Path, monkeypatch) -> Path:
    directory = tmp_path / "migrations"
    directory.mkdir()
    monkeypatch.setattr(db_module, "resource_dir", lambda name: directory)
    return directory


def test_apply_migrations_records_checksums_and_legacy_rows_backfill(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite"
    with closing(connect(path)) as conn:
        # Simulate an old database created before checksum tracking existed.
        conn.execute(
            "CREATE TABLE schema_migrations (filename TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        migrations = sorted(db_module.resource_dir("migrations").glob("*_portal.sql"))
        first = migrations[0]
        conn.executescript(first.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO schema_migrations (filename) VALUES (?)", (first.name,))
        conn.commit()
        apply_migrations(conn, kind="portal")
        rows = {
            row["filename"]: row["checksum"]
            for row in conn.execute("SELECT filename, checksum FROM schema_migrations")
        }
        assert len(rows) == len(migrations) == 24
        for migration in migrations:
            assert rows[migration.name] == hashlib.sha256(migration.read_bytes()).hexdigest()
        apply_migrations(conn, kind="portal")
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == len(migrations)


def test_apply_migrations_rejects_modified_applied_migration(tmp_path, monkeypatch):
    directory = _migration_dir(tmp_path, monkeypatch)
    migration = directory / "001_portal.sql"
    migration.write_text("CREATE TABLE hardening_one (id TEXT PRIMARY KEY);\n", encoding="utf-8")
    path = tmp_path / "tamper.sqlite"
    with closing(connect(path)) as conn:
        apply_migrations(conn, kind="portal")
        original = migration.read_text(encoding="utf-8")
        migration.write_text(original + "ALTER TABLE hardening_one ADD COLUMN extra TEXT;\n", encoding="utf-8")
        with pytest.raises(MigrationChecksumError, match="001_portal.sql"):
            apply_migrations(conn, kind="portal")
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 1
        assert [row[1] for row in conn.execute("PRAGMA table_info(hardening_one)")] == ["id"]
        migration.write_text(original, encoding="utf-8")
        apply_migrations(conn, kind="portal")


def test_apply_migrations_rolls_back_partial_ddl_and_ledger_on_failure(tmp_path, monkeypatch):
    directory = _migration_dir(tmp_path, monkeypatch)
    (directory / "001_portal.sql").write_text(
        "CREATE TABLE hardening_good (id TEXT PRIMARY KEY);\n"
        "INSERT INTO missing_table_should_fail VALUES (1);\n",
        encoding="utf-8",
    )
    path = tmp_path / "rollback.sqlite"
    with closing(connect(path)) as conn:
        with pytest.raises(sqlite3.OperationalError):
            apply_migrations(conn, kind="portal")
        assert conn.in_transaction is False
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hardening_good'").fetchone() is None
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 0


def test_apply_migrations_serializes_concurrent_startup(tmp_path, monkeypatch):
    directory = _migration_dir(tmp_path, monkeypatch)
    (directory / "001_portal.sql").write_text(
        "CREATE TABLE hardening_thread (id TEXT PRIMARY KEY);\n",
        encoding="utf-8",
    )
    path = tmp_path / "concurrent.sqlite"
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def worker():
        conn = connect(path)
        try:
            barrier.wait(timeout=10)
            apply_migrations(conn, kind="portal")
        except BaseException as exc:  # pragma: no cover - asserted below
            errors.append(exc)
        finally:
            conn.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert not errors
    with closing(connect(path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 1
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hardening_thread'").fetchone()
        apply_migrations(conn, kind="portal")
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 1
