"""R4-05 read-only "My Services" projection BFF.

Portal never creates orders, payments, refunds, grants or usage records.  It
reads already-authorized summaries from the configured authoritative source
(AICourse for this task pack) using the server-side verified scope.  When the
source is not configured or fails validation, every read fails closed with
503 and no service card or launch link is fabricated.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol

from .config import Settings
from .content_authz import SourceDenied, SourceUnavailable, _source_get
from .sso_policy import Scope

PROJECTION_VERSION = "r4-05-v1"
MAX_SERVICES = 100
MAX_COMPONENTS = 20
MAX_EXCEPTIONS = 200
EXPIRING_WINDOW_SECONDS = 14 * 24 * 3600

_SERVICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_PRODUCT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_COMPONENT_TYPE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

SERVICE_STATUSES = {
    "pending",
    "provisioning",
    "active",
    "partially_active",
    "failed",
    "revocation_pending",
    "revoked",
    "expired",
    "completed",
    "refund_pending",
    "refunded",
    "unavailable",
}
COMPONENT_STATUSES = SERVICE_STATUSES
EXCEPTION_STATUSES = {"open", "retrying", "resolved", "dead_letter"}
NEXT_ACTION_KINDS = {"launch", "renew", "detail", "none"}


class ServiceSourceUnavailable(RuntimeError):
    pass


class ServiceSourceDenied(RuntimeError):
    pass


class ServiceProjectionSource(Protocol):
    def list_services(self, scope: Scope) -> dict[str, Any]: ...

    def list_exceptions(self, scope: Scope) -> dict[str, Any]: ...


@dataclass
class UnavailableServiceSource:
    def list_services(self, scope: Scope) -> dict[str, Any]:
        raise ServiceSourceUnavailable("service source unavailable")

    def list_exceptions(self, scope: Scope) -> dict[str, Any]:
        raise ServiceSourceUnavailable("service source unavailable")


@dataclass
class MemoryServiceSource:
    """Test fixture source; never wired as a production default."""

    services: dict[tuple[str, str, str, str], dict[str, Any]] = field(default_factory=dict)
    exceptions: dict[tuple[str, str, str, str], dict[str, Any]] = field(default_factory=dict)
    unavailable: bool = False
    denied: bool = False

    @staticmethod
    def _key(scope: Scope) -> tuple[str, str, str, str]:
        return (scope.issuer, scope.sub, scope.tenant, scope.org)

    def put_services(self, scope: Scope, payload: dict[str, Any]) -> None:
        self.services[self._key(scope)] = copy.deepcopy(payload)

    def put_exceptions(self, scope: Scope, payload: dict[str, Any]) -> None:
        self.exceptions[self._key(scope)] = copy.deepcopy(payload)

    def list_services(self, scope: Scope) -> dict[str, Any]:
        if self.unavailable:
            raise ServiceSourceUnavailable("service source unavailable")
        if self.denied:
            raise ServiceSourceDenied("service source denied")
        payload = self.services.get(self._key(scope))
        return copy.deepcopy(payload) if payload is not None else {"scope": _scope_payload(scope), "services": []}

    def list_exceptions(self, scope: Scope) -> dict[str, Any]:
        if self.unavailable:
            raise ServiceSourceUnavailable("service source unavailable")
        if self.denied:
            raise ServiceSourceDenied("service source denied")
        payload = self.exceptions.get(self._key(scope))
        return copy.deepcopy(payload) if payload is not None else {"scope": _scope_payload(scope), "exceptions": []}


@dataclass
class HttpServiceSource:
    base: str
    service_token: str
    audience: str = "ai-course"
    timeout_seconds: float = 5.0
    services_path: str = "/internal/portal/v1/my-services"
    exceptions_path: str = "/internal/portal/v1/service-exceptions"
    allowed_hosts: tuple[str, ...] = ()

    def _scope_params(self, scope: Scope) -> dict[str, str]:
        return {
            "issuer": scope.issuer,
            "subjectId": scope.sub,
            "tenantId": scope.tenant,
            "organizationId": scope.org,
        }

    def _get(self, path: str, scope: Scope) -> dict[str, Any]:
        try:
            return _source_get(
                self.base,
                path,
                token=self.service_token,
                audience=self.audience,
                timeout=self.timeout_seconds,
                params=self._scope_params(scope),
                allowed_hosts=self.allowed_hosts,
            )
        except SourceDenied as exc:
            raise ServiceSourceDenied("service source denied") from exc
        except SourceUnavailable as exc:
            raise ServiceSourceUnavailable("service source unavailable") from exc

    def list_services(self, scope: Scope) -> dict[str, Any]:
        return self._get(self.services_path, scope)

    def list_exceptions(self, scope: Scope) -> dict[str, Any]:
        return self._get(self.exceptions_path, scope)


def build_service_source(settings: Settings) -> ServiceProjectionSource:
    base = getattr(settings, "service_source_base", "")
    if not base:
        return UnavailableServiceSource()
    return HttpServiceSource(
        base=base,
        service_token=getattr(settings, "service_source_token", ""),
        audience=getattr(settings, "service_source_audience", "ai-course") or "ai-course",
        services_path=getattr(settings, "service_services_path", "/internal/portal/v1/my-services"),
        exceptions_path=getattr(settings, "service_exceptions_path", "/internal/portal/v1/service-exceptions"),
        allowed_hosts=getattr(settings, "service_allowed_hosts", ()),
    )


def scope_payload(scope: Scope) -> dict[str, str]:
    return _scope_payload(scope)


def _scope_payload(scope: Scope) -> dict[str, str]:
    return {"issuer": scope.issuer, "sub": scope.sub, "tenant": scope.tenant, "org": scope.org}


def scope_from_session(settings: Settings, user: dict[str, Any], session: Any) -> Scope:
    def get(key: str, default: Any = None) -> Any:
        if isinstance(session, dict):
            return session.get(key, default)
        try:
            return session[key] if key in session.keys() else default
        except AttributeError:
            return default

    issuer = get("issuer") or settings.auth_issuer
    return Scope(
        issuer=str(issuer),
        sub=str(user.get("subjectId") or ""),
        tenant=str(user.get("tenantId") or ""),
        org=str(get("organization_id") or ""),
    )


def _required_str(payload: dict[str, Any], key: str, *, max_len: int = 200) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > max_len or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ServiceSourceUnavailable(f"service field {key} invalid")
    return value.strip()


def _optional_str(payload: dict[str, Any], key: str, *, max_len: int = 200) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > max_len or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ServiceSourceUnavailable(f"service field {key} invalid")
    text = value.strip()
    return text or None


def _optional_id(value: Any, pattern: re.Pattern[str], field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ServiceSourceUnavailable(f"service field {field_name} invalid")
    return value


def _timestamp(payload: dict[str, Any], key: str) -> datetime | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value or len(value) > 40:
        raise ServiceSourceUnavailable(f"service field {key} invalid")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ServiceSourceUnavailable(f"service field {key} invalid") from exc
    if parsed.tzinfo is None:
        raise ServiceSourceUnavailable(f"service field {key} invalid")
    return parsed.astimezone(timezone.utc)


def _timestamp_text(payload: dict[str, Any], key: str) -> str | None:
    parsed = _timestamp(payload, key)
    return parsed.isoformat() if parsed else None


def _assert_scope(payload: Any, scope: Scope) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ServiceSourceUnavailable("service payload invalid")
    raw_scope = payload.get("scope")
    if not isinstance(raw_scope, dict):
        raise ServiceSourceUnavailable("service scope missing")
    expected = _scope_payload(scope)
    if any(raw_scope.get(key) != value for key, value in expected.items()):
        raise ServiceSourceUnavailable("service scope mismatch")
    return payload


def _normalize_component(raw: Any, *, seen: set[str]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ServiceSourceUnavailable("service component invalid")
    component_id = _required_str(raw, "componentId", max_len=128)
    if not _SERVICE_ID_RE.fullmatch(component_id) or component_id in seen:
        raise ServiceSourceUnavailable("service component id invalid")
    seen.add(component_id)
    product = _required_str(raw, "product", max_len=64)
    if not _PRODUCT_ID_RE.fullmatch(product):
        raise ServiceSourceUnavailable("service product invalid")
    component_type = _required_str(raw, "componentType", max_len=64)
    if not _COMPONENT_TYPE_RE.fullmatch(component_type):
        raise ServiceSourceUnavailable("service component type invalid")
    status = raw.get("status")
    if status not in COMPONENT_STATUSES:
        raise ServiceSourceUnavailable("service component status invalid")
    source_ref = _optional_str(raw, "sourceRef", max_len=200)
    grant_ref = _optional_str(raw, "grantRef", max_len=200)
    # Active/completed delivery must carry real product source + grant references.
    if status in {"active", "completed"} and (not source_ref or not grant_ref):
        raise ServiceSourceUnavailable("active service component missing source reference")
    remaining = raw.get("remainingUsage")
    if remaining is not None:
        if isinstance(remaining, bool) or not isinstance(remaining, (int, float)):
            raise ServiceSourceUnavailable("service usage invalid")
        if remaining < 0 or remaining != remaining or remaining in {float("inf"), float("-inf")}:
            raise ServiceSourceUnavailable("service usage invalid")
    usage_unit = _optional_str(raw, "usageUnit", max_len=32)
    launch_product = _optional_id(raw.get("launchProductId"), _PRODUCT_ID_RE, "launchProductId")
    expires_at = _timestamp(raw, "expiresAt")
    starts_at = _timestamp(raw, "startsAt")
    return {
        "componentId": component_id,
        "product": product,
        "componentType": component_type,
        "sourceRef": source_ref,
        "grantRef": grant_ref,
        "status": status,
        "startsAt": starts_at.isoformat() if starts_at else None,
        "expiresAt": expires_at.isoformat() if expires_at else None,
        "remainingUsage": remaining,
        "usageUnit": usage_unit,
        "launchProductId": launch_product,
        "reason": _optional_str(raw, "reason", max_len=300),
    }


def _normalize_next_action(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ServiceSourceUnavailable("service next action invalid")
    kind = raw.get("kind")
    if kind not in NEXT_ACTION_KINDS:
        raise ServiceSourceUnavailable("service next action invalid")
    product_id = _optional_id(raw.get("productId"), _PRODUCT_ID_RE, "nextAction.productId")
    if kind == "launch" and not product_id:
        raise ServiceSourceUnavailable("launch next action missing product")
    label = _optional_str(raw, "label", max_len=80)
    if kind != "none" and not label:
        raise ServiceSourceUnavailable("service next action label missing")
    return {"kind": kind, "label": label, "productId": product_id}


def _normalize_service(raw: Any, *, seen: set[str], now: datetime) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ServiceSourceUnavailable("service item invalid")
    service_id = _required_str(raw, "serviceId", max_len=128)
    if not _SERVICE_ID_RE.fullmatch(service_id) or service_id in seen:
        raise ServiceSourceUnavailable("service id invalid")
    seen.add(service_id)
    offer_id = _required_str(raw, "offerId", max_len=128)
    offer_version = _required_str(raw, "offerVersion", max_len=64)
    display_name = _required_str(raw, "displayName", max_len=160)
    status = raw.get("status")
    if status not in SERVICE_STATUSES:
        raise ServiceSourceUnavailable("service status invalid")
    components_raw = raw.get("components")
    if not isinstance(components_raw, list) or len(components_raw) > MAX_COMPONENTS:
        raise ServiceSourceUnavailable("service components invalid")
    component_ids: set[str] = set()
    components = [_normalize_component(item, seen=component_ids) for item in components_raw]
    expires = _timestamp(raw, "expiresAt")
    expiring_soon = bool(
        status == "active"
        and expires is not None
        and 0 < (expires - now).total_seconds() <= EXPIRING_WINDOW_SECONDS
    )
    next_action = _normalize_next_action(raw.get("nextAction"))
    if next_action and next_action["kind"] == "launch" and status not in {"active", "partially_active"}:
        raise ServiceSourceUnavailable("launch action requires active service")
    return {
        "serviceId": service_id,
        "offerId": offer_id,
        "offerVersion": offer_version,
        "displayName": display_name,
        "status": status,
        "expiringSoon": expiring_soon,
        "orderRef": _optional_str(raw, "orderRef", max_len=128),
        "orderLineRef": _optional_str(raw, "orderLineRef", max_len=128),
        "purchasedAt": _timestamp_text(raw, "purchasedAt"),
        "startsAt": _timestamp_text(raw, "startsAt"),
        "expiresAt": expires.isoformat() if expires else None,
        "components": components,
        "nextAction": next_action,
    }


def validate_services_projection(payload: Any, scope: Scope) -> dict[str, Any]:
    payload = _assert_scope(payload, scope)
    services_raw = payload.get("services")
    if not isinstance(services_raw, list) or len(services_raw) > MAX_SERVICES:
        raise ServiceSourceUnavailable("service list invalid")
    now = datetime.now(timezone.utc)
    seen: set[str] = set()
    services = [_normalize_service(item, seen=seen, now=now) for item in services_raw]
    return {
        "projectionVersion": PROJECTION_VERSION,
        "sourceVersion": _required_str(payload, "sourceVersion", max_len=128),
        "fetchedAt": _timestamp_text(payload, "fetchedAt") or now.isoformat(),
        "services": services,
    }


def validate_exceptions_projection(payload: Any, scope: Scope) -> dict[str, Any]:
    payload = _assert_scope(payload, scope)
    raw_items = payload.get("exceptions")
    if not isinstance(raw_items, list) or len(raw_items) > MAX_EXCEPTIONS:
        raise ServiceSourceUnavailable("service exceptions invalid")
    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise ServiceSourceUnavailable("service exception invalid")
        exception_id = _required_str(raw, "exceptionId", max_len=128)
        if not _SERVICE_ID_RE.fullmatch(exception_id) or exception_id in seen:
            raise ServiceSourceUnavailable("service exception id invalid")
        seen.add(exception_id)
        status = raw.get("status")
        if status not in EXCEPTION_STATUSES:
            raise ServiceSourceUnavailable("service exception status invalid")
        attempts = raw.get("attempts", 0)
        if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 0 or attempts > 1000:
            raise ServiceSourceUnavailable("service exception attempts invalid")
        items.append(
            {
                "exceptionId": exception_id,
                "serviceId": _optional_id(raw.get("serviceId"), _SERVICE_ID_RE, "serviceId"),
                "componentId": _optional_id(raw.get("componentId"), _SERVICE_ID_RE, "componentId"),
                "product": _optional_id(raw.get("product"), _PRODUCT_ID_RE, "product"),
                "status": status,
                "reason": _required_str(raw, "reason", max_len=300),
                "attempts": attempts,
                "retryable": raw.get("retryable") is True,
                "orderRef": _optional_str(raw, "orderRef", max_len=128),
                "traceId": _optional_id(raw.get("traceId"), _SERVICE_ID_RE, "traceId"),
                "occurredAt": _timestamp_text(raw, "occurredAt"),
            }
        )
    return {
        "projectionVersion": PROJECTION_VERSION,
        "sourceVersion": _required_str(payload, "sourceVersion", max_len=128),
        "fetchedAt": _timestamp_text(payload, "fetchedAt") or datetime.now(timezone.utc).isoformat(),
        "exceptions": items,
    }
