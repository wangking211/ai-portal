from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from ai_portal.db import apply_migrations, connect
from ai_portal.portal_store import PortalStore
from ai_portal.showcase_source import PublishableProjection
from ai_portal.showcase_store import ShowcaseStore
from tests.helpers import bind_session, csrf_token, publish_reviewed
from tests.test_005r1 import COURSE
from tests.test_005r2 import _create_approved


def _fail_audit_trigger(conn: sqlite3.Connection, action: str) -> None:
    conn.execute(
        "CREATE TRIGGER fail_audit_boundary BEFORE INSERT ON audit_events "
        f"WHEN NEW.action = '{action}' BEGIN SELECT RAISE(ABORT, 'audit boundary failure'); END"
    )
    conn.commit()


def test_portal_store_site_lifecycle_audit_is_atomic(tmp_path):
    path = tmp_path / "portal-audit.sqlite"
    with closing(connect(path)) as conn:
        apply_migrations(conn, kind="portal")
        store = PortalStore(conn)
        _fail_audit_trigger(conn, "site_create")
        audit = {"actor": "user-admin", "tenant_id": "tenant-a", "resource": "site-audit", "action": "site_create"}
        with pytest.raises(sqlite3.IntegrityError, match="audit boundary failure"):
            store.create_site(
                site_id="site-audit", tenant_id="tenant-a", locale="zh-CN", theme="brand", host="audit.example.test",
                brand="Audit", organization_id="org-a", activate=True, audit=audit,
            )
        assert conn.execute("SELECT COUNT(*) FROM sites WHERE site_id='site-audit'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM site_revisions WHERE site_id='site-audit'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM published_pointers WHERE site_id='site-audit'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM page_revisions WHERE site_id='site-audit'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE resource='site-audit'").fetchone()[0] == 0

        conn.execute("DROP TRIGGER fail_audit_boundary")
        conn.commit()
        store.create_site(
            site_id="site-audit", tenant_id="tenant-a", locale="zh-CN", theme="brand", host="audit.example.test",
            brand="Audit", organization_id="org-a", activate=True, audit=audit,
        )
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE resource='site-audit' AND action='site_create'").fetchone()[0] == 1

        conn.execute(
            """INSERT INTO site_domains (host, site_id, verified_at, is_primary, surface, owner, verification_state, tls_state, redirect_policy)
               VALUES ('draft-audit.example.test', 'site-audit', NULL, 0, 'public', 'org-a', 'proposed', 'pending', 'none')"""
        )
        conn.commit()
        conn.execute("CREATE TRIGGER fail_domain_audit BEFORE INSERT ON audit_events WHEN NEW.action='domain_request' BEGIN SELECT RAISE(ABORT, 'domain audit failure'); END")
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match="domain audit failure"):
            store.request_domain(
                "site-audit", "draft-audit.example.test", owner="org-a",
                audit={"actor": "user-admin", "tenant_id": "tenant-a", "resource": "site-audit", "action": "domain_request"},
            )
        assert conn.execute(
            "SELECT verification_state FROM site_domains WHERE host='draft-audit.example.test'"
        ).fetchone()[0] == "proposed"
        conn.execute("DROP TRIGGER fail_domain_audit")
        conn.commit()

        version, edit_version = store.save_draft(
            "site-audit", "zh-CN", "/draft-page",
            {"title": "Draft", "description": "Draft page"},
            [{"type": "hero", "title": "Draft", "body": "Body", "actions": []}],
            expected_edit_version=1, base_published_revision=1,
            audit={"actor": "user-editor", "tenant_id": "tenant-a", "resource": "site-audit", "action": "draft"},
        )
        assert version == 2 and edit_version == 1
        store.submit_for_review(
            "site-audit", "zh-CN", version, expected_edit_version=edit_version, base_published_revision=1,
            audit={"actor": "user-editor", "tenant_id": "tenant-a", "resource": "site-audit", "action": "submit"},
        )
        _fail_audit_trigger(conn, "publish")
        with pytest.raises(sqlite3.IntegrityError, match="audit boundary failure"):
            store.publish(
                "site-audit", "zh-CN", version, expected_pointer=1, reviewer="user-reviewer",
                audit={"actor": "user-reviewer", "tenant_id": "tenant-a", "resource": "site-audit", "action": "publish"},
            )
        assert conn.execute("SELECT state FROM site_revisions WHERE site_id='site-audit' AND locale='zh-CN' AND version=?", (version,)).fetchone()[0] == "in_review"
        assert conn.execute("SELECT version FROM published_pointers WHERE site_id='site-audit' AND locale='zh-CN'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='publish'").fetchone()[0] == 0
        conn.execute("DROP TRIGGER fail_audit_boundary")
        conn.commit()
        store.publish(
            "site-audit", "zh-CN", version, expected_pointer=1, reviewer="user-reviewer",
            audit={"actor": "user-reviewer", "tenant_id": "tenant-a", "resource": "site-audit", "action": "publish"},
        )
        assert conn.execute("SELECT state FROM site_revisions WHERE site_id='site-audit' AND locale='zh-CN' AND version=?", (version,)).fetchone()[0] == "published"
        assert conn.execute("SELECT version FROM published_pointers WHERE site_id='site-audit' AND locale='zh-CN'").fetchone()[0] == version
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='publish'").fetchone()[0] == 1

        _fail_audit_trigger(conn, "rollback")
        with pytest.raises(sqlite3.IntegrityError, match="audit boundary failure"):
            store.rollback(
                "site-audit", "zh-CN", 1, expected_pointer=version,
                audit={"actor": "user-reviewer", "tenant_id": "tenant-a", "resource": "site-audit", "action": "rollback"},
            )
        assert conn.execute("SELECT version FROM published_pointers WHERE site_id='site-audit' AND locale='zh-CN'").fetchone()[0] == version
        conn.execute("DROP TRIGGER fail_audit_boundary")
        conn.commit()
        store.rollback(
            "site-audit", "zh-CN", 1, expected_pointer=version,
            audit={"actor": "user-reviewer", "tenant_id": "tenant-a", "resource": "site-audit", "action": "rollback"},
        )
        assert conn.execute("SELECT version FROM published_pointers WHERE site_id='site-audit' AND locale='zh-CN'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='rollback'").fetchone()[0] == 1


def test_showcase_create_draft_audit_is_atomic(tmp_path):
    path = tmp_path / "showcase-audit.sqlite"
    with closing(connect(path)) as conn:
        apply_migrations(conn, kind="portal")
        projection = PublishableProjection(
            owner_product="ai-course", work_id="work-audit", revision_id="rev-audit",
            digest="sha256:" + "a" * 64, grant_ref="grant-audit", grant_purpose="public_showcase",
            grant_state="granted", grant_version=1, tenant_ref="tenant-a", title="合成审计作品",
            summary="合成摘要", category="software", creators=[], contributor_subject_ids=("sub-1",),
            review_kind="teacher_review", institution_display_name="合成机构", preview_media_id=None,
            preview_alt="预览", public_profile_slug=None, adult=True, minor=False, age_verified=True,
            team_consents_complete=True,
        )
        _fail_audit_trigger(conn, "showcase_draft")
        with pytest.raises(sqlite3.IntegrityError, match="audit boundary failure"):
            ShowcaseStore(conn).create_draft(
                site_id="site-audit", tenant_id="tenant-a", organization_id="org-a", slug="audit-work",
                projection=projection, author_subject_id="sub-1", created_by="sub-1",
                audit={"actor": "sub-1", "tenant_id": "tenant-a", "resource": None, "action": "showcase_draft"},
            )
        assert conn.execute("SELECT COUNT(*) FROM showcase_listings WHERE site_id='site-audit'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='showcase_draft'").fetchone()[0] == 0
        conn.execute("DROP TRIGGER fail_audit_boundary")
        conn.commit()
        created = ShowcaseStore(conn).create_draft(
            site_id="site-audit", tenant_id="tenant-a", organization_id="org-a", slug="audit-work",
            projection=projection, author_subject_id="sub-1", created_by="sub-1",
            audit={"actor": "sub-1", "tenant_id": "tenant-a", "resource": None, "action": "showcase_draft"},
        )
        audit = conn.execute("SELECT resource, action FROM audit_events WHERE action='showcase_draft'").fetchone()
        assert tuple(audit) == (created["listing_id"], "showcase_draft")


def test_content_route_publish_audit_failure_rolls_back_binding_and_release(settings):
    app, sid, *_ = bind_session(settings, "platformadmin")
    client = TestClient(app, raise_server_exceptions=False)
    token = csrf_token(app, sid)
    entity_id = _create_approved(client, sid, token, "education", "course", COURSE, "audit-course")
    with closing(connect(settings.portal_db)) as conn:
        before_releases = conn.execute("SELECT COUNT(*) FROM content_site_releases WHERE entity_id = ?", (entity_id,)).fetchone()[0]
        _fail_audit_trigger(conn, "content_publish")
    failed = publish_reviewed(client, sid, token, "education", entity_id)
    assert failed.status_code >= 500
    with closing(connect(settings.portal_db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM content_site_releases WHERE entity_id = ?", (entity_id,)).fetchone()[0] == before_releases
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='content_publish'").fetchone()[0] == 0
        conn.execute("DROP TRIGGER fail_audit_boundary")
        conn.commit()
    retried = publish_reviewed(client, sid, token, "education", entity_id)
    assert retried.status_code == 200, retried.text
    with closing(connect(settings.portal_db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM content_site_releases WHERE entity_id = ?", (entity_id,)).fetchone()[0] == before_releases + 1
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='content_publish'").fetchone()[0] == 1
