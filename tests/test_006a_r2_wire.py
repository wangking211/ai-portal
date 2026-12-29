from __future__ import annotations

import json
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from ai_portal.lead_handoff import (
    HttpLeadTransport,
    build_handoff_payload,
    build_withdraw_payload,
    canonical_json,
    classify_status,
    parse_wire_response,
    payload_hash,
)
from tests.test_006a_leads import CORP, T0, _attempts, _client, _create, _lead, _outbox, fixture_contact, pe, po

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = json.loads((ROOT / "content/006a-r2/config/wire_examples.json").read_text(encoding="utf-8"))
HASHES = json.loads((ROOT / "content/006a-r2/config/wire_hash_fixtures.json").read_text(encoding="utf-8"))


def test_006a_r2_canonical_hash_fixtures_and_wire_payload_builders():
    assert canonical_json(EXAMPLES["submit"]) == HASHES["submit"]["canonical"]
    assert payload_hash(EXAMPLES["submit"]) == HASHES["submit"]["sha256"]
    assert canonical_json(EXAMPLES["withdraw"]) == HASHES["withdraw"]["canonical"]
    assert payload_hash(EXAMPLES["withdraw"]) == HASHES["withdraw"]["sha256"]
    # Stable key order independent of insertion order.
    assert canonical_json({"b": 1, "a": {"d": 2, "c": 3}}) == '{"a":{"c":3,"d":2},"b":1}'
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})

    outbox = {"event_id": "evt-1", "idempotency_key": "idem-1"}
    lead = {
        "lead_id": "lead-1", "tenant_id": "tenant-a", "site_id": "ai-engineer", "purpose": "自由文本目的",
        "contact_encrypted": "gAAAA-ciphertext", "notice_version": "fixture-v1", "consent_at": "2026-12-29T00:00:00Z",
        "consent_id": "consent-1", "consent_version": 1, "consent_withdrawn_at": None,
    }
    submit = build_handoff_payload(outbox, lead, {"email": "learner@example.test", "phone": "+14155550123", "extra": "drop"})
    assert submit == {
        "schemaVersion": "1", "eventId": "evt-1", "operation": "submit", "sourceSystem": "ai-portal",
        "siteId": "ai-engineer", "consentId": "consent-1", "consentVersion": 1, "noticeVersion": "fixture-v1",
        "occurredAt": "2026-12-29T00:00:00Z", "consent": True, "purposeCode": "education-consultation",
        "contact": {"email": "learner@example.test", "phone": "+14155550123"},
    }
    assert not ({"contactEncrypted", "tenantRef", "leadId", "purpose", "consentAt", "version", "idempotencyKey"} & set(submit))
    with pytest.raises(ValueError):
        build_handoff_payload(outbox, lead, None)
    with pytest.raises(ValueError):
        build_handoff_payload(outbox, lead, {"email": ""})

    withdraw = build_withdraw_payload(outbox, lead, occurred_at="2026-12-29T00:00:00Z")
    assert withdraw == {
        "schemaVersion": "1", "eventId": "evt-1", "operation": "withdraw", "sourceSystem": "ai-portal",
        "siteId": "ai-engineer", "consentId": "consent-1", "consentVersion": 1, "occurredAt": "2026-12-29T00:00:00Z",
    }
    assert not ({"contact", "contactEncrypted", "purpose", "tenantRef", "leadId", "receiptToken", "idempotencyKey"} & set(withdraw))


def test_006a_r2_wire_response_states_by_operation():
    accepted = parse_wire_response(EXAMPLES["accepted"]["httpStatus"], EXAMPLES["accepted"]["body"], operation="submit")
    assert accepted.kind == "accepted" and accepted.source_lead_id == "fixture-lead"
    assert accepted.receipt_ref == "fixture-receipt" and accepted.current_consent_state == "active"
    assert accepted.current_consent_version == 1

    withdrawn = parse_wire_response(EXAMPLES["withdrawn"]["httpStatus"], EXAMPLES["withdrawn"]["body"], operation="withdraw")
    assert withdrawn.kind == "withdrawn_confirmed" and withdrawn.source_lead_id is None
    assert withdrawn.state == "withdrawn_confirmed" and withdrawn.current_consent_state == "withdrawn"

    pending = parse_wire_response(EXAMPLES["pending"]["httpStatus"], EXAMPLES["pending"]["body"], operation="submit")
    assert pending.kind == "pending" and pending.state == "pending"

    # 200 accepted submit without sourceLeadRef is never accepted.
    missing_ref = parse_wire_response(200, {"receiptRef": "r", "state": "accepted", "consentVersion": 1}, operation="submit")
    assert missing_ref.kind == "schema_mismatch" and missing_ref.code == "response_source_ref"
    # 200 accepted for withdraw is wrong operation/state combination.
    wrong_op = parse_wire_response(200, {"receiptRef": "r", "state": "accepted", "sourceLeadRef": "l"}, operation="withdraw")
    assert wrong_op.kind == "schema_mismatch"
    # Unknown response fields rejected; unknown request fields are covered by AC validator.
    unknown = parse_wire_response(201, {**EXAMPLES["accepted"]["body"], "secretLeak": "x"}, operation="submit")
    assert unknown.kind == "schema_mismatch" and unknown.code == "response_unknown_field"
    # 202 with accepted state or 200 with pending state is inconsistent.
    assert parse_wire_response(202, {**EXAMPLES["accepted"]["body"]}, operation="submit").kind == "schema_mismatch"
    assert parse_wire_response(200, {"receiptRef": "r", "state": "pending", "consentVersion": 1}, operation="submit").kind == "schema_mismatch"
    # rejected -> human review; redirects rejected; retry/status mapping keeps Retry-After.
    rejected = parse_wire_response(200, {"receiptRef": "r", "state": "rejected", "consentVersion": 1}, operation="submit")
    assert rejected.kind == "needs_review" and rejected.code == "source_rejected"
    assert parse_wire_response(302, None, operation="submit").code == "redirect_rejected"
    assert parse_wire_response(401, None, operation="submit").kind == "needs_review"
    assert parse_wire_response(403, None, operation="submit").kind == "needs_review"
    limited = parse_wire_response(429, None, operation="submit", retry_after="7")
    assert limited.kind == "retryable" and limited.code == "http_429" and limited.retry_after == 7.0
    assert parse_wire_response(503, None, operation="withdraw").kind == "retryable"
    assert parse_wire_response(201, ["not", "object"], operation="submit").kind == "schema_mismatch"
    # No PII in any error code/state.
    assert "@" not in json.dumps([accepted.code, missing_ref.code, rejected.code])


class _WireServer:
    def __init__(self):
        self.requests: list[dict] = []
        self.responses: list[tuple[int, dict, dict]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def _reply(self):
                length = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(length) if length else b""
                outer.requests.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                        "body": raw.decode("utf-8") if raw else "",
                    }
                )
                status, body, headers = outer.responses.pop(0)
                data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_POST = _reply
            do_GET = _reply

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def test_006a_r2_http_transport_loopback_success_pending_query_and_failure_mapping():
    server = _WireServer()
    try:
        transport = HttpLeadTransport(
            server.base, "fixture-service-token", audience="ai-course", timeout_seconds=2.0,
            allowed_hosts=("127.0.0.1",),
        )
        submit = EXAMPLES["submit"]
        server.responses.append((202, EXAMPLES["pending"]["body"], {}))
        pending = transport(submit, idempotency_key="fixture-submit")
        assert pending.kind == "pending"
        request = server.requests[-1]
        assert request["method"] == "POST" and request["path"] == "/api/integrations/portal/v1/lead-events"
        assert request["headers"]["authorization"] == "Bearer fixture-service-token"
        assert request["headers"]["x-portal-audience"] == "ai-course"
        assert request["headers"]["idempotency-key"] == "fixture-submit"
        assert request["headers"]["x-request-id"]
        sent = json.loads(request["body"])
        assert sent == submit and "contactEncrypted" not in sent and "contact" in sent
        assert "fixture-service-token" not in json.dumps(pending.__dict__)

        server.responses.append((201, EXAMPLES["accepted"]["body"], {}))
        accepted = transport(submit, idempotency_key="fixture-submit")
        assert accepted.kind == "accepted" and accepted.source_lead_id == "fixture-lead"

        server.responses.append((200, {"receiptRef": "fixture-receipt", "state": "accepted", "sourceLeadRef": "fixture-lead", "consentVersion": 1, "currentConsentVersion": 1, "currentConsentState": "active"}, {}))
        queried = transport.query("fixture-submit")
        assert queried.kind == "accepted" and queried.source_lead_id == "fixture-lead"
        assert server.requests[-1]["method"] == "GET" and server.requests[-1]["path"].endswith("/api/integrations/portal/v1/lead-events/fixture-submit")

        server.responses.append((302, {}, {"Location": "https://evil.example.invalid/"}))
        redirect = transport(submit, idempotency_key="fixture-submit")
        assert redirect.kind == "needs_review" and redirect.code == "redirect_rejected"
        assert len([item for item in server.requests if item["path"] == "/api/integrations/portal/v1/lead-events"]) == 3

        server.responses.append((429, {}, {"Retry-After": "9"}))
        limited = transport(submit, idempotency_key="fixture-submit")
        assert limited.kind == "retryable" and limited.retry_after == 9.0
        server.responses.append((503, {}, {}))
        assert transport(submit, idempotency_key="fixture-submit").kind == "retryable"
        server.responses.append((403, {}, {}))
        denied = transport(submit, idempotency_key="fixture-submit")
        assert denied.kind == "needs_review" and denied.code == "http_403"
        server.responses.append((201, b"x" * (600 * 1024), {}))
        big = transport(submit, idempotency_key="fixture-submit")
        assert big.kind == "schema_mismatch" and big.code == "response_too_large"
        server.responses.append((201, b"not-json", {}))
        bad_json = transport(submit, idempotency_key="fixture-submit")
        assert bad_json.kind == "schema_mismatch" and bad_json.code == "response_json"
    finally:
        server.close()
    # Non-loopback plain http and non-allowlisted hosts are rejected before any request.
    with pytest.raises(ValueError):
        HttpLeadTransport("http://external.example.invalid", "tok")
    with pytest.raises(ValueError, match="allowlisted"):
        HttpLeadTransport("https://external.example.invalid", "tok", allowed_hosts=("other.example.invalid",))
    with pytest.raises(ValueError):
        HttpLeadTransport("http://127.0.0.1:9000", "")


def test_006a_r2_pending_is_not_accepted_and_wire_withdraw_success_needs_no_source_lead_ref(settings):
    app, client = _client(settings)
    conn = app.state.db
    created = _create(client, "r2-pending-1", "13400134001")
    lead_id = created.json()["leadId"]
    event_id = _outbox(app, lead_id)["event_id"]
    pending_outcome = parse_wire_response(202, EXAMPLES["pending"]["body"], operation="submit")
    accepted_outcome = parse_wire_response(201, EXAMPLES["accepted"]["body"], operation="submit")
    queue = [pending_outcome, accepted_outcome]

    first = pe(conn, event_id, lambda payload, *, idempotency_key: queue.pop(0), now=T0, base_seconds=1)
    assert first["state"] == "retry_wait" and first["code"] == "pending"
    assert _lead(app, lead_id)["status"] == "retry_wait" and _lead(app, lead_id)["external_ref"] is None
    assert _outbox(app, lead_id)["state"] == "retry_wait"
    second = pe(
        conn, event_id, lambda payload, *, idempotency_key: queue.pop(0), now=T0 + timedelta(seconds=30),
        base_seconds=1, contact_resolver=fixture_contact,
    )
    assert second["state"] == "accepted"
    assert _lead(app, lead_id)["status"] == "accepted" and _lead(app, lead_id)["external_ref"] == "fixture-lead"

    # accepted submit without sourceLeadRef is treated as schema mismatch -> needs_review, not accepted.
    created_bad = _create(client, "r2-bad-accepted", "13400134002")
    bad_id = created_bad.json()["leadId"]
    bad_event = _outbox(app, bad_id)["event_id"]
    bad_outcome = parse_wire_response(200, {"receiptRef": "r", "state": "accepted", "consentVersion": 1}, operation="submit")
    bad = pe(conn, bad_event, lambda payload, *, idempotency_key: bad_outcome, now=T0)
    assert bad["state"] == "needs_review" and bad["code"] == "response_source_ref"
    assert _lead(app, bad_id)["external_ref"] is None

    # Withdraw success at source: 200 withdrawn_confirmed with no sourceLeadRef confirms withdrawal.
    created_w = _create(client, "r2-withdraw-wire", "13400134003")
    w_id = created_w.json()["leadId"]
    w_receipt = created_w.json()["receiptToken"]
    w_event = _outbox(app, w_id)["event_id"]
    accepted_first = pe(conn, w_event, lambda payload, *, idempotency_key: accepted_outcome, now=T0)
    assert accepted_first["state"] == "accepted"
    assert client.post("/api/public/leads/withdraw", headers=CORP, json={"receiptToken": w_receipt}).status_code == 200
    withdraw_event = _outbox(app, w_id, "withdraw")
    withdraw_outcome = parse_wire_response(200, EXAMPLES["withdrawn"]["body"], operation="withdraw")
    seen = []

    def withdraw_transport(payload, *, idempotency_key):
        seen.append(payload)
        return withdraw_outcome

    assert withdraw_event["state"] == "queued"
    result = process_withdraw = pe(conn, withdraw_event["event_id"], withdraw_transport, now=T0 + timedelta(seconds=1))
    assert process_withdraw["state"] == "withdrawn_confirmed" and result["code"] == "withdrawn_confirmed"
    lead_w = _lead(app, w_id)
    assert lead_w["status"] == "withdrawn" and lead_w["consent_state"] == "withdrawn_confirmed"
    assert _outbox(app, w_id, "withdraw")["state"] == "accepted"
    assert seen and seen[0]["operation"] == "withdraw" and "contact" not in seen[0]


def test_006a_r2_retry_budget_isolated_per_event_and_operation(settings):
    app, client = _client(settings)
    conn = app.state.db
    created = _create(client, "r2-budget-1", "13400134004")
    lead_id = created.json()["leadId"]
    receipt = created.json()["receiptToken"]
    event_id = _outbox(app, lead_id)["event_id"]

    for index in range(2):
        result = pe(
            conn, event_id, lambda payload, *, idempotency_key: classify_status(500),
            now=T0 + timedelta(seconds=600 * index), max_attempts=2, base_seconds=1,
        )
    assert result["state"] == "dead_letter"
    assert _lead(app, lead_id)["status"] == "dead_letter"

    # Withdraw gets its own event/operation budget even after handoff exhausted retries.
    assert client.post("/api/public/leads/withdraw", headers=CORP, json={"receiptToken": receipt}).status_code == 200
    withdraw_event = _outbox(app, lead_id, "withdraw")
    retry = pe(
        conn, withdraw_event["event_id"], lambda payload, *, idempotency_key: classify_status(503),
        now=T0 + timedelta(seconds=1300), max_attempts=2, base_seconds=1,
    )
    # Budget is counted per event+operation: withdraw attempt 1 stays retry_wait even though handoff used 2/2.
    assert retry["state"] == "retry_wait" and retry["code"] == "http_503"
    accepted = pe(
        conn, withdraw_event["event_id"], lambda payload, *, idempotency_key: classify_status(202, source_lead_id="withdraw-ok"),
        now=T0 + timedelta(seconds=2000), max_attempts=2, base_seconds=1,
    )
    assert accepted["state"] == "withdrawn_confirmed"
    assert _lead(app, lead_id)["consent_state"] == "withdrawn_confirmed"
    attempts = _attempts(app, lead_id)
    assert [row["operation"] for row in attempts if row["operation"]] == ["handoff", "handoff", "withdraw", "withdraw"]
    assert any(row["state"] == "dead_letter" for row in attempts) and any(row["state"] == "accepted" for row in attempts)


def test_006a_r2_migration_014_attempt_scope_columns(settings):
    app, client = _client(settings)
    columns = {row[1] for row in app.state.db.execute("PRAGMA table_info(handoff_attempts)")}
    assert {"event_id", "operation"} <= columns
    indexes = {row[1] for row in app.state.db.execute("PRAGMA index_list(handoff_attempts)")}
    assert "idx_handoff_attempts_event" in indexes
    created = _create(client, "r2-mig-1", "13400134005")
    row = _attempts(app, created.json()["leadId"])[0]
    assert row["event_id"] and row["operation"] == "handoff"
