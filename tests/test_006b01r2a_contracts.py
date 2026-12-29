from __future__ import annotations

import csv
import json
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"NOT_RUN", "PASS_FIXTURE", "PASS_INTEGRATED_SANDBOX", "PASS_REAL", "FAIL", "BLOCKED_REAL_SOURCE", "BLOCKED_DEVICE", "BLOCKED", "NO_GO"}
NEW_SHA = "aab4bca6dbb32e8bcab67b1f2b34da319465de5a"
BASE_SHA = "9164e4554a00b94c8640a0510fe1da22f314fde1"


def test_006b01r2a_pack_example_and_strict_schemas():
    mapping = json.loads((ROOT / "content/006b01-r2a/config/mapping-plan-example.json").read_text(encoding="utf-8"))
    assert mapping["status"] == "FIXTURE_ONLY"
    assert set(mapping["bundle"]["activeRoutes"]) == {entry["target"]["route"] for entry in mapping["entries"] if entry["target"]["kind"] == "page"}
    assert not set(mapping["bundle"]["removedRoutes"]) & set(mapping["bundle"]["activeRoutes"])
    assert len({tuple(entry["legacyKey"]) for entry in mapping["entries"]}) == len(mapping["entries"])
    assert all(entry["target"]["visibility"] in ("shadow", "hidden") for entry in mapping["entries"])
    assert all(entry["target"]["publicPayload"]["commercial_availability"] == "not_for_sale" for entry in mapping["entries"] if entry["target"]["kind"] == "showcase")
    for name in ("article-v1.schema.json", "page-v1.schema.json", "showcase-v1.schema.json"):
        schema = json.loads((ROOT / "src/ai_portal/schemas" / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
    page = json.loads((ROOT / "src/ai_portal/schemas/page-v1.schema.json").read_text(encoding="utf-8"))
    showcase = json.loads((ROOT / "src/ai_portal/schemas/showcase-v1.schema.json").read_text(encoding="utf-8"))
    assert page["additionalProperties"] is False and showcase["additionalProperties"] is False
    assert showcase["properties"]["commercial_availability"] == {"const": "not_for_sale"}
    sql = (ROOT / "src/ai_portal/migrations/018_portal.sql").read_text(encoding="utf-8")
    created = [line.strip() for line in sql.splitlines() if line.strip().upper().startswith("CREATE TABLE")]
    assert len(created) == 3
    for table in ("shadow_import_runs", "shadow_import_items", "shadow_site_bundles"):
        assert any(table in line for line in created)
    assert "page" not in " ".join(line.lower() for line in created if "shadow_" not in line.lower())
    assert "DROP TABLE" not in sql.upper() and "DELETE FROM" not in sql.upper()


def test_006b01r2a_acceptance_report_and_history():
    report = (ROOT / "docs/REPORT-006B-01-R2A.md").read_text(encoding="utf-8")
    for needle in (
        "REPORT-006B-01-R2A",
        BASE_SHA,
        NEW_SHA,
        "52540769459",
        "018_portal.sql",
        "BLOCKED_REAL_SOURCE",
        "NO_GO",
        "tests/acceptance-006b01-r2a.csv",
        "tests/acceptance-006b01-r2.csv",
        "tests/acceptance-006b01-r1.csv",
        "tests/acceptance-006b01.csv",
    ):
        assert needle in report, needle
    with (ROOT / "tests/acceptance-006b01-r2a.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 39 and len({row["id"] for row in rows}) == 39
    assert [row["id"] for row in rows] == [f"SH-C{i:02d}" for i in range(1, 40)]
    assert {row["task"] for row in rows} == {f"SH{i:02d}" for i in range(0, 10)}
    for row in rows:
        assert row["status"] in ALLOWED, row["id"]
        assert row["status"] not in {"PASS_REAL", "PASS_INTEGRATED_SANDBOX"}
        if row["status"] == "PASS_FIXTURE":
            assert row["testedSha"] in {BASE_SHA, NEW_SHA, "1ee95810f5460a2a62d73fd66f93f89c4c76b87c"}, row["id"]
            assert row["evidence"], row["id"]
        if row["status"] != "NOT_RUN":
            assert row["evidence"], row["id"]
    by_id = {row["id"]: row for row in rows}
    assert by_id["SH-C01"]["testedSha"] == BASE_SHA and by_id["SH-C01"]["status"] == "PASS_FIXTURE"
    assert by_id["SH-C30"]["status"] == "NOT_RUN" and by_id["SH-C33"]["status"] == "NOT_RUN"
    # R3 A00 backfilled same-SHA CI run 52554985703 while retaining the earlier BLOCKED note in evidence.
    assert by_id["SH-C37"]["status"] == "PASS_FIXTURE"
    assert by_id["SH-C37"]["testedSha"] == "1ee95810f5460a2a62d73fd66f93f89c4c76b87c"
    assert "BLOCKED" in by_id["SH-C37"]["evidence"] and "52554985703" in by_id["SH-C37"]["evidence"]
    # Historical matrices preserved and updated with R2A notes.
    with (ROOT / "tests/acceptance-006b01-r2.csv").open(encoding="utf-8", newline="") as handle:
        r2 = list(csv.DictReader(handle))
    assert len(r2) == 45 and [row["id"] for row in r2] == [f"M-C{i:02d}" for i in range(1, 46)]
    r2_by_id = {row["id"]: row for row in r2}
    assert r2_by_id["M-C07"]["status"] == "PASS_FIXTURE" and r2_by_id["M-C07"]["testedSha"] == BASE_SHA
    assert any("R2A note" in row["evidence"] for row in r2)
    assert sum(1 for row in r2 if row["status"] == "PASS_FIXTURE") >= 35
    with (ROOT / "tests/acceptance-006b01-r1.csv").open(encoding="utf-8", newline="") as handle:
        r1 = list(csv.DictReader(handle))
    assert len(r1) == 39 and [row["checkId"] for row in r1] == [f"R1-C{i:02d}" for i in range(1, 40)]
    assert sum("R2A note" in row["evidence"] for row in r1) >= 5
    with (ROOT / "tests/acceptance-006b01.csv").open(encoding="utf-8", newline="") as handle:
        old = list(csv.DictReader(handle))
    assert len(old) == 36 and [row["id"] for row in old] == [f"U-C{i:02d}" for i in range(1, 37)]
    assert sum("R2A note" in row["evidence"] for row in old) >= 3
    assert next(row for row in old if row["id"] == "U-C35")["status"] == "BLOCKED_REAL_SOURCE"
