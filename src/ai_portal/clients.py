from __future__ import annotations

import secrets
from pathlib import Path

from .config import Settings
from .crypto import ensure_text_secret

CLIENT_IDS = (
    "portal-bff",
    "rp-alpha",
    "rp-beta",
    "aicourse-local",
    "deeptutor-local",
    "course-portal-test",
    "tutor-portal-test",
)


def client_secret_path(settings: Settings, client_id: str) -> Path:
    return settings.identity_data_dir / "clients" / f"{client_id}.secret"


def load_client_secret(settings: Settings, client_id: str) -> str:
    path = client_secret_path(settings, client_id)
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    if not settings.is_dev_like:
        raise RuntimeError(f"missing client secret for {client_id}")
    return ensure_text_secret(path, nbytes=24)


def rotate_client_secret(settings: Settings, client_id: str) -> str:
    path = client_secret_path(settings, client_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    value = secrets.token_urlsafe(32)
    path.write_text(value, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return value
