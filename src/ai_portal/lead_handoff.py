"""Lead handoff outbox state machine for 006A.

Reuses the existing ``leads``, ``lead_outbox`` and ``handoff_attempts`` tables; no new
persistence is introduced. Real AICourse handoff is blocked until a signed source
contract exists, so delivery is performed only through an injected transport (the
isolated tests use a synthetic in-process double).

Safety rules:
- transport calls happen outside any DB transaction/lock;
- withdrawals always win: a withdrawn lead is never sent, and a late acceptance
  never restores consent or the lead status;
- only timeout/429/5xx are retried with bounded exponential backoff plus an optional
  Retry-After floor; 401/403/schema mismatch go to human review;
- exhausting retries ends in dead-letter; logs/events carry ids, states and fixed
  error codes only, never contact data, ciphertext, purpose or receipt tokens.
"""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import httpx

HANDOFF_VERSION = "portal.lead.handoff/v1"
DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_BASE_SECONDS = 60.0
DEFAULT_MAX_BACKOFF_SECONDS = 3600.0
DEFAULT_RETRY_AFTER_CAP_SECONDS = 3600.0
DATE_FMT = "%Y-%m-%dT%H:%M:%SZ"

RETRYABLE_KINDS = {"retryable"}
REVIEW_KINDS = {"needs_review", "schema_mismatch"}


class LeadHandoffError(ValueError):
    """Domain conflict mapped by HTTP routes (for example a withdrawn lead)."""


@dataclass(frozen=True)
class DeliveryOutcome:
    kind: str  # accepted | retryable | needs_review | schema_mismatch
    source_lead_id: str | None = None
    code: str = ""
    retry_after: float | None = None


def _retry_after_seconds(value: Any) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return seconds if seconds >= 0 else None


def classify_status(status_code: int, *, retry_after: Any = None, source_lead_id: str | None = None, schema_ok: bool = True) -> DeliveryOutcome:
    """Map a source HTTP status to the bounded retry/review state machine."""
    if status_code in {200, 201, 202}:
        if not schema_ok or not isinstance(source_lead_id, str) or not source_lead_id.strip():
            return DeliveryOutcome(kind="schema_mismatch", code="schema_mismatch")
        return DeliveryOutcome(kind="accepted", source_lead_id=source_lead_id, code="accepted")
    if status_code == 429:
        return DeliveryOutcome(kind="retryable", code="http_429", retry_after=_retry_after_seconds(retry_after))
    if 500 <= status_code <= 599:
        return DeliveryOutcome(kind="retryable", code=f"http_{status_code}", retry_after=_retry_after_seconds(retry_after))
    if status_code in {401, 403}:
        return DeliveryOutcome(kind="needs_review", code=f"http_{status_code}")
    if status_code == 408:
        return DeliveryOutcome(kind="retryable", code="timeout")
    if status_code in {400, 404, 409, 422}:
        return DeliveryOutcome(kind="schema_mismatch", code=f"http_{status_code}")
    return DeliveryOutcome(kind="needs_review", code=f"http_{status_code}")


def _utcnow(now: datetime | None = None) -> datetime:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime(DATE_FMT)


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _emit(on_event: Callable[[dict[str, Any]], None] | None, **fields: Any) -> None:
    if on_event is not None:
        on_event({key: value for key, value in fields.items() if key in {"action", "leadId", "eventId", "state", "attempt", "code"}})


def is_withdrawn(lead: sqlite3.Row | None) -> bool:
    if lead is None:
        return False
    keys = lead.keys()
    if "status" in keys and lead["status"] == "withdrawn":
        return True
    if "consent_state" in keys and lead["consent_state"] == "withdrawn":
        return True
    if "consent_withdrawn_at" in keys and lead["consent_withdrawn_at"]:
        return True
    return False


def build_handoff_payload(outbox: sqlite3.Row, lead: sqlite3.Row) -> dict[str, Any]:
    """Minimal cross-source proposal payload; contact is the controlled ciphertext only."""
    payload: dict[str, Any] = {
        "eventId": outbox["event_id"],
        "leadId": lead["lead_id"],
        "siteId": lead["site_id"],
        "tenantRef": lead["tenant_id"],
        "purpose": lead["purpose"],
        "contactEncrypted": lead["contact_encrypted"],
        "noticeVersion": lead["notice_version"] if "notice_version" in lead.keys() else None,
        "consentAt": lead["consent_at"],
        "version": HANDOFF_VERSION,
        "idempotencyKey": outbox["idempotency_key"],
    }
    if lead["site_id"] == "youth-ai":
        # Creation already required guardian consent for youth-ai; never stored as free text.
        payload["guardianConsent"] = True
    return payload


def cancel_outbox(conn: sqlite3.Connection, lead_id: str, *, now: str | None = None) -> None:
    """Cancel any not-yet-final outbox/attempt rows; callers own the transaction."""
    conn.execute(
        "UPDATE lead_outbox SET state = 'cancelled' WHERE lead_id = ? AND state NOT IN ('accepted', 'cancelled')",
        (lead_id,),
    )
    conn.execute(
        "UPDATE handoff_attempts SET state = 'cancelled', next_retry_at = NULL WHERE lead_id = ? AND state IN ('queued', 'retry_wait')",
        (lead_id,),
    )


def requeue_for_retry(
    conn: sqlite3.Connection,
    lead_id: str,
    *,
    attempt_idempotency_key: str,
) -> dict[str, Any]:
    """Admin/manual retry: put the lead and its outbox back to queued with one new queued attempt."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        lead = conn.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
        if not lead:
            raise KeyError("lead not found")
        if is_withdrawn(lead):
            raise LeadHandoffError("consent withdrawn")
        if lead["status"] in {"accepted", "resolved"}:
            raise LeadHandoffError("handoff already finalized")
        outbox = conn.execute(
            "SELECT * FROM lead_outbox WHERE lead_id = ? AND operation = 'handoff' ORDER BY created_at DESC LIMIT 1",
            (lead_id,),
        ).fetchone()
        if not outbox:
            raise LeadHandoffError("outbox event missing")
        max_attempt = conn.execute("SELECT COALESCE(MAX(attempt), 0) AS n FROM handoff_attempts WHERE lead_id = ?", (lead_id,)).fetchone()["n"]
        conn.execute(
            """
            INSERT INTO handoff_attempts (lead_id, attempt, state, error, next_retry_at, idempotency_key, attempt_id)
            VALUES (?, ?, 'queued', NULL, NULL, ?, ?)
            """,
            (lead_id, int(max_attempt) + 1, attempt_idempotency_key, str(uuid.uuid4())),
        )
        conn.execute("UPDATE lead_outbox SET state = 'queued' WHERE event_id = ?", (outbox["event_id"],))
        conn.execute("UPDATE leads SET status = 'pending' WHERE lead_id = ?", (lead_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"leadId": lead_id, "handoffStatus": "pending", "attempt": int(max_attempt) + 1}


def manual_takeover(
    conn: sqlite3.Connection,
    lead_id: str,
    *,
    action: str,
    actor: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Human review action. Never revives withdrawn consent or fabricates source acceptance."""
    if action not in {"retry", "resolve"}:
        raise ValueError("action must be retry or resolve")
    stamp = _utcnow(now)
    conn.execute("BEGIN IMMEDIATE")
    try:
        lead = conn.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
        if not lead:
            raise KeyError("lead not found")
        if is_withdrawn(lead):
            raise LeadHandoffError("consent withdrawn")
        outbox = conn.execute(
            "SELECT * FROM lead_outbox WHERE lead_id = ? AND operation = 'handoff' ORDER BY created_at DESC LIMIT 1",
            (lead_id,),
        ).fetchone()
        if not outbox:
            raise LeadHandoffError("outbox event missing")
        if action == "retry":
            if lead["status"] not in {"needs_review", "dead_letter", "retry_wait"}:
                raise LeadHandoffError("lead is not waiting for retry")
            max_attempt = conn.execute("SELECT COALESCE(MAX(attempt), 0) AS n FROM handoff_attempts WHERE lead_id = ?", (lead_id,)).fetchone()["n"]
            conn.execute(
                """
                INSERT INTO handoff_attempts (lead_id, attempt, state, error, next_retry_at, idempotency_key, attempt_id)
                VALUES (?, ?, 'queued', NULL, NULL, ?, ?)
                """,
                (lead_id, int(max_attempt) + 1, f"{outbox['idempotency_key']}#manual{int(max_attempt) + 1}", str(uuid.uuid4())),
            )
            conn.execute("UPDATE lead_outbox SET state = 'queued' WHERE event_id = ?", (outbox["event_id"],))
            conn.execute("UPDATE leads SET status = 'pending' WHERE lead_id = ?", (lead_id,))
            new_status = "pending"
        else:
            if lead["status"] not in {"needs_review", "dead_letter", "retry_wait"}:
                raise LeadHandoffError("lead is not in human review")
            conn.execute("UPDATE leads SET status = 'resolved' WHERE lead_id = ?", (lead_id,))
            conn.execute("UPDATE lead_outbox SET state = 'resolved' WHERE event_id = ?", (outbox["event_id"],))
            conn.execute(
                "UPDATE handoff_attempts SET state = 'resolved', next_retry_at = NULL WHERE lead_id = ? AND state IN ('queued', 'retry_wait', 'needs_review', 'dead_letter')",
                (lead_id,),
            )
            new_status = "resolved"
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    _emit(None, action=f"manual_{action}", leadId=lead_id, state=new_status)
    return {"leadId": lead_id, "handoffStatus": new_status, "actor": actor, "at": _iso(stamp)}


def process_event(
    conn: sqlite3.Connection,
    outbox_event_id: str,
    transport: Callable[..., DeliveryOutcome],
    *,
    now: datetime | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    base_seconds: float = DEFAULT_BASE_SECONDS,
    max_backoff_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS,
    retry_after_cap_seconds: float = DEFAULT_RETRY_AFTER_CAP_SECONDS,
    jitter: Callable[[float], float] | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    now_dt = _utcnow(now)
    stamp = _iso(now_dt)

    # Step 1: claim inside a short transaction.
    conn.execute("BEGIN IMMEDIATE")
    try:
        outbox = conn.execute("SELECT * FROM lead_outbox WHERE event_id = ?", (outbox_event_id,)).fetchone()
        if not outbox or outbox["operation"] != "handoff" or outbox["state"] not in {"queued", "retry_wait"}:
            conn.rollback()
            return {"eventId": outbox_event_id, "state": "skipped"}
        lead = conn.execute("SELECT * FROM leads WHERE lead_id = ?", (outbox["lead_id"],)).fetchone()
        if not lead:
            conn.execute("UPDATE lead_outbox SET state = 'cancelled' WHERE event_id = ?", (outbox_event_id,))
            conn.commit()
            return {"eventId": outbox_event_id, "state": "orphaned"}
        if is_withdrawn(lead):
            cancel_outbox(conn, lead["lead_id"], now=stamp)
            conn.commit()
            _emit(on_event, action="outbox_skip_withdrawn", leadId=lead["lead_id"], eventId=outbox_event_id, state="cancelled")
            return {"eventId": outbox_event_id, "leadId": lead["lead_id"], "state": "cancelled_withdrawn"}
        latest = conn.execute(
            "SELECT * FROM handoff_attempts WHERE lead_id = ? ORDER BY attempt DESC LIMIT 1",
            (lead["lead_id"],),
        ).fetchone()
        if latest is not None and latest["state"] == "retry_wait":
            due = _parse(latest["next_retry_at"])
            if due is not None and due > now_dt:
                conn.rollback()
                return {"eventId": outbox_event_id, "leadId": lead["lead_id"], "state": "not_due", "nextRetryAt": latest["next_retry_at"]}
        if latest is not None and latest["state"] == "queued":
            attempt_no = int(latest["attempt"])
            conn.execute(
                "UPDATE handoff_attempts SET state = 'delivering', error = NULL, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                (lead["lead_id"], attempt_no),
            )
        else:
            max_attempt = conn.execute("SELECT COALESCE(MAX(attempt), 0) AS n FROM handoff_attempts WHERE lead_id = ?", (lead["lead_id"],)).fetchone()["n"]
            attempt_no = int(max_attempt) + 1
            conn.execute(
                """
                INSERT INTO handoff_attempts (lead_id, attempt, state, error, next_retry_at, idempotency_key, attempt_id)
                VALUES (?, ?, 'delivering', NULL, NULL, ?, ?)
                """,
                (lead["lead_id"], attempt_no, f"{outbox['idempotency_key']}#a{attempt_no}", str(uuid.uuid4())),
            )
        conn.execute("UPDATE lead_outbox SET state = 'delivering' WHERE event_id = ?", (outbox_event_id,))
        conn.execute("UPDATE leads SET status = 'delivering' WHERE lead_id = ?", (lead["lead_id"],))
        payload = build_handoff_payload(outbox, lead)
        lead_id = lead["lead_id"]
        idempotency_key = outbox["idempotency_key"]
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    _emit(on_event, action="outbox_deliver", leadId=lead_id, eventId=outbox_event_id, state="delivering", attempt=attempt_no)

    # Step 2: network call strictly outside any DB lock.
    try:
        outcome = transport(payload, idempotency_key=idempotency_key)
    except (TimeoutError, httpx.TimeoutException):
        outcome = DeliveryOutcome(kind="retryable", code="timeout")
    except (OSError, httpx.HTTPError):
        outcome = DeliveryOutcome(kind="retryable", code="network_error")
    except Exception:
        # Unknown client failure is treated like a contract mismatch for human review; no exception text logged.
        outcome = DeliveryOutcome(kind="schema_mismatch", code="transport_error")
    if not isinstance(outcome, DeliveryOutcome):
        outcome = DeliveryOutcome(kind="schema_mismatch", code="invalid_outcome")
    if outcome.kind == "accepted" and (not isinstance(outcome.source_lead_id, str) or not outcome.source_lead_id.strip()):
        outcome = DeliveryOutcome(kind="schema_mismatch", code="schema_mismatch")

    # Step 3: finalize in a short transaction, re-checking withdrawal.
    conn.execute("BEGIN IMMEDIATE")
    try:
        lead = conn.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
        withdrawn_now = is_withdrawn(lead)
        code = str(outcome.code or outcome.kind)[:64]
        if withdrawn_now:
            if outcome.kind == "accepted":
                conn.execute(
                    "UPDATE handoff_attempts SET state = 'late_accepted_withdrawn', error = 'late accepted ignored after withdrawal', next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                    (lead_id, attempt_no),
                )
                final_state = "late_accepted_withdrawn"
                _emit(on_event, action="outbox_late_accepted", leadId=lead_id, eventId=outbox_event_id, state=final_state, attempt=attempt_no, code="late_accepted_ignored")
            else:
                conn.execute(
                    "UPDATE handoff_attempts SET state = 'cancelled', error = NULL, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                    (lead_id, attempt_no),
                )
                final_state = "cancelled_withdrawn"
            conn.execute("UPDATE lead_outbox SET state = 'cancelled' WHERE event_id = ? AND state NOT IN ('accepted')", (outbox_event_id,))
            conn.execute(
                "UPDATE leads SET status = 'withdrawn', consent_state = 'withdrawn', consent_withdrawn_at = COALESCE(consent_withdrawn_at, ?) WHERE lead_id = ?",
                (stamp, lead_id),
            )
        elif outcome.kind == "accepted":
            conn.execute(
                "UPDATE handoff_attempts SET state = 'accepted', error = NULL, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                (lead_id, attempt_no),
            )
            conn.execute("UPDATE lead_outbox SET state = 'accepted' WHERE event_id = ?", (outbox_event_id,))
            conn.execute("UPDATE leads SET status = 'accepted', external_ref = ? WHERE lead_id = ?", (outcome.source_lead_id, lead_id))
            final_state = "accepted"
            _emit(on_event, action="outbox_accepted", leadId=lead_id, eventId=outbox_event_id, state=final_state, attempt=attempt_no)
        elif outcome.kind == "retryable":
            used = conn.execute(
                "SELECT COUNT(*) AS n FROM handoff_attempts WHERE lead_id = ? AND state NOT IN ('queued', 'cancelled')",
                (lead_id,),
            ).fetchone()["n"]
            if int(used) >= int(max_attempts):
                conn.execute(
                    "UPDATE handoff_attempts SET state = 'dead_letter', error = ?, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                    (code or "retry_exhausted", lead_id, attempt_no),
                )
                conn.execute("UPDATE lead_outbox SET state = 'dead_letter' WHERE event_id = ?", (outbox_event_id,))
                conn.execute("UPDATE leads SET status = 'dead_letter' WHERE lead_id = ?", (lead_id,))
                final_state = "dead_letter"
                _emit(on_event, action="outbox_dead_letter", leadId=lead_id, eventId=outbox_event_id, state=final_state, attempt=attempt_no, code=code or "retry_exhausted")
            else:
                delay = min(float(max_backoff_seconds), float(base_seconds) * (2 ** (int(used) - 1)))
                if outcome.retry_after is not None:
                    try:
                        floor = max(0.0, min(float(outcome.retry_after), float(retry_after_cap_seconds)))
                        delay = max(delay, floor)
                    except (TypeError, ValueError):
                        pass
                delay = min(float(max_backoff_seconds), delay)
                extra = 0.0
                if jitter is not None:
                    try:
                        extra = max(0.0, min(float(jitter(delay)), max(0.0, float(max_backoff_seconds) - delay)))
                    except Exception:
                        extra = 0.0
                next_at = _iso(now_dt + timedelta(seconds=delay + extra))
                conn.execute(
                    "UPDATE handoff_attempts SET state = 'retry_wait', error = ?, next_retry_at = ? WHERE lead_id = ? AND attempt = ?",
                    (code or "retryable", next_at, lead_id, attempt_no),
                )
                conn.execute("UPDATE lead_outbox SET state = 'retry_wait' WHERE event_id = ?", (outbox_event_id,))
                conn.execute("UPDATE leads SET status = 'retry_wait' WHERE lead_id = ?", (lead_id,))
                final_state = "retry_wait"
                _emit(on_event, action="outbox_retry_wait", leadId=lead_id, eventId=outbox_event_id, state=final_state, attempt=attempt_no, code=code or "retryable")
                result = {"eventId": outbox_event_id, "leadId": lead_id, "state": final_state, "attempt": attempt_no, "nextRetryAt": next_at, "code": code or "retryable"}
                conn.commit()
                return result
        else:
            final_state = "needs_review"
            conn.execute(
                "UPDATE handoff_attempts SET state = 'needs_review', error = ?, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                (code or "needs_review", lead_id, attempt_no),
            )
            conn.execute("UPDATE lead_outbox SET state = 'needs_review' WHERE event_id = ?", (outbox_event_id,))
            conn.execute("UPDATE leads SET status = 'needs_review' WHERE lead_id = ?", (lead_id,))
            _emit(on_event, action="outbox_needs_review", leadId=lead_id, eventId=outbox_event_id, state=final_state, attempt=attempt_no, code=code or "needs_review")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"eventId": outbox_event_id, "leadId": lead_id, "state": final_state, "attempt": attempt_no, "code": code}


def process_outbox(
    conn: sqlite3.Connection,
    transport: Callable[..., DeliveryOutcome],
    *,
    now: datetime | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    base_seconds: float = DEFAULT_BASE_SECONDS,
    max_backoff_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS,
    retry_after_cap_seconds: float = DEFAULT_RETRY_AFTER_CAP_SECONDS,
    jitter: Callable[[float], float] | None = None,
    limit: int = 20,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT event_id FROM lead_outbox WHERE operation = 'handoff' AND state IN ('queued', 'retry_wait') ORDER BY created_at, event_id LIMIT ?",
        (int(limit),),
    ).fetchall()
    results = []
    for row in rows:
        results.append(
            process_event(
                conn,
                row["event_id"],
                transport,
                now=now,
                max_attempts=max_attempts,
                base_seconds=base_seconds,
                max_backoff_seconds=max_backoff_seconds,
                retry_after_cap_seconds=retry_after_cap_seconds,
                jitter=jitter,
                on_event=on_event,
            )
        )
    return results
