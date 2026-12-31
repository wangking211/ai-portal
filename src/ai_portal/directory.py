from __future__ import annotations

import time
from typing import Any

import httpx

from .config import Settings
from .http_opts import httpx_kwargs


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
    if not isinstance(orgs, list) or not all(isinstance(item, dict) and isinstance(item.get("organization_id"), str) and item.get("organization_id") for item in orgs):
        raise DirectoryUnavailable("directory organizations invalid")
    if len({item["organization_id"] for item in orgs}) != len(orgs):
        raise DirectoryUnavailable("directory organizations duplicate")
    for item in orgs:
        if "active" in item and not isinstance(item.get("active"), bool):
            raise DirectoryUnavailable("directory organization active invalid")
        if "status" in item and (not isinstance(item.get("status"), str) or not item.get("status")):
            raise DirectoryUnavailable("directory organization status invalid")
        for key in ("entitlements", "revokedEntitlements"):
            if key in item and (
                not isinstance(item.get(key), list)
                or not all(isinstance(value, str) and value for value in item.get(key) or [])
            ):
                raise DirectoryUnavailable("directory organization entitlements invalid")
    if "revokedEntitlements" in payload and (
        not isinstance(payload.get("revokedEntitlements"), list)
        or not all(isinstance(value, str) and value for value in payload.get("revokedEntitlements") or [])
    ):
        raise DirectoryUnavailable("directory revoked entitlements invalid")
    sids = payload.get("activeSids")
    if not isinstance(sids, list) or not all(isinstance(item, str) for item in sids):
        raise DirectoryUnavailable("directory session list invalid")
    return payload


class DirectoryClient:
    """Authorization directory adapter. Fixture IdP still serves /internal/directory.

    Canonical OIDC issuer and directory base are independent so a later mature
    provider can keep issuer claims while directory lookup uses a separate URL.
    Missing sid/activeSids fail closed; this adapter never invents session ids.
    """

    def __init__(self, settings: Settings, token: str):
        self.settings = settings
        self.token = token
        self._cache: dict[str, tuple[float, dict[str, Any] | None]] = {}
        self._client: httpx.Client | None = None

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(**httpx_kwargs(timeout=3.0))
        return self._client

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def _directory_base(self) -> str:
        return self.settings.directory_base or self.settings.auth_issuer

    def ping(self) -> None:
        try:
            response = self._http().get(
                f"{self._directory_base()}/internal/directory/health",
                headers={"Authorization": f"Bearer {self.token}"},
                timeout=2.0,
            )
        except httpx.HTTPError as exc:
            raise DirectoryUnavailable("directory unreachable") from exc
        if response.status_code != 200:
            raise DirectoryUnavailable("directory unauthorized or unavailable")

    def _cache_key(self, subject_id: str) -> str:
        return f"{self.settings.auth_issuer}:{self._directory_base()}:{subject_id}"

    def lookup(self, subject_id: str, *, max_age: float | None = None) -> dict[str, Any] | None:
        ttl = self.settings.directory_cache_ttl_seconds if max_age is None else max_age
        ttl = min(float(ttl), float(self.settings.directory_cache_ttl_seconds))
        now = time.monotonic()
        self._cache = {
            key: value
            for key, value in self._cache.items()
            if now - value[0] <= float(self.settings.directory_cache_ttl_seconds)
        }
        cached = self._cache.get(self._cache_key(subject_id))
        if cached and ttl > 0 and now - cached[0] <= ttl:
            return cached[1]
        try:
            response = self._http().get(
                f"{self._directory_base()}/internal/directory/users/{subject_id}",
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
