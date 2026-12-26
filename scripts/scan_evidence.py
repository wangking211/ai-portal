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
    "003b-tls-nav.json",
]
TLS_SCENARIOS = {
    "tls-untrusted-browser-rejected", "tls-public-https", "tls-login-surfaces",
    "tls-negative-origin-host", "tls-edu-canonical", "tls-preview-private",
    "tls-old-sid-relogin", "tls-freeze-revoke", "tls-entitlement-revoke",
    "tls-revoke-timing",
}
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
        "003b-tls-nav.json",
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
    if profile == "tls":
        ids = [item.get("id") for item in results]
        if len(ids) != len(TLS_SCENARIOS) or set(ids) != TLS_SCENARIOS:
            write_summary(False, "TLS scenario set incomplete or duplicated", scanned)
            return 1
        try:
            nav = json.loads((EVIDENCE / "003b-tls-nav.json").read_text(encoding="utf-8"))
            if not isinstance(nav, list) or not nav:
                write_summary(False, "TLS navigation evidence missing", scanned)
                return 1
            meta = json.loads((EVIDENCE / "003b-tls-run-meta.json").read_text(encoding="utf-8"))
            revoke = json.loads((EVIDENCE / "003b-tls-revoke.json").read_text(encoding="utf-8"))
            times = [r["firstRejectMs"] for r in revoke["repeats"]]
            times.extend(revoke[k]["firstRejectMs"] for k in ("oldSid", "freeze", "entitlement"))
            valid = (
                meta["untrustedBrowserRejected"] is True
                and meta["defaultTrustRejected"] is True
                and meta["ignoreHTTPSErrors"] is False
                and meta["verifyDisabled"] is False
                and len(revoke["repeats"]) == 10
                and {r["i"] for r in revoke["repeats"]} == set(range(10))
                and all(r["logoutStatus"] in (302, 303) for r in revoke["repeats"])
                and revoke["maxRejectMs"] == max(times[:10])
                and revoke["targetMs"] == 60000
                and all(type(t) in (int, float) and 0 <= t <= 60000 for t in times)
            )
        except (KeyError, TypeError, ValueError):
            valid = False
        if not valid:
            write_summary(False, "TLS trust or revocation evidence invalid", scanned)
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
