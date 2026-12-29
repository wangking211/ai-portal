"""Validate 006A pack-derived configs and acceptance matrix without side effects.

Reads content/006a/config/source_gate.json, content/006a/config/site_ops.json and
tests/acceptance-006a.csv. Never contacts any real source.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_portal.source_gate import validate_source_gate  # noqa: E402

ALLOWED_STATUSES = {
    "NOT_RUN",
    "PASS_FIXTURE",
    "PASS_REAL",
    "FAIL",
    "BLOCKED_REAL_SOURCE",
    "BLOCKED_DEVICE",
    "BLOCKED",
    "NO_GO",
}
ALLOWED_SITE_STATUSES = {"NOT_RUN", "PASS_FIXTURE", "BLOCKED_REAL_SOURCE", "BLOCKED"}
OPS_FIELDS = [
    "siteId",
    "contentType",
    "entityId",
    "beforeRevision",
    "afterRevision",
    "editorRole",
    "reviewerRole",
    "previewCheck",
    "releaseId",
    "publicCheck",
    "rollbackCheck",
    "duration",
    "errors",
    "feedback",
    "evidenceRef",
]


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate_site_ops(config: dict) -> dict:
    sites = config.get("sites")
    if not isinstance(sites, list) or len(sites) != 8:
        raise ValueError("site_ops must contain exactly 8 sites")
    seen: set[str] = set()
    total_ops = 0
    for site in sites:
        site_id = str(site.get("siteId") or "")
        if not site_id or site_id in seen:
            raise ValueError("duplicate or empty siteId")
        seen.add(site_id)
        host = str(site.get("isolatedHost") or "")
        if not host.endswith(".r5.portal.test") or host != f"{site_id}.r5.portal.test":
            raise ValueError(f"isolated host not allowlisted for {site_id}")
        if site.get("mode") != "TEST_FIXTURE_ONLY" or site.get("productionActivation") is not False:
            raise ValueError(f"production activation not allowed for {site_id}")
        if site.get("status") not in ALLOWED_SITE_STATUSES:
            raise ValueError(f"unknown site status for {site_id}")
        ops = site.get("operations")
        if ops != ["course", "program"]:
            raise ValueError(f"site {site_id} must declare course+program operations")
        total_ops += len(ops)
    if total_ops != 16:
        raise ValueError("site_ops must declare 16 operations")
    return {"ok": True, "sites": 8, "operations": total_ops, "siteIds": sorted(seen)}


def validate_ops_records(rows: list[dict], expected_pairs: set[tuple[str, str]]) -> dict:
    if len(rows) != 16:
        raise ValueError("expected 16 independent operational records")
    seen: set[tuple[str, str]] = set()
    for row in rows:
        missing = [field for field in OPS_FIELDS if field not in row or row[field] in (None, "")]
        if missing:
            raise ValueError(f"ops record missing fields: {missing}")
        if row.get("errors") not in (0, "0", "none", "[]", False):
            # errors may be recorded as a list/count; pass only explicit zero/empty markers
            if row.get("errors") != []:
                raise ValueError("ops record has open errors")
        key = (str(row["siteId"]), str(row["contentType"]))
        if key in seen:
            raise ValueError(f"duplicate ops record {key}")
        seen.add(key)
    if seen != expected_pairs:
        raise ValueError("ops records do not cover all 8 sites x course/program")
    return {"ok": True, "records": len(rows)}


def validate_acceptance(path: Path) -> dict:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != 40:
        raise ValueError(f"expected 40 acceptance rows, got {len(rows)}")
    ids = [row["checkId"] for row in rows]
    if len(set(ids)) != 40 or not all(ids):
        raise ValueError("acceptance ids must be unique and non-empty")
    for row in rows:
        status = row["status"]
        if status not in ALLOWED_STATUSES:
            raise ValueError(f"invalid status {status} for {row['checkId']}")
        if status == "PASS_REAL" and not (row.get("testedSha") and row.get("evidence")):
            raise ValueError(f"PASS_REAL requires testedSha and evidence: {row['checkId']}")
        if status == "PASS_FIXTURE" and not (row.get("testedSha") and row.get("evidence")):
            raise ValueError(f"PASS_FIXTURE requires testedSha and evidence: {row['checkId']}")
        if status != "NOT_RUN" and not row.get("evidence"):
            raise ValueError(f"{status} requires evidence note: {row['checkId']}")
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {"ok": True, "total": len(rows), "statuses": counts}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    result = {
        "sourceGate": validate_source_gate(load_json(ROOT / "content/006a/config/source_gate.json")),
        "siteOps": validate_site_ops(load_json(ROOT / "content/006a/config/site_ops.json")),
        "acceptance": validate_acceptance(ROOT / "tests/acceptance-006a.csv"),
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
