from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

from ai_portal.auth_app import create_auth_app
from ai_portal.config import Settings, load_settings


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture()
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    auth_port = _free_port()
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AI_PORTAL_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("AI_PORTAL_IDENTITY_DATA", str(tmp_path / "identity"))
    monkeypatch.setenv("AI_PORTAL_AUTH_HOST", "127.0.0.1")
    monkeypatch.setenv("AI_PORTAL_AUTH_PORT", str(auth_port))
    monkeypatch.setenv("AI_PORTAL_AUTH_ISSUER", f"http://127.0.0.1:{auth_port}")
    monkeypatch.setenv("AI_PORTAL_PUBLIC_BASE", "http://127.0.0.1:8080")
    monkeypatch.setenv("AI_PORTAL_DEMO_PASSWORD", "PortalDemo!23")
    monkeypatch.setenv("AI_PORTAL_PBKDF2_ITERATIONS", "100000")
    monkeypatch.setenv("DEMO_SEED", "true")
    monkeypatch.setenv("LOCAL_RP_ENABLED", "true")
    loaded = load_settings()
    auth_app = create_auth_app(loaded)
    config = uvicorn.Config(auth_app, host="127.0.0.1", port=auth_port, log_level="error", access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{auth_port}/health", timeout=0.4).status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=5)
        raise RuntimeError("auth server did not start")
    yield loaded
    server.should_exit = True
    thread.join(timeout=10)
