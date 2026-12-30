from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path(os.environ.get("AI_PORTAL_EVIDENCE_DIR", str(ROOT / "evidence")))
ROUTE_MATRIX = ROOT / "content" / "005r5a" / "config" / "route_matrix.csv"
SENSITIVE = re.compile(
    r"(state=|nonce=|code=|code_verifier=|access_token=|id_token=|receiptToken|撤回凭证：(?!\[redacted\])|PortalDemo!23|R5aFixture!"
    r"|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|content-preview/[A-Za-z0-9_.~-]{16,}|Bearer [A-Za-z0-9._~+/-]{12,}"
    r"|(?<!\d)1[3-9]\d{9}(?!\d)"
    r"|[A-Za-z0-9._%+-]+@(?!(?:[A-Za-z0-9-]+\.)*(?:test|example|invalid|localhost)\b)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)",
    re.IGNORECASE,
)
HTTP_REQUIRED = [
    "003-e2e-results.json",
    "003-rp-cookies.json",
    "003-surface-cookies.json",
    "003-run-meta.json",
]
R3_REQUIRED = [
    "005r3-e2e-results.json",
    "005r3-e2e-self-check.json",
    "005r3-run-meta.json",
]
R5A_REQUIRED = [
    "005r5a-e2e-results.json",
    "005r5a-e2e-self-check.json",
    "005r5a-route-results.json",
    "005r5a-run-meta.json",
    "005r5a-fixture-manifest.json",
]
R5A_ROUTE_FIELDS = (
    "siteId",
    "host",
    "route",
    "width",
    "locale",
    "expectedContent",
    "status",
    "actualStatus",
    "canonical",
    "buildId",
    "testedSha",
    "screenshotPath",
    "errorCode",
)
R5A_ALLOWED_HOSTS = {
    f"{site_id}.r5.portal.test"
    for site_id in (
        "education",
        "ai-engineer",
        "college-talent",
        "enterprise-ai",
        "career-skills",
        "educator-ai",
        "global-education",
        "youth-ai",
    )
}
R402_REQUIRED = [
    "r402-e2e-results.json",
    "r402-e2e-self-check.json",
    "r402-viewport-results.json",
    "r402-run-meta.json",
    "r402-fixture-manifest.json",
    "r402-perf-results.json",
]
R402_VIEWPORT_FIELDS = (
    "siteId",
    "host",
    "width",
    "route",
    "pageKind",
    "status",
    "actualStatus",
    "buildId",
    "testedSha",
    "screenshotPath",
    "overflow",
    "tapViolations",
    "contrastMin",
    "mainCount",
    "h1Count",
    "errorCode",
)
R402_WIDTHS = {360, 390, 430, 768, 1280, 1440}
R402_REQUIRED_RESULT_IDS = {
    "R402-V01-theme-layout-matrix",
    "R402-V02-viewport-screenshot-matrix",
    "R402-V03-solution-blocks",
    "R402-V04-course-directory-detail",
    "R402-V04-catalog-filter-empty-return",
    "R402-V04-program-elective-and-stage",
    "R402-V04-program-product-faculty-project-contact",
    "R402-V05-catalog-236-modules",
    "R402-V07-mobile-menu-keyboard-touch",
    "R402-V08-preview-inert-and-public-isolation",
    "R402-V09-negative-isolation",
    "R402-V11-special-suite-matrix",
    "R402-V12-performance-a11y-evidence",
}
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
def validate_r402_evidence(results: object, self_check: object, meta: dict, manifest: dict, viewport_rows: object, perf: object) -> tuple[bool, str]:
    if not isinstance(results, list) or len(results) < 12:
        return False, "R4-02 results must contain at least 12 records"
    if any(not isinstance(item, dict) or item.get("status") != "PASS_FIXTURE" for item in results):
        return False, "R4-02 results are not all PASS_FIXTURE"
    ids = {item.get("id") for item in results}
    if not R402_REQUIRED_RESULT_IDS.issubset(ids):
        return False, "R4-02 required result IDs missing"
    if not isinstance(self_check, list) or not any(isinstance(item, dict) and item.get("status") == "FAIL" for item in self_check):
        return False, "R4-02 intentional self-check failure missing"
    if (
        meta.get("script") != "e2e_r402.mjs"
        or meta.get("exit") != 0
        or meta.get("intentionalFailExit") in (0, None)
        or not meta.get("buildId")
        or not meta.get("testedSha")
        or not meta.get("runId")
        or meta.get("mode") != "TEST_FIXTURE_ONLY"
        or meta.get("realTlsClaimed") is not False
        or meta.get("productionActivation") is not False
        or meta.get("evidenceProfile") != "r402"
        or meta.get("expectedSites") != 8
        or meta.get("expectedViewportCells") != 48
        or meta.get("expectedMinViewportRows") != 240
        or meta.get("expectedMinScreenshots") != 150
    ):
        return False, "R4-02 run metadata invalid"
    if not isinstance(manifest, dict) or manifest.get("mode") != "TEST_FIXTURE_ONLY":
        return False, "R4-02 fixture manifest mode invalid"
    manifest_sites = {entry.get("siteId"): entry for entry in manifest.get("sites") or [] if isinstance(entry, dict)}
    expected_sites = {host.removesuffix(".r5.portal.test") for host in R5A_ALLOWED_HOSTS}
    if set(manifest_sites) != expected_sites:
        return False, "R4-02 fixture manifest site allowlist invalid"
    if not isinstance(viewport_rows, list) or len(viewport_rows) < meta["expectedMinViewportRows"]:
        return False, "R4-02 viewport rows incomplete"
    seen_cells = set()
    screenshot_names: set[str] = set()
    for row in viewport_rows:
        if not isinstance(row, dict) or any(field not in row for field in R402_VIEWPORT_FIELDS):
            return False, "R4-02 viewport row missing required field"
        if row.get("status") != "PASS_FIXTURE" or row.get("actualStatus") != 200:
            return False, "R4-02 viewport row is not PASS_FIXTURE/200"
        site_id = row.get("siteId")
        host = row.get("host")
        if site_id not in manifest_sites or host != f"{site_id}.r5.portal.test" or host not in R5A_ALLOWED_HOSTS:
            return False, "R4-02 viewport row host/site outside allowlist"
        if row.get("host") != (manifest_sites.get(site_id) or {}).get("host"):
            return False, "R4-02 viewport row host differs from manifest"
        width = row.get("width")
        if type(width) is not int or width not in R402_WIDTHS:
            return False, "R4-02 viewport width invalid"
        route = row.get("route")
        if not isinstance(route, str) or not route.startswith("/"):
            return False, "R4-02 viewport route invalid"
        if row.get("buildId") != meta.get("buildId") or row.get("testedSha") != meta.get("testedSha"):
            return False, "R4-02 viewport build/sha mismatch"
        if row.get("errorCode"):
            return False, "R4-02 viewport row carries an error code"
        if not isinstance(row.get("overflow"), (int, float)) or row["overflow"] > 1:
            return False, "R4-02 viewport horizontal overflow"
        if row.get("tapViolations") != 0:
            return False, "R4-02 viewport touch target violation"
        if not isinstance(row.get("contrastMin"), (int, float)) or row["contrastMin"] < 4.5:
            return False, "R4-02 viewport contrast below 4.5"
        if row.get("mainCount") != 1 or row.get("h1Count") != 1:
            return False, "R4-02 viewport landmark count invalid"
        shot = str(row.get("screenshotPath") or "")
        if shot:
            if not shot.startswith("r402-") or not shot.endswith(".png") or Path(shot).name != shot:
                return False, "R4-02 screenshot path invalid"
            shot_path = EVIDENCE / shot
            if not shot_path.is_file() or shot_path.stat().st_size < 4096 or not _png_ok(shot_path):
                return False, f"R4-02 screenshot missing/non-PNG/too small: {shot}"
            screenshot_names.add(shot)
        if row.get("pageKind") in {"home", "courses-list"}:
            seen_cells.add((site_id, width, row["pageKind"]))
    expected_cells = {
        (site_id, width, kind)
        for site_id in expected_sites
        for width in R402_WIDTHS
        for kind in ("home", "courses-list")
    }
    if not expected_cells.issubset(seen_cells):
        return False, f"R4-02 viewport coverage incomplete missing={len(expected_cells - seen_cells)}"
    if len(screenshot_names) < meta["expectedMinScreenshots"]:
        return False, "R4-02 screenshot count below minimum"
    hashes = {hashlib.sha256((EVIDENCE / name).read_bytes()).hexdigest() for name in screenshot_names}
    if len(hashes) != len(screenshot_names):
        return False, "R4-02 screenshots duplicated"
    if not isinstance(perf, dict) or not str(perf.get("conditions") or "").strip():
        return False, "R4-02 perf conditions missing"
    if perf.get("testedSha") != meta.get("testedSha") or not isinstance(perf.get("rows"), list) or len(perf["rows"]) < 48:
        return False, "R4-02 perf rows incomplete"
    for entry in perf["rows"]:
        if not isinstance(entry, dict) or type(entry.get("width")) is not int or entry["width"] not in R402_WIDTHS:
            return False, "R4-02 perf row invalid"
        if not isinstance(entry.get("lcpMs"), (int, float)) or entry["lcpMs"] < 0 or not isinstance(entry.get("cls"), (int, float)) or entry["cls"] < 0 or not isinstance(entry.get("transferBytes"), (int, float)) or entry["transferBytes"] < 0:
            return False, "R4-02 perf values invalid"
    return True, "ok"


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
    "005r3": [
        "005r3-e2e-results.json",
        "005r3-e2e-self-check.json",
        "005r3-run-meta.json",
        "scan-summary-005r3.json",
    ],
    "005r5a": [
        "005r5a-e2e-results.json",
        "005r5a-e2e-self-check.json",
        "005r5a-route-results.json",
        "005r5a-run-meta.json",
        "005r5a-fixture-manifest.json",
        "scan-summary-005r5a.json",
    ],
    "r402": [
        "r402-e2e-results.json",
        "r402-e2e-self-check.json",
        "r402-viewport-results.json",
        "r402-run-meta.json",
        "r402-fixture-manifest.json",
        "r402-perf-results.json",
        "scan-summary-r402.json",
    ],
}
REQUIRED = {"http": HTTP_REQUIRED, "tls": TLS_REQUIRED, "005r3": R3_REQUIRED, "005r5a": R5A_REQUIRED, "r402": R402_REQUIRED}
RESULTS = {"http": "003-e2e-results.json", "tls": "003b-tls-results.json", "005r3": "005r3-e2e-results.json", "005r5a": "005r5a-e2e-results.json", "r402": "r402-e2e-results.json"}
# Fixture suites may only claim PASS_FIXTURE; a bare PASS there would overstate the evidence level.
PASS_STATUS = {"http": "PASS", "tls": "PASS", "005r3": "PASS_FIXTURE", "005r5a": "PASS_FIXTURE", "r402": "PASS_FIXTURE"}
SCREENSHOTS = {"http": "003-*.png", "tls": None, "005r3": "005r3-*.png", "005r5a": "005r5a-*.png", "r402": "r402-*.png"}
MIN_RESULTS = {"http": 1, "tls": 1, "005r3": 10, "005r5a": 10, "r402": 12}


def _png_ok(path: Path) -> bool:
    try:
        data = path.read_bytes()
    except OSError:
        return False
    if len(data) < 128 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return False
    width, height = struct.unpack(">II", data[16:24])
    return width > 0 and height > 0


def validate_r5a_routes(route_results: object, manifest: object, meta: dict) -> tuple[bool, str]:
    if not isinstance(route_results, list) or len(route_results) != 128:
        return False, "005R5A route results must contain exactly 128 rows"
    if not isinstance(manifest, dict) or manifest.get("mode") != "TEST_FIXTURE_ONLY":
        return False, "005R5A fixture manifest mode invalid"
    sites = {entry.get("siteId"): entry for entry in manifest.get("sites") or [] if isinstance(entry, dict)}
    if set(sites) != {host.removesuffix(".r5.portal.test") for host in R5A_ALLOWED_HOSTS}:
        return False, "005R5A fixture manifest site allowlist invalid"
    matrix_rows = []
    with ROUTE_MATRIX.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            matrix_rows.append(
                (
                    row["siteId"],
                    int(row["width"]),
                    row["routePattern"],
                    row.get("courseCode") or "",
                )
            )
    if len(matrix_rows) != 128 or len(set(matrix_rows)) != 128:
        return False, "005R5A route matrix is not 128 unique rows"
    expected_matrix = set(matrix_rows)
    seen_matrix = set()
    screenshots: list[str] = []
    for record in route_results:
        if not isinstance(record, dict) or any(field not in record for field in R5A_ROUTE_FIELDS):
            return False, "005R5A route record missing required field"
        if record.get("status") != "PASS_FIXTURE":
            return False, "005R5A route record is not PASS_FIXTURE"
        site_id = record.get("siteId")
        host = record.get("host")
        if site_id not in sites or host not in R5A_ALLOWED_HOSTS or host != f"{site_id}.r5.portal.test":
            return False, "005R5A route record host/site outside allowlist"
        site = sites.get(site_id) or {}
        if host != site.get("host"):
            return False, "005R5A route record host differs from manifest"
        if record.get("locale") != "zh-CN":
            return False, "005R5A route locale invalid"
        if type(record.get("width")) is not int or record["width"] not in {320, 390, 768, 1440}:
            return False, "005R5A route width invalid"
        if record.get("actualStatus") != 200:
            return False, "005R5A route actualStatus is not 200"
        if record.get("buildId") != meta.get("buildId") or not record.get("buildId"):
            return False, "005R5A route buildId mismatch"
        if record.get("testedSha") != meta.get("testedSha") or not record.get("testedSha"):
            return False, "005R5A route testedSha mismatch"
        route = record.get("route")
        pattern = record.get("routePattern")
        course_code = record.get("courseCode") or ""
        if pattern not in {"/", "/courses", "/courses/{courseSlug}", "/contact"}:
            return False, "005R5A route pattern invalid"
        if pattern == "/courses/{courseSlug}":
            slug = (site.get("routeAnchors") or {}).get(course_code)
            if not slug or route != f"/courses/{slug}":
                return False, "005R5A course detail route does not match published binding"
        elif route != pattern or course_code:
            return False, "005R5A literal route or course code invalid"
        canonical = str(record.get("canonical") or "")
        if not canonical.startswith(f"http://{host}:3010") or ".r5.portal.test" not in canonical:
            return False, "005R5A canonical origin invalid"
        if not isinstance(record.get("expectedContent"), str) or not record["expectedContent"].strip():
            return False, "005R5A expectedContent missing"
        screenshot = str(record.get("screenshotPath") or "")
        if not screenshot.startswith("005r5a-") or not screenshot.endswith(".png"):
            return False, "005R5A screenshot path must be a 005r5a-*.png evidence file"
        if Path(screenshot).name != screenshot:
            return False, "005R5A screenshot path must be an evidence basename"
        shot_path = EVIDENCE / screenshot
        if not shot_path.is_file() or shot_path.stat().st_size < 4096 or not _png_ok(shot_path):
            return False, f"005R5A screenshot missing/non-PNG/too small: {screenshot}"
        screenshots.append(screenshot)
        seen_matrix.add((site_id, record["width"], pattern, course_code))
    if len(set(screenshots)) != 128:
        return False, "005R5A screenshots must be 128 distinct files"
    if len({hashlib.sha256((EVIDENCE / name).read_bytes()).hexdigest() for name in screenshots}) != 128:
        return False, "005R5A screenshot contents are duplicated"
    if seen_matrix != expected_matrix:
        missing = expected_matrix - seen_matrix
        extra = seen_matrix - expected_matrix
        return False, f"005R5A route coverage mismatch missing={len(missing)} extra={len(extra)}"
    return True, "ok"


def _profile() -> str:
    if "--tls" in sys.argv:
        return "tls"
    if "--profile" in sys.argv:
        index = sys.argv.index("--profile") + 1
        profile = sys.argv[index] if index < len(sys.argv) else ""
    else:
        profile = os.environ.get("AI_PORTAL_SCAN_PROFILE", "http")
    if profile not in REQUIRED:
        raise SystemExit(f"unknown scan profile: {profile!r}")
    return profile


def summary_name(profile: str) -> str:
    return "scan-summary.json" if profile in {"http", "tls"} else f"scan-summary-{profile}.json"


def write_summary(ok: bool, reason: str, files: list[str]) -> None:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    profile = _profile()
    payload = {
        "ok": ok,
        "reason": reason,
        "files": files,
        "profile": profile,
    }
    (EVIDENCE / summary_name(profile)).write_text(json.dumps(payload, indent=2), encoding="utf-8")


def main() -> int:
    profile = _profile()
    required = REQUIRED[profile]
    missing = [name for name in required if not (EVIDENCE / name).exists()]
    if missing:
        write_summary(False, "missing evidence", missing)
        print("missing evidence:", ", ".join(missing))
        return 1
    leaks = []
    scanned = []
    for path in sorted(EVIDENCE.glob("*")):
        if path.name.startswith("scan-summary"):
            continue
        if path.suffix.lower() not in {".json", ".txt", ".html", ".log", ".pem", ".crt", ".key"}:
            continue
        scanned.append(path.name)
        text = path.read_text(encoding="utf-8", errors="replace")
        if SENSITIVE.search(text):
            leaks.append(path.name)
    results = json.loads((EVIDENCE / RESULTS[profile]).read_text(encoding="utf-8"))
    expected = PASS_STATUS[profile]
    if len(results) < MIN_RESULTS[profile] or any(item.get("status") != expected for item in results):
        write_summary(False, f"results are not all {expected}", scanned)
        print(f"e2e results are not all {expected}")
        return 1
    if profile == "005r3":
        try:
            self_check = json.loads((EVIDENCE / "005r3-e2e-self-check.json").read_text(encoding="utf-8"))
            meta = json.loads((EVIDENCE / "005r3-run-meta.json").read_text(encoding="utf-8"))
            valid = (
                any(item.get("status") == "FAIL" for item in self_check)
                and meta["script"] == "e2e_005r3.mjs"
                and meta["exit"] == 0
                and meta["intentionalFailExit"] != 0
                and bool(meta["buildId"])
            )
        except (KeyError, TypeError, ValueError):
            valid = False
        if not valid:
            write_summary(False, "005R3 self-check or run metadata invalid", scanned)
            return 1
    if profile == "005r5a":
        try:
            self_check = json.loads((EVIDENCE / "005r5a-e2e-self-check.json").read_text(encoding="utf-8"))
            meta = json.loads((EVIDENCE / "005r5a-run-meta.json").read_text(encoding="utf-8"))
            manifest = json.loads((EVIDENCE / "005r5a-fixture-manifest.json").read_text(encoding="utf-8"))
            route_results = json.loads((EVIDENCE / "005r5a-route-results.json").read_text(encoding="utf-8"))
            meta_valid = (
                any(item.get("status") == "FAIL" for item in self_check)
                and meta["script"] == "e2e_005r5a.mjs"
                and meta["exit"] == 0
                and meta["intentionalFailExit"] != 0
                and bool(meta["buildId"])
                and bool(meta["testedSha"])
                and bool(meta.get("runId"))
                and meta.get("mode") == "TEST_FIXTURE_ONLY"
                and meta.get("realTlsClaimed") is False
                and meta.get("productionActivation") is False
                and meta.get("expectedRouteRows") == 128
            )
            routes_valid, reason = validate_r5a_routes(route_results, manifest, meta) if meta_valid else (False, "run metadata invalid")
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            meta_valid = False
            routes_valid, reason = False, "005R5A metadata unreadable"
        if not meta_valid or not routes_valid:
            write_summary(False, reason if not routes_valid else "005R5A self-check or run metadata invalid", scanned)
            print(reason if not routes_valid else "005R5A self-check or run metadata invalid")
            return 1
    if profile == "r402":
        try:
            self_check = json.loads((EVIDENCE / "r402-e2e-self-check.json").read_text(encoding="utf-8"))
            meta = json.loads((EVIDENCE / "r402-run-meta.json").read_text(encoding="utf-8"))
            manifest = json.loads((EVIDENCE / "r402-fixture-manifest.json").read_text(encoding="utf-8"))
            viewport_rows = json.loads((EVIDENCE / "r402-viewport-results.json").read_text(encoding="utf-8"))
            perf = json.loads((EVIDENCE / "r402-perf-results.json").read_text(encoding="utf-8"))
            valid, reason = validate_r402_evidence(results, self_check, meta, manifest, viewport_rows, perf)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            valid, reason = False, f"R4-02 evidence unreadable: {type(exc).__name__}"
        if not valid:
            write_summary(False, reason, scanned)
            print(reason)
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
    if SCREENSHOTS[profile]:
        extras = [path.name for path in sorted(EVIDENCE.glob(SCREENSHOTS[profile]))]
    write_summary(True, "evidence scan passed", allowed + extras)
    print("evidence scan passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
