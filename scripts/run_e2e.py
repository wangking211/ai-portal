from __future__ import annotations

import hashlib
import json
import os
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
SCRIPTS = {DEFAULT_SCRIPT, "e2e_005r3.mjs"}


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
    data_dir = Path(tempfile.mkdtemp(prefix="portal-e2e-"))
    evidence_dir = ROOT / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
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
    env["AI_PORTAL_RP_STATE_TTL"] = env.get("AI_PORTAL_RP_STATE_TTL", "12")
    env["NO_PROXY"] = "127.0.0.1,localhost,.portal.test"
    env["no_proxy"] = env["NO_PROXY"]
    env["HTTP_PROXY"] = ""
    env["HTTPS_PROXY"] = ""
    env["ALL_PROXY"] = ""
    npm = "npm.cmd" if os.name == "nt" else "npm"
    node = "node.exe" if os.name == "nt" else "node"
    procs: list[subprocess.Popen] = []
    cleanup_error = None
    try:
        if not (FRONTEND / "node_modules" / "playwright").exists():
            raise SystemExit("playwright is not installed in frontend/node_modules")
        if os.environ.get("AI_PORTAL_E2E_SKIP_BUILD") != "1":
            subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)
        procs.append(_popen([sys.executable, "-m", "ai_portal.auth_app"], cwd=ROOT, env=env))
        _wait_http("http://127.0.0.1:8100/health", expect_body='"service": "auth"', procs=procs)
        procs.append(_popen([sys.executable, "-m", "ai_portal.portal_app"], cwd=ROOT, env=env))
        _wait_http("http://127.0.0.1:8080/ready", expect_body='"status": "ready"', procs=procs)
        course_env = env.copy()
        course_env["AI_PORTAL_RP_KIND"] = "course"
        tutor_env = env.copy()
        tutor_env["AI_PORTAL_RP_KIND"] = "tutor"
        procs.append(_popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=course_env))
        procs.append(_popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=tutor_env))
        _wait_http("http://127.0.0.1:8201/health", expect_body='"rp": "course"', procs=procs)
        _wait_http("http://127.0.0.1:8202/health", expect_body='"rp": "tutor"', procs=procs)
        token_path = data_dir / "proxy.token"
        deadline = time.time() + 10
        while time.time() < deadline and not token_path.exists():
            if any(proc.poll() is not None for proc in procs):
                raise SystemExit("process exited before proxy token")
            time.sleep(0.1)
        token = token_path.read_text(encoding="utf-8").strip()
        front_env = env.copy()
        front_env["AI_PORTAL_PROXY_TOKEN"] = token
        procs.append(_popen([npm, "run", "start", "--", "--port", "3010"], cwd=FRONTEND, env=front_env))
        _wait_http("http://127.0.0.1:3010/", host="www.portal.test", expect_body="知习行", procs=procs)
        e2e_env = env.copy()
        e2e_env["NODE_PATH"] = str(FRONTEND / "node_modules")
        e2e_env["AI_PORTAL_BUILD_ID"] = (FRONTEND / ".next" / "BUILD_ID").read_text(encoding="utf-8").strip()
        fail_check = subprocess.run([node, str(ROOT / "scripts" / script), "--self-check-fail"], cwd=ROOT, env=e2e_env)
        if fail_check.returncode == 0:
            raise SystemExit("intentional FAIL case did not return non-zero")
        result = subprocess.run([node, str(ROOT / "scripts" / script)], cwd=ROOT, env=e2e_env)
        if script != DEFAULT_SCRIPT:
            meta = {"script": script, "buildId": e2e_env["AI_PORTAL_BUILD_ID"], "intentionalFailExit": fail_check.returncode, "exit": result.returncode}
            (evidence_dir / f"{Path(script).stem}-run-meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            if result.returncode != 0:
                raise SystemExit(result.returncode)
            return
        meta = {
            "buildId": e2e_env["AI_PORTAL_BUILD_ID"],
            "requirementsLockSha256": _sha256(ROOT / "requirements.lock"),
            "packageLockSha256": _sha256(FRONTEND / "package-lock.json"),
            "rpStateTtl": env["AI_PORTAL_RP_STATE_TTL"],
            "intentionalFailExit": fail_check.returncode,
        }
        (evidence_dir / "003-run-meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        if result.returncode != 0:
            raise SystemExit(result.returncode)
        scan = subprocess.run([sys.executable, str(ROOT / "scripts" / "scan_evidence.py")], cwd=ROOT)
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
