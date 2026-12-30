from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.content_store import ContentStore
from ai_portal.db import connect
from ai_portal.portal_app import ADMIN_COOKIE, SESSION_COOKIE, create_portal_app
from ai_portal.shadow_migration import apply_shadow_plan, plan_shadow_import, ISOLATION_MARKER
from ai_portal.showcase_source import MemoryShowcaseSource
from ai_portal.unified_activation import (
    ISOLATED_UNIFIED,
    LEGACY,
    R3_ISOLATION_MARKER,
    ActivationConflict,
    ActivationError,
    ActivationForbidden,
    ActivationInvalid,
    activate_candidate,
    activation_release_id,
    activation_status,
    prepare_candidate,
    read_public_snapshot,
    resolve_public_page,
    review_candidate,
    rollback_activation,
    verify_showcase_refs,
)
from tests.helpers import bind_session, csrf_token
from tests.test_006b01r2a_shadow import LOCALE, ORG, SITE, TENANT, _make_source, _showcase_source

PUBLIC_HOST = "fixture.example.test"
ADMIN_HOST = "admin.fixture.example.test"


def _canon(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _setup_target(tmp_path, monkeypatch, *, add_domains: bool = True):
    monkeypatch.setenv("AI_PORTAL_R3_ISOLATION_MARKER", R3_ISOLATION_MARKER)
    monkeypatch.setenv("AI_PORTAL_R3_ALLOWED_ROOT", str(tmp_path))
    source = tmp_path / "legacy-source.sqlite"
    _make_source(source)
    appdata = tmp_path / "appdata"
    appdata.mkdir()
    work_target = tmp_path / "target-copy.sqlite"
    shutil.copyfile(source, work_target)
    showcase = _showcase_source()
    plan = plan_shadow_import(source, work_target, site_id=SITE, locale=LOCALE, showcase_source=showcase)
    applied = apply_shadow_plan(
        source, work_target, plan, expected_hash=plan["planHash"], isolation_marker=ISOLATION_MARKER,
        allowed_root=tmp_path, batch_size=3, showcase_source=showcase,
    )
    assert applied["status"] == "applied", applied
    target = appdata / "portal.sqlite"
    shutil.copyfile(work_target, target)
    if add_domains:
        conn = connect(target)
        conn.execute(
            """INSERT INTO site_domains (host, site_id, verified_at, is_primary, surface, verification_state, tls_state)
               VALUES (?, ?, '2026-01-01T00:00:00Z', 1, 'public', 'verified', 'ready')""",
            (PUBLIC_HOST, SITE),
        )
        conn.execute(
            """INSERT INTO site_domains (host, site_id, verified_at, is_primary, surface, verification_state, tls_state)
               VALUES (?, ?, '2026-01-01T00:00:00Z', 0, 'admin', 'verified', 'ready')""",
            (ADMIN_HOST, SITE),
        )
        conn.commit()
        conn.close()
    return source, target, showcase, applied


def _prepare(target, tmp_path, *, run_id=None, expected_generation=0, actor="editor-a", redirects=None):
    if run_id is None:
        conn = connect(target)
        run_id = conn.execute("SELECT run_id FROM shadow_import_runs ORDER BY created_at DESC LIMIT 1").fetchone()[0]
        conn.close()
    return prepare_candidate(
        target, run_id=run_id, site_id=SITE, locale=LOCALE, expected_generation=expected_generation,
        actor=actor, allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test", redirects=redirects,
    )


def _review(target, candidate_id, digest, tmp_path, *, actor="reviewer-b"):
    return review_candidate(
        target, candidate_id=candidate_id, digest=digest, actor=actor, can_review=True,
        allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test",
    )


def _activate(target, candidate_id, digest, approval_ref, tmp_path, *, expected_generation=0, key="act-key-1", actor="admin-a"):
    return activate_candidate(
        target, candidate_id=candidate_id, digest=digest, approval_ref=approval_ref,
        expected_generation=expected_generation, idempotency_key=key, actor=actor, can_activate=True,
        allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test",
    )


def test_006b01r3_a03_prepare_validation_manifest_and_negative(tmp_path, monkeypatch):
    source, target, showcase, applied = _setup_target(tmp_path, monkeypatch)
    run_id = applied["runId"]
    prepared = _prepare(target, tmp_path, run_id=run_id)
    assert prepared["routeCount"] == 2 and prepared["removedCount"] == 1 and prepared["showcaseCount"] == 1
    assert prepared["digest"].startswith("sha256:") and prepared["state"] == "prepared"
    assert _prepare(target, tmp_path, run_id=run_id)["unchanged"] is True

    conn = connect(target)
    try:
        candidate = conn.execute("SELECT * FROM site_activation_candidates WHERE candidate_id = ?", (prepared["candidateId"],)).fetchone()
        manifest = json.loads(candidate["manifest_json"])
        assert manifest["mode"] == ISOLATED_UNIFIED and manifest["scope"] == {"tenantId": TENANT, "organizationId": ORG, "siteId": SITE, "locale": LOCALE}
        assert manifest["siteConfig"]["brand"] == "合成校区" and manifest["siteConfig"]["legacySiteVersion"] == 7
        routes = {entry["route"]: entry for entry in manifest["activeRoutes"]}
        assert set(routes) == {"/", "/training/ai"}
        for route, entry in routes.items():
            assert entry["releaseId"].startswith("rel_r3_") and entry["releaseId"] == activation_release_id(candidate["scope_key"], route, entry["entityId"], entry["revision"], entry["revisionDigest"])
            assert entry["revisionDigest"] == entry["payloadDigest"] and entry["revisionDigest"].startswith("sha256:")
            assert entry["schemaVersion"] == "page/v1"
        assert manifest["removedRoutes"] == ["/old"] and manifest["redirects"] == []
        assert len(manifest["showcaseRefs"]) == 1 and manifest["showcaseRefs"][0]["schemaVersion"] == "showcase/v1"
        assert candidate["candidate_digest"] == prepared["digest"] and candidate["candidate_digest"] == manifest["candidateDigest"]
        assert conn.execute("SELECT COUNT(*) FROM site_activation_roots").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM site_activation_roots").fetchone()[0] == 0
        # Prepare never creates public releases/pointers/bindings.
        assert conn.execute("SELECT COUNT(*) FROM content_site_releases WHERE release_id LIKE 'rel_r3_%'").fetchone()[0] == 0
    finally:
        conn.close()

    # Wrong run/site/generation/redirect inputs rejected.
    with pytest.raises(ActivationConflict) as exc:
        _prepare(target, tmp_path, run_id="shr_missing")
    assert exc.value.code == "shadow_run_invalid"
    with pytest.raises(ActivationConflict) as exc:
        _prepare(target, tmp_path, run_id=run_id, expected_generation=1)
    assert exc.value.code == "stale_generation"
    with pytest.raises(ActivationConflict) as exc:
        _prepare(target, tmp_path, run_id=run_id, redirects=[{"from": "/a", "to": "/b"}, {"from": "/b", "to": "/a"}])
    assert exc.value.code == "redirect_cycle"
    with pytest.raises(ActivationConflict) as exc:
        _prepare(target, tmp_path, run_id=run_id, redirects=[{"from": "/", "to": "/training/ai"}])
    assert exc.value.code == "redirect_conflict"
    with pytest.raises(ActivationConflict) as exc:
        _prepare(target, tmp_path, run_id=run_id, redirects=[{"from": "/training/ai", "to": "/"}])
    assert exc.value.code == "redirect_conflict"
    redirected = _prepare(target, tmp_path, run_id=run_id, redirects=[{"from": "/old", "to": "/"}])
    assert redirected["candidateId"] != prepared["candidateId"] and redirected["digest"] != prepared["digest"]

    # Source/schema/target drift, quarantine, cross-scope and missing root reject candidates without pointers.
    conn = connect(target)
    try:
        conn.execute("UPDATE shadow_import_runs SET schema_digest = 'sha256:' || substr('0',1,1) WHERE run_id = ?", (run_id,))
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(ActivationConflict) as exc:
        _prepare(target, tmp_path, run_id=run_id)
    assert exc.value.code == "schema_drift"

    sub = tmp_path / "neg"
    sub.mkdir()
    source2, target2, showcase2, applied2 = _setup_target(sub, monkeypatch)
    run2 = applied2["runId"]
    conn = connect(target2)
    try:
        original_snapshot = conn.execute("SELECT source_snapshot FROM shadow_import_runs WHERE run_id = ?", (run2,)).fetchone()[0]
        conn.execute("UPDATE page_revisions SET seo = ? WHERE route = '/training/ai' AND revision = 7", (json.dumps({"title": "漂移", "description": "漂移"}, ensure_ascii=False),))
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(ActivationConflict) as exc:
        _prepare(target2, sub, run_id=run2)
    assert exc.value.code == "source_drift"
    conn = connect(target2)
    try:
        conn.execute("UPDATE site_domains SET host = host")  # no-op keeps table open
        conn.execute("UPDATE shadow_import_runs SET source_snapshot = ? WHERE run_id = ?", (original_snapshot, run2))
        # restore legacy page title to match snapshot digest? legacy row was mutated; restore original seo json
        conn.execute(
            "UPDATE page_revisions SET seo = ? WHERE route = '/training/ai' AND revision = 7",
            (json.dumps({"title": "AI 培训", "description": "培训描述"}, ensure_ascii=False),),
        )
        conn.commit()
    finally:
        conn.close()
    # (legacy seo restored; source snapshot should match original now)
    clean = _prepare(target2, sub, run_id=run2)
    assert clean["routeCount"] == 2
    conn = connect(target2)
    try:
        conn.execute("UPDATE shadow_import_items SET status = 'quarantined', error_code = 'invalid_schema' WHERE run_id = ? AND legacy_kind = 'page' AND route = '/training/ai'", (run2,))
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(ActivationConflict) as exc:
        _prepare(target2, sub, run_id=run2)
    assert exc.value.code == "run_incomplete_or_conflict"
    conn = connect(target2)
    try:
        conn.execute("UPDATE shadow_import_items SET status = 'done', error_code = NULL WHERE run_id = ? AND legacy_kind = 'page' AND route = '/training/ai'", (run2,))
        conn.execute("UPDATE content_entities SET tenant_id = 'other-tenant' WHERE entity_type = 'page' AND stable_slug = (SELECT stable_key FROM shadow_import_items WHERE run_id = ? AND route = '/training/ai' LIMIT 1)", (run2,))
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(ActivationConflict) as exc:
        _prepare(target2, sub, run_id=run2)
    assert exc.value.code == "cross_scope_reference"
    conn = connect(target2)
    try:
        conn.execute("UPDATE content_entities SET tenant_id = ? WHERE tenant_id = 'other-tenant'", (TENANT,))
        # bundle missing root route
        bundle = conn.execute("SELECT * FROM shadow_site_bundles WHERE run_id = ?", (run2,)).fetchone()
        manifest = json.loads(bundle["manifest_json"])
        manifest["activeRoutes"] = [route for route in manifest["activeRoutes"] if route != "/"]
        manifest["routes"].pop("/", None)
        body = {key: value for key, value in manifest.items() if key != "bundleDigest"}
        manifest["bundleDigest"] = "sha256:" + hashlib.sha256(_canon(body).encode("utf-8")).hexdigest()
        conn.execute("UPDATE shadow_site_bundles SET manifest_json = ?, bundle_digest = ? WHERE run_id = ?", (json.dumps(manifest, ensure_ascii=False, sort_keys=True), manifest["bundleDigest"], run2))
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(ActivationConflict) as exc:
        _prepare(target2, sub, run_id=run2)
    assert exc.value.code == "root_route_missing"


def test_006b01r3_a04_cas_idempotency_fault_and_revalidation(tmp_path, monkeypatch):
    source, target, showcase, applied = _setup_target(tmp_path, monkeypatch)
    prepared = _prepare(target, tmp_path)
    reviewed = _review(target, prepared["candidateId"], prepared["digest"], tmp_path)
    assert reviewed["approvalRef"].startswith("apr_")
    # Self-review forbidden and non-reviewer permission denied.
    with pytest.raises(ActivationForbidden) as exc:
        review_candidate(target, candidate_id=prepared["candidateId"], digest=prepared["digest"], actor="editor-a", can_review=True, allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test")
    assert exc.value.code == "self_review_forbidden"
    with pytest.raises(ActivationForbidden) as exc:
        review_candidate(target, candidate_id=prepared["candidateId"], digest=prepared["digest"], actor="reviewer-c", can_review=False, allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test")
    assert exc.value.code == "review_permission_denied"

    # Wrong digest / missing candidate / wrong approval digest reject with no pointer.
    with pytest.raises(ActivationConflict) as exc:
        _activate(target, prepared["candidateId"], "sha256:" + "0" * 64, reviewed["approvalRef"], tmp_path)
    assert exc.value.code == "candidate_digest_mismatch"
    with pytest.raises(ActivationConflict) as exc:
        _activate(target, "cand_missing", prepared["digest"], reviewed["approvalRef"], tmp_path)
    assert exc.value.code == "candidate_not_found"
    with pytest.raises(ActivationConflict) as exc:
        _activate(target, prepared["candidateId"], prepared["digest"], "apr_missing", tmp_path)
    assert exc.value.code == "approval_invalid"

    # Tampered candidate manifest storage rejects; tampered revision payload rejects transactionally.
    conn = connect(target)
    manifest_json = conn.execute("SELECT manifest_json FROM site_activation_candidates WHERE candidate_id = ?", (prepared["candidateId"],)).fetchone()[0]
    conn.execute("UPDATE site_activation_candidates SET manifest_json = '{}' WHERE candidate_id = ?", (prepared["candidateId"],))
    conn.commit()
    with pytest.raises(ActivationConflict) as exc:
        _activate(target, prepared["candidateId"], prepared["digest"], reviewed["approvalRef"], tmp_path)
    assert exc.value.code in {"candidate_digest_mismatch", "manifest_invalid"}
    conn.execute("UPDATE site_activation_candidates SET manifest_json = ? WHERE candidate_id = ?", (manifest_json, prepared["candidateId"]))
    manifest = json.loads(manifest_json)
    entry = next(item for item in manifest["activeRoutes"] if item["route"] == "/training/ai")
    rev = conn.execute("SELECT typed_payload FROM content_revisions WHERE entity_id = ? AND revision = ?", (entry["entityId"], entry["revision"])).fetchone()[0]
    conn.execute("UPDATE content_revisions SET typed_payload = ? WHERE entity_id = ? AND revision = ?", (json.dumps({"title": "tamper"}, ensure_ascii=False), entry["entityId"], entry["revision"]))
    conn.commit()
    with pytest.raises(ActivationConflict) as exc:
        _activate(target, prepared["candidateId"], prepared["digest"], reviewed["approvalRef"], tmp_path)
    assert exc.value.code in {"revision_digest_mismatch", "page_payload_invalid", "payload_digest_mismatch"}
    assert conn.execute("SELECT COUNT(*) FROM site_activation_roots").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM content_site_releases WHERE release_id LIKE 'rel_r3_%'").fetchone()[0] == 0
    conn.execute("UPDATE content_revisions SET typed_payload = ? WHERE entity_id = ? AND revision = ?", (rev, entry["entityId"], entry["revision"]))
    conn.commit()
    # Transaction fault injection on activation insert: no partial releases/root.
    conn.execute("CREATE TRIGGER inject_activation_fault BEFORE INSERT ON site_activations BEGIN SELECT RAISE(ABORT, 'injected'); END")
    conn.commit()
    conn.close()
    with pytest.raises(ActivationConflict) as exc:
        _activate(target, prepared["candidateId"], prepared["digest"], reviewed["approvalRef"], tmp_path, key="fault-key")
    assert exc.value.code == "activation_write_failed"
    conn = connect(target)
    assert conn.execute("SELECT COUNT(*) FROM site_activation_roots").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM site_activations").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM content_site_releases WHERE release_id LIKE 'rel_r3_%'").fetchone()[0] == 0
    conn.execute("DROP TRIGGER inject_activation_fault")
    conn.commit()
    conn.close()

    activated = _activate(target, prepared["candidateId"], prepared["digest"], reviewed["approvalRef"], tmp_path)
    assert activated["generation"] == 1 and activated["state"] == ISOLATED_UNIFIED
    replay = _activate(target, prepared["candidateId"], prepared["digest"], reviewed["approvalRef"], tmp_path)
    assert replay["unchanged"] is True and replay["activationId"] == activated["activationId"]
    conn = connect(target)
    try:
        assert conn.execute("SELECT COUNT(*) FROM site_activations").fetchone()[0] == 1
        root = conn.execute("SELECT * FROM site_activation_roots WHERE site_id = ?", (SITE,)).fetchone()
        assert root["generation"] == 1 and root["activation_id"] == activated["activationId"] and root["writer_mode"] == ISOLATED_UNIFIED
        release_count = conn.execute("SELECT COUNT(*) FROM content_site_releases WHERE release_id LIKE 'rel_r3_%'").fetchone()[0]
        assert release_count == 3  # 2 pages + 1 showcase public ref
        snapshot = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        assert snapshot["writerMode"] == ISOLATED_UNIFIED and snapshot["generation"] == 1
        root_page = resolve_public_page(conn, snapshot, "/")
        assert root_page and root_page["page"]["seo"]["title"] == "合成首页" and root_page["generation"] == 1
        nested = resolve_public_page(conn, snapshot, "/training/ai")
        assert nested and nested["page"]["seo"]["title"] == "AI 培训"
        assert resolve_public_page(conn, snapshot, "/old") is None
        assert resolve_public_page(conn, snapshot, "/missing") is None
        # No per-entity public pointer created; single activation root only.
        assert conn.execute("SELECT COUNT(*) FROM content_release_pointers WHERE entity_id = ?", (entry["entityId"],)).fetchone()[0] == 0
    finally:
        conn.close()

    # Same idempotency key with a different candidate/payload -> 409, root unchanged.
    prepared2 = _prepare(target, tmp_path, expected_generation=1, actor="editor-b")
    reviewed2 = _review(target, prepared2["candidateId"], prepared2["digest"], tmp_path, actor="reviewer-c")
    with pytest.raises(ActivationConflict) as exc:
        _activate(target, prepared2["candidateId"], prepared2["digest"], reviewed2["approvalRef"], tmp_path, expected_generation=1, key="act-key-1")
    assert exc.value.code == "idempotency_conflict"
    # Stale generation with a fresh key -> 409.
    with pytest.raises(ActivationConflict) as exc:
        _activate(target, prepared2["candidateId"], prepared2["digest"], reviewed2["approvalRef"], tmp_path, expected_generation=0, key="fresh-key")
    assert exc.value.code == "stale_generation"
    conn = connect(target)
    assert activation_status(conn, SITE, LOCALE)["generation"] == 1
    conn.close()


def test_006b01r3_a04_cas_concurrency_and_consistent_readers(tmp_path, monkeypatch):
    for round_index in range(3):
        root = tmp_path / f"round-{round_index}"
        root.mkdir()
        source, target, showcase, applied = _setup_target(root, monkeypatch)
        prepared = _prepare(target, root)
        reviewed = _review(target, prepared["candidateId"], prepared["digest"], root)
        barrier = threading.Barrier(2)
        outcomes: list[tuple[str, str]] = []

        def worker(key: str) -> None:
            barrier.wait()
            try:
                result = _activate(target, prepared["candidateId"], prepared["digest"], reviewed["approvalRef"], root, key=key)
                outcomes.append(("ok", str(result["activationId"])))
            except ActivationError as exc:
                outcomes.append(("error", exc.code))

        threads = [threading.Thread(target=worker, args=(f"key-{index}",)) for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        assert sorted(item[0] for item in outcomes) == ["error", "ok"], outcomes
        assert any(item[1] == "stale_generation" for item in outcomes)
        conn = connect(target)
        try:
            status = activation_status(conn, SITE, LOCALE)
            assert status["generation"] == 1 and status["writerMode"] == ISOLATED_UNIFIED
            assert conn.execute("SELECT COUNT(*) FROM site_activations").fetchone()[0] == 1
            # Concurrent readers see either legacy or one complete unified bundle, never mixed.
            observed: list[tuple[str, int, str]] = []
            stop = threading.Event()

            def reader() -> None:
                rconn = connect(target)
                try:
                    for _ in range(60):
                        snap = read_public_snapshot(rconn, SITE, LOCALE, app_env="test")
                        if snap["writerMode"] == ISOLATED_UNIFIED:
                            a = resolve_public_page(rconn, snap, "/")
                            b = resolve_public_page(rconn, snap, "/training/ai")
                            assert a and b and a["manifestDigest"] == b["manifestDigest"] == snap["manifestDigest"]
                            observed.append((snap["writerMode"], snap["generation"], snap["manifestDigest"]))
                        else:
                            observed.append((LEGACY, 0, ""))
                finally:
                    rconn.close()

            readers = [threading.Thread(target=reader) for _ in range(2)]
            for reader_thread in readers:
                reader_thread.start()
            stop.set()
            for reader_thread in readers:
                reader_thread.join(10)
            assert observed and all(item[0] == ISOLATED_UNIFIED and item[1] == 1 and item[2] == reviewed["digest"] for item in observed)
        finally:
            conn.close()


def test_006b01r3_a05_a09_guards_rollback_dirty_edits_backup_and_showcase(tmp_path, monkeypatch):
    source, target, showcase, applied = _setup_target(tmp_path, monkeypatch)
    original_hashes = hashlib.sha256(source.read_bytes()).hexdigest()
    # Environment/path guards.
    with pytest.raises(ActivationForbidden) as exc:
        prepare_candidate(target, run_id=applied["runId"], site_id=SITE, locale=LOCALE, expected_generation=0, actor="e", allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="production")
    assert exc.value.code == "environment_not_isolated"
    with pytest.raises(ActivationForbidden) as exc:
        prepare_candidate(target, run_id=applied["runId"], site_id=SITE, locale=LOCALE, expected_generation=0, actor="e", allowed_root=tmp_path, isolation_marker="WRONG", app_env="test")
    assert exc.value.code == "isolation_marker_required"
    with pytest.raises(ActivationError) as exc:
        prepare_candidate(tmp_path / "outside.sqlite", run_id=applied["runId"], site_id=SITE, locale=LOCALE, expected_generation=0, actor="e", allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test")
    assert exc.value.code in {"target_outside_allowed_root", "target_missing"}
    with pytest.raises(ActivationForbidden) as exc:
        prepare_candidate("postgresql://host/db", run_id=applied["runId"], site_id=SITE, locale=LOCALE, expected_generation=0, actor="e", allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test")
    assert exc.value.code == "target_path_rejected"
    hardlink = tmp_path / "hardlink.sqlite"
    import os

    os.link(target, hardlink)
    with pytest.raises(ActivationForbidden) as exc:
        prepare_candidate(hardlink, run_id=applied["runId"], site_id=SITE, locale=LOCALE, expected_generation=0, actor="e", allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test")
    assert exc.value.code == "hardlink_rejected"
    hardlink.unlink()

    prepared = _prepare(target, tmp_path)
    reviewed = _review(target, prepared["candidateId"], prepared["digest"], tmp_path)
    activated = _activate(target, prepared["candidateId"], prepared["digest"], reviewed["approvalRef"], tmp_path, key="gen1")
    assert activated["generation"] == 1

    # Showcase dynamic rights recheck on pinned snapshot: valid -> visible; revoked/minor/unavailable -> hidden.
    conn = connect(target)
    try:
        snapshot = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        visible = verify_showcase_refs(conn, snapshot, showcase)
        assert len(visible) == 1 and visible[0]["payload"]["commercial_availability"] == "not_for_sale"
        assert "secret-author-1" not in json.dumps(visible, ensure_ascii=False)
        showcase.put(__import__("tests.test_006b01r2a_shadow", fromlist=["_projection"])._projection("work-1", "rev-1", digest="sha256:" + "a" * 64, grant_ref="grant-l1", title="作品一", summary="合成作品摘要", grant_state="revoked"))
        assert verify_showcase_refs(conn, snapshot, showcase) == []
        showcase.put(__import__("tests.test_006b01r2a_shadow", fromlist=["_projection"])._projection("work-1", "rev-1", digest="sha256:" + "a" * 64, grant_ref="grant-l1", title="作品一", summary="合成作品摘要", minor=True))
        assert verify_showcase_refs(conn, snapshot, showcase) == []
        showcase.put(__import__("tests.test_006b01r2a_shadow", fromlist=["_projection"])._projection("work-1", "rev-1", digest="sha256:" + "a" * 64, grant_ref="grant-l1", title="作品一", summary="合成作品摘要"))
        showcase.unavailable = True
        assert verify_showcase_refs(conn, snapshot, showcase) == []
        showcase.unavailable = False
        assert len(verify_showcase_refs(conn, snapshot, showcase)) == 1
        # Audit rows contain no titles/PII/secret source fields.
        audit_text = json.dumps([dict(row) for row in conn.execute("SELECT action, detail FROM audit_events WHERE action LIKE 'r3_%'")], ensure_ascii=False)
        assert "合成首页" not in audit_text and "secret-author" not in audit_text and "private-review-note" not in audit_text
    finally:
        conn.close()

    # Clean rollback to LEGACY creates new generation and restores legacy public handler.
    legacy_rb = rollback_activation(target, site_id=SITE, locale=LOCALE, prior_activation_id=LEGACY, expected_generation=1, reason="isolated rehearsal", idempotency_key="rb-legacy-1", actor="admin-a", allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test")
    assert legacy_rb["generation"] == 2 and legacy_rb["state"] == LEGACY
    replay_rb = rollback_activation(target, site_id=SITE, locale=LOCALE, prior_activation_id=LEGACY, expected_generation=1, reason="isolated rehearsal", idempotency_key="rb-legacy-1", actor="admin-a", allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test")
    assert replay_rb["unchanged"] is True and replay_rb["activationId"] == legacy_rb["activationId"]
    conn = connect(target)
    try:
        snap = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        assert snap["writerMode"] == LEGACY and snap["generation"] == 2
        assert resolve_public_page(conn, snap, "/") is None
    finally:
        conn.close()

    # Re-activate (gen3) from same run, then perform unified edit -> rollback to LEGACY must be refused.
    prepared2 = _prepare(target, tmp_path, expected_generation=2, actor="editor-b")
    reviewed2 = _review(target, prepared2["candidateId"], prepared2["digest"], tmp_path, actor="reviewer-c")
    act2 = _activate(target, prepared2["candidateId"], prepared2["digest"], reviewed2["approvalRef"], tmp_path, expected_generation=2, key="gen3")
    assert act2["generation"] == 3
    from ai_portal.content_registry import register_fixture_shadow_content

    register_fixture_shadow_content(True)
    conn = connect(target)
    try:
        entry = next(item for item in json.loads(conn.execute("SELECT manifest_json FROM site_activations WHERE activation_id = ?", (act2["activationId"],)).fetchone()[0])["activeRoutes"] if item["route"] == "/")
        ContentStore(conn).upsert_draft(
            entity_id="", entity_type="page", tenant_id=TENANT, organization_id=ORG, locale=LOCALE,
            stable_slug=entry["stableKey"], payload={"seo": {"title": "修订标题", "description": "统一编辑"}, "blocks": [{"id": "h1", "type": "hero", "title": "修订标题", "body": "统一编辑内容", "variant": "split", "actions": []}], "sourceSchema": "portal.cms/v2"},
            actor="editor-z",
        )
    finally:
        conn.close()
        register_fixture_shadow_content(False)
    with pytest.raises(ActivationConflict) as exc:
        rollback_activation(target, site_id=SITE, locale=LOCALE, prior_activation_id=LEGACY, expected_generation=3, reason="dirty", idempotency_key="rb-dirty", actor="admin-a", allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test")
    assert exc.value.code == "unified_edits_present_manual_reconcile_required"
    conn = connect(target)
    assert activation_status(conn, SITE, LOCALE)["generation"] == 3
    conn.close()

    # Rollback to prior unified activation creates a new generation (never rewinds CAS).
    prior_rb = rollback_activation(target, site_id=SITE, locale=LOCALE, prior_activation_id=activated["activationId"], expected_generation=3, reason="prior snapshot", idempotency_key="rb-prior", actor="admin-a", allowed_root=tmp_path, isolation_marker=R3_ISOLATION_MARKER, app_env="test")
    assert prior_rb["generation"] == 4 and prior_rb["state"] == ISOLATED_UNIFIED and prior_rb["manifestDigest"] == reviewed["digest"]
    conn = connect(target)
    try:
        snap = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        assert snap["generation"] == 4 and resolve_public_page(conn, snap, "/")["page"]["seo"]["title"] == "合成首页"
        # Invalid root/manifest fails closed (ActivationInvalid 503).
        conn.execute("UPDATE site_activation_roots SET activation_id = 'act_missing' WHERE site_id = ?", (SITE,))
        conn.commit()
        with pytest.raises(ActivationInvalid) as exc:
            read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        assert exc.value.status_code == 503
        conn.execute("UPDATE site_activation_roots SET activation_id = ? WHERE site_id = ?", (prior_rb["activationId"], SITE))
        conn.commit()
        # Backup/restore/reconcile and source immutability.
        restored = tmp_path / "restored-r3.sqlite"
        backup_src = sqlite3.connect(target)
        backup_dst = sqlite3.connect(restored)
        with backup_dst:
            backup_src.backup(backup_dst)
        backup_src.close()
        backup_dst.close()
        rconn = connect(restored)
        try:
            before = activation_status(conn, SITE, LOCALE)
            after = activation_status(rconn, SITE, LOCALE)
            for key in ("writerMode", "generation", "activationId", "manifestDigest"):
                assert after[key] == before[key]
            assert rconn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert rconn.execute("SELECT COUNT(*) FROM content_site_releases WHERE release_id LIKE 'rel_r3_%'").fetchone()[0] == 3
            assert read_public_snapshot(rconn, SITE, LOCALE, app_env="test")["generation"] == 4
        finally:
            rconn.close()
        assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hashes
    finally:
        conn.close()


def test_006b01r3_http_public_activation_and_legacy_write_guard(tmp_path, monkeypatch, settings):
    source, target, showcase, applied = _setup_target(tmp_path, monkeypatch, add_domains=True)
    settings2 = replace(settings, data_dir=target.parent, demo_seed=False)
    app, session_id, _row, _sid = bind_session(settings2, "platformadmin", host=ADMIN_HOST, surface="admin")
    admin_client = TestClient(app, base_url=f"http://{ADMIN_HOST}")
    admin_csrf = csrf_token(app, session_id)
    public_client = TestClient(app, base_url=f"http://{PUBLIC_HOST}")

    # Before activation public reads use legacy CMS handler.
    before = public_client.get("/api/public/pages", params={"route": "/"})
    assert before.status_code == 200 and "合成首页" in before.text and "generation" not in before.json()
    site_before = public_client.get("/api/public/site")
    assert site_before.status_code == 200 and site_before.json()["revision"] == 7

    # Prepare via HTTP (platformadmin), self-review denied, reviewer-b approval via library, activate via HTTP.
    prepared_resp = admin_client.post(
        f"/api/admin/sites/{SITE}/activation/prepare",
        cookies={ADMIN_COOKIE: session_id},
        headers={"X-CSRF-Token": admin_csrf},
        json={"runId": applied["runId"], "locale": LOCALE, "expectedGeneration": 0},
    )
    assert prepared_resp.status_code == 200, prepared_resp.text
    prepared = prepared_resp.json()
    self_review = admin_client.post(
        f"/api/admin/sites/{SITE}/activation/review",
        cookies={ADMIN_COOKIE: session_id},
        headers={"X-CSRF-Token": admin_csrf},
        json={"candidateId": prepared["candidateId"], "digest": prepared["digest"]},
    )
    assert self_review.status_code == 403 and "self_review_forbidden" in self_review.text
    reviewed = _review(target, prepared["candidateId"], prepared["digest"], tmp_path)
    activated_resp = admin_client.post(
        f"/api/admin/sites/{SITE}/activation/activate",
        cookies={ADMIN_COOKIE: session_id},
        headers={"X-CSRF-Token": admin_csrf},
        json={
            "candidateId": prepared["candidateId"], "digest": prepared["digest"], "approvalRef": reviewed["approvalRef"],
            "expectedGeneration": 0, "idempotencyKey": "http-act-1",
        },
    )
    assert activated_resp.status_code == 200, activated_resp.text
    activated = activated_resp.json()
    assert activated["generation"] == 1 and activated["state"] == ISOLATED_UNIFIED
    replay = admin_client.post(
        f"/api/admin/sites/{SITE}/activation/activate",
        cookies={ADMIN_COOKIE: session_id},
        headers={"X-CSRF-Token": admin_csrf},
        json={
            "candidateId": prepared["candidateId"], "digest": prepared["digest"], "approvalRef": reviewed["approvalRef"],
            "expectedGeneration": 0, "idempotencyKey": "http-act-1",
        },
    )
    assert replay.status_code == 200 and replay.json()["activationId"] == activated["activationId"]

    # Unified public reads pinned to activation generation; removed route has no legacy fallback.
    after = public_client.get("/api/public/pages", params={"route": "/"})
    assert after.status_code == 200 and "合成首页" in after.text
    assert after.json()["generation"] == 1 and after.json()["revision"] == 1
    nested = public_client.get("/api/public/pages", params={"route": "/training/ai"})
    assert nested.status_code == 200 and "AI 培训" in nested.text and nested.json()["generation"] == 1
    assert public_client.get("/api/public/pages", params={"route": "/old"}).status_code == 404
    assert public_client.get("/api/public/pages", params={"route": "/missing"}).status_code == 404
    site_after = public_client.get("/api/public/site")
    assert site_after.status_code == 200 and site_after.json()["generation"] == 1 and site_after.json()["brand"] == "合成校区"
    assert after.headers["etag"] != before.headers.get("etag")

    # Legacy CMS write guard in unified mode (explicit 409, no dual writer).
    legacy_write = admin_client.post(
        f"/api/admin/sites/{SITE}/draft",
        cookies={ADMIN_COOKIE: session_id},
        headers={"X-CSRF-Token": admin_csrf},
        json={"route": "/", "seo": {"title": "旧写尝试", "description": "应拒绝"}, "blocks": []},
    )
    assert legacy_write.status_code == 409 and "legacy_writer_disabled_in_unified_mode" in legacy_write.text
    status_resp = admin_client.get(f"/api/admin/sites/{SITE}/activation", params={"locale": LOCALE}, cookies={ADMIN_COOKIE: session_id})
    assert status_resp.status_code == 200 and status_resp.json()["generation"] == 1 and status_resp.json()["writerMode"] == ISOLATED_UNIFIED

    # Invalid root fails closed with 503, no legacy fallback.
    conn = connect(target)
    conn.execute("UPDATE site_activation_roots SET activation_id = 'act_missing' WHERE site_id = ?", (SITE,))
    conn.commit()
    conn.close()
    assert public_client.get("/api/public/pages", params={"route": "/"}).status_code == 503
    conn = connect(target)
    conn.execute("UPDATE site_activation_roots SET activation_id = ? WHERE site_id = ?", (activated["activationId"], SITE))
    conn.commit()
    conn.close()
    assert public_client.get("/api/public/pages", params={"route": "/"}).status_code == 200

    # Rollback via HTTP to legacy restores legacy handler/read path and generation advances.
    rb_resp = admin_client.post(
        f"/api/admin/sites/{SITE}/activation/rollback",
        cookies={ADMIN_COOKIE: session_id},
        headers={"X-CSRF-Token": admin_csrf},
        json={"priorActivationId": LEGACY, "expectedGeneration": 1, "reason": "isolated http rollback", "idempotencyKey": "http-rb-1", "locale": LOCALE},
    )
    assert rb_resp.status_code == 200, rb_resp.text
    assert rb_resp.json()["generation"] == 2 and rb_resp.json()["state"] == LEGACY
    legacy_after = public_client.get("/api/public/pages", params={"route": "/"})
    assert legacy_after.status_code == 200 and "合成首页" in legacy_after.text and "generation" not in legacy_after.json()
    assert public_client.get("/api/public/site").json()["revision"] == 7
    # Legacy writes are no longer blocked by the unified guard after rollback to LEGACY.
    legacy_again = admin_client.post(
        f"/api/admin/sites/{SITE}/draft",
        cookies={ADMIN_COOKIE: session_id},
        headers={"X-CSRF-Token": admin_csrf},
        json={"route": "/", "seo": {"title": "回滚后旧写", "description": "允许旧写"}, "blocks": [{"id": "h1", "type": "hero", "title": "回滚后旧写", "body": "旧模式", "variant": "split", "actions": []}]},
    )
    assert legacy_again.status_code != 409 or "legacy_writer_disabled_in_unified_mode" not in legacy_again.text
