from __future__ import annotations

import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from joserfc.jwk import KeySet, RSAKey


KID = "portal-auth-1"


def ensure_jwks(path: Path) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    key = RSAKey.import_key(pem, {"kid": KID, "use": "sig", "alg": "RS256"})
    private_jwks = {"keys": [key.as_dict(private=True)]}
    path.write_text(json.dumps(private_jwks), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return private_jwks


def load_keyset(path: Path) -> KeySet:
    return KeySet.import_key_set(ensure_jwks(path))


def public_jwks(path: Path) -> dict:
    keyset = load_keyset(path)
    return {"keys": [key.as_dict(private=False) for key in keyset.keys]}
