"""Owner-scoped content identifiers. Public URIs stay site type+slug."""

from __future__ import annotations

import hashlib
import re

ALIAS_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
INTERNAL_RE = re.compile(r"^ce_[0-9a-f]{24}$")


def owner_scope(tenant_id: str, organization_id: str, *, platform_template: bool = False) -> str:
    if platform_template:
        return "platform:template"
    tenant = str(tenant_id or "").strip()
    org = str(organization_id or "").strip()
    if not tenant or not org:
        raise ValueError("owner scope required")
    return f"{tenant}:{org}"


def public_alias(entity_type: str, slug: str) -> str:
    return f"{entity_type.replace('_', '-')}-{slug}"


def internal_entity_id(scope: str, entity_type: str, locale: str, slug: str) -> str:
    raw = f"{scope}|{entity_type}|{locale}|{slug}".encode("utf-8")
    return "ce_" + hashlib.sha256(raw).hexdigest()[:24]


def looks_internal(entity_id: str) -> bool:
    return bool(INTERNAL_RE.fullmatch(entity_id or ""))
