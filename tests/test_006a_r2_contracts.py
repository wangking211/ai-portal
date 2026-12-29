from __future__ import annotations

import csv
import json
from pathlib import Path

from ai_portal.lead_handoff import canonical_json, payload_hash

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "NOT_RUN", "PASS_FIXTURE", "PASS_INTEGRATED_SANDBOX", "PASS_REAL", "FAIL",
    "BLOCKED_REAL_SOURCE", "BLOCKED_DEVICE", "BLOCKED", "NO_GO",
}


def test_006a_r2_wire_examples_and_hash_fixtures_frozen():
    examples = json.loads((ROOT / "content/006a-r2/config/wire_examples.json").read_text(encoding="utf-8"))
    hashes = json.loads((ROOT / "content/006a-r2/config/wire_hash_fixtures.json").read_text(encoding="utf-8"))
    assert examples["mode"] == "TEST_FIXTURE_ONLY"
    assert examples["contractStatus"] == "PROPOSED_OWNER_APPROVAL_REQUIRED"
    assert "contact" in examples["submit"] and "contact" not in examples["withdraw"]
    assert "contactEncrypted" in examples["invalidLegacySubmit"] and "contact" not in examples["invalidLegacySubmit"]
    assert examples["withdrawn"]["body"]["state"] == "withdrawn_confirmed"
    assert "sourceLeadRef" not in examples["withdrawn"]["body"]
    assert examples["pending"]["httpStatus"] == 202 and examples["pending"]["body"]["state"] == "pending"
    assert examples["withdraw"]["consentVersion"] > examples["submit"]["consentVersion"]
    assert hashes["mode"] == "TEST_FIXTURE_ONLY"
    assert canonical_json(examples["submit"]) == hashes["submit"]["canonical"]
    assert payload_hash(examples["submit"]) == hashes["submit"]["sha256"] == "sha256:ca906a317593a6105dade0fc4fcf2338842f7824a1291d71874cbbd367d678cd"
    assert canonical_json(examples["withdraw"]) == hashes["withdraw"]["canonical"]
    assert payload_hash(examples["withdraw"]) == hashes["withdraw"]["sha256"] == "sha256:bcbbf0f2fc0ab03df89fcf762d4423b5c193bf3597789ecb45b6b2693a1c05bc"


def test_006a_r2_acceptance_matrix_and_report():
    report = (ROOT / "docs/REPORT-006A-R2.md").read_text(encoding="utf-8")
    for needle in (
        "REPORT-006A-R2", "58b3d052791acfe31c79d4a8560ab61c54e63631", "175ee66b382fb29710536bc25c97e445ab27f4ef",
        "7d6e44fe779bf04074cecbfe26201c77691fbc26", "3c8ca05a45e7d1b9801b1c0f42d0f072d9fac75e",
        "52471221187", "BLOCKED_REAL_SOURCE", "BLOCKED", "NO_GO", "PostgreSQL", "014_portal.sql",
    ):
        assert needle in report, needle
    assert "{{" not in report
    with (ROOT / "tests/acceptance-006a-r2.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 50 and len({row["checkId"] for row in rows}) == 50
    assert [row["checkId"] for row in rows] == [f"R2-C{i:02d}" for i in range(1, 51)]
    assert {row["taskId"] for row in rows} == {f"R2-{i:02d}" for i in range(12)}
    for row in rows:
        assert row["status"] in ALLOWED
        if row["status"] == "PASS_FIXTURE":
            assert row["testedSha"] and row["evidence"], row["checkId"]
        if row["status"] != "NOT_RUN":
            assert row["evidence"], row["checkId"]
        assert row["status"] not in {"PASS_REAL", "PASS_INTEGRATED_SANDBOX"}, "no real PG/AC/browser integration ran"
    statuses = {row["status"] for row in rows}
    assert "BLOCKED_REAL_SOURCE" in statuses and "NOT_RUN" in statuses and "PASS_FIXTURE" in statuses
