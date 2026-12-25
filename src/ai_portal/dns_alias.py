from __future__ import annotations

import os
import socket
from typing import Any

_INSTALLED = False
_ORIGINAL = socket.getaddrinfo


def _alias_map() -> dict[str, str]:
    raw = os.environ.get("AI_PORTAL_DNS_ALIAS", "").strip()
    mapping: dict[str, str] = {}
    if not raw:
        return mapping
    for item in raw.split(","):
        if "=" not in item:
            continue
        host, target = item.split("=", 1)
        host = host.strip().lower()
        target = target.strip()
        if host and target:
            mapping[host] = target
    return mapping


def install_dns_alias() -> None:
    global _INSTALLED
    mapping = _alias_map()
    wildcard = mapping.get("*.portal.test")
    if _INSTALLED or (not mapping and not wildcard):
        return

    def _patched(host: Any, port: Any, *args: Any, **kwargs: Any):
        name = host.decode("ascii") if isinstance(host, bytes) else host
        if isinstance(name, str):
            lowered = name.lower().rstrip(".")
            target = mapping.get(lowered)
            if target is None and wildcard and lowered.endswith(".portal.test"):
                target = wildcard
            if target:
                host = target
        return _ORIGINAL(host, port, *args, **kwargs)

    socket.getaddrinfo = _patched  # type: ignore[assignment]
    _INSTALLED = True
