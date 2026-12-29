"""Fail-closed validation for cross-product source contracts (006A).

Only contract *references* live here. Values such as secrets are never stored or
returned. A source may issue real requests only when every required contract
field has been supplied and signed off by its owner.
"""

from __future__ import annotations

from typing import Any

REQUIRED_BEFORE_REAL = (
    "owner",
    "authority",
    "deployedSha",
    "approvedOrigin",
    "routes",
    "issuer",
    "audience",
    "secretRef",
    "scopeContract",
    "schemaVersion",
    "revocationContract",
    "ownerApproval",
)

ALLOWED_STATUSES = {"BLOCKED_REAL_SOURCE", "APPROVED_FIXTURE_ONLY", "APPROVED_REAL"}


def missing_contract_fields(source: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    for field in REQUIRED_BEFORE_REAL:
        value = source.get(field)
        if value in (None, "", [], {}):
            missing.append(field)
    if not source.get("evidence"):
        missing.append("evidence")
    return missing


def contract_ready(source: dict[str, Any]) -> bool:
    """True only for a fully signed source; absence of any field stays blocked."""
    if not isinstance(source, dict) or source.get("status") != "APPROVED_REAL":
        return False
    return not missing_contract_fields(source)


def validate_source_gate(manifest: dict[str, Any]) -> dict[str, Any]:
    sources = manifest.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError("source gate manifest has no sources")
    products: set[str] = set()
    items: list[dict[str, Any]] = []
    for source in sources:
        if not isinstance(source, dict):
            raise ValueError("source entry must be object")
        product = str(source.get("product") or "").strip()
        if not product or product in products:
            raise ValueError("source product missing or duplicated")
        products.add(product)
        status = str(source.get("status") or "")
        if status not in ALLOWED_STATUSES:
            raise ValueError(f"unknown source status for {product}")
        missing = missing_contract_fields(source)
        ready = contract_ready(source)
        if ready and missing:
            raise ValueError("contract_ready inconsistent")
        if status == "APPROVED_REAL" and not ready:
            raise ValueError(f"{product} claims APPROVED_REAL without complete signed contract")
        secret_ref = source.get("secretRef")
        if isinstance(secret_ref, str) and any(token in secret_ref.lower() for token in ("password=", "token=", "secret=")):
            raise ValueError("secretRef must be a reference, not a value")
        items.append(
            {
                "product": product,
                "status": status if not ready else "READY",
                "ready": ready,
                "missingFields": missing,
                "routes": list(source.get("routes") or []),
            }
        )
    return {
        "ok": True,
        "allBlocked": all(not item["ready"] for item in items),
        "sources": items,
    }
