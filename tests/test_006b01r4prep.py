from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "content" / "006b01-r4-prep"
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import r4_prep_readiness as readiness  # noqa: E402


def test_006b01r4prep_pack_integrity_and_verify_script():
    sums = (PACK / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert sums
    for line in sums:
        expected, rel = line.split("  ", 1)
        assert hashlib.sha256((PACK / rel).read_bytes()).hexdigest() == expected, rel
    result = subprocess.run([sys.executable, str(PACK / "tests" / "verify_pack.py")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "PASS: 115 review objects; 8 sites; 5 source approvals; 6 gates" in result.stdout


def test_006b01r4prep_readiness_is_redacted_readonly_and_unapproved():
    before = sorted(str(path.relative_to(PACK)) for path in PACK.rglob("*") if path.is_file())
    data = readiness.load_review(PACK)
    first_title = data["content"][0]["title"]
    summary = readiness.build_readiness(PACK)
    after = sorted(str(path.relative_to(PACK)) for path in PACK.rglob("*") if path.is_file())
    assert before == after
    assert summary["status"] == "REVIEW_REQUIRED_AND_BLOCKED"
    assert summary["counts"] == {"course": 57, "program": 23, "product": 12, "faculty_role": 8, "work_sample": 7, "site": 8}
    assert summary["reviewRows"] == 115 and summary["sites"] == 8 and summary["sources"] == 5
    assert summary["ownersConfirmed"] == 0
    assert summary["contentRowsWithAnyApprovalField"] == 0
    assert summary["sourceBoundObjects"] == 0
    assert summary["approvedSites"] == 0 and summary["approvedSources"] == 0
    assert summary["pendingReviewRows"] == 115
    assert summary["pilotCourseCount"] == 24 and len(summary["pilotCourses"]) == 24
    assert summary["gates"] == {
        "G0": "BLOCKED_R3A", "G1": "REVIEW_REQUIRED", "G2": "BLOCKED_REAL_SOURCE",
        "G3": "BLOCKED", "G4": "NO_GO", "G5": "NO_GO",
    }
    assert summary["errors"] == [] and summary["danglingRefs"] == []
    assert summary["noImport"] is True and summary["noPublish"] is True
    assert summary["productionStatus"] == "NO_GO" and summary["realSourceStatus"] == "BLOCKED_REAL_SOURCE"
    text = json.dumps(summary, ensure_ascii=False)
    assert first_title not in text
    assert "secret" not in text.lower() and "token" not in text.lower()
    assert all(not row["approval_ref"] and not row["source_id"] and not row["source_revision"] for row in data["content"])
    assert all(row["status"] == "BLOCKED_REAL_SOURCE" and not row["approved_origin"] for row in data["sources"])
    assert all(row["gate"] == "BLOCKED_R3A_AND_SOURCE" and not row["approval_ref"] for row in data["sites"])


def test_006b01r4prep_archive_bytes_gitattributes_index_and_mutation_rejected(tmp_path):
    import shutil

    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "content/006b01-r4-prep/** -text" in attrs.splitlines()
    manifest = {}
    for line in (PACK / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, rel = line.split("  ", 1)
        manifest[rel.removeprefix("./")] = expected
    csv_names = (
        "review/content_review_queue.csv",
        "review/gate_queue.csv",
        "review/site_launch_queue.csv",
        "review/source_approval_queue.csv",
    )
    for rel in csv_names:
        raw = (PACK / rel).read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw and hashlib.sha256(raw).hexdigest() == manifest[rel]
    if (ROOT / ".git").exists():
        import subprocess

        attrs_out = subprocess.check_output(
            ["git", "-C", str(ROOT), "check-attr", "text", "--", *[f"content/006b01-r4-prep/{rel}" for rel in csv_names]],
            text=True,
        )
        lines = attrs_out.strip().splitlines()
        assert len(lines) == 4 and all(line.endswith(": text: unset") for line in lines)
        for rel, expected in manifest.items():
            blob = subprocess.check_output(["git", "-C", str(ROOT), "show", f":content/006b01-r4-prep/{rel}"])
            assert hashlib.sha256(blob).hexdigest() == expected, rel
    # Any semantic mutation of an archived queue must fail the original immutable verifier.
    mutated = tmp_path / "r4-prep-mutated"
    shutil.copytree(PACK, mutated)
    target = mutated / "review" / "content_review_queue.csv"
    target.write_bytes(target.read_bytes() + b"tamper\n")
    result = subprocess.run([sys.executable, str(mutated / "tests" / "verify_pack.py")], capture_output=True, text=True)
    assert result.returncode != 0


def test_006b01r4prep_report_and_no_production_claims():
    report = (ROOT / "docs" / "REPORT-006B-01-R4-PREP.md").read_text(encoding="utf-8")
    for needle in (
        "REPORT-006B-01-R4-PREP",
        "1cdadabc3a66aba821e95f1ce7d6159a5edc156f",
        "content/006b01-r4-prep",
        "scripts/r4_prep_readiness.py",
        "115",
        "57",
        "24",
        "REVIEW_REQUIRED",
        "BLOCKED_R3A",
        "BLOCKED_REAL_SOURCE",
        "NO_GO",
    ):
        assert needle in report, needle
