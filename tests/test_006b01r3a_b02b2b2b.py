"""Product-level B02B2B2B candidate checks: Foundation service edge, no HTTP route."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from ai_portal.db import apply_migrations, connect
from ai_portal.foundation_revocation_edge import (
    AUDIENCE,
    CAPABILITY,
    ISSUER,
    MAX_BODY,
    PURPOSE,
    RESOURCE_TYPE,
    EdgeAuthority,
    EdgeDenied,
    body_resource_id,
    consume_verified_event,
    validate_registry,
    verify_event,
)
from ai_portal.showcase_revocation import RevocationError

NOW = 1893330000
KEY_A = "fixture-tenant-a-unique-nonproduction-secret-0123456789"
KEY_B = "fixture-tenant-b-unique-nonproduction-secret-0123456789"
KEY_A_ROTATED = "fixture-tenant-a-rotated-nonproduction-secret-0123456789"


def _foundation_auth():
    auth = pytest.importorskip("ai_platform_foundation_auth")
    required = ("issue_service_token", "verify_service_token", "ServiceTokenError", "InMemoryRevocationStore", "RevocationChecker")
    if not all(hasattr(auth, name) for name in required):
        pytest.skip("pinned ai-platform foundation-auth package is not installed")
    return auth


def _body(**overrides) -> bytes:
    payload = {
        "event_type": "showcase.grant.revoked.v1",
        "event_id": "evt-edge-1",
        "source_product": "ai-course",
        "tenant_id": "tenant-a",
        "work_id": "work",
        "revision_id": "r1",
        "grant_ref": "grant",
        "revoked_grant_version": 4,
    }
    payload.update(overrides)
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _mint(raw: bytes, *, secret: str = KEY_A, **overrides) -> str:
    auth = _foundation_auth()
    args = dict(
        issuer=ISSUER,
        audience=AUDIENCE,
        service_id=ISSUER,
        purpose=PURPOSE,
        capability=CAPABILITY,
        tenant_id="tenant-a",
        workspace_id="org-a",
        resource_type=RESOURCE_TYPE,
        resource_id=body_resource_id(raw),
        ttl_seconds=120,
        now=NOW,
    )
    args.update(overrides)
    return auth.issue_service_token(secret, **args)[0]


def _registry():
    return validate_registry({
        "a": EdgeAuthority("tenant-a", "org-a", KEY_A),
        "a-rotated": EdgeAuthority("tenant-a", "org-a", KEY_A_ROTATED),
        "b": EdgeAuthority("tenant-b", "org-b", KEY_B),
    })


def _seed_listing(
    conn: sqlite3.Connection,
    listing_id: str,
    site_id: str,
    *,
    tenant: str = "tenant-a",
    org: str = "org-a",
    work: str = "work",
    revision: str = "r1",
    grant: str = "grant",
    version: int = 4,
    state: str = "published",
) -> None:
    conn.execute(
        """INSERT INTO showcase_listings (
             listing_id, site_id, tenant_id, organization_id, slug, state, title, summary, category,
             owner_product, work_id, revision_id, digest, grant_ref, grant_version, author_subject_id,
             public_profile_slug, institution_display_name, review_kind, preview_media_id, preview_alt,
             creators_json, featured, sort_order, edit_version, review_note, created_by, created_at,
             updated_at, published_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'software', 'ai-course', ?, ?, ?, ?, ?, 'sub-secret', NULL,
             '合成机构', 'teacher_review', NULL, NULL, '[]', 0, 0, 1, NULL, 'seed', '2026-01-01T00:00:00Z',
             '2026-01-02T00:00:00Z', '2026-01-03T00:00:00Z')""",
        (
            listing_id, site_id, tenant, org, listing_id, state, f"合成作品 {listing_id}", f"合成摘要 {listing_id}",
            work, revision, "sha256:" + "a" * 64, grant, version,
        ),
    )
    conn.commit()


def test_b02b2b2b_g04_foundation_token_claims_registry_tamper_and_revocation(monkeypatch):
    # This test requires the pinned ai-platform Foundation package (not bundled in Portal).
    _foundation_auth()
    ring = _registry()
    assert set(ring) == {"a", "a-rotated", "b"}
    for bad in (
        {},
        {"bad": EdgeAuthority("", "org-a", KEY_A)},
        {"bad": EdgeAuthority("tenant-a", " org-a", KEY_A)},
        {"bad": EdgeAuthority("tenant-a", "org-a", "short")},
        {"a": EdgeAuthority("tenant-a", "org-a", KEY_A), "b": EdgeAuthority("tenant-b", "org-b", KEY_A)},
        {"bad": object()},
    ):
        with pytest.raises(ValueError):
            validate_registry(bad)

    raw = _body()
    token = _mint(raw)
    payload, authority = verify_event(raw, token, key_id="a", registry=ring, now=NOW)
    assert payload["event_id"] == "evt-edge-1"
    assert authority.product == "ai-course" and authority.tenant_id == "tenant-a"
    # Rotated key id with its own secret works; wrong key/secret rejected.
    rotated = _mint(raw, secret=KEY_A_ROTATED)
    assert verify_event(raw, rotated, key_id="a-rotated", registry=ring, now=NOW)[1].tenant_id == "tenant-a"
    with pytest.raises(EdgeDenied):
        verify_event(raw, rotated, key_id="a", registry=ring, now=NOW)
    with pytest.raises(EdgeDenied):
        verify_event(raw, token, key_id="unknown", registry=ring, now=NOW)
    # Byte tamper and exact-scope claim mismatches reject before parsing/DB.
    with pytest.raises(EdgeDenied):
        verify_event(raw + b" ", token, key_id="a", registry=ring, now=NOW)
    for overrides in (
        {"issuer": "other"},
        {"audience": "other"},
        {"service_id": "other"},
        {"purpose": "other"},
        {"capability": "other"},
        {"tenant_id": "tenant-b"},
        {"workspace_id": "org-b"},
        {"resource_type": "other"},
        {"resource_id": "other"},
        {"subject_id": "someone", "consent_ref": "ref"},
        {"consent_ref": "ref"},
        {"ttl_seconds": 121},
    ):
        with pytest.raises(EdgeDenied):
            verify_event(raw, _mint(raw, **overrides), key_id="a", registry=ring, now=NOW)
    with pytest.raises(EdgeDenied):
        verify_event(raw, _mint(raw, now=NOW - 120, ttl_seconds=120), key_id="a", registry=ring, now=NOW)
    with pytest.raises(EdgeDenied):
        verify_event(raw, token, key_id="a", registry=ring, now=NOW + 120)

    import ai_platform_foundation_auth as auth
    store = auth.InMemoryRevocationStore(clock=lambda: NOW)
    checker = auth.RevocationChecker(store, clock=lambda: NOW)
    assert checker.revoke(token) is True
    with pytest.raises(EdgeDenied):
        verify_event(raw, token, key_id="a", registry=ring, now=NOW, revocation=checker)

    # Body tenant/workspace cannot be promoted by request; matching key-b/tenant-b works.
    b_raw = _body(tenant_id="tenant-b")
    with pytest.raises(EdgeDenied):
        verify_event(b_raw, _mint(b_raw), key_id="a", registry=ring, now=NOW)
    b_token = _mint(b_raw, secret=KEY_B, tenant_id="tenant-b", workspace_id="org-b")
    assert verify_event(b_raw, b_token, key_id="b", registry=ring, now=NOW)[1].tenant_id == "tenant-b"
    for bad_raw in (
        b'{"event_id":"a","event_id":"b"}',
        b'{"x":NaN}',
        b"\xff",
        b"x" * (MAX_BODY + 1),
        _body(revoked_grant_version=True),
        _body(revoked_grant_version="4"),
        _body(extra="x"),
    ):
        with pytest.raises(EdgeDenied):
            verify_event(bad_raw, _mint(bad_raw), key_id="a", registry=ring, now=NOW)


def test_b02b2b2b_g06_g07_consume_real_inbox_cross_site_replay_conflict_and_fence(tmp_path):
    auth = _foundation_auth()
    path = tmp_path / "edge-inbox.sqlite"
    with closing(connect(path)) as conn:
        apply_migrations(conn, kind="portal")
        _seed_listing(conn, "a", "site-a")
        _seed_listing(conn, "b", "site-b")
        _seed_listing(conn, "c", "site-c", tenant="tenant-b", org="org-b")
        _seed_listing(conn, "d", "site-d", version=5)
        _seed_listing(conn, "e", "site-e", work="other-work", grant="other-grant")
        _seed_listing(conn, "f", "site-f", revision="r2")
        ring = _registry()
        raw = _body()
        token = _mint(raw)
        result = consume_verified_event(conn, raw, token, key_id="a", registry=ring, now=NOW)
        assert result == {"status": "accepted"}
        states = dict(conn.execute("SELECT listing_id, state FROM showcase_listings"))
        assert states == {
            "a": "withdrawn", "b": "withdrawn", "c": "published", "d": "published",
            "e": "published", "f": "published",
        }
        assert conn.execute("SELECT edit_version, published_at FROM showcase_listings WHERE listing_id='a'").fetchone()[:] == (2, None)
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='showcase.source_grant_revoked'").fetchone()[0] == 2
        # Same event/token replay and fresh-token replay both ACK without extra audit/state edits.
        assert consume_verified_event(conn, raw, token, key_id="a", registry=ring, now=NOW) == {"status": "accepted"}
        fresh = _mint(raw)
        assert consume_verified_event(conn, raw, fresh, key_id="a", registry=ring, now=NOW) == {"status": "accepted"}
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='showcase.source_grant_revoked'").fetchone()[0] == 2
        # Same event id with different payload scope conflicts.
        conflict = _body(work_id="other-work")
        with pytest.raises(RevocationError, match="event_id_scope_conflict"):
            consume_verified_event(conn, conflict, _mint(conflict), key_id="a", registry=ring, now=NOW)
        # Mutated body with original token is denied before transaction.
        with pytest.raises(EdgeDenied):
            consume_verified_event(conn, raw + b" ", token, key_id="a", registry=ring, now=NOW)
        # Old event version 4 never touches the newer version 5 listing or unrelated work/revision.
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id='d'").fetchone()[0] == "published"
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id='e'").fetchone()[0] == "published"
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id='f'").fetchone()[0] == "published"
        # Cross-tenant with key-b is independent and scoped to tenant-b only.
        b_raw = _body(event_id="evt-b", tenant_id="tenant-b")
        b_token = _mint(b_raw, secret=KEY_B, tenant_id="tenant-b", workspace_id="org-b")
        consume_verified_event(conn, b_raw, b_token, key_id="b", registry=ring, now=NOW)
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id='c'").fetchone()[0] == "withdrawn"
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id='a'").fetchone()[0] == "withdrawn"
        # Terminal 022 fence blocks restoring a withdrawn listing.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE showcase_listings SET state='published' WHERE listing_id='a'")
        conn.rollback()
        # 023 fence blocks direct recreation of revoked exact version.
        with pytest.raises(sqlite3.IntegrityError, match="showcase_source_grant_revoked"):
            _seed_listing(conn, "recreate-a", "site-new")
        conn.rollback()
        # Revocation checker rejects a revoked token.
        store = auth.InMemoryRevocationStore(clock=lambda: NOW)
        checker = auth.RevocationChecker(store, clock=lambda: NOW)
        checker.revoke(token)
        with pytest.raises(EdgeDenied):
            consume_verified_event(conn, raw, token, key_id="a", registry=ring, now=NOW, revocation=checker)


def test_b02b2b2b_g06_audit_failure_rolls_back_receipt_and_both_sites(tmp_path):
    _foundation_auth()
    path = tmp_path / "edge-atomic.sqlite"
    with closing(connect(path)) as conn:
        apply_migrations(conn, kind="portal")
        _seed_listing(conn, "a", "site-a")
        _seed_listing(conn, "b", "site-b")
        ring = _registry()
        raw = _body()
        token = _mint(raw)
        conn.execute("CREATE TRIGGER fail_edge_audit BEFORE INSERT ON audit_events WHEN NEW.resource='b' BEGIN SELECT RAISE(ABORT, 'edge audit broken'); END")
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match="edge audit broken"):
            consume_verified_event(conn, raw, token, key_id="a", registry=ring, now=NOW)
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 0
        assert dict(conn.execute("SELECT listing_id, state FROM showcase_listings")) == {"a": "published", "b": "published"}
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='showcase.source_grant_revoked'").fetchone()[0] == 0
        conn.execute("DROP TRIGGER fail_edge_audit")
        conn.commit()
        assert consume_verified_event(conn, raw, token, key_id="a", registry=ring, now=NOW) == {"status": "accepted"}
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 1
        assert dict(conn.execute("SELECT listing_id, state FROM showcase_listings")) == {"a": "withdrawn", "b": "withdrawn"}
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='showcase.source_grant_revoked'").fetchone()[0] == 2


def test_b02b2b2b_candidate_not_registered_and_no_schema_change(settings):
    from ai_portal.portal_app import create_portal_app

    app = create_portal_app(settings)
    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/api/test/showcase-revocation" not in paths
    assert not any("revocation" in path and "showcase" in path for path in paths)
    client = TestClient(app)
    response = client.post("/api/test/showcase-revocation", headers={"Host": "www.example.test"}, content=b"{}")
    assert response.status_code in {404, 405}
    with closing(connect(settings.portal_db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 23
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0] == 40
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name LIKE 'r3a_%'").fetchone()[0] == 14
