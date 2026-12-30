"""R4-01 catalog content assets: enriched drafts, editorial blueprints and safe import policy."""
from __future__ import annotations

import json
import math
from contextlib import closing
from pathlib import Path

from ai_portal.content_import import catalog_bundle, dry_run_catalog, catalog_hash
from ai_portal.content_types import validate_typed_payload
from ai_portal.db import connect
from tests.test_005 import EDU, _admin, _import_education

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "content" / "005" / "config"
EDITORIAL = ROOT / "content" / "005" / "editorial"


def test_r401_catalog_validator_counts_references_and_editorial_blueprints():
    catalog = catalog_bundle()
    courses = {x["id"]: x for x in catalog["courses"]}
    programs = {x["id"]: x for x in catalog["programs"]}
    products = {x["id"]: x for x in catalog["products"]}
    roles = {x["id"]: x for x in catalog["facultyRoles"]}
    sites = {x["siteId"]: x for x in catalog["siteRelations"]}
    assert (len(courses), len(programs), len(products), len(roles), len(sites)) == (57, 23, 12, 8, 8)
    assert sum(len(c["modules"]) for c in courses.values()) == 236
    assert sum(c["hours"] for c in courses.values()) == 634
    assert sum(len(p["stages"]) for p in programs.values()) == 48
    for kind, items in (("course", courses), ("program", programs), ("product", products), ("faculty_role", roles)):
        assert len(items) == len({validate_typed_payload(kind, item)["slug"] for item in items.values()})
        for item_id, item in items.items():
            validated = validate_typed_payload(kind, item)
            assert validated["id"] == item_id
            if kind == "course":
                assert validated["level"] and validated["stage"] and validated["objectives"]
                assert item["state"] == "draft" and item["availability"] == "planned"
                assert item["sourceCourseId"] is None and item["sourceRevision"] is None
                assert item["teacherRefs"] == []
                assert math.isclose(sum(m["hours"] for m in item["modules"]), item["hours"])
                assert all(m.get("objectives") and m.get("practice") for m in validated["modules"])
                assert set(item["relatedProgramRefs"]) == {r for r, p in programs.items() if item_id in p["courseRefs"]}
            elif kind == "program":
                assert item["sourceProgramId"] is None and item["sourceRevision"] is None
                assert item["state"] == "draft" and item["availability"] == "planned"
                assert validated["stages"]
                assert all(st["required"] == (item["courseSelection"] == "required") for st in validated["stages"])
                assert [c for st in validated["stages"] for c in st["courseRefs"]] == item["courseRefs"]
                assert set(item["courseRefs"]) <= courses.keys() and set(item["facultyRoleRefs"]) <= roles.keys()
            elif kind == "product":
                assert all(f["claimState"] == "planned" and f["proofRef"] is None for f in validated["features"])
                assert item["capabilityClaimsState"] == "review_required" and not item["sourceRegistryId"]
                assert item["publicationState"] == "draft" and item["integrationState"] == "unverified"
            else:
                assert item["profileRefs"] == [] and item["publicProfileAllowed"] is False
    assert programs["PR-22"]["courseSelection"] == "elective"
    assert len({s["domain"] for s in sites.values()}) == 8 and sites["career-skills"]["domain"] == "skills.mizhike.com"
    for site in sites.values():
        for field, index in (("courseRefs", courses), ("programRefs", programs), ("productRefs", products), ("facultyRoleRefs", roles)):
            assert set(site[field]) <= index.keys()
        for program_id in site["programRefs"]:
            assert set(programs[program_id]["courseRefs"]) <= set(site["courseRefs"])
    for sample in catalog["workSamples"]:
        assert sample["state"] == "demo_only" and sample["publicAllowed"] is False
        assert sample["sourceRef"] is None and sample["creator"] is None and sample["courseRef"] in courses

    pages = json.loads((EDITORIAL / "site_solution_pages.json").read_text(encoding="utf-8"))
    briefs = json.loads((EDITORIAL / "faculty_role_briefs.json").read_text(encoding="utf-8"))
    queue = (EDITORIAL / "review_queue.csv").read_text(encoding="utf-8-sig").splitlines()
    assert len(pages) == 8 and {p["siteId"] for p in pages} == sites.keys()
    assert len(briefs) == 8 and queue[0].startswith("kind,id,title")
    assert len(queue) >= 100
    for page in pages:
        site = sites[page["siteId"]]
        assert page["proposedHost"] == site["domain"] and page["status"] == "draft_only"
        assert page["cta"]["enabled"] is False and page["publicWorksEnabled"] is False
        assert page["mediaApprovalRefs"] == []
        for field in ("programRefs", "productRefs", "facultyRoleRefs"):
            assert page[field] == site[field]
        assert set(page["featuredProgramRefs"]) <= set(site["programRefs"]) and len(page["journey"]) == 4

    digest = catalog_hash(catalog)
    assert digest.startswith("sha256:") and digest == catalog_hash()
    for site_id in sites:
        preview = dry_run_catalog(site_id=site_id)
        assert preview["ok"] is True, preview
        assert preview["publication"] == "draft_only" and preview["conflictPolicy"] == "block"
        assert preview["summary"]["workSamplesImported"] == 0
        assert preview["missingRefs"] == [] and preview["errors"] == []
        assert any("work samples" in warning for warning in preview["warnings"])
        assert preview["catalogHash"] == digest


def test_r401_isolated_draft_import_keeps_public_pointers_and_proves_payload(settings):
    app, session_id, client, csrf = _admin(settings, "platformadmin")
    with closing(connect(settings.portal_db)) as conn:
        before = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("published_pointers", "site_revisions", "content_site_releases")
        }
    imported = _import_education(client, session_id, csrf)
    assert imported["published"] is False
    assert imported["summary"]["courses"] == 57 and imported["summary"]["programs"] == 23
    assert imported["summary"]["products"] == 12 and imported["summary"]["facultyRoles"] == 8
    assert imported["summary"]["workSamplesImported"] == 0
    with closing(connect(settings.portal_db)) as conn:
        after = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("published_pointers", "site_revisions", "content_site_releases")
        }
        assert after == before
        types = dict(conn.execute("SELECT entity_type, COUNT(*) FROM content_entities GROUP BY entity_type"))
        assert types == {"course": 57, "program": 23, "product": 12, "faculty_role": 8}
        assert conn.execute("SELECT COUNT(*) FROM content_entities WHERE entity_type='work'").fetchone()[0] == 0
        course = conn.execute(
            """SELECT r.typed_payload FROM content_entities e JOIN content_revisions r
               ON r.entity_id = e.entity_id AND r.revision = e.current_revision
               WHERE e.entity_type='course' AND e.stable_slug='gen-101'"""
        ).fetchone()
        course_payload = json.loads(course["typed_payload"])
        assert course_payload["level"] and course_payload["objectives"]
        assert all(m.get("objectives") and m.get("practice") for m in course_payload["modules"])
        program = conn.execute(
            """SELECT r.typed_payload FROM content_entities e JOIN content_revisions r
               ON r.entity_id = e.entity_id AND r.revision = e.current_revision
               WHERE e.entity_type='program' AND e.stable_slug='pr-22'"""
        ).fetchone()
        program_payload = json.loads(program["typed_payload"])
        assert program_payload["courseSelection"] == "elective" and len(program_payload["stages"]) == 4
    assert client.get("/api/public/content/courses", headers=EDU).json()["items"] == []
    pages = client.get("/api/public/pages", params={"route": "/courses"}, headers=EDU)
    assert pages.status_code == 200 and "typed" not in pages.json()
    assert client.get("/api/public/pages", params={"route": "/courses/gen-101"}, headers=EDU).status_code == 404
    del app
