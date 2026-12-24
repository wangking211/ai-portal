from __future__ import annotations

import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from joserfc.jwk import KeySet, RSAKey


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
        return json.loads(path.read_text(encoding="utf-8"))
    private_jwks = {"keys": [_new_key("portal-auth-1")], "active_kid": "portal-auth-1"}
    path.write_text(json.dumps(private_jwks), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return private_jwks


def rotate_jwks(path: Path) -> dict:
    current = ensure_jwks(path)
    existing = {item.get("kid") for item in current.get("keys") or []}
    index = 1
    kid = f"portal-auth-{index}"
    while kid in existing:
        index += 1
        kid = f"portal-auth-{index}"
    current.setdefault("keys", []).append(_new_key(kid))
    current["active_kid"] = kid
    path.write_text(json.dumps(current), encoding="utf-8")
    return current


def load_keyset(path: Path) -> KeySet:
    data = ensure_jwks(path)
    active = data.get("active_kid")
    keys = list(data["keys"])
    keys.sort(key=lambda item: 0 if item.get("kid") == active else 1)
    return KeySet.import_key_set({"keys": keys})


def active_kid(path: Path) -> str:
    data = ensure_jwks(path)
    return str(data.get("active_kid") or data["keys"][-1]["kid"])


def public_jwks(path: Path) -> dict:
    keyset = load_keyset(path)
    return {"keys": [key.as_dict(private=False) for key in keyset.keys]}
