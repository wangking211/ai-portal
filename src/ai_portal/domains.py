from __future__ import annotations

import hashlib
import ipaddress
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

RESERVED_HOSTS = {
    "read.mizhike.com",
    "teacher.mizhike.com",
    "mtutor.mizhike.com",
    "mindos.mizhike.com",
    "career.mizhike.com",
}
PROPOSED_SHARED_HOSTS = {
    "app.mizhike.com",
    "auth.mizhike.com",
    "admin.mizhike.com",
}
EDUCATION_HOSTS = {"mizhike.com", "www.mizhike.com"}
CORPORATE_HOSTS = {"www.zxixing.com", "zxixing.com"}
HOST_RE = re.compile(r"^(?=.{1,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(?:\.(?!-)[a-z0-9-]{1,63}(?<!-))+$")
CHALLENGE_TTL = timedelta(hours=24)
MARKETING_QUERY_KEYS = {"utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "gclid"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_challenge(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_challenge() -> tuple[str, str, str]:
    token = secrets.token_urlsafe(24)
    expires = (utcnow() + CHALLENGE_TTL).isoformat()
    return token, hash_challenge(token), expires


def canonicalize_public_host(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    if not value:
        raise ValueError("host required")
    if "://" in value or "/" in value or "?" in value or "#" in value or "@" in value or "\\" in value:
        raise ValueError("host must be a bare FQDN")
    if value.startswith("[") or value.count(":") > 0:
        raise ValueError("host must not include a port or IP literal")
    try:
        ipaddress.ip_address(value)
    except ValueError:
        pass
    else:
        raise ValueError("IP addresses cannot be bound as public hosts")
    try:
        ascii_host = value.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("invalid IDNA host") from exc
    if ascii_host != value and any(ord(char) > 127 for char in value):
        value = ascii_host
    if not HOST_RE.fullmatch(value):
        raise ValueError("host must be a canonical FQDN")
    if value in RESERVED_HOSTS:
        raise ValueError("reserved product host")
    if value in PROPOSED_SHARED_HOSTS:
        raise ValueError("shared auth/workspace/admin origin requires a separate ADR")
    return value


def public_binding_ready(row: dict[str, Any] | Any) -> bool:
    keys = row.keys() if hasattr(row, "keys") else row
    verification = row["verification_state"] if "verification_state" in keys else ("verified" if row["verified_at"] else "unverified")
    tls_state = row["tls_state"] if "tls_state" in keys else "ready"
    return verification == "verified" and tls_state == "ready" and bool(row["verified_at"])


def allowed_marketing_query(query: str) -> str:
    if not query:
        return ""
    kept: list[str] = []
    for part in query.split("&"):
        if not part or "=" not in part:
            continue
        key, value = part.split("=", 1)
        if key in MARKETING_QUERY_KEYS and value and "/" not in value and "\\" not in value:
            kept.append(f"{key}={value}")
    return "&".join(kept)
