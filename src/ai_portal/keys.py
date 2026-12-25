from __future__ import annotations

import json
import time
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from joserfc.jwk import KeySet, RSAKey

from .config import JWKS_OVERLAP_SECONDS


def _new_key(kid: str) -> dict:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    key = RSAKey.import_key(pem, {"kid": kid, "use": "sig", "alg": "RS256"})
    return key.as_dict(private=True)


def ensure_jwks(path: Path) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        data.setdefault("retired", {})
        data.setdefault("active_kid", data["keys"][-1]["kid"])
        return data
    private_jwks = {"keys": [_new_key("portal-auth-1")], "active_kid": "portal-auth-1", "retired": {}}
    path.write_text(json.dumps(private_jwks), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return private_jwks


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def prune_jwks(path: Path, *, overlap_seconds: int = JWKS_OVERLAP_SECONDS, now: int | None = None) -> dict:
    data = ensure_jwks(path)
    now = int(time.time() if now is None else now)
    retired = dict(data.get("retired") or {})
    keep_kids = {data.get("active_kid")}
    for kid, retired_at in retired.items():
        if overlap_seconds > 0 and now - int(retired_at) <= overlap_seconds:
            keep_kids.add(kid)
    data["keys"] = [item for item in data.get("keys") or [] if item.get("kid") in keep_kids]
    data["retired"] = {kid: retired_at for kid, retired_at in retired.items() if kid in keep_kids}
    _write(path, data)
    return data


def rotate_jwks(path: Path, *, overlap_seconds: int = JWKS_OVERLAP_SECONDS, now: int | None = None) -> dict:
    current = prune_jwks(path, overlap_seconds=overlap_seconds, now=now)
    existing = {item.get("kid") for item in current.get("keys") or []}
    index = 1
    kid = f"portal-auth-{index}"
    while kid in existing or kid in (current.get("retired") or {}):
        index += 1
        kid = f"portal-auth-{index}"
    previous = current.get("active_kid")
    current.setdefault("keys", []).append(_new_key(kid))
    current["active_kid"] = kid
    if previous:
        current.setdefault("retired", {})[previous] = int(time.time() if now is None else now)
    _write(path, current)
    return prune_jwks(path, overlap_seconds=overlap_seconds, now=now)


def load_keyset(path: Path) -> KeySet:
    data = prune_jwks(path)
    active = data.get("active_kid")
    keys = list(data["keys"])
    keys.sort(key=lambda item: 0 if item.get("kid") == active else 1)
    return KeySet.import_key_set({"keys": keys})


def active_kid(path: Path) -> str:
    data = ensure_jwks(path)
    return str(data.get("active_kid") or data["keys"][-1]["kid"])


def public_jwks(path: Path, *, overlap_seconds: int = JWKS_OVERLAP_SECONDS) -> dict:
    data = prune_jwks(path, overlap_seconds=overlap_seconds)
    keyset = KeySet.import_key_set({"keys": data["keys"]})
    return {"keys": [key.as_dict(private=False) for key in keyset.keys]}
