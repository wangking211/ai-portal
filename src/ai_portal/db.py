from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from .paths import resource_dir


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


class ThreadLocalConnection:
    """SQLite connection-per-thread proxy.

    FastAPI runs sync endpoints in a thread pool; a single shared sqlite3
    connection is not safe for concurrent cursors/transactions. Each thread
    lazily gets its own WAL connection, while callers keep the simple
    ``conn.execute(...)`` / ``with conn:`` API.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self._local = threading.local()
        self._connections: list[sqlite3.Connection] = []
        self._lock = threading.Lock()

    @property
    def raw(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = connect(self.path)
            self._local.conn = conn
            with self._lock:
                self._connections.append(conn)
        return conn

    def execute(self, *args, **kwargs):
        return self.raw.execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        return self.raw.executemany(*args, **kwargs)

    def executescript(self, *args, **kwargs):
        return self.raw.executescript(*args, **kwargs)

    def commit(self) -> None:
        self.raw.commit()

    def rollback(self) -> None:
        self.raw.rollback()

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            finally:
                self._local.conn = None

    def close_all(self) -> None:
        with self._lock:
            connections = list(self._connections)
            self._connections.clear()
        for conn in connections:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    def __enter__(self):
        self.raw.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb):
        return self.raw.__exit__(exc_type, exc, tb)

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.raw, name)


def thread_connection(path: Path) -> ThreadLocalConnection:
    return ThreadLocalConnection(path)


def apply_migrations(conn: sqlite3.Connection, *, kind: str) -> None:
    if kind not in {"identity", "portal"}:
        raise ValueError("migration kind must be identity or portal")
    migration_dir = resource_dir("migrations")
    files = sorted(migration_dir.glob(f"*_{kind}.sql"))
    if not files:
        raise FileNotFoundError(f"no {kind} migrations in {migration_dir}")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (filename TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
    )
    applied = {row["filename"] for row in conn.execute("SELECT filename FROM schema_migrations")}
    for path in files:
        if path.name in applied:
            continue
        sql = path.read_text(encoding="utf-8")
        try:
            conn.executescript(sql)
        except sqlite3.OperationalError as exc:
            if "duplicate column" not in str(exc).lower():
                raise
        conn.execute("INSERT INTO schema_migrations (filename) VALUES (?)", (path.name,))
        conn.commit()
    _ensure_portal_columns(conn, kind)


def _ensure_portal_columns(conn: sqlite3.Connection, kind: str) -> None:
    extras = {
        "identity": {
            "oauth_tokens": {
                "sid": "TEXT",
            },
            "oauth_codes": {
                "sid": "TEXT",
            },
        },
        "portal": {
            "oidc_login_states": {
                "host": "TEXT",
                "surface": "TEXT",
                "browser_id": "TEXT",
            },
            "portal_sessions": {
                "csrf_token": "TEXT",
                "issuer": "TEXT",
                "sid": "TEXT",
                "surface": "TEXT",
                "host": "TEXT",
                "client_id": "TEXT",
            },
            "leads": {
                "payload_hash": "TEXT",
                "consent_withdrawn_at": "TEXT",
                "notice_version": "TEXT",
                "receipt_token_hash": "TEXT",
                "consent_state": "TEXT",
            },
            "handoff_attempts": {
                "attempt_id": "TEXT",
            },
            "sites": {
                "canonical_base": "TEXT",
                "organization_id": "TEXT",
            },
            "site_domains": {
                "owner": "TEXT",
                "verification_state": "TEXT NOT NULL DEFAULT 'unverified'",
                "challenge_hash": "TEXT",
                "challenge_expires_at": "TEXT",
                "tls_state": "TEXT NOT NULL DEFAULT 'pending'",
                "canonical_origin": "TEXT",
                "last_checked_at": "TEXT",
                "redirect_policy": "TEXT NOT NULL DEFAULT 'none'",
            },
            "site_revisions": {
                "review_note": "TEXT",
                "edit_version": "INTEGER NOT NULL DEFAULT 1",
            },
        },
    }.get(kind, {})
    for table, columns in extras.items():
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if not existing:
            continue
        for column, decl in columns.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
    conn.commit()
