from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .paths import REPO_ROOT

ROOT = REPO_ROOT
ENVIRONMENTS = {"development", "test", "staging", "production"}
WEAK_CLIENT_SECRETS = {"", "local-dev-client-secret", "changeme", "secret"}
WEAK_PASSWORDS = {"", "PortalDemo!23", "password", "changeme"}


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value else default


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_env: str
    data_dir: Path
    auth_issuer: str
    auth_host: str
    auth_port: int
    portal_host: str
    portal_port: int
    portal_public_base: str
    canonical_scheme: str
    trusted_proxy: bool
    trusted_proxy_cidrs: tuple[str, ...]
    sso_enabled: bool
    cookie_secure: bool
    demo_password: str
    demo_seed: bool
    local_rp_enabled: bool
    dev_single_host: bool
    jinja_fallback: bool
    directory_token: str
    client_secret: str
    hmac_secret: str

    @property
    def is_dev_like(self) -> bool:
        return self.app_env in {"development", "test"}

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

    @property
    def directory_token_path(self) -> Path:
        return self.data_dir / "directory.token"

    @property
    def hmac_secret_path(self) -> Path:
        return self.data_dir / "lead.hmac"


def load_settings() -> Settings:
    app_env = _env("APP_ENV", _env("AI_PORTAL_ENV", "development")).lower()
    if app_env not in ENVIRONMENTS:
        raise RuntimeError(f"unsupported APP_ENV: {app_env}")
    dev_like = app_env in {"development", "test"}
    data_dir = Path(_env("AI_PORTAL_DATA", str(ROOT / "data"))).resolve()
    auth_host = _env("AI_PORTAL_AUTH_HOST", "127.0.0.1")
    auth_port = int(_env("AI_PORTAL_AUTH_PORT", "8100"))
    portal_host = _env("AI_PORTAL_HOST", "127.0.0.1")
    portal_port = int(_env("AI_PORTAL_PORT", "8080"))
    issuer = _env("AI_PORTAL_AUTH_ISSUER", f"http://{auth_host}:{auth_port}")
    public_base = _env("AI_PORTAL_PUBLIC_BASE", f"http://{portal_host}:{portal_port}")
    demo_seed = _flag("DEMO_SEED", _flag("AI_PORTAL_DEMO_SEED", dev_like))
    local_rp = _flag("LOCAL_RP_ENABLED", _flag("AI_PORTAL_LOCAL_RP_ENABLED", dev_like))
    cookie_secure = _flag("AI_PORTAL_COOKIE_SECURE", not dev_like)
    demo_password = _env("AI_PORTAL_DEMO_PASSWORD", "PortalDemo!23" if dev_like else "")
    client_secret = _env("AI_PORTAL_CLIENT_SECRET", "local-dev-client-secret" if dev_like else "")
    directory_token = _env("AI_PORTAL_DIRECTORY_TOKEN", "")
    hmac_secret = _env("AI_PORTAL_HMAC_SECRET", "")
    settings = Settings(
        app_env=app_env,
        data_dir=data_dir,
        auth_issuer=issuer.rstrip("/"),
        auth_host=auth_host,
        auth_port=auth_port,
        portal_host=portal_host,
        portal_port=portal_port,
        portal_public_base=public_base.rstrip("/"),
        canonical_scheme=_env("AI_PORTAL_CANONICAL_SCHEME", "https" if not dev_like else "http"),
        trusted_proxy=_flag("AI_PORTAL_TRUSTED_PROXY", False),
        trusted_proxy_cidrs=tuple(
            item.strip() for item in _env("AI_PORTAL_TRUSTED_PROXY_CIDRS", "").split(",") if item.strip()
        ),
        sso_enabled=_flag("PORTAL_SSO_ENABLED", True),
        cookie_secure=cookie_secure,
        demo_password=demo_password,
        demo_seed=demo_seed,
        local_rp_enabled=local_rp,
        dev_single_host=_flag("AI_PORTAL_DEV_SINGLE_HOST", dev_like),
        jinja_fallback=_flag("AI_PORTAL_JINJA_FALLBACK", True),
        directory_token=directory_token,
        client_secret=client_secret,
        hmac_secret=hmac_secret,
    )
    _assert_safe_boot(settings)
    return settings


def _assert_safe_boot(settings: Settings) -> None:
    if settings.is_dev_like:
        return
    problems: list[str] = []
    if settings.demo_seed:
        problems.append("DEMO_SEED must be false")
    if settings.local_rp_enabled:
        problems.append("LOCAL_RP_ENABLED must be false")
    if settings.dev_single_host:
        problems.append("AI_PORTAL_DEV_SINGLE_HOST must be false")
    if not settings.cookie_secure:
        problems.append("AI_PORTAL_COOKIE_SECURE must be true")
    if settings.auth_issuer.startswith("http://"):
        problems.append("issuer must use https")
    if settings.portal_public_base.startswith("http://"):
        problems.append("public base must use https")
    if settings.demo_password in WEAK_PASSWORDS:
        problems.append("demo password is not allowed")
    if settings.client_secret in WEAK_CLIENT_SECRETS:
        problems.append("client secret is missing or weak")
    if not settings.directory_token:
        problems.append("AI_PORTAL_DIRECTORY_TOKEN is required")
    if not settings.hmac_secret:
        problems.append("AI_PORTAL_HMAC_SECRET is required")
    if settings.trusted_proxy and not settings.trusted_proxy_cidrs:
        problems.append("trusted proxy requires AI_PORTAL_TRUSTED_PROXY_CIDRS")
    if problems:
        raise RuntimeError("refusing to start in " + settings.app_env + ": " + "; ".join(problems))
