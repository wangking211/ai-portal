from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path

from fastapi.testclient import TestClient

from ai_portal.growth import MemoryGrowthSource
from ai_portal.hosts import surface_allows
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from ai_portal.showcase_source import MemoryShowcaseSource, PublishableProjection, PURPOSES
from ai_portal.sso_policy import Scope
from tests.helpers import bind_session, csrf_token
from tests.test_r406_growth import _put_scope


def _digest(label: str) -> str:
    return "sha256:" + hashlib.sha256(f"r406a|{label}".encode("utf-8")).hexdigest()


def _projection(index: int, **overrides) -> PublishableProjection:
    category = ("software", "hardware", "design", "research", "content")[index % 5]
    payload = dict(
        owner_product="ai-course",
        work_id=f"work-{index:02d}",
        revision_id="rev-1",
        digest=_digest(f"work-{index:02d}"),
        grant_ref=f"grant-{index:02d}",
        grant_purpose="public_showcase",
        grant_state="granted",
        grant_version=1,
        tenant_ref="demo-tenant-a",
        title=f"合成作品 {index:02d}",
        summary=f"隔离 fixture 合成作品摘要 {index:02d}，非真实学员成果",
        category=category,
        creators=[{"display_name": "合成作者", "profile_slug": "synthetic-author", "role": "作者"}],
        contributor_subject_ids=("user-alice",),
        review_kind="teacher_review",
        institution_display_name="合成 fixture 展厅",
        preview_media_id=None,
        preview_alt="合成预览",
        public_profile_slug="synthetic-author",
        adult=True,
        minor=False,
        age_verified=True,
        team_consents_complete=True,
    )
    payload.update(overrides)
    return PublishableProjection(**payload)


def _source() -> MemoryShowcaseSource:
    memory = MemoryShowcaseSource()
    for index in range(1, 6):
        memory.put(_projection(index))
    memory.put(_projection(1, revision_id="rev-2", digest=_digest("work-01-rev-2"), grant_ref="grant-01-r2"))
    return memory


def _enabled(settings):
    return dataclasses.replace(settings, showcase_enabled=True)


def _client(settings, username: str, memory: MemoryShowcaseSource):
    app, session_id, row, _sid = bind_session(settings, username)
    app.state.showcase_source = memory
    return app, TestClient(app), session_id, row


def _create(client, session_id: str, csrf: str, *, work_id: str, slug: str, revision_id: str = "rev-1", **extra):
    return client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={
            "siteId": "corporate",
            "ownerProduct": "ai-course",
            "workId": work_id,
            "revisionId": revision_id,
            "slug": slug,
            **extra,
        },
    )


def _submit(client, session_id: str, csrf: str, listing_id: str, version: int):
    return client.post(
        f"/api/workspace/works/{listing_id}/submit",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": version},
    )


def _publish(client, session_id: str, csrf: str, listing):
    approved = client.post(
        f"/api/admin/works/{listing['listingId']}/approve",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": listing["editVersion"]},
    )
    assert approved.status_code == 200, approved.text
    published = client.post(
        f"/api/admin/works/{listing['listingId']}/publish",
        cookies={SESSION_COOKIE: session_id},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": approved.json()["editVersion"]},
    )
    assert published.status_code == 200, published.text
    return published.json()


def test_r406a_works_center_flag_surface_and_fail_closed_summary(settings):
    assert {"public_showcase", "org_showcase", "private_portfolio", "commercial", "recruitment_share"} <= PURPOSES
    assert surface_allows("workspace", "/api/me/growth/works", local_rp_enabled=False, single_host=False)
    assert surface_allows("workspace", "/workspace/works", local_rp_enabled=False, single_host=False)
    assert not surface_allows("public", "/api/me/growth/works", local_rp_enabled=False, single_host=False)
    assert not surface_allows("admin", "/api/me/growth/works", local_rp_enabled=False, single_host=False)

    off = dataclasses.replace(settings, showcase_enabled=False)
    _app, client, alice, _row = _client(off, "alice", MemoryShowcaseSource())
    assert client.get("/api/workspace/works", cookies={SESSION_COOKIE: alice}).status_code == 404
    assert client.get("/api/me/growth/works", cookies={SESSION_COOKIE: alice}).status_code == 404
    assert client.get("/api/public/works", headers={"Host": "www.example.test"}).status_code == 404

    # Enabled but without a source: reads fail closed, and a source outage returns 503 with no cached rows.
    memory = _source()
    enabled = _enabled(settings)
    app, client, alice, _row = _client(enabled, "alice", memory)
    empty = client.get("/api/me/growth/works", cookies={SESSION_COOKIE: alice})
    assert empty.status_code == 200 and empty.json()["counts"]["total"] == 0
    assert empty.headers["cache-control"] == "no-store"
    assert client.get("/api/me/growth/works").status_code == 401
    memory.unavailable = True
    unavailable = client.get("/api/me/growth/works", cookies={SESSION_COOKIE: alice})
    assert unavailable.status_code == 503
    assert "合成作品" not in unavailable.text and "sha256:" not in unavailable.text
    workspace = client.get("/api/workspace/works", cookies={SESSION_COOKIE: alice})
    assert workspace.status_code == 200 and workspace.json()["sourceStatus"] == "UNAVAILABLE"


def test_r406a_works_center_lifecycle_edit_growth_summary_and_timeline(settings):
    enabled = _enabled(settings)
    memory = _source()
    app, client, alice, row = _client(enabled, "alice", memory)
    csrf = csrf_token(app, alice)

    workspace = client.get("/api/workspace/works", cookies={SESSION_COOKIE: alice})
    assert workspace.status_code == 200, workspace.text
    body = workspace.json()
    assert body["sourceStatus"] == "AVAILABLE"
    assert body["sites"] and body["sites"][0]["siteId"] == "corporate"
    assert {item["workId"] for item in body["eligible"]} == {"work-01", "work-02", "work-03", "work-04", "work-05"}
    eligible = next(item for item in body["eligible"] if item["workId"] == "work-01")
    assert eligible["permission"] == "public_showcase"
    assert eligible["adultVerified"] is True and eligible["teamConsentsComplete"] is True

    created = _create(client, alice, csrf, work_id="work-01", slug="work-one")
    assert created.status_code == 200, created.text
    listing = created.json()
    assert listing["state"] == "draft"
    listing_id = listing["listingId"]

    missing_csrf = client.patch(
        f"/api/workspace/works/{listing_id}",
        cookies={SESSION_COOKIE: alice},
        json={"expectedEditVersion": listing["editVersion"], "title": "不应保存"},
    )
    assert missing_csrf.status_code == 403
    stale = client.patch(
        f"/api/workspace/works/{listing_id}",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": listing["editVersion"] + 5, "title": "过期版本"},
    )
    assert stale.status_code == 409
    edited = client.patch(
        f"/api/workspace/works/{listing_id}",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf},
        json={
            "expectedEditVersion": listing["editVersion"],
            "title": "更新后的作品标题",
            "summary": "更新后的公开展示摘要",
            "category": "design",
        },
    )
    assert edited.status_code == 200, edited.text
    listing = edited.json()
    assert listing["title"] == "更新后的作品标题"
    assert listing["category"] == "design"
    assert listing["revisionId"] == "rev-1" and listing["digest"] == _digest("work-01")
    assert listing["editVersion"] == created.json()["editVersion"] + 1

    # A different user cannot mutate Alice's listing.
    _bob_app, bob_client, bob, _bob_row = _client(enabled, "bob", memory)
    bob_denied = bob_client.patch(
        f"/api/workspace/works/{listing_id}",
        cookies={SESSION_COOKIE: bob},
        headers={"X-CSRF-Token": csrf_token(_bob_app, bob)},
        json={"expectedEditVersion": listing["editVersion"], "title": "越权修改"},
    )
    assert bob_denied.status_code == 403

    # Draft/review/reject/edit/resubmit path.
    submitted = _submit(client, alice, csrf, listing_id, listing["editVersion"])
    assert submitted.status_code == 200, submitted.text
    reviewer_app, reviewer_client, reviewer_session, _reviewer_row = _client(enabled, "reviewer", memory)
    reviewer_csrf = csrf_token(reviewer_app, reviewer_session)
    rejected = reviewer_client.post(
        f"/api/admin/works/{listing_id}/reject",
        cookies={SESSION_COOKIE: reviewer_session},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"expectedEditVersion": submitted.json()["editVersion"], "reason": "请补充公开摘要"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["state"] == "rejected"
    author_view = client.get("/api/workspace/works", cookies={SESSION_COOKIE: alice}).json()["items"][0]
    assert author_view["state"] == "rejected" and author_view["reviewNote"] == "请补充公开摘要"
    summary = client.get("/api/me/growth/works", cookies={SESSION_COOKIE: alice}).json()
    assert summary["counts"]["needs_attention"] == 1
    assert summary["incomplete"][0]["listingId"] == listing_id
    assert summary["incomplete"][0]["title"] == "更新后的作品标题"

    fixed = client.patch(
        f"/api/workspace/works/{listing_id}",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": rejected.json()["editVersion"], "title": "修订版作品标题", "summary": "已补充摘要", "category": "design"},
    )
    assert fixed.status_code == 200, fixed.text
    resubmitted = _submit(client, alice, csrf, listing_id, fixed.json()["editVersion"])
    assert resubmitted.status_code == 200, resubmitted.text
    approved = reviewer_client.post(
        f"/api/admin/works/{listing_id}/approve",
        cookies={SESSION_COOKIE: reviewer_session},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"expectedEditVersion": resubmitted.json()["editVersion"]},
    )
    assert approved.status_code == 200, approved.text
    published = reviewer_client.post(
        f"/api/admin/works/{listing_id}/publish",
        cookies={SESSION_COOKIE: reviewer_session},
        headers={"X-CSRF-Token": reviewer_csrf},
        json={"expectedEditVersion": approved.json()["editVersion"]},
    )
    assert published.status_code == 200, published.text
    published_listing = published.json()
    assert published_listing["state"] == "published"
    assert published_listing["revisionId"] == "rev-1" and published_listing["digest"] == _digest("work-01")

    # Published text/revision cannot be edited in place; public detail is visible while grant is valid.
    edit_published = client.patch(
        f"/api/workspace/works/{listing_id}",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": published_listing["editVersion"], "title": "不应覆盖已发布版本", "category": "software"},
    )
    assert edit_published.status_code == 409
    public_app = create_portal_app(enabled)
    public_app.state.showcase_source = memory
    public = TestClient(public_app)
    assert public.get("/api/public/works/work-one", headers={"Host": "www.example.test"}).status_code == 200
    assert public.get("/api/public/works/work-one", headers={"Host": "www.example.test"}).json()["title"] == "修订版作品标题"

    # Withdrawal is idempotent, hides public list/detail/sitemap, and excludes the row from growth summary.
    withdrawn = client.post(
        f"/api/workspace/works/{listing_id}/withdraw",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": published_listing["editVersion"]},
    )
    assert withdrawn.status_code == 200 and withdrawn.json()["state"] == "withdrawn"
    replay = client.post(
        f"/api/workspace/works/{listing_id}/withdraw",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": published_listing["editVersion"]},
    )
    assert replay.status_code == 200 and replay.json()["editVersion"] == withdrawn.json()["editVersion"]
    assert public.get("/api/public/works/work-one", headers={"Host": "www.example.test"}).status_code == 404
    assert public.get("/api/public/works", headers={"Host": "www.example.test"}).json()["items"] == []
    assert "/works/work-one" not in public.get("/sitemap.xml", headers={"Host": "www.example.test"}).text
    post_withdraw = client.get("/api/me/growth/works", cookies={SESSION_COOKIE: alice}).json()
    assert post_withdraw["counts"]["total"] == 0 and post_withdraw["featured"] == []
    blocked_edit = client.patch(
        f"/api/workspace/works/{listing_id}",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": csrf},
        json={"expectedEditVersion": replay.json()["editVersion"], "title": "不能复活", "category": "design"},
    )
    assert blocked_edit.status_code == 409

    # A new source revision creates a new draft listing; it does not overwrite or revive the withdrawn snapshot.
    rev2 = _create(client, alice, csrf, work_id="work-01", revision_id="rev-2", slug="work-one-v2")
    assert rev2.status_code == 200, rev2.text
    assert rev2.json()["state"] == "draft" and rev2.json()["revisionId"] == "rev-2"
    assert rev2.json()["listingId"] != listing_id

    # Publish a second work and prove grant revocation hides it from summary/public without cached labels.
    second = _create(client, alice, csrf, work_id="work-03", slug="work-three")
    assert second.status_code == 200, second.text
    second_submitted = _submit(client, alice, csrf, second.json()["listingId"], second.json()["editVersion"])
    assert second_submitted.status_code == 200, second_submitted.text
    second_published = _publish(reviewer_client, reviewer_session, reviewer_csrf, second_submitted.json())
    summary_before = client.get("/api/me/growth/works", cookies={SESSION_COOKIE: alice}).json()
    assert summary_before["counts"]["published"] == 1
    assert [item["slug"] for item in summary_before["featured"]] == ["work-three"]
    memory.put(_projection(3, grant_state="revoked", grant_version=2))
    summary_revoked = client.get("/api/me/growth/works", cookies={SESSION_COOKIE: alice})
    assert summary_revoked.status_code == 200
    revoked_body = summary_revoked.json()
    assert revoked_body["counts"]["published"] == 0
    assert revoked_body["counts"]["source_denied"] == 1
    assert "合成作品 03" not in summary_revoked.text and "work-three" not in summary_revoked.text
    assert public.get("/api/public/works/work-three", headers={"Host": "www.example.test"}).status_code == 404

    # Growth timeline combines Career BFF data with Portal-owned listing lifecycle events for this author only.
    growth = MemoryGrowthSource()
    scope = Scope(enabled.auth_issuer, row["subject_id"], row["tenant_id"], "org-a")
    _put_scope(growth, scope)
    app.state.growth_source = growth
    timeline = client.get("/api/me/growth/timeline", cookies={SESSION_COOKIE: alice})
    assert timeline.status_code == 200, timeline.text
    work_events = [item for item in timeline.json()["items"] if item["source"] == "works"]
    assert work_events and all(item["type"] == "work_lifecycle" for item in work_events)
    assert any("提交作品审核" in item["title"] for item in work_events)
    assert any("发布作品" in item["title"] for item in work_events)
    assert any("撤回作品" in item["title"] for item in work_events)
    assert all(item["source_ref"] for item in work_events)
    assert second_published["listingId"] in {item["source_ref"] for item in work_events}
    bob_scope = Scope(enabled.auth_issuer, "user-bob", "demo-tenant-b", "org-b")
    _put_scope(growth, bob_scope)
    bob_app, bob_client2, bob_session, _ = _client(enabled, "bob", memory)
    bob_app.state.growth_source = growth
    bob_timeline = bob_client2.get("/api/me/growth/timeline", cookies={SESSION_COOKIE: bob_session})
    assert bob_timeline.status_code == 200
    assert not [item for item in bob_timeline.json()["items"] if item["source"] == "works"]


def test_r406a_frontend_and_proxy_contracts():
    root = Path(__file__).resolve().parents[1]
    works_page = (root / "frontend/app/workspace/works/page.tsx").read_text(encoding="utf-8")
    for token in (
        "WorkspaceWorks",
        "fetchMe",
        "force-dynamic",
        "return_to=/workspace/works",
        "csrfToken={me.csrfToken}",
        "作品中心",
        "/workspace/growth",
        "ws-bottom-nav",
    ):
        assert token in works_page

    growth_page = (root / "frontend/app/workspace/growth/page.tsx").read_text(encoding="utf-8")
    assert "/workspace/works" in growth_page and "作品中心" in growth_page
    workspace_page = (root / "frontend/app/workspace/page.tsx").read_text(encoding="utf-8")
    assert "/workspace/works" in workspace_page and "作品中心" in workspace_page
    services_page = (root / "frontend/app/workspace/services/page.tsx").read_text(encoding="utf-8")
    assert "/workspace/works" in services_page and "作品中心" in services_page

    works_component = (root / "frontend/components/WorkspaceWorks.tsx").read_text(encoding="utf-8")
    for token in (
        '"use client"',
        "/api/workspace/works",
        'method: "PATCH"',
        "X-CSRF-Token",
        "我的作品",
        "创建作品",
        "导入课程成果",
        "作品状态摘要",
        "草稿",
        "审核中",
        "已发布",
        "待完善",
        "精选作品",
        "最近更新",
        "DeepTutor",
        "Reading Intelligence",
        "Content Intelligence",
        "外部链接",
        "导入前核验",
        "workPermissionLabel",
        "不可变 revision",
        "role=\"alert\"",
        "role=\"status\"",
        "aria-label",
        "sourceStatus",
        "workStateLabel",
    ):
        assert token in works_component
    for forbidden in ("localStorage", "sessionStorage", "document.cookie", "dangerouslySetInnerHTML", "as any", "@ts-ignore"):
        assert forbidden not in works_component

    growth_component = (root / "frontend/components/WorkspaceGrowth.tsx").read_text(encoding="utf-8")
    for token in (
        "/api/me/growth/works",
        "/workspace/works",
        "作品中心",
        "作品成果",
        "精选作品",
        "最近更新",
        "待完善",
        "GrowthWorksSummary",
        "value=\"works\"",
        "/api/me/growth/actions/",
        "/bindings",
        "引用作品（source_ref）",
        "MANUAL",
        "不代表来源验证",
        "bindableWorks",
    ):
        assert token in growth_component
    for forbidden in ("localStorage", "sessionStorage", "document.cookie", "dangerouslySetInnerHTML", "as any", "@ts-ignore"):
        assert forbidden not in growth_component

    helper = (root / "frontend/lib/works.ts").read_text(encoding="utf-8")
    for token in ("GrowthWorksSummary", "WorkListing", "EligibleWork", "workStateLabel", "WORK_SOURCE_OPTIONS", "public_showcase"):
        assert token in helper
    proxy = (root / "frontend/lib/proxy.ts").read_text(encoding="utf-8")
    assert 'methods: new Set(["PATCH"]), pattern: /^\\/api\\/workspace\\/works\\/[0-9a-f-]+$/' in proxy
    assert "bindings" in proxy and "If-Match" in proxy and "Idempotency-Key" in proxy
    css = (root / "frontend/app/globals.css").read_text(encoding="utf-8")
    for token in (".wc-shell", ".wc-summary", ".wc-import-layout", ".gr-works-grid", ".gr-tab-link", ":focus-visible", "@media (max-width: 600px)"):
        assert token in css
