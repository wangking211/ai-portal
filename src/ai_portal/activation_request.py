"""Strict, bounded, non-reflecting input contract for R3 activation administration."""
from __future__ import annotations

import json
import re
from typing import Any

MAX_BODY_BYTES = 64 * 1024
MAX_GENERATION = (1 << 63) - 2  # reserve one increment within SQLite INTEGER
_ID = re.compile(r"[A-Za-z0-9_.:-]{1,160}\Z")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
LOCALES = {"zh-CN", "en-US"}

class ActivationRequestError(ValueError):
    def __init__(self, code: str = "invalid_activation_request", status: int = 422):
        self.code, self.status = code, status
        super().__init__(code)

def _invalid():
    raise ActivationRequestError()

def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _invalid()
        result[key] = value
    return result

def _strict_text(value: Any, maximum: int) -> str:
    if type(value) is not str or not value or len(value) > maximum or not value.strip():
        _invalid()
    if any(ord(ch) < 32 or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF for ch in value):
        _invalid()
    return value

def _identifier(value: Any) -> str:
    value = _strict_text(value, 160)
    if not _ID.fullmatch(value):
        _invalid()
    return value

def _digest(value: Any) -> str:
    value = _strict_text(value, 71)
    if not _DIGEST.fullmatch(value):
        _invalid()
    return value

def _integer(value: Any, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        _invalid()
    return value

def validate_locale(value: Any) -> str:
    if type(value) is not str or value not in LOCALES:
        _invalid()
    return value

def _redirects(value: Any) -> list[dict[str, str]]:
    if type(value) is not list or len(value) > 100:
        _invalid()
    result = []
    for item in value:
        if type(item) is not dict or set(item) != {"from", "to"}:
            _invalid()
        result.append({k: _strict_text(item[k], 512) for k in ("from", "to")})
    return result

_FIELDS = {
    "prepare": ({"runId", "expectedGeneration"}, {"locale", "redirects"}),
    "review": ({"candidateId", "digest"}, {"expiresSeconds"}),
    "activate": ({"candidateId", "digest", "approvalRef", "expectedGeneration", "idempotencyKey"}, set()),
    "rollback": ({"priorActivationId", "expectedGeneration", "reason", "idempotencyKey"}, {"locale"}),
}

def decode_activation_request(operation: str, raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_BODY_BYTES:
        raise ActivationRequestError("activation_body_too_large", 413)
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_constant=lambda _: _invalid())
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ActivationRequestError() from exc
    if type(value) is not dict or operation not in _FIELDS:
        _invalid()
    required, optional = _FIELDS[operation]
    if not required <= set(value) or set(value) - required - optional:
        _invalid()
    result = {}
    for key, val in value.items():
        if key in {"runId", "candidateId", "approvalRef", "priorActivationId", "idempotencyKey"}:
            result[key] = _identifier(val)
        elif key == "digest":
            result[key] = _digest(val)
        elif key == "expectedGeneration":
            result[key] = _integer(val, 0, MAX_GENERATION)
        elif key == "expiresSeconds":
            result[key] = _integer(val, 1, 7200)
        elif key == "locale":
            result[key] = validate_locale(val)
        elif key == "reason":
            result[key] = _strict_text(val, 500).strip()
        elif key == "redirects":
            result[key] = _redirects(val)
    if operation in {"prepare", "rollback"}:
        result.setdefault("locale", "zh-CN")
    if operation == "review":
        result.setdefault("expiresSeconds", 3600)
    return result
