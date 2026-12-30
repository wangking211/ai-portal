"""Product regressions for 006B-01-R3A-B02B1 Showcase scope writer and safety withdrawal."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.config import Settings
from ai_portal.db import apply_migrations, connect
from ai_portal.legacy_writer_guard import LegacyWriterError
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from ai_portal.shadow_migration import ISOLATION_MARKER, apply_shadow_plan, plan_shadow_import
from ai_portal.showcase_source import MemoryShowcaseSource, PublishableProjection, PublicProfileProjection
from ai_portal.showcase_store import ShowcaseConflict, ShowcaseStore
from ai_portal.unified_activation import (
    R3_ISOLATION_MARKER,
    ActivationConflict,
    ActivationInvalid,
    activate_candidate,
    prepare_candidate,
    read_public_snapshot,
    review_candidate,
    rollback_activation,
    showcase_listing_allowlist,
    verify_showcase_refs,
)
from tests.helpers import bind_session, csrf_token
from tests.test_006b01r2a_shadow import (
    LOCALE,
    ORG,
    SITE,
    TENANT,
    _digest,
    _insert_listing,
    _make_source,
    _projection,
    _showcase_source,
)
from tests.test_006b01r3_activation import (
    ADMIN_HOST,
    PUBLIC_HOST,
    _activate,
    _prepare,
    _review,
    _setup_target,
)

MIGRATIONS = Path(__file__).resolve().parents[1] / "src/ai_portal/migrations"
PUBLIC_SEED = {"Host": "www.example.test"}
EDU_SEED = {"Host": "edu.portal.test"}


def _activate_fixture(tmp_path, monkeypatch):
    source, target, showcase, applied = _setup_target(tmp_path, monkeypatch)
    candidate = _prepare(target, tmp_path)
    approval = _review(target, candidate["candidateId"], candidate["digest"], tmp_path)
    _activate(target, candidate["candidateId"], candidate["digest"], approval["approvalRef"], tmp_path)
    return source, target, showcase, applied, candidate, approval


def _public_app(settings: Settings, tmp_path: Path, showcase: MemoryShowcaseSource):
    public_settings = dataclasses.replace(settings, data_dir=tmp_path / "appdata", showcase_enabled=True)
    app = create_portal_app(public_settings)
    app.state.showcase_source = showcase
    return app, TestClient(app)


def _sha(label: str) -> str:
    return "sha256:" + hashlib.sha256(label.encode("utf-8")).hexdigest()


def _proj(
    work_id: str,
    *,
    tenant_ref: str,
    contributor: str,
    label: str,
    title: str,
    revision_id: str | None = None,
    **overrides,
) -> PublishableProjection:
    revision = revision_id or f"rev-{work_id}"
    payload = dict(
        owner_product="ai-course",
        work_id=work_id,
        revision_id=revision,
        digest=_sha(f"b02b1|{label}|{work_id}|{revision}"),
        grant_ref=f"grant-{label}",
        grant_purpose="public_showcase",
        grant_state="granted",
        grant_version=1,
        tenant_ref=tenant_ref,
        title=title,
        summary=f"合成 fixture 作品摘要 {label}",
        category="software",
        creators=[{"display_name": "合成作者", "profile_slug": "fixture-author", "role": "作者"}],
        contributor_subject_ids=(contributor,),
        review_kind="teacher_review",
        institution_display_name="合成 fixture 展厅",
        preview_media_id=None,
        preview_alt="合成预览",
        public_profile_slug="fixture-author",
        adult=True,
        minor=False,
        age_verified=True,
        team_consents_complete=True,
    )
    payload.update(overrides)
    return PublishableProjection(**payload)


def _apply_until_021(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (filename TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
    )
    conn.commit()
    for migration in sorted(MIGRATIONS.glob("*_portal.sql")):
        if migration.name > "021_portal.sql":
            continue
        conn.executescript(migration.read_text(encoding="utf-8"))
        conn.execute("INSERT OR IGNORE INTO schema_migrations (filename) VALUES (?)", (migration.name,))
        conn.commit()
    return conn


def test_b02b1_01_migration_upgrade_fresh_repeat_and_trigger_fence(tmp_path):
    upgrade = tmp_path / "upgrade.sqlite"
    with closing(_apply_until_021(upgrade)) as conn:
        assert "022_portal.sql" not in {row[0] for row in conn.execute("SELECT filename FROM schema_migrations")}
        conn.execute(
            "INSERT INTO showcase_listings (listing_id, site_id, tenant_id, organization_id, slug, state, title, summary, category, "
            "owner_product, work_id, revision_id, digest, grant_ref, grant_version, author_subject_id, public_profile_slug, "
            "institution_display_name, review_kind, preview_media_id, preview_alt, creators_json, featured, sort_order, edit_version, "
            "review_note, created_by, created_at, updated_at, published_at) VALUES "
            "('legacy-1', ?, ?, ?, 'legacy-slug', 'published', '旧作品', '旧摘要', 'software', 'ai-course', 'work-old', 'rev-old', ?, "
            "'grant-old', 1, 'user-old', 'old-profile', '旧机构', 'teacher_review', NULL, '旧预览', '[]', 0, 0, 3, NULL, 'user-old', "
            "'2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z', '2026-01-03T00:00:00Z')",
            (SITE, TENANT, ORG, _digest("a")),
        )
        conn.commit()
        before_columns = [row[1] for row in conn.execute("PRAGMA table_info(showcase_listings)")]
        before_rows = [tuple(row) for row in conn.execute("SELECT * FROM showcase_listings ORDER BY listing_id")]

        apply_migrations(conn, kind="portal")
        assert "022_portal.sql" in {row[0] for row in conn.execute("SELECT filename FROM schema_migrations")}
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 23
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name LIKE 'r3a_%'").fetchone()[0] == 14
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0] == 40
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE filename = '023_portal.sql'").fetchone()
        assert [row[1] for row in conn.execute("PRAGMA table_info(showcase_listings)")] == before_columns
        assert [tuple(row) for row in conn.execute("SELECT * FROM showcase_listings ORDER BY listing_id")] == before_rows
        migrations_once = [tuple(row) for row in conn.execute("SELECT filename, applied_at FROM schema_migrations ORDER BY filename")]
        apply_migrations(conn, kind="portal")
        assert [tuple(row) for row in conn.execute("SELECT filename, applied_at FROM schema_migrations ORDER BY filename")] == migrations_once
        assert [tuple(row) for row in conn.execute("SELECT * FROM showcase_listings ORDER BY listing_id")] == before_rows
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name LIKE 'r3a_%'").fetchone()[0] == 14

    fresh = tmp_path / "fresh.sqlite"
    with closing(connect(fresh)) as conn:
        apply_migrations(conn, kind="portal")
        apply_migrations(conn, kind="portal")
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 23
        triggers = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        assert {
            "r3a_showcase_insert_fence",
            "r3a_showcase_update_fence",
            "r3a_showcase_delete_fence",
        } <= triggers
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name LIKE 'r3a_%'").fetchone()[0] == 14
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0] == 40
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE filename = '023_portal.sql'").fetchone()
        _insert_listing(conn, listing_id="list-1", slug="work-one", state="published", title="作品一", summary="摘要", digest=_digest("a"), grant_ref="grant-l1", edit_version=3, revision_id="rev-1", work_id="work-1", published_at="2026-02-02T00:00:00Z")
        _insert_listing(conn, listing_id="list-2", slug="work-two", state="published", title="作品二", summary="摘要", digest=_digest("b"), grant_ref="grant-l2", edit_version=2, revision_id="rev-2", work_id="work-2", published_at="2026-02-03T00:00:00Z")
        conn.commit()

        # A legacy site without roots remains writable before activation.
        conn.execute("UPDATE showcase_listings SET title = '作品一（legacy 可写）' WHERE listing_id = 'list-1'")
        conn.commit()
        conn.execute("UPDATE showcase_listings SET title = '作品一' WHERE listing_id = 'list-1'")
        conn.execute(
            "INSERT INTO site_activation_roots (scope_key, site_id, tenant_id, organization_id, locale, writer_mode, generation, activation_id, manifest_digest, updated_at) "
            "VALUES ('t:o|a|zh-CN', ?, ?, ?, ?, 'ISOLATED_UNIFIED', 1, NULL, NULL, '2026-01-01T00:00:00Z')",
            (SITE, TENANT, ORG, LOCALE),
        )
        conn.commit()
        for statement in (
            "UPDATE showcase_listings SET title = '篡改' WHERE listing_id = 'list-1'",
            "DELETE FROM showcase_listings WHERE listing_id = 'list-1'",
            "INSERT INTO showcase_listings (listing_id, site_id, tenant_id, organization_id, slug, state, title, summary, category, owner_product, work_id, revision_id, digest, grant_ref, grant_version, author_subject_id, public_profile_slug, institution_display_name, review_kind, preview_media_id, preview_alt, creators_json, featured, sort_order, edit_version, review_note, created_by, created_at, updated_at, published_at) VALUES ('new', ?, ?, ?, 'new-slug', 'draft', 't', 's', 'software', 'ai-course', 'w', 'r', ?, 'g', 1, 'u', 'p', 'i', 'teacher_review', NULL, NULL, '[]', 0, 0, 1, NULL, 'u', '2026-01-01', '2026-01-01', NULL)",
            "INSERT OR REPLACE INTO showcase_listings (listing_id, site_id, tenant_id, organization_id, slug, state, title, summary, category, owner_product, work_id, revision_id, digest, grant_ref, grant_version, author_subject_id, public_profile_slug, institution_display_name, review_kind, preview_media_id, preview_alt, creators_json, featured, sort_order, edit_version, review_note, created_by, created_at, updated_at, published_at) VALUES ('list-1', ?, ?, ?, 'work-one', 'draft', 't', 's', 'software', 'ai-course', 'work-1', 'rev-1', ?, 'grant-l1', 1, 'u', 'p', 'i', 'teacher_review', NULL, NULL, '[]', 0, 0, 1, NULL, 'u', '2026-01-01', '2026-01-01', NULL)",
            "UPDATE OR REPLACE showcase_listings SET listing_id = 'list-1' WHERE listing_id = 'list-2'",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="showcase_writer_disabled_or_withdrawn"):
                conn.execute(statement, (SITE, TENANT, ORG, _digest("a")) if "VALUES ('new'" in statement or "VALUES ('list-1'" in statement else ())
            conn.rollback()

        withdrawn = conn.execute(
            "UPDATE showcase_listings SET state = 'withdrawn', published_at = NULL, edit_version = edit_version + 1, updated_at = '2026-03-01T00:00:00Z' WHERE listing_id = 'list-1'"
        )
        assert withdrawn.rowcount == 1
        conn.commit()
        assert conn.execute("SELECT state, published_at, edit_version FROM showcase_listings WHERE listing_id = 'list-1'").fetchone()[:] == ("withdrawn", None, 4)

        conn.execute("UPDATE site_activation_roots SET writer_mode = 'UNKNOWN'")
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match="showcase_writer_disabled_or_withdrawn"):
            conn.execute("UPDATE showcase_listings SET title = 'x' WHERE listing_id = 'list-2'")
        conn.rollback()
        conn.execute(
            "UPDATE showcase_listings SET state = 'withdrawn', published_at = NULL, edit_version = edit_version + 1 WHERE listing_id = 'list-2'"
        )
        conn.commit()

        conn.execute("UPDATE site_activation_roots SET writer_mode = 'LEGACY'")
        conn.commit()
        for statement in (
            "UPDATE showcase_listings SET state = 'published' WHERE listing_id = 'list-1'",
            "UPDATE showcase_listings SET state = 'draft' WHERE listing_id = 'list-2'",
            "DELETE FROM showcase_listings WHERE listing_id = 'list-1'",
            "INSERT OR REPLACE INTO showcase_listings (listing_id, site_id, tenant_id, organization_id, slug, state, title, summary, category, owner_product, work_id, revision_id, digest, grant_ref, grant_version, author_subject_id, public_profile_slug, institution_display_name, review_kind, preview_media_id, preview_alt, creators_json, featured, sort_order, edit_version, review_note, created_by, created_at, updated_at, published_at) VALUES ('list-1', ?, ?, ?, 'work-one', 'published', 't', 's', 'software', 'ai-course', 'work-1', 'rev-1', ?, 'grant-l1', 1, 'u', 'p', 'i', 'teacher_review', NULL, NULL, '[]', 0, 0, 1, NULL, 'u', '2026-01-01', '2026-01-01', NULL)",
        ):
            args = (SITE, TENANT, ORG, _digest("a")) if "VALUES ('list-1'" in statement else ()
            with pytest.raises(sqlite3.IntegrityError, match="showcase_writer_disabled_or_withdrawn"):
                conn.execute(statement, args)
            conn.rollback()

    assert (MIGRATIONS / "022_portal.sql").exists()


def test_b02b1_02_writer_fence_scope_unknown_authority_and_db_error(tmp_path, monkeypatch):
    _, target, _, _, _, _ = _activate_fixture(tmp_path, monkeypatch)
    new_projection = _projection("work-new", "rev-new", digest=_digest("f"), grant_ref="grant-new", title="新作品", summary="合成摘要")
    with closing(connect(target)) as conn:
        conn.execute(
            "INSERT INTO site_activation_roots (scope_key, site_id, tenant_id, organization_id, locale, writer_mode, generation, activation_id, manifest_digest, updated_at) "
            "VALUES ('t:o|a|en-US', ?, ?, ?, 'en-US', 'LEGACY', 0, NULL, NULL, '2026-01-01T00:00:00Z')",
            (SITE, TENANT, ORG),
        )
        conn.commit()
        listings = ShowcaseStore(conn)
        with pytest.raises(LegacyWriterError) as exc:
            listings.create_draft(
                site_id=SITE, tenant_id=TENANT, organization_id=ORG, slug="blocked-new", projection=new_projection,
                author_subject_id="sub-new", created_by="sub-new",
            )
        assert exc.value.code == "legacy_writer_disabled_in_unified_mode" and exc.value.status_code == 409
        with pytest.raises(LegacyWriterError) as exc:
            listings.transition("list-1", expected_version=3, from_states={"published"}, to_state="approved")
        assert exc.value.code == "legacy_writer_disabled_in_unified_mode" and exc.value.status_code == 409
        with pytest.raises(sqlite3.IntegrityError, match="showcase_writer_disabled_or_withdrawn"):
            conn.execute("UPDATE showcase_listings SET title = '绕过' WHERE listing_id = 'list-1'")
        conn.rollback()
        assert conn.execute("SELECT title FROM showcase_listings WHERE listing_id = 'list-1'").fetchone()[0] == "作品一"

        # An independent site without a unified root keeps normal showcase writes.
        created = listings.create_draft(
            site_id="site-b", tenant_id=TENANT, organization_id=ORG, slug="site-b-work", projection=new_projection,
            author_subject_id="sub-new", created_by="sub-new",
        )
        assert created["state"] == "draft" and created["site_id"] == "site-b"
        moved = listings.transition(created["listing_id"], expected_version=1, from_states={"draft"}, to_state="in_review")
        assert moved["state"] == "in_review"
        conn.execute("UPDATE showcase_listings SET title = 'site-b 可写' WHERE listing_id = ?", (created["listing_id"],))
        conn.commit()
        assert conn.execute("SELECT title FROM showcase_listings WHERE listing_id = ?", (created["listing_id"],)).fetchone()[0] == "site-b 可写"

        # Unknown authority fails closed for ordinary writes, while exact safety withdrawal stays available.
        conn.execute("UPDATE site_activation_roots SET writer_mode = 'UNKNOWN' WHERE site_id = ? AND locale = ?", (SITE, LOCALE))
        conn.commit()
        with pytest.raises(LegacyWriterError) as exc:
            listings.create_draft(
                site_id=SITE, tenant_id=TENANT, organization_id=ORG, slug="unknown-site-new", projection=new_projection,
                author_subject_id="sub-new", created_by="sub-new",
            )
        assert exc.value.code == "writer_authority_invalid" and exc.value.status_code == 503
        with pytest.raises(LegacyWriterError) as exc:
            listings.transition("list-1", expected_version=3, from_states={"published"}, to_state="approved")
        assert exc.value.code == "writer_authority_invalid" and exc.value.status_code == 503
        withdrawn = listings.transition("list-2", expected_version=2, from_states={"published"}, to_state="withdrawn")
        assert withdrawn["state"] == "withdrawn"

    unavailable = sqlite3.connect(":memory:")
    unavailable.row_factory = sqlite3.Row
    try:
        with pytest.raises(LegacyWriterError) as exc:
            ShowcaseStore(unavailable).create_draft(
                site_id=SITE, tenant_id=TENANT, organization_id=ORG, slug="db-error", projection=new_projection,
                author_subject_id="sub-new", created_by="sub-new",
            )
        assert exc.value.code == "writer_authority_unavailable" and exc.value.status_code == 503
        with pytest.raises(LegacyWriterError) as exc:
            showcase_listing_allowlist(unavailable, SITE, LOCALE, app_env="test")
        assert exc.value.code == "writer_authority_unavailable" and exc.value.status_code == 503
    finally:
        unavailable.close()


def test_b02b1_05_public_visibility_ledger_binding_withdrawal_and_release_fail_closed(settings, tmp_path, monkeypatch):
    _, target, showcase, _, _, _ = _activate_fixture(tmp_path, monkeypatch)
    showcase.put_profile(
        PublicProfileProjection(
            slug="profile-1",
            display_name="合成作者",
            headline="合成主页",
            work_slugs=("work-one", "work-two"),
        )
    )
    with closing(connect(target)) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO showcase_org_halls (slug, site_id, tenant_id, organization_id, created_at) VALUES ('hall-b02b1', ?, ?, ?, '2026-01-01T00:00:00Z')",
            (SITE, TENANT, ORG),
        )
        conn.commit()
        assert showcase_listing_allowlist(conn, SITE, LOCALE, app_env="test") == {"list-1"}
        snapshot_before = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        assert len(verify_showcase_refs(conn, snapshot_before, showcase)) == 1
        manifest_digest = snapshot_before["manifestDigest"]

    app, client = _public_app(settings, tmp_path, showcase)
    # Legacy listing list-5 is published in the legacy source but absent from the unified manifest/ledger.
    showcase.put(_projection("work-5", "rev-5", digest=_digest("e"), grant_ref="grant-l5", title="作品五", summary="无授权投影"))
    public = client.get("/api/public/works", headers={"Host": PUBLIC_HOST})
    assert public.status_code == 200 and public.headers["cache-control"] == "no-store"
    assert [item["slug"] for item in public.json()["items"]] == ["work-one"]
    assert "作品二" not in public.text and "作品五" not in public.text
    detail = client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST})
    assert detail.status_code == 200
    assert detail.json()["title"] == "作品一"
    assert {"digest", "grant_ref", "grant_version", "work_id", "owner_product", "listingId", "authorSubjectId"}.isdisjoint(detail.json())
    head = client.head("/api/public/works/work-one", headers={"Host": PUBLIC_HOST})
    assert head.status_code == 200 and head.content == b"" and head.headers["cache-control"] == "no-store"
    assert client.get("/api/public/works/work-five", headers={"Host": PUBLIC_HOST}).status_code == 404
    profile = client.get("/api/public/profiles/profile-1", headers={"Host": PUBLIC_HOST})
    assert profile.status_code == 200 and [item["slug"] for item in profile.json()["works"]] == ["work-one"]
    org = client.get("/api/public/orgs/hall-b02b1/works", headers={"Host": PUBLIC_HOST})
    assert org.status_code == 200 and [item["slug"] for item in org.json()["items"]] == ["work-one"]
    sitemap = client.get("/sitemap.xml", headers={"Host": PUBLIC_HOST})
    assert sitemap.status_code == 200 and "/works/work-one" in sitemap.text and "/works" in sitemap.text
    assert "work-two" not in sitemap.text and "work-five" not in sitemap.text
    assert client.get("/api/public/pages", params={"route": "/"}, headers={"Host": PUBLIC_HOST}).status_code == 200
    assert client.get("/api/public/site", headers={"Host": PUBLIC_HOST}).status_code == 200

    # Release visibility/revocation changes fail closed across the snapshot and public routes.
    with closing(connect(target)) as conn:
        release_id = snapshot_before["manifest"]["showcaseRefs"][0]["releaseId"]
        for column, value in (("visible", 0), ("revoked", 1)):
            original = conn.execute(f"SELECT {column} FROM content_site_releases WHERE release_id = ?", (release_id,)).fetchone()[0]
            conn.execute(f"UPDATE content_site_releases SET {column} = ? WHERE release_id = ?", (value, release_id))
            conn.commit()
            with pytest.raises(ActivationInvalid, match="activation_manifest_invalid"):
                read_public_snapshot(conn, SITE, LOCALE, app_env="test")
            with pytest.raises(ActivationInvalid, match="activation_manifest_invalid"):
                showcase_listing_allowlist(conn, SITE, LOCALE, app_env="test")
            blocked = client.get("/api/public/works", headers={"Host": PUBLIC_HOST})
            assert blocked.status_code == 503 and blocked.headers["cache-control"] == "no-store"
            assert "作品一" not in blocked.text and "sha256:" not in blocked.text
            assert client.get("/api/public/pages", params={"route": "/"}, headers={"Host": PUBLIC_HOST}).status_code == 503
            conn.execute(f"UPDATE content_site_releases SET {column} = ? WHERE release_id = ?", (original, release_id))
            conn.commit()

    # Ledger edit-version binding is checked on every public read.
    with closing(connect(target)) as conn:
        run_id = snapshot_before["manifest"]["shadowRunId"]
        stable_key = snapshot_before["manifest"]["showcaseRefs"][0]["stableKey"]
        ledger = conn.execute(
            "SELECT provenance_json FROM shadow_import_items WHERE run_id = ? AND legacy_kind = 'showcase' AND stable_key = ?",
            (run_id, stable_key),
        ).fetchone()
        assert ledger is not None
        original_provenance = ledger["provenance_json"]
        provenance = json.loads(original_provenance)
        provenance["legacyKey"][3] = int(provenance["legacyKey"][3]) + 1
        conn.execute(
            "UPDATE shadow_import_items SET provenance_json = ? WHERE run_id = ? AND legacy_kind = 'showcase' AND stable_key = ?",
            (json.dumps(provenance, ensure_ascii=False), run_id, stable_key),
        )
        conn.commit()
        assert showcase_listing_allowlist(conn, SITE, LOCALE, app_env="test") == set()
        assert verify_showcase_refs(conn, snapshot_before, showcase) == []
        assert client.get("/api/public/works", headers={"Host": PUBLIC_HOST}).json()["items"] == []
        assert client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST}).status_code == 404
        conn.execute(
            "UPDATE shadow_import_items SET provenance_json = ? WHERE run_id = ? AND legacy_kind = 'showcase' AND stable_key = ?",
            (original_provenance, run_id, stable_key),
        )
        conn.commit()
        assert showcase_listing_allowlist(conn, SITE, LOCALE, app_env="test") == {"list-1"}

    # Safety withdrawal changes only the live withdrawal veto, not the pinned snapshot or other pages.
    with closing(connect(target)) as conn:
        listings = ShowcaseStore(conn)
        row = listings.get("list-1")
        with pytest.raises(ShowcaseConflict, match="stale listing"):
            listings.transition("list-1", expected_version=row["edit_version"] - 1, from_states={"published"}, to_state="withdrawn")
        withdrawn = listings.transition("list-1", expected_version=row["edit_version"], from_states={"published"}, to_state="withdrawn")
        assert withdrawn["state"] == "withdrawn" and withdrawn["edit_version"] == row["edit_version"] + 1
        replay = listings.transition("list-1", expected_version=row["edit_version"], from_states={"published"}, to_state="withdrawn")
        assert replay["edit_version"] == withdrawn["edit_version"]
        assert showcase_listing_allowlist(conn, SITE, LOCALE, app_env="test") == set()
        assert verify_showcase_refs(conn, snapshot_before, showcase) == []
        current = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        assert current["manifestDigest"] == manifest_digest and current["generation"] == snapshot_before["generation"]

    public = client.get("/api/public/works", headers={"Host": PUBLIC_HOST})
    assert public.status_code == 200 and public.json()["items"] == [] and "作品一" not in public.text
    assert client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST}).status_code == 404
    assert client.head("/api/public/works/work-one", headers={"Host": PUBLIC_HOST}).status_code == 404
    assert client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST}).headers.get("cache-control") == "no-store"
    profile = client.get("/api/public/profiles/profile-1", headers={"Host": PUBLIC_HOST})
    assert profile.status_code == 404 and "合成作者" not in profile.text
    org = client.get("/api/public/orgs/hall-b02b1/works", headers={"Host": PUBLIC_HOST})
    assert org.status_code == 200 and org.json()["items"] == []
    sitemap = client.get("/sitemap.xml", headers={"Host": PUBLIC_HOST})
    assert sitemap.status_code == 200 and "/works/work-one" not in sitemap.text and "/works" in sitemap.text
    page = client.get("/api/public/pages", params={"route": "/"}, headers={"Host": PUBLIC_HOST})
    assert page.status_code == 200 and page.json()["page"]["seo"]["title"] == "合成首页"
    assert client.get("/api/public/pages", params={"route": "/training/ai"}, headers={"Host": PUBLIC_HOST}).status_code == 200
    assert client.get("/api/public/site", headers={"Host": PUBLIC_HOST}).status_code == 200


def _setup_preview_fixture(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_PORTAL_R3_ISOLATION_MARKER", R3_ISOLATION_MARKER)
    monkeypatch.setenv("AI_PORTAL_R3_ALLOWED_ROOT", str(tmp_path))
    source = tmp_path / "legacy-source.sqlite"
    _make_source(source)
    with closing(connect(source)) as conn:
        conn.execute(
            "UPDATE showcase_listings SET preview_media_id = 'preview-1', preview_alt = '合成预览' WHERE listing_id = 'list-1'"
        )
        conn.execute(
            "INSERT INTO media_assets (site_id, asset_id, tenant_id, filename, mime, size, sha256, width, height, alt, source, license, "
            "approval_state, created_by, approved_by, approved_at, created_at, storage_path) VALUES "
            "(?, 'preview-1', ?, 'preview.png', 'image/png', 4, 'preview12345', 1, 1, '合成预览', 'upload', 'fixture', 'approved', "
            "'fixture', 'reviewer', '2026-01-01', '2026-01-01', 'media/preview-1.png')",
            (SITE, TENANT),
        )
        conn.commit()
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
    with closing(connect(target)) as conn:
        conn.execute(
            "INSERT INTO site_domains (host, site_id, verified_at, is_primary, surface, verification_state, tls_state) VALUES (?, ?, '2026-01-01T00:00:00Z', 1, 'public', 'verified', 'ready')",
            (PUBLIC_HOST, SITE),
        )
        conn.execute(
            "INSERT INTO site_domains (host, site_id, verified_at, is_primary, surface, verification_state, tls_state) VALUES (?, ?, '2026-01-01T00:00:00Z', 0, 'admin', 'verified', 'ready')",
            (ADMIN_HOST, SITE),
        )
        conn.commit()
    media_dir = appdata / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    (media_dir / "preview-1.png").write_bytes(b"png!")
    candidate = _prepare(target, tmp_path)
    approval = _review(target, candidate["candidateId"], candidate["digest"], tmp_path)
    _activate(target, candidate["candidateId"], candidate["digest"], approval["approvalRef"], tmp_path)
    return source, target, showcase, applied


def test_b02b1_06_source_revocation_views_and_preview_media_no_leak(settings, tmp_path, monkeypatch):
    _, target, showcase, _ = _setup_preview_fixture(tmp_path, monkeypatch)
    showcase.put_profile(
        PublicProfileProjection(slug="profile-1", display_name="合成作者", headline="合成主页", work_slugs=("work-one", "work-two"))
    )
    with closing(connect(target)) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO showcase_org_halls (slug, site_id, tenant_id, organization_id, created_at) VALUES ('hall-b02b1', ?, ?, ?, '2026-01-01T00:00:00Z')",
            (SITE, TENANT, ORG),
        )
        conn.commit()
        snapshot = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        assert len(verify_showcase_refs(conn, snapshot, showcase)) == 1

    app, client = _public_app(settings, tmp_path, showcase)
    detail = client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST})
    assert detail.status_code == 200 and detail.json()["preview"]["media_id"] == "preview-1"
    assert client.get("/media/preview-1", headers={"Host": PUBLIC_HOST}).status_code == 200

    def assert_hidden(expect_unavailable: bool):
        works = client.get("/api/public/works", headers={"Host": PUBLIC_HOST})
        detail = client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST})
        head = client.head("/api/public/works/work-one", headers={"Host": PUBLIC_HOST})
        profile = client.get("/api/public/profiles/profile-1", headers={"Host": PUBLIC_HOST})
        org = client.get("/api/public/orgs/hall-b02b1/works", headers={"Host": PUBLIC_HOST})
        media = client.get("/media/preview-1", headers={"Host": PUBLIC_HOST})
        sitemap = client.get("/sitemap.xml", headers={"Host": PUBLIC_HOST})
        if expect_unavailable:
            for response in (works, detail, head, profile, org, media):
                assert response.status_code == 503, response.status_code
                assert "作品一" not in response.text and "sha256:" not in response.text
            assert sitemap.status_code == 200 and "/works/work-one" not in sitemap.text
        else:
            assert works.status_code == 200 and works.json()["items"] == [] and "作品一" not in works.text
            assert detail.status_code == 404 and head.status_code == 404
            assert profile.status_code == 404 and "合成作者" not in profile.text
            assert org.status_code == 200 and org.json()["items"] == []
            assert media.status_code == 404
            assert sitemap.status_code == 200 and "/works/work-one" not in sitemap.text
        assert client.get("/api/public/pages", params={"route": "/"}, headers={"Host": PUBLIC_HOST}).status_code == 200

    base = dict(
        work_id="work-1", revision_id="rev-1", digest=_digest("a"), grant_ref="grant-l1", title="作品一", summary="合成作品摘要"
    )
    visible_projection = _projection(**base)
    showcase.put(dataclasses.replace(visible_projection, grant_state="revoked"))
    assert_hidden(False)
    for overrides in (
        {"grant_version": 0},
        {"digest": _digest("f")},
        {"minor": True},
        {"team_consents_complete": False},
        {"review_kind": "self_upload"},
    ):
        showcase.put(dataclasses.replace(visible_projection, **overrides))
        assert_hidden(False)
    showcase.put(visible_projection)
    assert client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST}).status_code == 200
    assert client.get("/media/preview-1", headers={"Host": PUBLIC_HOST}).status_code == 200

    showcase.unavailable = True
    assert_hidden(True)
    showcase.unavailable = False
    showcase.put(visible_projection)
    assert client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST}).status_code == 200
    assert client.get("/media/preview-1", headers={"Host": PUBLIC_HOST}).status_code == 200


def _seed_showcase_source() -> MemoryShowcaseSource:
    memory = MemoryShowcaseSource()
    memory.put(_proj("work-a1", tenant_ref="demo-tenant-a", contributor="user-alice", label="a1", title="Alice 作品一"))
    memory.put(_proj("work-a2", tenant_ref="demo-tenant-a", contributor="user-alice", label="a2", title="Alice 作品二"))
    memory.put(_proj("work-a3", tenant_ref="demo-tenant-a", contributor="user-alice", label="a3", title="Alice 作品三"))
    memory.put(_proj("work-a4", tenant_ref="demo-tenant-a", contributor="user-alice", label="a4", title="Alice 作品四"))
    memory.put(_proj("work-a5", tenant_ref="demo-tenant-a", contributor="user-alice", label="a5", title="Alice 草稿五"))
    memory.put(_proj("work-a6", tenant_ref="demo-tenant-a", contributor="user-alice", label="a6", title="Alice 作品六"))
    memory.put(_proj("work-admin", tenant_ref="demo-tenant-a", contributor="user-tenant-admin", label="admin", title="Admin 作品"))
    memory.put(_proj("work-b1", tenant_ref="demo-tenant-b", contributor="user-bob", label="b1", title="Bob 作品"))
    return memory


def _create_listing(client, session_id, csrf, site_id, work_id, slug, *, revision_id=None, headers=None, with_csrf=True):
    body = {"siteId": site_id, "workId": work_id, "revisionId": revision_id or f"rev-{work_id}", "slug": slug}
    request_headers = dict(headers or {})
    if with_csrf:
        request_headers["X-CSRF-Token"] = csrf
    return client.post("/api/workspace/works", cookies={SESSION_COOKIE: session_id}, headers=request_headers, json=body)


def _submit(client, session_id, csrf, listing_id, version):
    return client.post(
        f"/api/workspace/works/{listing_id}/submit",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": version},
    )


def _review_publish(client, session_id, csrf, listing_id, version):
    approved = client.post(
        f"/api/admin/works/{listing_id}/approve",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": version},
    )
    assert approved.status_code == 200, approved.text
    published = client.post(
        f"/api/admin/works/{listing_id}/publish",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": approved.json()["editVersion"]},
    )
    assert published.status_code == 200, published.text
    return published.json()


def _publish_listing(client, author_session, author_csrf, reviewer_client, reviewer_session, reviewer_csrf, listing):
    submitted = _submit(client, author_session, author_csrf, listing["listingId"], listing["editVersion"])
    assert submitted.status_code == 200, submitted.text
    return _review_publish(reviewer_client, reviewer_session, reviewer_csrf, listing["listingId"], submitted.json()["editVersion"])


def _withdraw(client, session_id, csrf, listing_id, version, *, admin=False, with_csrf=True):
    headers = {"X-CSRF-Token": csrf} if with_csrf else {}
    path = f"/api/admin/works/{listing_id}/withdraw" if admin else f"/api/workspace/works/{listing_id}/withdraw"
    return client.post(
        path,
        cookies={SESSION_COOKIE: session_id},
        headers=headers,
        json={"expectedEditVersion": version, "reason": "safety withdrawal" if admin else ""},
    )


def test_b02b1_03_04_http_workspace_scope_and_safety_withdrawal(settings, tmp_path):
    memory = _seed_showcase_source()
    showcase_settings = dataclasses.replace(settings, showcase_enabled=True)
    alice_app, alice, *_ = bind_session(showcase_settings, "alice")
    alice_app.state.showcase_source = memory
    alice_client = TestClient(alice_app, raise_server_exceptions=False)
    alice_csrf = csrf_token(alice_app, alice)

    created1 = _create_listing(alice_client, alice, alice_csrf, "corporate", "work-a1", "alice-work-one")
    assert created1.status_code == 200, created1.text
    missing_csrf = _create_listing(alice_client, alice, alice_csrf, "corporate", "work-a2", "alice-work-two", with_csrf=False)
    assert missing_csrf.status_code == 403
    created2 = _create_listing(alice_client, alice, alice_csrf, "corporate", "work-a2", "alice-work-two")
    assert created2.status_code == 200, created2.text
    # Same tenant but another organization's site cannot be targeted by workspace create.
    other_org_site = _create_listing(alice_client, alice, alice_csrf, "lab", "work-a3", "alice-lab-work")
    assert other_org_site.status_code == 403
    other_tenant_site = _create_listing(alice_client, alice, alice_csrf, "education", "work-a3", "alice-edu-work")
    assert other_tenant_site.status_code == 403

    bob_app, bob, *_ = bind_session(showcase_settings, "bob")
    bob_app.state.showcase_source = memory
    bob_client = TestClient(bob_app, raise_server_exceptions=False)
    bob_csrf = csrf_token(bob_app, bob)
    bob_listing = _create_listing(bob_client, bob, bob_csrf, "education", "work-b1", "bob-work-one", headers=EDU_SEED)
    assert bob_listing.status_code in {200, 404}, bob_listing.text
    # Resolve host binding: workspace session host is testserver; use its own binding and site scope.
    if bob_listing.status_code == 404:
        bob_listing = _create_listing(bob_client, bob, bob_csrf, "education", "work-b1", "bob-work-one")
    assert bob_listing.status_code == 200, bob_listing.text
    assert _create_listing(bob_client, bob, bob_csrf, "corporate", "work-b1", "bob-cross-tenant").status_code == 403

    # Same tenant, explicit organization switch: tenantadmin can create only in the active organization's site.
    admin_org_a_app, admin_org_a, *_ = bind_session(showcase_settings, "tenantadmin", organization_id="org-a")
    admin_org_a_app.state.showcase_source = memory
    admin_org_a_client = TestClient(admin_org_a_app, raise_server_exceptions=False)
    admin_org_a_csrf = csrf_token(admin_org_a_app, admin_org_a)
    assert _create_listing(admin_org_a_client, admin_org_a, admin_org_a_csrf, "lab", "work-admin", "admin-lab-denied").status_code == 403
    admin_corp = _create_listing(admin_org_a_client, admin_org_a, admin_org_a_csrf, "corporate", "work-admin", "admin-corp-work")
    assert admin_corp.status_code == 200
    admin_org_lab_app, admin_org_lab, *_ = bind_session(showcase_settings, "tenantadmin", organization_id="org-a-lab")
    admin_org_lab_app.state.showcase_source = memory
    admin_org_lab_client = TestClient(admin_org_lab_app, raise_server_exceptions=False)
    lab_csrf = csrf_token(admin_org_lab_app, admin_org_lab)
    assert _create_listing(admin_org_lab_client, admin_org_lab, lab_csrf, "lab", "work-admin", "admin-lab-work").status_code == 200

    # Create drafts and published rows used by the withdrawal / unified fence checks.
    alice3 = _create_listing(alice_client, alice, alice_csrf, "corporate", "work-a3", "alice-work-three")
    alice4 = _create_listing(alice_client, alice, alice_csrf, "corporate", "work-a4", "alice-work-four")
    alice5 = _create_listing(alice_client, alice, alice_csrf, "corporate", "work-a5", "alice-work-five")
    alice6 = _create_listing(alice_client, alice, alice_csrf, "corporate", "work-a6", "alice-work-six")
    assert all(r.status_code == 200 for r in (alice3, alice4, alice5, alice6))

    reviewer_app, reviewer, *_ = bind_session(showcase_settings, "reviewer")
    reviewer_app.state.showcase_source = memory
    reviewer_client = TestClient(reviewer_app, raise_server_exceptions=False)
    reviewer_csrf = csrf_token(reviewer_app, reviewer)
    published1 = _publish_listing(alice_client, alice, alice_csrf, reviewer_client, reviewer, reviewer_csrf, created1.json())
    published2 = _publish_listing(alice_client, alice, alice_csrf, reviewer_client, reviewer, reviewer_csrf, created2.json())
    admin_published = _publish_listing(
        admin_org_a_client, admin_org_a, admin_org_a_csrf, reviewer_client, reviewer, reviewer_csrf, admin_corp.json()
    )
    # The original author may withdraw after switching to another organization in the same tenant.
    switched_org_withdraw = _withdraw(
        admin_org_lab_client, admin_org_lab, lab_csrf, admin_published["listingId"], admin_published["editVersion"]
    )
    assert switched_org_withdraw.status_code == 200 and switched_org_withdraw.json()["state"] == "withdrawn"
    published3 = _publish_listing(alice_client, alice, alice_csrf, reviewer_client, reviewer, reviewer_csrf, alice3.json())
    published4 = _publish_listing(alice_client, alice, alice_csrf, reviewer_client, reviewer, reviewer_csrf, alice4.json())
    published6 = _publish_listing(alice_client, alice, alice_csrf, reviewer_client, reviewer, reviewer_csrf, alice6.json())

    # CSRF, author and role permissions still gate safety withdrawal.
    assert _withdraw(alice_client, alice, alice_csrf, published1["listingId"], published1["editVersion"], with_csrf=False).status_code == 403
    assert _withdraw(bob_client, bob, bob_csrf, published1["listingId"], published1["editVersion"]).status_code == 403
    assert _withdraw(reviewer_client, reviewer, reviewer_csrf, published1["listingId"], published1["editVersion"]).status_code == 403
    editor_app, editor, *_ = bind_session(showcase_settings, "editor")
    editor_app.state.showcase_source = memory
    editor_client = TestClient(editor_app, raise_server_exceptions=False)
    editor_csrf = csrf_token(editor_app, editor)
    assert _withdraw(editor_client, editor, editor_csrf, published1["listingId"], published1["editVersion"], admin=True).status_code == 403

    stale = _withdraw(alice_client, alice, alice_csrf, published1["listingId"], published1["editVersion"] - 1)
    assert stale.status_code == 409
    withdrawn = _withdraw(alice_client, alice, alice_csrf, published1["listingId"], published1["editVersion"])
    assert withdrawn.status_code == 200 and withdrawn.json()["state"] == "withdrawn"
    assert withdrawn.json()["editVersion"] == published1["editVersion"] + 1
    replay = _withdraw(alice_client, alice, alice_csrf, published1["listingId"], published1["editVersion"])
    assert replay.status_code == 200 and replay.json()["editVersion"] == withdrawn.json()["editVersion"]

    # Feature flag off and source unavailable do not block safety withdrawal.
    off_settings = dataclasses.replace(settings, showcase_enabled=False)
    off_app, alice_off, *_ = bind_session(off_settings, "alice")
    off_app.state.showcase_source = memory
    off_client = TestClient(off_app, raise_server_exceptions=False)
    off_csrf = csrf_token(off_app, alice_off)
    off_withdraw = _withdraw(off_client, alice_off, off_csrf, published2["listingId"], published2["editVersion"])
    assert off_withdraw.status_code == 200 and off_withdraw.json()["state"] == "withdrawn"
    memory.unavailable = True
    unavailable_withdraw = _withdraw(alice_client, alice, alice_csrf, published3["listingId"], published3["editVersion"])
    assert unavailable_withdraw.status_code == 200 and unavailable_withdraw.json()["state"] == "withdrawn"
    memory.unavailable = False

    # A unified root freezes ordinary writes site-wide, while safety withdrawal and another site remain usable.
    with closing(connect(showcase_settings.portal_db)) as conn:
        conn.execute(
            "INSERT INTO site_activation_roots (scope_key, site_id, tenant_id, organization_id, locale, writer_mode, generation, activation_id, manifest_digest, updated_at) "
            "VALUES ('demo-tenant-a:org-a|corporate|zh-CN', 'corporate', 'demo-tenant-a', 'org-a', 'zh-CN', 'ISOLATED_UNIFIED', 1, NULL, NULL, '2026-01-01T00:00:00Z')"
        )
        conn.commit()
    blocked_create = _create_listing(alice_client, alice, alice_csrf, "corporate", "work-a5", "alice-work-seven")
    assert blocked_create.status_code == 409 and blocked_create.json()["detail"] == "legacy_writer_disabled_in_unified_mode"
    blocked_submit = _submit(alice_client, alice, alice_csrf, alice5.json()["listingId"], alice5.json()["editVersion"])
    assert blocked_submit.status_code == 409
    blocked_admin = reviewer_client.post(
        f"/api/admin/works/{published6['listingId']}/withdraw",
        cookies={SESSION_COOKIE: reviewer},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"expectedEditVersion": published6["editVersion"], "reason": "safety"},
    )
    # Withdrawal itself is allowed even under unified authority.
    assert blocked_admin.status_code == 200 and blocked_admin.json()["state"] == "withdrawn"
    bob_after = _create_listing(bob_client, bob, bob_csrf, "education", "work-b1", "bob-work-two")
    assert bob_after.status_code == 200, bob_after.text

    # Audit failure rolls back withdrawal atomically; retry succeeds and audit holds no sensitive fields.
    with closing(connect(showcase_settings.portal_db)) as conn:
        conn.execute("CREATE TRIGGER test_fail_audit BEFORE INSERT ON audit_events BEGIN SELECT RAISE(ABORT, 'audit_failed'); END")
        conn.commit()
        audit_before = conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
        row_before = conn.execute("SELECT state, edit_version FROM showcase_listings WHERE listing_id = ?", (published4["listingId"],)).fetchone()
    failed = _withdraw(reviewer_client, reviewer, reviewer_csrf, published4["listingId"], published4["editVersion"], admin=True)
    assert failed.status_code >= 500
    with closing(connect(showcase_settings.portal_db)) as conn:
        conn.execute("DROP TRIGGER test_fail_audit")
        conn.commit()
        assert conn.execute("SELECT state, edit_version FROM showcase_listings WHERE listing_id = ?", (published4["listingId"],)).fetchone()[:] == tuple(row_before)
        assert conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == audit_before
    retried = _withdraw(reviewer_client, reviewer, reviewer_csrf, published4["listingId"], published4["editVersion"], admin=True)
    assert retried.status_code == 200 and retried.json()["state"] == "withdrawn"
    with closing(connect(showcase_settings.portal_db)) as conn:
        audit = conn.execute(
            "SELECT actor, tenant_id, resource, action, detail FROM audit_events WHERE action LIKE 'showcase_withdraw%' AND resource = ? ORDER BY rowid DESC LIMIT 1",
            (published4["listingId"],),
        ).fetchone()
        assert audit is not None
        assert audit["action"] in {"showcase_withdraw", "showcase_withdrawn"}
        assert audit["resource"] == published4["listingId"] and audit["detail"] is None
        audit_blob = json.dumps(dict(audit), ensure_ascii=False)
        for secret in (published4["digest"], published4["grantRef"], published4["workId"], "PortalDemo", "token"):
            assert secret not in audit_blob


def test_b02b1_08_activation_lock_and_withdrawal_race_no_resurrection(tmp_path, monkeypatch):
    _, target, showcase, _ = _setup_target(tmp_path, monkeypatch)
    prepared = _prepare(target, tmp_path)
    approval = _review(target, prepared["candidateId"], prepared["digest"], tmp_path)
    owner = sqlite3.connect(target, timeout=0)
    owner.row_factory = sqlite3.Row
    contender = sqlite3.connect(target, timeout=0)
    contender.row_factory = sqlite3.Row
    try:
        owner.execute("BEGIN IMMEDIATE")
        owner.execute(
            "INSERT INTO site_activation_roots (scope_key, site_id, tenant_id, organization_id, locale, writer_mode, generation, activation_id, manifest_digest, updated_at) "
            "VALUES ('t:o|a|zh-CN', ?, ?, ?, ?, 'ISOLATED_UNIFIED', 1, NULL, NULL, '2026-01-01T00:00:00Z')",
            (SITE, TENANT, ORG, LOCALE),
        )
        listings_contender = ShowcaseStore(contender)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            listings_contender.create_draft(
                site_id=SITE, tenant_id=TENANT, organization_id=ORG, slug="locked-new",
                projection=_projection("work-locked", "rev-locked", digest=_digest("f"), grant_ref="grant-locked", title="锁定作品", summary="合成"),
                author_subject_id="sub", created_by="sub",
            )
        contender.rollback()
        owner.rollback()
    finally:
        owner.close()
        contender.close()

    # Old legacy write commits first: the stale candidate is rejected by source drift and cannot activate.
    with closing(connect(target)) as conn:
        listings = ShowcaseStore(conn)
        listings.transition("list-1", expected_version=3, from_states={"published"}, to_state="withdrawn")
    with pytest.raises(ActivationConflict) as exc:
        _activate(target, prepared["candidateId"], prepared["digest"], approval["approvalRef"], tmp_path, key="drift-activation")
    assert exc.value.code == "source_drift"
    with closing(connect(target)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM site_activations").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM site_activation_roots").fetchone()[0] == 0
        assert conn.execute("SELECT state FROM showcase_listings WHERE listing_id = 'list-1'").fetchone()[0] == "withdrawn"

    # Fresh activated fixture: withdrawal after preparing the next candidate cannot resurrect via activation.
    sub = tmp_path / "race"
    sub.mkdir()
    _, target2, showcase2, _, _, _ = _activate_fixture(sub, monkeypatch)
    with closing(connect(target2)) as conn:
        snapshot_before = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        assert len(verify_showcase_refs(conn, snapshot_before, showcase2)) == 1
    next_candidate = _prepare(target2, sub, expected_generation=1, actor="editor-next")
    next_approval = _review(target2, next_candidate["candidateId"], next_candidate["digest"], sub)
    with closing(connect(target2)) as conn:
        ShowcaseStore(conn).transition("list-1", expected_version=3, from_states={"published"}, to_state="withdrawn")
    with pytest.raises(ActivationConflict) as exc:
        _activate(
            target2, next_candidate["candidateId"], next_candidate["digest"], next_approval["approvalRef"], sub,
            expected_generation=1, key="withdraw-race", actor="admin-next",
        )
    assert exc.value.code == "source_drift"
    with closing(connect(target2)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM site_activations").fetchone()[0] == 1
        root = conn.execute("SELECT generation, writer_mode FROM site_activation_roots").fetchone()
        assert root["generation"] == 1 and root["writer_mode"] == "ISOLATED_UNIFIED"
        assert showcase_listing_allowlist(conn, SITE, LOCALE, app_env="test") == set()
        assert verify_showcase_refs(conn, snapshot_before, showcase2) == []

        rolled = rollback_activation(
            target2, site_id=SITE, locale=LOCALE, prior_activation_id="LEGACY", expected_generation=1,
            reason="post-withdraw legacy rollback", idempotency_key="b02b1-rollback-legacy", actor="admin-next",
            allowed_root=sub, isolation_marker=R3_ISOLATION_MARKER, app_env="test",
        )
        assert rolled["state"] == "LEGACY" and rolled["generation"] == 2
        assert showcase_listing_allowlist(conn, SITE, LOCALE, app_env="test") is None
        assert verify_showcase_refs(conn, snapshot_before, showcase2) == []
        for statement in (
            "UPDATE showcase_listings SET state = 'published' WHERE listing_id = 'list-1'",
            "DELETE FROM showcase_listings WHERE listing_id = 'list-1'",
            "INSERT OR REPLACE INTO showcase_listings (listing_id, site_id, tenant_id, organization_id, slug, state, title, summary, category, owner_product, work_id, revision_id, digest, grant_ref, grant_version, author_subject_id, public_profile_slug, institution_display_name, review_kind, preview_media_id, preview_alt, creators_json, featured, sort_order, edit_version, review_note, created_by, created_at, updated_at, published_at) VALUES ('list-1', ?, ?, ?, 'work-one', 'published', '作品一', '合成作品摘要', 'software', 'ai-course', 'work-1', 'rev-1', ?, 'grant-l1', 1, 'secret-author-1', 'profile-1', '合成学院', 'teacher_review', NULL, '作品预览', '[]', 0, 0, 1, NULL, 'fixture-author', '2026-01-01T00:00:00Z', '2026-02-02T00:00:00Z', '2026-02-02T00:00:00Z')",
        ):
            args = (SITE, TENANT, ORG, _digest("a")) if "VALUES ('list-1'" in statement else ()
            with pytest.raises(sqlite3.IntegrityError, match="showcase_writer_disabled_or_withdrawn"):
                conn.execute(statement, args)
            conn.rollback()
        listings = ShowcaseStore(conn)
        with pytest.raises(ShowcaseConflict, match="invalid transition"):
            listings.transition("list-1", expected_version=4, from_states={"published"}, to_state="published")
        with pytest.raises(ShowcaseConflict, match="withdrawn listing cannot be recreated"):
            listings.create_draft(
                site_id=SITE, tenant_id=TENANT, organization_id=ORG, slug="recreate-one",
                projection=_projection("work-1", "rev-1", digest=_digest("a"), grant_ref="grant-l1", title="作品一", summary="合成作品摘要"),
                author_subject_id="secret-author-1", created_by="fixture-author",
            )
        other_site = listings.create_draft(
            site_id="site-b", tenant_id=TENANT, organization_id=ORG, slug="site-b-after-rollback",
            projection=_projection("work-other", "rev-other", digest=_digest("f"), grant_ref="grant-other", title="其他站作品", summary="合成"),
            author_subject_id="sub-other", created_by="sub-other",
        )
        assert other_site["state"] == "draft"
