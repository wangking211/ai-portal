from __future__ import annotations

import os
import shutil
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


def _port_free(port: int) -> bool:
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _wait_http(url: str, *, timeout: float = 40.0, host: str | None = None) -> None:
    deadline = time.time() + timeout
    last = ""
    headers = {"Host": host} if host else None
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=5.0, headers=headers, trust_env=False)
            if response.status_code < 500:
                return
            last = f"status {response.status_code}"
        except Exception as exc:
            last = str(exc)
        time.sleep(0.25)
    raise SystemExit(f"not ready: {url} ({last})")


def _stop(proc: subprocess.Popen | None) -> None:
    if not proc or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], check=False, capture_output=True)
    else:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()


def main() -> None:
    for port in (8100, 8080, 3010, 8201, 8202):
        if not _port_free(port):
            raise SystemExit(f"port {port} is already in use")
    data_dir = Path(tempfile.mkdtemp(prefix="portal-e2e-"))
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env["APP_ENV"] = "test"
    env["DEMO_SEED"] = "true"
    env["LOCAL_RP_ENABLED"] = "true"
    env["INDEPENDENT_RP_ENABLED"] = "true"
    env["AI_PORTAL_DATA"] = str(data_dir)
    env["AI_PORTAL_IDENTITY_DATA"] = str(data_dir / "identity")
    env["AI_PORTAL_FRONTEND_PORT"] = "3010"
    env["AI_PORTAL_AUTH_ISSUER"] = "http://127.0.0.1:8100"
    env["AI_PORTAL_PUBLIC_BASE"] = "http://127.0.0.1:8080"
    env["PORTAL_API_BASE"] = "http://127.0.0.1:8080"
    env["NO_PROXY"] = "127.0.0.1,localhost,.portal.test"
    env["no_proxy"] = env["NO_PROXY"]
    env["HTTP_PROXY"] = ""
    env["HTTPS_PROXY"] = ""
    env["ALL_PROXY"] = ""
    npm = "npm.cmd" if os.name == "nt" else "npm"
    node = "node.exe" if os.name == "nt" else "node"
    procs: list[subprocess.Popen] = []
    try:
        if not (FRONTEND / "node_modules" / "playwright").exists():
            raise SystemExit("playwright is not installed in frontend/node_modules")
        if os.environ.get("AI_PORTAL_E2E_SKIP_BUILD") != "1":
            subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)
        procs.append(subprocess.Popen([sys.executable, "-m", "ai_portal.auth_app"], cwd=ROOT, env=env))
        procs.append(subprocess.Popen([sys.executable, "-m", "ai_portal.portal_app"], cwd=ROOT, env=env))
        _wait_http("http://127.0.0.1:8100/health")
        _wait_http("http://127.0.0.1:8080/ready")
        course_env = env.copy()
        course_env["AI_PORTAL_RP_KIND"] = "course"
        tutor_env = env.copy()
        tutor_env["AI_PORTAL_RP_KIND"] = "tutor"
        procs.append(subprocess.Popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=course_env))
        procs.append(subprocess.Popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=tutor_env))
        _wait_http("http://127.0.0.1:8201/health")
        _wait_http("http://127.0.0.1:8202/health")
        token_path = data_dir / "proxy.token"
        deadline = time.time() + 10
        while time.time() < deadline and not token_path.exists():
            time.sleep(0.1)
        token = token_path.read_text(encoding="utf-8").strip()
        front_env = env.copy()
        front_env["AI_PORTAL_PROXY_TOKEN"] = token
        procs.append(subprocess.Popen([npm, "run", "start", "--", "--port", "3010"], cwd=FRONTEND, env=front_env))
        _wait_http("http://127.0.0.1:3010/", host="www.portal.test")
        e2e_env = env.copy()
        e2e_env["NODE_PATH"] = str(FRONTEND / "node_modules")
        e2e_env["AI_PORTAL_BUILD_ID"] = (FRONTEND / ".next" / "BUILD_ID").read_text(encoding="utf-8").strip()
        fail_check = subprocess.run([node, str(ROOT / "scripts" / "e2e_003.mjs"), "--self-check-fail"], cwd=ROOT, env=e2e_env)
        if fail_check.returncode == 0:
            raise SystemExit("intentional FAIL case did not return non-zero")
        result = subprocess.run([node, str(ROOT / "scripts" / "e2e_003.mjs")], cwd=ROOT, env=e2e_env)
        if result.returncode != 0:
            raise SystemExit(result.returncode)
    finally:
        for proc in reversed(procs):
            _stop(proc)
        shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
