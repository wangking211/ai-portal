from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"NOT_RUN", "PASS_FIXTURE", "PASS_INTEGRATED_SANDBOX", "PASS_REAL", "FAIL", "BLOCKED_REAL_SOURCE", "BLOCKED_DEVICE", "BLOCKED", "NO_GO"}


def test_006b01r2_pack_examples_and_017_additive():
    mapping = json.loads((ROOT / "content/006b01-r2/config/mapping-example.json").read_text(encoding="utf-8"))
    manifest = json.loads((ROOT / "content/006b01-r2/config/reference-manifest-example.json").read_text(encoding="utf-8"))
    assert mapping["status"] == manifest["status"] == "FIXTURE_ONLY"
    assert {e["target"]["route"] for e in mapping["entries"] if e["target"]["kind"] == "page"} == set(mapping["legacyBundle"]["routes"])
    assert all(e["target"]["shadow"] for e in mapping["entries"])
    assert all(e["target"]["visibility"] == "hidden" for e in mapping["entries"] if e["legacy"]["state"] == "withdrawn")
    assert manifest["pinned"][0]["releaseId"] and manifest["pinned"][0]["revision"]
    assert manifest["liveQueries"][0]["onlyAuthorizedPublished"] is True
    sql = (ROOT / "src/ai_portal/migrations/017_portal.sql").read_text(encoding="utf-8")
    statements = [line.strip().rstrip(";").upper() for line in sql.splitlines() if line.strip() and not line.strip().startswith("--")]
    assert statements == ["ALTER TABLE CONTENT_SITE_RELEASES ADD COLUMN DEPENDENCY_MANIFEST TEXT"]


def test_006b01r2_acceptance_matrix_report_and_history_preserved():
    report = (ROOT / "docs/REPORT-006B-01-R2.md").read_text(encoding="utf-8")
    for needle in (
        "REPORT-006B-01-R2",
        "ed2535d7900317dc9a92d25d36eab251e35cdfbf",
        "b86698162c022653250c42ed3c04a2f98028b09c",
        "52522774508",
        "017_portal.sql",
        "BLOCKED_REAL_SOURCE",
        "NO_GO",
        "tests/acceptance-006b01-r2.csv",
        "tests/acceptance-006b01-r1.csv",
    ):
        assert needle in report, needle
    with (ROOT / "tests/acceptance-006b01-r2.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 45 and len({row["id"] for row in rows}) == 45
    assert [row["id"] for row in rows] == [f"M-C{i:02d}" for i in range(1, 46)]
    assert {row["task"] for row in rows} == {f"M{i:02d}" for i in range(0, 10)}
    for row in rows:
        assert row["status"] in ALLOWED
        assert row["status"] not in {"PASS_REAL", "PASS_INTEGRATED_SANDBOX"}
        if row["status"] == "PASS_FIXTURE":
            assert row["testedSha"] in {
                "b86698162c022653250c42ed3c04a2f98028b09c",
                "9164e4554a00b94c8640a0510fe1da22f314fde1",
                "aab4bca6dbb32e8bcab67b1f2b34da319465de5a",
            }
            assert row["evidence"]
        if row["status"] != "NOT_RUN":
            assert row["evidence"], row["id"]
    by_id = {row["id"]: row for row in rows}
    # R2A carry-forward updated these rows with fixture evidence while keeping historical notes.
    assert by_id["M-C07"]["status"] == "PASS_FIXTURE" and by_id["M-C07"]["testedSha"] == "9164e4554a00b94c8640a0510fe1da22f314fde1"
    for row_id in ("M-C11", "M-C13", "M-C15"):
        assert by_id[row_id]["status"] == "PASS_FIXTURE" and "R2A note" in by_id[row_id]["evidence"]
    # Historical R1 39-row and original 36-row matrices preserved with R2 notes.
    with (ROOT / "tests/acceptance-006b01-r1.csv").open(encoding="utf-8", newline="") as handle:
        r1 = list(csv.DictReader(handle))
    assert len(r1) == 39 and [row["checkId"] for row in r1] == [f"R1-C{i:02d}" for i in range(1, 40)]
    assert sum("R2 note" in row["evidence"] for row in r1) >= 5
    assert next(row for row in r1 if row["checkId"] == "R1-C38")["status"] == "BLOCKED"
    with (ROOT / "tests/acceptance-006b01.csv").open(encoding="utf-8", newline="") as handle:
        old = list(csv.DictReader(handle))
    assert len(old) == 36 and [row["id"] for row in old] == [f"U-C{i:02d}" for i in range(1, 37)]
    assert sum("R2 note" in row["evidence"] for row in old) >= 3
    assert next(row for row in old if row["id"] == "U-C35")["status"] == "BLOCKED_REAL_SOURCE"
    assert next(row for row in old if row["id"] == "U-C36")["status"] == "BLOCKED"
