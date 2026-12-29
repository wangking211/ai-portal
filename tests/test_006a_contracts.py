from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from ai_portal.source_gate import REQUIRED_BEFORE_REAL, contract_ready, missing_contract_fields, validate_source_gate

ROOT = Path(__file__).resolve().parents[1]


def _load(rel: str):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def test_006a_source_gate_all_real_sources_blocked():
    manifest = _load("content/006a/config/source_gate.json")
    report = validate_source_gate(manifest)
    assert report["allBlocked"] is True
    assert [item["product"] for item in report["sources"]] == [
        "AICourse",
        "DeepTutor",
        "Career Platform",
        "ai-platform",
        "MindOS",
    ]
    for source in manifest["sources"]:
        assert source["status"] == "BLOCKED_REAL_SOURCE"
        assert source["routes"] == []
        assert source["evidence"] == []
        assert source["ownerApproval"] is None
        assert contract_ready(source) is False
        assert set(REQUIRED_BEFORE_REAL) <= set(missing_contract_fields(source))
        assert "secrets" not in source
    assert "references only" in manifest["secrets"]
    assert "never include values" in manifest["secrets"]


def test_006a_source_gate_rejects_unproven_real_approval():
    bad = {
        "sources": [
            {
                "product": "AICourse",
                "status": "APPROVED_REAL",
                "owner": "someone",
                "authority": "owner",
                "deployedSha": "abc",
                "approvedOrigin": "https://example.invalid",
                "routes": ["/x"],
                "issuer": "iss",
                "audience": "aud",
                "secretRef": "vault://x",
                "scopeContract": "scope",
                "schemaVersion": "v1",
                "revocationContract": "60s",
                "ownerApproval": "signed",
                "evidence": [],
            }
        ]
    }
    with pytest.raises(ValueError, match="APPROVED_REAL"):
        validate_source_gate(bad)


def test_006a_source_gate_accepts_only_complete_signed_source():
    source = {
        "product": "AICourse",
        "status": "APPROVED_REAL",
        "owner": "owner-ref",
        "authority": "authority-ref",
        "deployedSha": "a" * 40,
        "approvedOrigin": "https://source.example.invalid",
        "routes": ["/internal/v1/x"],
        "issuer": "iss",
        "audience": "aud",
        "secretRef": "vault://ai-course/portal",
        "scopeContract": "scope-v1",
        "schemaVersion": "v1",
        "revocationContract": "revocation-v1",
        "ownerApproval": "approval-ref",
        "evidence": ["signed-contract-ref"],
    }
    assert contract_ready(source) is True
    report = validate_source_gate({"sources": [source]})
    assert report["sources"][0]["status"] == "READY"
    assert report["sources"][0]["missingFields"] == []


def test_006a_source_gate_rejects_secret_values():
    source = {
        "product": "AICourse",
        "status": "BLOCKED_REAL_SOURCE",
        "secretRef": "token=abc",
    }
    with pytest.raises(ValueError, match="reference"):
        validate_source_gate({"sources": [source]})


def test_006a_site_ops_cover_eight_sites_and_sixteen_operations():
    config = _load("content/006a/config/site_ops.json")
    sites = config["sites"]
    assert len(sites) == 8
    assert {site["siteId"] for site in sites} == {
        "education",
        "ai-engineer",
        "college-talent",
        "enterprise-ai",
        "career-skills",
        "educator-ai",
        "global-education",
        "youth-ai",
    }
    for site in sites:
        assert site["operations"] == ["course", "program"]
        assert site["isolatedHost"] == f"{site['siteId']}.r5.portal.test"
        assert site["mode"] == "TEST_FIXTURE_ONLY"
        assert site["productionActivation"] is False
        assert site["status"] == "NOT_RUN"


def test_006a_acceptance_matrix_has_40_tracked_checks():
    with (ROOT / "tests/acceptance-006a.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 40
    assert [row["checkId"] for row in rows] == [f"006A-C{i:02d}" for i in range(1, 41)]
    assert rows[0]["taskId"] == "006A-00"
    assert {row["taskId"] for row in rows} == {f"006A-{i:02d}" for i in range(0, 13)}
    allowed = {
        "NOT_RUN",
        "PASS_FIXTURE",
        "PASS_REAL",
        "FAIL",
        "BLOCKED_REAL_SOURCE",
        "BLOCKED_DEVICE",
        "BLOCKED",
        "NO_GO",
    }
    for row in rows:
        assert row["status"] in allowed
    assert "_" not in rows[0]["checkId"]


def test_006a_report_and_contract_prep_exist():
    report = (ROOT / "docs/REPORT-006A.md").read_text(encoding="utf-8")
    assert "REPORT-006A" in report
    assert "NO_GO" in report
    prep = (ROOT / "docs/006A_CONTRACT_PREP.md").read_text(encoding="utf-8")
    assert "BLOCKED_REAL_SOURCE" in prep
