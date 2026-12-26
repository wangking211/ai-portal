"""Generate responsive WebP variants for existing media_assets rows (idempotent)."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ai_portal.media_upload import generate_image_variants  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    db = Path(args.db)
    data_dir = Path(args.data_dir)
    conn = sqlite3.connect(db, timeout=30)
    conn.row_factory = sqlite3.Row
    columns = {row[1] for row in conn.execute("PRAGMA table_info(media_assets)")}
    if "variants" not in columns:
        raise SystemExit("variants column missing; start the app once to apply migration 006")
    rows = conn.execute("SELECT site_id, asset_id, storage_path, variants FROM media_assets ORDER BY site_id, asset_id").fetchall()
    generated = 0
    skipped = 0
    for row in rows:
        try:
            existing = json.loads(row["variants"] or "{}")
        except json.JSONDecodeError:
            existing = {}
        if existing and not args.force:
            skipped += 1
            continue
        source = data_dir / row["storage_path"]
        if not source.is_file():
            print(f"missing source: {source}", file=sys.stderr)
            continue
        data = source.read_bytes()
        variants = generate_image_variants(data_dir, row["site_id"], row["asset_id"], data)
        with conn:
            conn.execute(
                "UPDATE media_assets SET variants = ? WHERE site_id = ? AND asset_id = ?",
                (json.dumps(variants, ensure_ascii=False, separators=(",", ":")), row["site_id"], row["asset_id"]),
            )
        generated += 1
        print(row["site_id"], row["asset_id"], sorted(variants.keys()))
    print(f"done generated={generated} skipped={skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
