from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path(os.environ.get("AI_PORTAL_EVIDENCE_DIR", str(ROOT / "evidence")))
SENSITIVE = re.compile(
    r"(state=|nonce=|code=|code_verifier=|access_token=|id_token=|receiptToken|撤回凭证：(?!\[redacted\])|PortalDemo!23|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY)",
    re.IGNORECASE,
)
HTTP_REQUIRED = [
    "003-e2e-results.json",
    "003-rp-cookies.json",
    "003-surface-cookies.json",
    "003-run-meta.json",
]
TLS_REQUIRED = [
    "003b-tls-results.json",
    "003b-tls-cookies.json",
    "003b-tls-run-meta.json",
    "003b-tls-revoke.json",
]
SAFE_UPLOAD = {
    "http": [
        "003-e2e-results.json",
        "003-rp-cookies.json",
        "003-surface-cookies.json",
        "003-run-meta.json",
        "003-e2e-self-check.json",
    ],
    "tls": [
        "003b-tls-results.json",
        "003b-tls-cookies.json",
        "003b-tls-run-meta.json",
        "003b-tls-revoke.json",
        "scan-summary.json",
    ],
}


def _profile() -> str:
    if "--tls" in sys.argv or os.environ.get("AI_PORTAL_SCAN_PROFILE") == "tls":
        return "tls"
    return "http"


def write_summary(ok: bool, reason: str, files: list[str]) -> None:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    payload = {
        "ok": ok,
        "reason": reason,
        "files": files,
        "profile": _profile(),
    }
    (EVIDENCE / "scan-summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


def main() -> int:
    profile = _profile()
    required = TLS_REQUIRED if profile == "tls" else HTTP_REQUIRED
    missing = [name for name in required if not (EVIDENCE / name).exists()]
    if missing:
        write_summary(False, "missing evidence", missing)
        print("missing evidence:", ", ".join(missing))
        return 1
    leaks = []
    scanned = []
    for path in sorted(EVIDENCE.glob("*")):
        if path.name == "scan-summary.json":
            continue
        if path.suffix.lower() not in {".json", ".txt", ".html", ".log", ".pem", ".crt", ".key"}:
            continue
        scanned.append(path.name)
        text = path.read_text(encoding="utf-8", errors="replace")
        if SENSITIVE.search(text):
            leaks.append(path.name)
    results_name = "003b-tls-results.json" if profile == "tls" else "003-e2e-results.json"
    results = json.loads((EVIDENCE / results_name).read_text(encoding="utf-8"))
    if not results or any(item.get("status") != "PASS" for item in results):
        write_summary(False, "results are not all PASS", scanned)
        print("e2e results are not all PASS")
        return 1
    if leaks:
        write_summary(False, "sensitive fields present", leaks)
        print("sensitive fields in:", ", ".join(leaks))
        return 1
    allowed = [name for name in SAFE_UPLOAD[profile] if (EVIDENCE / name).exists()]
    extras = []
    if profile == "http":
        extras = [path.name for path in sorted(EVIDENCE.glob("003-*.png"))]
    write_summary(True, "evidence scan passed", allowed + extras)
    print("evidence scan passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
