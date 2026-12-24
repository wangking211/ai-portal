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
    auth = subprocess.Popen([sys.executable, "-m", "ai_portal.auth_app"], cwd=ROOT, env=env)
    portal = subprocess.Popen([sys.executable, "-m", "ai_portal.portal_app"], cwd=ROOT, env=env)
    print("Auth  http://127.0.0.1:8100")
    print("Portal http://127.0.0.1:8080")
    try:
        while True:
            if auth.poll() is not None or portal.poll() is not None:
                raise SystemExit("a portal process exited")
            time.sleep(1)
    except KeyboardInterrupt:
        auth.terminate()
        portal.terminate()


if __name__ == "__main__":
    main()
