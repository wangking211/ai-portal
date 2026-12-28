"""Local 005R5A performance breakdown on an isolated fixture (opt-in; no production).

Measures cold/warm directory refresh, auth+session, catalog SQL, JSON serialization,
real HTTP through portal and Next BFF/SSR, plus concurrency 1/5/20 on this machine.
Timings are local fixture diagnostics, not a production SLA.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import platform
import secrets
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
FRONTEND = ROOT / "frontend"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(ROOT / "scripts"))

from ai_portal.content_store import ContentStore  # noqa: E402
from ai_portal.db import connect  # noqa: E402
from ai_portal.portal_store import PortalStore  # noqa: E402
from run_e2e import R5A_SITE_IDS, _git_sha, _popen, _stop, _wait_http  # noqa: E402

PORTS = (8100, 8080, 3010, 8201, 8202)


def _port_free(port: int) -> bool:
    import socket

    sock = socket.socket()
    sock.settimeout(0.3)
    try:
        sock.connect(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        sock.close()


def _pct(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, int(round(quantile * (len(ordered) - 1))))
    return round(ordered[index], 2)


def _summary(values: list[float]) -> dict[str, float]:
    return {
        "n": len(values),
        "minMs": round(min(values), 2),
        "p50Ms": round(statistics.median(values), 2),
        "p95Ms": _pct(values, 0.95),
        "maxMs": round(max(values), 2),
    }


def _measure(fn, n: int = 30) -> dict:
    durations: list[float] = []
    statuses: set[int] = set()
    for _ in range(n):
        started = time.perf_counter()
        status = fn()
        durations.append((time.perf_counter() - started) * 1000)
        statuses.add(int(status))
    return {**_summary(durations), "statuses": sorted(statuses)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "evidence" / "005r5a-perf-breakdown.json"))
    parser.add_argument("--warm-samples", type=int, default=30)
    args = parser.parse_args(argv)
    if os.environ.get("AI_PORTAL_R5A_PERF") != "1":
        raise SystemExit("refusing: set AI_PORTAL_R5A_PERF=1 for local isolated perf run")
    if os.environ.get("APP_ENV", "test") not in {"test", ""}:
        raise SystemExit("refusing: perf fixture requires APP_ENV=test or unset")
    for port in PORTS:
        if not _port_free(port):
            raise SystemExit(f"port {port} is already in use")
    if not (FRONTEND / ".next" / "BUILD_ID").exists():
        raise SystemExit("frontend production build missing; run npm run build first")

    data_dir = Path(tempfile.mkdtemp(prefix="portal-r5a-perf-"))
    run_id = secrets.token_hex(8)
    fixture_password = f"R5aPerf!{secrets.token_urlsafe(12)}"
    proxy_token = secrets.token_urlsafe(32)
    hmac_secret = secrets.token_urlsafe(32)
    directory_token = secrets.token_urlsafe(32)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env["APP_ENV"] = "test"
    env["DEMO_SEED"] = "false"
    env["AI_PORTAL_CATALOG_SEED"] = "false"
    env["LOCAL_RP_ENABLED"] = "false"
    env["INDEPENDENT_RP_ENABLED"] = "false"
    env["AI_PORTAL_TYPED_OVERLAY"] = "true"
    env["AI_PORTAL_SHOWCASE_ENABLED"] = "false"
    env["AI_PORTAL_R5A_FIXTURE"] = "1"
    env["AI_PORTAL_DATA"] = str(data_dir)
    env["AI_PORTAL_IDENTITY_DATA"] = str(data_dir / "identity")
    env["AI_PORTAL_FRONTEND_PORT"] = "3010"
    env["AI_PORTAL_AUTH_ISSUER"] = "http://127.0.0.1:8100"
    env["AI_PORTAL_PUBLIC_BASE"] = "http://127.0.0.1:8080"
    env["PORTAL_API_BASE"] = "http://127.0.0.1:8080"
    env["AI_PORTAL_FIXTURE_PASSWORD"] = fixture_password
    env["AI_PORTAL_PROXY_TOKEN"] = proxy_token
    env["AI_PORTAL_HMAC_SECRET"] = hmac_secret
    env["AI_PORTAL_DIRECTORY_TOKEN"] = directory_token
    env["AI_PORTAL_FRONTEND_ORIGINS"] = ",".join(
        f"http://{host}:3010" for host in [f"{site}.r5.portal.test" for site in R5A_SITE_IDS] + ["admin.r5.portal.test", "app.r5.portal.test"]
    )
    env["AI_PORTAL_WORKSPACE_HOSTS"] = "app.r5.portal.test"
    env["AI_PORTAL_ADMIN_HOSTS"] = "admin.r5.portal.test"
    env["AI_PORTAL_PBKDF2_ITERATIONS"] = "100000"
    env["AI_PORTAL_DEV_SINGLE_HOST"] = "false"
    env["AI_PORTAL_JINJA_FALLBACK"] = "false"
    env["AI_PORTAL_CANONICAL_SCHEME"] = "http"
    env["AI_PORTAL_RP_STATE_TTL"] = "12"
    for key in ("NO_PROXY", "no_proxy"):
        env[key] = "127.0.0.1,localhost,.portal.test,.r5.portal.test"
    env["HTTP_PROXY"] = env["HTTPS_PROXY"] = env["ALL_PROXY"] = ""
    npm = "npm.cmd" if os.name == "nt" else "npm"
    procs: list[subprocess.Popen] = []
    result: dict = {
        "fixture": "AP-PORTAL-005R5A",
        "label": "local-isolated-perf-breakdown",
        "mode": "TEST_FIXTURE_ONLY",
        "realTlsClaimed": False,
        "productionSla": False,
        "advisoryTargetMs": 500,
        "testedSha": _git_sha(),
        "runId": run_id,
        "sampling": {"warmSamples": args.warm_samples},
        "environment": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "cpuCount": os.cpu_count(),
            "python": sys.version.split()[0],
            "sqlite": sqlite3.sqlite_version,
            "node": subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip() or "unknown",
            "server": "uvicorn local loopback + Next.js production start (built bundle)",
            "notes": "Windows desktop, isolated fixture; timings are diagnostics, not production SLA",
        },
    }
    try:
        bootstrap = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "r5a_fixture_bootstrap.py"),
                "--data-dir",
                str(data_dir),
                "--identity-dir",
                str(data_dir / "identity"),
                "--run-id",
                run_id,
            ],
            cwd=ROOT,
            env=env,
        )
        if bootstrap.returncode != 0:
            raise SystemExit(bootstrap.returncode)
        # In-process SQL/serialization measurements on the same fresh fixture DB (before HTTP servers).
        conn = connect(data_dir / "portal.sqlite")
        try:
            store = PortalStore(conn)
            content = ContentStore(conn)
            statements: list[str] = []
            conn.set_trace_callback(lambda sql: statements.append(sql))
            started = time.perf_counter()
            page, more = content.catalog_page(limit=50, viewer=None, owners=None, site=None, entity_type="course", state=None, locale=None, query="gen", include_archived=True, after=None)
            catalog_first_ms = (time.perf_counter() - started) * 1000
            query_count = len(statements)
            conn.set_trace_callback(None)
            sql_times: list[float] = []
            for _ in range(args.warm_samples):
                t0 = time.perf_counter()
                content.catalog_page(limit=50, viewer=None, owners=None, site=None, entity_type="course", state=None, locale=None, query="gen", include_archived=True, after=None)
                sql_times.append((time.perf_counter() - t0) * 1000)
            published = store.published_site("education", "zh-CN")
            payload_json = json.dumps(published, ensure_ascii=False, separators=(",", ":"))
            serialize_times: list[float] = []
            for _ in range(max(args.warm_samples, 50)):
                t0 = time.perf_counter()
                json.dumps(published, ensure_ascii=False, separators=(",", ":"))
                serialize_times.append((time.perf_counter() - t0) * 1000)
            result["inProcess"] = {
                "catalogPageSqlAndHydration": {"firstColdMs": round(catalog_first_ms, 2), **_summary(sql_times), "queriesPerCall": query_count, "rowsReturned": len(page), "hasMore": more},
                "publishedSiteJsonSerialize": {**_summary(serialize_times), "payloadBytes": len(payload_json.encode("utf-8"))},
            }
        finally:
            conn.close()

        procs.append(_popen([sys.executable, "-m", "ai_portal.auth_app"], cwd=ROOT, env=env))
        _wait_http("http://127.0.0.1:8100/health", expect_body='"service": "auth"', procs=procs)
        procs.append(_popen([sys.executable, "-m", "ai_portal.portal_app"], cwd=ROOT, env=env))
        _wait_http("http://127.0.0.1:8080/ready", expect_body='"status": "ready"', procs=procs)
        front_env = env.copy()
        front_env["AI_PORTAL_PROXY_TOKEN"] = proxy_token
        procs.append(_popen([npm, "run", "start", "--", "--port", "3010"], cwd=FRONTEND, env=front_env))
        _wait_http("http://127.0.0.1:3010/", host="education.r5.portal.test:3010", expect_body="让每个人找到适合自己的AI学习与发展路径", timeout=60.0, procs=procs)

        # Fixture-only portal session bound to a matching identity auth_sessions sid.
        auth_sid = "r5a-perf-auth-sid"
        id_conn = sqlite3.connect(data_dir / "identity" / "identity.sqlite")
        try:
            now = int(time.time())
            id_conn.execute(
                "INSERT INTO auth_sessions (session_id, subject_id, auth_time, expires_at) VALUES (?, ?, ?, ?)",
                (auth_sid, "r5a-platform-admin", now, now + 8 * 3600),
            )
            id_conn.commit()
        finally:
            id_conn.close()
        portal_conn = connect(data_dir / "portal.sqlite")
        try:
            store = PortalStore(portal_conn)
            portal_sid = store.create_session(
                subject_id="r5a-platform-admin",
                tenant_id="r5a-fixture-tenant",
                organization_id="r5a-fixture-org",
                id_token=None,
                issuer=env["AI_PORTAL_AUTH_ISSUER"],
                sid=auth_sid,
                surface="admin",
                host="admin.r5.portal.test",
                client_id="portal-bff",
            )
        finally:
            portal_conn.close()
        cookie = f"portal_admin_session={portal_sid}"
        admin_headers = {"Host": "admin.r5.portal.test", "Cookie": cookie}
        bff_headers = {"Host": "admin.r5.portal.test:3010", "Cookie": cookie}
        client = httpx.Client(trust_env=False, timeout=15.0)

        # Cold directory/session refresh once, then warm cached refresh on /api/me.
        t0 = time.perf_counter()
        cold = client.get("http://127.0.0.1:8080/api/me", headers=admin_headers)
        cold_ms = (time.perf_counter() - t0) * 1000

        def call_me() -> int:
            r = client.get("http://127.0.0.1:8080/api/me", headers=admin_headers)
            return r.status_code

        def call_me_bff() -> int:
            r = client.get("http://127.0.0.1:3010/api/me", headers=bff_headers)
            return r.status_code

        def call_admin_content() -> int:
            r = client.get("http://127.0.0.1:8080/api/admin/content?siteId=education&type=course&limit=50", headers=admin_headers)
            return r.status_code

        def call_public_portal_api() -> int:
            r = client.get("http://127.0.0.1:8080/api/public/pages?route=/courses", headers={"Host": "education.r5.portal.test"})
            return r.status_code

        def call_public_frontend_ssr() -> int:
            r = client.get("http://127.0.0.1:3010/courses", headers={"Host": "education.r5.portal.test:3010"})
            return r.status_code

        def call_public_frontend_home() -> int:
            r = client.get("http://127.0.0.1:3010/", headers={"Host": "education.r5.portal.test:3010"})
            return r.status_code

        http_cases = {
            "directoryAndSession/me/cold": {"coldMs": round(cold_ms, 2), "status": cold.status_code},
            "directoryAndSession/me/warmCached": _measure(call_me, args.warm_samples),
            "bffFrontend/me/warmCached": _measure(call_me_bff, args.warm_samples),
            "authSessionAdminContentList/warm": _measure(call_admin_content, args.warm_samples),
            "portalPublicPageOverlayJson/warm": _measure(call_public_portal_api, args.warm_samples),
            "frontendPublicCoursesSsr/warm": _measure(call_public_frontend_ssr, args.warm_samples),
            "frontendPublicHomeSsr/warm": _measure(call_public_frontend_home, args.warm_samples),
        }
        client.close()
        result["http"] = http_cases

        # Concurrency 1/5/20 against isolated real HTTP frontend SSR (each worker has its own client).
        concurrency = {}
        for workers, per_worker in ((1, 30), (5, 10), (20, 5)):
            local = threading.local()

            def worker(_index: int) -> list[float]:
                if not hasattr(local, "client"):
                    local.client = httpx.Client(trust_env=False, timeout=20.0)
                durations = []
                for _ in range(per_worker):
                    t0 = time.perf_counter()
                    r = local.client.get("http://127.0.0.1:3010/courses", headers={"Host": "education.r5.portal.test:3010"})
                    if r.status_code != 200:
                        raise RuntimeError(f"unexpected status {r.status_code}")
                    durations.append((time.perf_counter() - t0) * 1000)
                return durations

            started = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                batches = list(pool.map(worker, range(workers)))
            elapsed = (time.perf_counter() - started) * 1000
            timings = [item for batch in batches for item in batch]
            concurrency[f"concurrency{workers}"] = {**_summary(timings), "totalRequests": len(timings), "wallMs": round(elapsed, 2), "workers": workers}
        result["concurrencyFrontendCoursesSsr"] = concurrency
        result["summary"] = {
            "suggested500msMetByAllWarmHttp": all(
                case.get("p95Ms", 0) <= 500
                for name, case in http_cases.items()
                if isinstance(case, dict) and "p95Ms" in case and "warm" in name.lower()
            ),
            "note": "500ms is an advisory target only; timings are local fixture diagnostics, not a production SLA or approved owner threshold.",
        }
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"ok": True, "out": str(out), "http": {k: (v.get("p50Ms") if isinstance(v, dict) else v) for k, v in http_cases.items()}}, ensure_ascii=False))
        return 0
    finally:
        for proc in reversed(procs):
            _stop(proc)
        shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
