from __future__ import annotations

import csv
import json
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "NOT_RUN", "PASS_FIXTURE", "PASS_INTEGRATED_SANDBOX", "PASS_REAL", "FAIL",
    "BLOCKED_REAL_SOURCE", "BLOCKED_DEVICE", "BLOCKED", "NO_GO",
}


def test_006b01_envelope_schema_examples_and_bindings():
    schema = json.loads((ROOT / "content/006b01/schemas/content-envelope.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    for name in ("page.json", "course.json"):
        validator.validate(json.loads((ROOT / "content/006b01/examples" / name).read_text(encoding="utf-8")))
    bindings = json.loads((ROOT / "content/006b01/examples/site-bindings.json").read_text(encoding="utf-8"))
    assert len({item["entryId"] for item in bindings}) == 1
    assert len({item["siteId"] for item in bindings}) == 2
    assert all(item["state"] == "draft" for item in bindings)


def test_006b01_acceptance_matrix_report_and_selector_fixes():
    report = (ROOT / "docs/REPORT-006B-01.md").read_text(encoding="utf-8")
    for needle in (
        "REPORT-006B-01", "a01a20b3ba9ddffa3e82f38ff35d032aaf017f5d", "a20d65cdc05ede0a3ebaf2bd3e01fb9f984094ce",
        "da993087facc2ac32a3e243897e5a318513fec82", "52491319169", "003-e2e-results.json", "005r5a-e2e-results.json",
        "005r3-e2e-results.json", "NO_GO", "16 项全部 PASS", "128 条路由全部 PASS_FIXTURE",
    ):
        assert needle in report, needle
    assert "{{" not in report
    with (ROOT / "tests/acceptance-006b01.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 36 and len({row["id"] for row in rows}) == 36
    assert [row["id"] for row in rows] == [f"U-C{i:02d}" for i in range(1, 37)]
    assert {row["task"] for row in rows} == {f"U{i:02d}" for i in range(1, 11)}
    for row in rows:
        assert row["status"] in ALLOWED
        if row["status"] == "PASS_FIXTURE":
            assert row["testedSha"] and row["evidence"], row["id"]
        if row["status"] != "NOT_RUN":
            assert row["evidence"], row["id"]
        assert row["status"] not in {"PASS_REAL", "PASS_INTEGRATED_SANDBOX"}, "no real source/integrated sandbox ran"

    lead = (ROOT / "frontend/components/LeadForm.tsx").read_text(encoding="utf-8")
    consult = (ROOT / "frontend/components/PublicConsult.tsx").read_text(encoding="utf-8")
    e2e3 = (ROOT / "scripts/e2e_003.mjs").read_text(encoding="utf-8")
    e2e5 = (ROOT / "scripts/e2e_005r5a.mjs").read_text(encoding="utf-8")
    assert 'aria-label="咨询留资表单"' in lead and 'className="lead"' in lead
    assert 'aria-label="公开咨询匹配表单"' in consult and 'className="consult-form"' in consult
    assert 'form[aria-label="咨询留资表单"]' in e2e3 and '[role="status"]' in e2e3
    assert 'form[aria-label="咨询留资表单"]' in e2e5 and "form.lead" not in e2e5
