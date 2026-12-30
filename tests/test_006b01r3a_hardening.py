"""R3A hardening regressions: validation isolation, rollback watermark/idempotency, path and env safety."""
from __future__ import annotations

import json
import shutil
import threading
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from ai_portal import unified_activation as ua
from ai_portal.content_registry import register_fixture_shadow_content, shadow_enabled, validate_payload
from ai_portal.content_store import ContentStore
from ai_portal.db import connect
from ai_portal.shadow_migration import shadow_registration
from ai_portal.unified_activation import (
    ActivationConflict,
    ActivationForbidden,
    ActivationInvalid,
    read_public_snapshot,
    resolve_public_page,
    rollback_activation,
)
from tests.test_006b01r3_activation import (
    LOCALE,
    R3_ISOLATION_MARKER,
    SITE,
    TENANT,
    ORG,
    _activate,
    _prepare,
    _review,
    _setup_target,
)

PAGE_PAYLOAD = {
    "seo": {"title": "修订标题", "description": "统一编辑"},
    "blocks": [
        {"id": "h1", "type": "hero", "title": "修订标题", "body": "统一编辑内容", "variant": "split", "actions": []}
    ],
    "sourceSchema": "portal.cms/v2",
}


def _activate_generation_one(target, tmp_path, *, key="gen1"):
    prepared = _prepare(target, tmp_path)
    reviewed = _review(target, prepared["candidateId"], prepared["digest"], tmp_path)
    activated = _activate(
        target, prepared["candidateId"], prepared["digest"], reviewed["approvalRef"], tmp_path, key=key
    )
    return prepared, reviewed, activated


def test_shadow_validation_explicit_allow_without_global_registration():
    was_enabled = shadow_enabled()
    register_fixture_shadow_content(False)
    try:
        with pytest.raises(ValueError, match="unsupported content type"):
            validate_payload("page", PAGE_PAYLOAD)
        cleaned = validate_payload("page", PAGE_PAYLOAD, allow_shadow=True)
        assert cleaned["sourceSchema"] == "portal.cms/v2"
        assert shadow_enabled() is False
    finally:
        register_fixture_shadow_content(was_enabled)


def test_shadow_registration_reference_count_keeps_kind_enabled_until_last_exit():
    was_enabled = shadow_enabled()
    register_fixture_shadow_content(False)
    first_entered = threading.Event()
    second_entered = threading.Event()
    first_exited = threading.Event()
    observed: dict[str, bool] = {}

    def first() -> None:
        with shadow_registration():
            first_entered.set()
            second_entered.wait(5)
        first_exited.set()

    def second() -> None:
        first_entered.wait(5)
        with shadow_registration():
            second_entered.set()
            first_exited.wait(5)
            observed["enabled_after_first_exit"] = shadow_enabled()
        observed["enabled_after_last_exit"] = shadow_enabled()

    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        assert observed == {"enabled_after_first_exit": True, "enabled_after_last_exit": False}
        assert shadow_enabled() is False
    finally:
        register_fixture_shadow_content(was_enabled)


def test_public_snapshot_validation_does_not_toggle_global_shadow(tmp_path, monkeypatch):
    _, target, _, _ = _setup_target(tmp_path, monkeypatch)
    _activate_generation_one(target, tmp_path)
    was_enabled = shadow_enabled()
    register_fixture_shadow_content(False)
    calls: list[tuple[bool, bool]] = []
    original = ua.registry_validate_payload

    def recording(kind, payload, **kwargs):
        calls.append((shadow_enabled(), bool(kwargs.get("allow_shadow"))))
        return original(kind, payload, **kwargs)

    monkeypatch.setattr(ua, "registry_validate_payload", recording)
    try:
        with closing(connect(target)) as conn:
            snapshot = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
            page = resolve_public_page(conn, snapshot, "/")
            assert page is not None
        assert calls and all(enabled is False and allow is True for enabled, allow in calls)
        assert shadow_enabled() is False
    finally:
        register_fixture_shadow_content(was_enabled)


def test_default_app_env_fails_closed(tmp_path, monkeypatch):
    _, target, _, applied = _setup_target(tmp_path, monkeypatch)
    # Omitting app_env must not implicitly opt into the test/development isolation bypass.
    with pytest.raises(ActivationForbidden) as exc:
        ua.prepare_candidate(
            target,
            run_id=applied["runId"],
            site_id=SITE,
            locale=LOCALE,
            expected_generation=0,
            actor="editor-a",
            allowed_root=tmp_path,
            isolation_marker=R3_ISOLATION_MARKER,
        )
    assert exc.value.code == "environment_not_isolated"
    _activate_generation_one(target, tmp_path)
    with closing(connect(target)) as conn:
        with pytest.raises(ActivationInvalid) as exc:
            read_public_snapshot(conn, SITE, LOCALE)
    assert exc.value.code == "isolated_activation_not_allowed"
    assert exc.value.status_code == 503


def test_rollback_dirty_check_detects_edit_with_identical_timestamp(tmp_path, monkeypatch):
    _, target, _, _ = _setup_target(tmp_path, monkeypatch)
    prepared, _, activated = _activate_generation_one(target, tmp_path)
    with closing(connect(target)) as conn:
        activation_row = conn.execute(
            "SELECT created_at FROM site_activations WHERE activation_id = ?", (activated["activationId"],)
        ).fetchone()
        created_at = activation_row["created_at"]
        manifest = json.loads(
            conn.execute(
                "SELECT manifest_json FROM site_activations WHERE activation_id = ?", (activated["activationId"],)
            ).fetchone()["manifest_json"]
        )
        entry = next(item for item in manifest["activeRoutes"] if item["route"] == "/")
    was_enabled = shadow_enabled()
    register_fixture_shadow_content(True)
    try:
        with closing(connect(target)) as conn:
            ContentStore(conn).upsert_draft(
                entity_id="",
                entity_type="page",
                tenant_id=TENANT,
                organization_id=ORG,
                locale=LOCALE,
                stable_slug=entry["stableKey"],
                payload=PAGE_PAYLOAD,
                actor="editor-z",
            )
            # Force the edit to share the activation's exact timestamp (SQLite julianday would miss it).
            conn.execute(
                "UPDATE content_revisions SET created_at = ? WHERE entity_id = ? AND revision > ?",
                (created_at, entry["entityId"], entry["revision"]),
            )
            conn.execute(
                "UPDATE content_entities SET updated_at = ? WHERE entity_id = ?",
                (created_at, entry["entityId"]),
            )
            conn.commit()
    finally:
        register_fixture_shadow_content(was_enabled)
    with pytest.raises(ActivationConflict) as exc:
        rollback_activation(
            target,
            site_id=SITE,
            locale=LOCALE,
            prior_activation_id="LEGACY",
            expected_generation=1,
            reason="dirty",
            idempotency_key="rb-dirty-same-ts",
            actor="admin-a",
            allowed_root=tmp_path,
            isolation_marker=R3_ISOLATION_MARKER,
            app_env="test",
        )
    assert exc.value.code == "unified_edits_present_manual_reconcile_required"


def test_rollback_legacy_fallback_uses_exact_datetime_for_pre_watermark_manifest(tmp_path, monkeypatch):
    _, target, _, _ = _setup_target(tmp_path, monkeypatch)
    _, _, activated = _activate_generation_one(target, tmp_path)
    with closing(connect(target)) as conn:
        row = conn.execute(
            "SELECT created_at, manifest_json FROM site_activations WHERE activation_id = ?",
            (activated["activationId"],),
        ).fetchone()
        created_at = row["created_at"]
        manifest = json.loads(row["manifest_json"])
        entry = next(item for item in manifest["activeRoutes"] if item["route"] == "/")
        manifest.pop("contentStateDigest", None)
        conn.execute(
            "UPDATE site_activations SET manifest_json = ? WHERE activation_id = ?",
            (json.dumps(manifest, ensure_ascii=False, sort_keys=True), activated["activationId"]),
        )
        conn.commit()
    one_microsecond_later = (
        datetime.fromisoformat(created_at.replace("Z", "+00:00")) + timedelta(microseconds=1)
    ).isoformat()
    was_enabled = shadow_enabled()
    register_fixture_shadow_content(True)
    try:
        with closing(connect(target)) as conn:
            ContentStore(conn).upsert_draft(
                entity_id="",
                entity_type="page",
                tenant_id=TENANT,
                organization_id=ORG,
                locale=LOCALE,
                stable_slug=entry["stableKey"],
                payload=PAGE_PAYLOAD,
                actor="editor-legacy-watermark",
            )
            conn.execute(
                "UPDATE content_revisions SET created_at = ? WHERE entity_id = ? AND revision > ?",
                (one_microsecond_later, entry["entityId"], entry["revision"]),
            )
            conn.execute(
                "UPDATE content_entities SET updated_at = ? WHERE entity_id = ?",
                (one_microsecond_later, entry["entityId"]),
            )
            conn.commit()
    finally:
        register_fixture_shadow_content(was_enabled)
    with pytest.raises(ActivationConflict) as exc:
        rollback_activation(
            target,
            site_id=SITE,
            locale=LOCALE,
            prior_activation_id="LEGACY",
            expected_generation=1,
            reason="fallback dirty",
            idempotency_key="rb-fallback-dirty",
            actor="admin-a",
            allowed_root=tmp_path,
            isolation_marker=R3_ISOLATION_MARKER,
            app_env="test",
        )
    assert exc.value.code == "unified_edits_present_manual_reconcile_required"


def test_rollback_idempotency_binds_actor_reason_generation_and_target(tmp_path, monkeypatch):
    _, target, _, _ = _setup_target(tmp_path, monkeypatch)
    _, _, activated = _activate_generation_one(target, tmp_path)
    kwargs = {
        "site_id": SITE,
        "locale": LOCALE,
        "prior_activation_id": "LEGACY",
        "expected_generation": 1,
        "reason": "isolated cleanup",
        "idempotency_key": "rb-bind",
        "actor": "admin-a",
        "allowed_root": tmp_path,
        "isolation_marker": R3_ISOLATION_MARKER,
        "app_env": "test",
    }
    rolled = rollback_activation(target, **kwargs)
    replay = rollback_activation(target, **kwargs)
    assert replay["unchanged"] is True
    assert replay["activationId"] == rolled["activationId"]
    for override in (
        {"actor": "admin-b"},
        {"reason": "another reason"},
        {"expected_generation": 2},
        {"prior_activation_id": activated["activationId"]},
    ):
        with pytest.raises(ActivationConflict) as exc:
            rollback_activation(target, **{**kwargs, **override})
        assert exc.value.code == "idempotency_conflict"
    with closing(connect(target)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM site_activations").fetchone()[0] == 2


def test_public_snapshot_rejects_missing_release_row(tmp_path, monkeypatch):
    _, target, _, _ = _setup_target(tmp_path, monkeypatch)
    _, _, activated = _activate_generation_one(target, tmp_path)
    with closing(connect(target)) as conn:
        manifest = json.loads(
            conn.execute(
                "SELECT manifest_json FROM site_activations WHERE activation_id = ?", (activated["activationId"],)
            ).fetchone()["manifest_json"]
        )
        route = next(item for item in manifest["activeRoutes"] if item["route"] == "/")
        conn.execute("DELETE FROM content_site_releases WHERE release_id = ?", (route["releaseId"],))
        conn.commit()
        with pytest.raises(ActivationInvalid) as exc:
            read_public_snapshot(conn, SITE, LOCALE, app_env="test")
    assert exc.value.code == "activation_manifest_invalid"
    assert exc.value.status_code == 503


def test_isolated_db_path_rejects_file_and_directory_symlinks(tmp_path, monkeypatch):
    _, target, _, applied = _setup_target(tmp_path, monkeypatch)
    file_link = tmp_path / "linked-target.sqlite"
    directory = tmp_path / "real-dir"
    directory.mkdir()
    copy_path = directory / "copy.sqlite"
    shutil.copyfile(target, copy_path)
    directory_link = tmp_path / "linked-dir"
    try:
        file_link.symlink_to(target)
        directory_link.symlink_to(directory, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation requires OS privileges")
    with pytest.raises(ActivationForbidden) as exc:
        _prepare(file_link, tmp_path, run_id=applied["runId"])
    assert exc.value.code == "symlink_rejected"
    with pytest.raises(ActivationForbidden) as exc:
        _prepare(directory_link / "copy.sqlite", tmp_path, run_id=applied["runId"])
    assert exc.value.code == "symlink_rejected"
