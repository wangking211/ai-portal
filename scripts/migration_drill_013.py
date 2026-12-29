"""Isolated 012 -> 013 migration backup/upgrade/restore drill (006A-R1 outbox lease/consent columns).

Uses only synthetic fixture data. 1) Build 012-era DB; 2) backup + digests;
3) apply 013 twice (idempotent), verify added columns/index and unchanged data;
4) restore backup and verify pre-upgrade state matches.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from ai_portal.db import apply_migrations, connect  # noqa: E402
from content_migration_drill import backup, build_009_fixture, file_sha256, integrity, table_digests  # noqa: E402
from migration_drill_012 import TABLES, _apply_until, _migrations  # noqa: E402

NEW_COLUMNS = {
    "lead_outbox": ("lease_owner", "lease_expires_at", "fencing_token", "updated_at"),
    "leads": ("consent_id", "consent_version", "retention_expires_at", "retention_purged_at"),
}


def _columns(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _has_columns(conn) -> bool:
    return all(set(cols) <= _columns(conn, table) for table, cols in NEW_COLUMNS.items())


def _has_index(conn) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name='idx_lead_outbox_due'").fetchone() is not None


def _digest_columns(conn, columns_map: dict[str, list[str]]) -> dict[str, dict[str, object]]:
    digests: dict[str, dict[str, object]] = {}
    for table, columns in columns_map.items():
        rows = [
            json.dumps({column: row[column] for column in columns}, sort_keys=True, ensure_ascii=False)
            for row in conn.execute(f"SELECT {', '.join(columns)} FROM {table}")
        ]
        rows.sort()
        digests[table] = {"rows": len(rows), "digest": "sha256:" + hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()}
    return digests


def run_drill(workdir: Path) -> dict[str, object]:
    workdir.mkdir(parents=True, exist_ok=True)
    live = workdir / "portal-012.sqlite"
    backup_path = workdir / "portal-012.backup.sqlite"
    restored = workdir / "portal-restored.sqlite"
    for path in (live, backup_path, restored):
        if path.exists():
            path.unlink()
    build_009_fixture(live)
    conn = connect(live)
    applied = _apply_until(conn, "013_portal.sql")
    if "013_portal.sql" in _migrations(conn):
        raise RuntimeError("fixture unexpectedly includes 013")
    if _has_columns(conn):
        raise RuntimeError("fixture unexpectedly has 013 columns")
    # Add a synthetic lead/outbox row so data preservation is meaningful for these tables.
    conn.execute(
        "INSERT INTO leads (lead_id, tenant_id, site_id, consent_at, source, contact_encrypted, purpose, status, dedupe_key, idempotency_key, created_at, payload_hash, notice_version, receipt_token_hash, consent_state) "
        "VALUES ('lead-drill', 'tenant-a', 'edu', '2026-12-29T00:00:00Z', 'host', 'cipher', 'purpose', 'pending', 'dk', 'ik', '2026-12-29T00:00:00Z', 'ph', 'portal-privacy-v1', 'rh', 'granted')"
    )
    conn.execute(
        "INSERT INTO lead_outbox (event_id, lead_id, tenant_id, site_id, operation, idempotency_key, payload_hash, state, created_at) "
        "VALUES ('evt-drill', 'lead-drill', 'tenant-a', 'edu', 'handoff', 'ik', 'ph', 'queued', '2026-12-29T00:00:00Z')"
    )
    conn.commit()
    drill_tables = TABLES + ("leads", "lead_outbox", "handoff_attempts")
    pre_columns_all = {table: sorted(_columns(conn, table)) for table in drill_tables}
    pre_digests = _digest_columns(conn, pre_columns_all)
    pre_columns = {table: pre_columns_all[table] for table in NEW_COLUMNS}
    pre_integrity = integrity(conn)
    pre_migrations = _migrations(conn)
    conn.close()

    backup_hash = backup(live, backup_path)
    conn = connect(live)
    apply_migrations(conn, kind="portal")
    first = {"migrations": _migrations(conn), "hasColumns": _has_columns(conn), "hasIndex": _has_index(conn)}
    after_first = _digest_columns(conn, pre_columns_all)
    apply_migrations(conn, kind="portal")
    second = {"migrations": _migrations(conn), "hasColumns": _has_columns(conn), "hasIndex": _has_index(conn)}
    after_second = _digest_columns(conn, pre_columns_all)
    after_integrity = integrity(conn)
    conn.close()

    if file_sha256(backup_path) != backup_hash:
        raise RuntimeError("backup changed during drill")
    shutil.copyfile(backup_path, restored)
    rconn = connect(restored)
    restored_migrations = _migrations(rconn)
    restored_digests = _digest_columns(rconn, pre_columns_all)
    restored_columns = {table: sorted(_columns(rconn, table)) for table in NEW_COLUMNS}
    restored_has_columns = _has_columns(rconn)
    restored_integrity = integrity(rconn)
    rconn.close()

    return {
        "fixture": "synthetic-012 from content_migration_drill (no production data)",
        "appliedTo012": applied,
        "pre": {"migrations": pre_migrations, "columns": pre_columns, "digests": pre_digests, "integrity": pre_integrity},
        "backup": {"path": backup_path.name, "sha256": backup_hash},
        "upgrade": {
            "first": first,
            "second": second,
            "columnsAdded": first["hasColumns"] and second["hasColumns"],
            "indexCreated": first["hasIndex"] and second["hasIndex"],
            "idempotent": first == second and after_first == after_second,
            "dataUnchanged": after_first == pre_digests,
            "integrity": after_integrity,
        },
        "restore": {
            "migrations": restored_migrations,
            "columns": restored_columns,
            "matchesPreUpgrade": restored_digests == pre_digests and restored_columns == pre_columns,
            "schemaIs012": "013_portal.sql" not in restored_migrations and not restored_has_columns,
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
        report["upgrade"]["columnsAdded"]
        and report["upgrade"]["indexCreated"]
        and report["upgrade"]["idempotent"]
        and report["upgrade"]["dataUnchanged"]
        and report["upgrade"]["integrity"]["integrityCheck"] == "ok"
        and report["restore"]["matchesPreUpgrade"]
        and report["restore"]["schemaIs012"]
        and report["restore"]["integrity"]["integrityCheck"] == "ok"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
