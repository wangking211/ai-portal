"""PBKDF2 password hashing compatible with platform foundation-auth layout."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets

SCHEME = "pbkdf2_sha256"
DEFAULT_ITERATIONS = 600_000
MIN_ITERATIONS = 100_000
SALT_BYTES = 16
DIGEST_BYTES = 32

_HASH_RE = re.compile(
    r"^(?P<scheme>[a-z0-9_]+)\$(?P<iterations>\d+)\$(?P<salt>[A-Za-z0-9+/=]+)\$(?P<digest>[A-Za-z0-9+/=]+)$"
)


class PasswordPolicyError(ValueError):
    pass


def validate_password(password: str) -> None:
    if len(password) < 10:
        raise PasswordPolicyError("password must be at least 10 characters")


def hash_password(password: str, *, iterations: int | None = None) -> str:
    if iterations is None:
        iterations = int(os.environ.get("AI_PORTAL_PBKDF2_ITERATIONS", str(DEFAULT_ITERATIONS)))
        if iterations < MIN_ITERATIONS:
            iterations = MIN_ITERATIONS
    validate_password(password)
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=DIGEST_BYTES)
    return f"{SCHEME}${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    match = _HASH_RE.match(stored or "")
    if not match or match.group("scheme") != SCHEME:
        return False
    iterations = int(match.group("iterations"))
    if iterations < MIN_ITERATIONS:
        return False
    try:
        salt = bytes.fromhex(match.group("salt"))
        expected = bytes.fromhex(match.group("digest"))
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=len(expected))
    return hmac.compare_digest(actual, expected)
