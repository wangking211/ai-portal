from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value else default


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    auth_issuer: str
    auth_host: str
    auth_port: int
    portal_host: str
    portal_port: int
    portal_public_base: str
    trusted_proxy: bool
    sso_enabled: bool
    cookie_secure: bool
    demo_password: str

    @property
    def identity_db(self) -> Path:
        return self.data_dir / "identity.sqlite"

    @property
    def portal_db(self) -> Path:
        return self.data_dir / "portal.sqlite"

    @property
    def jwks_path(self) -> Path:
        return self.data_dir / "jwks.json"

    @property
    def session_secret_path(self) -> Path:
        return self.data_dir / "session.secret"


def load_settings() -> Settings:
    data_dir = Path(_env("AI_PORTAL_DATA", str(ROOT / "data"))).resolve()
    auth_host = _env("AI_PORTAL_AUTH_HOST", "127.0.0.1")
    auth_port = int(_env("AI_PORTAL_AUTH_PORT", "8100"))
    portal_host = _env("AI_PORTAL_HOST", "127.0.0.1")
    portal_port = int(_env("AI_PORTAL_PORT", "8080"))
    issuer = _env("AI_PORTAL_AUTH_ISSUER", f"http://{auth_host}:{auth_port}")
    public_base = _env("AI_PORTAL_PUBLIC_BASE", f"http://{portal_host}:{portal_port}")
    return Settings(
        data_dir=data_dir,
        auth_issuer=issuer.rstrip("/"),
        auth_host=auth_host,
        auth_port=auth_port,
        portal_host=portal_host,
        portal_port=portal_port,
        portal_public_base=public_base.rstrip("/"),
        trusted_proxy=_env("AI_PORTAL_TRUSTED_PROXY", "false").lower() == "true",
        sso_enabled=_env("PORTAL_SSO_ENABLED", "true").lower() == "true",
        cookie_secure=_env("AI_PORTAL_COOKIE_SECURE", "false").lower() == "true",
        demo_password=_env("AI_PORTAL_DEMO_PASSWORD", "PortalDemo!23"),
    )
