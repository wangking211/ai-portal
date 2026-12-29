from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from tests.helpers import publish_reviewed
from tests.test_005 import EDU, _admin, _import_education, _publish_entity
from tests.test_005r1 import COURSE
from tests.test_005r2 import _binding, _create_approved, _post

ROOT = Path(__file__).resolve().parents[1]


def _add_conflict(app, *, conflict_id: str, entity_id: str, site_id: str, kind: str) -> None:
    conn = app.state.content.conn
    conn.execute(
        "INSERT INTO content_scope_conflicts (conflict_id, entity_id, site_id, kind, detail, state, created_at) VALUES (?, ?, ?, ?, ?, 'open', '2026-12-29T00:00:00Z')",
        (conflict_id, entity_id, site_id, kind, f"controlled fixture {kind}"),
    )
    conn.commit()


def test_006a_conflict_actions_route_stale_and_no_revival(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", COURSE, "gen-101")
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    conn = app.state.content.conn
    # A rogue binding on another site simulates a historical mixed-scope conflict.
    conn.execute(
        "INSERT INTO content_site_bindings (site_id, entity_id, locale, pinned_revision, published_pointer, approved_override, visible, ordering, slug, edit_version, updated_at, state, media_refs, draft_override) "
        "VALUES ('corporate', ?, 'zh-CN', 1, 1, '{}', 1, 0, 'smuggled', 1, '2026-12-29', 'published', '[]', '{}')",
        (entity_id,),
    )
    conn.commit()
    restarted = create_portal_app(settings)
    client = __import__("fastapi.testclient", fromlist=["TestClient"]).TestClient(restarted)
    listed = client.get("/api/admin/content/conflicts", cookies={SESSION_COOKIE: sid})
    assert listed.status_code == 200
    item = next(entry for entry in listed.json()["items"] if entry["siteId"] == "corporate")
    assert client.get("/api/public/content/courses/smuggled", headers={"Host": "corporate.example.test"}).status_code in {404, 400}

    # acknowledge leaves the conflict isolated, never restores public content
    acked = _post(client, sid, csrf, f"/api/admin/content/conflicts/{item['conflictId']}/resolve", {"resolution": "acknowledge"})
    assert acked.status_code == 200 and acked.json()["state"] == "acknowledged"
    assert client.get("/api/public/content/courses/smuggled", headers={"Host": "corporate.example.test"}).status_code in {404, 400}
    assert _post(client, sid, csrf, "/api/admin/content/conflicts/missing-conflict/resolve", {"resolution": "acknowledge"}).status_code == 404

    # unknown / invalid resolution is rejected
    _add_conflict(restarted, conflict_id="c-invalid", entity_id=entity_id, site_id="corporate", kind="orphan_binding")
    assert _post(client, sid, csrf, "/api/admin/content/conflicts/c-invalid/resolve", {"resolution": "delete"}).status_code == 422

    # unbind removes the site binding and public projection
    unbound = _post(client, sid, csrf, "/api/admin/content/conflicts/c-invalid/resolve", {"resolution": "unbind"})
    assert unbound.status_code == 200 and unbound.json()["state"] == "resolved"
    assert _post(client, sid, csrf, "/api/admin/content/conflicts/c-invalid/resolve", {"resolution": "unbind"}).status_code == 409
    assert restarted.state.content.get_binding("corporate", entity_id, "zh-CN") is None
    assert restarted.state.content.published_bindings("education", "zh-CN", entity_type="course")

    # invalid clone on an orphan_binding is 422; valid clone creates only an authorized draft
    _add_conflict(restarted, conflict_id="c-clone", entity_id=entity_id, site_id="corporate", kind="orphan_binding")
    assert _post(client, sid, csrf, "/api/admin/content/conflicts/c-clone/resolve", {"resolution": "clone_to_site_owner"}).status_code == 422
    conn.execute(
        "INSERT INTO content_site_bindings (site_id, entity_id, locale, pinned_revision, published_pointer, approved_override, visible, ordering, slug, edit_version, updated_at, state, media_refs, draft_override) "
        "VALUES ('corporate', ?, 'zh-CN', 1, 1, '{}', 1, 0, 'mixed', 1, '2026-12-29', 'published', '[]', '{}')",
        (entity_id,),
    )
    conn.commit()
    _add_conflict(restarted, conflict_id="c-mixed", entity_id=entity_id, site_id="corporate", kind="mixed_scope")
    cloned = _post(client, sid, csrf, "/api/admin/content/conflicts/c-mixed/resolve", {"resolution": "clone_to_site_owner"})
    assert cloned.status_code == 200, cloned.text
    clone = conn.execute("SELECT * FROM content_entities WHERE source_owner = 'conflict-clone' AND source_id = ?", (entity_id,)).fetchone()
    site_org = conn.execute("SELECT organization_id FROM sites WHERE site_id = 'corporate'").fetchone()["organization_id"]
    assert clone is not None and clone["state"] == "draft" and clone["organization_id"] == site_org
    assert restarted.state.content.get_binding("corporate", entity_id, "zh-CN") is None
    assert restarted.state.content.get_binding("corporate", clone["entity_id"], "zh-CN") is not None
    assert client.get("/api/public/content/courses/mixed", headers={"Host": "corporate.example.test"}).status_code in {404, 400}

    # archive keeps already withdrawn/archived content out of public reads and blocks publishing
    _add_conflict(restarted, conflict_id="c-archive", entity_id=entity_id, site_id="education", kind="orphan_binding")
    archived = _post(client, sid, csrf, "/api/admin/content/conflicts/c-archive/resolve", {"resolution": "archive_entity"})
    assert archived.status_code == 200
    assert client.get("/api/public/content/courses/gen-101", headers=EDU).status_code == 404
    detail = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()
    assert detail["state"] == "archived" and detail["archived"] is True
    submit = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/submit", {"expectedEditVersion": detail["editVersion"]})
    assert submit.status_code == 409
    publish = _post(
        client, sid, csrf, "/api/admin/sites/education/content/publish",
        {"entityId": entity_id, "expectedVersion": _binding(client, sid, entity_id)["edit_version"], "candidateDigest": "sha256:" + "0" * 64, "locale": "zh-CN"},
    )
    assert publish.status_code in {404, 409}
    assert client.get("/api/public/content/courses/gen-101", headers=EDU).status_code == 404


def test_006a_conflict_route_requires_platform_and_csrf(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", COURSE, "gen-101")
    _add_conflict(app, conflict_id="c-auth", entity_id=entity_id, site_id="education", kind="orphan_binding")
    assert client.post("/api/admin/content/conflicts/c-auth/resolve", cookies={SESSION_COOKIE: sid}, json={"resolution": "acknowledge"}).status_code == 403
    cross_app, cross, *_ = _admin(settings, "tenantadmin")
    assert __import__("fastapi.testclient", fromlist=["TestClient"]).TestClient(cross_app).get("/api/admin/content/conflicts", cookies={SESSION_COOKIE: cross}).status_code == 403
    assert __import__("fastapi.testclient", fromlist=["TestClient"]).TestClient(cross_app).post("/api/admin/content/conflicts/c-auth/resolve", cookies={SESSION_COOKIE: cross}, headers={"X-CSRF-Token": csrf}, json={"resolution": "acknowledge"}).status_code == 403


def test_006a_preview_expiry_stale_media_revocation_and_restart(settings, monkeypatch):
    import ai_portal.content_routes as routes
    from fastapi.testclient import TestClient

    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", COURSE, "gen-101")
    conn = app.state.content.conn
    conn.execute(
        "INSERT INTO media_assets (site_id, asset_id, tenant_id, filename, mime, size, sha256, width, height, alt, source, license, approval_state, created_at, storage_path) "
        "VALUES ('education', 'img-preview', 't', 'a.png', 'image/png', 1, 'x', 1, 1, 'alt', 'synthetic', 'owned-by-site', 'approved', '2026-12-29', 'x')"
    )
    conn.commit()
    binding = _binding(client, sid, entity_id)
    bound = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": entity_id, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": binding["edit_version"], "mediaRefs": ["img-preview"]},
    )
    assert bound.status_code == 200, bound.text
    binding = _binding(client, sid, entity_id)
    created = _post(
        client, sid, csrf, f"/api/admin/sites/education/content/{entity_id}/preview",
        {"locale": "zh-CN", "revision": 1, "bindingVersion": binding["edit_version"]},
    )
    assert created.status_code == 200, created.text
    handle_a = created.json()["handle"]
    read = client.get(f"/api/admin/content-preview/{handle_a}", cookies={SESSION_COOKIE: sid})
    assert read.status_code == 200 and read.headers["cache-control"] == "private, no-store"
    assert handle_a not in read.text

    # media revocation takes effect immediately for existing and new previews and publish gate
    conn.execute("UPDATE media_assets SET approval_state = 'revoked' WHERE asset_id = 'img-preview'")
    conn.commit()
    assert client.get(f"/api/admin/content-preview/{handle_a}", cookies={SESSION_COOKIE: sid}).status_code == 409
    again = _post(
        client, sid, csrf, f"/api/admin/sites/education/content/{entity_id}/preview",
        {"locale": "zh-CN", "revision": 1, "bindingVersion": binding["edit_version"]},
    )
    assert again.status_code == 409
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 409
    conn.execute("UPDATE media_assets SET approval_state = 'approved' WHERE asset_id = 'img-preview'")
    conn.commit()
    assert client.get(f"/api/admin/content-preview/{handle_a}", cookies={SESSION_COOKIE: sid}).status_code == 200

    # A -> B draft update invalidates A (409); new preview B works; old A stays stale
    updated = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": entity_id, "pinnedRevision": 1, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": binding["edit_version"], "override": {"description": "候选B"}},
    )
    assert updated.status_code == 200
    assert client.get(f"/api/admin/content-preview/{handle_a}", cookies={SESSION_COOKIE: sid}).status_code == 409
    binding_b = _binding(client, sid, entity_id)
    created_b = _post(
        client, sid, csrf, f"/api/admin/sites/education/content/{entity_id}/preview",
        {"locale": "zh-CN", "revision": 1, "bindingVersion": binding_b["edit_version"]},
    )
    assert created_b.status_code == 200
    handle_b = created_b.json()["handle"]
    body_b = client.get(f"/api/admin/content-preview/{handle_b}", cookies={SESSION_COOKIE: sid})
    assert body_b.status_code == 200 and "候选B" in body_b.text
    assert handle_a != handle_b

    # scope denial: another tenant cannot read B
    other_app, other, *_ = _admin(settings, "tenantadmin")
    assert TestClient(other_app).get(f"/api/admin/content-preview/{handle_b}", cookies={SESSION_COOKIE: other}).status_code == 404

    # controlled clock expiry, no sleep
    real_time = routes.time.time
    monkeypatch.setattr(routes.time, "time", lambda: real_time() + routes.PREVIEW_TTL_SECONDS + 5)
    assert client.get(f"/api/admin/content-preview/{handle_b}", cookies={SESSION_COOKIE: sid}).status_code == 404

    # handle has no query/URL persistence in server response and tampering fails
    assert "?" not in handle_a and "http" not in handle_a
    assert client.get(f"/api/admin/content-preview/{handle_a[:-1]}x", cookies={SESSION_COOKIE: sid}).status_code == 404


def test_006a_migration_011_012_rehearsal_and_restore(tmp_path):
    workdir = tmp_path / "drill"
    out = tmp_path / "drill.json"
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/migration_drill_012.py"), "--workdir", str(workdir), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["upgrade"]["idempotent"] is True
    assert report["upgrade"]["dataUnchanged"] is True
    assert report["upgrade"]["indexesCreated"] is True
    assert report["restore"]["matchesPreMigration"] is True
    assert report["restore"]["schemaIs011"] is True
    assert report["pre"]["integrity"]["integrityCheck"] == "ok"
    assert report["upgrade"]["integrity"]["integrityCheck"] == "ok"
    assert report["restore"]["integrity"]["integrityCheck"] == "ok"
