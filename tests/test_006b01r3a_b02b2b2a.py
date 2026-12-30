"""Product-level B02B2B2A regressions: isolated revocation ingress adapter only."""
from __future__ import annotations

import dataclasses
import hashlib
import hmac
import json
import sqlite3
from contextlib import closing

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ai_portal.db import apply_migrations, connect
from ai_portal.portal_app import create_portal_app
from ai_portal.showcase_revocation_ingress import (
    MAX_BODY,
    PATH,
    PilotKey,
    register_isolated_revocation,
    signing_bytes,
)
from ai_portal.showcase_source import MemoryShowcaseSource, PublishableProjection

NOW = 1893330000
KEY_A = b"fixture-a-unique-secret-for-tests-0123456789"
KEY_A_NEW = b"fixture-a-rotated-secret-for-tests-0123456789"
KEY_B = b"fixture-b-unique-secret-for-tests-0123456789"
KEY_EXPIRED = b"fixture-expired-secret-for-tests-0123456789"
PUBLIC_HOST = "www.example.test"
ADMIN_HOST = "admin.example.test"
LAB_HOST = "lab.portal.test"
EDU_HOST = "edu.portal.test"


def _event(**overrides):
    payload = {
        "event_type": "showcase.grant.revoked.v1",
        "event_id": "evt-ingress-1",
        "source_product": "ai-course",
        "tenant_id": "demo-tenant-a",
        "work_id": "work-ingress",
        "revision_id": "r1",
        "grant_ref": "grant-ingress",
        "revoked_grant_version": 4,
    }
    payload.update(overrides)
    return payload


def _raw(payload) -> bytes:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _headers(body: bytes, *, key_id: str = "key-a", secret: bytes = KEY_A, stamp: int = NOW, host: str = PUBLIC_HOST):
    sent = str(stamp)
    signature = hmac.new(secret, signing_bytes(key_id, sent, body), hashlib.sha256).hexdigest()
    return {
        "Host": host,
        "content-type": "application/json",
        "x-revocation-key-id": key_id,
        "x-revocation-sent-at": sent,
        "x-revocation-signature": signature,
    }


def _key(tenant: str, secret: bytes, *, valid_from: int = NOW - 1000, valid_until: int = NOW + 1000) -> PilotKey:
    return PilotKey("ai-course", tenant, secret, valid_from, valid_until)


def _insert_listing(conn: sqlite3.Connection, listing_id: str, site_id: str, tenant: str) -> None:
    conn.execute(
        """INSERT INTO showcase_listings (
             listing_id, site_id, tenant_id, organization_id, slug, state, title, summary, category,
             owner_product, work_id, revision_id, digest, grant_ref, grant_version, author_subject_id,
             public_profile_slug, institution_display_name, review_kind, preview_media_id, preview_alt,
             creators_json, featured, sort_order, edit_version, review_note, created_by, created_at,
             updated_at, published_at
           ) VALUES (?, ?, ?, ?, ?, 'published', '合成入口作品', '合成摘要', 'software', 'ai-course',
             'work-ingress', 'r1', ?, 'grant-ingress', 4, 'sub-secret', NULL, '合成机构', 'teacher_review',
             NULL, NULL, '[]', 0, 0, 1, NULL, 'seed', '2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z',
             '2026-01-03T00:00:00Z')""",
        (listing_id, site_id, tenant, "org-a" if tenant == "demo-tenant-a" else "org-b", "work-ingress", "sha256:" + "a" * 64),
    )
    conn.commit()


def _storage_projection() -> PublishableProjection:
    return PublishableProjection(
        owner_product="ai-course", work_id="work-ingress", revision_id="r1",
        digest="sha256:" + "a" * 64, grant_ref="grant-ingress", grant_purpose="public_showcase",
        grant_state="granted", grant_version=4, tenant_ref="demo-tenant-a", title="合成入口作品",
        summary="合成摘要", category="software", creators=[], contributor_subject_ids=("sub-secret",),
        review_kind="teacher_review", institution_display_name="合成机构", preview_media_id=None,
        preview_alt="预览", public_profile_slug=None, adult=True, minor=False, age_verified=True,
        team_consents_complete=True,
    )


def _app_with_ingress(settings, *, keys=None, now=lambda: NOW, connect_fixture=None, listings=True):
    app = create_portal_app(dataclasses.replace(settings, showcase_enabled=True))
    if listings:
        with closing(connect(settings.portal_db)) as conn:
            _insert_listing(conn, "ingress-a", "corporate", "demo-tenant-a")
            _insert_listing(conn, "ingress-b", "lab", "demo-tenant-a")
            _insert_listing(conn, "ingress-c", "education", "demo-tenant-b")
    ring = keys if keys is not None else {
        "key-a": _key("demo-tenant-a", KEY_A),
        "key-a-new": _key("demo-tenant-a", KEY_A_NEW, valid_from=NOW - 100, valid_until=NOW + 5000),
        "key-b": _key("demo-tenant-b", KEY_B),
        "key-expired": _key("demo-tenant-a", KEY_EXPIRED, valid_from=NOW - 1000, valid_until=NOW - 1),
    }
    factory = connect_fixture or (lambda: connect(settings.portal_db))
    assert register_isolated_revocation(
        app, app_env="test", enabled=True, keys=ring, connect_fixture=factory, now=now
    ) is True
    return app, TestClient(app, raise_server_exceptions=False)


def _send(client: TestClient, body: bytes | None = None, headers=None):
    payload = _raw(_event()) if body is None else body
    return client.post(PATH, content=payload, headers=_headers(payload) if headers is None else headers)


def test_b02b2b2a_a02_a04_registration_gates_hardware_keys_and_host_middleware(settings):
    for env, enabled in (("test", False), ("production", True), ("staging", True), ("development", True), ("unknown", True)):
        bare = FastAPI()
        assert register_isolated_revocation(
            bare, app_env=env, enabled=enabled, keys={}, connect_fixture=lambda: None
        ) is False
        assert TestClient(bare).post(PATH).status_code == 404

    with pytest.raises(ValueError):
        register_isolated_revocation(
            FastAPI(), app_env="test", enabled=True,
            keys={"bad": _key("demo-tenant-a", KEY_A), "bad2": _key("demo-tenant-b", KEY_A)},
            connect_fixture=lambda: None,
        )
    for bad in (
        {},
        {"": _key("demo-tenant-a", KEY_A)},
        {"bad": _key("", KEY_A)},
        {"bad": PilotKey("career-platform", "demo-tenant-a", KEY_A, NOW - 1, NOW + 1)},
        {"bad": PilotKey("ai-course", "demo-tenant-a", b"short", NOW - 1, NOW + 1)},
        {"bad": PilotKey("ai-course", "demo-tenant-a", KEY_A, NOW + 10, NOW + 10)},
        {"bad": PilotKey("ai-course", " demo-tenant-a", KEY_A, NOW - 1, NOW + 1)},
    ):
        with pytest.raises(ValueError):
            register_isolated_revocation(
                FastAPI(), app_env="test", enabled=True, keys=bad, connect_fixture=lambda: None
            )

    app, client = _app_with_ingress(settings)
    body = _raw(_event())
    # Unknown host and non-public surface are still blocked by the real portal middleware.
    assert client.post(PATH, content=body, headers=_headers(body, host="unknown.example.test")).status_code == 404
    assert client.post(PATH, content=body, headers=_headers(body, host=ADMIN_HOST)).status_code == 404
    # Expired key, out-of-window timestamp, wrong key/secret and no headers.
    assert _send(client, body, _headers(body, key_id="key-expired", secret=KEY_EXPIRED)).status_code == 401
    assert _send(client, body, _headers(body, stamp=NOW - 301)).status_code == 401
    assert _send(client, body, _headers(body, stamp=NOW + 301)).status_code == 401
    for headers in (
        _headers(body, key_id="missing"),
        _headers(body, secret=KEY_B),
        {"Host": PUBLIC_HOST, "content-type": "application/json"},
    ):
        assert _send(client, body, headers).status_code == 401
        assert _send(client, body, {"Host": PUBLIC_HOST, "content-type": "application/json", "x-extra": "1"}).status_code == 401
    # Duplicate/ambiguous single-value header is rejected.
    duplicated = list(_headers(body).items()) + [("x-revocation-key-id", "key-b")]
    assert client.post(PATH, content=body, headers=duplicated).status_code == 401
    # Rotated key for the same tenant works; old key still valid within its window.
    assert _send(client, body, _headers(body, key_id="key-a-new", secret=KEY_A_NEW)).status_code == 200
    # Same event re-signed after time advance is accepted as duplicate without new audit.
    with closing(connect(settings.portal_db)) as conn:
        audit_count = conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='showcase.source_grant_revoked'").fetchone()[0]
        receipt_count = conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0]
    assert audit_count == 2 and receipt_count == 1
    assert _send(client, body, _headers(body, stamp=NOW + 5)).status_code == 200
    with closing(connect(settings.portal_db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='showcase.source_grant_revoked'").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 1
    # Equal host binding but non-matching key tenant is scope denied; matching tenant-b key works independently.
    tenant_b_body = _raw(_event(tenant_id="demo-tenant-b"))
    assert _send(client, tenant_b_body, _headers(tenant_b_body, secret=KEY_A)).status_code == 403
    assert _send(client, tenant_b_body, _headers(tenant_b_body, key_id="key-b", secret=KEY_B)).status_code == 200
    with closing(connect(settings.portal_db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='showcase.source_grant_revoked'").fetchone()[0] == 3
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id='ingress-c'").fetchone()[0] == "withdrawn"


def test_b02b2b2a_a05_a06_a08_signed_contract_replay_public_veto(settings):
    app, client = _app_with_ingress(settings)
    memory = MemoryShowcaseSource()
    memory.put(_storage_projection())
    app.state.showcase_source = memory
    public = {"Host": PUBLIC_HOST}
    assert client.get("/api/public/works/work-ingress", headers=public).status_code == 200
    body = _raw(_event())
    response = _send(client, body)
    assert response.status_code == 200 and response.json() == {"status": "accepted"}
    assert response.headers["cache-control"] == "no-store"
    assert "withdrawn" not in response.text and "ingress-a" not in response.text and "count" not in response.text
    with closing(connect(settings.portal_db)) as conn:
        states = dict(conn.execute("SELECT listing_id, state FROM showcase_listings WHERE listing_id IN ('ingress-a','ingress-b','ingress-c')"))
        assert states == {"ingress-a": "withdrawn", "ingress-b": "withdrawn", "ingress-c": "published"}
        audits = conn.execute("SELECT actor, tenant_id, resource, detail, action FROM audit_events WHERE action='showcase.source_grant_revoked' ORDER BY resource").fetchall()
        assert [tuple(row) for row in audits] == [
            (None, "demo-tenant-a", "ingress-a", None, "showcase.source_grant_revoked"),
            (None, "demo-tenant-a", "ingress-b", None, "showcase.source_grant_revoked"),
        ]
        audit_blob = " ".join(str(tuple(row)) for row in conn.execute("SELECT * FROM audit_events"))
        for forbidden in ("grant-ingress", "work-ingress", "evt-ingress-1", "合成入口作品", "合成摘要", "sub-secret"):
            assert forbidden not in audit_blob

    # Duplicate delivery gets same ACK, and fresh signature retry gets same ACK without extra audit.
    assert _send(client, body).status_code == 200
    assert _send(client, body, _headers(body, stamp=NOW + 1)).status_code == 200
    with closing(connect(settings.portal_db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='showcase.source_grant_revoked'").fetchone()[0] == 2

    # Event id conflict in same tenant scope.
    conflict = _raw(_event(work_id="work-other"))
    conflict_response = _send(client, conflict)
    assert conflict_response.status_code == 409
    assert conflict_response.json() == {"detail": "event_conflict"}
    # Malformed signed JSON / invalid event contract.
    assert _send(client, b'{"x":1,"x":2}').status_code == 400
    assert _send(client, b'{"x":NaN}').status_code == 400
    assert _send(client, b"\xff").status_code == 400
    assert _send(client, b"[" * 1500 + b"]" * 1500).status_code == 400
    assert _send(client, b'["not-object"]').status_code == 400
    assert _send(client, _raw(_event(revoked_grant_version=True))).status_code == 422
    assert _send(client, _raw(_event(revoked_grant_version="4"))).status_code == 422
    assert _send(client, _raw(_event(extra="x"))).status_code == 422
    assert _send(client, _raw(_event(event_type="grant.granted"))).status_code == 422

    # Body cap / media type / encoding errors do not persist anything.
    big = b"a" * (MAX_BODY + 1)
    assert client.post(PATH, content=big, headers=_headers(big)).status_code == 413
    raw = _raw(_event(event_id="evt-media"))
    headers = _headers(raw)
    headers["content-encoding"] = "gzip"
    assert _send(client, raw, headers).status_code == 415
    headers = _headers(raw)
    headers["content-type"] = "application/json; charset=utf-8"
    assert _send(client, raw, headers).status_code == 415
    headers = _headers(raw)
    headers["content-type"] = "text/plain"
    assert _send(client, raw, headers).status_code == 415

    # Real public reads/SEO are hidden after the committed event.
    assert client.get("/api/public/works/work-ingress", headers=public).status_code == 404
    listing = client.get("/api/public/works", headers=public)
    assert listing.status_code == 200 and "合成入口作品" not in listing.text
    sitemap = client.get("/sitemap.xml", headers=public)
    assert sitemap.status_code == 200 and "/works/work-ingress" not in sitemap.text
    assert client.get("/api/public/pages", params={"route": "/"}, headers=public).status_code == 200
    with closing(connect(settings.portal_db)) as conn:
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id='ingress-c'").fetchone()[0] == "published"


def test_b02b2b2a_a07_audit_failure_busy_lock_and_connection_failure_return_503_retry(settings):
    state = {"fail_connect": False}

    def factory():
        if state["fail_connect"]:
            raise sqlite3.OperationalError("fixture connection down")
        db = sqlite3.connect(settings.portal_db, timeout=0.05)
        db.row_factory = sqlite3.Row
        return db

    app, client = _app_with_ingress(settings, connect_fixture=factory)
    body = _raw(_event())
    with closing(connect(settings.portal_db)) as conn:
        conn.execute("CREATE TRIGGER fail_ingress_audit BEFORE INSERT ON audit_events WHEN NEW.resource='ingress-b' BEGIN SELECT RAISE(ABORT, 'audit broken'); END")
        conn.commit()
    failed = _send(client, body)
    assert failed.status_code == 503 and failed.headers["retry-after"] == "2" and failed.headers["cache-control"] == "no-store"
    assert failed.json() == {"detail": "revocation_unavailable"}
    with closing(connect(settings.portal_db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 0
        states = dict(conn.execute("SELECT listing_id, state FROM showcase_listings WHERE listing_id IN ('ingress-a','ingress-b')"))
        assert states == {"ingress-a": "published", "ingress-b": "published"}
        conn.execute("DROP TRIGGER fail_ingress_audit")
        conn.commit()

    state["fail_connect"] = True
    down = _send(client, body)
    assert down.status_code == 503 and down.headers["retry-after"] == "2"
    state["fail_connect"] = False
    with closing(connect(settings.portal_db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 0

    # Held writer lock on another connection returns retryable 503, then retry succeeds atomically.
    owner = connect(settings.portal_db)
    try:
        owner.execute("BEGIN IMMEDIATE")
        busy = _send(client, body)
        assert busy.status_code == 503 and busy.headers["retry-after"] == "2"
        owner.rollback()
    finally:
        owner.close()
    with closing(connect(settings.portal_db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 0
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id='ingress-a'").fetchone()[0] == "published"
    retried = _send(client, body)
    assert retried.status_code == 200 and retried.json() == {"status": "accepted"}
    with closing(connect(settings.portal_db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM showcase_revocation_receipts").fetchone()[0] == 1
        states = dict(conn.execute("SELECT listing_id, state FROM showcase_listings WHERE listing_id IN ('ingress-a','ingress-b','ingress-c')"))
        assert states == {"ingress-a": "withdrawn", "ingress-b": "withdrawn", "ingress-c": "published"}
        assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='showcase.source_grant_revoked'").fetchone()[0] == 2
