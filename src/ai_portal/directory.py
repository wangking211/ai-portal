from __future__ import annotations

import time
from typing import Any

import httpx

from .config import Settings


class DirectoryUnavailable(RuntimeError):
    pass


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

    def lookup(self, subject_id: str, *, max_age: float | None = None) -> dict[str, Any] | None:
        ttl = self.settings.revocation_sla_seconds if max_age is None else max_age
        ttl = min(float(ttl), 60.0)
        cached = self._cache.get(subject_id)
        now = time.time()
        if cached and now - cached[0] <= ttl:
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
        payload = None if response.status_code == 404 else response.json()
        if payload and payload.get("status") != "active":
            payload = None
        self._cache[subject_id] = (now, payload)
        return payload

    def invalidate(self, subject_id: str | None = None) -> None:
        if subject_id:
            self._cache.pop(subject_id, None)
        else:
            self._cache.clear()
