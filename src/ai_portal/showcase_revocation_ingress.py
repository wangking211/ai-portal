"""Isolated HTTP contract adapter; intentionally NOT registered in portal_app.
Only for test fixtures. Before real deployment prefer existing verified service/event framework.
Never derive authority from request payload, and never use production database or keys.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import re
import sqlite3
import time
from dataclasses import dataclass
from typing import Callable, Mapping
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from .showcase_revocation import VerifiedSource, RevocationError, apply_verified_event

PATH = "/api/test/showcase-revocation"
AUDIENCE = "ai-portal.showcase.revocation.test.v1"
MAX_BODY = 8192
WINDOW = 300
KEY_ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
HEX = re.compile(r"[0-9a-f]{64}\Z")
STAMP = re.compile(r"[0-9]{1,12}\Z")

@dataclass(frozen=True, repr=False)
class PilotKey:
    product: str
    tenant_id: str
    secret: bytes
    valid_from: int
    valid_until: int

class IngressError(Exception):
    def __init__(self, status: int, code: str):
        self.status=status; self.code=code

def signing_bytes(key_id: str, sent_at: str, raw: bytes) -> bytes:
    # Fixed version/audience/method/path and raw-body hash; no implicit canonical JSON.
    return ("v1\n"+AUDIENCE+"\nPOST\n"+PATH+"\n"+key_id+"\n"+sent_at+"\n"+hashlib.sha256(raw).hexdigest()).encode("ascii")

def _deny():
    return IngressError(401,"event_authentication_failed")

def _single(request: Request, name: str) -> str:
    vals=request.headers.getlist(name)
    if len(vals)!=1:
        raise _deny()
    return vals[0]

def _pairs(pairs):
    result={}
    for k,v in pairs:
        if k in result:
            raise ValueError("duplicate JSON key")
        result[k]=v
    return result

def _invalid_constant(_):
    raise ValueError("invalid JSON constant")

def verify(raw: bytes, *, key_id: str, sent_at: str, signature: str,
           keys: Mapping[str,PilotKey], now: int) -> VerifiedSource:
    if not KEY_ID.fullmatch(key_id) or not STAMP.fullmatch(sent_at) or not HEX.fullmatch(signature):
        raise _deny()
    k=keys.get(key_id)
    if k is None or abs(now-int(sent_at))>WINDOW or not (k.valid_from<=now<k.valid_until) or not (k.valid_from<=int(sent_at)<k.valid_until):
        raise _deny()
    expected=hmac.new(k.secret,signing_bytes(key_id,sent_at,raw),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature,expected):
        raise _deny()
    return VerifiedSource(k.product,k.tenant_id)

def _reply(status: int, payload: dict, *, retry: bool=False):
    headers={"Cache-Control":"no-store"}
    if retry: headers["Retry-After"]="2"
    return JSONResponse(payload,status_code=status,headers=headers)

def register_isolated_revocation(app: FastAPI, *, app_env: str, enabled: bool,
                                 keys: Mapping[str,PilotKey],
                                 connect_fixture: Callable[[],sqlite3.Connection],
                                 now: Callable[[],int]=lambda:int(time.time())) -> bool:
    # Test only: no stage, dev or prod registration even if enabled is set.
    if app_env!="test" or enabled is not True:
        return False
    ring=dict(keys)
    if not ring or len(ring)>64:
        raise ValueError("invalid isolated key registry")
    secrets_seen=set()
    for kid,k in ring.items():
        tenant_ok = (
            type(k.tenant_id) is str and 0 < len(k.tenant_id) <= 256
            and k.tenant_id.strip() == k.tenant_id
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in k.tenant_id)
        )
        if (type(kid) is not str or not KEY_ID.fullmatch(kid) or type(k) is not PilotKey
                or k.product!="ai-course" or not tenant_ok
                or type(k.secret) is not bytes or len(k.secret)<32 or k.secret in secrets_seen
                or type(k.valid_from) is not int or type(k.valid_until) is not int or k.valid_from>=k.valid_until):
            raise ValueError("invalid isolated key registry")
        secrets_seen.add(k.secret)

    @app.post(PATH,include_in_schema=False)
    async def receive(request: Request):
        try:
            # Reject ambiguous transport headers and compressed bodies.
            if request.headers.getlist("content-type") != ["application/json"]:
                raise IngressError(415,"unsupported_media_type")
            if request.headers.getlist("content-encoding"):
                raise IngressError(415,"unsupported_content_encoding")
            lens=request.headers.getlist("content-length")
            if len(lens)>1 or (lens and (not STAMP.fullmatch(lens[0]) or int(lens[0])>MAX_BODY)):
                raise IngressError(413,"body_limit")
            kid=_single(request,"x-revocation-key-id")
            stamp=_single(request,"x-revocation-sent-at")
            sig=_single(request,"x-revocation-signature")
            raw=bytearray()
            async for chunk in request.stream():
                if len(raw)+len(chunk)>MAX_BODY:
                    raise IngressError(413,"body_limit")
                raw.extend(chunk)
            raw=bytes(raw)
            if lens and len(raw)!=int(lens[0]):
                raise IngressError(400,"body_length_mismatch")
            authority=verify(raw,key_id=kid,sent_at=stamp,signature=sig,keys=ring,now=now())
            try:
                payload=json.loads(raw.decode("utf-8",errors="strict"),object_pairs_hook=_pairs,parse_constant=_invalid_constant)
                if type(payload) is not dict:
                    raise ValueError("expected object")
            except (UnicodeError,ValueError,RecursionError):
                raise IngressError(400,"invalid_event_json") from None
        except IngressError as exc:
            return _reply(exc.status,{"detail":exc.code})
        except ClientDisconnect:
            return _reply(400,{"detail":"incomplete_body"})

        # Dedicated connection created and closed in worker; never use app shared connection.
        # connect_fixture is injected ONLY by isolated harness; not a request property.
        from starlette.concurrency import run_in_threadpool
        def transact():
            db=connect_fixture()
            try:
                return apply_verified_event(db,payload,authority)
            finally:
                db.close()
        try:
            await run_in_threadpool(transact)
        except RevocationError as exc:
            code=str(exc)
            if code in {"source_not_authorized","source_scope_mismatch"}:
                return _reply(403,{"detail":"event_scope_denied"})
            if code=="event_id_scope_conflict":
                return _reply(409,{"detail":"event_conflict"})
            if code=="invalid_revocation_contract":
                return _reply(422,{"detail":"invalid_event"})
            return _reply(503,{"detail":"revocation_unavailable"},retry=True)
        except (sqlite3.Error, OSError):
            return _reply(503,{"detail":"revocation_unavailable"},retry=True)
        except Exception:
            # Fail closed without leaking internal/DB details; isolated retry may succeed.
            return _reply(503,{"detail":"revocation_unavailable"},retry=True)
        # ACK only after commit: intentionally no counts/identifiers.
        return _reply(200,{"status":"accepted"})
    return True
