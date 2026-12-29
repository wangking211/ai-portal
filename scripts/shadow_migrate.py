"""Isolated shadow migration CLI (006B-01-R2A): plan / apply / reconcile.

Never connects to production URLs/DSNs and never writes to the legacy source database.
Apply requires an already-copied isolated target DB plus explicit marker and allowed root.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_portal.shadow_migration import (  # noqa: E402
    apply_shadow_plan,
    plan_shadow_import,
    public_plan_summary,
    reconcile_shadow_import,
)


def _print(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=True, sort_keys=True, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Isolated page/showcase shadow migration")
    sub = parser.add_subparsers(dest="command", required=True)

    plan_parser = sub.add_parser("plan")
    plan_parser.add_argument("--source-db", required=True)
    plan_parser.add_argument("--target-db", required=True)
    plan_parser.add_argument("--site", required=True)
    plan_parser.add_argument("--locale", default="zh-CN")
    plan_parser.add_argument("--out", required=True)

    apply_parser = sub.add_parser("apply")
    apply_parser.add_argument("--source-db", required=True)
    apply_parser.add_argument("--target-db", required=True)
    apply_parser.add_argument("--plan", required=True)
    apply_parser.add_argument("--expected-hash", required=True)
    apply_parser.add_argument("--isolation-marker", required=True)
    apply_parser.add_argument("--allowed-root", default=os.environ.get("AI_PORTAL_SHADOW_ALLOWED_ROOT"))
    apply_parser.add_argument("--batch-size", type=int, default=50)

    reconcile_parser = sub.add_parser("reconcile")
    reconcile_parser.add_argument("--target-db", required=True)
    reconcile_parser.add_argument("--run-id", required=True)
    reconcile_parser.add_argument("--source-db")

    args = parser.parse_args(argv)
    if args.command == "plan":
        plan = plan_shadow_import(args.source_db, args.target_db, site_id=args.site, locale=args.locale)
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        _print(public_plan_summary(plan))
        return 0
    if args.command == "apply":
        if not args.allowed_root:
            _print({"status": "error", "error": "allowed_root_required"})
            return 2
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        try:
            result = apply_shadow_plan(
                args.source_db,
                args.target_db,
                plan,
                expected_hash=args.expected_hash,
                isolation_marker=args.isolation_marker,
                allowed_root=args.allowed_root,
                batch_size=args.batch_size,
            )
        except ValueError as exc:
            _print({"status": "error", "error": str(exc)})
            return 2
        _print(result)
        return 0 if result.get("status") in {"applied", "resumed", "already_applied"} else 1
    if args.command == "reconcile":
        _print(reconcile_shadow_import(args.target_db, args.run_id, source_db=args.source_db))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
