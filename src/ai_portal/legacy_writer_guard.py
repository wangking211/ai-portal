"""Legacy CMS writer ownership checks; the DB triggers are the final write fence."""
from __future__ import annotations
import sqlite3
from typing import Any

LEGACY = "LEGACY"
UNIFIED = "ISOLATED_UNIFIED"

class LegacyWriterError(RuntimeError):
    def __init__(self, code: str, status_code: int):
        self.code, self.status_code = code, status_code
        super().__init__(code)

def roots_for_scope(conn, site_id: str | None, locale: str | None = None) -> list[Any]:
    where, args = [], []
    if site_id is not None:
        where.append("site_id = ?")
        args.append(site_id)
    if locale is not None:
        where.append("locale = ?")
        args.append(locale)
    try:
        return conn.execute(
            "SELECT writer_mode FROM site_activation_roots" + (" WHERE " + " AND ".join(where) if where else ""),
            args,
        ).fetchall()
    except sqlite3.Error as exc:
        raise LegacyWriterError("writer_authority_unavailable", 503) from exc

def writer_mode_for_scope(conn, site_id: str, locale: str | None = None) -> str:
    rows = roots_for_scope(conn, site_id, locale)
    modes = {row["writer_mode"] for row in rows}
    if modes - {LEGACY, UNIFIED}:
        raise LegacyWriterError("writer_authority_invalid", 503)
    return UNIFIED if UNIFIED in modes else LEGACY

def assert_legacy_writer(conn, site_id: str, locale: str) -> None:
    if writer_mode_for_scope(conn, site_id, locale) != LEGACY:
        raise LegacyWriterError("legacy_writer_disabled_in_unified_mode", 409)

def assert_no_isolated_roots(conn, site_id: str | None = None) -> None:
    if any(row["writer_mode"] != LEGACY for row in roots_for_scope(conn, site_id)):
        raise LegacyWriterError("isolated_activation_not_allowed", 503)
