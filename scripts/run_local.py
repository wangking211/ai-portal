from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def main() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("AI_PORTAL_DATA", str(ROOT / "data"))
    env.setdefault("APP_ENV", "development")
    env.setdefault("DEMO_SEED", "true")
    env.setdefault("LOCAL_RP_ENABLED", "true")
    auth = subprocess.Popen([sys.executable, "-m", "ai_portal.auth_app"], cwd=ROOT, env=env)
    portal = subprocess.Popen([sys.executable, "-m", "ai_portal.portal_app"], cwd=ROOT, env=env)
    frontend = None
    frontend_dir = ROOT / "frontend"
    if (frontend_dir / "package.json").exists() and env.get("AI_PORTAL_START_FRONTEND", "true").lower() == "true":
        npm = "npm.cmd" if os.name == "nt" else "npm"
        token_path = Path(env["AI_PORTAL_DATA"]) / "directory.token"
        for _ in range(40):
            if token_path.exists():
                break
            time.sleep(0.25)
        if token_path.exists():
            env["PORTAL_INTERNAL_TOKEN"] = token_path.read_text(encoding="utf-8").strip()
        env.setdefault("PORTAL_API_BASE", "http://127.0.0.1:8080")
        frontend = subprocess.Popen([npm, "run", "dev", "--", "--port", "3010"], cwd=frontend_dir, env=env)
    print("Auth  http://127.0.0.1:8100")
    print("Portal API/Jinja fallback http://127.0.0.1:8080")
    if frontend:
        print("Next frontend http://127.0.0.1:3000")
    try:
        while True:
            if auth.poll() is not None or portal.poll() is not None:
                raise SystemExit("a portal process exited")
            time.sleep(1)
    except KeyboardInterrupt:
        auth.terminate()
        portal.terminate()
        if frontend:
            frontend.terminate()


if __name__ == "__main__":
    main()
