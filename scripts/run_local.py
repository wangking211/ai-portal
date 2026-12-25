from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def _read_when_ready(path: Path) -> str:
    for _ in range(40):
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
        time.sleep(0.25)
    return ""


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
    auth = subprocess.Popen([sys.executable, "-m", "ai_portal.auth_app"], cwd=ROOT, env=env)
    portal = subprocess.Popen([sys.executable, "-m", "ai_portal.portal_app"], cwd=ROOT, env=env)
    course = tutor = frontend = None
    if env.get("INDEPENDENT_RP_ENABLED", "true").lower() == "true":
        course_env = env.copy()
        course_env["AI_PORTAL_RP_KIND"] = "course"
        tutor_env = env.copy()
        tutor_env["AI_PORTAL_RP_KIND"] = "tutor"
        course = subprocess.Popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=course_env)
        tutor = subprocess.Popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=tutor_env)
    frontend_dir = ROOT / "frontend"
    if (frontend_dir / "package.json").exists() and env.get("AI_PORTAL_START_FRONTEND", "true").lower() == "true":
        npm = "npm.cmd" if os.name == "nt" else "npm"
        token = _read_when_ready(Path(env["AI_PORTAL_DATA"]) / "proxy.token")
        if token:
            env["PORTAL_INTERNAL_TOKEN"] = token
            env["AI_PORTAL_PROXY_TOKEN"] = token
        env.setdefault("PORTAL_API_BASE", "http://127.0.0.1:8080")
        frontend = subprocess.Popen([npm, "run", "dev", "--", "--port", "3010"], cwd=frontend_dir, env=env)
    print("Auth  http://127.0.0.1:8100")
    print("Portal API/Jinja fallback http://127.0.0.1:8080")
    if course:
        print("Course test RP http://course.portal.test:8201")
    if tutor:
        print("Tutor test RP http://tutor.portal.test:8202")
    if frontend:
        print("Next frontend http://127.0.0.1:3010")
    try:
        while True:
            if auth.poll() is not None or portal.poll() is not None:
                raise SystemExit("a portal process exited")
            time.sleep(1)
    except KeyboardInterrupt:
        for proc in (auth, portal, course, tutor, frontend):
            if proc:
                proc.terminate()


if __name__ == "__main__":
    main()
