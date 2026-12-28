from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _write_r3(evidence: Path, *, results=None, self_check=None, meta=None) -> None:
    evidence.mkdir(parents=True, exist_ok=True)
    results = results if results is not None else [{"id": f"case-{i}", "status": "PASS_FIXTURE"} for i in range(10)]
    self_check = self_check if self_check is not None else [{"id": "self-check-fail", "status": "FAIL"}]
    meta = meta if meta is not None else {"script": "e2e_005r3.mjs", "buildId": "build-1", "intentionalFailExit": 1, "exit": 0}
    for name, value in (("005r3-e2e-results.json", results), ("005r3-e2e-self-check.json", self_check), ("005r3-run-meta.json", meta)):
        (evidence / name).write_text(json.dumps(value), encoding="utf-8")


def _scan(evidence: Path, *args: str) -> tuple[int, dict]:
    env = {**os.environ, "AI_PORTAL_EVIDENCE_DIR": str(evidence)}
    env.pop("AI_PORTAL_SCAN_PROFILE", None)
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "scan_evidence.py"), *args], env=env, capture_output=True, text=True)
    summary_path = evidence / ("scan-summary-005r3.json" if "005r3" in args else "scan-summary.json")
    return result.returncode, json.loads(summary_path.read_text(encoding="utf-8"))


def test_r3_profile_passes_only_complete_fixture_evidence(tmp_path):
    _write_r3(tmp_path)
    code, summary = _scan(tmp_path, "--profile", "005r3")
    assert code == 0 and summary["ok"] is True and summary["profile"] == "005r3"
    assert not (tmp_path / "scan-summary.json").exists()


@pytest.mark.parametrize(
    "kwargs,reason",
    [
        ({"results": [{"id": f"c{i}", "status": "PASS"} for i in range(10)]}, "PASS_FIXTURE"),
        ({"results": [{"id": "c1", "status": "PASS_FIXTURE"}]}, "PASS_FIXTURE"),
        ({"self_check": [{"id": "self-check-fail", "status": "PASS_FIXTURE"}]}, "self-check"),
        ({"meta": {"script": "e2e_005r3.mjs", "buildId": "b", "intentionalFailExit": 0, "exit": 0}}, "self-check"),
    ],
)
def test_r3_profile_rejects_overstated_or_unproven_runs(tmp_path, kwargs, reason):
    _write_r3(tmp_path, **kwargs)
    code, summary = _scan(tmp_path, "--profile", "005r3")
    assert code == 1 and summary["ok"] is False and reason in summary["reason"]


def test_r3_profile_fails_when_a_required_file_is_missing(tmp_path):
    _write_r3(tmp_path)
    (tmp_path / "005r3-e2e-self-check.json").unlink()
    code, summary = _scan(tmp_path, "--profile", "005r3")
    assert code == 1 and summary["reason"] == "missing evidence"


@pytest.mark.parametrize(
    "leak",
    [
        "/api/admin/content-preview/eyJhbGciOiJIUzI1NiJ9abcdef",
        "Authorization: Bearer abcdefghijklmnop",
        "contact 13812345678",
        "mail alice@realcompany.com",
    ],
)
def test_scan_flags_preview_handles_tokens_and_pii(tmp_path, leak):
    _write_r3(tmp_path)
    (tmp_path / "005r3-extra.json").write_text(json.dumps({"detail": leak}), encoding="utf-8")
    code, summary = _scan(tmp_path, "--profile", "005r3")
    assert code == 1 and summary["reason"] == "sensitive fields present" and "005r3-extra.json" in summary["files"]


def test_scan_allows_reserved_test_domains_and_timestamps(tmp_path):
    _write_r3(tmp_path)
    (tmp_path / "005r3-extra.json").write_text(json.dumps({"who": "editor@portal.test", "at": 1766771234567}), encoding="utf-8")
    code, summary = _scan(tmp_path, "--profile", "005r3")
    assert code == 0, summary


def test_unknown_profile_is_an_error(tmp_path):
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "scan_evidence.py"), "--profile", "nope"], capture_output=True, text=True,
                            env={**os.environ, "AI_PORTAL_EVIDENCE_DIR": str(tmp_path)})
    assert result.returncode != 0


def test_ci_runs_both_browser_suites_and_gates_each():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "AI_PORTAL_E2E_SCRIPT: e2e_003.mjs" in text and "AI_PORTAL_E2E_SCRIPT: e2e_005r3.mjs" in text
    assert "scan_evidence.py --profile 005r3" in text
    assert 'test "${{ steps.e2e005r3.outcome }}" = success' in text
    assert "tests/test_005r4_atomic.py" in text and "scripts/wheel_smoke.py" in text
    assert "--reruns" not in text and "rerun-failed" not in text
