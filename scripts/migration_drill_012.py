"""Isolated 011 -> 012 migration backup/upgrade/restore drill (005R5 R5-00).

Uses only synthetic data from content_migration_drill (no production database).
1. Build a 011-era database with catalog/binding rows.
2. Take a consistent SQLite backup and record table digests.
3. Apply pending migrations (012) twice, verify idempotency, integrity, indexes and data identity.
4. Restore the backup and verify it matches the pre-upgrade 011 state.

Usage: python scripts/migration_drill_012.py --workdir <empty dir> [--out report.json]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from ai_portal.db import _ensure_portal_columns, apply_migrations, connect  # noqa: E402
from ai_portal.paths import resource_dir  # noqa: E402
from content_migration_drill import (  # noqa: E402
    CONTENT_TABLES,
    LEGACY_TABLES,
    backup,
    build_009_fixture,
    file_sha256,
    integrity,
    table_digests,
)

TABLES = LEGACY_TABLES + CONTENT_TABLES + ("content_site_releases", "content_release_pointers", "content_scope_conflicts", "content_entity_aliases")
INDEXES = ("idx_content_entities_catalog", "idx_content_bindings_entity")


def _apply_until(conn: sqlite3.Connection, stop_before: str) -> list[str]:
    """Mirror ai_portal.db.apply_migrations but stop before one migration file."""
    applied = {row["filename"] for row in conn.execute("SELECT filename FROM schema_migrations")}
    newly: list[str] = []
    for path in sorted(resource_dir("migrations").glob("*_portal.sql")):
        if path.name >= stop_before:
            break
        if path.name in applied:
            continue
        conn.executescript(path.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO schema_migrations (filename) VALUES (?)", (path.name,))
        conn.commit()
        newly.append(path.name)
    _ensure_portal_columns(conn, "portal")
    return newly


def _migrations(conn: sqlite3.Connection) -> list[str]:
    return [row[0] for row in conn.execute("SELECT filename FROM schema_migrations ORDER BY filename")]


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def digest_columns(conn: sqlite3.Connection, columns_by_table: dict[str, list[str]]) -> dict[str, dict[str, object]]:
    """Digest only explicitly listed pre-upgrade columns so additive later columns cannot mask/change old data."""
    digests: dict[str, dict[str, object]] = {}
    for table, columns in columns_by_table.items():
        if not columns:
            digests[table] = {"rows": 0, "digest": "sha256:" + hashlib.sha256(b"").hexdigest()}
            continue
        rows = [
            json.dumps({column: row[column] for column in columns}, sort_keys=True, ensure_ascii=False, default=str)
            for row in conn.execute(f"SELECT {', '.join(columns)} FROM {table}")
        ]
        rows.sort()
        digests[table] = {"rows": len(rows), "digest": "sha256:" + hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()}
    return digests


def apply_migration_exact(conn: sqlite3.Connection, filename: str) -> bool:
    """Apply exactly one migration file (bounded drill) and record it; return True if newly applied."""
    applied = {row["filename"] for row in conn.execute("SELECT filename FROM schema_migrations")}
    if filename in applied:
        return False
    path = resource_dir("migrations") / filename
    if not path.exists():
        raise FileNotFoundError(path)
    conn.executescript(path.read_text(encoding="utf-8"))
    conn.execute("INSERT INTO schema_migrations (filename) VALUES (?)", (filename,))
    conn.commit()
    _ensure_portal_columns(conn, "portal")
    return True


def _indexes(conn: sqlite3.Connection) -> dict[str, bool]:
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    return {name: name in names for name in INDEXES}


def _plans(conn: sqlite3.Connection) -> dict[str, list[str]]:
    entity_plan = [row[-1] for row in conn.execute(
        "EXPLAIN QUERY PLAN SELECT entity_id FROM content_entities ORDER BY entity_type, stable_slug, entity_id LIMIT 51"
    )]
    binding_plan = [row[-1] for row in conn.execute(
        "EXPLAIN QUERY PLAN SELECT site_id FROM content_site_bindings WHERE entity_id = ?", ("course-gen-101",)
    )]
    return {"catalogOrder": entity_plan, "bindingByEntity": binding_plan}


def run_drill(workdir: Path) -> dict[str, object]:
    workdir.mkdir(parents=True, exist_ok=True)
    live = workdir / "portal-011.sqlite"
    backup_path = workdir / "portal-011.backup.sqlite"
    restored = workdir / "portal-restored-011.sqlite"
    for path in (live, backup_path, restored):
        if path.exists():
            raise RuntimeError(f"drill workdir must be empty: {path}")

    build_009_fixture(live)
    conn = connect(live)
    applied_to_011 = _apply_until(conn, "012_portal.sql")
    migrations_pre = _migrations(conn)
    if "012_portal.sql" in migrations_pre or "011_portal.sql" not in migrations_pre:
        raise RuntimeError(f"fixture is not at 011: {migrations_pre}")
    pre_columns = {table: _columns(conn, table) for table in TABLES}
    pre_digests = digest_columns(conn, pre_columns)
    pre_indexes = _indexes(conn)
    pre_integrity = integrity(conn)
    pre_plans = _plans(conn)
    conn.close()

    backup_hash = backup(live, backup_path)
    if file_sha256(backup_path) != backup_hash:
        raise RuntimeError("backup digest mismatch")

    conn = connect(live)
    # Exact bounded 011 -> 012 drill: never apply later migrations (013+) so future additive columns
    # cannot alter the pre/post comparison for this historical step.
    apply_migration_exact(conn, "012_portal.sql")
    migrations_after = _migrations(conn)
    first = {"migrations": migrations_after, "indexes": _indexes(conn)}
    after_first = digest_columns(conn, pre_columns)
    after_first_plans = _plans(conn)
    apply_migration_exact(conn, "012_portal.sql")
    second = {"migrations": _migrations(conn), "indexes": _indexes(conn)}
    after_second = digest_columns(conn, pre_columns)
    integrity_after = integrity(conn)
    # Explicitly assert new columns/defaults are absent for this bounded step and old columns still exist.
    after_columns = {table: _columns(conn, table) for table in TABLES}
    conn.close()

    if file_sha256(backup_path) != backup_hash:
        raise RuntimeError("backup changed during drill")
    shutil.copyfile(backup_path, restored)
    rconn = connect(restored)
    restored_migrations = _migrations(rconn)
    restored_indexes = _indexes(rconn)
    restored_digests = digest_columns(rconn, pre_columns)
    restored_columns = {table: _columns(rconn, table) for table in TABLES}
    restored_integrity = integrity(rconn)
    rconn.close()

    return {
        "fixture": "synthetic-011 from content_migration_drill (no production data)",
        "appliedTo011": applied_to_011,
        "pre": {"migrations": migrations_pre, "indexes": pre_indexes, "queryPlans": pre_plans, "digests": pre_digests, "columns": pre_columns, "integrity": pre_integrity},
        "backup": {"path": backup_path.name, "sha256": backup_hash},
        "upgrade": {
            "first": first,
            "second": second,
            "indexesCreated": all(first["indexes"][name] for name in INDEXES),
            "idempotent": first == second and after_first == after_second,
            "dataUnchanged": after_first == pre_digests,
            "oldColumnsPreserved": after_columns == pre_columns,
            "boundedTo012": "013_portal.sql" not in migrations_after,
            "queryPlans": after_first_plans,
            "indexUsedByCatalogOrder": any("idx_content_entities_catalog" in step for step in after_first_plans["catalogOrder"]),
            "indexUsedByBindingLookup": any("idx_content_bindings_entity" in step for step in after_first_plans["bindingByEntity"]),
            "integrity": integrity_after,
        },
        "restore": {
            "migrations": restored_migrations,
            "indexes": restored_indexes,
            "columns": restored_columns,
            "matchesPreMigration": restored_digests == pre_digests and restored_indexes == pre_indexes and restored_columns == pre_columns,
            "schemaIs011": "012_portal.sql" not in restored_migrations and not any(restored_indexes.values()),
            "integrity": restored_integrity,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = run_drill(args.workdir)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text)
    ok = (
        report["upgrade"]["indexesCreated"]
        and report["upgrade"]["idempotent"]
        and report["upgrade"]["dataUnchanged"]
        and report["upgrade"]["oldColumnsPreserved"]
        and report["upgrade"]["boundedTo012"]
        and report["upgrade"]["indexUsedByCatalogOrder"]
        and report["upgrade"]["indexUsedByBindingLookup"]
        and report["upgrade"]["integrity"]["integrityCheck"] == "ok"
        and report["restore"]["matchesPreMigration"]
        and report["restore"]["schemaIs011"]
        and report["restore"]["integrity"]["integrityCheck"] == "ok"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
