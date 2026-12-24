"""Read-only product projection. Not a second global registry authority."""

from __future__ import annotations

from typing import Any

PRODUCTS: list[dict[str, Any]] = [
    {
        "productId": "aicourse",
        "displayName": "AICourse",
        "launchUrl": "http://127.0.0.1:8080/rp/aicourse",
        "oidcClientId": "aicourse-local",
        "audience": "aicourse-api",
        "entitlement": "aicourse.access",
        "status": "local-rp",
        "summary": "课程、报名与教务。本地 RP 仅用于 G1，不是生产 AICourse。",
    },
    {
        "productId": "deeptutor",
        "displayName": "DeepTutor",
        "launchUrl": "http://127.0.0.1:8080/rp/deeptutor",
        "oidcClientId": "deeptutor-local",
        "audience": "deeptutor-api",
        "entitlement": "deeptutor.access",
        "status": "local-rp",
        "summary": "学习辅导。本地 RP 仅用于 G1，不是生产 DeepTutor。",
    },
    {
        "productId": "reading-intelligence",
        "displayName": "Reading Intelligence",
        "launchUrl": None,
        "oidcClientId": None,
        "audience": None,
        "entitlement": "ri.access",
        "status": "pending-real-integration",
        "summary": "待接入。",
    },
]


def product_by_id(product_id: str) -> dict[str, Any] | None:
    for item in PRODUCTS:
        if item["productId"] == product_id:
            return item
    return None


def entitled_products(entitlements: list[str]) -> list[dict[str, Any]]:
    allowed = set(entitlements)
    return [item for item in PRODUCTS if item["entitlement"] in allowed and item.get("launchUrl")]
