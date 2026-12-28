"""Read-only mapping/dry-run for AP-PORTAL-005R5 eight-site planning content.

Validates content/005r5/config against the existing content/005 typed catalog and
content/004b talent bundles, and invokes the existing read-only catalog dry-run
for each site. Never writes a database row, never publishes, never contacts a
production host. Writes an optional JSON report to evidence/.

Usage: python scripts/r5_content_mapping.py [--out evidence/005r5-content-mapping.json]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_portal.content_import import catalog_bundle, catalog_hash, dry_run_catalog  # noqa: E402

R5_CONFIG = ROOT / "content" / "005r5" / "config"
CATALOG = ROOT / "content" / "005" / "config"
BUNDLES_004B = ROOT / "content" / "004b"
ISOLATED_SUFFIX = ".r5.portal.test"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_sha(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _isolated_host(site_id: str) -> str:
    return f"{site_id}{ISOLATED_SUFFIX}"


def build_report(config_dir: Path = R5_CONFIG) -> dict[str, Any]:
    drafts = _load(config_dir / "portal_content_drafts.json")
    matrix = _load(config_dir / "course_launch_matrix.json")
    launch = _load(config_dir / "site_launch.json")
    manifest = _load(config_dir / "source_manifest.json")

    bundle = catalog_bundle()
    courses = {item["id"]: item for item in bundle["courses"]}
    programs = {item["id"]: item for item in bundle["programs"]}
    products = {item["id"]: item for item in bundle["products"]}
    roles = {item["id"]: item for item in bundle["facultyRoles"]}
    relations = {item["siteId"]: item for item in bundle["siteRelations"]}

    profiles = _load(BUNDLES_004B / "config" / "portal_profiles.json")
    profile_ids = {item["siteId"] for item in profiles.get("profiles") or []}
    bundle_manifest = _load(BUNDLES_004B / "config" / "import_manifest.json")
    bundles_by_site = {item["siteId"]: item for item in bundle_manifest}

    errors: list[str] = []
    warnings: list[str] = []
    site_reports: list[dict[str, Any]] = []
    matrix_sites = {item["siteId"]: item for item in matrix.get("sites") or []}
    draft_sites = drafts.get("sites") or []
    if len(draft_sites) != 8:
        errors.append(f"expected 8 planning sites, got {len(draft_sites)}")
    if set(matrix_sites) != {item.get("siteId") for item in draft_sites}:
        errors.append("draft siteIds do not match course_launch_matrix siteIds")
    if set(launch.get("hosts", {})) != {item.get("siteId") for item in draft_sites}:
        errors.append("site_launch hosts do not match draft siteIds")
    if len({item.get("host") for item in draft_sites}) != len(draft_sites):
        errors.append("duplicate planning hosts")
    reserved = set(launch.get("reservedProductHosts") or [])
    if reserved & {item.get("host") for item in draft_sites}:
        errors.append("planning host uses a reserved product host")
    if any(item.get("status") != "DRAFT_ONLY" for item in draft_sites):
        errors.append("planning draft status must be DRAFT_ONLY")
    if any(item.get("mediaRef") is not None for item in draft_sites):
        errors.append("planning draft must not attach media before review")

    for draft in draft_sites:
        site_id = draft.get("siteId")
        if not isinstance(site_id, str) or not site_id:
            errors.append("planning site missing siteId")
            continue
        site_errors: list[str] = []
        site_matrix = matrix_sites.get(site_id)
        if not site_matrix:
            site_errors.append("course_launch_matrix site missing")
            site_matrix = {"programs": [], "courses": []}
        matrix_programs = {item["id"]: item for item in site_matrix.get("programs") or []}
        matrix_courses = {item["id"]: item for item in site_matrix.get("courses") or []}

        featured = set(draft.get("featuredProgramRefs") or [])
        if featured != set(matrix_programs):
            site_errors.append("featuredProgramRefs do not match matrix programs")
        for program_id in sorted(featured):
            program = programs.get(program_id)
            if not program:
                site_errors.append(f"program ref missing from content/005: {program_id}")
                continue
            if set(program.get("courseRefs") or []) - set(courses):
                site_errors.append(f"program {program_id} references missing courses")
        for course_id in sorted(matrix_courses):
            if course_id not in courses:
                site_errors.append(f"matrix course missing from content/005: {course_id}")
        matrix_course_refs = {course_id for program in site_matrix.get("programs") or [] for course_id in program.get("courseRefs") or []}
        if matrix_course_refs != set(matrix_courses):
            site_errors.append("matrix program courseRefs do not match matrix courses")
        for course in site_matrix.get("courses") or []:
            if course.get("availability") != "planned":
                site_errors.append(f"matrix course {course.get('id')} must remain planned")
            if course.get("sourceCourseId") is not None or course.get("sourceRevision") is not None:
                site_errors.append(f"matrix course {course.get('id')} must not invent sourceCourseId/sourceRevision")
        missing_products = sorted(set(draft.get("productRefs") or []) - set(products))
        if missing_products:
            site_errors.append(f"product refs missing from content/005: {missing_products}")
        missing_roles = sorted(set(draft.get("facultyRoleRefs") or []) - set(roles))
        if missing_roles:
            site_errors.append(f"faculty role refs missing from content/005: {missing_roles}")
        if draft.get("publication") != "REVIEW_REQUIRED":
            site_errors.append("publication must be REVIEW_REQUIRED")
        if draft.get("worksPolicy") != "authorized_only_no_samples_public":
            site_errors.append("worksPolicy must not publish samples")
        if draft.get("host") != launch.get("hosts", {}).get(site_id):
            site_errors.append("site_launch host mismatch")
        relation = relations.get(site_id)
        if not relation:
            site_errors.append("site relation missing from content/005")
        elif relation.get("domain") != draft.get("host"):
            site_errors.append("content/005 site relation domain mismatch")

        dry = dry_run_catalog(site_id=site_id, locale="zh-CN")
        if not dry.get("ok"):
            site_errors.extend(f"catalog dry-run: {item}" for item in dry.get("errors") or ["failed"])

        existing_bundle = bundles_by_site.get(site_id)
        if site_id != "education":
            if site_id not in profile_ids:
                site_errors.append("004b talent profile missing")
            if not existing_bundle:
                site_errors.append("004b bundle manifest entry missing")
        elif existing_bundle:
            warnings.append("education has an unexpected 004b bundle entry")

        report = {
            "siteId": site_id,
            "planningHost": draft.get("host"),
            "isolatedHost": _isolated_host(site_id),
            "matchedDomain": launch.get("hosts", {}).get(site_id) == draft.get("host"),
            "status": draft.get("status"),
            "publication": draft.get("publication"),
            "writeMode": "DRAFT_ONLY_DRY_RUN",
            "dbWrites": 0,
            "published": 0,
            "mediaRef": draft.get("mediaRef"),
            "featuredProgramRefs": sorted(featured),
            "matrixCourseRefs": sorted(matrix_courses),
            "productRefCount": len(draft.get("productRefs") or []),
            "facultyRoleRefCount": len(draft.get("facultyRoleRefs") or []),
            "existingCatalog": {
                "relationCourses": len((relation or {}).get("courseRefs") or []),
                "relationPrograms": len((relation or {}).get("programRefs") or []),
                "dryRunOk": bool(dry.get("ok")),
                "dryRunHash": dry.get("dryRunHash"),
                "summary": dry.get("summary"),
                "unverifiedRefs": len(dry.get("unverified") or []),
                "unverifiedAreReadOnlyPlanning": True,
            },
            "existing004bBundle": {
                "bundle": existing_bundle.get("bundle") if existing_bundle else None,
                "pages": existing_bundle.get("pages") if existing_bundle else None,
            },
            "contentHash": _canonical_sha(draft),
            "errors": site_errors,
        }
        errors.extend(f"{site_id}: {item}" for item in site_errors)
        site_reports.append(report)

    sources = manifest.get("sources") or []
    source_manifest_ok = bool(sources) and all(item.get("status") == "BLOCKED_REAL_SOURCE" for item in sources)
    if not source_manifest_ok:
        errors.append("source_manifest must keep every source BLOCKED_REAL_SOURCE")
    if any(item.get("enrollOpen") for item in draft_sites):
        errors.append("planning drafts must not open enrollment")

    return {
        "schemaVersion": "portal.r5-content-mapping/v1",
        "sourcePack": "AP-PORTAL-005R5",
        "mode": "dry-run only; no database writes; no publishing; no production DNS/auth/flags",
        "configHashes": {path.name: _sha256(path) for path in sorted(config_dir.glob("*.json"))},
        "catalogHash": catalog_hash(),
        "repoCatalogCounts": {
            "courses": len(courses),
            "programs": len(programs),
            "products": len(products),
            "facultyRoles": len(roles),
            "siteRelations": len(relations),
        },
        "siteLaunchPilotOrder": launch.get("pilotOrder"),
        "firstIsolatedPilot": launch.get("firstIsolatedPilot"),
        "isolatedHostSuffix": ISOLATED_SUFFIX,
        "productionHostsTouched": [],
        "dbWrites": 0,
        "published": 0,
        "sourceManifest": {
            "status": manifest.get("status"),
            "sources": [{"id": item.get("id"), "status": item.get("status")} for item in sources],
            "allBlockedRealSource": source_manifest_ok,
        },
        "sites": site_reports,
        "summary": {
            "sites": len(site_reports),
            "ok": not errors,
            "errors": errors,
            "warnings": warnings,
            "plannedCourses": sum(len(item["matrixCourseRefs"]) for item in site_reports),
            "dbWrites": 0,
            "published": 0,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = build_report()
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(
        json.dumps(
            {
                "ok": report["summary"]["ok"],
                "sites": report["summary"]["sites"],
                "plannedCourses": report["summary"]["plannedCourses"],
                "dbWrites": report["summary"]["dbWrites"],
                "published": report["summary"]["published"],
                "errors": report["summary"]["errors"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if report["summary"]["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
