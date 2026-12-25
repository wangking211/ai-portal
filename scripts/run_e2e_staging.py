from __future__ import annotations

import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
FRONTEND = ROOT / "frontend"


def _port_listening(port: int) -> bool:
    sock = socket.socket()
    sock.settimeout(0.3)
    try:
        sock.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _popen(args: list[str], *, cwd: Path, env: dict[str, str]) -> subprocess.Popen:
    kwargs: dict = {"cwd": cwd, "env": env}
    if os.name != "nt":
        kwargs["start_new_session"] = True
    return subprocess.Popen(args, **kwargs)


def _stop(proc: subprocess.Popen | None) -> None:
    if not proc or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], check=False, capture_output=True)
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=5)


def _wait(url: str, *, headers: dict[str, str] | None = None, timeout: float = 40.0) -> httpx.Response:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=5.0, headers=headers, trust_env=False)
            if response.status_code < 500:
                return response
            last = f"status {response.status_code}"
        except Exception as exc:
            last = str(exc)
        time.sleep(0.25)
    raise SystemExit(f"not ready: {url} ({last})")


def main() -> None:
    occupied = [port for port in (8080, 3010) if _port_listening(port)]
    if occupied:
        raise SystemExit(f"ports already in use: {occupied}")
    work = Path(tempfile.mkdtemp(prefix="portal-staging-"))
    data_dir = work / "portal"
    identity_dir = work / "identity"
    data_dir.mkdir()
    identity_dir.mkdir()
    token = "staging-access-token-local"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env["APP_ENV"] = "staging"
    env["DEMO_SEED"] = "false"
    env["LOCAL_RP_ENABLED"] = "false"
    env["INDEPENDENT_RP_ENABLED"] = "false"
    env["AI_PORTAL_DEV_SINGLE_HOST"] = "false"
    env["AI_PORTAL_JINJA_FALLBACK"] = "false"
    env["AI_PORTAL_COOKIE_SECURE"] = "true"
    env["AI_PORTAL_DATA"] = str(data_dir)
    env["AI_PORTAL_IDENTITY_DATA"] = str(identity_dir)
    env["AI_PORTAL_AUTH_ISSUER"] = "https://auth.portal.test"
    env["AI_PORTAL_DIRECTORY_BASE"] = "https://directory.portal.test"
    env["AI_PORTAL_PUBLIC_BASE"] = "https://www.portal.test"
    env["AI_PORTAL_DIRECTORY_TOKEN"] = "directory-token-value"
    env["AI_PORTAL_PROXY_TOKEN"] = "proxy-token-value"
    env["AI_PORTAL_HMAC_SECRET"] = "hmac-secret-value"
    env["AI_PORTAL_REGISTRY_TRUSTED_DIGEST"] = "a" * 64
    env["AI_PORTAL_STAGING_ACCESS_TOKEN"] = token
    env["AI_PORTAL_FRONTEND_ORIGINS"] = "https://www.portal.test,https://app.portal.test,https://admin.portal.test"
    env["AI_PORTAL_CANONICAL_SCHEME"] = "https"
    env["PORTAL_API_BASE"] = "http://127.0.0.1:8080"
    env["AI_PORTAL_FRONTEND_PORT"] = "3010"
    npm = "npm.cmd" if os.name == "nt" else "npm"
    node = "node.exe" if os.name == "nt" else "node"
    procs: list[subprocess.Popen] = []
    try:
        if os.environ.get("AI_PORTAL_E2E_SKIP_BUILD") != "1" or not (FRONTEND / ".next" / "BUILD_ID").exists():
            subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)
        procs.append(_popen([sys.executable, "-m", "ai_portal.portal_app"], cwd=ROOT, env=env))
        _wait("http://127.0.0.1:8080/health")
        db = data_dir / "portal.sqlite"
        conn = sqlite3.connect(db)
        conn.execute(
            "INSERT OR IGNORE INTO sites (site_id, tenant_id, slug, status, locale, theme, canonical_base, organization_id) VALUES ('corporate', 'demo-tenant-a', 'corporate', 'active', 'zh-CN', 'corporate', 'https://www.portal.test', 'org-a')"
        )
        conn.execute(
            "INSERT OR IGNORE INTO site_domains (host, site_id, verified_at, is_primary, surface) VALUES ('www.portal.test', 'corporate', '2026-12-25T00:00:00+00:00', 1, 'public')"
        )
        conn.commit()
        conn.close()
        denied = httpx.get("http://127.0.0.1:8080/robots.txt", headers={"Host": "www.portal.test"}, timeout=5.0, trust_env=False)
        allowed = httpx.get(
            "http://127.0.0.1:8080/robots.txt",
            headers={"Host": "www.portal.test", "X-Portal-Staging-Token": token},
            timeout=5.0,
            trust_env=False,
        )
        if denied.status_code != 401:
            raise SystemExit(f"staging HTTP deny failed: {denied.status_code}")
        if allowed.status_code != 200 or "Disallow: /" not in allowed.text or allowed.headers.get("x-robots-tag") != "noindex, nofollow":
            raise SystemExit("staging HTTP robots gate failed")
        front_env = env.copy()
        procs.append(_popen([npm, "run", "start", "--", "--port", "3010"], cwd=FRONTEND, env=front_env))
        _wait("http://127.0.0.1:3010/", headers={"Host": "www.portal.test", "X-Portal-Staging-Token": token})
        result = subprocess.run([node, str(ROOT / "scripts" / "e2e_staging.mjs")], cwd=ROOT, env=env)
        if result.returncode != 0:
            raise SystemExit(result.returncode)
        print("staging HTTP deny=401; robots Disallow; browser probe passed; published content not claimed")
    finally:
        for proc in reversed(procs):
            _stop(proc)
        shutil.rmtree(work, ignore_errors=True)
        deadline = time.time() + 15
        while time.time() < deadline:
            if not _port_listening(8080) and not _port_listening(3010):
                break
            time.sleep(0.2)
        else:
            raise SystemExit("staging ports still in use after cleanup")


if __name__ == "__main__":
    main()
