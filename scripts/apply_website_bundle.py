"""Apply the 知习行官网 V1.0 CMS draft bundle (dry-run by default).

Examples (PowerShell, from products/ai-portal):
    python scripts/apply_website_bundle.py
    python scripts/apply_website_bundle.py --apply --mode replace --base-published 1
    python scripts/apply_website_bundle.py --apply --mode merge --expected-edit-version 3 --base-published 1

The command writes a *draft* only. Publish from the CMS after editor submit and
reviewer approval (reviewer publishing is not bypassed by this script).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from ai_portal.config import load_settings  # noqa: E402
from ai_portal.db import apply_migrations, connect  # noqa: E402
from ai_portal.website_config import DEFAULT_BUNDLE, apply_website_bundle, load_website_bundle  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate/apply content/website-v1/bundle.json as a CMS draft")
    parser.add_argument("--bundle", default=str(DEFAULT_BUNDLE))
    parser.add_argument("--site", default="corporate")
    parser.add_argument("--locale", default="zh-CN")
    parser.add_argument("--mode", choices=["merge", "replace"], default="replace")
    parser.add_argument("--apply", action="store_true", help="write the draft (default is validation only)")
    parser.add_argument("--base-published", type=int, default=None)
    parser.add_argument("--expected-edit-version", type=int, default=None)
    args = parser.parse_args()

    settings = load_settings()
    conn = connect(settings.portal_db)
    apply_migrations(conn, kind="portal")
    bundle = load_website_bundle(args.bundle)
    result = apply_website_bundle(
        conn,
        bundle,
        site_id=args.site,
        locale=args.locale,
        mode=args.mode,
        dry_run=not args.apply,
        base_published_revision=args.base_published,
        expected_edit_version=args.expected_edit_version,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
