"""Isolated 009 -> 010/011 content migration and backup/restore drill.

Builds a synthetic 009-era database (no production data), backs it up, migrates twice,
checks isolation, integrity and public read paths, then restores the backup and proves
the restored copy matches the pre-migration state. Never point this at a real database.

Usage: python scripts/content_migration_drill.py --workdir <empty dir> [--out report.json]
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

from ai_portal.content_ids import internal_entity_id  # noqa: E402
from ai_portal.content_public import resolve_content_ref, typed_sitemap_routes  # noqa: E402
from ai_portal.content_store import ContentStore  # noqa: E402
from ai_portal.db import _ensure_portal_columns, apply_migrations, connect  # noqa: E402
from ai_portal.paths import resource_dir  # noqa: E402

NOW = "2026-12-01T00:00:00Z"
LEGACY_TABLES = ("sites", "site_revisions", "published_pointers", "page_revisions")
CONTENT_TABLES = ("content_entities", "content_revisions", "content_site_bindings", "content_import_receipts")


def _course(slug: str, title: str) -> str:
    return json.dumps(
        {
            "id": slug.upper(),
            "slug": slug,
            "title": title,
            "hours": 2.0,
            "description": "合成迁移演练课程",
            "audience": "演练",
            "prerequisites": "无",
            "teachingMode": "规划教学",
            "modules": [{"id": "m1", "title": "导入", "hours": 2.0, "summary": "演练"}],
            "outcome": "完成",
            "acceptance": "提交",
            "evaluation": "人工",
            "aiTutorRole": "辅助",
            "teacherRefs": [],
            "relatedProgramRefs": [],
            "projectRefs": [],
            "direction": slug.split("-")[0],
        },
        ensure_ascii=False,
    )


def build_009_fixture(path: Path) -> dict[str, str]:
    conn = connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (filename TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
    for migration in sorted(resource_dir("migrations").glob("*_portal.sql")):
        if migration.name >= "010":
            break
        conn.executescript(migration.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO schema_migrations (filename) VALUES (?)", (migration.name,))
    _ensure_portal_columns(conn, "portal")
    sites = [
        ("edu", "tenant-a", "org-a"),
        ("corp", "tenant-b", "org-b"),
        ("lab", "tenant-a", "org-lab"),
    ]
    for site_id, tenant, org in sites:
        conn.execute(
            "INSERT INTO sites (site_id, tenant_id, slug, status, locale, theme, canonical_base, organization_id) VALUES (?, ?, ?, 'active', 'zh-CN', 'education', NULL, ?)",
            (site_id, tenant, site_id, org),
        )
        conn.execute(
            "INSERT INTO site_revisions (site_id, version, state, locale, configuration, published_at, reviewer) VALUES (?, 1, 'published', 'zh-CN', '{}', ?, 'legacy')",
            (site_id, NOW),
        )
        conn.execute("INSERT INTO published_pointers (site_id, locale, version) VALUES (?, 'zh-CN', 1)", (site_id,))
        conn.execute(
            "INSERT INTO page_revisions (site_id, route, revision, locale, seo, blocks) VALUES (?, '/', 1, 'zh-CN', '{}', '[]')",
            (site_id,),
        )
    collision_target = internal_entity_id("tenant-a:org-a", "course", "zh-CN", "col")
    entities = [
        # entity_id, tenant, org, slug, revision state, created_at
        ("course-gen-101", "tenant-a", "org-a", "gen-101", "published", "2026-01-01T00:00:00Z"),
        ("course-gen-101-b", "tenant-b", "org-b", "gen-101", "published", "2026-01-02T00:00:00Z"),
        ("course-draft-x", "tenant-a", "org-a", "draft-x", "draft", "2026-01-03T00:00:00Z"),
        ("course-col", "tenant-a", "org-a", "col", "published", "2026-01-04T00:00:00Z"),
        (collision_target, "tenant-b", "org-b", "col-y", "published", "2026-01-05T00:00:00Z"),
    ]
    for entity_id, tenant, org, slug, state, created in entities:
        conn.execute(
            """
            INSERT INTO content_entities (entity_id, entity_type, tenant_id, organization_id, locale, stable_slug, source_owner, source_id,
              current_revision, state, availability, archived, import_hash, created_at, updated_at)
            VALUES (?, 'course', ?, ?, 'zh-CN', ?, 'catalog', NULL, 1, ?, 'planned', 0, NULL, ?, ?)
            """,
            (entity_id, tenant, org, slug, state, created, created),
        )
        conn.execute(
            """
            INSERT INTO content_revisions (entity_id, revision, edit_version, source_revision, source_digest, field_provenance, typed_payload, actor, state, created_at)
            VALUES (?, 1, 1, NULL, ?, '{}', ?, 'legacy', ?, ?)
            """,
            (entity_id, "sha256:" + hashlib.sha256(slug.encode()).hexdigest(), _course(slug, f"演练 {slug}"), state, created),
        )
    conn.execute(
        "INSERT INTO content_revisions (entity_id, revision, edit_version, source_revision, source_digest, field_provenance, typed_payload, actor, state, created_at) VALUES ('course-gone', 1, 1, NULL, NULL, '{}', '{}', 'legacy', 'draft', ?)",
        (NOW,),
    )
    bindings = [
        ("edu", "course-gen-101", "gen-101"),
        ("corp", "course-gen-101", "gen-101-cross"),
        ("lab", "course-gen-101", "gen-101"),
        ("corp", "course-gen-101-b", "gen-101"),
        ("edu", "course-draft-x", "draft-x"),
        ("edu", "course-ghost", "ghost"),
        ("edu", "course-col", "col"),
        ("corp", collision_target, "col-y"),
    ]
    for site_id, entity_id, slug in bindings:
        conn.execute(
            """
            INSERT INTO content_site_bindings (site_id, entity_id, locale, pinned_revision, published_pointer, approved_override, visible, ordering, slug, edit_version, updated_at)
            VALUES (?, ?, 'zh-CN', 1, 1, '{}', 1, 0, ?, 1, ?)
            """,
            (site_id, entity_id, slug, NOW),
        )
    conn.execute(
        "INSERT INTO content_import_receipts (idempotency_key, dry_run_hash, site_id, actor, result_json, created_at) VALUES ('legacy-1', 'h', 'edu', 'legacy', '{}', ?)",
        (NOW,),
    )
    conn.commit()
    conn.close()
    return {"collisionTarget": collision_target}


def file_sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def table_digests(conn: sqlite3.Connection, tables: tuple[str, ...]) -> dict[str, dict[str, object]]:
    digests: dict[str, dict[str, object]] = {}
    for table in tables:
        rows = [json.dumps(dict(row), sort_keys=True, ensure_ascii=False) for row in conn.execute(f"SELECT * FROM {table}")]
        rows.sort()
        digests[table] = {"rows": len(rows), "digest": "sha256:" + hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()}
    return digests


def backup(source: Path, target: Path) -> str:
    src = sqlite3.connect(source)
    dst = sqlite3.connect(target)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    return file_sha256(target)


def integrity(conn: sqlite3.Connection) -> dict[str, object]:
    return {
        "integrityCheck": conn.execute("PRAGMA integrity_check").fetchone()[0],
        "foreignKeyViolations": len(conn.execute("PRAGMA foreign_key_check").fetchall()),
        "releasesWithoutEntity": conn.execute(
            "SELECT COUNT(*) FROM content_site_releases r LEFT JOIN content_entities e ON e.entity_id = r.entity_id WHERE e.entity_id IS NULL"
        ).fetchone()[0],
        "pointersWithoutRelease": conn.execute(
            "SELECT COUNT(*) FROM content_release_pointers p LEFT JOIN content_site_releases r ON r.release_id = p.current_release_id WHERE p.current_release_id IS NOT NULL AND r.release_id IS NULL"
        ).fetchone()[0],
        "duplicateOwnerSlugs": conn.execute(
            "SELECT COUNT(*) FROM (SELECT owner_scope, entity_type, locale, stable_slug FROM content_entities GROUP BY 1, 2, 3, 4 HAVING COUNT(*) > 1)"
        ).fetchone()[0],
    }


def public_view(store: ContentStore) -> dict[str, object]:
    def slug_entity(site_id: str, slug: str) -> str | None:
        item = store.published_by_slug(site_id, "zh-CN", slug)
        return item["entityId"] if item else None

    ref = resolve_content_ref(store, "edu", "zh-CN", {"entityId": "course-gen-101"})
    return {
        "edu/gen-101": slug_entity("edu", "gen-101"),
        "corp/gen-101": slug_entity("corp", "gen-101"),
        "corp/gen-101-cross": slug_entity("corp", "gen-101-cross"),
        "lab/gen-101": slug_entity("lab", "gen-101"),
        "edu/draft-x": slug_entity("edu", "draft-x"),
        "edu/ghost": slug_entity("edu", "ghost"),
        "edu/col": slug_entity("edu", "col"),
        "corp/col-y": slug_entity("corp", "col-y"),
        "edu.sitemap": typed_sitemap_routes(store, "edu", "zh-CN"),
        "corp.sitemap": typed_sitemap_routes(store, "corp", "zh-CN"),
        "lab.sitemap": typed_sitemap_routes(store, "lab", "zh-CN"),
        "edu.legacyAliasRef": ref["entityId"] if ref else None,
    }


def run_drill(workdir: Path) -> dict[str, object]:
    workdir.mkdir(parents=True, exist_ok=True)
    live = workdir / "portal-009.sqlite"
    backup_path = workdir / "portal-009.backup.sqlite"
    restored = workdir / "portal-restored.sqlite"
    for path in (live, backup_path, restored):
        if path.exists():
            raise RuntimeError(f"drill workdir must be empty: {path}")
    fixture = build_009_fixture(live)
    pre = connect(live)
    pre_digests = table_digests(pre, LEGACY_TABLES + CONTENT_TABLES)
    pre.close()
    backup_hash = backup(live, backup_path)

    conn = connect(live)
    apply_migrations(conn, kind="portal")
    first = ContentStore(conn).migration_report
    after_first = table_digests(conn, LEGACY_TABLES + ("content_entities", "content_site_bindings", "content_site_releases", "content_release_pointers", "content_scope_conflicts", "content_entity_aliases"))
    second = ContentStore(conn).migration_report
    after_second = table_digests(conn, tuple(after_first))
    store = ContentStore(conn)
    conflicts = store.list_conflicts()
    view = public_view(store)
    checks = integrity(conn)
    legacy_after = {table: after_second[table] for table in LEGACY_TABLES}
    conn.close()

    if file_sha256(backup_path) != backup_hash:
        raise RuntimeError("backup changed during drill")
    shutil.copyfile(backup_path, restored)
    rconn = connect(restored)
    restored_digests = table_digests(rconn, LEGACY_TABLES + CONTENT_TABLES)
    restored_has_010 = rconn.execute("SELECT 1 FROM sqlite_master WHERE name = 'content_site_releases'").fetchone() is not None
    rconn.close()

    return {
        "fixture": "synthetic-009 (no production data)",
        "collisionTarget": fixture["collisionTarget"],
        "backup": {"path": backup_path.name, "sha256": backup_hash},
        "firstRun": first,
        "secondRun": second,
        "rerunStable": after_first == after_second,
        "conflicts": [{"kind": item["kind"], "entityId": item["entityId"], "siteId": item["siteId"]} for item in conflicts],
        "publicView": view,
        "integrity": checks,
        "legacyCmsUnchanged": all(legacy_after[t] == pre_digests[t] for t in LEGACY_TABLES),
        "restore": {
            "matchesPreMigration": restored_digests == pre_digests,
            "schemaIs009": not restored_has_010,
            "tables": restored_digests,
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
        report["rerunStable"]
        and report["legacyCmsUnchanged"]
        and report["restore"]["matchesPreMigration"]
        and report["integrity"]["integrityCheck"] == "ok"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
