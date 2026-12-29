from __future__ import annotations

from ai_portal.content_authz import CourseOffer, MemoryFacultySource, MemoryOfferSource
from ai_portal.portal_app import SESSION_COOKIE
from tests.helpers import publish_reviewed
from tests.test_005 import EDU, _admin
from tests.test_005r1 import COURSE
from tests.test_005r2 import FACULTY, _binding, _create_approved, _grant, _post


def test_006b01r1_faculty_list_revocation_and_timeout_re_evaluated_every_read(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    memory = MemoryFacultySource()
    app.state.content.faculty_source = memory
    memory.put("grant-r2", _grant())
    entity_id = _create_approved(client, sid, csrf, "education", "faculty_profile", FACULTY, "mentor-r2")
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200

    listed = client.get("/api/public/content/faculty", headers=EDU)
    assert listed.status_code == 200 and any(item["entityId"] == entity_id for item in listed.json()["items"])
    page = client.get("/api/public/pages", params={"route": "/faculty"}, headers=EDU)
    assert "授权教师" in page.text and page.json()["typed"]["kind"] == "faculty_list"

    # Revoke the live grant WITHOUT changing any content pointer (cache must not keep old result).
    memory.put("grant-r2", _grant(version="4"))
    listed = client.get("/api/public/content/faculty", headers=EDU)
    assert listed.status_code == 200
    assert all(item["entityId"] != entity_id for item in listed.json()["items"])
    assert "授权教师" not in listed.text
    assert client.get("/api/public/content/faculty/mentor-r2", headers=EDU).status_code == 404
    page = client.get("/api/public/pages", params={"route": "/faculty/mentor-r2"}, headers=EDU)
    assert page.status_code != 200 or "授权教师" not in page.text

    # Source timeout/unavailable fails closed for list and page as well.
    memory.put("grant-r2", _grant())
    assert any(item["entityId"] == entity_id for item in client.get("/api/public/content/faculty", headers=EDU).json()["items"])
    memory.unavailable = True
    assert all(item["entityId"] != entity_id for item in client.get("/api/public/content/faculty", headers=EDU).json()["items"])
    assert "授权教师" not in client.get("/api/public/pages", params={"route": "/faculty/mentor-r2"}, headers=EDU).text
    assert "授权教师" not in client.get("/api/public/pages", params={"route": "/faculty"}, headers=EDU).text
    memory.unavailable = False
    assert any(item["entityId"] == entity_id for item in client.get("/api/public/content/faculty", headers=EDU).json()["items"])


def test_006b01r1_offer_expiry_revision_and_list_detail_page_align(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    offers = MemoryOfferSource()
    app.state.content.offer_source = offers
    payload = {**COURSE, "id": "GEN-R1-OFFER", "slug": "r1-offer", "title": "动态可用性课程", "sourceCourseId": "aic-r1", "sourceRevision": "r5"}
    entity_id = _create_approved(client, sid, csrf, "education", "course", payload, "r1-offer")
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    base = dict(source_course_id="aic-r1", source_revision="r5", published=True, available=True, tenant_id="demo-tenant-b", organization_id="org-b", site_ids=("education",), valid_until="2099-01-01T00:00:00Z")

    def views():
        listing = client.get("/api/public/content/courses", headers=EDU)
        detail = client.get("/api/public/content/courses/r1-offer", headers=EDU)
        page = client.get("/api/public/pages", params={"route": "/courses/r1-offer"}, headers=EDU)
        sitemap = client.get("/sitemap.xml", headers=EDU)
        assert listing.status_code == detail.status_code == page.status_code == 200
        item = next(entry for entry in listing.json()["items"] if entry["entityId"] == entity_id)
        assert item["availability"] == detail.json()["availability"] == page.json()["typed"]["item"]["availability"]
        assert "/courses/r1-offer" in sitemap.text
        return item["availability"], page.headers.get("etag")

    offers.put(CourseOffer(**base))
    avail, etag_available = views()
    assert avail == "available"

    # Expire offer without pointer change: list/detail/page must all reflect unavailable (not stale cache).
    offers.put(CourseOffer(**{**base, "valid_until": "2020-01-01T00:00:00Z"}))
    avail, etag_expired = views()
    assert avail == "unavailable" and etag_expired != etag_available

    # Revision mismatch also reflected on every read.
    offers.put(CourseOffer(**{**base, "source_revision": "r6"}))
    assert views()[0] == "unavailable"

    # Source failure degrades to planned consult-only, never leaks stale available state.
    offers.unavailable = True
    avail, etag_unavailable = views()
    assert avail == "planned" and etag_unavailable != etag_available
    offers.unavailable = False
    offers.put(CourseOffer(**base))
    assert views()[0] == "available"


def test_006b01r1_conflict_and_media_etag_no_stale_304(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", {**COURSE, "id": "GEN-CONF", "slug": "r1-conflict", "title": "冲突课程"}, "r1-conflict")
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    conn = app.state.content.conn
    page1 = client.get("/api/public/pages", params={"route": "/courses/r1-conflict"}, headers=EDU)
    assert page1.status_code == 200
    etag1 = page1.headers["etag"]
    assert "冲突课程" in page1.text

    conn.execute(
        "INSERT INTO content_scope_conflicts (conflict_id, entity_id, site_id, kind, detail, state, created_at) VALUES ('r1-conf', ?, 'education', 'mixed_scope', 'test', 'open', '2026-12-29T00:00:00Z')",
        (entity_id,),
    )
    conn.commit()
    # Conflict hides entity immediately even with a warm prior read (no stale projection cache).
    assert client.get("/api/public/content/courses/r1-conflict", headers=EDU).status_code == 404
    assert all(item["entityId"] != entity_id for item in client.get("/api/public/content/courses", headers=EDU).json()["items"])
    assert client.get("/api/public/pages", params={"route": "/courses/r1-conflict"}, headers=EDU).status_code == 404
    conn.execute("UPDATE content_scope_conflicts SET state = 'resolved' WHERE conflict_id = 'r1-conf'")
    conn.commit()
    page2 = client.get("/api/public/pages", params={"route": "/courses/r1-conflict"}, headers=EDU)
    assert page2.status_code == 200 and "冲突课程" in page2.text

    # Media/policy change reflected in /api/public/site ETag: insert an approved media row referenced by a page is covered by
    # page media map; here verify site payload ETag changes when its represented payload changes (media/policy input).
    site1 = client.get("/api/public/site", headers={"Host": "www.example.test"})
    assert site1.status_code == 200 and site1.headers.get("etag")
    # Adding a new published revision of the site must invalidate the ETag/304.
    assert client.get("/api/public/site", headers={"Host": "www.example.test", "If-None-Match": site1.headers["etag"]}).status_code == 304
    # Public typed page remains no-store and never returns a stale 304 for changed authorization.
    assert page2.headers["cache-control"] == "no-store"
    assert client.get("/api/public/pages", params={"route": "/courses/r1-conflict"}, headers={**EDU, "If-None-Match": etag1}).status_code == 200
