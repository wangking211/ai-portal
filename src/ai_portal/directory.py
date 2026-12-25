from __future__ import annotations

import time
from typing import Any

import httpx

from .config import Settings


class DirectoryUnavailable(RuntimeError):
    pass


def _valid_user(payload: Any, *, issuer: str, subject_id: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise DirectoryUnavailable("directory payload invalid")
    if payload.get("issuer") != issuer or payload.get("sub") != subject_id or payload.get("subjectId") != subject_id:
        raise DirectoryUnavailable("directory identity mismatch")
    if not isinstance(payload.get("tenantId"), str) or not payload["tenantId"]:
        raise DirectoryUnavailable("directory tenant missing")
    if payload.get("status") not in {"active", "disabled", "frozen"}:
        raise DirectoryUnavailable("directory status invalid")
    if not isinstance(payload.get("roles"), list) or not all(isinstance(item, str) for item in payload["roles"]):
        raise DirectoryUnavailable("directory roles invalid")
    orgs = payload.get("organizations")
    if not isinstance(orgs, list) or not all(isinstance(item, dict) and item.get("organization_id") for item in orgs):
        raise DirectoryUnavailable("directory organizations invalid")
    sids = payload.get("activeSids")
    if not isinstance(sids, list) or not all(isinstance(item, str) for item in sids):
        raise DirectoryUnavailable("directory session list invalid")
    return payload


class DirectoryClient:
    def __init__(self, settings: Settings, token: str):
        self.settings = settings
        self.token = token
        self._cache: dict[str, tuple[float, dict[str, Any] | None]] = {}

    def ping(self) -> None:
        try:
            response = httpx.get(
                f"{self.settings.auth_issuer}/internal/directory/health",
                headers={"Authorization": f"Bearer {self.token}"},
                timeout=2.0,
            )
        except httpx.HTTPError as exc:
            raise DirectoryUnavailable("directory unreachable") from exc
        if response.status_code != 200:
            raise DirectoryUnavailable("directory unauthorized or unavailable")

    def _cache_key(self, subject_id: str) -> str:
        return f"{self.settings.auth_issuer}:{subject_id}"

    def lookup(self, subject_id: str, *, max_age: float | None = None) -> dict[str, Any] | None:
        ttl = self.settings.revocation_sla_seconds if max_age is None else max_age
        ttl = min(float(ttl), 60.0)
        now = time.monotonic()
        self._cache = {key: value for key, value in self._cache.items() if now - value[0] <= 60.0}
        cached = self._cache.get(self._cache_key(subject_id))
        if cached and ttl > 0 and now - cached[0] <= ttl:
            return cached[1]
        try:
            response = httpx.get(
                f"{self.settings.auth_issuer}/internal/directory/users/{subject_id}",
                headers={"Authorization": f"Bearer {self.token}"},
                timeout=3.0,
            )
        except httpx.HTTPError as exc:
            raise DirectoryUnavailable("directory unreachable") from exc
        if response.status_code in {401, 403}:
            raise DirectoryUnavailable("directory authentication failed")
        if response.status_code >= 500:
            raise DirectoryUnavailable("directory error")
        if response.status_code == 404:
            payload = None
        elif response.status_code != 200:
            raise DirectoryUnavailable("directory unexpected status")
        else:
            try:
                raw = response.json()
            except ValueError as exc:
                raise DirectoryUnavailable("directory json invalid") from exc
            payload = _valid_user(raw, issuer=self.settings.auth_issuer, subject_id=subject_id)
            if payload.get("status") != "active":
                payload = None
        self._cache[self._cache_key(subject_id)] = (now, payload)
        return payload

    def invalidate(self, subject_id: str | None = None) -> None:
        if subject_id:
            self._cache.pop(self._cache_key(subject_id), None)
        else:
            self._cache.clear()
