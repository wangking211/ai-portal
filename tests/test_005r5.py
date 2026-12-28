from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from migration_drill_012 import run_drill  # noqa: E402

VALID_STATUSES = {"NOT_RUN", "PASS_FIXTURE", "PASS_REAL", "FAIL", "BLOCKED", "BLOCKED_DEVICE", "BLOCKED_REAL_SOURCE", "NO_GO"}


def test_012_migration_drill_backs_up_upgrades_and_restores_011(tmp_path: Path):
    report = run_drill(tmp_path)
    assert report["appliedTo011"] == ["010_portal.sql", "011_portal.sql"]
    assert report["upgrade"]["indexesCreated"] is True
    assert report["upgrade"]["idempotent"] is True
    assert report["upgrade"]["dataUnchanged"] is True
    assert report["upgrade"]["indexUsedByCatalogOrder"] is True
    assert report["upgrade"]["indexUsedByBindingLookup"] is True
    assert report["upgrade"]["integrity"]["integrityCheck"] == "ok"
    assert report["restore"]["matchesPreMigration"] is True
    assert report["restore"]["schemaIs011"] is True
    assert report["restore"]["integrity"]["integrityCheck"] == "ok"
    assert "012_portal.sql" in report["upgrade"]["first"]["migrations"]
    assert "012_portal.sql" not in report["restore"]["migrations"]


def test_r4_acceptance_matrix_is_filled_for_all_49_checks():
    rows = list(csv.DictReader((ROOT / "tests" / "acceptance-005r4.csv").open(encoding="utf-8-sig")))
    assert len(rows) == 49
    assert len({row["id"] for row in rows}) == 49
    assert {row["task"] for row in rows} == {f"R4-{i:02d}" for i in range(10)}
    assert {row["status"] for row in rows} <= VALID_STATUSES
    assert all(row["evidence"].strip() for row in rows)
    by_id = {row["id"]: row for row in rows}
    assert by_id["R4-03-04"]["status"] == "PASS_FIXTURE"
    assert by_id["R4-03-05"]["status"] == "BLOCKED"
    assert by_id["R4-07-01"]["status"] == "BLOCKED_REAL_SOURCE"
    assert by_id["R4-08-03"]["status"] == "BLOCKED_DEVICE"
    assert by_id["R4-09-02"]["status"] == "NO_GO"
    assert "NOT_RUN" in {row["status"] for row in rows}


def test_r4_report_records_r5_closure_evidence_and_limits():
    text = (ROOT / "docs" / "REPORT-005R4.md").read_text(encoding="utf-8")
    for needle in (
        "7e72149ebb30f840f61bb8166cd9924e15af5905",
        "52215178910",
        "204 passed, 1 skipped",
        "test_005r4_atomic.py",
        "005r4-catalog-bench-r5-closure.json",
        "011 → 012",
        "ownerSlaApproved=false",
        "BLOCKED_REAL_SOURCE",
        "NO_GO",
    ):
        assert needle in text, needle


def test_r5_content_mapping_dry_run_validates_eight_sites_without_writes():
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    from r5_content_mapping import build_report

    report = build_report()
    assert report["summary"]["ok"] is True, report["summary"]["errors"]
    assert report["summary"]["sites"] == 8
    assert report["summary"]["plannedCourses"] == 57
    assert report["summary"]["dbWrites"] == 0 and report["summary"]["published"] == 0
    assert report["productionHostsTouched"] == []
    assert report["sourceManifest"]["allBlockedRealSource"] is True
    for site in report["sites"]:
        assert site["isolatedHost"].endswith(".r5.portal.test")
        assert site["writeMode"] == "DRAFT_ONLY_DRY_RUN"
        assert site["dbWrites"] == 0 and site["published"] == 0
        assert site["existingCatalog"]["dryRunOk"] is True
    assert all(name.endswith(".json") for name in report["configHashes"])
    assert len(report["configHashes"]) == 4


def test_r5_isolated_seed_creates_eight_draft_sites_on_test_hosts(tmp_path: Path):
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    from r5_isolated_seed import seed_isolated

    report = seed_isolated(tmp_path / "r5-seed")
    assert report["summary"]["sites"] == 8
    assert report["summary"]["draftPages"] == 16
    assert report["summary"]["publishedPointers"] == 0
    assert report["summary"]["verifiedDomains"] == 0
    assert report["summary"]["productionHostsTouched"] == []
    for site in report["sites"]:
        assert site["isolatedHost"].endswith(".r5.portal.test")
        assert site["published"] is False
        assert site["draftPages"] == ["/", "/contact"]
    try:
        seed_isolated(tmp_path / "r5-seed")
    except RuntimeError as exc:
        assert "empty workdir" in str(exc)
    else:
        raise AssertionError("existing isolated database must be refused")


def test_r5_acceptance_matrix_and_report_keep_unverified_items_explicit():
    rows = list(csv.DictReader((ROOT / "tests" / "acceptance-005r5.csv").open(encoding="utf-8-sig")))
    assert len(rows) == 43
    assert len({row["id"] for row in rows}) == 43
    assert {row["task"] for row in rows} == {f"R5-{i:02d}" for i in range(9)}
    assert {row["status"] for row in rows} <= VALID_STATUSES
    assert all(row["evidence"].strip() for row in rows)
    by_id = {row["id"]: row for row in rows}
    assert by_id["R5-00-01"]["status"] == "PASS_FIXTURE"
    assert by_id["R5-00-02"]["status"] == "PASS_FIXTURE"
    assert by_id["R5-00-03"]["status"] == "PASS_FIXTURE"
    assert by_id["R5-00-04"]["status"] == "BLOCKED"
    assert by_id["R5-01-01"]["status"] == "NOT_RUN"
    assert by_id["R5-02-01"]["status"] == "PASS_FIXTURE"
    assert by_id["R5-02-02"]["status"] == "PASS_FIXTURE"
    assert by_id["R5-06-01"]["status"] == "BLOCKED_REAL_SOURCE"
    assert by_id["R5-05-03"]["status"] == "BLOCKED_DEVICE"
    assert by_id["R5-08-02"]["status"] == "NO_GO"
    assert "未达到建议目标" in by_id["R5-00-02"]["evidence"] or "NOT met" in by_id["R5-00-02"]["evidence"]
    report = (ROOT / "docs" / "REPORT-005R5.md").read_text(encoding="utf-8")
    assert "2cf2b70" in report and "NOT_RUN" in report and "BLOCKED_REAL_SOURCE" in report
    assert "非批准 SLA" in report
