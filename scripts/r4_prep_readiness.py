"""R4-PREP readiness audit (AP-PORTAL-006B-01-R4-PREP).

Read-only validation and redacted summary of the 8-site content operations review pack.
Never approves content, never imports/publishes anything, never contacts real sources.
Outputs only counts, IDs, statuses and hashes (no titles/PII/secrets).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = ROOT / "content" / "006b01-r4-prep"
KINDS = ("course", "program", "product", "faculty_role", "work_sample", "site")
EXPECTED_GATES = {
    "G0": {"BLOCKED_R3A", "PASS_FIXTURE", "BLOCKED"},
    "G1": {"REVIEW_REQUIRED", "APPROVED", "BLOCKED"},
    "G2": {"BLOCKED_REAL_SOURCE", "APPROVED"},
    "G3": {"BLOCKED", "READY", "NO_GO"},
    "G4": {"NO_GO", "GO"},
    "G5": {"NO_GO", "APPROVED"},
}
APPROVAL_FIELDS = ("owner_confirmed", "source_id", "source_revision", "approval_ref", "evidence_ref", "reviewed_at", "review_result")


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_review(root: Path = DEFAULT_ROOT) -> dict[str, Any]:
    review_dir = root / "review"
    content = _read_csv(review_dir / "content_review_queue.csv")
    sites = _read_csv(review_dir / "site_launch_queue.csv")
    sources = _read_csv(review_dir / "source_approval_queue.csv")
    gates = _read_csv(review_dir / "gate_queue.csv")
    summary = json.loads((review_dir / "catalog_summary.json").read_text(encoding="utf-8"))
    return {"content": content, "sites": sites, "sources": sources, "gates": gates, "summary": summary}


def build_readiness(root: Path = DEFAULT_ROOT) -> dict[str, Any]:
    data = load_review(root)
    content, sites, sources, gates, summary = data["content"], data["sites"], data["sources"], data["gates"], data["summary"]
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    by_kind: dict[str, list[dict[str, str]]] = {kind: [] for kind in KINDS}
    for index, row in enumerate(content):
        kind = row.get("kind", "")
        existing_id = row.get("existing_id", "")
        if kind not in by_kind:
            errors.append(f"content[{index}]:unknown_kind")
            continue
        if not existing_id:
            errors.append(f"content[{index}]:missing_id")
        key = (kind, existing_id)
        if key in seen:
            errors.append(f"content[{index}]:duplicate:{kind}:{existing_id}")
        seen.add(key)
        by_kind[kind].append(row)
    site_ids = {row.get("site_id", "") for row in sites}
    course_ids = {row.get("existing_id", "") for row in by_kind["course"]}
    program_ids = {row.get("existing_id", "") for row in by_kind["program"]}
    dangling: list[str] = []
    for site in sites:
        for ref in filter(None, (site.get("required_course_refs") or "").split(";")):
            if ref not in course_ids:
                dangling.append(f"site:{site.get('site_id')}->course:{ref}")
        if site.get("pilot_program") and site["pilot_program"] not in program_ids:
            dangling.append(f"site:{site.get('site_id')}->program:{site['pilot_program']}")
        if site.get("gate") != "BLOCKED_R3A_AND_SOURCE" and not site.get("approval_ref"):
            errors.append(f"site:{site.get('site_id')}:gate_without_approval")
    for row in content:
        for ref in filter(None, (row.get("site_refs") or "").split(";")):
            if ref not in site_ids:
                dangling.append(f"{row.get('kind')}:{row.get('existing_id')}->site:{ref}")
    for source in sources:
        if source.get("status") not in {"BLOCKED_REAL_SOURCE", "APPROVED"}:
            errors.append(f"source:{source.get('source')}:invalid_status")
        if source.get("status") == "APPROVED" and not (source.get("owner") and source.get("approved_origin") and source.get("evidence_ref")):
            errors.append(f"source:{source.get('source')}:approved_without_evidence")
    gate_map: dict[str, str] = {}
    for gate in gates:
        gate_id = gate.get("gate", "")
        gate_map[gate_id] = gate.get("status", "")
        if gate_id not in EXPECTED_GATES:
            errors.append(f"gate:{gate_id}:unknown")
        elif gate.get("status") not in EXPECTED_GATES[gate_id]:
            errors.append(f"gate:{gate_id}:invalid_status:{gate.get('status')}")
    if set(gate_map) != set(EXPECTED_GATES):
        errors.append("gate_set_mismatch")
    approved_content = [
        row for row in content
        if any((row.get(field) or "").strip() for field in APPROVAL_FIELDS)
    ]
    owner_confirmed = sum(1 for row in content if (row.get("owner_confirmed") or "").strip())
    source_bound = sum(1 for row in content if (row.get("source_id") or "").strip() and (row.get("source_revision") or "").strip())
    approved_sites = sum(1 for row in sites if (row.get("approval_ref") or "").strip())
    approved_sources = sum(1 for row in sources if row.get("status") == "APPROVED" and (row.get("approved_origin") or "").strip())
    pilot_courses = sorted({ref for site in sites for ref in (site.get("required_course_refs") or "").split(";") if ref})
    summary_counts = {kind: len(by_kind[kind]) for kind in KINDS}
    if summary_counts != summary.get("counts"):
        errors.append("summary_counts_mismatch")
    if len(content) != summary.get("review_rows"):
        errors.append("summary_review_rows_mismatch")
    if dangling:
        errors.append("dangling_refs")
    expected_counts = {kind: len(by_kind[kind]) for kind in KINDS}
    status = "REVIEW_REQUIRED_AND_BLOCKED"
    if owner_confirmed or approved_content or approved_sites or approved_sources or any(value in {"APPROVED", "GO", "READY"} for value in gate_map.values()):
        status = "REVIEW_IN_PROGRESS_OR_DECIDED"
    if errors:
        status = "INVALID_QUEUE"
    return {
        "status": status,
        "source": "copied R4-PREP review pack (not live database, not imported/published)",
        "counts": expected_counts,
        "reviewRows": len(content),
        "sites": len(sites),
        "sources": len(sources),
        "gates": gate_map,
        "ownersConfirmed": owner_confirmed,
        "contentRowsWithAnyApprovalField": len(approved_content),
        "sourceBoundObjects": source_bound,
        "approvedSites": approved_sites,
        "approvedSources": approved_sources,
        "pilotCourses": pilot_courses,
        "pilotCourseCount": len(pilot_courses),
        "pendingReviewRows": len(content) - len(approved_content),
        "errors": sorted(set(errors)),
        "danglingRefs": dangling,
        "integrity": {
            "sha256": {
                "content_review_queue.csv": _sha256_file(root / "review" / "content_review_queue.csv"),
                "site_launch_queue.csv": _sha256_file(root / "review" / "site_launch_queue.csv"),
                "source_approval_queue.csv": _sha256_file(root / "review" / "source_approval_queue.csv"),
                "gate_queue.csv": _sha256_file(root / "review" / "gate_queue.csv"),
                "catalog_summary.json": _sha256_file(root / "review" / "catalog_summary.json"),
            }
        },
        "noImport": True,
        "noPublish": True,
        "productionStatus": "NO_GO",
        "realSourceStatus": "BLOCKED_REAL_SOURCE" if approved_sources == 0 else "PARTIAL_APPROVAL_RECORDED",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="R4-PREP read-only readiness audit")
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    result = build_readiness(Path(args.root))
    text = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if not result["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
