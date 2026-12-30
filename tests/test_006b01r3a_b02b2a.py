"""Contract regressions for the patched Portal source adapter; no real network."""
from collections import Counter
from dataclasses import replace
from unittest.mock import patch
import unittest

from ai_portal.showcase_source import (
    HttpShowcaseSource, MemoryShowcaseSource, SourceDenied, SourceUnavailable,
    assert_showcase_grant, projection_from_payload,
)

IDENTITY = dict(owner_product="ai-course", work_id="synthetic-work", revision_id="r1")
def payload(**kw):
    return dict(**IDENTITY, digest="sha256:"+"a"*64, grant_ref="synthetic-grant",
                grant_purpose="public_showcase", grant_state="granted",
                grant_version=4, tenant_ref="tenant-a", title="Synthetic",
                summary="Fixture", category="software", creators=[],
                contributor_subject_ids=["synthetic-sub"], review_kind="teacher_review",
                adult=True, minor=False, age_verified=True, team_consents_complete=True) | kw

def parse(data):
    return projection_from_payload(data, **IDENTITY)

def check(p, pinned=4):
    assert_showcase_grant(p, purpose="public_showcase", digest="sha256:"+"a"*64,
                          grant_ref="synthetic-grant", grant_version=pinned)

class StrictSourceContract(unittest.TestCase):
    def test_valid(self):
        check(parse(payload()))

    def test_wrong_type_auth_flags(self):
        for name in ("adult","minor","age_verified","team_consents_complete"):
            for bad in ("false","true",0,1,None,[],{}):
                with self.subTest(name=name,bad=bad), self.assertRaises(SourceDenied):
                    parse(payload(**{name:bad}))
            malformed=payload();del malformed[name]
            with self.assertRaises(SourceDenied): parse(malformed)

    def test_strict_grant_version(self):
        for bad in (True,False,0,-1,4.0,"4",None,2**63):
            with self.subTest(bad=bad), self.assertRaises(SourceDenied):
                parse(payload(grant_version=bad))
        for ver in (3,5):
            with self.assertRaises(SourceDenied): check(parse(payload(grant_version=ver)))

    def test_echoes_and_required_fields(self):
        for field in ("owner_product","work_id","revision_id","tenant_ref","grant_ref","review_kind"):
            for bad in ("",None,42):
                with self.subTest(field=field,bad=bad), self.assertRaises(SourceDenied):
                    parse(payload(**{field:bad}))
            missing=payload();del missing[field]
            with self.assertRaises(SourceDenied): parse(missing)
        for field in IDENTITY:
            with self.assertRaises(SourceDenied): parse(payload(**{field:"forged"}))

    def test_minor_and_revocation_fail_closed(self):
        for data in (dict(minor=True),dict(adult=False),dict(age_verified=False),
                     dict(team_consents_complete=False),dict(grant_state="revoked"),
                     dict(review_kind="unreviewed"),dict(grant_purpose="commercial")):
            with self.subTest(data=data),self.assertRaises(SourceDenied): check(parse(payload(**data)))

    def test_memory_source_eligibility_not_granted(self):
        m=MemoryShowcaseSource()
        p=parse(payload())
        for row in (replace(p,grant_state="revoked"),replace(p,review_kind="unreviewed")):
            m.put(row); self.assertEqual(m.list_eligible(subject_id="synthetic-sub",tenant_id="tenant-a",organization_id="org-a"),[])
        m.put(p); self.assertEqual(len(m.list_eligible(subject_id="synthetic-sub",tenant_id="tenant-a",organization_id="org-a")),1)

    def test_http_resolve_purpose_and_identity(self):
        h=HttpShowcaseSource(course_base="http://localhost:1",career_base="http://localhost:2",service_token="test")
        for data in (payload(work_id="other"),payload(grant_purpose="private_portfolio")):
            with patch.object(h,"_get",return_value=data),self.assertRaises(SourceDenied):
                h.resolve_publishable(**IDENTITY,purpose="public_showcase")
        with patch.object(h,"_get",return_value=payload()):
            check(h.resolve_publishable(**IDENTITY,purpose="public_showcase"))

    def test_http_eligible_and_profile(self):
        h=HttpShowcaseSource(course_base="http://localhost:1",career_base="http://localhost:2",service_token="test")
        page={"items":[payload(grant_state="revoked"),payload(tenant_ref="tenant-b"),payload()]}
        with patch.object(h,"_get",return_value=page):
            self.assertEqual(len(h.list_eligible(subject_id="synthetic-sub",tenant_id="tenant-a",organization_id="org-a")),1)
        for data in ({"slug":"foreign"},{"display_name":"missing slug"}):
            with patch.object(h,"_get",return_value=data),self.assertRaises(SourceDenied): h.get_public_profile("synthetic")
        with patch.object(h,"_get",return_value={"slug":"synthetic","display_name":"Synthetic"}):
            self.assertEqual(h.get_public_profile("synthetic").slug,"synthetic")

if __name__=="__main__":
    unittest.main()


# ---- Product-level B02B2A gate regressions (fixture only, no real upstream/network) ----
import dataclasses
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.db import apply_migrations, connect
from ai_portal.portal_app import SESSION_COOKIE
from ai_portal.showcase_source import PublicProfileProjection
from ai_portal.unified_activation import read_public_snapshot, verify_showcase_refs
from tests.helpers import bind_session, csrf_token
from tests.test_006b01r2a_shadow import LOCALE, ORG, SITE, TENANT
from tests.test_006b01r3a_b02b1 import _public_app, _setup_preview_fixture, PUBLIC_HOST


def _product_payload(work_id="work-t", revision_id="rev-t", **kw):
    data = payload(work_id=work_id, revision_id=revision_id)
    data.update(kw)
    return data


def test_b02b2a_a01_ddl_baseline_unchanged(tmp_path):
    with closing(connect(tmp_path / "baseline.sqlite")) as conn:
        apply_migrations(conn, kind="portal")
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 23
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name LIKE 'r3a_%'").fetchone()[0] == 14
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0] == 40
    migrations = sorted(path.name for path in (Path(__file__).resolve().parents[1] / "src/ai_portal/migrations").glob("*_portal.sql"))
    assert len(migrations) == 23 and migrations[-1] == "023_portal.sql"


def test_b02b2a_a03_a04_a08_public_strict_tenant_identity_and_pinned_version(settings, tmp_path, monkeypatch):
    _, target, showcase, _ = _setup_preview_fixture(tmp_path, monkeypatch)
    showcase.put_profile(PublicProfileProjection(slug="profile-1", display_name="合成作者", headline="合成主页", work_slugs=("work-one",)))
    with closing(connect(target)) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO showcase_org_halls (slug, site_id, tenant_id, organization_id, created_at) VALUES ('hall-b02b2a', ?, ?, ?, '2026-01-01T00:00:00Z')",
            (SITE, TENANT, ORG),
        )
        conn.commit()
        snapshot = read_public_snapshot(conn, SITE, LOCALE, app_env="test")
        assert len(verify_showcase_refs(conn, snapshot, showcase)) == 1
    app, client = _public_app(settings, tmp_path, showcase)
    visible = showcase.works[("ai-course", "work-1", "rev-1")]
    assert client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST}).status_code == 200
    assert client.get("/api/public/works", headers={"Host": PUBLIC_HOST}).json()["items"][0]["slug"] == "work-one"
    assert "/works/work-one" in client.get("/sitemap.xml", headers={"Host": PUBLIC_HOST}).text
    assert client.get("/media/preview-1", headers={"Host": PUBLIC_HOST}).status_code == 200

    def assert_hidden(label):
        works = client.get("/api/public/works", headers={"Host": PUBLIC_HOST})
        detail = client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST})
        profile = client.get("/api/public/profiles/profile-1", headers={"Host": PUBLIC_HOST})
        org = client.get("/api/public/orgs/hall-b02b2a/works", headers={"Host": PUBLIC_HOST})
        media = client.get("/media/preview-1", headers={"Host": PUBLIC_HOST})
        sitemap = client.get("/sitemap.xml", headers={"Host": PUBLIC_HOST})
        assert works.status_code == 200 and works.json()["items"] == [], label
        assert "作品一" not in works.text and "sha256:" not in works.text, label
        assert detail.status_code == 404 and "作品一" not in detail.text, label
        assert profile.status_code == 404 and "合成作者" not in profile.text, label
        assert org.status_code == 200 and org.json()["items"] == [], label
        assert media.status_code == 404 and media.headers.get("cache-control") == "no-store", label
        assert sitemap.status_code == 200 and "/works/work-one" not in sitemap.text and "作品一" not in sitemap.text, label
        with closing(connect(target)) as conn:
            assert verify_showcase_refs(conn, snapshot, showcase) == [], label
        assert client.get("/api/public/pages", params={"route": "/"}, headers={"Host": PUBLIC_HOST}).status_code == 200, label

    for variant in (
        dataclasses.replace(visible, tenant_ref="other-tenant"),
        dataclasses.replace(visible, owner_product="other-product"),
        dataclasses.replace(visible, grant_version=2),
        dataclasses.replace(visible, grant_version=0),
        dataclasses.replace(visible, review_kind="unreviewed"),
        dataclasses.replace(visible, minor=True),
        dataclasses.replace(visible, adult=False),
        dataclasses.replace(visible, age_verified=False),
        dataclasses.replace(visible, team_consents_complete=False),
    ):
        showcase.put(variant)
        assert_hidden(f"variant-{variant}")
    showcase.put(visible)
    assert client.get("/api/public/works/work-one", headers={"Host": PUBLIC_HOST}).status_code == 200
    assert client.get("/media/preview-1", headers={"Host": PUBLIC_HOST}).status_code == 200

    # Workspace create path also requires exact tenant_ref and valid identity.
    showcase_settings = dataclasses.replace(settings, showcase_enabled=True)
    alice_app, alice, *_ = bind_session(showcase_settings, "alice")
    alice_client = TestClient(alice_app, raise_server_exceptions=False)
    alice_csrf = csrf_token(alice_app, alice)
    base = projection_from_payload(
        _product_payload(
            contributor_subject_ids=["user-alice"],
            tenant_ref="demo-tenant-a",
        ),
        owner_product="ai-course",
        work_id="work-t",
        revision_id="rev-t",
    )
    for bad in (
        dataclasses.replace(base, tenant_ref="demo-tenant-b"),
        dataclasses.replace(base, tenant_ref=""),
        dataclasses.replace(base, owner_product="other-product"),
    ):
        memory = MemoryShowcaseSource()
        memory.put(bad)
        alice_app.state.showcase_source = memory
        response = alice_client.post(
            "/api/workspace/works",
            cookies={SESSION_COOKIE: alice},
            headers={"X-CSRF-Token": alice_csrf},
            json={"siteId": "corporate", "workId": "work-t", "revisionId": "rev-t", "slug": "strict-create"},
        )
        assert response.status_code == 403, response.text
        assert "作品一" not in response.text and "sha256:" not in response.text


def test_b02b2a_a06_eligible_rejects_malformed_contract_and_bounds_cursor(monkeypatch):
    source = HttpShowcaseSource(course_base="http://localhost:1", career_base="", service_token="test")
    calls = []

    def fake_get(*args, **kwargs):
        calls.append(args[2] if len(args) > 2 else kwargs)
        return {"items": [payload()], "next_cursor": None}

    with patch.object(source, "_get", side_effect=fake_get):
        items = source.list_eligible(subject_id="synthetic-sub", tenant_id="tenant-a", organization_id="org-a", issuer="https://issuer.example")
    assert len(items) == 1
    params = calls[0]
    assert params["issuer"] == "https://issuer.example" and params["sub"] == "synthetic-sub"
    assert params["tenant_id"] == "tenant-a" and params["organization_id"] == "org-a"
    assert params["limit"] == "50" and "cursor" not in params

    for bad in (
        payload(adult="false"),
        payload(minor=0),
        payload(age_verified=1),
        payload(team_consents_complete=None),
        payload(grant_version="4"),
        payload(work_id=123),
        payload(revision_id=None),
    ):
        with patch.object(source, "_get", return_value={"items": [bad]}):
            with pytest.raises(SourceUnavailable):
                source.list_eligible(subject_id="synthetic-sub", tenant_id="tenant-a", organization_id="org-a")

    with patch.object(source, "_get", return_value={"items": [payload(tenant_ref="tenant-b"), payload(grant_state="revoked"), payload()]}):
        assert len(source.list_eligible(subject_id="synthetic-sub", tenant_id="tenant-a", organization_id="org-a")) == 1

    responses = [
        {"items": [payload(work_id="w1")], "next_cursor": "c2"},
        {"items": [payload(work_id="w2")], "next_cursor": "c2"},
    ]
    with patch.object(source, "_get", side_effect=responses):
        with pytest.raises(SourceUnavailable, match="cursor loop"):
            source.list_eligible(subject_id="synthetic-sub", tenant_id="tenant-a", organization_id="org-a")

    with patch.object(source, "_get", return_value={"items": [], "next_cursor": 123}):
        with pytest.raises(SourceUnavailable, match="cursor invalid"):
            source.list_eligible(subject_id="synthetic-sub", tenant_id="tenant-a", organization_id="org-a")

    pages = [{"items": [payload(work_id=f"w{i}")], "next_cursor": f"c{i}"} for i in range(4)]
    with patch.object(source, "_get", side_effect=pages) as mocked:
        bounded = source.list_eligible(subject_id="synthetic-sub", tenant_id="tenant-a", organization_id="org-a")
    assert mocked.call_count == 4 and len(bounded) == 4


def test_b02b2a_a07_profile_strict_slug_echo_unit():
    source = HttpShowcaseSource(course_base="http://localhost:1", career_base="http://localhost:2", service_token="test")
    for bad in ({"slug": "foreign", "display_name": "x"}, {"display_name": "missing slug"}, {"slug": 42}, {"slug": " synthetic "}):
        with patch.object(source, "_get", return_value=bad):
            with pytest.raises(SourceDenied):
                source.get_public_profile("synthetic")
    with patch.object(source, "_get", return_value={"slug": "synthetic", "display_name": "Synthetic", "headline": "H", "work_slugs": [], "works": []}):
        profile = source.get_public_profile("synthetic")
    assert profile.slug == "synthetic" and profile.display_name == "Synthetic"
