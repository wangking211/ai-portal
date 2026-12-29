"""Fail-closed guardrails shared by read-only HTTP source adapters.

Source origins come from operator configuration, never request input, and still every
call is bounded: https only (plain http is tolerated only for loopback fixtures), exact
host allowlist when configured, no redirects, bounded timeout and response size.
"""

from __future__ import annotations

import secrets
from typing import Any, Mapping
from urllib.parse import urlparse

MAX_SOURCE_RESPONSE_BYTES = 512 * 1024
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def validate_source_base(base: str, *, allowed_hosts: tuple[str, ...] = ()) -> str:
    """Return the normalized origin or raise ValueError (mapped to fail-closed by callers)."""
    parsed = urlparse(base or "")
    host = (parsed.hostname or "").lower()
    if not host or parsed.username is not None or parsed.password is not None:
        raise ValueError("source base invalid")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and host in LOOPBACK_HOSTS):
        raise ValueError("source base must be https")
    if parsed.query or parsed.fragment or parsed.path not in {"", "/"}:
        raise ValueError("source base must be an origin")
    if allowed_hosts:
        allowed = {item.strip().lower() for item in allowed_hosts if item.strip()}
        if host not in allowed:
            raise ValueError("source host not allowlisted")
    return base.rstrip("/")


def response_within_limit(response: Any, *, max_bytes: int = MAX_SOURCE_RESPONSE_BYTES) -> bool:
    """Reject declared or actual payloads over the cap. Works with lightweight test doubles."""
    headers: Mapping[str, str] | None = getattr(response, "headers", None)
    if headers:
        raw = headers.get("content-length")
        if raw is not None:
            try:
                if int(raw) > max_bytes:
                    return False
            except (TypeError, ValueError):
                return False
    content = getattr(response, "content", None)
    if isinstance(content, (bytes, bytearray)) and len(content) > max_bytes:
        return False
    return True


def request_id() -> str:
    return secrets.token_hex(12)
