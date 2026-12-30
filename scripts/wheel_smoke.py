"""Smoke-test an installed ai_portal wheel: resources, migrations, and the content writer lock.

Run from outside the source tree so `ai_portal` resolves to the installed wheel.
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

import ai_portal
import jsonschema
from ai_portal.content_registry import article_schema, registry_snapshot
from ai_portal.content_store import ContentBusy, ContentConflict, ContentStore
from ai_portal.db import apply_migrations, connect, thread_connection
from ai_portal.paths import resource_dir

COURSE = {
    "id": "SMOKE-1", "slug": "smoke-1", "title": "smoke", "hours": 1, "description": "v0",
    "audience": "internal", "prerequisites": "none",
    "modules": [{"id": "m1", "title": "m1", "hours": 1, "summary": "s"}],
    "outcome": "o", "acceptance": "a", "evaluation": "e", "aiTutorRole": "r",
}


def _upsert(store: ContentStore, description: str, expected: int | None = None):
    return store.upsert_draft(
        entity_id="", entity_type="course", tenant_id="smoke-tenant", organization_id="smoke-org", locale="zh-CN",
        stable_slug="smoke-1", payload={**COURSE, "description": description}, actor="smoke",
        expected_generation=expected,
    )


def main() -> int:
    package = Path(ai_portal.__file__).resolve()
    if "site-packages" not in package.parts:
        print(f"ai_portal imported from source tree, not the wheel: {package}")
        return 1
    print("migrations:", resource_dir("migrations"))
    print("fixtures:", resource_dir("fixtures"))
    schema_path = resource_dir("schemas") / "article-v1.schema.json"
    if not schema_path.exists() or not article_schema().get("properties") or not registry_snapshot():
        print("wheel missing registry schema resources")
        return 1
    if not jsonschema.Draft202012Validator.check_schema(article_schema()) is None:
        print("article schema check failed")
        return 1
    for name in ("article-v1.schema.json", "page-v1.schema.json", "showcase-v1.schema.json"):
        schema_file = resource_dir("schemas") / name
        if not schema_file.exists():
            print("wheel missing schema:", name)
            return 1
        jsonschema.Draft202012Validator.check_schema(__import__("json").loads(schema_file.read_text(encoding="utf-8")))
    print("registry schema resources:", schema_path)
    with tempfile.TemporaryDirectory(prefix="portal-wheel-", ignore_cleanup_errors=True) as tmp:
        path = Path(tmp) / "portal.sqlite"
        conn = connect(path)
        apply_migrations(conn, kind="portal")
        apply_migrations(conn, kind="portal")
        applied = {row[0] for row in conn.execute("SELECT filename FROM schema_migrations")}
        migration_count = conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        trigger_count = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'r3a_%'"
        ).fetchone()[0]
        table_count = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchone()[0]
        showcase_trigger_count = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger' AND name IN "
            "('r3a_showcase_insert_fence', 'r3a_showcase_update_fence', 'r3a_showcase_delete_fence')"
        ).fetchone()[0]
        revocation_trigger_count = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger' AND name IN "
            "('r3a_showcase_revoked_grant_insert', 'r3a_showcase_revoked_grant_update')"
        ).fetchone()[0]
        receipt_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'showcase_revocation_receipts'"
        ).fetchone()
        conn.close()
        if (
            "021_portal.sql" not in applied
            or "022_portal.sql" not in applied
            or "023_portal.sql" not in applied
            or migration_count != 23
            or trigger_count != 14
            or showcase_trigger_count != 3
            or revocation_trigger_count != 2
            or not receipt_table
            or table_count != 40
        ):
            print(
                "migration/table/trigger fence mismatch:",
                "021_portal.sql" in applied,
                "022_portal.sql" in applied,
                "023_portal.sql" in applied,
                migration_count,
                table_count,
                trigger_count,
                showcase_trigger_count,
                revocation_trigger_count,
                bool(receipt_table),
            )
            return 1
        seed = ContentStore(thread_connection(path))
        entity_id = _upsert(seed, "v0")["entityId"]
        generation = int(seed.conn.execute("SELECT edit_generation FROM content_entities WHERE entity_id = ?", (entity_id,)).fetchone()[0])

        barrier = threading.Barrier(2)
        outcomes: list[str] = []

        def edit(label: str) -> None:
            store = ContentStore(thread_connection(path))
            barrier.wait()
            try:
                _upsert(store, label, generation)
                outcomes.append("ok")
            except ContentConflict:
                outcomes.append("conflict")
            except Exception as exc:
                outcomes.append(f"error:{type(exc).__name__}:{exc}")

        threads = [threading.Thread(target=edit, args=(name,)) for name in ("a", "b")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        if sorted(outcomes) != ["conflict", "ok"]:
            print("concurrent edit outcomes:", outcomes)
            return 1
        revisions = [row[0] for row in seed.conn.execute("SELECT revision FROM content_revisions WHERE entity_id = ? ORDER BY revision", (entity_id,))]
        if revisions != list(range(1, len(revisions) + 1)):
            print("revision sequence has gaps:", revisions)
            return 1

        busy_store = ContentStore(thread_connection(path))
        busy_store.conn.execute("PRAGMA busy_timeout = 150")
        holder = sqlite3.connect(path, isolation_level=None)
        holder.execute("BEGIN IMMEDIATE")
        try:
            _upsert(busy_store, "blocked", generation + 1)
            print("write succeeded while another connection held the writer lock")
            return 1
        except ContentBusy:
            pass
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        _upsert(busy_store, "after-busy", generation + 1)
    print("wheel smoke passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
