from __future__ import annotations

import os
from pathlib import Path

import pytest

from ai_portal.config import Settings, load_settings


@pytest.fixture()
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("AI_PORTAL_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("AI_PORTAL_AUTH_ISSUER", "http://127.0.0.1:8100")
    monkeypatch.setenv("AI_PORTAL_PUBLIC_BASE", "http://127.0.0.1:8080")
    monkeypatch.setenv("AI_PORTAL_DEMO_PASSWORD", "PortalDemo!23")
    monkeypatch.setenv("AI_PORTAL_PBKDF2_ITERATIONS", "100000")
    return load_settings()
