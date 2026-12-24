from __future__ import annotations

import hashlib
from pathlib import Path

from cryptography.fernet import Fernet


def ensure_fernet(path: Path) -> Fernet:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(Fernet.generate_key())
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return Fernet(path.read_bytes().strip())


def contact_hash(contact: str) -> str:
    return hashlib.sha256(contact.strip().lower().encode("utf-8")).hexdigest()
