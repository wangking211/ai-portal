"""Read-only product projection. Not a second global registry authority."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .config import Settings
from .paths import REPO_ROOT


def _local_products(settings: Settings) -> list[dict[str, Any]]:
    base = settings.portal_public_base
    products = [
        {
            "productId": "aicourse",
            "displayName": "AICourse",
            "launchUrl": f"{base}/rp/aicourse" if settings.local_rp_enabled else None,
            "oidcClientId": "aicourse-local" if settings.local_rp_enabled else None,
            "audience": "aicourse-api",
            "entitlement": "aicourse.access",
            "status": "local-rp" if settings.local_rp_enabled else "pending-real-integration",
            "integrationStatus": "local-dev-rp" if settings.local_rp_enabled else "pending",
            "summary": "课程、报名与教务。本地 RP 仅用于开发联调，不是生产 AICourse。",
        },
        {
            "productId": "deeptutor",
            "displayName": "DeepTutor",
            "launchUrl": f"{base}/rp/deeptutor" if settings.local_rp_enabled else None,
            "oidcClientId": "deeptutor-local" if settings.local_rp_enabled else None,
            "audience": "deeptutor-api",
            "entitlement": "deeptutor.access",
            "status": "local-rp" if settings.local_rp_enabled else "pending-real-integration",
            "integrationStatus": "local-dev-rp" if settings.local_rp_enabled else "pending",
            "summary": "学习辅导。本地 RP 仅用于开发联调，不是生产 DeepTutor。",
        },
        {
            "productId": "reading-intelligence",
            "displayName": "Reading Intelligence",
            "launchUrl": None,
            "oidcClientId": None,
            "audience": None,
            "entitlement": "ri.access",
            "status": "pending-real-integration",
            "integrationStatus": "pending",
            "summary": "待接入。",
        },
    ]
    return products


def load_catalog(settings: Settings) -> list[dict[str, Any]]:
    snapshot = Path(settings.data_dir) / "registry-snapshot.json"
    platform = REPO_ROOT.parents[1] / "platform" / "product-registry" / "registry.json"
    products = _local_products(settings)
    source = "local-fixture"
    registry_revision = "local-dev"
    if snapshot.exists():
        payload = json.loads(snapshot.read_text(encoding="utf-8"))
        registry_revision = str(payload.get("revision") or "snapshot")
        source = "signed-snapshot"
    elif platform.exists() and settings.is_dev_like:
        source = "platform-registry-unpinned"
        registry_revision = "unpinned-local-read"
    for item in products:
        item["registrySource"] = source
        item["registryRevision"] = registry_revision
        item["allowedOrigin"] = None
        if item.get("launchUrl"):
            parsed = urlparse(item["launchUrl"])
            item["allowedOrigin"] = f"{parsed.scheme}://{parsed.netloc}"
    return products


def product_by_id(settings: Settings, product_id: str) -> dict[str, Any] | None:
    for item in load_catalog(settings):
        if item["productId"] == product_id:
            return item
    return None


def entitled_products(settings: Settings, entitlements: list[str]) -> list[dict[str, Any]]:
    allowed = set(entitlements)
    visible = []
    for item in load_catalog(settings):
        entitled = item["entitlement"] in allowed
        launchable = bool(item.get("launchUrl")) and entitled
        if entitled or item["status"] == "pending-real-integration":
            visible.append({**item, "entitled": entitled, "launchable": launchable})
    return [item for item in visible if item["entitled"] or item["status"] == "pending-real-integration"]


def launch_allowed(settings: Settings, product: dict[str, Any]) -> bool:
    url = product.get("launchUrl")
    if not url:
        return False
    parsed = urlparse(url)
    if not settings.is_dev_like:
        if parsed.hostname in {"127.0.0.1", "localhost"} or parsed.scheme != "https":
            return False
    allowed_hosts = {"127.0.0.1", "localhost"} if settings.is_dev_like else set()
    if parsed.hostname not in allowed_hosts and not settings.is_dev_like:
        return False
    if settings.is_dev_like and parsed.hostname not in allowed_hosts:
        return False
    return True
