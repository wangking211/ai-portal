from __future__ import annotations

import sqlite3
from pathlib import Path

from .config import ROOT


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def apply_migrations(conn: sqlite3.Connection) -> None:
    sql = (ROOT / "migrations" / "001_init.sql").read_text(encoding="utf-8")
    conn.executescript(sql)
    conn.commit()
