from __future__ import annotations

import csv
import dataclasses
import json
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

VALID_STATUSES = {"NOT_RUN", "PASS_FIXTURE", "PASS_REAL", "FAIL", "BLOCKED", "BLOCKED_DEVICE", "BLOCKED_REAL_SOURCE", "NO_GO"}
SITES = ("education", "ai-engineer", "college-talent", "enterprise-ai", "career-skills", "educator-ai", "global-education", "youth-ai")


def _fixture_origins() -> str:
    hosts = [f"{site}.r5.portal.test" for site in SITES] + ["admin.r5.portal.test", "app.r5.portal.test"]
    return ",".join(f"http://{host}:3010" for host in hosts)


def _bootstrap_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "portal-data"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DEMO_SEED", "false")
    monkeypatch.setenv("AI_PORTAL_CATALOG_SEED", "false")
    monkeypatch.setenv("AI_PORTAL_R5A_FIXTURE", "1")
    monkeypatch.setenv("AI_PORTAL_DATA", str(data_dir))
    monkeypatch.setenv("AI_PORTAL_IDENTITY_DATA", str(data_dir / "identity"))
    monkeypatch.setenv("AI_PORTAL_FRONTEND_ORIGINS", _fixture_origins())
    monkeypatch.setenv("AI_PORTAL_PBKDF2_ITERATIONS", "100000")
    monkeypatch.delenv("AI_PORTAL_SHOWCASE_ENABLED", raising=False)


def test_r5a_bootstrap_rejects_production_hosts_and_wrong_sites():
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    from r5a_fixture_bootstrap import assert_allowlisted_site, assert_isolated_host

    for bad in ("mizhike.com", "engineer.mizhike.com", "education.portal.test", "education.r5.portal.test.evil.test", "r5.portal.test", "education..r5.portal.test", "-bad.r5.portal.test"):
        with pytest.raises(ValueError):
            assert_isolated_host(bad)
    for site in SITES:
        assert assert_isolated_host(f"{site}.r5.portal.test") == f"{site}.r5.portal.test"
        assert_allowlisted_site(site, f"{site}.r5.portal.test")
    with pytest.raises(ValueError):
        assert_allowlisted_site("education", "evil-education.r5.portal.test")
    with pytest.raises(ValueError):
        assert_allowlisted_site("education", "unknown.r5.portal.test")
    with pytest.raises(ValueError):
        assert_allowlisted_site("corporate", "corporate.r5.portal.test")


def test_r5a_bootstrap_builds_eight_reviewed_fixture_sites(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _bootstrap_env(tmp_path, monkeypatch)
    from ai_portal.config import load_settings
    from r5a_fixture_bootstrap import bootstrap_fixture

    settings = load_settings()
    manifest_path = tmp_path / "manifest.json"
    password = "R5aRegression!Pass42"
    manifest = bootstrap_fixture(settings, password=password, run_id="testrun123456", manifest_path=manifest_path)
    stored = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert stored == manifest
    assert manifest["mode"] == "TEST_FIXTURE_ONLY"
    assert manifest["productionActivation"] is False
    assert manifest["realEnrollment"] is False
    assert manifest["realTlsClaimed"] is False
    assert manifest["routeMatrixRows"] == 128
    assert [site["siteId"] for site in manifest["sites"]] == list(SITES)
    assert {site["host"] for site in manifest["sites"]} == {f"{site}.r5.portal.test" for site in SITES}
    assert manifest["surfaces"]["adminHost"] == "admin.r5.portal.test"
    assert manifest["surfaces"]["workspaceHost"] == "app.r5.portal.test"
    for site in manifest["sites"]:
        assert site["domain"]["verificationState"] == "verified"
        assert site["domain"]["tlsState"] == "ready"
        assert site["domain"]["tlsFixtureOnly"] is True
        assert site["domain"]["canonicalOrigin"] == f"http://{site['host']}:3010"
        assert site["publishedPointer"] == 1
        assert len(site["courses"]) >= 2
        assert len(site["programs"]) >= 1
        assert len(site["products"]) >= 1
        assert len(site["faculty"]) >= 1
        assert len(site["projects"]) == 1
        assert site["projects"][0]["slug"] == f"project-{site['siteId']}"
        assert all(course["enrollOpen"] is False for course in site["courses"])
        assert len(site["media"]) == 6
    users = {user["username"]: user for user in manifest["users"]}
    assert set(users) >= {"r5a_editor", "r5a_reviewer", "r5a_platformadmin", "r5a_foreign_editor", "r5a_second_org_editor"}
    assert users["r5a_foreign_editor"]["tenantId"] != manifest["tenantId"]
    assert users["r5a_second_org_editor"]["tenantId"] == manifest["tenantId"]
    assert users["r5a_second_org_editor"]["organizationIds"] != [manifest["organizationId"]]
    serialized = manifest_path.read_text(encoding="utf-8")
    assert password not in serialized
    assert "PortalDemo!23" not in serialized

    import sqlite3

    conn = sqlite3.connect(settings.portal_db)
    conn.row_factory = sqlite3.Row
    try:
        assert conn.execute("SELECT COUNT(*) AS n FROM sites").fetchone()["n"] == 8
        assert conn.execute("SELECT COUNT(*) AS n FROM published_pointers").fetchone()["n"] == 8
        assert conn.execute("SELECT COUNT(*) AS n FROM site_revisions WHERE state = 'published'").fetchone()["n"] == 8
        assert conn.execute("SELECT COUNT(*) AS n FROM site_domains WHERE surface = 'public' AND verification_state = 'verified' AND tls_state = 'ready'").fetchone()["n"] == 8
        surfaces = {(row["host"], row["surface"], row["site_id"]) for row in conn.execute("SELECT host, surface, site_id FROM site_domains WHERE surface IN ('admin','workspace')")}
        assert surfaces == {("admin.r5.portal.test", "admin", "education"), ("app.r5.portal.test", "workspace", "education")}
        assert conn.execute("SELECT COUNT(*) AS n FROM media_assets WHERE approval_state = 'approved'").fetchone()["n"] == 48
        assert conn.execute("SELECT COUNT(*) AS n FROM media_assets WHERE source LIKE 'R5A synthetic fixture%' AND license LIKE 'R5A-TEST-FIXTURE-ONLY%'").fetchone()["n"] == 48
        row = conn.execute("SELECT typed_payload FROM content_entities e JOIN content_revisions r ON r.entity_id = e.entity_id AND r.revision = e.current_revision WHERE e.stable_slug = 'project-education'").fetchone()
        assert row is not None
        project = json.loads(row["typed_payload"])
        assert "合成项目模板" in project["title"]
        assert "不是真实学员作品" in project["brief"]
    finally:
        conn.close()
    identity = sqlite3.connect(settings.identity_db)
    try:
        assert identity.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 8
        hashes = [row[0] for row in identity.execute("SELECT password_hash FROM users")]
        assert all(hashes) and len(set(hashes)) == 8
        assert all("PortalDemo!23" not in item for item in hashes)
    finally:
        identity.close()

    with pytest.raises(RuntimeError):
        bootstrap_fixture(settings, password=password, run_id="testrun123456", manifest_path=tmp_path / "again.json")


def test_r5a_bootstrap_requires_explicit_opt_in_and_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _bootstrap_env(tmp_path, monkeypatch)
    from ai_portal.config import load_settings
    from r5a_fixture_bootstrap import bootstrap_fixture

    settings = load_settings()
    with pytest.raises(RuntimeError, match="opt-in"):
        bootstrap_fixture(settings, password="R5aRegression!Pass42", run_id="testrun123456", opt_in=False)
    with pytest.raises(RuntimeError, match="APP_ENV=test"):
        bootstrap_fixture(dataclasses.replace(settings, app_env="production"), password="R5aRegression!Pass42", run_id="testrun123456")
    with pytest.raises(RuntimeError, match="DEMO_SEED"):
        bootstrap_fixture(dataclasses.replace(settings, demo_seed=True), password="R5aRegression!Pass42", run_id="testrun123456")
    (tmp_path / "portal-data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "portal-data" / "existing.txt").write_text("existing", encoding="utf-8")
    with pytest.raises(RuntimeError, match="fresh empty"):
        bootstrap_fixture(settings, password="R5aRegression!Pass42", run_id="testrun123456")
    assert not settings.portal_db.exists()


def _fake_png(seed: int) -> bytes:
    # scan_evidence._png_ok only needs a PNG signature + IHDR and >4KB; unique tails keep hashes distinct.
    header = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 8, 8) + b"\x08\x02\x00\x00\x00"
    return header + (f"r5a-fixture-{seed:04d}-".encode() * 500)


def test_r5a_route_scanner_requires_128_matching_unique_screenshots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    import scan_evidence

    evidence = tmp_path / "evidence"
    evidence.mkdir()
    monkeypatch.setattr(scan_evidence, "EVIDENCE", evidence)
    matrix = list(csv.DictReader((ROOT / "content" / "005r5a" / "config" / "route_matrix.csv").open(encoding="utf-8-sig")))
    anchors = {site: {code: "gen-101" for code in {"GEN-101", "GEN-104", "VOC-101", "ENT-101", "TCH-101", "INT-101", "SCH-101"}} for site in SITES}
    manifest = {
        "mode": "TEST_FIXTURE_ONLY",
        "sites": [{"siteId": site, "host": f"{site}.r5.portal.test", "routeAnchors": anchors[site]} for site in SITES],
    }
    meta = {"buildId": "build-1", "testedSha": "a" * 40}
    rows = []
    for index, row in enumerate(matrix):
        site = row["siteId"]
        pattern = row["routePattern"]
        route = "/courses/gen-101" if pattern == "/courses/{courseSlug}" else pattern
        name = f"005r5a-{index:03d}.png"
        (evidence / name).write_bytes(_fake_png(index))
        rows.append(
            {
                "siteId": site,
                "host": row["host"],
                "route": route,
                "routePattern": pattern,
                "courseCode": row["courseCode"],
                "width": int(row["width"]),
                "locale": "zh-CN",
                "expectedContent": row["expected"],
                "status": "PASS_FIXTURE",
                "actualStatus": 200,
                "canonical": f"http://{row['host']}:3010{route}",
                "buildId": "build-1",
                "testedSha": "a" * 40,
                "screenshotPath": name,
                "errorCode": "",
            }
        )
    ok, reason = scan_evidence.validate_r5a_routes(rows, manifest, meta)
    assert ok is True, reason

    missing = rows[:-1]
    ok, reason = scan_evidence.validate_r5a_routes(missing, manifest, meta)
    assert ok is False and "128" in reason
    duplicate = [dict(item) for item in rows]
    duplicate[1]["screenshotPath"] = duplicate[0]["screenshotPath"]
    ok, reason = scan_evidence.validate_r5a_routes(duplicate, manifest, meta)
    assert ok is False and "distinct" in reason
    forged = [dict(item) for item in rows]
    forged[0]["status"] = "PASS"
    ok, reason = scan_evidence.validate_r5a_routes(forged, manifest, meta)
    assert ok is False and "PASS_FIXTURE" in reason
    wrong_host = [dict(item) for item in rows]
    wrong_host[0]["host"] = "education.portal.test"
    ok, reason = scan_evidence.validate_r5a_routes(wrong_host, manifest, meta)
    assert ok is False and "allowlist" in reason


def test_r5a_showcase_fixture_source_contract():
    import os
    import socket
    import time

    import httpx
    from ai_portal.showcase_source import HttpShowcaseSource, SourceDenied, assert_showcase_grant

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    token = "r5a-contract-test-token"
    env = os.environ.copy()
    env.update(
        {
            "APP_ENV": "test",
            "AI_PORTAL_R5A_FIXTURE": "1",
            "AI_PORTAL_SHOWCASE_SERVICE_TOKEN": token,
            "AI_PORTAL_R5A_SHOWCASE_PORT": str(port),
            "AI_PORTAL_R5A_SHOWCASE_BIND": "127.0.0.1",
        }
    )
    proc = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "r5a_showcase_source.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                if httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.5, trust_env=False).status_code == 200:
                    break
            except Exception:
                time.sleep(0.05)
        else:
            raise AssertionError("showcase fixture source did not become healthy")
        base = f"http://127.0.0.1:{port}"
        source = HttpShowcaseSource(base, base, token)
        eligible = source.list_eligible(subject_id="r5a-learner", tenant_id="r5a-fixture-tenant", organization_id="r5a-fixture-org", issuer="http://127.0.0.1:8100")
        assert len(eligible) == 1
        adult = eligible[0]
        assert adult.work_id == "r5a-work-adult" and adult.revision_id == "rev-1" and adult.adult and not adult.minor
        projection = source.resolve_publishable(owner_product="ai-course", work_id="r5a-work-adult", revision_id="rev-1", purpose="public_showcase")
        assert_showcase_grant(projection, purpose="public_showcase", digest=projection.digest, grant_ref=projection.grant_ref, grant_version=projection.grant_version)
        minor_projection = source.resolve_publishable(owner_product="ai-course", work_id="r5a-work-minor", revision_id="rev-1", purpose="public_showcase")
        with pytest.raises(SourceDenied):
            assert_showcase_grant(minor_projection, purpose="public_showcase", digest=minor_projection.digest, grant_ref=minor_projection.grant_ref, grant_version=minor_projection.grant_version)
        profile = source.get_public_profile("r5a-fixture-learner")
        assert profile.slug == "r5a-fixture-learner" and len(profile.works) == 1
        headers = {"Authorization": f"Bearer {token}"}
        revoked = httpx.post(f"{base}/_r5a/state", json={"adultGrantState": "revoked"}, headers=headers, timeout=2, trust_env=False)
        assert revoked.status_code == 200 and revoked.json()["adultGrantState"] == "revoked"
        assert source.list_eligible(subject_id="r5a-learner", tenant_id="r5a-fixture-tenant", organization_id="r5a-fixture-org") == []
        with pytest.raises(SourceDenied):
            source.resolve_publishable(owner_product="ai-course", work_id="r5a-work-adult", revision_id="rev-1", purpose="public_showcase")
        with pytest.raises(SourceDenied):
            source.get_public_profile("r5a-fixture-learner")
        restored = httpx.post(f"{base}/_r5a/state", json={"adultGrantState": "granted"}, headers=headers, timeout=2, trust_env=False)
        assert restored.status_code == 200 and restored.json()["adultGrantState"] == "revoked"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_r5a_profiles_are_wired_without_changing_old_suites():
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    import run_e2e
    import scan_evidence

    assert run_e2e.SCRIPTS["e2e_005r5a.mjs"] == ("005r5a-", "005r5a")
    assert run_e2e.SCRIPTS["e2e_003.mjs"] == ("003-", "http")
    assert run_e2e.SCRIPTS["e2e_005r3.mjs"] == ("005r3-", "005r3")
    assert scan_evidence.PASS_STATUS["005r5a"] == "PASS_FIXTURE"
    assert scan_evidence.MIN_RESULTS["005r5a"] >= 10
    assert "005r5a-route-results.json" in scan_evidence.REQUIRED["005r5a"]
    assert "005r5a-e2e-results.json" in scan_evidence.SAFE_UPLOAD["005r5a"]
    assert scan_evidence.SCREENSHOTS["005r5a"] == "005r5a-*.png"
    e2e = (ROOT / "scripts" / "e2e_005r5a.mjs").read_text(encoding="utf-8")
    assert "DEBUG_SKIP" not in e2e and "SKIP_ROUTE" not in e2e
    assert "route_matrix.csv" in e2e and "005r5a-route-results.json" in e2e


def test_r5a_scan_missing_evidence_fails(tmp_path: Path):
    env = {"AI_PORTAL_EVIDENCE_DIR": str(tmp_path), "PYTHONUTF8": "1"}
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "scan_evidence.py"), "--profile", "005r5a"], env=env, cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 1
    summary = json.loads((tmp_path / "scan-summary-005r5a.json").read_text(encoding="utf-8"))
    assert summary["ok"] is False
    assert "005r5a-route-results.json" in summary["files"]


def test_r5a_acceptance_matrix_has_37_unique_checks():
    rows = list(csv.DictReader((ROOT / "tests" / "acceptance-005r5a.csv").open(encoding="utf-8-sig")))
    assert len(rows) == 37
    assert len({row["id"] for row in rows}) == 37
    assert {row["task"] for row in rows} == {f"A{i}" for i in range(9)}
    assert {row["status"] for row in rows} <= VALID_STATUSES
    assert all(row["evidence"].strip() for row in rows)
    by_id = {row["id"]: row for row in rows}
    assert by_id["R5A-A8-01"]["status"] != "PASS_FIXTURE"
    assert by_id["R5A-A8-01"]["status"] in {"NOT_RUN", "BLOCKED", "NO_GO", "BLOCKED_DEVICE", "BLOCKED_REAL_SOURCE"}
    assert by_id["R5A-A5-01"]["status"] == "PASS_FIXTURE"
    assert by_id["R5A-A6-04"]["status"] == "BLOCKED_DEVICE"
    assert by_id["R5A-A4-04"]["status"] == "BLOCKED_REAL_SOURCE"


def test_r5a_report_records_real_limits_and_evidence():
    report = (ROOT / "docs" / "REPORT-005R5A.md").read_text(encoding="utf-8")
    assert "{{" not in report
    for needle in (
        "fcbd7ab05c1acc6848cf0f0523dfce4986aa37fd",
        "005r5a-route-results.json",
        "005r5a-perf-breakdown.json",
        "006A_CONTRACT_PREP.md",
        "BLOCKED_REAL_SOURCE",
        "BLOCKED_DEVICE",
        "NO_GO",
        "500ms",
        "不产生任何 `PASS_REAL`",
        "tests/acceptance-005r5a.csv",
    ):
        assert needle in report, needle
    contract = (ROOT / "docs" / "006A_CONTRACT_PREP.md").read_text(encoding="utf-8")
    for needle in ("AICourse", "portal-privacy-v1", "Idempotency-Key", "人工", "BLOCKED_REAL_SOURCE"):
        assert needle in contract, needle
