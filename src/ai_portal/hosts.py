from __future__ import annotations

from dataclasses import dataclass


ALLOWED_BLOCK_TYPES = {
    "hero",
    "cards",
    "product_matrix",
    "cta",
    "lead_form",
    "faq",
}


@dataclass(frozen=True)
class HostBinding:
    host: str
    site_id: str
    surface: str
    tenant_id: str
    locale: str
    theme: str


def normalize_host(raw: str | None) -> str:
    if not raw:
        return ""
    host = raw.split(",")[0].strip().lower()
    if host.startswith("["):
        return host
    return host.split(":")[0]


def resolve_request_host(*, host_header: str | None, forwarded_host: str | None, trusted_proxy: bool) -> str:
    if trusted_proxy and forwarded_host:
        return normalize_host(forwarded_host)
    return normalize_host(host_header)
