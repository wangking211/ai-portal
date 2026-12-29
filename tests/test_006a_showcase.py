from __future__ import annotations

import hashlib
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.config import load_settings
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from ai_portal.showcase_source import (
    HttpShowcaseSource,
    MemoryShowcaseSource,
    PublishableProjection,
    PublicProfileProjection,
    SourceDenied,
    SourceUnavailable,
)
from ai_portal.source_http import MAX_SOURCE_RESPONSE_BYTES
from tests.helpers import bind_session, csrf_token

PUBLIC = {"Host": "www.example.test"}


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture()
def showcase_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    auth_port = _free_port()
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AI_PORTAL_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("AI_PORTAL_IDENTITY_DATA", str(tmp_path / "identity"))
    monkeypatch.setenv("AI_PORTAL_AUTH_HOST", "127.0.0.1")
    monkeypatch.setenv("AI_PORTAL_AUTH_PORT", str(auth_port))
    monkeypatch.setenv("AI_PORTAL_AUTH_ISSUER", f"http://127.0.0.1:{auth_port}")
    monkeypatch.setenv("AI_PORTAL_PUBLIC_BASE", "http://127.0.0.1:8080")
    monkeypatch.setenv("AI_PORTAL_DEMO_PASSWORD", "PortalDemo!23")
    monkeypatch.setenv("AI_PORTAL_PBKDF2_ITERATIONS", "100000")
    monkeypatch.setenv("DEMO_SEED", "true")
    monkeypatch.setenv("LOCAL_RP_ENABLED", "true")
    monkeypatch.setenv("AI_PORTAL_SHOWCASE_ENABLED", "true")
    loaded = load_settings()
    auth_app = create_auth_app(loaded)
    config = uvicorn.Config(auth_app, host="127.0.0.1", port=auth_port, log_level="error", access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{auth_port}/health", timeout=0.4).status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=5)
        raise RuntimeError("auth server did not start")
    yield loaded
    server.should_exit = True
    thread.join(timeout=10)


def _digest(label: str) -> str:
    return "sha256:" + hashlib.sha256(f"006a-showcase|{label}".encode("utf-8")).hexdigest()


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
        title=f"合成成年作品 {index:02d}",
        summary=f"隔离 fixture 合成作品说明 {index:02d}（非真实学员成果、学校案例或商业产品）",
        category=category,
        creators=[{"display_name": "合成学习者", "profile_slug": "synthetic-learner", "role": "作者"}],
        contributor_subject_ids=("user-alice",),
        review_kind="teacher_review",
        institution_display_name="合成 fixture 展厅",
        preview_media_id=None,
        preview_alt="合成预览",
        public_profile_slug="synthetic-learner",
        adult=True,
        minor=False,
        age_verified=True,
        team_consents_complete=True,
    )
    payload.update(overrides)
    return PublishableProjection(**payload)


def _memory_source() -> MemoryShowcaseSource:
    memory = MemoryShowcaseSource()
    for index in range(1, 27):
        memory.put(_projection(index))
    memory.put(_projection(90, work_id="negative-minor", minor=True, age_verified=False, adult=False))
    memory.put(_projection(91, work_id="negative-team", team_consents_complete=False))
    memory.put(_projection(92, work_id="negative-age", age_verified=False))
    memory.put(_projection(93, work_id="negative-other", contributor_subject_ids=["user-bob"]))
    # eligible for alice but never listed; used to prove slug conflicts are rejected, not merged
    memory.put(_projection(99, work_id="work-99"))
    memory.put_profile(
        PublicProfileProjection(
            slug="synthetic-learner",
            display_name="合成学习者",
            headline="仅用于隔离 fixture 的合成主页",
            work_slugs=tuple(f"work-{index:02d}" for index in range(1, 27)),
        )
    )
    return memory


def _alice_client(settings, memory):
    app, alice, *_ = bind_session(settings, "alice")
    app.state.showcase_source = memory
    return app, TestClient(app), alice, csrf_token(app, alice)


def _make_listings(settings, memory: MemoryShowcaseSource) -> None:
    _app, client, alice, alice_csrf = _alice_client(settings, memory)
    created = []
    for index in range(1, 27):
        response = client.post(
            "/api/workspace/works",
            cookies={SESSION_COOKIE: alice},
            headers={"X-CSRF-Token": alice_csrf},
            json={"siteId": "corporate", "workId": f"work-{index:02d}", "revisionId": "rev-1", "slug": f"work-{index:02d}"},
        )
        assert response.status_code == 200, response.text
        listing = response.json()
        created.append(listing)
        submitted = client.post(
            f"/api/workspace/works/{listing['listingId']}/submit",
            cookies={SESSION_COOKIE: alice},
            headers={"X-CSRF-Token": alice_csrf},
            json={"expectedEditVersion": listing["editVersion"]},
        )
        assert submitted.status_code == 200, submitted.text
    # repeated create with the same work/revision returns the existing row (idempotent), no second listing
    repeat = client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": alice_csrf},
        json={"siteId": "corporate", "workId": "work-01", "revisionId": "rev-1", "slug": "work-01"},
    )
    assert repeat.status_code == 200 and repeat.json()["listingId"] == created[0]["listingId"]
    # same slug with a different work is rejected rather than silently replaced
    conflict = client.post(
        "/api/workspace/works",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": alice_csrf},
        json={"siteId": "corporate", "workId": "work-99", "revisionId": "rev-1", "slug": "work-01"},
    )
    assert conflict.status_code == 409
    # stale transition replay is a 409 and cannot skip review
    stale = client.post(
        f"/api/workspace/works/{created[0]['listingId']}/submit",
        cookies={SESSION_COOKIE: alice},
        headers={"X-CSRF-Token": alice_csrf},
        json={"expectedEditVersion": created[0]["editVersion"]},
    )
    assert stale.status_code == 409

    reviewer_app, reviewer, *_ = bind_session(settings, "reviewer")
    reviewer_app.state.showcase_source = memory
    reviewer_client = TestClient(reviewer_app)
    reviewer_csrf = csrf_token(reviewer_app, reviewer)
    rows = reviewer_client.get("/api/admin/works", cookies={SESSION_COOKIE: reviewer}).json()["items"]
    assert len(rows) == 26
    for row in rows:
        approved = reviewer_client.post(
            f"/api/admin/works/{row['listingId']}/approve",
            cookies={SESSION_COOKIE: reviewer},
            headers={"X-CSRF-Token": reviewer_csrf},
            json={"expectedEditVersion": row["editVersion"]},
        )
        assert approved.status_code == 200, approved.text
        published = reviewer_client.post(
            f"/api/admin/works/{row['listingId']}/publish",
            cookies={SESSION_COOKIE: reviewer},
            headers={"X-CSRF-Token": reviewer_csrf},
            json={"expectedEditVersion": approved.json()["editVersion"]},
        )
        assert published.status_code == 200, published.text


def test_006a_works_catalog_pagination_search_category_idempotency_and_revocation(showcase_settings):
    memory = _memory_source()
    _make_listings(showcase_settings, memory)

    public_app = create_portal_app(showcase_settings)
    public_app.state.showcase_source = memory
    client = TestClient(public_app)
    with public_app.state.content.conn:
        site = public_app.state.content.conn.execute("SELECT * FROM sites WHERE site_id = 'corporate'").fetchone()
        org_id = site["organization_id"]
        public_app.state.content.upsert_org_hall(
            slug="fixture-org", site_id="corporate", tenant_id=site["tenant_id"], organization_id=org_id
        )

    pages = []
    slugs = []
    cursor = None
    for _ in range(5):
        params = {"limit": 12}
        if cursor is not None:
            params["cursor"] = cursor
        response = client.get("/api/public/works", params=params, headers=PUBLIC)
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        pages.append(body)
        slugs.extend(item["slug"] for item in body["items"])
        cursor = body["nextCursor"]
        if cursor is None:
            break
    assert [len(page["items"]) for page in pages] == [12, 12, 2]
    assert len(slugs) == 26 and len(set(slugs)) == 26 and cursor is None

    search = client.get("/api/public/works", params={"q": "作品 17"}, headers=PUBLIC)
    assert search.status_code == 200
    assert [item["slug"] for item in search.json()["items"]] == ["work-17"]
    empty = client.get("/api/public/works", params={"q": "不存在的过滤词"}, headers=PUBLIC).json()
    assert empty["items"] == [] and empty["nextCursor"] is None
    software = client.get("/api/public/works", params={"category": "software", "limit": 24}, headers=PUBLIC).json()
    assert len(software["items"]) == 5 and all(item["category"] == "software" for item in software["items"])
    assert client.get("/api/public/works", params={"category": "unknown"}, headers=PUBLIC).status_code == 400

    detail = client.get("/api/public/works/work-01", headers=PUBLIC)
    assert detail.status_code == 200
    body = detail.json()
    assert body["commercial_availability"] == "not_for_sale"
    assert {"digest", "grant_ref", "grant_version", "work_id", "owner_product", "listingId", "authorSubjectId"}.isdisjoint(body)
    assert body["schema_version"] == "innovation.showcase-public/v1"
    profile = client.get("/api/public/profiles/synthetic-learner", headers=PUBLIC)
    assert profile.status_code == 200 and len(profile.json()["works"]) == 26
    org_first = client.get("/api/public/orgs/fixture-org/works", params={"limit": 24}, headers=PUBLIC)
    assert org_first.status_code == 200
    first_body = org_first.json()
    assert len(first_body["items"]) == 24 and first_body["nextCursor"] == 24
    org_second = client.get("/api/public/orgs/fixture-org/works", params={"limit": 24, "cursor": 24}, headers=PUBLIC).json()
    assert len(org_second["items"]) == 2 and org_second["nextCursor"] is None
    org_slugs = {item["slug"] for item in first_body["items"]} | {item["slug"] for item in org_second["items"]}
    assert len(org_slugs) == 26
    assert client.get("/api/public/orgs/missing-org/works", headers=PUBLIC).status_code == 404

    # workspace eligible list exposes only eligible adult works and never the negative fixtures
    _app, alice_client, alice, _csrf = _alice_client(showcase_settings, memory)
    workspace = alice_client.get("/api/workspace/works", cookies={SESSION_COOKIE: alice})
    assert workspace.status_code == 200
    eligible = workspace.json()["eligible"]
    expected_eligible = {f"work-{index:02d}" for index in range(1, 27)} | {"work-99"}
    assert {item["workId"] for item in eligible} == expected_eligible
    assert not any(item["workId"].startswith("negative-") for item in eligible)

    # negatives are never publishable or directly creatable
    for work_id in ("negative-minor", "negative-team", "negative-age", "negative-other"):
        denied = alice_client.post(
            "/api/workspace/works",
            cookies={SESSION_COOKIE: alice},
            headers={"X-CSRF-Token": csrf_token(_app, alice)},
            json={"siteId": "corporate", "workId": work_id, "revisionId": "rev-1", "slug": f"slug-{work_id}"},
        )
        assert denied.status_code == 403, (work_id, denied.text)

    # revocation hides the same works from list/search/category/detail/profile/org/public API
    for index in range(1, 27):
        memory.put(_projection(index, grant_state="revoked", grant_version=2))
    for path, params in (
        ("/api/public/works", {"limit": 24}),
        ("/api/public/works", {"q": "作品 17"}),
        ("/api/public/works", {"category": "software"}),
        ("/api/public/orgs/fixture-org/works", {"limit": 24}),
    ):
        page = client.get(path, params=params, headers=PUBLIC)
        assert page.status_code == 200, (path, page.status_code)
        assert page.json()["items"] == [], path
        assert "合成成年作品" not in page.text, path
    profile_after = client.get("/api/public/profiles/synthetic-learner", headers=PUBLIC)
    assert profile_after.status_code == 200 and profile_after.json()["works"] == []
    assert "合成成年作品" not in profile_after.text
    assert client.get("/api/public/works/work-01", headers=PUBLIC).status_code == 404

    # source outage fails closed for listings/details/profiles/org without leaking DTOs
    memory.unavailable = True
    for path in ("/api/public/works", "/api/public/works/work-01", "/api/public/profiles/synthetic-learner", "/api/public/orgs/fixture-org/works"):
        response = client.get(path, headers=PUBLIC)
        assert response.status_code == 503, (path, response.status_code)
        assert "合成成年作品" not in response.text and "sha256:" not in response.text


class _Resp:
    def __init__(self, status_code: int, payload=None, *, content: bytes | None = None, headers: dict[str, str] | None = None):
        self.status_code = status_code
        self._payload = payload
        self.content = content if content is not None else (b"{}" if payload is not None else b"")
        self.headers = headers or {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def test_006a_http_showcase_source_guards_timeout_redirect_size_allowlist_and_status_mapping(monkeypatch):
    source = HttpShowcaseSource(course_base="https://aicourse.example.invalid", career_base="", service_token="svc")
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(httpx, "get", fake_get)

    def timeout(url, **kwargs):
        raise httpx.ConnectTimeout("slow")

    monkeypatch.setattr(httpx, "get", timeout)
    with pytest.raises(SourceUnavailable):
        source.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase")
    with pytest.raises(SourceUnavailable):
        source.list_eligible(subject_id="s", tenant_id="t", organization_id="o")

    monkeypatch.setattr(httpx, "get", fake_get)
    valid = {
        "owner_product": "ai-course",
        "work_id": "w",
        "revision_id": "r",
        "digest": "sha256:" + "a" * 64,
        "grant_ref": "g",
        "grant_purpose": "public_showcase",
        "grant_state": "granted",
        "grant_version": 1,
        "tenant_ref": "t",
        "title": "合成作品",
        "summary": "s",
        "creators": [],
        "contributor_subject_ids": ["s"],
        "review_kind": "teacher_review",
        "adult": True,
        "minor": False,
        "age_verified": True,
        "team_consents_complete": True,
    }
    responses = [_Resp(200, valid)]
    projection = source.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase")
    assert projection.grant_ref == "g"
    _url, kwargs = calls[-1]
    assert kwargs["follow_redirects"] is False and kwargs["timeout"] == 3.0
    assert kwargs["headers"]["Authorization"] == "Bearer svc"
    assert kwargs["headers"]["X-Request-Id"]
    assert "Cookie" not in kwargs["headers"]

    # redirects are refused, not followed
    responses = [_Resp(302, {}, headers={"location": "https://evil.example/"})]
    with pytest.raises(SourceUnavailable):
        source.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase")

    # 401/403/404/410 denied, 409 stale denied, 429/5xx unavailable
    for status in (401, 403, 404, 410, 409):
        responses = [_Resp(status, {})]
        with pytest.raises(SourceDenied):
            source.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase")
    for status in (429, 500, 503):
        responses = [_Resp(status, {})]
        with pytest.raises(SourceUnavailable):
            source.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase")

    # declared or actual oversize body fails closed
    responses = [_Resp(200, valid, headers={"content-length": str(MAX_SOURCE_RESPONSE_BYTES + 1)})]
    with pytest.raises(SourceUnavailable):
        source.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase")
    responses = [_Resp(200, valid, content=b"x" * (MAX_SOURCE_RESPONSE_BYTES + 1))]
    with pytest.raises(SourceUnavailable):
        source.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase")

    # DTO allowlist ignores unknown source fields; bad digest fails
    responses = [_Resp(200, {**valid, "secret": "leak", "internal_token": "x"})]
    projection = source.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase")
    assert not hasattr(projection, "secret")
    responses = [_Resp(200, {**valid, "digest": "sha256:short"})]
    with pytest.raises(SourceDenied):
        source.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase")

    # malformed eligible payload and oversized page denied
    responses = [_Resp(200, {"items": [{}] * 51})]
    with pytest.raises(SourceUnavailable):
        source.list_eligible(subject_id="s", tenant_id="t", organization_id="o")

    # plain http to non-loopback and non-allowlisted hosts rejected before any request
    responses = []
    insecure = HttpShowcaseSource(course_base="http://aicourse.example.com", career_base="", service_token="svc")
    with pytest.raises(SourceUnavailable):
        insecure.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase")
    restricted = HttpShowcaseSource(course_base="https://aicourse.example.com", career_base="", service_token="svc", allowed_hosts=("other.example.com",))
    with pytest.raises(SourceUnavailable):
        restricted.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase")
    allowed = HttpShowcaseSource(course_base="https://aicourse.example.com", career_base="", service_token="svc", allowed_hosts=("aicourse.example.com",))
    responses = [_Resp(200, valid)]
    assert allowed.resolve_publishable(owner_product="ai-course", work_id="w", revision_id="r", purpose="public_showcase").work_id == "w"
    assert len(calls) >= 2
