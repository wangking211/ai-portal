from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone


def write_audit(
    conn: sqlite3.Connection,
    *,
    actor: str | None,
    tenant_id: str | None,
    resource: str,
    action: str,
    detail: str | None = None,
    trace_id: str | None = None,
    commit: bool = True,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_events (event_id, actor, tenant_id, resource, action, trace_id, occurred_at, detail)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            actor,
            tenant_id,
            resource,
            action,
            trace_id or str(uuid.uuid4()),
            datetime.now(timezone.utc).isoformat(),
            detail,
        ),
    )
    if commit:
        conn.commit()
