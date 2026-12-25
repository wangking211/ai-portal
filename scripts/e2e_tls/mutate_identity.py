from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--subject", default="user-alice")
    parser.add_argument("--status")
    parser.add_argument("--entitlements")
    args = parser.parse_args()
    db = Path(args.db)
    if not db.is_file():
        raise SystemExit(f"identity db missing: {db}")
    conn = sqlite3.connect(db)
    try:
        if args.status:
            conn.execute("UPDATE users SET status = ? WHERE subject_id = ?", (args.status, args.subject))
        if args.entitlements is not None:
            json.loads(args.entitlements)
            conn.execute("UPDATE users SET entitlements = ? WHERE subject_id = ?", (args.entitlements, args.subject))
        conn.commit()
        row = conn.execute(
            "SELECT status, entitlements FROM users WHERE subject_id = ?",
            (args.subject,),
        ).fetchone()
        if not row:
            raise SystemExit("subject missing")
        print(json.dumps({"status": row[0], "entitlements": json.loads(row[1])}))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
