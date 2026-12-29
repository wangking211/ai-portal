from __future__ import annotations

import copy
import csv
import json
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"NOT_RUN", "PASS_FIXTURE", "PASS_INTEGRATED_SANDBOX", "PASS_REAL", "FAIL", "BLOCKED_REAL_SOURCE", "BLOCKED_DEVICE", "BLOCKED", "NO_GO"}


def test_006b01r1_article_schema_example_and_metadata():
    schema = json.loads((ROOT / "content/006b01-r1/schemas/article-v1.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    article = json.loads((ROOT / "content/006b01-r1/examples/article.json").read_text(encoding="utf-8"))
    validator.validate(article)
    bad = copy.deepcopy(article)
    bad["blocks"][0]["data"]["unknown"] = True
    assert not validator.is_valid(bad)
    bad_kind = copy.deepcopy(article)
    bad_kind["blocks"][0]["kind"] = "raw_html"
    assert not validator.is_valid(bad_kind)
    missing = copy.deepcopy(article)
    del missing["seo"]
    assert not validator.is_valid(missing)
    metadata = json.loads((ROOT / "content/006b01-r1/examples/registry-metadata.json").read_text(encoding="utf-8"))
    assert metadata["kind"] == "article" and metadata["status"] == "fixture_only"
    assert (ROOT / "src/ai_portal" / metadata["schemaPath"]).exists()


def test_006b01r1_acceptance_matrices_and_report():
    report = (ROOT / "docs/REPORT-006B-01-R1.md").read_text(encoding="utf-8")
    for needle in (
        "REPORT-006B-01-R1", "262660bfd69e8558f04982e93e716cd8cc64ecf5", "ebe9bfa",
        "972467eb4070d7497a71e6be9d894b4e00f7ddfb", "52515155375", "wheel smoke passed",
        "BLOCKED_REAL_SOURCE", "NO_GO", "tests/acceptance-006b01-r1.csv",
    ):
        assert needle in report, needle
    assert "{{" not in report
    with (ROOT / "tests/acceptance-006b01-r1.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 39 and len({row["checkId"] for row in rows}) == 39
    assert [row["checkId"] for row in rows] == [f"R1-C{i:02d}" for i in range(1, 40)]
    assert {row["taskId"] for row in rows} == {f"F{i:02d}" for i in range(1, 11)}
    for row in rows:
        assert row["status"] in ALLOWED
        if row["status"] == "PASS_FIXTURE":
            assert row["testedSha"] and row["evidence"], row["checkId"]
        if row["status"] != "NOT_RUN":
            assert row["evidence"], row["checkId"]
        assert row["status"] not in {"PASS_REAL", "PASS_INTEGRATED_SANDBOX"}
    # Previous 36-row matrix preserved with updated honest statuses and same ids.
    with (ROOT / "tests/acceptance-006b01.csv").open(encoding="utf-8", newline="") as handle:
        old = list(csv.DictReader(handle))
    assert len(old) == 36 and [row["id"] for row in old] == [f"U-C{i:02d}" for i in range(1, 37)]
    assert all(row["status"] in ALLOWED for row in old)
    assert next(row for row in old if row["id"] == "U-C12")["status"] == "PASS_FIXTURE"
    assert next(row for row in old if row["id"] == "U-C35")["status"] == "BLOCKED_REAL_SOURCE"
