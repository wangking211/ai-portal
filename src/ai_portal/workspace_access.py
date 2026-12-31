"""R4-04 runtime workspace / launch access decision service.

This module is the single runtime consumer of ``sso_policy.decide`` for
Portal workspace listing and product launch authorization.  All inputs are
derived from server-side verified sessions and directory payloads; browser
input never supplies scope, tenant, org or entitlement values.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .catalog import classify_product, load_catalog
from .config import Settings
from .sso_policy import Grant, Scope, decide, effective_entitlements, membership_org

DECISION_VERSION = "r4-04-v2"


def _session_get(session: Any, key: str, default: Any = None) -> Any:
    if isinstance(session, dict):
        return session.get(key, default)
    try:
        if key in session.keys():
            return session[key]
    except AttributeError:
        pass
    return default


@dataclass(frozen=True)
class AccessContext:
    scope: Scope
    entitlements: frozenset[str]
    entitlement_error: str | None
    sid_active: bool
    membership_active: bool


@dataclass(frozen=True)
class WorkspaceAccess:
    context: AccessContext
    entitlements: list[str]
    apps: list[dict[str, Any]]
    discovery: list[dict[str, Any]]


def resolve_access_context(settings: Settings, user: dict[str, Any], session: Any) -> AccessContext:
    org_id = str(_session_get(session, "organization_id") or "")
    _org, membership_active = membership_org(user, org_id)
    entitlements, entitlement_error = effective_entitlements(user, org_id)
    issuer = _session_get(session, "issuer") or settings.auth_issuer
    scope = Scope(
        issuer=str(issuer),
        sub=str(user.get("subjectId") or ""),
        tenant=str(user.get("tenantId") or ""),
        org=org_id,
    )
    sid_active = bool(_session_get(session, "sid")) and user.get("authSessionActive") is not False
    return AccessContext(
        scope=scope,
        entitlements=frozenset(entitlements),
        entitlement_error=entitlement_error,
        sid_active=sid_active,
        membership_active=membership_active,
    )


def _decision(ctx: AccessContext, product_id: str, *, entitled: bool) -> int:
    grants = [Grant(ctx.scope, product_id, "launch", True)] if entitled else []
    return decide(
        ctx.scope,
        product_id,
        "launch",
        sid_active=ctx.sid_active,
        membership_active=ctx.membership_active,
        authority_fresh=True,
        grants=grants,
        resource_allowed=True,
    )


def _deny_classification(classified: dict[str, Any], *, status: int, entitled: bool) -> dict[str, Any]:
    if status == 401:
        reason = "身份会话已失效，请重新登录"
    elif status == 503:
        reason = "权限或目录服务暂不可用"
    elif entitled:
        reason = "当前组织成员关系或资源权限已失效"
    else:
        return classified
    return {
        **classified,
        "entitled": bool(entitled),
        "launchable": False,
        "appStatus": "unavailable",
        "reason": reason,
        "launchUrl": None,
        "oidcClientId": None,
    }


def classify_workspace_product(settings: Settings, ctx: AccessContext, item: dict[str, Any]) -> dict[str, Any]:
    entitled = item["entitlement"] in ctx.entitlements
    classified = classify_product(settings, item, entitled=entitled)
    status = _decision(ctx, item["productId"], entitled=entitled)
    if status != 200:
        return _deny_classification(classified, status=status, entitled=entitled)
    return classified


def build_workspace_access(settings: Settings, user: dict[str, Any], session: Any) -> WorkspaceAccess:
    ctx = resolve_access_context(settings, user, session)
    if ctx.entitlement_error in {"membership_inactive", "entitlement_invalid"}:
        discovery: list[dict[str, Any]] = []
    else:
        discovery = [classify_workspace_product(settings, ctx, item) for item in load_catalog(settings)]
    apps = [
        item
        for item in discovery
        if item["entitlement"] in ctx.entitlements or item["status"] == "pending-real-integration"
    ]
    return WorkspaceAccess(
        context=ctx,
        entitlements=sorted(ctx.entitlements),
        apps=apps,
        discovery=discovery,
    )


def authorize_launch(
    settings: Settings,
    user: dict[str, Any],
    session: Any,
    product: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    ctx = resolve_access_context(settings, user, session)
    if ctx.entitlement_error in {"membership_inactive", "entitlement_invalid"}:
        reason = "organization unauthorized" if ctx.entitlement_error == "membership_inactive" else "entitlement_invalid"
        return 403, {
            **product,
            "entitled": False,
            "launchable": False,
            "appStatus": "unavailable",
            "reason": reason,
            "launchUrl": None,
            "oidcClientId": None,
        }
    entitled = product["entitlement"] in ctx.entitlements
    classified = classify_product(settings, product, entitled=entitled)
    status = _decision(ctx, product["productId"], entitled=entitled)
    if status != 200:
        classified = _deny_classification(classified, status=status, entitled=entitled)
    if classified.get("appStatus") != "allowed" or not classified.get("launchUrl"):
        if status == 200:
            status = 403
        return status if status in {401, 403, 503} else 403, classified
    return 200, classified
