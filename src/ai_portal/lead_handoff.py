"""Lead handoff outbox state machine for 006A / 006A-R1.

Reuses the existing ``leads``, ``lead_outbox`` and ``handoff_attempts`` tables; migration
013 only adds lease/fencing and consent-version/retention columns. No CRM state or
business funnel is introduced: Portal owns only consent, encrypted contact pending
delivery, delivery status and opaque receipt.

R1 additions:
- lease-based claims with expiry recovery and monotonic fencing tokens so a restarted
  worker can reclaim a crashed delivery while a stale worker's late finalize is fenced;
- fair due selection that ignores not-yet-due retries instead of letting them block
  later due work;
- accepted leads record a ``withdraw`` outbox event that is propagated to the source
  until confirmed; a withdrawn lead can never be restored by a late submit acceptance;
- bounded PII retention purge blanks encrypted contact/purpose after terminal state.

Delivery uses an injected transport (synthetic in tests). Real AICourse transport and
credentials remain BLOCKED_REAL_SOURCE until a signed source contract exists.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import httpx

from .source_http import request_id, response_within_limit, validate_source_base

HANDOFF_VERSION = "portal.lead.handoff/v1"
EVENT_SCHEMA_VERSION = "1"
DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_BASE_SECONDS = 60.0
DEFAULT_MAX_BACKOFF_SECONDS = 3600.0
DEFAULT_RETRY_AFTER_CAP_SECONDS = 3600.0
DEFAULT_LEASE_SECONDS = 60.0
HANDOFF_RETENTION_DAYS = 180
DATE_FMT = "%Y-%m-%dT%H:%M:%SZ"

RETRYABLE_KINDS = {"retryable"}
REVIEW_KINDS = {"needs_review", "schema_mismatch"}


class LeadHandoffError(ValueError):
    """Domain conflict mapped by HTTP routes (for example a withdrawn lead)."""


@dataclass(frozen=True)
class DeliveryOutcome:
    kind: str  # accepted | retryable | pending | withdrawn_confirmed | needs_review | schema_mismatch
    source_lead_id: str | None = None
    code: str = ""
    retry_after: float | None = None
    state: str | None = None
    receipt_ref: str | None = None
    current_consent_version: int | None = None
    current_consent_state: str | None = None


def canonical_json(value: Any) -> str:
    """Wire v1 canonical JSON: UTF-8, stable key order, no NaN/Infinity, compact separators."""
    if isinstance(value, float) and (value != value or value in {float("inf"), float("-inf")}):
        raise ValueError("non-finite number")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def payload_hash(value: Any) -> str:
    import hashlib

    return "sha256:" + hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


WIRE_SUBMIT_FIELDS = {
    "schemaVersion", "eventId", "operation", "sourceSystem", "siteId", "consentId", "consentVersion",
    "noticeVersion", "occurredAt", "consent", "purposeCode", "contact", "intent", "attribution",
}
WIRE_WITHDRAW_FIELDS = {
    "schemaVersion", "eventId", "operation", "sourceSystem", "siteId", "consentId", "consentVersion", "occurredAt",
}


def _wire_receipt_fields(body: dict[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    receipt = body.get("receiptRef")
    if isinstance(receipt, str) and receipt and len(receipt) <= 200:
        fields["receipt_ref"] = receipt
    current_version = body.get("currentConsentVersion")
    if isinstance(current_version, int) and not isinstance(current_version, bool):
        fields["current_consent_version"] = current_version
    current_state = body.get("currentConsentState")
    if current_state in {"active", "withdrawn"}:
        fields["current_consent_state"] = current_state
    return fields


def parse_wire_response(status_code: int, body: Any, *, operation: str = "submit", retry_after: Any = None) -> DeliveryOutcome:
    """Parse LEAD_WIRE_V1 response by HTTP status + explicit state + operation.

    - 201/200 accepted only for submit with non-empty sourceLeadRef;
    - 200 withdrawn_confirmed never requires sourceLeadRef (submit or withdraw);
    - 202 pending is waiting, never accepted;
    - rejected/409/4xx/5xx/redirect map to human review or bounded retry.
    """
    if status_code in {301, 302, 303, 307, 308}:
        return DeliveryOutcome(kind="needs_review", code="redirect_rejected")
    if status_code == 429:
        return DeliveryOutcome(kind="retryable", code="http_429", retry_after=_retry_after_seconds(retry_after))
    if 500 <= status_code <= 599:
        return DeliveryOutcome(kind="retryable", code=f"http_{status_code}", retry_after=_retry_after_seconds(retry_after))
    if status_code in {401, 403}:
        return DeliveryOutcome(kind="needs_review", code=f"http_{status_code}")
    if status_code == 408:
        return DeliveryOutcome(kind="retryable", code="timeout")
    if status_code not in {200, 201, 202}:
        return DeliveryOutcome(kind="needs_review", code=f"http_{status_code}")
    if not isinstance(body, dict):
        return DeliveryOutcome(kind="schema_mismatch", code="response_schema")
    allowed = WIRE_SUBMIT_FIELDS if operation == "submit" else WIRE_WITHDRAW_FIELDS
    if operation == "submit":
        accepted_body_allowed = ({"receiptRef", "state", "sourceLeadRef", "consentVersion", "currentConsentVersion", "currentConsentState"} | allowed)
        if set(body) - accepted_body_allowed:
            return DeliveryOutcome(kind="schema_mismatch", code="response_unknown_field")
    else:
        withdraw_body_allowed = ({"receiptRef", "state", "consentVersion", "currentConsentVersion", "currentConsentState"} | allowed)
        if set(body) - withdraw_body_allowed:
            return DeliveryOutcome(kind="schema_mismatch", code="response_unknown_field")
    state = body.get("state")
    receipt = body.get("receiptRef")
    if not isinstance(receipt, str) or not receipt.strip() or len(receipt) > 200:
        return DeliveryOutcome(kind="schema_mismatch", code="response_receipt")
    extras = _wire_receipt_fields(body)
    if status_code == 202 or state == "pending":
        if state != "pending" or status_code != 202:
            return DeliveryOutcome(kind="schema_mismatch", code="response_pending_status")
        return DeliveryOutcome(kind="pending", code="pending", state="pending", **extras)
    if state == "withdrawn_confirmed":
        if status_code != 200:
            return DeliveryOutcome(kind="schema_mismatch", code="response_withdraw_status")
        return DeliveryOutcome(kind="withdrawn_confirmed", code="withdrawn_confirmed", state="withdrawn_confirmed", **extras)
    if state == "rejected":
        return DeliveryOutcome(kind="needs_review", code="source_rejected", state="rejected", **extras)
    if state != "accepted":
        return DeliveryOutcome(kind="schema_mismatch", code="response_state")
    if operation != "submit" or status_code not in {200, 201}:
        return DeliveryOutcome(kind="schema_mismatch", code="response_operation_state")
    source_lead_ref = body.get("sourceLeadRef")
    if not isinstance(source_lead_ref, str) or not source_lead_ref.strip() or len(source_lead_ref) > 200:
        return DeliveryOutcome(kind="schema_mismatch", code="response_source_ref")
    return DeliveryOutcome(kind="accepted", source_lead_id=source_lead_ref, code="accepted", state="accepted", **extras)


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


class HttpLeadTransport:
    """Gated real HTTP transport for LEAD_WIRE_V1 (default-off; tests use loopback only)."""

    def __init__(
        self,
        base: str,
        service_token: str,
        *,
        audience: str = "ai-portal",
        timeout_seconds: float = 5.0,
        path: str = "/api/integrations/portal/v1/lead-events",
        allowed_hosts: tuple[str, ...] = (),
    ) -> None:
        if not service_token:
            raise ValueError("service token required")
        self.origin = validate_source_base(base, allowed_hosts=allowed_hosts)
        self.service_token = service_token
        self.audience = audience
        self.timeout_seconds = float(timeout_seconds)
        self.path = path

    def _headers(self, idempotency_key: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.service_token}",
            "X-Portal-Audience": self.audience,
            "X-Request-Id": request_id(),
            "Accept": "application/json",
            "Idempotency-Key": idempotency_key,
        }

    def deliver(self, payload: dict[str, Any], *, idempotency_key: str) -> DeliveryOutcome:
        operation = str(payload.get("operation") or "submit")
        try:
            response = httpx.post(
                self.origin + self.path,
                json=payload,
                headers=self._headers(idempotency_key),
                timeout=self.timeout_seconds,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            return DeliveryOutcome(kind="retryable", code="timeout")
        except httpx.HTTPError:
            return DeliveryOutcome(kind="retryable", code="network_error")
        if 300 <= response.status_code < 400:
            return DeliveryOutcome(kind="needs_review", code="redirect_rejected")
        if not response_within_limit(response):
            return DeliveryOutcome(kind="schema_mismatch", code="response_too_large")
        retry_after = response.headers.get("retry-after") if getattr(response, "headers", None) else None
        if response.status_code == 429 or response.status_code >= 500:
            return parse_wire_response(response.status_code, None, operation=operation, retry_after=retry_after)
        try:
            body = response.json()
        except ValueError:
            return DeliveryOutcome(kind="schema_mismatch", code="response_json")
        return parse_wire_response(response.status_code, body, operation=operation, retry_after=retry_after)

    def __call__(self, payload: dict[str, Any], *, idempotency_key: str) -> DeliveryOutcome:
        return self.deliver(payload, idempotency_key=idempotency_key)

    def query(self, event_id: str, *, operation: str = "submit") -> DeliveryOutcome:
        from urllib.parse import quote

        try:
            response = httpx.get(
                f"{self.origin}{self.path}/{quote(event_id, safe='')}",
                headers=self._headers(f"query:{event_id}"),
                timeout=self.timeout_seconds,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            return DeliveryOutcome(kind="retryable", code="timeout")
        except httpx.HTTPError:
            return DeliveryOutcome(kind="retryable", code="network_error")
        if 300 <= response.status_code < 400:
            return DeliveryOutcome(kind="needs_review", code="redirect_rejected")
        if not response_within_limit(response):
            return DeliveryOutcome(kind="schema_mismatch", code="response_too_large")
        retry_after = response.headers.get("retry-after") if getattr(response, "headers", None) else None
        if response.status_code == 429 or response.status_code >= 500:
            return parse_wire_response(response.status_code, None, operation=operation, retry_after=retry_after)
        try:
            body = response.json()
        except ValueError:
            return DeliveryOutcome(kind="schema_mismatch", code="response_json")
        return parse_wire_response(response.status_code, body, operation=operation, retry_after=retry_after)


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
        allowed = {"action", "leadId", "eventId", "state", "attempt", "code", "operation", "fencingToken"}
        on_event({key: value for key, value in fields.items() if key in allowed})


def is_withdrawn(lead: sqlite3.Row | None) -> bool:
    if lead is None:
        return False
    keys = lead.keys()
    if "status" in keys and lead["status"] == "withdrawn":
        return True
    if "consent_state" in keys and lead["consent_state"] in {"withdrawn", "withdrawn_confirmed"}:
        return True
    if "consent_withdrawn_at" in keys and lead["consent_withdrawn_at"]:
        return True
    return False


def _lead_value(lead: sqlite3.Row, key: str, default: Any = None) -> Any:
    return lead[key] if key in lead.keys() else default


def retention_deadline(now: datetime | None = None, *, days: int = HANDOFF_RETENTION_DAYS) -> str:
    return _iso(_utcnow(now) + timedelta(days=int(days)))


def build_handoff_payload(outbox: sqlite3.Row, lead: sqlite3.Row, contact: dict[str, str] | None = None) -> dict[str, Any]:
    """LEAD_WIRE_V1 submit payload. Contact must be resolved from controlled encrypted storage by the BFF."""
    if not isinstance(contact, dict) or not (contact.get("email") or contact.get("phone")):
        raise ValueError("contact required")
    allowed_contact = {key: value for key, value in contact.items() if key in {"email", "phone"} and isinstance(value, str) and value.strip()}
    if not allowed_contact:
        raise ValueError("contact required")
    consent_id = _lead_value(lead, "consent_id") or lead["lead_id"]
    consent_version = int(_lead_value(lead, "consent_version", 1) or 1)
    payload: dict[str, Any] = {
        "schemaVersion": EVENT_SCHEMA_VERSION,
        "eventId": outbox["event_id"],
        "operation": "submit",
        "sourceSystem": "ai-portal",
        "siteId": lead["site_id"],
        "consentId": consent_id,
        "consentVersion": consent_version,
        "noticeVersion": _lead_value(lead, "notice_version"),
        "occurredAt": lead["consent_at"],
        "consent": True,
        "purposeCode": "education-consultation",
        "contact": allowed_contact,
    }
    if lead["site_id"] == "youth-ai":
        # Creation already required guardian consent for youth-ai; real minor pilot remains disabled.
        payload["attribution"] = {"landingPath": "/youth-gate"}
    return payload


def build_withdraw_payload(outbox: sqlite3.Row, lead: sqlite3.Row, *, occurred_at: str | None = None) -> dict[str, Any]:
    """Withdrawal payload contains no contact, purpose, tenant/lead ids or receipt data."""
    consent_id = _lead_value(lead, "consent_id") or lead["lead_id"]
    consent_version = int(_lead_value(lead, "consent_version", 2) or 2)
    return {
        "schemaVersion": EVENT_SCHEMA_VERSION,
        "eventId": outbox["event_id"],
        "operation": "withdraw",
        "sourceSystem": "ai-portal",
        "siteId": lead["site_id"],
        "consentId": consent_id,
        "consentVersion": consent_version,
        "occurredAt": occurred_at or _lead_value(lead, "consent_withdrawn_at") or _iso(_utcnow()),
    }


def cancel_outbox(conn: sqlite3.Connection, lead_id: str, *, now: str | None = None, operations: tuple[str, ...] | None = None) -> None:
    """Cancel not-yet-final outbox/attempt rows; callers own the transaction."""
    if operations:
        placeholders = ",".join("?" for _ in operations)
        conn.execute(
            f"UPDATE lead_outbox SET state = 'cancelled', lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
            f"WHERE lead_id = ? AND operation IN ({placeholders}) AND state NOT IN ('accepted', 'cancelled')",
            (now, lead_id, *operations),
        )
    else:
        conn.execute(
            "UPDATE lead_outbox SET state = 'cancelled', lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
            "WHERE lead_id = ? AND state NOT IN ('accepted', 'cancelled')",
            (now, lead_id),
        )
    conn.execute(
        "UPDATE handoff_attempts SET state = 'cancelled', next_retry_at = NULL "
        "WHERE lead_id = ? AND state IN ('queued', 'retry_wait', 'delivering') AND idempotency_key NOT LIKE '%#withdraw%'",
        (lead_id,),
    )


def record_withdrawal(conn: sqlite3.Connection, lead_id: str, *, now: datetime | str | None = None) -> dict[str, Any]:
    """Withdraw consent and enqueue a withdraw event for the source (idempotent).

    The caller owns the surrounding transaction (portal_app withdraw uses BEGIN IMMEDIATE).
    Handoff delivery is cancelled immediately; the separate withdraw event is delivered
    until confirmed, keeping a tombstone even if handoff was never accepted.
    """
    lead = conn.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
    if not lead:
        raise KeyError("lead not found")
    if isinstance(now, str):
        stamp = now
    else:
        stamp = _iso(_utcnow(now))
    existing_withdraw = conn.execute(
        "SELECT * FROM lead_outbox WHERE lead_id = ? AND operation = 'withdraw' ORDER BY created_at DESC LIMIT 1",
        (lead_id,),
    ).fetchone()
    already_withdrawn = is_withdrawn(lead)
    new_version = int(_lead_value(lead, "consent_version", 1) or 1)
    if not already_withdrawn:
        new_version += 1
    conn.execute(
        """
        UPDATE leads
        SET consent_withdrawn_at = COALESCE(consent_withdrawn_at, ?),
            consent_state = CASE WHEN consent_state = 'withdrawn_confirmed' THEN 'withdrawn_confirmed' ELSE 'withdrawn' END,
            status = 'withdrawn',
            consent_version = ?
        WHERE lead_id = ?
        """,
        (stamp, new_version, lead_id),
    )
    if existing_withdraw:
        return {"leadId": lead_id, "handoffStatus": "withdrawn", "withdrawOutboxId": existing_withdraw["event_id"]}
    # Cancel any pending handoff delivery/attempt before recording the withdraw event.
    handoff = conn.execute(
        "SELECT * FROM lead_outbox WHERE lead_id = ? AND operation = 'handoff' ORDER BY created_at DESC LIMIT 1",
        (lead_id,),
    ).fetchone()
    conn.execute(
        "UPDATE lead_outbox SET state = 'cancelled', lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
        "WHERE lead_id = ? AND operation = 'handoff' AND state NOT IN ('accepted', 'cancelled')",
        (stamp, lead_id),
    )
    conn.execute(
        "UPDATE handoff_attempts SET state = 'cancelled', next_retry_at = NULL "
        "WHERE lead_id = ? AND state IN ('queued', 'retry_wait', 'delivering') AND idempotency_key NOT LIKE '%#withdraw%'",
        (lead_id,),
    )
    withdraw_event_id = str(uuid.uuid4())
    idem = (handoff["idempotency_key"] if handoff else None) or f"{lead_id}:withdraw"
    payload_hash = (handoff["payload_hash"] if handoff else None) or str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO lead_outbox (
          event_id, lead_id, tenant_id, site_id, operation, idempotency_key, payload_hash, state, created_at,
          lease_owner, lease_expires_at, fencing_token, updated_at
        ) VALUES (?, ?, ?, ?, 'withdraw', ?, ?, 'queued', ?, NULL, NULL, 0, ?)
        """,
        (withdraw_event_id, lead_id, lead["tenant_id"], lead["site_id"], idem, payload_hash, stamp, stamp),
    )
    max_attempt = conn.execute("SELECT COALESCE(MAX(attempt), 0) AS n FROM handoff_attempts WHERE lead_id = ?", (lead_id,)).fetchone()["n"]
    conn.execute(
        """
        INSERT INTO handoff_attempts (lead_id, attempt, state, error, next_retry_at, idempotency_key, attempt_id, event_id, operation)
        VALUES (?, ?, 'queued', NULL, NULL, ?, ?, ?, 'withdraw')
        """,
        (lead_id, int(max_attempt) + 1, f"{idem}#withdraw", str(uuid.uuid4()), withdraw_event_id),
    )
    return {"leadId": lead_id, "handoffStatus": "withdrawn", "withdrawOutboxId": withdraw_event_id}


def requeue_for_retry(
    conn: sqlite3.Connection,
    lead_id: str,
    *,
    attempt_idempotency_key: str,
) -> dict[str, Any]:
    """Admin/manual retry: put the lead and its handoff outbox back to queued with one new queued attempt."""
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
            INSERT INTO handoff_attempts (lead_id, attempt, state, error, next_retry_at, idempotency_key, attempt_id, event_id, operation)
            VALUES (?, ?, 'queued', NULL, NULL, ?, ?, ?, 'handoff')
            """,
            (lead_id, int(max_attempt) + 1, attempt_idempotency_key, str(uuid.uuid4()), outbox["event_id"]),
        )
        conn.execute(
            "UPDATE lead_outbox SET state = 'queued', lease_owner = NULL, lease_expires_at = NULL WHERE event_id = ?",
            (outbox["event_id"],),
        )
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
                INSERT INTO handoff_attempts (lead_id, attempt, state, error, next_retry_at, idempotency_key, attempt_id, event_id, operation)
                VALUES (?, ?, 'queued', NULL, NULL, ?, ?, ?, 'handoff')
                """,
                (lead_id, int(max_attempt) + 1, f"{outbox['idempotency_key']}#manual{int(max_attempt) + 1}", str(uuid.uuid4()), outbox["event_id"]),
            )
            conn.execute(
                "UPDATE lead_outbox SET state = 'queued', lease_owner = NULL, lease_expires_at = NULL WHERE event_id = ?",
                (outbox["event_id"],),
            )
            conn.execute("UPDATE leads SET status = 'pending' WHERE lead_id = ?", (lead_id,))
            new_status = "pending"
        else:
            if lead["status"] not in {"needs_review", "dead_letter", "retry_wait"}:
                raise LeadHandoffError("lead is not in human review")
            conn.execute("UPDATE leads SET status = 'resolved' WHERE lead_id = ?", (lead_id,))
            conn.execute(
                "UPDATE lead_outbox SET state = 'resolved', lease_owner = NULL, lease_expires_at = NULL WHERE event_id = ?",
                (outbox["event_id"],),
            )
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


def _attempt_scope(operation: str) -> str:
    if operation == "withdraw":
        return "lead_id = ? AND event_id = ?"
    return "lead_id = ? AND (event_id = ? OR event_id IS NULL)"


def _next_attempt(conn: sqlite3.Connection, outbox: sqlite3.Row, *, operation: str, reclaiming: bool) -> int:
    scope = _attempt_scope(operation)
    scope_params = (outbox["lead_id"], outbox["event_id"])
    latest = conn.execute(
        f"SELECT * FROM handoff_attempts WHERE {scope} ORDER BY attempt DESC LIMIT 1",
        scope_params,
    ).fetchone()
    if latest is not None and latest["state"] == "queued" and not reclaiming:
        conn.execute(
            "UPDATE handoff_attempts SET state = 'delivering', error = NULL, next_retry_at = NULL, event_id = COALESCE(event_id, ?), operation = COALESCE(operation, ?) WHERE lead_id = ? AND attempt = ?",
            (outbox["event_id"], operation, outbox["lead_id"], latest["attempt"]),
        )
        return int(latest["attempt"])
    if latest is not None and latest["state"] == "delivering":
        conn.execute(
            "UPDATE handoff_attempts SET state = 'lease_expired', error = 'lease_expired', next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
            (outbox["lead_id"], latest["attempt"]),
        )
    max_attempt = conn.execute("SELECT COALESCE(MAX(attempt), 0) AS n FROM handoff_attempts WHERE lead_id = ?", (outbox["lead_id"],)).fetchone()["n"]
    attempt_no = int(max_attempt) + 1
    key_suffix = "#withdraw" if operation == "withdraw" else ""
    conn.execute(
        """
        INSERT INTO handoff_attempts (lead_id, attempt, state, error, next_retry_at, idempotency_key, attempt_id, event_id, operation)
        VALUES (?, ?, 'delivering', NULL, NULL, ?, ?, ?, ?)
        """,
        (outbox["lead_id"], attempt_no, f"{outbox['idempotency_key']}{key_suffix}#a{attempt_no}", str(uuid.uuid4()), outbox["event_id"], operation),
    )
    return attempt_no


def process_event(
    conn: sqlite3.Connection,
    outbox_event_id: str,
    transport: Callable[..., DeliveryOutcome],
    *,
    now: datetime | None = None,
    worker_id: str = "worker",
    lease_seconds: float = DEFAULT_LEASE_SECONDS,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    base_seconds: float = DEFAULT_BASE_SECONDS,
    max_backoff_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS,
    retry_after_cap_seconds: float = DEFAULT_RETRY_AFTER_CAP_SECONDS,
    jitter: Callable[[float], float] | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    contact_resolver: Callable[[sqlite3.Row], dict[str, str] | None] | None = None,
) -> dict[str, Any]:
    now_dt = _utcnow(now)
    stamp = _iso(now_dt)

    # Step 1: claim/reclaim with lease + monotonic fencing token inside a short transaction.
    conn.execute("BEGIN IMMEDIATE")
    try:
        outbox = conn.execute("SELECT * FROM lead_outbox WHERE event_id = ?", (outbox_event_id,)).fetchone()
        if not outbox or outbox["operation"] not in {"handoff", "withdraw"} or outbox["state"] not in {"queued", "retry_wait", "delivering"}:
            conn.rollback()
            return {"eventId": outbox_event_id, "state": "skipped"}
        operation = outbox["operation"]
        reclaiming = outbox["state"] == "delivering"
        if reclaiming:
            lease_exp = _parse(_lead_value(outbox, "lease_expires_at"))
            if lease_exp is not None and lease_exp > now_dt:
                conn.rollback()
                return {"eventId": outbox_event_id, "state": "skipped_busy"}
        lead = conn.execute("SELECT * FROM leads WHERE lead_id = ?", (outbox["lead_id"],)).fetchone()
        if not lead:
            conn.execute(
                "UPDATE lead_outbox SET state = 'cancelled', lease_owner = NULL, lease_expires_at = NULL WHERE event_id = ?",
                (outbox_event_id,),
            )
            conn.commit()
            return {"eventId": outbox_event_id, "state": "orphaned"}
        if operation == "handoff" and is_withdrawn(lead):
            cancel_outbox(conn, lead["lead_id"], now=stamp, operations=("handoff",))
            conn.commit()
            _emit(on_event, action="outbox_skip_withdrawn", leadId=lead["lead_id"], eventId=outbox_event_id, state="cancelled", operation=operation)
            return {"eventId": outbox_event_id, "leadId": lead["lead_id"], "state": "cancelled_withdrawn"}
        if operation == "withdraw" and not is_withdrawn(lead):
            conn.execute(
                "UPDATE lead_outbox SET state = 'cancelled', lease_owner = NULL, lease_expires_at = NULL WHERE event_id = ?",
                (outbox_event_id,),
            )
            conn.commit()
            return {"eventId": outbox_event_id, "leadId": lead["lead_id"], "state": "skipped_not_withdrawn"}
        latest = conn.execute(
            f"SELECT * FROM handoff_attempts WHERE {_attempt_scope(operation)} ORDER BY attempt DESC LIMIT 1",
            (lead["lead_id"], outbox_event_id),
        ).fetchone()
        if not reclaiming and latest is not None and latest["state"] == "retry_wait":
            due = _parse(latest["next_retry_at"])
            if due is not None and due > now_dt:
                conn.rollback()
                return {"eventId": outbox_event_id, "leadId": lead["lead_id"], "state": "not_due", "nextRetryAt": latest["next_retry_at"]}
        attempt_no = _next_attempt(conn, outbox, operation=operation, reclaiming=reclaiming)
        token = int(_lead_value(outbox, "fencing_token", 0) or 0) + 1
        lease_expires = _iso(now_dt + timedelta(seconds=float(lease_seconds)))
        conn.execute(
            "UPDATE lead_outbox SET state = 'delivering', lease_owner = ?, lease_expires_at = ?, fencing_token = ?, updated_at = ? WHERE event_id = ?",
            (worker_id, lease_expires, token, stamp, outbox_event_id),
        )
        if operation == "handoff":
            conn.execute("UPDATE leads SET status = 'delivering' WHERE lead_id = ?", (lead["lead_id"],))
        payload: dict[str, Any] | None
        if operation == "withdraw":
            payload = build_withdraw_payload(outbox, lead, occurred_at=stamp)
        else:
            contact = contact_resolver(lead) if contact_resolver is not None else None
            try:
                payload = build_handoff_payload(outbox, lead, contact)
            except ValueError:
                payload = None
        lead_id = lead["lead_id"]
        idempotency_key = outbox["idempotency_key"]
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    _emit(on_event, action="outbox_deliver", leadId=lead_id, eventId=outbox_event_id, state="delivering", attempt=attempt_no, operation=operation, fencingToken=token)

    # Step 2: network call strictly outside any DB lock.
    if payload is None:
        outcome = DeliveryOutcome(kind="schema_mismatch", code="contact_unavailable")
    else:
        try:
            outcome = transport(payload, idempotency_key=idempotency_key)
        except (TimeoutError, httpx.TimeoutException):
            outcome = DeliveryOutcome(kind="retryable", code="timeout")
        except (OSError, httpx.HTTPError):
            outcome = DeliveryOutcome(kind="retryable", code="network_error")
        except Exception:
            outcome = DeliveryOutcome(kind="schema_mismatch", code="transport_error")
    if not isinstance(outcome, DeliveryOutcome) or outcome.kind not in {"accepted", "retryable", "pending", "withdrawn_confirmed", "needs_review", "schema_mismatch"}:
        outcome = DeliveryOutcome(kind="schema_mismatch", code="invalid_outcome")
    if outcome.kind == "accepted" and operation == "handoff" and (
        not isinstance(outcome.source_lead_id, str) or not outcome.source_lead_id.strip()
    ):
        outcome = DeliveryOutcome(kind="schema_mismatch", code="schema_mismatch")

    # Step 3: finalize in a short transaction; fencing token protects against stale workers.
    conn.execute("BEGIN IMMEDIATE")
    try:
        outbox = conn.execute("SELECT * FROM lead_outbox WHERE event_id = ?", (outbox_event_id,)).fetchone()
        lead = conn.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
        withdrawn_now = is_withdrawn(lead)
        current_token = int(_lead_value(outbox, "fencing_token", 0) or 0) if outbox else -1
        current_owner = _lead_value(outbox, "lease_owner") if outbox else None
        current_state = outbox["state"] if outbox else None
        cancelled_by_withdraw = operation == "handoff" and current_state == "cancelled" and withdrawn_now
        if outbox is None or (current_state == "delivering" and (current_token != token or current_owner != worker_id)):
            conn.rollback()
            _emit(on_event, action="outbox_fenced", leadId=lead_id, eventId=outbox_event_id, state="fenced", attempt=attempt_no, operation=operation, fencingToken=token)
            return {"eventId": outbox_event_id, "leadId": lead_id, "state": "fenced", "attempt": attempt_no}
        if not cancelled_by_withdraw and current_state != "delivering":
            conn.rollback()
            _emit(on_event, action="outbox_fenced", leadId=lead_id, eventId=outbox_event_id, state="fenced", attempt=attempt_no, operation=operation, fencingToken=token)
            return {"eventId": outbox_event_id, "leadId": lead_id, "state": "fenced", "attempt": attempt_no}
        code = str(outcome.code or outcome.kind)[:64]

        def clear_lease() -> None:
            conn.execute("UPDATE lead_outbox SET lease_owner = NULL, lease_expires_at = NULL, updated_at = ? WHERE event_id = ?", (stamp, outbox_event_id))

        def handle_retryable() -> dict[str, Any] | None:
            used = conn.execute(
                f"SELECT COUNT(*) AS n FROM handoff_attempts WHERE {_attempt_scope(operation)} AND state NOT IN ('queued', 'cancelled')",
                (lead_id, outbox_event_id),
            ).fetchone()["n"]
            if int(used) >= int(max_attempts):
                conn.execute(
                    "UPDATE handoff_attempts SET state = 'dead_letter', error = ?, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                    (code or "retry_exhausted", lead_id, attempt_no),
                )
                conn.execute("UPDATE lead_outbox SET state = 'dead_letter' WHERE event_id = ?", (outbox_event_id,))
                if operation == "handoff":
                    conn.execute("UPDATE leads SET status = 'dead_letter' WHERE lead_id = ?", (lead_id,))
                clear_lease()
                _emit(on_event, action="outbox_dead_letter", leadId=lead_id, eventId=outbox_event_id, state="dead_letter", attempt=attempt_no, code=code or "retry_exhausted", operation=operation)
                return {"eventId": outbox_event_id, "leadId": lead_id, "state": "dead_letter", "attempt": attempt_no, "code": code or "retry_exhausted"}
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
            if operation == "handoff":
                conn.execute("UPDATE leads SET status = 'retry_wait' WHERE lead_id = ?", (lead_id,))
            clear_lease()
            _emit(on_event, action="outbox_retry_wait", leadId=lead_id, eventId=outbox_event_id, state="retry_wait", attempt=attempt_no, code=code or "retryable", operation=operation)
            return {"eventId": outbox_event_id, "leadId": lead_id, "state": "retry_wait", "attempt": attempt_no, "nextRetryAt": next_at, "code": code or "retryable"}

        if operation == "withdraw":
            if outcome.kind in {"accepted", "withdrawn_confirmed"}:
                conn.execute(
                    "UPDATE handoff_attempts SET state = 'accepted', error = NULL, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                    (lead_id, attempt_no),
                )
                conn.execute("UPDATE lead_outbox SET state = 'accepted' WHERE event_id = ?", (outbox_event_id,))
                conn.execute("UPDATE leads SET status = 'withdrawn', consent_state = 'withdrawn_confirmed' WHERE lead_id = ?", (lead_id,))
                clear_lease()
                final_state = "withdrawn_confirmed"
                _emit(on_event, action="outbox_withdraw_confirmed", leadId=lead_id, eventId=outbox_event_id, state=final_state, attempt=attempt_no, operation=operation)
            elif outcome.kind in {"retryable", "pending"}:
                result = handle_retryable()
                if result is not None:
                    conn.commit()
                    return result
                final_state = "retry_wait"
            else:
                conn.execute(
                    "UPDATE handoff_attempts SET state = 'needs_review', error = ?, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                    (code or "needs_review", lead_id, attempt_no),
                )
                conn.execute("UPDATE lead_outbox SET state = 'needs_review' WHERE event_id = ?", (outbox_event_id,))
                clear_lease()
                final_state = "withdraw_needs_review"
                _emit(on_event, action="outbox_withdraw_needs_review", leadId=lead_id, eventId=outbox_event_id, state=final_state, attempt=attempt_no, code=code or "needs_review", operation=operation)
            conn.commit()
            return {"eventId": outbox_event_id, "leadId": lead_id, "state": final_state, "attempt": attempt_no, "code": code}

        if cancelled_by_withdraw or withdrawn_now:
            if outcome.kind == "accepted":
                conn.execute(
                    "UPDATE handoff_attempts SET state = 'late_accepted_withdrawn', error = 'late accepted ignored after withdrawal', next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                    (lead_id, attempt_no),
                )
                final_state = "late_accepted_withdrawn"
                _emit(on_event, action="outbox_late_accepted", leadId=lead_id, eventId=outbox_event_id, state=final_state, attempt=attempt_no, code="late_accepted_ignored")
            elif outcome.kind == "withdrawn_confirmed":
                conn.execute(
                    "UPDATE handoff_attempts SET state = 'withdrawn_confirmed', error = NULL, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                    (lead_id, attempt_no),
                )
                final_state = "withdrawn_confirmed"
                _emit(on_event, action="outbox_withdraw_confirmed", leadId=lead_id, eventId=outbox_event_id, state=final_state, attempt=attempt_no, operation=operation)
            else:
                conn.execute(
                    "UPDATE handoff_attempts SET state = 'cancelled', error = NULL, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                    (lead_id, attempt_no),
                )
                final_state = "cancelled_withdrawn"
            conn.execute("UPDATE lead_outbox SET state = 'cancelled' WHERE event_id = ? AND state NOT IN ('accepted')", (outbox_event_id,))
            conn.execute(
                "UPDATE leads SET status = 'withdrawn', consent_state = CASE WHEN consent_state = 'withdrawn_confirmed' OR ? = 'withdrawn_confirmed' THEN 'withdrawn_confirmed' ELSE 'withdrawn' END, "
                "consent_withdrawn_at = COALESCE(consent_withdrawn_at, ?) WHERE lead_id = ?",
                (final_state, stamp, lead_id),
            )
            clear_lease()
        elif outcome.kind == "accepted":
            conn.execute(
                "UPDATE handoff_attempts SET state = 'accepted', error = NULL, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                (lead_id, attempt_no),
            )
            conn.execute("UPDATE lead_outbox SET state = 'accepted' WHERE event_id = ?", (outbox_event_id,))
            conn.execute("UPDATE leads SET status = 'accepted', external_ref = ? WHERE lead_id = ?", (outcome.source_lead_id, lead_id))
            clear_lease()
            final_state = "accepted"
            _emit(on_event, action="outbox_accepted", leadId=lead_id, eventId=outbox_event_id, state=final_state, attempt=attempt_no)
        elif outcome.kind == "withdrawn_confirmed":
            conn.execute(
                "UPDATE handoff_attempts SET state = 'withdrawn_confirmed', error = NULL, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                (lead_id, attempt_no),
            )
            conn.execute("UPDATE lead_outbox SET state = 'cancelled' WHERE event_id = ?", (outbox_event_id,))
            conn.execute("UPDATE leads SET status = 'withdrawn', consent_state = 'withdrawn_confirmed', consent_withdrawn_at = COALESCE(consent_withdrawn_at, ?) WHERE lead_id = ?", (stamp, lead_id))
            clear_lease()
            final_state = "withdrawn_confirmed"
            _emit(on_event, action="outbox_withdraw_confirmed", leadId=lead_id, eventId=outbox_event_id, state=final_state, attempt=attempt_no, code="withdrawn_confirmed")
        elif outcome.kind in {"retryable", "pending"}:
            result = handle_retryable()
            if result is not None:
                conn.commit()
                return result
            final_state = "retry_wait"
        else:
            final_state = "needs_review"
            conn.execute(
                "UPDATE handoff_attempts SET state = 'needs_review', error = ?, next_retry_at = NULL WHERE lead_id = ? AND attempt = ?",
                (code or "needs_review", lead_id, attempt_no),
            )
            conn.execute("UPDATE lead_outbox SET state = 'needs_review' WHERE event_id = ?", (outbox_event_id,))
            conn.execute("UPDATE leads SET status = 'needs_review' WHERE lead_id = ?", (lead_id,))
            clear_lease()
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
    worker_id: str = "worker",
    lease_seconds: float = DEFAULT_LEASE_SECONDS,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    base_seconds: float = DEFAULT_BASE_SECONDS,
    max_backoff_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS,
    retry_after_cap_seconds: float = DEFAULT_RETRY_AFTER_CAP_SECONDS,
    jitter: Callable[[float], float] | None = None,
    limit: int = 20,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    contact_resolver: Callable[[sqlite3.Row], dict[str, str] | None] | None = None,
) -> list[dict[str, Any]]:
    """Select fair due events: queued, due retry_wait, or expired delivering leases."""
    stamp = _iso(_utcnow(now))
    rows = conn.execute(
        """
        SELECT o.event_id FROM lead_outbox o
        WHERE o.operation IN ('handoff', 'withdraw')
          AND (
            o.state = 'queued'
            OR (
              o.state = 'retry_wait'
              AND NOT EXISTS (
                SELECT 1 FROM handoff_attempts a
                WHERE a.lead_id = o.lead_id
                  AND a.event_id = o.event_id
                  AND a.operation = o.operation
                  AND a.state = 'retry_wait'
                  AND a.next_retry_at IS NOT NULL
                  AND a.next_retry_at > ?
              )
            )
            OR (o.state = 'delivering' AND (o.lease_expires_at IS NULL OR o.lease_expires_at <= ?))
          )
        ORDER BY o.created_at, o.event_id LIMIT ?
        """,
        (stamp, stamp, int(limit)),
    ).fetchall()
    results = []
    for row in rows:
        results.append(
            process_event(
                conn,
                row["event_id"],
                transport,
                now=now,
                worker_id=worker_id,
                lease_seconds=lease_seconds,
                max_attempts=max_attempts,
                base_seconds=base_seconds,
                max_backoff_seconds=max_backoff_seconds,
                retry_after_cap_seconds=retry_after_cap_seconds,
                jitter=jitter,
                on_event=on_event,
                contact_resolver=contact_resolver,
            )
        )
    return results


def purge_expired_leads(conn: sqlite3.Connection, *, now: datetime | None = None) -> dict[str, Any]:
    """Blank encrypted contact/purpose after retention deadline for terminal leads.

    Keeps ids, payload/consent hashes, tombstones and audit linkage for withdrawal/audit;
    never runs while a delivery event is still active.
    """
    stamp = _iso(_utcnow(now))
    conn.execute("BEGIN IMMEDIATE")
    try:
        rows = conn.execute(
            """
            SELECT l.lead_id FROM leads l
            WHERE l.retention_expires_at IS NOT NULL
              AND l.retention_expires_at <= ?
              AND l.retention_purged_at IS NULL
              AND l.status IN ('accepted', 'resolved', 'dead_letter', 'withdrawn')
              AND NOT EXISTS (
                SELECT 1 FROM lead_outbox o
                WHERE o.lead_id = l.lead_id AND o.state IN ('queued', 'retry_wait', 'delivering')
              )
            """,
            (stamp,),
        ).fetchall()
        ids = [row["lead_id"] for row in rows]
        for lead_id in ids:
            conn.execute(
                "UPDATE leads SET contact_encrypted = '', purpose = '', full_name = NULL, organization = NULL, interests = NULL, retention_purged_at = ? WHERE lead_id = ?",
                (stamp, lead_id),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"purged": len(ids), "leadIds": ids, "at": stamp}
