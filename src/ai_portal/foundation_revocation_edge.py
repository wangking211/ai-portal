"""Candidate Foundation Auth integration, not a registered Portal HTTP endpoint."""
from __future__ import annotations
import hashlib
import json
import sqlite3
from dataclasses import dataclass
from typing import Mapping
try:
    from ai_platform_foundation_auth import verify_service_token as _verify_service_token
    from ai_platform_foundation_auth import ServiceTokenError as _ServiceTokenError
except ImportError:  # fail closed until the pinned ai-platform Foundation package is supplied
    _verify_service_token = None
    _ServiceTokenError = None
from .showcase_revocation import VerifiedSource, RevocationError, parse_verified_event, apply_verified_event

ISSUER = "ai-course"
AUDIENCE = "ai-portal.showcase"
PURPOSE = "innovation.showcase.revoke"
CAPABILITY = "showcase.grant.revoke"
RESOURCE_TYPE = "showcase_revocation_event_bytes"
MAX_BODY = 8192
MAX_TTL = 120

@dataclass(frozen=True, repr=False)
class EdgeAuthority:
    tenant_id: str
    workspace_id: str
    secret: str

class EdgeDenied(RuntimeError):
    pass

def body_resource_id(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()

def _pairs(pairs):
    d={}
    for k,v in pairs:
        if k in d:
            raise ValueError("duplicate key")
        d[k]=v
    return d

def _bad_constant(_):
    raise ValueError("nonstandard JSON")

def validate_registry(registry: Mapping[str,EdgeAuthority]) -> dict[str,EdgeAuthority]:
    # Startup configuration only; key id is an untrusted selector, not authority.
    trusted=dict(registry)
    seen=set()
    if not 1 <= len(trusted) <= 64:
        raise ValueError("invalid edge registry")
    for key_id,edge in trusted.items():
        refs=(key_id,getattr(edge,"tenant_id",None),getattr(edge,"workspace_id",None))
        if (not isinstance(edge,EdgeAuthority) or any(type(r) is not str or not r or len(r)>256 or r.strip()!=r or any(ord(c)<32 or ord(c)==127 for c in r) for r in refs)
                or type(edge.secret) is not str or len(edge.secret.encode("utf-8"))<32 or edge.secret in seen):
            raise ValueError("invalid edge registry")
        seen.add(edge.secret)
    return trusted

def verify_event(raw: bytes, token: str, *, key_id: str, registry: Mapping[str,EdgeAuthority],
                 now: int|None=None, revocation=None):
    if type(raw) is not bytes or not 1<=len(raw)<=MAX_BODY or type(token) is not str or len(token)>8192:
        raise EdgeDenied("invalid_event_envelope")
    edge=registry.get(key_id)
    if edge is None or _verify_service_token is None:
        raise EdgeDenied("service_authentication_failed")
    try:
        # Scope is from server registration, not body. Hash of ORIGINAL bytes is
        # the exact resource, binding each token to one complete event body.
        claims=_verify_service_token(token,edge.secret,
            issuer=ISSUER,audience=AUDIENCE,service_id=ISSUER,
            purpose=PURPOSE,capability=CAPABILITY,
            tenant_id=edge.tenant_id,workspace_id=edge.workspace_id,
            resource_type=RESOURCE_TYPE,resource_id=body_resource_id(raw),
            subject_id="",consent_ref="",max_ttl_seconds=MAX_TTL,
            now=now,revocation=revocation)
    except _ServiceTokenError:
        raise EdgeDenied("service_authentication_failed") from None
    try:
        payload=json.loads(raw.decode("utf-8",errors="strict"),object_pairs_hook=_pairs,parse_constant=_bad_constant)
        authority=VerifiedSource(claims.service_id,claims.tenant_id)
        parse_verified_event(payload,authority)
    except (ValueError,UnicodeError,RecursionError,RevocationError):
        raise EdgeDenied("event_contract_or_scope_denied") from None
    return payload,authority

def consume_verified_event(conn: sqlite3.Connection, raw: bytes, token: str, *, key_id: str,
                           registry: Mapping[str,EdgeAuthority],now: int|None=None,revocation=None):
    """Internal bridge. Caller supplies dedicated authorized DB and validated registry.
    Do not register in production until source + transport + credential policy approved.
    """
    payload,authority=verify_event(raw,token,key_id=key_id,registry=registry,now=now,revocation=revocation)
    apply_verified_event(conn,payload,authority)
    return {"status":"accepted"}
