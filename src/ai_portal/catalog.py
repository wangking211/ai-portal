"""Read-only product projection. Not a second global registry authority."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .config import Settings
from .paths import REPO_ROOT
from .sso_policy import exact_launch, launch_path_key, safe_launch_url


class CatalogUntrusted(RuntimeError):
    pass


def _canonical(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def snapshot_digest(products: list[dict[str, Any]]) -> str:
    return hashlib.sha256(_canonical(products).encode("utf-8")).hexdigest()


def envelope_digest(payload: dict[str, Any]) -> str:
    body = {key: value for key, value in payload.items() if key not in {"digest", "signature"}}
    return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _valid_launch_path(value: Any) -> bool:
    if not isinstance(value, str) or not value.startswith("/") or value.startswith("//"):
        return False
    if any(ord(char) <= 32 or ord(char) == 127 or char in "\\%#" for char in value):
        return False
    path_part = value.split("?", 1)[0]
    return bool(path_part) and "//" not in path_part and ".." not in path_part.split("/")


def _local_products(settings: Settings) -> list[dict[str, Any]]:
    base = settings.portal_public_base
    products = [
        {
            "productId": "aicourse",
            "displayName": "AICourse",
            "launchUrl": f"{base}/rp/aicourse" if settings.local_rp_enabled else None,
            "allowedPaths": ["/rp/aicourse"] if settings.local_rp_enabled else None,
            "category": "教育学习",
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
            "allowedPaths": ["/rp/deeptutor"] if settings.local_rp_enabled else None,
            "category": "教育学习",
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
            "allowedPaths": None,
            "category": "知识智能",
            "oidcClientId": None,
            "audience": None,
            "entitlement": "ri.access",
            "status": "pending-real-integration",
            "integrationStatus": "pending",
            "summary": "待接入。",
        },
    ]
    return products


def _pending_products() -> list[dict[str, Any]]:
    return [
        {
            "productId": "aicourse",
            "displayName": "AICourse",
            "launchUrl": None,
            "allowedPaths": None,
            "category": "教育学习",
            "oidcClientId": None,
            "audience": "aicourse-api",
            "entitlement": "aicourse.access",
            "status": "pending-real-integration",
            "integrationStatus": "pending",
            "summary": "待接入。注册表快照未验证，不提供启动地址。",
        },
        {
            "productId": "deeptutor",
            "displayName": "DeepTutor",
            "launchUrl": None,
            "allowedPaths": None,
            "category": "教育学习",
            "oidcClientId": None,
            "audience": "deeptutor-api",
            "entitlement": "deeptutor.access",
            "status": "pending-real-integration",
            "integrationStatus": "pending",
            "summary": "待接入。注册表快照未验证，不提供启动地址。",
        },
        {
            "productId": "reading-intelligence",
            "displayName": "Reading Intelligence",
            "launchUrl": None,
            "allowedPaths": None,
            "category": "知识智能",
            "oidcClientId": None,
            "audience": None,
            "entitlement": "ri.access",
            "status": "pending-real-integration",
            "integrationStatus": "pending",
            "summary": "待接入。",
        },
    ]


ALLOWED_SNAPSHOT_FIELDS = {
    "schemaVersion",
    "revision",
    "sourceCommit",
    "issuedAt",
    "expiresAt",
    "products",
    "digest",
    "signature",
}
ALLOWED_PRODUCT_FIELDS = {
    "productId",
    "displayName",
    "launchUrl",
    "allowedPaths",
    "category",
    "oidcClientId",
    "audience",
    "entitlement",
    "status",
    "integrationStatus",
    "summary",
    "allowedOrigin",
}
ALLOWED_PRODUCT_STATUSES = {
    "local-rp",
    "pending",
    "pending-real-integration",
    "active",
    "ready",
}


def verify_snapshot(
    payload: dict[str, Any],
    *,
    trusted_digest: str = "",
    test_hmac_key: str = "",
) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        raise CatalogUntrusted("snapshot must be an object")
    unknown = set(payload) - ALLOWED_SNAPSHOT_FIELDS
    if unknown:
        raise CatalogUntrusted("snapshot has unknown fields")
    if payload.get("schemaVersion") != "portal-registry-v1":
        raise CatalogUntrusted("snapshot schema rejected")
    products = payload.get("products")
    if not isinstance(products, list) or not products:
        raise CatalogUntrusted("snapshot products missing")
    ids = []
    for item in products:
        if not isinstance(item, dict):
            raise CatalogUntrusted("snapshot product ids invalid")
        product_id = item.get("productId")
        if not isinstance(product_id, str) or not product_id:
            raise CatalogUntrusted("snapshot product ids invalid")
        ids.append(product_id)
    if len(set(ids)) != len(ids):
        raise CatalogUntrusted("snapshot product ids invalid")
    digest = str(payload.get("digest") or "")
    if not digest or digest != envelope_digest(payload):
        raise CatalogUntrusted("snapshot digest mismatch")
    try:
        issued = _parse_time(payload.get("issuedAt") if isinstance(payload.get("issuedAt"), str) else None)
        expires = _parse_time(payload.get("expiresAt") if isinstance(payload.get("expiresAt"), str) else None)
    except ValueError as exc:
        raise CatalogUntrusted("snapshot time window invalid") from exc
    now = datetime.now(timezone.utc)
    if not issued or not expires or expires <= issued or expires < now or issued > now:
        raise CatalogUntrusted("snapshot time window invalid")
    source = payload.get("sourceCommit")
    revision = payload.get("revision")
    if not isinstance(source, str) or not source or not isinstance(revision, str) or not revision:
        raise CatalogUntrusted("snapshot source missing")
    signature = str(payload.get("signature") or "")
    trusted = bool(trusted_digest) and digest == trusted_digest
    if test_hmac_key and signature:
        expected = hashlib.sha256(f"{test_hmac_key}:{digest}".encode("utf-8")).hexdigest()
        trusted = trusted or signature == expected
    if not trusted:
        raise CatalogUntrusted("snapshot source is not pinned or signed")
    for item in products:
        extra = set(item) - ALLOWED_PRODUCT_FIELDS
        if extra:
            raise CatalogUntrusted("product has unknown fields")
        status = item.get("status")
        if not isinstance(status, str) or status not in ALLOWED_PRODUCT_STATUSES:
            raise CatalogUntrusted("product status invalid")
        category = item.get("category")
        if category is not None and (
            not isinstance(category, str) or not category.strip() or len(category) > 80
        ):
            raise CatalogUntrusted("product category invalid")
        url = item.get("launchUrl")
        if url is not None and not isinstance(url, str):
            raise CatalogUntrusted("invalid launch url")
        if status in {"pending", "pending-real-integration"} and url:
            raise CatalogUntrusted("pending product must not expose launch url")
        allowed_paths = item.get("allowedPaths")
        if allowed_paths is not None:
            if (
                not isinstance(allowed_paths, list)
                or not allowed_paths
                or not all(_valid_launch_path(path) for path in allowed_paths)
                or len(set(allowed_paths)) != len(allowed_paths)
            ):
                raise CatalogUntrusted("launch paths invalid")
            if not url:
                raise CatalogUntrusted("allowed paths require launch url")
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.username or parsed.password:
            raise CatalogUntrusted("launch url must not contain userinfo")
        if parsed.scheme not in {"https", "http"} or not parsed.hostname:
            raise CatalogUntrusted("invalid launch url")
        if parsed.hostname in {"127.0.0.1", "localhost"} and parsed.scheme != "http":
            raise CatalogUntrusted("invalid local launch url")
        allowed_origin = item.get("allowedOrigin")
        if not isinstance(allowed_origin, str) or allowed_origin != f"{parsed.scheme}://{parsed.netloc}":
            raise CatalogUntrusted("launch origin is not independently allowlisted")
        if any(ord(char) <= 32 or ord(char) == 127 or char in "\\%" for char in url) or "#" in url or url.startswith("//"):
            raise CatalogUntrusted("invalid launch url")
        if ".." in parsed.path.split("/"):
            raise CatalogUntrusted("invalid launch url path")
        path_key = launch_path_key(url)
        if path_key is None:
            raise CatalogUntrusted("invalid launch url path")
        if allowed_paths is not None and path_key not in set(allowed_paths):
            raise CatalogUntrusted("launch path is not allowlisted")
    return products


def load_catalog(settings: Settings) -> list[dict[str, Any]]:
    snapshot = Path(settings.data_dir) / "registry-snapshot.json"
    platform = REPO_ROOT.parents[1] / "platform" / "product-registry" / "registry.json"
    products: list[dict[str, Any]]
    source = "local-fixture"
    registry_revision = "local-dev"
    digest = None
    if snapshot.exists():
        payload = None
        try:
            payload = json.loads(snapshot.read_text(encoding="utf-8"))
            products = verify_snapshot(
                payload,
                trusted_digest=settings.registry_trusted_digest,
                test_hmac_key=settings.registry_test_hmac_key if settings.is_dev_like else "",
            )
            source = "pinned-digest" if settings.registry_trusted_digest else "test-signed-fixture"
            registry_revision = str(payload.get("revision") or "snapshot")
            digest = payload.get("digest")
        except (CatalogUntrusted, json.JSONDecodeError, TypeError, ValueError, OSError):
            malformed = payload is None or not isinstance(payload, dict)
            if malformed or not settings.is_dev_like:
                products = _pending_products()
                source = "unverified-fail-closed"
                registry_revision = "rejected"
            else:
                products = _local_products(settings)
                source = "unverified-snapshot-ignored"
                registry_revision = str(payload.get("revision") or "unverified") if isinstance(payload, dict) else "unverified"
    elif settings.is_dev_like:
        products = _local_products(settings)
        if platform.exists():
            source = "platform-registry-unpinned"
            registry_revision = "unpinned-local-read"
    else:
        products = _pending_products()
        source = "unverified-fail-closed"
        registry_revision = "missing"
    for item in products:
        item["registrySource"] = source
        item["registryRevision"] = registry_revision
        item["registryDigest"] = digest
        if (
            not item.get("allowedOrigin")
            and item.get("launchUrl")
            and settings.is_dev_like
            and item.get("status") == "local-rp"
        ):
            parsed = urlparse(item["launchUrl"])
            item["allowedOrigin"] = f"{parsed.scheme}://{parsed.netloc}"
    return products


def product_by_id(settings: Settings, product_id: str) -> dict[str, Any] | None:
    for item in load_catalog(settings):
        if item["productId"] == product_id:
            return item
    return None


def classify_product(settings: Settings, item: dict[str, Any], *, entitled: bool) -> dict[str, Any]:
    """Attach one shared app status/reason used by list and launch endpoints."""
    pending = item.get("status") in {"pending", "pending-real-integration"} or not item.get("launchUrl")
    allowed = bool(entitled and not pending and launch_allowed(settings, item))
    if allowed:
        app_status = "allowed"
        reason = ""
    elif pending:
        app_status = "not_connected"
        reason = "应用入口待接入或尚未通过审核"
    elif not entitled:
        app_status = "not_entitled"
        reason = "当前组织未开通该应用"
    else:
        app_status = "unavailable"
        reason = "应用启动地址未通过审核或暂不可用"
    return {
        **item,
        "entitled": bool(entitled),
        "launchable": allowed,
        "appStatus": app_status,
        "reason": reason,
        # Non-allowed states must never expose a launchable URL or client hint.
        **({"launchUrl": None} if not allowed else {}),
        **({"oidcClientId": None} if not allowed else {}),
    }


def discoverable_products(settings: Settings, entitlements: list[str]) -> list[dict[str, Any]]:
    allowed = set(entitlements)
    return [classify_product(settings, item, entitled=item["entitlement"] in allowed) for item in load_catalog(settings)]


def entitled_products(settings: Settings, entitlements: list[str]) -> list[dict[str, Any]]:
    allowed = set(entitlements)
    visible = []
    for item in discoverable_products(settings, entitlements):
        if item["entitlement"] in allowed or item["status"] == "pending-real-integration":
            visible.append(item)
    return visible


def launch_allowed(settings: Settings, product: dict[str, Any]) -> bool:
    if product.get("status") in {"pending", "pending-real-integration"}:
        return False
    url = product.get("launchUrl")
    if not isinstance(url, str) or not url:
        return False
    raw_paths = product.get("allowedPaths")
    if raw_paths is None:
        path_key = launch_path_key(url)
        if path_key is None:
            return False
        allowed_paths = [path_key]
    elif (
        not isinstance(raw_paths, (list, tuple))
        or not raw_paths
        or not all(isinstance(path, str) and path for path in raw_paths)
    ):
        return False
    else:
        allowed_paths = list(raw_paths)
    if not safe_launch_url(
        url,
        approved_origin=product.get("allowedOrigin"),
        dev_like=settings.is_dev_like,
        allowed_paths=allowed_paths,
    ):
        return False
    if not settings.is_dev_like:
        origin = product.get("allowedOrigin")
        if not isinstance(origin, str):
            return False
        approved = {f"{origin}{path}" for path in allowed_paths}
        if not exact_launch(url, approved):
            return False
    return True
