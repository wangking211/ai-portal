from __future__ import annotations

import json
import os
import platform
import statistics
import time
import tracemalloc
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.content_ids import internal_entity_id, public_alias
from ai_portal.db import ThreadLocalConnection
from ai_portal.portal_app import SESSION_COOKIE
from tests.helpers import bind_session
from tests.test_005 import _admin

ROOT = Path(__file__).resolve().parents[1]
TYPES = ("course", "product", "program", "project_template")
NOW = "2026-12-01T00:00:00+00:00"


def _seed(conn, scopes: dict[str, int], *, bound_site: str | None = None, bound_every: int = 0, bound_scope: str = "demo-tenant-a:org-x") -> None:
    """Insert synthetic entities directly; scopes maps owner_scope -> row count. Only bound_scope rows get site bindings."""
    entities, revisions, bindings = [], [], []
    for scope, count in scopes.items():
        tenant, org = scope.split(":", 1)
        for i in range(count):
            entity_type = TYPES[i % len(TYPES)]
            slug = f"item-{i:05d}"
            entity_id = internal_entity_id(scope, entity_type, "zh-CN", slug)
            title = f"课程 {i} 100%_通过" if i % 97 == 0 else f"条目 {i}"
            payload = {"id": slug.upper(), "slug": slug, "title": title}
            entities.append((entity_id, entity_type, tenant, org, "zh-CN", slug, 1, "draft", 0, NOW, NOW, scope, 1, public_alias(entity_type, slug)))
            revisions.append((entity_id, 1, 1, "{}", json.dumps(payload, ensure_ascii=False), "seed", "draft", NOW))
            if bound_site and bound_every and scope == bound_scope and i % bound_every == 0:
                bindings.append((bound_site, entity_id, "zh-CN", 1, None, None, 1, 0, f"{scope.replace(':', '-')}-{slug}", 1, NOW))
    conn.executemany(
        "INSERT INTO content_entities (entity_id, entity_type, tenant_id, organization_id, locale, stable_slug, current_revision, state, archived, created_at, updated_at, owner_scope, edit_generation, public_alias) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        entities,
    )
    conn.executemany(
        "INSERT INTO content_revisions (entity_id, revision, edit_version, field_provenance, typed_payload, actor, state, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        revisions,
    )
    conn.executemany(
        "INSERT INTO content_site_bindings (site_id, entity_id, locale, pinned_revision, published_pointer, approved_override, visible, ordering, slug, edit_version, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        bindings,
    )
    conn.commit()


def _editor_site(conn) -> str:
    row = conn.execute("SELECT site_id FROM sites WHERE tenant_id = 'demo-tenant-a' ORDER BY site_id").fetchone()
    assert row is not None
    return row["site_id"]


def _pages(client: TestClient, sid: str, **params) -> tuple[list[dict], int]:
    items: list[dict] = []
    cursor = None
    pages = 0
    while True:
        query = dict(params, **({"cursor": cursor} if cursor else {}))
        response = client.get("/api/admin/content", params=query, cookies={SESSION_COOKIE: sid})
        assert response.status_code == 200, response.text
        body = response.json()
        items.extend(body["items"])
        pages += 1
        cursor = body["nextCursor"]
        if not cursor:
            return items, pages


@pytest.fixture()
def catalog(settings):
    app, platform_sid, client, _csrf = _admin(settings, "platformadmin")
    conn = app.state.content.conn
    site = _editor_site(conn)
    _seed(
        conn,
        {"demo-tenant-a:org-a": 120, "demo-tenant-a:org-x": 80, "demo-tenant-b:org-b": 90, "platform:template": 12},
        bound_site=site,
        bound_every=10,
    )
    editor_app, editor_sid, *_ = bind_session(settings, "editor")
    return {"app": app, "client": client, "platform": platform_sid, "editor": TestClient(editor_app), "editorSid": editor_sid, "site": site}


def _ids(items) -> list[str]:
    return [item["entityId"] for item in items]


def _seeded(items, scope: str | None = None) -> list[dict]:
    return [item for item in items if item["slug"].startswith("item-") and (scope is None or item["ownerScope"] == scope)]


def _index(item) -> int:
    return int(item["slug"].rsplit("-", 1)[1])


def _sorted_ok(items) -> bool:
    keys = [(item["type"], item["slug"], item["entityId"]) for item in items]
    return keys == sorted(keys)


def test_keyset_pages_have_no_gaps_or_duplicates_for_platform(catalog):
    full, _ = _pages(catalog["client"], catalog["platform"], limit=200)
    paged, pages = _pages(catalog["client"], catalog["platform"], limit=7)
    assert pages > 10
    assert _ids(paged) == _ids(full) and len(set(_ids(paged))) == len(paged)
    assert _sorted_ok(paged)
    assert len(_seeded(paged)) == 120 + 80 + 90 + 12


def test_editor_sees_own_org_templates_and_bound_rows_only(catalog):
    items, _ = _pages(catalog["editor"], catalog["editorSid"], limit=9)
    assert len(set(_ids(items))) == len(items) and _sorted_ok(items)
    assert not _seeded(items, "demo-tenant-b:org-b")
    assert len(_seeded(items, "demo-tenant-a:org-a")) == 120
    other_org = _seeded(items, "demo-tenant-a:org-x")
    assert {(item["type"], _index(item)) for item in other_org} == {(TYPES[n % 4], n) for n in range(0, 80, 10)}
    assert len(_seeded(items, "platform:template")) == 12
    for item in other_org:
        assert item["readOnlySource"] is True and item["siteIds"] == [catalog["site"]]


def test_same_slug_in_different_scopes_and_filters(catalog):
    platform, _ = _pages(catalog["client"], catalog["platform"], type="course", limit=50)
    same = [item for item in platform if item["slug"] == "item-00000"]
    assert {item["ownerScope"] for item in same} >= {"demo-tenant-a:org-a", "demo-tenant-a:org-x", "demo-tenant-b:org-b", "platform:template"}
    assert all(item["type"] == "course" for item in platform)
    editor, _ = _pages(catalog["editor"], catalog["editorSid"], type="course", limit=50)
    assert {item["ownerScope"] for item in editor if item["slug"] == "item-00000"} == {"demo-tenant-a:org-a", "demo-tenant-a:org-x", "platform:template"}
    site_only, _ = _pages(catalog["editor"], catalog["editorSid"], siteId=catalog["site"], limit=50)
    assert not _seeded(site_only, "demo-tenant-b:org-b")


@pytest.mark.parametrize("needle,expected", [("100%_通过", True), ("100%", True), ("%", True), ("_", True), ("不存在的词", False), ("'; DROP", False)])
def test_search_handles_chinese_and_wildcards_literally(catalog, needle, expected):
    items, _ = _pages(catalog["client"], catalog["platform"], q=needle, limit=20)
    seeded = _seeded(items)
    if not expected:
        assert seeded == []
        return
    assert seeded, needle
    if needle in {"100%_通过", "100%"}:
        assert all(_index(item) % 97 == 0 for item in seeded)
        assert len(seeded) == sum(len(range(0, n, 97)) for n in (120, 80, 90, 12))


def test_empty_result_and_cursor_bound_to_filters(catalog):
    empty = catalog["client"].get("/api/admin/content", params={"q": "不存在的词"}, cookies={SESSION_COOKIE: catalog["platform"]}).json()
    assert empty["items"] == [] and empty["nextCursor"] is None
    first = catalog["client"].get("/api/admin/content", params={"type": "course", "limit": 5}, cookies={SESSION_COOKIE: catalog["platform"]}).json()
    assert first["nextCursor"]
    swapped = catalog["client"].get("/api/admin/content", params={"type": "product", "limit": 5, "cursor": first["nextCursor"]}, cookies={SESSION_COOKIE: catalog["platform"]})
    assert swapped.status_code == 400
    garbage = catalog["client"].get("/api/admin/content", params={"cursor": "not-a-cursor"}, cookies={SESSION_COOKIE: catalog["platform"]})
    assert garbage.status_code == 400


# --- R4-05 benchmark: only with AI_PORTAL_BENCH=1; writes evidence/005r4-catalog-bench-<label>.json ---------


@pytest.mark.skipif(os.environ.get("AI_PORTAL_BENCH") != "1", reason="benchmark runs only with AI_PORTAL_BENCH=1")
def test_catalog_benchmark_10k(settings, monkeypatch):
    app, platform_sid, client, _csrf = _admin(settings, "platformadmin")
    conn = app.state.content.conn
    site = _editor_site(conn)
    scopes = {"demo-tenant-a:org-a": 2500, "demo-tenant-a:org-x": 2500, "demo-tenant-b:org-b": 2500, "demo-tenant-c:org-c": 2000, "platform:template": 500}
    _seed(conn, scopes, bound_site=site, bound_every=25)
    total = conn.execute("SELECT COUNT(*) FROM content_entities").fetchone()[0]
    editor_app, editor_sid, *_ = bind_session(settings, "editor")
    editor = TestClient(editor_app)
    calls = {"n": 0}
    original = ThreadLocalConnection.execute

    def counting(self, *args, **kwargs):
        calls["n"] += 1
        return original(self, *args, **kwargs)

    monkeypatch.setattr(ThreadLocalConnection, "execute", counting)

    def measure(name, http, sid, params, repeats=15):
        timings, queries, peaks = [], [], []
        body = None
        for _ in range(repeats):
            calls["n"] = 0
            tracemalloc.start()
            started = time.perf_counter()
            response = http.get("/api/admin/content", params=params, cookies={SESSION_COOKIE: sid})
            timings.append((time.perf_counter() - started) * 1000)
            peaks.append(tracemalloc.get_traced_memory()[1])
            tracemalloc.stop()
            queries.append(calls["n"])
            assert response.status_code == 200, response.text
            body = response.json()
        timings.sort()
        return {
            "case": name,
            "items": len(body["items"]),
            "p50Ms": round(statistics.median(timings), 1),
            "p95Ms": round(timings[min(len(timings) - 1, int(round(0.95 * (len(timings) - 1))))], 1),
            "queriesPerRequest": max(queries),
            "peakTracedKiB": round(max(peaks) / 1024, 1),
        }, body

    cases = []
    first, body = measure("platform first page", client, platform_sid, {"limit": 50})
    cases.append(first)
    deep_cursor = body["nextCursor"]
    for _ in range(40):
        page = client.get("/api/admin/content", params={"limit": 50, "cursor": deep_cursor}, cookies={SESSION_COOKIE: platform_sid}).json()
        deep_cursor = page["nextCursor"]
    cases.append(measure("platform page 42", client, platform_sid, {"limit": 50, "cursor": deep_cursor})[0])
    cases.append(measure("platform type=product", client, platform_sid, {"limit": 50, "type": "product"})[0])
    cases.append(measure("platform search 100%_通过", client, platform_sid, {"limit": 50, "q": "100%_通过"})[0])
    cases.append(measure("editor first page", editor, editor_sid, {"limit": 50})[0])
    cases.append(measure("editor siteId filter", editor, editor_sid, {"limit": 50, "siteId": site})[0])
    cases.append(measure("editor search 条目 1", editor, editor_sid, {"limit": 50, "q": "条目 1"})[0])

    timings = []
    for _ in range(15):
        started = time.perf_counter()
        assert client.get("/api/admin/content/conflicts", cookies={SESSION_COOKIE: platform_sid}).status_code == 200
        timings.append((time.perf_counter() - started) * 1000)
    timings.sort()
    cases.append({"case": "auth/session baseline (GET /api/admin/content/conflicts)", "p50Ms": round(statistics.median(timings), 1), "p95Ms": round(timings[-1], 1)})
    store = app.state.content
    if hasattr(store, "catalog_page"):
        timings = []
        for _ in range(15):
            started = time.perf_counter()
            store.catalog_page(limit=50, include_archived=True, query="条目 1")
            timings.append((time.perf_counter() - started) * 1000)
        timings.sort()
        cases.append({"case": "store catalog_page only (search, 50 rows)", "p50Ms": round(statistics.median(timings), 1), "p95Ms": round(timings[-1], 1)})

    monkeypatch.setattr(ThreadLocalConnection, "execute", original)
    walked, pages = _pages(editor, editor_sid, limit=50)
    assert len({item["entityId"] for item in walked}) == len(walked)
    assert not [item for item in walked if "-demo-tenant-b-" in item["entityId"] or "-demo-tenant-c-" in item["entityId"]]

    label = os.environ.get("AI_PORTAL_BENCH_LABEL", "current")
    plan = {
        "platform": store.explain_catalog(),
        "editorScope": store.explain_catalog(viewer={"tenantId": "demo-tenant-a", "organizationId": "org-a", "siteIds": {site}}),
        "search": store.explain_catalog(query="条目"),
    }
    report = {
        "label": label,
        "fixture": {"entities": total, "scopes": scopes, "boundToEditorSiteEvery": 25, "pageSize": 50},
        "editorWalk": {"items": len(walked), "pages": pages},
        "cases": cases,
        "explainQueryPlan": plan,
        "machine": {"python": platform.python_version(), "sqlite": __import__("sqlite3").sqlite_version, "platform": platform.platform(), "processor": platform.processor()},
        "note": "TestClient in-process timings on a developer machine under normal desktop load; not an approved SLA.",
    }
    out = ROOT / "evidence" / f"005r4-catalog-bench-{label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
