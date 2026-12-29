"""Operational entrypoint for 006A lead handoff delivery.

Real AICourse handoff is BLOCKED_REAL_SOURCE until a signed source contract exists
(owner, authority, deployedSha, origin, routes, issuer/aud, secretRef, schema and
revocation contract). This script fails closed and never sends network requests
while the gate is closed. Isolated tests exercise the state machine with a
synthetic in-process transport instead.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_portal.source_gate import validate_source_gate  # noqa: E402


def main() -> int:
    manifest = json.loads((ROOT / "content" / "006a" / "config" / "source_gate.json").read_text(encoding="utf-8"))
    report = validate_source_gate(manifest)
    aicourse = next((item for item in report["sources"] if item["product"] == "AICourse"), None)
    if not aicourse or aicourse["status"] != "READY":
        print("BLOCKED_REAL_SOURCE: AICourse handoff contract is not signed; no request sent")
        return 2
    print("BLOCKED_REAL_SOURCE: real AICourse transport is out of scope for the 006A synthetic sandbox")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
