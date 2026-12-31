"""Product-level B02B2B1 regressions: cross-site exact revocation, atomic inbox and replay fence."""
from __future__ import annotations

import dataclasses
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.db import apply_migrations, connect
from ai_portal.showcase_revocation import (
    Revocation,
    RevocationError,
    VerifiedSource,
    apply_verified_event,
    parse_verified_event,
)
from ai_portal.showcase_source import PublishableProjection
from ai_portal.showcase_store import ShowcaseConflict, ShowcaseStore
from ai_portal.unified_activation import (
    R3_ISOLATION_MARKER,
    read_public_snapshot,
    rollback_activation,
    showcase_listing_allowlist,
    verify_showcase_refs,
)
from tests.test_006b01r2a_shadow import LOCALE, ORG, SITE, TENANT
from tests.test_006b01r3a_b02b1 import PUBLIC_HOST, _public_app, _setup_preview_fixture

MIGRATIONS = Path(__file__).resolve().parents[1] / "src/ai_portal/migrations"
EVENT_TYPE = "showcase.grant.revoked.v1"


def _event(**overrides):
    payload = {
        "event_type": EVENT_TYPE,
        "event_id": "event-one",
        "source_product": "ai-course",
        "tenant_id": "tenant-a",
        "work_id": "work-a",
        "revision_id": "rev1",
        "grant_ref": "grant-a",
        "revoked_grant_version": 4,
    }
    payload.update(overrides)
    return payload


def _seed_listing(
    conn: sqlite3.Connection,
    listing_id: str,
    site_id: str,
    *,
    tenant: str = "tenant-a",
    org: str = "org-a",
    work: str = "work-a",
    revision: str = "rev1",
    grant: str = "grant-a",
    version: int = 4,
    state: str = "published",
    edit_version: int = 1,
) -> None:
    conn.execute(
        """INSERT INTO showcase_listings (
             listing_id, site_id, tenant_id, organization_id, slug, state, title, summary, category,
             owner_product, work_id, revision_id, digest, grant_ref, grant_version, author_subject_id,
             public_profile_slug, institution_display_name, review_kind, preview_media_id, preview_alt,
             creators_json, featured, sort_order, edit_version, review_note, created_by, created_at,
             updated_at, published_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'software', 'ai-course', ?, ?, ?, ?, ?, 'secret-author', NULL,
             '合成机构', 'teacher_review', NULL, NULL, '[]', 0, 0, ?, NULL, 'seed', '2026-01-01T00:00:00Z',
             '2026-01-02T00:00:00Z', ?)""",
        (
            listing_id, site_id, tenant, org, listing_id, state, f"合成作品 {listing_id}", f"合成摘要 {listing_id}",
            work, revision, "sha256:" + "a" * 64, grant, version, edit_version,
            "2026-01-03T00:00:00Z" if state == "published" else None,
        ),
    )


def _insert_root(conn: sqlite3.Connection, site_id: str, mode: str) -> None:
    conn.execute(
        """INSERT INTO site_activation_roots
           (scope_key, site_id, tenant_id, organization_id, locale, writer_mode, generation, activation_id, manifest_digest, updated_at)
           VALUES (?, ?, 'tenant-a', 'org-a', ?, ?, 1, NULL, NULL, '2026-01-01T00:00:00Z')""",
        (f"t:o|{site_id}|{LOCALE}", site_id, LOCALE, mode),
    )


def _seed_fixture(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    apply_migrations(conn, kind="portal")
    _seed_listing(conn, "a", "site-a", state="published")
    _seed_listing(conn, "b", "site-b", state="draft")
    _seed_listing(conn, "c", "site-c", tenant="tenant-b", org="org-b", state="published")
    _seed_listing(conn, "d", "site-d", version=5, state="published")
    _seed_listing(conn, "e", "site-e", grant="grant-b", state="published")
    _seed_listing(conn, "f", "site-f", work="work-b", state="published")
    _seed_listing(conn, "g", "site-g", revision="rev2", state="published")
    _insert_root(conn, "site-a", "ISOLATED_UNIFIED")
    _insert_root(conn, "site-b", "UNKNOWN")
    conn.commit()
    return conn


def _apply_until_022(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (filename TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
    )
    conn.commit()
    for migration in sorted(MIGRATIONS.glob("*_portal.sql")):
        if migration.name > "022_portal.sql":
            continue
        conn.executescript(migration.read_text(encoding="utf-8"))
        conn.execute("INSERT OR IGNORE INTO schema_migrations (filename) VALUES (?)", (migration.name,))
        conn.commit()
    return conn


def _storage_projection(work_id: str = "later", *, revision_id: str = "rev1", grant_ref: str = "grant-a", grant_version: int = 4):
    return PublishableProjection(
        owner_product="ai-course",
        work_id=work_id,
        revision_id=revision_id,
        digest="sha256:" + "a" * 64,
        grant_ref=grant_ref,
        grant_purpose="public_showcase",
        grant_state="granted",
        grant_version=grant_version,
        tenant_ref="tenant-a",
        title="合成撤回作品",
        summary="合成摘要",
        category="software",
        creators=[],
        contributor_subject_ids=("sub-1",),
        review_kind="teacher_review",
        institution_display_name="合成机构",
        preview_media_id=None,
        preview_alt="预览",
        public_profile_slug=None,
        adult=True,
        minor=False,
        age_verified=True,
        team_consents_complete=True,
    )


def test_b02b2b1_b02_migration_023_fresh_upgrade_idempotent(tmp_path):
    with closing(connect(tmp_path / "fresh.sqlite")) as conn:
        apply_migrations(conn, kind="portal")
        apply_migrations(conn, kind="portal")
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 24
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE filename = '023_portal.sql'").fetchone()
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0] == 40
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='showcase_revocation_receipts'").fetchone()
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name LIKE 'r3a_%'").fetchone()[0] == 14
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name IN ('r3a_showcase_revoked_grant_insert','r3a_showcase_revoked_grant_update')").fetchone()[0] == 2

    upgrade = tmp_path / "upgrade.sqlite"
    with closing(_apply_until_022(upgrade)) as conn:
        assert "023_portal.sql" not in {row[0] for row in conn.execute("SELECT filename FROM schema_migrations")}
        _seed_listing(conn, "legacy-1", "site-legacy", state="published", edit_version=3)
        conn.commit()
        before = [tuple(row) for row in conn.execute("SELECT * FROM showcase_listings ORDER BY listing_id")]
        apply_migrations(conn, kind="portal")
        assert "023_portal.sql" in {row[0] for row in conn.execute("SELECT filename FROM schema_migrations")}
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 24
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name LIKE 'r3a_%'").fetchone()[0] == 14
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0] == 40
        assert [tuple(row) for row in conn.execute("SELECT * FROM showcase_listings ORDER BY listing_id")] == before
        receipts = conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0]
        assert receipts == 0
        applied_once = [tuple(row) for row in conn.execute("SELECT filename, applied_at FROM schema_migrations ORDER BY filename")]
        apply_migrations(conn, kind="portal")
        assert [tuple(row) for row in conn.execute("SELECT filename, applied_at FROM schema_migrations ORDER BY filename")] == applied_once
        assert [tuple(row) for row in conn.execute("SELECT * FROM showcase_listings ORDER BY listing_id")] == before
    assert (MIGRATIONS / "023_portal.sql").exists()


def test_b02b2b1_b03_b04_b10_precise_cross_site_replay_conflict_and_audit(tmp_path):
    conn = _seed_fixture(tmp_path / "revocation.sqlite")
    try:
        auth = VerifiedSource("ai-course", "tenant-a")
        applied = apply_verified_event(conn, _event(), auth)
        assert applied == {"status": "applied", "withdrawn_count": 2}
        states = dict(conn.execute("SELECT listing_id, state FROM showcase_listings"))
        assert states == {
            "a": "withdrawn", "b": "withdrawn", "c": "published", "d": "published",
            "e": "published", "f": "published", "g": "published",
        }
        row_a = conn.execute("SELECT state, published_at, edit_version, review_note FROM showcase_listings WHERE listing_id='a'").fetchone()
        assert tuple(row_a) == ("withdrawn", None, 2, None)
        row_b = conn.execute("SELECT state, published_at, edit_version FROM showcase_listings WHERE listing_id='b'").fetchone()
        assert tuple(row_b) == ("withdrawn", None, 2)
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 1
        receipt = conn.execute("SELECT source_product, tenant_id, event_id, work_id, revision_id, grant_ref, grant_version FROM showcase_revocation_receipts").fetchone()
        assert tuple(receipt) == ("ai-course", "tenant-a", "event-one", "work-a", "rev1", "grant-a", 4)
        audits = conn.execute("SELECT actor, tenant_id, resource, action, detail FROM audit_events ORDER BY resource").fetchall()
        assert len(audits) == 2
        assert [tuple(row) for row in audits] == [
            (None, "tenant-a", "a", "showcase.source_grant_revoked", None),
            (None, "tenant-a", "b", "showcase.source_grant_revoked", None),
        ]
        audit_blob = " ".join(str(tuple(row)) for row in conn.execute("SELECT * FROM audit_events"))
        for forbidden in ("grant-a", "work-a", "rev1", "event-one", "合成作品", "合成摘要", "secret-author", "sub-1"):
            assert forbidden not in audit_blob

        replay = apply_verified_event(conn, _event(), auth)
        assert replay == {"status": "duplicate", "withdrawn_count": 0}
        assert conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 2
        assert conn.execute("SELECT edit_version FROM showcase_listings WHERE listing_id='a'").fetchone()[0] == 2
        with pytest.raises(RevocationError, match="event_id_scope_conflict"):
            apply_verified_event(conn, _event(work_id="work-b"), auth)
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 2

        different_event = apply_verified_event(conn, _event(event_id="event-two"), auth)
        assert different_event == {"status": "applied", "withdrawn_count": 0}
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 2
        for listing_id in ("a", "b", "c", "d", "e", "f", "g"):
            assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id=?", (listing_id,)).fetchone()[0] == states[listing_id]

        other_tenant = apply_verified_event(conn, _event(tenant_id="tenant-b"), VerifiedSource("ai-course", "tenant-b"))
        assert other_tenant == {"status": "applied", "withdrawn_count": 1}
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id='c'").fetchone()[0] == "withdrawn"
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 3
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id='a'").fetchone()[0] == "withdrawn"
    finally:
        conn.close()


def test_b02b2b1_b05_b08_contract_prearrival_event_store_error_and_direct_fence(tmp_path):
    path = tmp_path / "prearrival.sqlite"
    with closing(connect(path)) as conn:
        apply_migrations(conn, kind="portal")
        auth = VerifiedSource("ai-course", "tenant-a")
        assert apply_verified_event(conn, _event(work_id="later", grant_ref="grant-a", revoked_grant_version=4), auth) == {
            "status": "applied", "withdrawn_count": 0,
        }
        listings = ShowcaseStore(conn)
        with pytest.raises(ShowcaseConflict, match="source grant revoked"):
            listings.create_draft(
                site_id="site-new", tenant_id="tenant-a", organization_id="org-a", slug="later",
                projection=_storage_projection("later", grant_version=4),
                author_subject_id="sub-1", created_by="sub-1",
            )
        assert conn.execute("SELECT COUNT(*) FROM showcase_listings").fetchone()[0] == 0

        # Another exact grant version is independent at the storage fence (re-grant workflow remains B02B2B2).
        created = listings.create_draft(
            site_id="site-new", tenant_id="tenant-a", organization_id="org-a", slug="later-v5",
            projection=_storage_projection("later", grant_version=5),
            author_subject_id="sub-1", created_by="sub-1",
        )
        assert created["grant_version"] == 5

        with pytest.raises(sqlite3.IntegrityError, match="showcase_source_grant_revoked"):
            _seed_listing(conn, "direct-new", "site-direct", work="later", state="draft")
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="showcase_source_grant_revoked"):
            conn.execute(
                """INSERT OR REPLACE INTO showcase_listings (
                     listing_id, site_id, tenant_id, organization_id, slug, state, title, summary, category,
                     owner_product, work_id, revision_id, digest, grant_ref, grant_version, author_subject_id,
                     public_profile_slug, institution_display_name, review_kind, preview_media_id, preview_alt,
                     creators_json, featured, sort_order, edit_version, review_note, created_by, created_at,
                     updated_at, published_at
                   ) VALUES ('direct-replace', 'site-direct-2', 'tenant-a', 'org-a', 'direct-replace', 'draft', 't', 's',
                     'software', 'ai-course', 'later', 'rev1', ?, 'grant-a', 4, 'sub', NULL, 'i', 'teacher_review',
                     NULL, NULL, '[]', 0, 0, 1, NULL, 'seed', '2026-01-01', '2026-01-01', NULL)""",
                ("sha256:" + "a" * 64,),
            )
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="showcase_source_grant_revoked"):
            conn.execute("UPDATE showcase_listings SET grant_version = 4 WHERE listing_id = ?", (created["listing_id"],))
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="showcase_source_grant_revoked"):
            conn.execute("UPDATE OR REPLACE showcase_listings SET grant_version = 4 WHERE listing_id = ?", (created["listing_id"],))
        conn.rollback()
        assert conn.execute("SELECT grant_version FROM showcase_listings WHERE listing_id = ?", (created["listing_id"],)).fetchone()[0] == 5

        audit_count = conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
        receipt_count = conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0]
        bad_events = [
            {},
            _event(extra="x"),
            _event(event_type="showcase.grant.granted"),
            _event(tenant_id="tenant-b"),
            _event(source_product="career-platform"),
            _event(event_id=""),
            _event(work_id=" work-a"),
            _event(revision_id="rev1\x00"),
            _event(grant_ref=None),
            _event(revoked_grant_version=True),
            _event(revoked_grant_version=False),
            _event(revoked_grant_version="4"),
            _event(revoked_grant_version=4.0),
            _event(revoked_grant_version=0),
            _event(revoked_grant_version=-1),
            _event(revoked_grant_version=2**63),
            {k: v for k, v in _event().items() if k != "grant_ref"},
        ]
        for payload in bad_events:
            with pytest.raises(RevocationError):
                apply_verified_event(conn, payload, auth)
        with pytest.raises(RevocationError):
            apply_verified_event(conn, _event(), VerifiedSource("career-platform", "tenant-a"))
        with pytest.raises(RevocationError):
            apply_verified_event(conn, _event(), VerifiedSource("ai-course", "tenant-b"))
        assert conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == audit_count
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == receipt_count
        parsed = parse_verified_event(_event(), auth)
        assert isinstance(parsed, Revocation) and parsed.scope == ("ai-course", "tenant-a", "work-a", "rev1", "grant-a", 4)


def test_b02b2b1_b06_b07_audit_atomicity_writer_lock_store_mapping_and_create_race(tmp_path):
    conn = _seed_fixture(tmp_path / "atomic.sqlite")
    try:
        conn.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON audit_events WHEN NEW.resource='b' BEGIN SELECT RAISE(ABORT, 'audit failure'); END")
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match="audit failure"):
            apply_verified_event(conn, _event(), VerifiedSource("ai-course", "tenant-a"))
        states = dict(conn.execute("SELECT listing_id, state FROM showcase_listings"))
        assert states["a"] == "published" and states["b"] == "draft"
        assert conn.execute("SELECT edit_version FROM showcase_listings WHERE listing_id='a'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0
        conn.execute("DROP TRIGGER fail_audit")
        conn.commit()
        assert apply_verified_event(conn, _event(), VerifiedSource("ai-course", "tenant-a"))["withdrawn_count"] == 2
        assert conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 2

        conn.execute("BEGIN")
        with pytest.raises(RevocationError, match="dedicated_transaction_required"):
            apply_verified_event(conn, _event(event_id="event-after"), VerifiedSource("ai-course", "tenant-a"))
        assert conn.in_transaction
        conn.rollback()
    finally:
        conn.close()

    lock_path = tmp_path / "lock.sqlite"
    owner = _seed_fixture(lock_path)
    contender = sqlite3.connect(lock_path, timeout=0.05)
    contender.row_factory = sqlite3.Row
    try:
        owner.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError):
            apply_verified_event(contender, _event(), VerifiedSource("ai-course", "tenant-a"))
        owner.rollback()
        assert apply_verified_event(contender, _event(), VerifiedSource("ai-course", "tenant-a"))["withdrawn_count"] == 2
    finally:
        contender.close()
        owner.close()

    store_path = tmp_path / "store.sqlite"
    with closing(connect(store_path)) as conn:
        apply_migrations(conn, kind="portal")
        _seed_listing(conn, "draft-1", "site-draft", state="draft")
        conn.execute(
            """INSERT INTO showcase_revocation_receipts
               (source_product, tenant_id, event_id, work_id, revision_id, grant_ref, grant_version, received_at)
               VALUES ('ai-course', 'tenant-a', 'manual-receipt', 'work-a', 'rev1', 'grant-a', 4, '2026-01-01T00:00:00Z')"""
        )
        conn.commit()
        with pytest.raises(ShowcaseConflict, match="source grant revoked"):
            ShowcaseStore(conn).transition("draft-1", expected_version=1, from_states={"draft"}, to_state="in_review")
        assert conn.execute("SELECT state, edit_version FROM showcase_listings WHERE listing_id='draft-1'").fetchone()[:] == ("draft", 1)

    race_path = tmp_path / "race.sqlite"
    race_seed = _seed_fixture(race_path)
    race_seed.close()
    barrier = threading.Barrier(2)
    outcomes = {}

    def revoke_worker():
        c = connect(race_path)
        try:
            barrier.wait(timeout=10)
            outcomes["revoke"] = apply_verified_event(c, _event(event_id="race-event"), VerifiedSource("ai-course", "tenant-a"))
        except BaseException as exc:  # pragma: no cover - surfaced in assertion
            outcomes["revoke_error"] = exc
        finally:
            c.close()

    def create_worker():
        c = connect(race_path)
        try:
            barrier.wait(timeout=10)
            try:
                outcomes["create"] = dict(
                    ShowcaseStore(c).create_draft(
                        site_id="race-site", tenant_id="tenant-a", organization_id="org-a", slug="race-listing",
                        projection=_storage_projection("work-a", grant_version=4),
                        author_subject_id="sub-1", created_by="sub-1",
                    )
                )
            except ShowcaseConflict as exc:
                outcomes["create_conflict"] = str(exc)
        except BaseException as exc:  # pragma: no cover - surfaced in assertion
            outcomes["create_error"] = exc
        finally:
            c.close()

    threads = [threading.Thread(target=revoke_worker), threading.Thread(target=create_worker)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert "revoke_error" not in outcomes and "create_error" not in outcomes, outcomes
    assert outcomes["revoke"]["status"] == "applied"
    assert ("create" in outcomes) ^ ("create_conflict" in outcomes), outcomes
    if "create_conflict" in outcomes:
        assert outcomes["create_conflict"] == "source grant revoked"
    with closing(connect(race_path)) as conn:
        remaining = conn.execute(
            "SELECT COUNT(*) FROM showcase_listings WHERE owner_product='ai-course' AND tenant_id='tenant-a' AND work_id='work-a' AND revision_id='rev1' AND grant_ref='grant-a' AND grant_version=4 AND state<>'withdrawn'"
        ).fetchone()[0]
        assert remaining == 0
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id='a'").fetchone()[0] == "withdrawn"
        if "create" in outcomes:
            assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id=?", (outcomes["create"]["listing_id"],)).fetchone()[0] == "withdrawn"


def test_b02b2b1_b05_http_create_after_receipt_returns_409_without_leak(settings):
    from ai_portal.portal_app import SESSION_COOKIE
    from ai_portal.showcase_source import MemoryShowcaseSource
    from tests.helpers import bind_session, csrf_token
    from tests.test_006b01r3a_b02b1 import _proj

    memory = MemoryShowcaseSource()
    memory.put(_proj("work-a1", tenant_ref="demo-tenant-a", contributor="user-alice", label="a1", title="合成作品一"))
    showcase_settings = dataclasses.replace(settings, showcase_enabled=True)
    alice_app, alice, *_ = bind_session(showcase_settings, "alice")
    alice_app.state.showcase_source = memory
    alice_csrf = csrf_token(alice_app, alice)
    with closing(connect(showcase_settings.portal_db)) as conn:
        conn.execute(
            """INSERT INTO showcase_revocation_receipts
               (source_product, tenant_id, event_id, work_id, revision_id, grant_ref, grant_version, received_at)
               VALUES ('ai-course', 'demo-tenant-a', 'pre-http-event', 'work-a1', 'rev-work-a1', 'grant-a1', 1, '2026-01-01T00:00:00Z')"""
        )
        conn.commit()
    client = TestClient(alice_app, raise_server_exceptions=False)
    before = None
    with closing(connect(showcase_settings.portal_db)) as conn:
        before = conn.execute("SELECT COUNT(*) FROM showcase_listings").fetchone()[0]
    response = client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": alice_csrf},
        json={"siteId": "corporate", "workId": "work-a1", "revisionId": "rev-work-a1", "slug": "blocked-revoked"},
    )
    assert response.status_code == 409 and response.json()["detail"] == "source grant revoked"
    assert "合成作品一" not in response.text and "grant-a1" not in response.text
    with closing(connect(showcase_settings.portal_db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM showcase_listings").fetchone()[0] == before


def test_b02b2b1_b09_event_hides_public_reads_media_snapshot_and_rollback(settings, tmp_path, monkeypatch):
    _, target, showcase, _ = _setup_preview_fixture(tmp_path, monkeypatch)
    from ai_portal.showcase_source import PublicProfileProjection

    showcase.put_profile(PublicProfileProjection(slug="profile-1", display_name="合成作者", headline="合成主页", work_slugs=("work-one",)))
    with closing(connect(target)) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO showcase_org_halls (slug, site_id, tenant_id, organization_id, created_at) VALUES ('hall-revoke', ?, ?, ?, '2026-01-01T00:00:00Z')",
            (SITE, TENANT, ORG),
        )
        conn.commit()
        snapshot = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        assert len(verify_showcase_refs(conn, snapshot, showcase)) == 1
        result = apply_verified_event(
            conn,
            _event(tenant_id=TENANT, work_id="work-1", revision_id="rev-1", grant_ref="grant-l1", revoked_grant_version=1),
            VerifiedSource("ai-course", TENANT),
        )
        assert result == {"status": "applied", "withdrawn_count": 1}
        assert showcase_listing_allowlist(conn, SITE, LOCALE, app_env="test") == set()
        assert verify_showcase_refs(conn, snapshot, showcase) == []
        current = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        assert current["manifestDigest"] == snapshot["manifestDigest"]

    app, client = _public_app(settings, tmp_path, showcase)
    works = client.get("/api/public/works", headers={"Host": PUBLIC_HOST})
    assert works.status_code == 200 and works.json()["items"] == [] and "作品一" not in works.text
    assert client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST}).status_code == 404
    profile = client.get("/api/public/profiles/profile-1", headers={"Host": PUBLIC_HOST})
    assert profile.status_code == 404 and "合成作者" not in profile.text
    org = client.get("/api/public/orgs/hall-revoke/works", headers={"Host": PUBLIC_HOST})
    assert org.status_code == 200 and org.json()["items"] == []
    media = client.get("/media/preview-1", headers={"Host": PUBLIC_HOST})
    assert media.status_code == 404 and media.headers.get("cache-control") == "no-store"
    sitemap = client.get("/sitemap.xml", headers={"Host": PUBLIC_HOST})
    assert sitemap.status_code == 200 and "/works/work-one" not in sitemap.text and "/works" in sitemap.text
    assert client.get("/api/public/pages", params={"route": "/"}, headers={"Host": PUBLIC_HOST}).status_code == 200

    with closing(connect(target)) as conn:
        rolled = rollback_activation(
            target, site_id=SITE, locale=LOCALE, prior_activation_id="LEGACY", expected_generation=1,
            reason="event revoked rollback", idempotency_key="b02b2b1-rollback", actor="admin",
            allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test",
        )
        assert rolled["state"] == "LEGACY"
        assert showcase_listing_allowlist(conn, SITE, LOCALE, app_env="test") is None
        assert verify_showcase_refs(conn, snapshot, showcase) == []
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE showcase_listings SET state='published' WHERE listing_id='list-1'")
        conn.rollback()
    assert client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST}).status_code == 404
    assert client.get("/media/preview-1", headers={"Host": PUBLIC_HOST}).status_code == 404
