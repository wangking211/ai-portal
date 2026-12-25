from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from joserfc.jwk import KeySet, RSAKey

from .config import JWKS_OVERLAP_SECONDS
from .filelock import ProcessFileLock

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


@contextmanager
def _jwks_guard(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock_for(path):
        with ProcessFileLock(path):
            yield


def _new_kid() -> str:
    return f"portal-auth-{uuid.uuid4().hex}"


def _new_key(kid: str) -> dict:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    key = RSAKey.import_key(pem, {"kid": kid, "use": "sig", "alg": "RS256"})
    return key.as_dict(private=True)


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.remove(tmp_name)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    try:
        dir_fd = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass


def _normalize(data: dict) -> dict:
    data.setdefault("retired", {})
    data.setdefault("retired_kids", [])
    data.setdefault("epoch", 1)
    if not data.get("active_kid") and data.get("keys"):
        data["active_kid"] = data["keys"][-1]["kid"]
    return data


def _read_unlocked(path: Path) -> dict:
    return _normalize(json.loads(path.read_text(encoding="utf-8")))


def _ensure_unlocked(path: Path) -> dict:
    if path.exists():
        return _read_unlocked(path)
    kid = _new_kid()
    private_jwks = {"keys": [_new_key(kid)], "active_kid": kid, "retired": {}, "retired_kids": [], "epoch": 1}
    _atomic_write(path, private_jwks)
    return private_jwks


def ensure_jwks(path: Path) -> dict:
    with _jwks_guard(path):
        return _ensure_unlocked(path)


def _prune_locked(path: Path, data: dict, *, overlap_seconds: int, now: int) -> dict:
    retired = dict(data.get("retired") or {})
    keep_kids = {data.get("active_kid")}
    for kid, retired_at in retired.items():
        if overlap_seconds > 0 and now - int(retired_at) <= overlap_seconds:
            keep_kids.add(kid)
    next_keys = [item for item in data.get("keys") or [] if item.get("kid") in keep_kids]
    next_retired = {kid: retired_at for kid, retired_at in retired.items() if kid in keep_kids}
    retired_kids = list(dict.fromkeys([*(data.get("retired_kids") or []), *retired.keys()]))
    changed = next_keys != data.get("keys") or next_retired != retired or retired_kids != (data.get("retired_kids") or [])
    data["keys"] = next_keys
    data["retired"] = next_retired
    data["retired_kids"] = retired_kids
    if changed:
        _atomic_write(path, data)
    return data


def prune_jwks(path: Path, *, overlap_seconds: int = JWKS_OVERLAP_SECONDS, now: int | None = None) -> dict:
    now = int(time.time() if now is None else now)
    with _jwks_guard(path):
        data = _ensure_unlocked(path)
        return _prune_locked(path, data, overlap_seconds=overlap_seconds, now=now)


def rotate_jwks(path: Path, *, overlap_seconds: int = JWKS_OVERLAP_SECONDS, now: int | None = None) -> dict:
    now = int(time.time() if now is None else now)
    with _jwks_guard(path):
        current = _ensure_unlocked(path)
        current = _prune_locked(path, current, overlap_seconds=overlap_seconds, now=now)
        used = {item.get("kid") for item in current.get("keys") or []}
        used.update(current.get("retired") or {})
        used.update(current.get("retired_kids") or [])
        kid = _new_kid()
        while kid in used:
            kid = _new_kid()
        previous = current.get("active_kid")
        current.setdefault("keys", []).append(_new_key(kid))
        current["active_kid"] = kid
        current["epoch"] = int(current.get("epoch") or 1) + 1
        if previous:
            current.setdefault("retired", {})[previous] = now
            retired_kids = list(current.get("retired_kids") or [])
            if previous not in retired_kids:
                retired_kids.append(previous)
            current["retired_kids"] = retired_kids
        _atomic_write(path, current)
        return _prune_locked(path, current, overlap_seconds=overlap_seconds, now=now)


def load_keyset(path: Path, *, overlap_seconds: int = JWKS_OVERLAP_SECONDS) -> KeySet:
    data = prune_jwks(path, overlap_seconds=overlap_seconds)
    active = data.get("active_kid")
    keys = list(data["keys"])
    keys.sort(key=lambda item: 0 if item.get("kid") == active else 1)
    return KeySet.import_key_set({"keys": keys})


def active_kid(path: Path, *, overlap_seconds: int = JWKS_OVERLAP_SECONDS) -> str:
    data = prune_jwks(path, overlap_seconds=overlap_seconds)
    return str(data.get("active_kid") or data["keys"][-1]["kid"])


def signing_key(path: Path, *, overlap_seconds: int = JWKS_OVERLAP_SECONDS) -> dict:
    data = prune_jwks(path, overlap_seconds=overlap_seconds)
    active = data.get("active_kid")
    for item in data.get("keys") or []:
        if item.get("kid") == active:
            return item
    raise RuntimeError("active signing key missing")


def public_jwks(path: Path, *, overlap_seconds: int = JWKS_OVERLAP_SECONDS) -> dict:
    data = prune_jwks(path, overlap_seconds=overlap_seconds)
    keyset = KeySet.import_key_set({"keys": data["keys"]})
    return {"keys": [key.as_dict(private=False) for key in keyset.keys]}
