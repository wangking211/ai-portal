"""R4-04 shared SSO / scope / launch decision policy.

Pure decision helpers only. Inputs must come from server-side verified
directory sessions and the pinned product registry; browser input never
supplies issuer/sub/tenant/org/entitlement/grant values directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Scope:
    issuer: str
    sub: str
    tenant: str
    org: str


@dataclass(frozen=True)
class Grant:
    scope: Scope
    product: str
    action: str
    active: bool


def decide(
    scope: Scope,
    product: str,
    action: str,
    *,
    sid_active: bool,
    membership_active: bool,
    authority_fresh: bool,
    grants: Iterable[Grant],
    resource_allowed: bool,
) -> int:
    """Return the effective HTTP status for a scoped product action.

    Ordering is intentional: stale authority is 503 (never reuse old grants),
    inactive sid is 401, membership/resource denial is 403, and conflicting
    active/inactive grants fail closed with 403.
    """
    if not authority_fresh:
        return 503
    if not sid_active:
        return 401
    if not membership_active or not resource_allowed:
        return 403
    matching = [grant for grant in grants if grant.scope == scope and grant.product == product and grant.action == action]
    if any(not grant.active for grant in matching):
        return 403
    return 200 if any(grant.active for grant in matching) else 403


def exact_launch(url: str, approved: Iterable[str]) -> bool:
    """Return True only for an exact, already-approved HTTPS launch URL."""
    if not isinstance(url, str) or not url:
        return False
    if any(ord(char) <= 32 or ord(char) == 127 or char in "\\%" for char in url):
        return False
    if url not in set(approved):
        return False
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and not parsed.username
            and not parsed.password
            and not parsed.fragment
            and parsed.port in (None, 443)
        )
    except ValueError:
        return False


def launch_path_key(url: Any) -> str | None:
    """Return the exact path (+ query, if present) key for launch allowlisting."""
    if not isinstance(url, str) or not url:
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if not parsed.path.startswith("/") or "//" in parsed.path or any(part == ".." for part in parsed.path.split("/")):
        return None
    return f"{parsed.path}?{parsed.query}" if parsed.query else parsed.path


def safe_launch_url(
    url: Any,
    *,
    approved_origin: Any,
    dev_like: bool,
    allowed_paths: Iterable[str] | None = None,
) -> bool:
    """Validate a registry launch URL against its registered origin and path.

    Development/test allows explicit loopback HTTP only (local test RPs);
    every non-development environment requires HTTPS on default port 443.
    When ``allowed_paths`` is provided the URL's exact path + query key must
    match one of the registered entries.
    """
    if not isinstance(url, str) or not url or not isinstance(approved_origin, str):
        return False
    if any(ord(char) <= 32 or ord(char) == 127 or char in "\\%" for char in url):
        return False
    if "#" in url or url.startswith("//"):
        return False
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    if parsed.username or parsed.password or parsed.fragment or not parsed.hostname:
        return False
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if approved_origin != origin:
        return False
    if not parsed.path.startswith("/") or "//" in parsed.path or any(part == ".." for part in parsed.path.split("/")):
        return False
    path_key = launch_path_key(url)
    if path_key is None:
        return False
    if allowed_paths is not None and path_key not in set(allowed_paths):
        return False
    if dev_like:
        if parsed.scheme == "https":
            return port in (None, 443)
        return parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}
    return parsed.scheme == "https" and port in (None, 443) and parsed.hostname not in {"127.0.0.1", "localhost"}


def membership_org(user: dict[str, Any], organization_id: str) -> tuple[dict[str, Any] | None, bool]:
    """Return (organization entry, active membership flag)."""
    orgs = user.get("organizations")
    if not isinstance(orgs, list):
        return None, False
    for item in orgs:
        if not isinstance(item, dict) or item.get("organization_id") != organization_id:
            continue
        status = str(item.get("status") or "active").lower()
        active = item.get("active") is not False and status in {"active", "member", "enabled"}
        return item, active
    return None, False


def effective_entitlements(user: dict[str, Any], organization_id: str) -> tuple[set[str], str | None]:
    """Resolve scoped entitlements for the current organization.

    Directory organizations may carry scoped ``entitlements`` and
    ``revokedEntitlements`` entries in the existing organizations JSON column.
    Legacy directories without scoped fields keep the old global entitlement
    shape for compatibility. Explicit revocations always win over grants so a
    deny-list update can revoke access even before stale grant data is removed.
    Malformed or inactive membership returns no entitlements plus a reason.
    """
    org, active = membership_org(user, organization_id)
    if org is None or not active:
        return set(), "membership_inactive"
    raw_granted = org.get("entitlements") if "entitlements" in org else user.get("entitlements")
    raw_revoked = org.get("revokedEntitlements") if "revokedEntitlements" in org else user.get("revokedEntitlements", [])
    if raw_granted is None:
        raw_granted = []
    if not isinstance(raw_granted, (list, tuple)) or not all(isinstance(item, str) and item for item in raw_granted):
        return set(), "entitlement_invalid"
    if not isinstance(raw_revoked, (list, tuple)) or not all(isinstance(item, str) and item for item in raw_revoked):
        return set(), "entitlement_invalid"
    granted = set(raw_granted)
    revoked = set(raw_revoked)
    return granted - revoked, None
