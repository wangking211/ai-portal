"""R4-06 read/write growth BFF source adapter.

Portal never stores growth profiles, goals, plans, milestones or evidence. It
forwards the verified server-side session scope to Career Platform's
versioned owner-scoped API and returns only the source answer. Non-development
environments are fail-closed until a real OIDC/service token exchange exists.
"""

from __future__ import annotations

import copy
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
import jwt

from .config import Settings
from .source_http import MAX_SOURCE_RESPONSE_BYTES, response_within_limit, validate_source_base
from .sso_policy import Scope

GROWTH_PROJECTION_VERSION = "r4-06-v1"
GROWTH_TIMEOUT_SECONDS = 6.0
MAX_GROWTH_BODY_BYTES = 64 * 1024
_SAFE_ERROR_DETAIL = {
    400: "invalid growth request",
    404: "growth resource not found",
    409: "growth conflict",
    412: "growth version conflict",
    422: "invalid growth request",
    428: "growth precondition required",
}


class GrowthSourceUnavailable(RuntimeError):
    pass


class GrowthSourceDenied(RuntimeError):
    pass


@dataclass
class GrowthResult:
    status: int
    body: dict[str, Any]
    headers: dict[str, str] = field(default_factory=dict)


class GrowthSource(Protocol):
    def request(
        self,
        method: str,
        path: str,
        scope: Scope,
        *,
        body: dict[str, Any] | None = None,
        if_match: str | None = None,
        idempotency_key: str | None = None,
    ) -> GrowthResult: ...


@dataclass
class UnavailableGrowthSource:
    def request(self, *args: Any, **kwargs: Any) -> GrowthResult:
        raise GrowthSourceUnavailable("growth source unavailable")


@dataclass
class MemoryGrowthSource:
    """Test fixture source; never wired as a production default."""

    responses: dict[tuple[str, str, tuple[str, str, str, str]], GrowthResult] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)
    unavailable: bool = False
    denied: bool = False

    @staticmethod
    def _scope_key(scope: Scope) -> tuple[str, str, str, str]:
        return (scope.issuer, scope.sub, scope.tenant, scope.org)

    def put(
        self,
        method: str,
        path: str,
        scope: Scope,
        body: dict[str, Any],
        *,
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.responses[(method.upper(), path, self._scope_key(scope))] = GrowthResult(
            status=status,
            body=copy.deepcopy(body),
            headers=dict(headers or {}),
        )

    def request(
        self,
        method: str,
        path: str,
        scope: Scope,
        *,
        body: dict[str, Any] | None = None,
        if_match: str | None = None,
        idempotency_key: str | None = None,
    ) -> GrowthResult:
        self.calls.append(
            {
                "method": method.upper(),
                "path": path,
                "scope": self._scope_key(scope),
                "body": copy.deepcopy(body),
                "if_match": if_match,
                "idempotency_key": idempotency_key,
            }
        )
        if self.unavailable:
            raise GrowthSourceUnavailable("growth source unavailable")
        if self.denied:
            raise GrowthSourceDenied("growth source denied")
        result = self.responses.get((method.upper(), path, self._scope_key(scope)))
        if result is None:
            raise GrowthSourceUnavailable("growth fixture missing")
        return GrowthResult(
            status=result.status,
            body=copy.deepcopy(result.body),
            headers=dict(result.headers),
        )


class HttpGrowthSource:
    """Server-side Career API adapter for isolated development/test only.

    The short-lived HS256 bearer is a local integration token minted from the
    operator-configured Career development secret; it is not an OIDC/JWKS
    production identity and build_growth_source refuses non-development modes.
    """

    def __init__(
        self,
        *,
        base: str,
        jwt_secret: str,
        jwt_issuer: str,
        audience: str = "career-platform",
        allowed_hosts: tuple[str, ...] = (),
        timeout_seconds: float = GROWTH_TIMEOUT_SECONDS,
    ) -> None:
        self.base = validate_source_base(base, allowed_hosts=allowed_hosts)
        self.jwt_secret = jwt_secret
        self.jwt_issuer = jwt_issuer
        self.audience = audience
        self.timeout_seconds = timeout_seconds

    def _authorization(self, method: str, scope: Scope) -> str:
        scopes = ["career:profile:read"]
        if method.upper() not in {"GET", "HEAD"}:
            scopes.append("career:profile:write")
        now = int(time.time())
        token = jwt.encode(
            {
                "sub": scope.sub,
                "tenant_id": scope.tenant,
                "scopes": scopes,
                "typ": "access",
                "iss": self.jwt_issuer,
                "aud": self.audience,
                "iat": now,
                "exp": now + 60,
                "jti": uuid.uuid4().hex,
            },
            self.jwt_secret,
            algorithm="HS256",
        )
        if isinstance(token, bytes):
            token = token.decode("ascii")
        return f"Bearer {token}"

    def request(
        self,
        method: str,
        path: str,
        scope: Scope,
        *,
        body: dict[str, Any] | None = None,
        if_match: str | None = None,
        idempotency_key: str | None = None,
    ) -> GrowthResult:
        method = method.upper()
        if not path.startswith("/v1/growth"):
            raise GrowthSourceUnavailable("growth source path rejected")
        headers: dict[str, str] = {
            "Authorization": self._authorization(method, scope),
            "Accept": "application/json",
            "X-Request-Id": uuid.uuid4().hex,
        }
        if if_match:
            headers["If-Match"] = if_match
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        try:
            with httpx.Client(
                timeout=self.timeout_seconds,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = client.request(method, f"{self.base}{path}", headers=headers, json=body)
        except (httpx.HTTPError, OSError) as exc:
            raise GrowthSourceUnavailable("growth source unavailable") from exc
        if not response_within_limit(response, max_bytes=MAX_SOURCE_RESPONSE_BYTES):
            raise GrowthSourceUnavailable("growth response too large")
        status = response.status_code
        if status in {401, 500, 502, 503, 504} or status >= 500:
            raise GrowthSourceUnavailable("growth source unavailable")
        if status == 403:
            raise GrowthSourceDenied("growth source denied")
        try:
            payload = response.json()
        except ValueError as exc:
            raise GrowthSourceUnavailable("growth response invalid") from exc
        if not isinstance(payload, dict):
            raise GrowthSourceUnavailable("growth response invalid")
        if status in _SAFE_ERROR_DETAIL:
            return GrowthResult(status=status, body={"detail": _SAFE_ERROR_DETAIL[status]})
        if status not in {200, 201}:
            raise GrowthSourceUnavailable("growth source unavailable")
        result_headers: dict[str, str] = {}
        etag = response.headers.get("etag")
        if etag:
            result_headers["ETag"] = etag
        return GrowthResult(status=status, body=payload, headers=result_headers)


def build_growth_source(settings: Settings) -> GrowthSource:
    """Build the configured source. Production/staging and partial config fail closed."""
    if settings.app_env not in {"development", "test"}:
        return UnavailableGrowthSource()
    if not settings.career_source_base:
        return UnavailableGrowthSource()
    if len(settings.career_source_jwt_secret) < 32 or not settings.career_source_jwt_issuer:
        return UnavailableGrowthSource()
    try:
        return HttpGrowthSource(
            base=settings.career_source_base,
            jwt_secret=settings.career_source_jwt_secret,
            jwt_issuer=settings.career_source_jwt_issuer,
            audience=settings.career_source_audience,
            allowed_hosts=settings.career_allowed_hosts,
        )
    except ValueError:
        return UnavailableGrowthSource()


def validate_growth_response(status: int, body: dict[str, Any], *, expect_items: bool = False) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise GrowthSourceUnavailable("growth response invalid")
    if status in {200, 201} and expect_items:
        items = body.get("items")
        if not isinstance(items, list):
            raise GrowthSourceUnavailable("growth response invalid")
    return body
