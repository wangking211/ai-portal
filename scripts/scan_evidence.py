from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
SENSITIVE = re.compile(
    r"(state=|nonce=|code=|code_verifier=|access_token=|id_token=|receiptToken|撤回凭证：(?!\[redacted\])|PortalDemo!23)",
    re.IGNORECASE,
)
REQUIRED = [
    "003-e2e-results.json",
    "003-rp-cookies.json",
    "003-surface-cookies.json",
    "003-run-meta.json",
]


def main() -> int:
    missing = [name for name in REQUIRED if not (EVIDENCE / name).exists()]
    if missing:
        print("missing evidence:", ", ".join(missing))
        return 1
    leaks = []
    for path in sorted(EVIDENCE.glob("*")):
        if path.suffix.lower() not in {".json", ".txt", ".html", ".log"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if SENSITIVE.search(text):
            leaks.append(path.name)
    results = json.loads((EVIDENCE / "003-e2e-results.json").read_text(encoding="utf-8"))
    if not results or any(item.get("status") != "PASS" for item in results):
        print("e2e results are not all PASS")
        return 1
    if leaks:
        print("sensitive fields in:", ", ".join(leaks))
        return 1
    print("evidence scan passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
