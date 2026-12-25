from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
from werkzeug.serving import make_server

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
    server = make_server("127.0.0.1", auth_port, auth_app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    deadline = time.time() + 8
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{auth_port}/health", timeout=0.4).status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        server.shutdown()
        raise RuntimeError("auth server did not start")
    yield loaded
    server.shutdown()
