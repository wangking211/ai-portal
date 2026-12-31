from __future__ import annotations

import ipaddress
from dataclasses import dataclass

from .content_schema import ALLOWED_BLOCK_TYPES

SINGLE_HOSTS = {"127.0.0.1", "localhost", "testserver"}

PUBLIC_PREFIXES = (
    "/",
)
WORKSPACE_PREFIXES = (
    "/",
    "/workspace",
    "/api/me",
    "/api/me/growth",
    "/api/apps",
    "/api/my-services",
    "/api/org",
    "/api/csrf",
    "/api/workspace",
    "/auth",
)
ADMIN_PREFIXES = (
    "/",
    "/admin",
    "/api/admin",
    "/api/me",
    "/api/csrf",
    "/auth",
    "/preview",
    "/admin/preview",
    "/media",
)
RP_PREFIXES = ("/rp",)


@dataclass(frozen=True)
class HostBinding:
    host: str
    site_id: str
    surface: str
    tenant_id: str
    locale: str
    theme: str
    canonical_base: str | None = None
    canonical_origin: str | None = None
    redirect_policy: str = "none"
    is_primary: bool = True


def normalize_host(raw: str | None) -> str:
    if not raw:
        return ""
    host = raw.split(",")[0].strip().lower()
    if host.startswith("["):
        return host
    return host.split(":")[0]


def _ip_allowed(client_ip: str | None, cidrs: tuple[str, ...]) -> bool:
    if not client_ip or not cidrs:
        return False
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    for item in cidrs:
        try:
            if address in ipaddress.ip_network(item, strict=False):
                return True
        except ValueError:
            continue
    return False


def _is_loopback(client_ip: str | None) -> bool:
    if not client_ip:
        return False
    try:
        return ipaddress.ip_address(client_ip).is_loopback
    except ValueError:
        return False


def resolve_request_host(
    *,
    host_header: str | None,
    forwarded_host: str | None,
    trusted_proxy: bool,
    client_ip: str | None = None,
    trusted_cidrs: tuple[str, ...] = (),
    allow_internal_forwarded: bool = False,
) -> str:
    if forwarded_host and trusted_proxy and _ip_allowed(client_ip, trusted_cidrs):
        return normalize_host(forwarded_host)
    if forwarded_host and allow_internal_forwarded and _is_loopback(client_ip):
        return normalize_host(forwarded_host)
    return normalize_host(host_header)


def _matches(path: str, prefixes: tuple[str, ...]) -> bool:
    if path == "/":
        return True
    for prefix in prefixes:
        if prefix == "/":
            continue
        if path == prefix or path.startswith(prefix + "/"):
            return True
    return False


def surface_allows(surface: str, path: str, *, local_rp_enabled: bool, single_host: bool) -> bool:
    if path in {"/health", "/ready"} or path.startswith("/static/"):
        return True
    if single_host:
        if path.startswith("/rp") and not local_rp_enabled:
            return False
        return True
    if surface == "public":
        if path.startswith("/api/public") or path in {"/sitemap.xml", "/robots.txt"} or path.startswith("/preview"):
            return True
        if path.startswith("/api/test/"):
            return True
        if path.startswith("/api/") or path.startswith("/auth") or path.startswith("/admin") or path.startswith("/workspace") or path.startswith("/rp"):
            return False
        return True
    if surface == "workspace":
        if path.startswith("/rp") and local_rp_enabled:
            return True
        return _matches(path, WORKSPACE_PREFIXES)
    if surface == "admin":
        if path == "/api/me/growth" or path.startswith("/api/me/growth/"):
            return False
        return _matches(path, ADMIN_PREFIXES)
    return False
