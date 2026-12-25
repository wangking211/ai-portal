from __future__ import annotations

import os
from typing import Any


def tls_verify() -> bool | str:
    ca_file = os.environ.get("AI_PORTAL_TLS_CA_FILE") or os.environ.get("SSL_CERT_FILE") or ""
    if ca_file:
        return ca_file
    return True


def httpx_kwargs(**extra: Any) -> dict[str, Any]:
    options: dict[str, Any] = {"trust_env": False, "verify": tls_verify()}
    options.update(extra)
    return options
