from __future__ import annotations

import hashlib
import hmac
from pathlib import Path

from cryptography.fernet import Fernet


def ensure_bytes(path: Path, factory) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(factory())
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return path.read_bytes().strip()


def ensure_fernet(path: Path) -> Fernet:
    return Fernet(ensure_bytes(path, Fernet.generate_key))


def ensure_text_secret(path: Path, nbytes: int = 32) -> str:
    import secrets

    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(nbytes), encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return path.read_text(encoding="utf-8").strip()


def contact_hash(contact: str) -> str:
    return hashlib.sha256(contact.strip().lower().encode("utf-8")).hexdigest()


def contact_hmac(secret: str, contact: str) -> str:
    return hmac.new(secret.encode("utf-8"), contact.strip().lower().encode("utf-8"), hashlib.sha256).hexdigest()


def payload_hash(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
