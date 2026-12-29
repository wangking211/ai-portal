"""Read-only inventory for 006B-01 U03 (content stacks, counts, legacy backups, manifest digest).

Only emits table/row counts, grouped counts and a SHA-256 digest of published release
identifiers/slugs/revisions. Never outputs content payloads, contact fields or PII.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TRACKED_TABLES = (
    "sites",
    "site_domains",
    "site_revisions",
    "page_revisions",
    "published_pointers",
    "media_assets",
    "content_entities",
    "content_revisions",
    "content_site_bindings",
    "content_site_releases",
    "content_release_pointers",
    "content_entity_aliases",
    "content_scope_conflicts",
    "content_import_proofs",
    "content_import_receipts",
    "content_import_receipts_v2",
    "content_relations",
    "showcase_listings",
    "showcase_org_halls",
    "content_entities_bak_009",
    "content_revisions_bak_009",
    "content_site_bindings_bak_009",
    "content_import_receipts_bak_009",
)


def _canonical_digest(rows: list[str]) -> str:
    return "sha256:" + hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()


def open_readonly_snapshot(db_path: Path) -> sqlite3.Connection:
    """Open a strictly read-only SQLite connection and start one consistent read transaction."""
    uri = "file:" + db_path.resolve().as_posix() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("BEGIN")
    return conn


def collect_inventory(db_path: Path) -> dict[str, object]:
    conn = open_readonly_snapshot(db_path)
    try:
        existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        counts = {table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]) for table in TRACKED_TABLES if table in existing}
        by_type: dict[str, dict[str, int]] = {}
        if "content_entities" in existing:
            for row in conn.execute("SELECT entity_type, state, COUNT(*) AS n FROM content_entities GROUP BY entity_type, state ORDER BY entity_type, state"):
                by_type.setdefault(row["entity_type"], {})[row["state"]] = int(row["n"])
        bindings_by_site: dict[str, int] = {}
        if "content_site_bindings" in existing:
            for row in conn.execute("SELECT site_id, COUNT(*) AS n FROM content_site_bindings GROUP BY site_id ORDER BY site_id"):
                bindings_by_site[row["site_id"]] = int(row["n"])
        releases_by_site: dict[str, int] = {}
        if "content_site_releases" in existing:
            for row in conn.execute("SELECT site_id, COUNT(*) AS n FROM content_site_releases GROUP BY site_id ORDER BY site_id"):
                releases_by_site[row["site_id"]] = int(row["n"])
        manifest_rows = [
            f"{row['site_id']}|{row['locale']}|{row['entity_id']}|{row['release_id']}|{row['entity_revision']}|{row['slug']}|{row['visible']}|{row['revoked']}"
            for row in conn.execute(
                "SELECT site_id, locale, entity_id, release_id, entity_revision, slug, visible, revoked FROM content_site_releases ORDER BY site_id, locale, entity_id, publish_event"
            )
        ] if "content_site_releases" in existing else []
        manifest_digest = _canonical_digest(manifest_rows)
        page_rows = [
            f"{row['site_id']}|{row['locale']}|{row['route']}|{row['revision']}"
            for row in conn.execute("SELECT site_id, locale, route, revision FROM page_revisions ORDER BY site_id, locale, route, revision")
        ] if "page_revisions" in existing else []
        page_digest = _canonical_digest(page_rows)
        relation_rows = [
            f"{row['from_entity_id']}|{row['relation_type']}|{row['target_type']}|{row['to_ref']}|{row['to_entity_id'] or ''}|{row['owner_scope']}|{row['revision']}"
            for row in conn.execute("SELECT * FROM content_relations ORDER BY from_entity_id, relation_type, to_ref")
        ] if "content_relations" in existing else []
        relation_digest = _canonical_digest(relation_rows)
        revision_rows: list[str] = []
        if "content_revisions" in existing:
            for row in conn.execute("SELECT entity_id, revision, source_digest, typed_payload FROM content_revisions ORDER BY entity_id, revision"):
                try:
                    canonical_payload = json.dumps(json.loads(row["typed_payload"] or "{}"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                except (TypeError, ValueError):
                    canonical_payload = str(row["typed_payload"])
                revision_rows.append(f"{row['entity_id']}|{row['revision']}|{row['source_digest'] or ''}|{canonical_payload}")
        revision_digest = _canonical_digest(revision_rows)
        pointer_rows: list[str] = []
        if "content_release_pointers" in existing:
            for row in conn.execute(
                """
                SELECT p.site_id, p.locale, p.entity_id, p.current_release_id, p.generation,
                       r.entity_revision, r.slug, r.visible, r.revoked
                FROM content_release_pointers p
                LEFT JOIN content_site_releases r ON r.release_id = p.current_release_id
                ORDER BY p.site_id, p.locale, p.entity_id
                """
            ):
                pointer_rows.append(
                    f"{row['site_id']}|{row['locale']}|{row['entity_id']}|{row['current_release_id'] or ''}|{row['generation']}|"
                    f"{row['entity_revision'] if row['entity_revision'] is not None else ''}|{row['slug'] or ''}|{row['visible'] if row['visible'] is not None else ''}|{row['revoked'] if row['revoked'] is not None else ''}"
                )
        pointer_digest = _canonical_digest(pointer_rows)
        conn.rollback()
    finally:
        conn.close()
    route_matrix = ROOT / "content" / "005r5a" / "config" / "route_matrix.csv"
    route_count = len(route_matrix.read_text(encoding="utf-8").splitlines()) - 1 if route_matrix.exists() else 0
    backup_tables = sorted(table for table in existing if table.endswith("_bak_009"))
    return {
        "mode": "READ_ONLY_SYNTHETIC_OR_ISOLATED",
        "tablesPresent": sorted(existing & set(TRACKED_TABLES)),
        "counts": counts,
        "contentEntitiesByType": by_type,
        "bindingsBySite": bindings_by_site,
        "releasesBySite": releases_by_site,
        "relationIndexRows": len(relation_rows),
        "legacyBackupTables": backup_tables,
        "routeMatrixRows": route_count,
        "digests": {
            "contentManifest": manifest_digest,
            "pageRevisions": page_digest,
            "relations": relation_digest,
            "contentRevisions": revision_digest,
            "releasePointers": pointer_digest,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not args.db.exists():
        print("database not found", file=sys.stderr)
        return 2
    report = collect_inventory(args.db)
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
