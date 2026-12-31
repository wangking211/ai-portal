from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .paths import REPO_ROOT

ROOT = REPO_ROOT
ENVIRONMENTS = {"development", "test", "staging", "production"}
WEAK_CLIENT_SECRETS = {"", "local-dev-client-secret", "changeme", "secret"}
WEAK_PASSWORDS = {"", "PortalDemo!23", "password", "changeme"}
TOKEN_TTL_SECONDS = 3600
CLOCK_SKEW_SECONDS = 120
JWKS_OVERLAP_SECONDS = TOKEN_TTL_SECONDS + CLOCK_SKEW_SECONDS
REVOCATION_SLA_SECONDS = 60
DIRECTORY_CACHE_TTL_SECONDS = 45


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value else default


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def _split_csv(name: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in _env(name, "").split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    app_env: str
    data_dir: Path
    identity_data_dir: Path
    auth_issuer: str
    auth_host: str
    auth_port: int
    portal_host: str
    portal_port: int
    portal_public_base: str
    frontend_port: int
    frontend_origins: tuple[str, ...]
    canonical_scheme: str
    trusted_proxy: bool
    trusted_proxy_cidrs: tuple[str, ...]
    sso_enabled: bool
    cookie_secure: bool
    demo_password: str
    demo_seed: bool
    local_rp_enabled: bool
    independent_rp_enabled: bool
    dev_single_host: bool
    jinja_fallback: bool
    directory_token: str
    directory_base: str
    directory_cache_ttl_seconds: int
    proxy_token: str
    client_secret: str
    hmac_secret: str
    token_ttl_seconds: int
    jwks_overlap_seconds: int
    revocation_sla_seconds: int
    registry_trusted_digest: str
    registry_test_hmac_key: str
    staging_access_token: str
    course_rp_base: str
    tutor_rp_base: str
    catalog_seed: bool = False
    showcase_enabled: bool = False
    typed_overlay_enabled: bool = False
    showcase_course_base: str = ""
    showcase_career_base: str = ""
    showcase_service_token: str = ""
    showcase_link_hosts: tuple[str, ...] = ()
    showcase_allowed_hosts: tuple[str, ...] = ()
    faculty_source_base: str = ""
    faculty_source_token: str = ""
    faculty_allowed_hosts: tuple[str, ...] = ()
    offer_source_base: str = ""
    offer_source_token: str = ""
    offer_allowed_hosts: tuple[str, ...] = ()
    request_access_url: str = ""
    service_source_base: str = ""
    service_source_token: str = ""
    service_source_audience: str = "ai-course"
    service_services_path: str = "/internal/portal/v1/my-services"
    service_exceptions_path: str = "/internal/portal/v1/service-exceptions"
    service_allowed_hosts: tuple[str, ...] = ()
    # R4-06 isolated development/test growth source (Career API). Non-dev is fail-closed.
    career_source_base: str = ""
    career_source_jwt_secret: str = ""
    career_source_jwt_issuer: str = ""
    career_source_audience: str = "career-platform"
    career_allowed_hosts: tuple[str, ...] = ()

    @property
    def is_dev_like(self) -> bool:
        return self.app_env in {"development", "test"}

    @property
    def identity_db(self) -> Path:
        return self.identity_data_dir / "identity.sqlite"

    @property
    def portal_db(self) -> Path:
        return self.data_dir / "portal.sqlite"

    @property
    def jwks_path(self) -> Path:
        return self.identity_data_dir / "jwks.json"

    @property
    def session_secret_path(self) -> Path:
        return self.identity_data_dir / "session.secret"

    @property
    def directory_token_path(self) -> Path:
        return self.identity_data_dir / "directory.token"

    @property
    def proxy_token_path(self) -> Path:
        return self.data_dir / "proxy.token"

    @property
    def hmac_secret_path(self) -> Path:
        return self.data_dir / "lead.hmac"


def _default_frontend_origins(frontend_port: int, dev_like: bool) -> tuple[str, ...]:
    if not dev_like:
        return ()
    hosts = (
        "127.0.0.1",
        "localhost",
        "www.example.test",
        "edu.example.test",
        "app.example.test",
        "admin.example.test",
        "www.portal.test",
        "edu.portal.test",
        "app.portal.test",
        "admin.portal.test",
    )
    return tuple(f"http://{host}:{frontend_port}" for host in hosts)


def load_settings() -> Settings:
    app_env = _env("APP_ENV", _env("AI_PORTAL_ENV", "development")).lower()
    if app_env not in ENVIRONMENTS:
        raise RuntimeError(f"unsupported APP_ENV: {app_env}")
    dev_like = app_env in {"development", "test"}
    data_dir = Path(_env("AI_PORTAL_DATA", str(ROOT / "data"))).resolve()
    identity_data_dir = Path(_env("AI_PORTAL_IDENTITY_DATA", str(data_dir))).resolve()
    auth_host = _env("AI_PORTAL_AUTH_HOST", "127.0.0.1")
    auth_port = int(_env("AI_PORTAL_AUTH_PORT", "8100"))
    portal_host = _env("AI_PORTAL_HOST", "127.0.0.1")
    portal_port = int(_env("AI_PORTAL_PORT", "8080"))
    frontend_port = int(_env("AI_PORTAL_FRONTEND_PORT", "3010"))
    issuer = _env("AI_PORTAL_AUTH_ISSUER", f"http://{auth_host}:{auth_port}")
    public_base = _env("AI_PORTAL_PUBLIC_BASE", f"http://{portal_host}:{portal_port}")
    request_access_url = _env("AI_PORTAL_REQUEST_ACCESS_URL", f"{public_base.rstrip('/')}/contact").strip()
    demo_seed = _flag("DEMO_SEED", _flag("AI_PORTAL_DEMO_SEED", dev_like))
    local_rp = _flag("LOCAL_RP_ENABLED", _flag("AI_PORTAL_LOCAL_RP_ENABLED", dev_like))
    independent_rp = _flag("INDEPENDENT_RP_ENABLED", _flag("AI_PORTAL_INDEPENDENT_RP_ENABLED", dev_like))
    cookie_secure = _flag("AI_PORTAL_COOKIE_SECURE", not dev_like)
    demo_password = _env("AI_PORTAL_DEMO_PASSWORD", "PortalDemo!23" if dev_like and demo_seed else "")
    client_secret = _env("AI_PORTAL_CLIENT_SECRET", "")
    directory_token = _env("AI_PORTAL_DIRECTORY_TOKEN", "")
    directory_base = _env("AI_PORTAL_DIRECTORY_BASE", issuer).rstrip("/")
    directory_cache_ttl_seconds = int(_env("AI_PORTAL_DIRECTORY_CACHE_TTL", str(DIRECTORY_CACHE_TTL_SECONDS)))
    proxy_token = _env("AI_PORTAL_PROXY_TOKEN", "")
    hmac_secret = _env("AI_PORTAL_HMAC_SECRET", "")
    frontend_origins = _split_csv("AI_PORTAL_FRONTEND_ORIGINS") or _default_frontend_origins(frontend_port, dev_like)
    staging_access_token = _env("AI_PORTAL_STAGING_ACCESS_TOKEN", "")
    course_rp_base = _env("AI_PORTAL_COURSE_RP_BASE", "http://course.portal.test:8201").rstrip("/")
    tutor_rp_base = _env("AI_PORTAL_TUTOR_RP_BASE", "http://tutor.portal.test:8202").rstrip("/")
    settings = Settings(
        app_env=app_env,
        data_dir=data_dir,
        identity_data_dir=identity_data_dir,
        auth_issuer=issuer.rstrip("/"),
        auth_host=auth_host,
        auth_port=auth_port,
        portal_host=portal_host,
        portal_port=portal_port,
        portal_public_base=public_base.rstrip("/"),
        frontend_port=frontend_port,
        frontend_origins=frontend_origins,
        canonical_scheme=_env("AI_PORTAL_CANONICAL_SCHEME", "https" if not dev_like else "http"),
        trusted_proxy=_flag("AI_PORTAL_TRUSTED_PROXY", False),
        trusted_proxy_cidrs=_split_csv("AI_PORTAL_TRUSTED_PROXY_CIDRS"),
        sso_enabled=_flag("PORTAL_SSO_ENABLED", True),
        cookie_secure=cookie_secure,
        demo_password=demo_password,
        demo_seed=demo_seed,
        local_rp_enabled=local_rp,
        independent_rp_enabled=independent_rp,
        dev_single_host=_flag("AI_PORTAL_DEV_SINGLE_HOST", dev_like),
        jinja_fallback=_flag("AI_PORTAL_JINJA_FALLBACK", dev_like),
        directory_token=directory_token,
        directory_base=directory_base,
        directory_cache_ttl_seconds=directory_cache_ttl_seconds,
        proxy_token=proxy_token,
        client_secret=client_secret,
        hmac_secret=hmac_secret,
        token_ttl_seconds=int(_env("AI_PORTAL_TOKEN_TTL", str(TOKEN_TTL_SECONDS))),
        jwks_overlap_seconds=int(_env("AI_PORTAL_JWKS_OVERLAP", str(JWKS_OVERLAP_SECONDS))),
        revocation_sla_seconds=int(_env("AI_PORTAL_REVOCATION_SLA", str(REVOCATION_SLA_SECONDS))),
        registry_trusted_digest=_env("AI_PORTAL_REGISTRY_TRUSTED_DIGEST", ""),
        registry_test_hmac_key=_env("AI_PORTAL_REGISTRY_TEST_HMAC_KEY", ""),
        staging_access_token=staging_access_token,
        course_rp_base=course_rp_base,
        tutor_rp_base=tutor_rp_base,
        catalog_seed=_flag("AI_PORTAL_CATALOG_SEED", app_env == "development" and demo_seed),
        showcase_enabled=_flag("AI_PORTAL_SHOWCASE_ENABLED", False),
        typed_overlay_enabled=_flag("AI_PORTAL_TYPED_OVERLAY", app_env in {"development", "test"}),
        showcase_course_base=_env("AI_PORTAL_SHOWCASE_COURSE_BASE", "").rstrip("/"),
        showcase_career_base=_env("AI_PORTAL_SHOWCASE_CAREER_BASE", "").rstrip("/"),
        showcase_service_token=_env("AI_PORTAL_SHOWCASE_SERVICE_TOKEN", ""),
        showcase_link_hosts=_split_csv("AI_PORTAL_SHOWCASE_LINK_HOSTS"),
        showcase_allowed_hosts=_split_csv("AI_PORTAL_SHOWCASE_ALLOWED_HOSTS"),
        faculty_source_base=_env("AI_PORTAL_FACULTY_SOURCE_BASE", "").rstrip("/"),
        faculty_source_token=_env("AI_PORTAL_FACULTY_SOURCE_TOKEN", ""),
        faculty_allowed_hosts=_split_csv("AI_PORTAL_FACULTY_ALLOWED_HOSTS"),
        offer_source_base=_env("AI_PORTAL_OFFER_SOURCE_BASE", "").rstrip("/"),
        offer_source_token=_env("AI_PORTAL_OFFER_SOURCE_TOKEN", ""),
        offer_allowed_hosts=_split_csv("AI_PORTAL_OFFER_ALLOWED_HOSTS"),
        request_access_url=request_access_url,
        service_source_base=_env("AI_PORTAL_SERVICE_SOURCE_BASE", "").rstrip("/"),
        service_source_token=_env("AI_PORTAL_SERVICE_SOURCE_TOKEN", ""),
        service_source_audience=_env("AI_PORTAL_SERVICE_SOURCE_AUDIENCE", "ai-course"),
        service_services_path=_env("AI_PORTAL_SERVICE_SERVICES_PATH", "/internal/portal/v1/my-services"),
        service_exceptions_path=_env("AI_PORTAL_SERVICE_EXCEPTIONS_PATH", "/internal/portal/v1/service-exceptions"),
        service_allowed_hosts=_split_csv("AI_PORTAL_SERVICE_ALLOWED_HOSTS"),
        career_source_base=_env("AI_PORTAL_CAREER_SOURCE_BASE", "").rstrip("/"),
        career_source_jwt_secret=_env("AI_PORTAL_CAREER_SOURCE_JWT_SECRET", ""),
        career_source_jwt_issuer=_env("AI_PORTAL_CAREER_SOURCE_JWT_ISSUER", "").strip(),
        career_source_audience=_env("AI_PORTAL_CAREER_SOURCE_AUDIENCE", "career-platform").strip() or "career-platform",
        career_allowed_hosts=_split_csv("AI_PORTAL_CAREER_ALLOWED_HOSTS"),
    )
    if (
        not settings.request_access_url
        or any(ord(char) <= 32 or ord(char) == 127 for char in settings.request_access_url)
        or not (
            settings.request_access_url.startswith(("https://", "http://"))
            or (settings.request_access_url.startswith("/") and not settings.request_access_url.startswith("//"))
        )
    ):
        raise RuntimeError("request access url invalid")
    if settings.jwks_overlap_seconds < settings.token_ttl_seconds + CLOCK_SKEW_SECONDS:
        raise RuntimeError("JWKS overlap must cover token TTL and clock skew")
    if settings.directory_cache_ttl_seconds <= 0 or settings.directory_cache_ttl_seconds > settings.revocation_sla_seconds:
        raise RuntimeError("directory cache TTL must be positive and not exceed revocation SLA")
    _assert_safe_boot(settings)
    return settings


def _assert_safe_boot(settings: Settings) -> None:
    if settings.is_dev_like:
        return
    problems: list[str] = []
    if settings.demo_seed:
        problems.append("DEMO_SEED must be false")
    if settings.catalog_seed:
        problems.append("AI_PORTAL_CATALOG_SEED must be false")
    if settings.local_rp_enabled:
        problems.append("LOCAL_RP_ENABLED must be false")
    if settings.independent_rp_enabled:
        problems.append("INDEPENDENT_RP_ENABLED must be false")
    if settings.dev_single_host:
        problems.append("AI_PORTAL_DEV_SINGLE_HOST must be false")
    if settings.jinja_fallback:
        problems.append("AI_PORTAL_JINJA_FALLBACK must be false")
    if not settings.cookie_secure:
        problems.append("AI_PORTAL_COOKIE_SECURE must be true")
    if settings.auth_issuer.startswith("http://"):
        problems.append("issuer must use https")
    if settings.directory_base.startswith("http://"):
        problems.append("directory base must use https")
    if settings.portal_public_base.startswith("http://"):
        problems.append("public base must use https")
    if settings.request_access_url.startswith("http://"):
        problems.append("request access url must use https")
    if settings.service_source_base and not settings.service_source_token:
        problems.append("service source token is required when service source is configured")
    if settings.career_source_base or settings.career_source_jwt_secret:
        problems.append("career growth source is isolated development/test only")
    if settings.app_env == "staging" and not settings.staging_access_token:
        problems.append("AI_PORTAL_STAGING_ACCESS_TOKEN is required")
    if settings.demo_seed and settings.demo_password in WEAK_PASSWORDS:
        problems.append("demo password is not allowed")
    if settings.client_secret and settings.client_secret in WEAK_CLIENT_SECRETS:
        problems.append("shared client secret is not allowed")
    if not settings.directory_token:
        problems.append("AI_PORTAL_DIRECTORY_TOKEN is required")
    if not settings.proxy_token:
        problems.append("AI_PORTAL_PROXY_TOKEN is required")
    if settings.directory_token and settings.proxy_token and settings.directory_token == settings.proxy_token:
        problems.append("directory and proxy tokens must differ")
    if not settings.hmac_secret:
        problems.append("AI_PORTAL_HMAC_SECRET is required")
    if settings.identity_data_dir == settings.data_dir:
        problems.append("AI_PORTAL_IDENTITY_DATA must be a separate directory")
    if settings.registry_test_hmac_key:
        problems.append("test registry HMAC key is not allowed")
    if not settings.registry_trusted_digest:
        problems.append("AI_PORTAL_REGISTRY_TRUSTED_DIGEST is required")
    if settings.trusted_proxy and not settings.trusted_proxy_cidrs:
        problems.append("trusted proxy requires AI_PORTAL_TRUSTED_PROXY_CIDRS")
    if problems:
        raise RuntimeError("refusing to start in " + settings.app_env + ": " + "; ".join(problems))
