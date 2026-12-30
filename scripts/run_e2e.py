from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
FRONTEND = ROOT / "frontend"
PORTS = (8100, 8080, 3010, 8201, 8202)
DEFAULT_SCRIPT = "e2e_003.mjs"
# script -> (evidence prefix, scan profile)
SCRIPTS = {
    DEFAULT_SCRIPT: ("003-", "http"),
    "e2e_005r3.mjs": ("005r3-", "005r3"),
    "e2e_005r5a.mjs": ("005r5a-", "005r5a"),
    "e2e_r402.mjs": ("r402-", "r402"),
}
R5A_SITE_IDS = (
    "education",
    "ai-engineer",
    "college-talent",
    "enterprise-ai",
    "career-skills",
    "educator-ai",
    "global-education",
    "youth-ai",
)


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


def _port_free(port: int) -> bool:
    return not _port_listening(port)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_sha() -> str:
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True)
        return result.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def _wait_http(
    url: str,
    *,
    timeout: float = 40.0,
    host: str | None = None,
    expected_status: int = 200,
    expect_body: str | None = None,
    procs: list[subprocess.Popen] | None = None,
) -> None:
    deadline = time.time() + timeout
    last = ""
    headers = {"Host": host} if host else None
    while time.time() < deadline:
        if procs:
            dead = [proc for proc in procs if proc.poll() is not None]
            if dead:
                raise SystemExit(f"process exited before ready: {url} pids={[proc.pid for proc in dead]}")
        try:
            response = httpx.get(url, timeout=5.0, headers=headers, trust_env=False)
            body = response.text
            compact = body.replace(" ", "")
            expected = None if expect_body is None else expect_body.replace(" ", "")
            if response.status_code == expected_status and (expected is None or expected in compact):
                return
            last = f"status {response.status_code} body={body[:120]!r}"
        except Exception as exc:
            last = str(exc)
        time.sleep(0.25)
    raise SystemExit(f"not ready: {url} ({last})")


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


def _wait_ports_released(timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        busy = [port for port in PORTS if _port_listening(port)]
        if not busy:
            return
        time.sleep(0.2)
    busy = [port for port in PORTS if not _port_free(port)]
    raise SystemExit(f"ports still in use after cleanup: {busy}")


def main() -> None:
    script = os.environ.get("AI_PORTAL_E2E_SCRIPT", DEFAULT_SCRIPT)
    if script not in SCRIPTS:
        raise SystemExit(f"unknown e2e script: {script}")
    for port in PORTS:
        if not _port_free(port):
            raise SystemExit(f"port {port} is already in use")
    prefix, profile = SCRIPTS[script]
    is_r5a = script in {"e2e_005r5a.mjs", "e2e_r402.mjs"}
    is_r402 = script == "e2e_r402.mjs"
    manifest_name = "r402-fixture-manifest.json" if is_r402 else "005r5a-fixture-manifest.json"
    data_dir = Path(tempfile.mkdtemp(prefix="portal-e2e-"))
    evidence_dir = ROOT / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    for stale in evidence_dir.glob(f"{prefix}*"):
        stale.unlink()
    run_id = secrets.token_hex(8)
    fixture_password = f"R5aFixture!{secrets.token_urlsafe(12)}" if is_r5a else ""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env["APP_ENV"] = "test"
    env["AI_PORTAL_DATA"] = str(data_dir)
    env["AI_PORTAL_IDENTITY_DATA"] = str(data_dir / "identity")
    env["AI_PORTAL_FRONTEND_PORT"] = "3010"
    env["AI_PORTAL_AUTH_ISSUER"] = "http://127.0.0.1:8100"
    env["AI_PORTAL_PUBLIC_BASE"] = "http://127.0.0.1:8080"
    env["PORTAL_API_BASE"] = "http://127.0.0.1:8080"
    env["AI_PORTAL_RP_STATE_TTL"] = env.get("AI_PORTAL_RP_STATE_TTL", "12")
    env["NO_PROXY"] = "127.0.0.1,localhost,.portal.test"
    env["no_proxy"] = env["NO_PROXY"]
    env["HTTP_PROXY"] = ""
    env["HTTPS_PROXY"] = ""
    env["ALL_PROXY"] = ""
    if is_r5a:
        fixture_hosts = [f"{site_id}.r5.portal.test" for site_id in R5A_SITE_IDS]
        fixture_origins = [f"http://{host}:3010" for host in fixture_hosts + ["admin.r5.portal.test", "app.r5.portal.test"]]
        env["DEMO_SEED"] = "false"
        env["AI_PORTAL_CATALOG_SEED"] = "false"
        env["LOCAL_RP_ENABLED"] = "false"
        env["INDEPENDENT_RP_ENABLED"] = "false"
        env["AI_PORTAL_TYPED_OVERLAY"] = "true"
        showcase_token = secrets.token_urlsafe(32)
        env["AI_PORTAL_SHOWCASE_ENABLED"] = "true"
        env["AI_PORTAL_SHOWCASE_COURSE_BASE"] = "http://127.0.0.1:8201"
        env["AI_PORTAL_SHOWCASE_CAREER_BASE"] = "http://127.0.0.1:8201"
        env["AI_PORTAL_SHOWCASE_SERVICE_TOKEN"] = showcase_token
        env["AI_PORTAL_SHOWCASE_LINK_HOSTS"] = ""
        env["AI_PORTAL_R5A_SHOWCASE_TOKEN"] = showcase_token
        env["AI_PORTAL_R5A_SHOWCASE_PORT"] = "8201"
        env["AI_PORTAL_R5A_FIXTURE"] = "1"
        env["AI_PORTAL_FIXTURE_PASSWORD"] = fixture_password
        env["AI_PORTAL_PROXY_TOKEN"] = env.get("AI_PORTAL_R5A_PROXY_TOKEN") or secrets.token_urlsafe(32)
        env["AI_PORTAL_HMAC_SECRET"] = env.get("AI_PORTAL_R5A_HMAC_SECRET") or secrets.token_urlsafe(32)
        env["AI_PORTAL_DIRECTORY_TOKEN"] = env.get("AI_PORTAL_R5A_DIRECTORY_TOKEN") or secrets.token_urlsafe(32)
        env["AI_PORTAL_FRONTEND_ORIGINS"] = ",".join(fixture_origins)
        env["AI_PORTAL_WORKSPACE_HOSTS"] = "app.r5.portal.test"
        env["AI_PORTAL_ADMIN_HOSTS"] = "admin.r5.portal.test"
        env["AI_PORTAL_PBKDF2_ITERATIONS"] = env.get("AI_PORTAL_PBKDF2_ITERATIONS", "100000")
        env["AI_PORTAL_DEV_SINGLE_HOST"] = "false"
        env["AI_PORTAL_JINJA_FALLBACK"] = "false"
        env["AI_PORTAL_CANONICAL_SCHEME"] = "http"
    else:
        env["DEMO_SEED"] = "true"
        env["LOCAL_RP_ENABLED"] = "true"
        env["INDEPENDENT_RP_ENABLED"] = "true"
    npm = "npm.cmd" if os.name == "nt" else "npm"
    node = "node.exe" if os.name == "nt" else "node"
    procs: list[subprocess.Popen] = []
    cleanup_error = None
    try:
        if not (FRONTEND / "node_modules" / "playwright").exists():
            raise SystemExit("playwright is not installed in frontend/node_modules")
        if os.environ.get("AI_PORTAL_E2E_SKIP_BUILD") != "1":
            subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)
        if is_r5a:
            manifest_path = evidence_dir / manifest_name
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
                    "--manifest",
                    str(manifest_path),
                ],
                cwd=ROOT,
                env=env,
            )
            if bootstrap.returncode != 0:
                raise SystemExit(bootstrap.returncode)
        if is_r5a:
            procs.append(_popen([sys.executable, str(ROOT / "scripts" / "r5a_showcase_source.py")], cwd=ROOT, env=env))
            _wait_http("http://127.0.0.1:8201/health", expect_body='"service": "r5a-showcase-source"', procs=procs)
        procs.append(_popen([sys.executable, "-m", "ai_portal.auth_app"], cwd=ROOT, env=env))
        _wait_http("http://127.0.0.1:8100/health", expect_body='"service": "auth"', procs=procs)
        procs.append(_popen([sys.executable, "-m", "ai_portal.portal_app"], cwd=ROOT, env=env))
        _wait_http("http://127.0.0.1:8080/ready", expect_body='"status": "ready"', procs=procs)
        if not is_r5a:
            course_env = env.copy()
            course_env["AI_PORTAL_RP_KIND"] = "course"
            tutor_env = env.copy()
            tutor_env["AI_PORTAL_RP_KIND"] = "tutor"
            procs.append(_popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=course_env))
            procs.append(_popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=tutor_env))
            _wait_http("http://127.0.0.1:8201/health", expect_body='"rp": "course"', procs=procs)
            _wait_http("http://127.0.0.1:8202/health", expect_body='"rp": "tutor"', procs=procs)
        token_path = data_dir / "proxy.token"
        if is_r5a:
            token = env["AI_PORTAL_PROXY_TOKEN"]
        else:
            deadline = time.time() + 10
            while time.time() < deadline and not token_path.exists():
                if any(proc.poll() is not None for proc in procs):
                    raise SystemExit("process exited before proxy token")
                time.sleep(0.1)
            token = token_path.read_text(encoding="utf-8").strip()
        front_env = env.copy()
        front_env["AI_PORTAL_PROXY_TOKEN"] = token
        procs.append(_popen([npm, "run", "start", "--", "--port", "3010"], cwd=FRONTEND, env=front_env))
        if is_r5a:
            _wait_http("http://127.0.0.1:3010/", host="education.r5.portal.test:3010", expect_body="让每个人找到适合自己的AI学习与发展路径", timeout=60.0, procs=procs)
        else:
            _wait_http("http://127.0.0.1:3010/", host="www.portal.test", expect_body="知习行", procs=procs)
        e2e_env = env.copy()
        e2e_env["NODE_PATH"] = str(FRONTEND / "node_modules")
        e2e_env["AI_PORTAL_BUILD_ID"] = (FRONTEND / ".next" / "BUILD_ID").read_text(encoding="utf-8").strip()
        e2e_env["AI_PORTAL_E2E_RUN_ID"] = run_id
        e2e_env["AI_PORTAL_TESTED_SHA"] = os.environ.get("AI_PORTAL_TESTED_SHA") or _git_sha()
        e2e_env["AI_PORTAL_R5A_MANIFEST"] = str(evidence_dir / manifest_name)
        e2e_env["AI_PORTAL_R5A_SHOWCASE_URL"] = "http://127.0.0.1:8201"
        e2e_env["AI_PORTAL_NO_PROXY"] = env["NO_PROXY"]
        fail_check = subprocess.run([node, str(ROOT / "scripts" / script), "--self-check-fail"], cwd=ROOT, env=e2e_env)
        if fail_check.returncode == 0:
            raise SystemExit("intentional FAIL case did not return non-zero")
        result = subprocess.run([node, str(ROOT / "scripts" / script)], cwd=ROOT, env=e2e_env)
        meta = {
            "script": script,
            "buildId": e2e_env["AI_PORTAL_BUILD_ID"],
            "requirementsLockSha256": _sha256(ROOT / "requirements.lock"),
            "packageLockSha256": _sha256(FRONTEND / "package-lock.json"),
            "rpStateTtl": env["AI_PORTAL_RP_STATE_TTL"],
            "intentionalFailExit": fail_check.returncode,
            "exit": result.returncode,
        }
        if is_r5a:
            meta.update(
                {
                    "testedSha": e2e_env["AI_PORTAL_TESTED_SHA"],
                    "runId": run_id,
                    "mode": "TEST_FIXTURE_ONLY",
                    "evidenceProfile": "r402" if is_r402 else "005r5a",
                    "realTlsClaimed": False,
                    "productionActivation": False,
                    "showcaseFixtureEnabled": True,
                    "expectedRouteRows": 128 if not is_r402 else 0,
                    "isolatedHostSuffix": ".r5.portal.test",
                }
            )
            if is_r402:
                meta.update(
                    {
                        "expectedSites": 8,
                        "expectedViewportCells": 48,
                        "expectedMinViewportRows": 240,
                        "expectedMinScreenshots": 150,
                    }
                )
        (evidence_dir / f"{prefix}run-meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        if result.returncode != 0:
            raise SystemExit(result.returncode)
        scan = subprocess.run([sys.executable, str(ROOT / "scripts" / "scan_evidence.py"), "--profile", profile], cwd=ROOT)
        if scan.returncode != 0:
            raise SystemExit(scan.returncode)
    finally:
        for proc in reversed(procs):
            _stop(proc)
        shutil.rmtree(data_dir, ignore_errors=True)
        try:
            _wait_ports_released()
        except SystemExit as exc:
            cleanup_error = str(exc)
        if cleanup_error:
            raise SystemExit(cleanup_error)


if __name__ == "__main__":
    main()
