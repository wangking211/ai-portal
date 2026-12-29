from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"NOT_RUN", "PASS_FIXTURE", "PASS_INTEGRATED_SANDBOX", "PASS_REAL", "FAIL", "BLOCKED_REAL_SOURCE", "BLOCKED_DEVICE", "BLOCKED", "NO_GO"}
R3_SHA = "d193472104c040225ae89d0262923d1cd3fd9679"
BASE_SHA = "1ee95810f5460a2a62d73fd66f93f89c4c76b87c"


def test_006b01r3_example_migration_and_adr():
    example = json.loads((ROOT / "content/006b01-r3/config/activation-candidate.example.json").read_text(encoding="utf-8"))
    assert example["exampleOnly"] is True and example["productionAllowed"] is False and example["approvalRef"] is None
    assert example["mode"] == "ISOLATED_UNIFIED" and example["activeRoutes"][0]["route"] == "/" and "/old" in example["removedRoutes"]
    sql = (ROOT / "src/ai_portal/migrations/019_portal.sql").read_text(encoding="utf-8")
    created = [line.strip() for line in sql.splitlines() if line.strip().upper().startswith("CREATE TABLE")]
    assert len(created) == 4
    for table in ("site_activation_candidates", "site_activation_approvals", "site_activations", "site_activation_roots"):
        assert any(table in line for line in created)
    assert "DROP TABLE" not in sql.upper() and "DELETE FROM" not in sql.upper()
    adr = (ROOT / "docs/adr/ADR-006B01-R3-unified-activation.md").read_text(encoding="utf-8")
    for needle in ("site_activation_roots", "019_portal.sql", "no per-kind", "NO_GO", "generation"):
        assert needle in adr, needle


def test_006b01r3_acceptance_report_and_history():
    report = (ROOT / "docs/REPORT-006B-01-R3.md").read_text(encoding="utf-8")
    for needle in (
        "REPORT-006B-01-R3", BASE_SHA, R3_SHA, "52554985703", "ADR-006B01-R3-unified-activation.md",
        "019_portal.sql", "BLOCKED_REAL_SOURCE", "NO_GO", "tests/acceptance-006b01-r3.csv",
        "tests/acceptance-006b01-r2a.csv", "tests/acceptance-006b01-r2.csv",
        "tests/acceptance-006b01-r1.csv", "tests/acceptance-006b01.csv",
    ):
        assert needle in report, needle
    with (ROOT / "tests/acceptance-006b01-r3.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert all(None not in row for row in rows)
    assert len(rows) == 46 and len({row["id"] for row in rows}) == 46
    assert [row["id"] for row in rows] == [f"R3-C{i:02d}" for i in range(1, 47)]
    assert {row["task"] for row in rows} == {f"A{i:02d}" for i in range(0, 11)}
    for row in rows:
        assert row["status"] in ALLOWED, row["id"]
        assert row["status"] not in {"PASS_REAL", "PASS_INTEGRATED_SANDBOX"}
        if row["status"] == "PASS_FIXTURE":
            assert row["testedSha"] in {R3_SHA, BASE_SHA}, row["id"]
            assert row["evidence"], row["id"]
        if row["status"] != "NOT_RUN":
            assert row["evidence"], row["id"]
    by_id = {row["id"]: row for row in rows}
    assert by_id["R3-C01"]["testedSha"] == BASE_SHA and by_id["R3-C01"]["status"] == "PASS_FIXTURE"
    for row_id in ("R3-C43", "R3-C44", "R3-C45"):
        assert by_id[row_id]["status"] == "BLOCKED"
    for row_id in ("R3-C03", "R3-C04", "R3-C33", "R3-C36", "R3-C40"):
        assert by_id[row_id]["status"] == "NOT_RUN"
    # Historical matrices preserved (counts unchanged) and updated with R3 notes.
    for name, key, expected in (
        ("acceptance-006b01-r2a.csv", "id", 39),
        ("acceptance-006b01-r2.csv", "id", 45),
        ("acceptance-006b01-r1.csv", "checkId", 39),
        ("acceptance-006b01.csv", "id", 36),
    ):
        with (ROOT / "tests" / name).open(encoding="utf-8", newline="") as handle:
            historical = list(csv.DictReader(handle))
        assert len(historical) == expected, name
        assert any("R3" in (row.get("evidence") or "") for row in historical), name
    with (ROOT / "tests/acceptance-006b01-r2a.csv").open(encoding="utf-8", newline="") as handle:
        r2a = {row["id"]: row for row in csv.DictReader(handle)}
    assert r2a["SH-C37"]["status"] == "PASS_FIXTURE" and r2a["SH-C37"]["testedSha"] == BASE_SHA
    assert "52554985703" in r2a["SH-C37"]["evidence"] and "BLOCKED" in r2a["SH-C37"]["evidence"]
