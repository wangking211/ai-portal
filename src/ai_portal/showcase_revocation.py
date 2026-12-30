"""Internal transaction primitive only. No public HTTP endpoint or token verifier.

Caller MUST authenticate the source and bind tenant+product from VERIFIED service claims.
Never construct this authority context from request/event body. No network calls in transaction.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
import sqlite3

from .audit import write_audit

TYPE = "showcase.grant.revoked.v1"
FIELDS = {"event_type","event_id","source_product","tenant_id","work_id","revision_id","grant_ref","revoked_grant_version"}

class RevocationError(RuntimeError):
    pass

@dataclass(frozen=True)
class VerifiedSource:
    # Adapter-only context: not proof by itself.
    product: str
    tenant_id: str

@dataclass(frozen=True)
class Revocation:
    event_id: str
    source_product: str
    tenant_id: str
    work_id: str
    revision_id: str
    grant_ref: str
    grant_version: int

    @property
    def scope(self):
        return (self.source_product,self.tenant_id,self.work_id,self.revision_id,self.grant_ref,self.grant_version)

def _ref(value):
    if type(value) is not str or not value or len(value)>256 or value.strip()!=value or any(ord(c)<32 or ord(c)==127 for c in value):
        raise RevocationError("invalid_revocation_contract")
    return value

def parse_verified_event(payload, authority: VerifiedSource) -> Revocation:
    if type(payload) is not dict or set(payload)!=FIELDS or payload.get("event_type")!=TYPE:
        raise RevocationError("invalid_revocation_contract")
    if authority.product != "ai-course":
        raise RevocationError("source_not_authorized")
    refs={k:_ref(payload[k]) for k in FIELDS-{"event_type","revoked_grant_version"}}
    if refs["source_product"]!=authority.product or refs["tenant_id"]!=authority.tenant_id:
        raise RevocationError("source_scope_mismatch")
    version=payload["revoked_grant_version"]
    if type(version) is not int or not 1<=version<=2**63-1:
        raise RevocationError("invalid_revocation_contract")
    return Revocation(**refs,grant_version=version)

def apply_verified_event(conn: sqlite3.Connection, payload, authority: VerifiedSource):
    """Atomically persist exact-version veto, withdraw ALL matching listings, audit.

    Dedicated connection with no outer transaction. Returns counts only, no source identifiers.
    Exact retries return no new audit/update. An event id reused for another scope is rejected.
    """
    e=parse_verified_event(payload,authority)
    if conn.in_transaction:
        raise RevocationError("dedicated_transaction_required")
    now=datetime.now(timezone.utc).isoformat()
    conn.execute("BEGIN IMMEDIATE")
    try:
        prior=conn.execute(
            """SELECT work_id,revision_id,grant_ref,grant_version FROM showcase_revocation_receipts
               WHERE source_product=? AND tenant_id=? AND event_id=?""",
            (e.source_product,e.tenant_id,e.event_id)).fetchone()
        if prior is not None:
            if tuple(prior)!=(e.work_id,e.revision_id,e.grant_ref,e.grant_version):
                raise RevocationError("event_id_scope_conflict")
            conn.commit()
            return {"status":"duplicate","withdrawn_count":0}
        conn.execute(
            """INSERT INTO showcase_revocation_receipts(source_product,tenant_id,event_id,work_id,revision_id,grant_ref,grant_version,received_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (e.source_product,e.tenant_id,e.event_id,e.work_id,e.revision_id,e.grant_ref,e.grant_version,now))
        rows=conn.execute(
            """SELECT listing_id,edit_version FROM showcase_listings
               WHERE owner_product=? AND tenant_id=? AND work_id=? AND revision_id=?
                 AND grant_ref=? AND grant_version=? AND state<>'withdrawn'""",e.scope).fetchall()
        for listing_id,version in rows:
            updated=conn.execute(
                """UPDATE showcase_listings SET state='withdrawn',published_at=NULL,
                   edit_version=edit_version+1,updated_at=?,review_note=NULL
                   WHERE listing_id=? AND edit_version=? AND owner_product=? AND tenant_id=?
                   AND work_id=? AND revision_id=? AND grant_ref=? AND grant_version=? AND state<>'withdrawn'""",
                (now,listing_id,version,*e.scope))
            if updated.rowcount!=1:
                raise RevocationError("withdrawal_conflict")
            write_audit(conn, actor=None,tenant_id=e.tenant_id,resource=listing_id,
                        action="showcase.source_grant_revoked",commit=False)
        conn.commit()
        return {"status":"applied","withdrawn_count":len(rows)}
    except Exception:
        conn.rollback()
        raise
