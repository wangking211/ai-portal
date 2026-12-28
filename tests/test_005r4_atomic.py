from __future__ import annotations

import multiprocessing
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.content_store import ContentBusy, ContentConflict, ContentStore
from ai_portal.db import apply_migrations, connect, thread_connection
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from tests.helpers import publish_reviewed
from tests.test_005 import EDU, _admin
from tests.test_005r1 import COURSE
from tests.test_005r2 import _binding, _create_approved, _post

TENANT, ORG = "demo-tenant-b", "org-b"


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "portal.sqlite"
    conn = connect(path)
    apply_migrations(conn, kind="portal")
    conn.close()
    return path


def _create(store: ContentStore, slug: str, **extra):
    return store.upsert_draft(
        entity_id="", entity_type="course", tenant_id=TENANT, organization_id=ORG, locale="zh-CN",
        stable_slug=slug, payload={**COURSE, "slug": slug, "id": slug.upper()}, actor="seed", **extra,
    )


def _edit(store: ContentStore, slug: str, description: str, expected: int):
    return store.upsert_draft(
        entity_id="", entity_type="course", tenant_id=TENANT, organization_id=ORG, locale="zh-CN",
        stable_slug=slug, payload={**COURSE, "slug": slug, "id": slug.upper(), "description": description},
        actor="editor", expected_generation=expected,
    )


def _entity_state(path: Path, entity_id: str) -> dict:
    conn = connect(path)
    try:
        entity = conn.execute("SELECT current_revision, edit_generation FROM content_entities WHERE entity_id = ?", (entity_id,)).fetchone()
        revisions = conn.execute("SELECT revision, typed_payload FROM content_revisions WHERE entity_id = ? ORDER BY revision", (entity_id,)).fetchall()
        orphans = conn.execute("SELECT COUNT(*) FROM content_revisions r LEFT JOIN content_entities e ON e.entity_id = r.entity_id WHERE e.entity_id IS NULL").fetchone()[0]
        fk = conn.execute("PRAGMA foreign_key_check").fetchall()
        return {
            "revision": int(entity["current_revision"]),
            "generation": int(entity["edit_generation"]),
            "revisions": [int(row["revision"]) for row in revisions],
            "latest": revisions[-1]["typed_payload"],
            "orphans": orphans,
            "fk": len(fk),
        }
    finally:
        conn.close()


def _outcome(fn) -> str:
    try:
        fn()
        return "ok"
    except ContentConflict:
        return "conflict"
    except Exception as exc:  # reported, never swallowed: the test asserts on it
        return f"error:{type(exc).__name__}:{exc}"


# --- R4-00 / R4-01: the CI 18 race, made deterministic -----------------------------------------


def test_paused_reader_cannot_allocate_a_stale_revision(db_path, monkeypatch):
    """Writer A reads the current revision and stalls; writer B commits meanwhile. A must get a conflict."""
    store = ContentStore(thread_connection(db_path))
    created = _create(store, "race-a")
    original = ContentStore.get_revision

    def slow_get_revision(self, entity_id, revision):
        row = original(self, entity_id, revision)
        if threading.current_thread().name == "writer-a":
            time.sleep(0.6)
        return row

    monkeypatch.setattr(ContentStore, "get_revision", slow_get_revision)
    results: dict[str, str] = {}

    def run(name: str):
        results[name] = _outcome(lambda: _edit(store, "race-a", f"来自 {name}", 1))

    a = threading.Thread(target=run, args=("writer-a",), name="writer-a")
    b = threading.Thread(target=run, args=("writer-b",), name="writer-b")
    a.start()
    time.sleep(0.15)
    b.start()
    a.join(15)
    b.join(15)
    assert sorted(results.values()) == ["conflict", "ok"], results
    state = _entity_state(db_path, created["entityId"])
    assert state["revisions"] == [1, 2] and state["revision"] == 2 and state["generation"] == 2
    winner = next(name for name, value in results.items() if value == "ok")
    assert f"来自 {winner}" in state["latest"]
    assert state["orphans"] == 0 and state["fk"] == 0


def test_barrier_edits_thirty_rounds(db_path):
    store = ContentStore(thread_connection(db_path))
    distribution = {"ok+conflict": 0}
    for round_no in range(30):
        slug = f"round-{round_no}"
        created = _create(store, slug)
        barrier = threading.Barrier(2)
        results: list[str] = []
        lock = threading.Lock()

        def run(tag: str):
            barrier.wait(5)
            outcome = _outcome(lambda: _edit(store, slug, f"{tag}-{round_no}", 1))
            with lock:
                results.append(outcome)

        threads = [threading.Thread(target=run, args=(tag,)) for tag in ("x", "y")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(15)
        assert sorted(results) == ["conflict", "ok"], (round_no, results)
        state = _entity_state(db_path, created["entityId"])
        assert state["revisions"] == [1, 2] and state["generation"] == 2, (round_no, state)
        assert state["orphans"] == 0 and state["fk"] == 0
        distribution["ok+conflict"] += 1
    assert distribution["ok+conflict"] == 30


def _process_edit(path: str, slug: str, tag: str, barrier) -> str:
    store = ContentStore(connect(Path(path)))
    barrier.wait(20)
    return _outcome(lambda: _edit(store, slug, tag, 1))


def test_two_processes_ten_rounds(db_path):
    store = ContentStore(thread_connection(db_path))
    ctx = multiprocessing.get_context("spawn")
    with ctx.Manager() as manager, ctx.Pool(2) as pool:
        for round_no in range(10):
            slug = f"proc-{round_no}"
            created = _create(store, slug)
            barrier = manager.Barrier(2)
            jobs = [pool.apply_async(_process_edit, (str(db_path), slug, f"p{index}-{round_no}", barrier)) for index in range(2)]
            results = sorted(job.get(60) for job in jobs)
            assert results == ["conflict", "ok"], (round_no, results)
            state = _entity_state(db_path, created["entityId"])
            assert state["revisions"] == [1, 2] and state["generation"] == 2, (round_no, state)
            assert state["orphans"] == 0 and state["fk"] == 0


def test_concurrent_create_same_scope_slug_and_other_org(db_path):
    store = ContentStore(thread_connection(db_path))
    barrier = threading.Barrier(2)
    results: list[str] = []

    def run():
        barrier.wait(5)
        results.append(_outcome(lambda: _create(store, "same-slug", must_create=True)))

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert sorted(results) == ["conflict", "ok"], results
    other = store.upsert_draft(
        entity_id="", entity_type="course", tenant_id=TENANT, organization_id="org-c", locale="zh-CN",
        stable_slug="same-slug", payload={**COURSE, "slug": "same-slug", "id": "SAME-SLUG"}, actor="seed", must_create=True,
    )
    conn = connect(db_path)
    rows = conn.execute("SELECT entity_id, organization_id, current_revision FROM content_entities WHERE stable_slug = 'same-slug'").fetchall()
    conn.close()
    assert sorted(row["organization_id"] for row in rows) == ["org-b", "org-c"]
    assert all(int(row["current_revision"]) == 1 for row in rows) and other["entityId"] in {row["entity_id"] for row in rows}


def test_busy_lock_is_controlled_and_store_recovers(db_path):
    store = ContentStore(thread_connection(db_path))
    created = _create(store, "busy-a")
    store.conn.execute("PRAGMA busy_timeout = 150")
    holder = connect(db_path)
    holder.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(ContentBusy):
            _edit(store, "busy-a", "被锁住", 1)
    finally:
        holder.rollback()
        holder.close()
    assert not store.conn.in_transaction
    assert _entity_state(db_path, created["entityId"])["revisions"] == [1]
    assert _edit(store, "busy-a", "锁释放后", 1)["revision"] == 2


def test_fault_between_revision_insert_and_entity_update_rolls_back(db_path):
    store = ContentStore(thread_connection(db_path))
    created = _create(store, "fault-a")
    store.conn.execute(
        "CREATE TRIGGER inject_fault BEFORE UPDATE OF current_revision ON content_entities BEGIN SELECT RAISE(ABORT, 'injected fault'); END"
    )
    store.conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        _edit(store, "fault-a", "不应落库", 1)
    assert not store.conn.in_transaction
    state = _entity_state(db_path, created["entityId"])
    assert state["revisions"] == [1] and state["generation"] == 1 and state["orphans"] == 0
    store.conn.execute("DROP TRIGGER inject_fault")
    store.conn.commit()
    assert _edit(store, "fault-a", "恢复后可写", 1)["revision"] == 2


# --- HTTP: the same guarantees through the real routes -------------------------------------------


def _detail(client, sid, entity_id):
    return client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid}).json()


def test_http_concurrent_revisions_thirty_rounds(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    for round_no in range(30):
        slug = f"http-{round_no}"
        created = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "course", "payload": {**COURSE, "slug": slug, "id": slug.upper()}})
        assert created.status_code == 200, created.text
        entity_id, version = created.json()["entityId"], created.json()["editVersion"]
        barrier = threading.Barrier(2)
        statuses: list[int] = []

        def edit(tag: str):
            worker = TestClient(app)
            barrier.wait(5)
            response = _post(worker, sid, csrf, f"/api/admin/content/{entity_id}/revisions", {"expectedEditVersion": version, "payload": {**COURSE, "slug": slug, "id": slug.upper(), "description": tag}})
            statuses.append(response.status_code)

        threads = [threading.Thread(target=edit, args=(f"{round_no}-{tag}",)) for tag in ("a", "b")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        assert sorted(statuses) == [200, 409], (round_no, statuses)
        detail = _detail(client, sid, entity_id)
        assert detail["revision"] == 2 and detail["editVersion"] == version + 1, (round_no, detail["revision"], detail["editVersion"])
    duplicate = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "course", "payload": {**COURSE, "slug": "http-0", "id": "HTTP-0"}})
    assert duplicate.status_code == 409


def test_http_busy_writer_returns_503_without_writing(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    created = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "course", "payload": {**COURSE, "slug": "busy-http", "id": "BUSY-HTTP"}})
    entity_id, version = created.json()["entityId"], created.json()["editVersion"]
    holder = connect(app.state.content.conn.path)
    holder.execute("BEGIN IMMEDIATE")
    try:
        busy = _post(TestClient(app), sid, csrf, f"/api/admin/content/{entity_id}/revisions", {"expectedEditVersion": version, "payload": {**COURSE, "slug": "busy-http", "id": "BUSY-HTTP", "description": "忙"}})
    finally:
        holder.rollback()
        holder.close()
    assert busy.status_code == 503 and busy.headers.get("retry-after")
    assert _detail(client, sid, entity_id)["revision"] == 1
    retry = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/revisions", {"expectedEditVersion": version, "payload": {**COURSE, "slug": "busy-http", "id": "BUSY-HTTP", "description": "重试"}})
    assert retry.status_code == 200, retry.text


PRODUCT = {
    "id": "verified-prod", "slug": "verified-prod", "name": "已核验产品", "summary": "原始摘要", "workflow": ["接入"],
    "features": [{"text": "已核验能力", "claimState": "verified", "proofRef": "proof-1"}, "计划中的能力"],
    "sourceRegistryId": "reg-1", "capabilityClaimsState": "verified",
}


def test_verified_product_marketing_revision_keeps_claims(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    # Trusted-source fixture: the only path that may introduce a verified claim is a server-side source import.
    seeded = app.state.content.upsert_draft(
        entity_id="", entity_type="product", tenant_id="demo-tenant-b", organization_id="org-b", locale="zh-CN",
        stable_slug="verified-prod", payload=PRODUCT, actor="registry-fixture", allow_verified=True, must_create=True,
    )
    entity_id = seeded["entityId"]
    detail = _detail(client, sid, entity_id)
    assert detail["payload"]["features"][0]["claimState"] == "verified"
    url = f"/api/admin/content/{entity_id}/revisions"
    marketing = _post(client, sid, csrf, url, {"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], "summary": "运营改写的摘要"}})
    assert marketing.status_code == 200, marketing.text
    after = _detail(client, sid, entity_id)
    assert after["payload"]["summary"] == "运营改写的摘要"
    assert after["payload"]["features"][0] == {"text": "已核验能力", "claimState": "verified", "proofRef": "proof-1"}
    swapped = [{**after["payload"]["features"][0], "proofRef": "proof-forged"}, after["payload"]["features"][1]]
    minted = after["payload"]["features"] + [{"text": "自封能力", "claimState": "verified", "proofRef": "proof-1"}]
    for features in (swapped, minted):
        rejected = _post(client, sid, csrf, url, {"expectedEditVersion": after["editVersion"], "payload": {**after["payload"], "features": features}})
        assert rejected.status_code == 422, rejected.text
    registry = _post(client, sid, csrf, url, {"expectedEditVersion": after["editVersion"], "payload": {**after["payload"], "registryRef": "reg-forged"}})
    assert registry.status_code == 422
    stale = _post(client, sid, csrf, url, {"expectedEditVersion": detail["editVersion"], "payload": {**after["payload"], "summary": "旧版本"}})
    assert stale.status_code == 409
    final = _detail(client, sid, entity_id)
    assert final["revision"] == after["revision"] and final["payload"] == after["payload"]


def test_binding_create_once_and_overwrite_needs_version(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    created = _post(client, sid, csrf, "/api/admin/content", {"siteId": "education", "type": "course", "payload": COURSE})
    entity_id = created.json()["entityId"]
    content = app.state.content
    barrier = threading.Barrier(2)
    results: list[str] = []

    def bind(slug: str):
        barrier.wait(5)
        results.append(_outcome(lambda: content.bind_site(site_id="education", entity_id=entity_id, locale="zh-CN", pinned_revision=1, slug=slug)))

    threads = [threading.Thread(target=bind, args=(slug,)) for slug in ("first", "second")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert sorted(results) == ["conflict", "ok"], results
    with pytest.raises(ContentConflict):
        content.bind_site(site_id="education", entity_id=entity_id, locale="zh-CN", pinned_revision=1, slug="blind")
    binding = _binding(client, sid, entity_id)
    assert binding["slug"] in {"first", "second"} and binding["edit_version"] == 1
    en = content.bind_site(site_id="education", entity_id=entity_id, locale="en-US", pinned_revision=1, slug="english")
    zh = content.get_binding("education", entity_id, "zh-CN")
    assert en["locale"] == "en-US" and zh["slug"] in {"first", "second"} and int(zh["edit_version"]) == 1


def _validate(client, sid, csrf):
    response = _post(client, sid, csrf, "/api/admin/content/import/validate", {"siteId": "education"})
    assert response.status_code == 200, response.text
    return response.json()["dryRunHash"]


def _counts(app) -> dict:
    conn = connect(app.state.content.conn.path)
    try:
        return {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("content_entities", "content_revisions", "content_site_bindings", "content_import_receipts_v2", "content_release_pointers")
        }
    finally:
        conn.close()


def test_import_replay_scope_expiry_and_manual_edit(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    dry_run = _validate(client, sid, csrf)
    barrier = threading.Barrier(2)
    responses = []

    def run():
        worker = TestClient(app)
        barrier.wait(5)
        responses.append(_post(worker, sid, csrf, "/api/admin/content/import/draft", {"siteId": "education", "dryRunHash": dry_run, "idempotencyKey": "r4-same"}))

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert [item.status_code for item in responses] == [200, 200], [item.text for item in responses]
    assert responses[0].json()["imported"] == responses[1].json()["imported"]
    after_import = _counts(app)
    assert after_import["content_import_receipts_v2"] == 1
    reused = _post(client, sid, csrf, "/api/admin/content/import/draft", {"siteId": "education", "dryRunHash": "sha256:" + "0" * 64, "idempotencyKey": "r4-same"})
    assert reused.status_code == 409
    fresh = _validate(client, sid, csrf)
    app.state.content.conn.execute("UPDATE content_import_proofs SET expires_at = '2000-01-01T00:00:00Z' WHERE dry_run_hash = ?", (fresh,))
    app.state.content.conn.commit()
    expired = _post(client, sid, csrf, "/api/admin/content/import/draft", {"siteId": "education", "dryRunHash": fresh, "idempotencyKey": "r4-expired"})
    assert expired.status_code == 409 and "expired" in expired.text
    snapshot_proof = _validate(client, sid, csrf)
    detail = _detail(client, sid, "course-gen-101")
    edited = _post(client, sid, csrf, f"/api/admin/content/{detail['entityId']}/revisions", {"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], "description": "手工修订"}})
    assert edited.status_code == 200, edited.text
    before = _counts(app)
    stale = _post(client, sid, csrf, "/api/admin/content/import/draft", {"siteId": "education", "dryRunHash": snapshot_proof, "idempotencyKey": "r4-stale"})
    assert stale.status_code == 409, stale.text
    assert _counts(app) == before
    assert _detail(client, sid, "course-gen-101")["payload"]["description"] == "手工修订"


def test_import_fault_at_receipt_leaves_nothing(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    before = _counts(app)
    dry_run = _validate(client, sid, csrf)
    conn = app.state.content.conn
    conn.execute("CREATE TRIGGER inject_receipt_fault BEFORE INSERT ON content_import_receipts_v2 BEGIN SELECT RAISE(ABORT, 'injected receipt fault'); END")
    conn.commit()
    failed = _post(TestClient(app, raise_server_exceptions=False), sid, csrf, "/api/admin/content/import/draft", {"siteId": "education", "dryRunHash": dry_run, "idempotencyKey": "r4-fault"})
    assert failed.status_code == 500
    assert _counts(app) == before
    assert client.get("/api/public/content/courses/gen-101", headers=EDU).status_code == 404
    conn.execute("DROP TRIGGER inject_receipt_fault")
    conn.commit()
    recovered = _post(client, sid, csrf, "/api/admin/content/import/draft", {"siteId": "education", "dryRunHash": dry_run, "idempotencyKey": "r4-fault"})
    assert recovered.status_code == 200, recovered.text
    assert _counts(app)["content_import_receipts_v2"] == 1


def _two_releases(client, sid, csrf):
    entity_id = _create_approved(client, sid, csrf, "education", "course", COURSE, "gen-101")
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    detail = _detail(client, sid, entity_id)
    revised = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/revisions", {"expectedEditVersion": detail["editVersion"], "payload": {**detail["payload"], "description": "第二版"}})
    submitted = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/submit", {"expectedEditVersion": revised.json()["editVersion"]})
    approved = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/approve", {"expectedEditVersion": submitted.json()["editVersion"]})
    assert approved.status_code == 200, approved.text
    binding = _binding(client, sid, entity_id)
    rebound = _post(client, sid, csrf, "/api/admin/sites/education/content/bind", {"entityId": entity_id, "pinnedRevision": 2, "slug": "gen-101", "locale": "zh-CN", "expectedVersion": binding["edit_version"]})
    assert rebound.status_code == 200, rebound.text
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    releases = client.get(f"/api/admin/sites/education/content/{entity_id}/releases", params={"locale": "zh-CN"}, cookies={SESSION_COOKIE: sid}).json()["items"]
    return entity_id, releases


def test_rollback_and_withdraw_race_then_global_revoke_never_revives(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id, releases = _two_releases(client, sid, csrf)
    first = next(item for item in releases if item["revision"] == 1)
    version = _binding(client, sid, entity_id)["edit_version"]
    barrier = threading.Barrier(2)
    outcome: dict[str, int] = {}

    def act(kind: str):
        worker = TestClient(app)
        barrier.wait(5)
        if kind == "rollback":
            response = _post(worker, sid, csrf, "/api/admin/sites/education/content/rollback", {"entityId": entity_id, "releaseId": first["releaseId"], "expectedVersion": version, "locale": "zh-CN"})
        else:
            response = _post(worker, sid, csrf, "/api/admin/sites/education/content/unpublish", {"entityId": entity_id, "expectedVersion": version, "locale": "zh-CN"})
        outcome[kind] = response.status_code

    threads = [threading.Thread(target=act, args=(kind,)) for kind in ("rollback", "withdraw")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert sorted(outcome.values()) == [200, 409], outcome
    pointer = app.state.content.get_pointer("education", entity_id, "zh-CN")
    public = client.get("/api/public/content/courses/gen-101", headers=EDU)
    if outcome["withdraw"] == 200:
        assert pointer["current_release_id"] is None and public.status_code == 404
    else:
        assert pointer["current_release_id"] == first["releaseId"] and public.json()["payload"]["description"] == COURSE["description"]
    detail = _detail(client, sid, entity_id)
    revoked = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/withdraw", {"expectedEditVersion": detail["editVersion"], "confirmImpact": True})
    assert revoked.status_code == 200, revoked.text
    fresh = _binding(client, sid, entity_id)["edit_version"]
    for release in releases:
        revived = _post(client, sid, csrf, "/api/admin/sites/education/content/rollback", {"entityId": entity_id, "releaseId": release["releaseId"], "expectedVersion": fresh, "locale": "zh-CN"})
        assert revived.status_code == 409, revived.text
    assert client.get("/api/public/content/courses/gen-101", headers=EDU).status_code == 404
    assert client.head("/api/public/content/courses/gen-101", headers=EDU).status_code == 404


def test_conflict_resolution_races_rollback_and_archive_never_revives(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id, releases = _two_releases(client, sid, csrf)
    first = next(item for item in releases if item["revision"] == 1)
    conn = app.state.content.conn
    conn.execute(
        "INSERT INTO content_site_bindings (site_id, entity_id, locale, pinned_revision, published_pointer, approved_override, visible, ordering, slug, edit_version, updated_at, state, media_refs, draft_override) VALUES ('corporate', ?, 'zh-CN', 1, 1, '{}', 1, 0, 'smuggled', 1, '2026-01-01', 'published', '[]', '{}')",
        (entity_id,),
    )
    conn.commit()
    restarted = create_portal_app(settings)
    rclient = TestClient(restarted)
    conflict = next(item for item in rclient.get("/api/admin/content/conflicts", cookies={SESSION_COOKIE: sid}).json()["items"] if item["siteId"] == "corporate")
    version = _binding(rclient, sid, entity_id)["edit_version"]
    barrier = threading.Barrier(3)
    outcome: dict[str, int] = {}

    def act(kind: str):
        worker = TestClient(restarted)
        barrier.wait(5)
        if kind == "rollback":
            body = {"entityId": entity_id, "releaseId": first["releaseId"], "expectedVersion": version, "locale": "zh-CN"}
            response = _post(worker, sid, csrf, "/api/admin/sites/education/content/rollback", body)
        else:
            response = _post(worker, sid, csrf, f"/api/admin/content/conflicts/{conflict['conflictId']}/resolve", {"resolution": kind})
        outcome[kind] = response.status_code

    threads = [threading.Thread(target=act, args=(kind,)) for kind in ("unbind", "archive_entity", "rollback")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted([outcome["unbind"], outcome["archive_entity"]]) == [200, 409], outcome
    assert outcome["rollback"] in {200, 409}, outcome
    row = restarted.state.content.conn.execute("SELECT state, resolution FROM content_scope_conflicts WHERE conflict_id = ?", (conflict["conflictId"],)).fetchone()
    winner = "unbind" if outcome["unbind"] == 200 else "archive_entity"
    assert row["state"] == "resolved" and row["resolution"] == winner
    assert rclient.get("/api/public/content/courses/smuggled", headers={"Host": "www.example.test"}).status_code == 404
    public = rclient.get("/api/public/content/courses/gen-101", headers=EDU)
    live = restarted.state.content.conn.execute(
        "SELECT COUNT(*) FROM content_site_releases WHERE entity_id = ? AND revoked = 0", (entity_id,)
    ).fetchone()[0]
    if winner == "archive_entity":
        assert public.status_code == 404 and live == 0
        fresh = _binding(rclient, sid, entity_id)["edit_version"]
        for release in releases:
            revived = _post(rclient, sid, csrf, "/api/admin/sites/education/content/rollback", {"entityId": entity_id, "releaseId": release["releaseId"], "expectedVersion": fresh, "locale": "zh-CN"})
            assert revived.status_code == 409, revived.text
    else:
        assert public.status_code == 200
        expected = COURSE["description"] if outcome["rollback"] == 200 else "第二版"
        assert public.json()["payload"]["description"] == expected
