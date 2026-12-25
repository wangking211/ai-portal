from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def _read_when_ready(path: Path) -> str:
    for _ in range(80):
        if path.exists() and path.read_text(encoding="utf-8").strip():
            return path.read_text(encoding="utf-8").strip()
        time.sleep(0.25)
    return ""


def _wait_http(url: str, *, timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=5.0, trust_env=False)
            if response.status_code < 500:
                return
            last = f"status {response.status_code}"
        except Exception as exc:
            last = str(exc)
        time.sleep(0.25)
    raise SystemExit(f"service not ready: {url} ({last})")


def _stop(proc: subprocess.Popen | None) -> None:
    if not proc or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], check=False, capture_output=True)
    else:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def main() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("AI_PORTAL_DATA", str(ROOT / "data"))
    env.setdefault("AI_PORTAL_IDENTITY_DATA", str(Path(env["AI_PORTAL_DATA"]) / "identity"))
    env.setdefault("APP_ENV", "development")
    env.setdefault("DEMO_SEED", "true")
    env.setdefault("LOCAL_RP_ENABLED", "true")
    env.setdefault("INDEPENDENT_RP_ENABLED", "true")
    env.setdefault("AI_PORTAL_FRONTEND_PORT", "3010")
    frontend_mode = env.get("AI_PORTAL_FRONTEND_MODE", "production")
    procs: list[subprocess.Popen] = []
    auth = subprocess.Popen([sys.executable, "-m", "ai_portal.auth_app"], cwd=ROOT, env=env)
    portal = subprocess.Popen([sys.executable, "-m", "ai_portal.portal_app"], cwd=ROOT, env=env)
    procs.extend([auth, portal])
    course = tutor = frontend = None
    try:
        _wait_http(f"http://127.0.0.1:{env.get('AI_PORTAL_AUTH_PORT', '8100')}/health")
        _wait_http(f"http://127.0.0.1:{env.get('AI_PORTAL_PORT', '8080')}/health")
        _wait_http(f"http://127.0.0.1:{env.get('AI_PORTAL_PORT', '8080')}/ready")
        if env.get("INDEPENDENT_RP_ENABLED", "true").lower() == "true":
            course_env = env.copy()
            course_env["AI_PORTAL_RP_KIND"] = "course"
            tutor_env = env.copy()
            tutor_env["AI_PORTAL_RP_KIND"] = "tutor"
            course = subprocess.Popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=course_env)
            tutor = subprocess.Popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=tutor_env)
            procs.extend([course, tutor])
            _wait_http("http://127.0.0.1:8201/health")
            _wait_http("http://127.0.0.1:8202/health")
        frontend_dir = ROOT / "frontend"
        if (frontend_dir / "package.json").exists() and env.get("AI_PORTAL_START_FRONTEND", "true").lower() == "true":
            npm = "npm.cmd" if os.name == "nt" else "npm"
            token = _read_when_ready(Path(env["AI_PORTAL_DATA"]) / "proxy.token")
            if not token:
                raise SystemExit("proxy token missing")
            env["AI_PORTAL_PROXY_TOKEN"] = token
            env.setdefault("PORTAL_API_BASE", "http://127.0.0.1:8080")
            if frontend_mode == "production":
                if not (frontend_dir / ".next" / "BUILD_ID").exists():
                    raise SystemExit("production frontend requires npm run build")
                frontend = subprocess.Popen([npm, "run", "start", "--", "--port", "3010"], cwd=frontend_dir, env=env)
            else:
                frontend = subprocess.Popen([npm, "run", "dev", "--", "--port", "3010"], cwd=frontend_dir, env=env)
            procs.append(frontend)
            _wait_http("http://127.0.0.1:3010/", timeout=60.0)
        print("Auth  http://127.0.0.1:8100")
        print("Portal API/Jinja fallback http://127.0.0.1:8080")
        if course:
            print("Course test RP http://course.portal.test:8201")
        if tutor:
            print("Tutor test RP http://tutor.portal.test:8202")
        if frontend:
            print(f"Next frontend ({frontend_mode}) http://127.0.0.1:3010")
        while True:
            if any(proc.poll() is not None for proc in procs):
                raise SystemExit("a portal process exited")
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for proc in reversed(procs):
            _stop(proc)


if __name__ == "__main__":
    main()
