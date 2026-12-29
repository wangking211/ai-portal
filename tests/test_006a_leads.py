from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.lead_handoff import (
    DeliveryOutcome,
    build_handoff_payload,
    classify_status,
    process_event as _process_event,
    process_outbox as _process_outbox,
)
from ai_portal.portal_app import SESSION_COOKIE, create_portal_app
from tests.helpers import bind_session, csrf_token

CORP = {"Host": "www.example.test"}
LAB = {"Host": "lab.example.test"}
NOTICE = "portal-privacy-v1"
T0 = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)


def fixture_contact(lead):
    return {"email": "fixture@example.test"}


def pe(conn, event_id, transport, **kwargs):
    kwargs.setdefault("contact_resolver", fixture_contact)
    return _process_event(conn, event_id, transport, **kwargs)


def po(conn, transport, **kwargs):
    kwargs.setdefault("contact_resolver", fixture_contact)
    return _process_outbox(conn, transport, **kwargs)


def _client(settings):
    create_auth_app(settings)
    app = create_portal_app(settings)
    return app, TestClient(app)


def _create(client: TestClient, key: str, contact: str, *, host: dict | None = None, purpose: str = "咨询合成课程", extra: dict | None = None):
    body = {"contact": contact, "purpose": purpose, "consent": True, "noticeVersion": NOTICE}
    if extra:
        body.update(extra)
    return client.post("/api/public/leads", headers={**(host or CORP), "Idempotency-Key": key}, json=body)


def _outbox(app, lead_id: str, operation: str = "handoff"):
    return app.state.db.execute(
        "SELECT * FROM lead_outbox WHERE lead_id = ? AND operation = ? ORDER BY created_at DESC LIMIT 1",
        (lead_id, operation),
    ).fetchone()


def _lead(app, lead_id: str):
    return app.state.db.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()


def _attempts(app, lead_id: str):
    return app.state.db.execute("SELECT * FROM handoff_attempts WHERE lead_id = ? ORDER BY attempt", (lead_id,)).fetchall()


def test_006a_lead_consent_idempotency_scope_and_minimal_payload(settings):
    app, client = _client(settings)
    missing_consent = client.post(
        "/api/public/leads",
        headers={**CORP, "Idempotency-Key": "consent-0"},
        json={"contact": "13800138000", "purpose": "咨询", "consent": False, "noticeVersion": NOTICE},
    )
    assert missing_consent.status_code == 400
    missing_notice = client.post(
        "/api/public/leads",
        headers={**CORP, "Idempotency-Key": "consent-1"},
        json={"contact": "13800138000", "purpose": "咨询", "consent": True},
    )
    assert missing_notice.status_code == 400
    first = _create(client, "lead-idem-1", "13800138000")
    assert first.status_code == 202, first.text
    body = first.json()
    assert body["handoffStatus"] == "queued" and body["noticeVersion"] == NOTICE
    assert body["receiptToken"] and "13800138000" not in first.text
    lead = _lead(app, body["leadId"])
    assert lead["status"] == "pending" and lead["consent_state"] == "granted"
    outbox = _outbox(app, body["leadId"])
    assert outbox["state"] == "queued"
    assert [row["state"] for row in _attempts(app, body["leadId"])] == ["queued"]

    replay = _create(client, "lead-idem-1", "13800138000")
    assert replay.status_code == 202 and replay.json()["leadId"] == body["leadId"]
    assert replay.json()["handoffStatus"] == "queued"
    assert "13800138000" not in replay.text and "receiptToken" not in replay.json()
    conflict = _create(client, "lead-idem-1", "13800138000", purpose="另一个目的")
    assert conflict.status_code == 409 and "13800138000" not in conflict.text

    # Same Idempotency-Key on another site/scope is a distinct lead.
    other_site = _create(client, "lead-idem-1", "13800138000", host=LAB)
    assert other_site.status_code == 202 and other_site.json()["leadId"] != body["leadId"]

    # Wire v1 submit payload: BFF-resolved contact only; no local ciphertext/tenantRef/leadId/free-text purpose.
    payload = build_handoff_payload(outbox, lead, {"email": "fixture@example.test"})
    assert payload["siteId"] == "corporate" and payload["consentId"] == body["leadId"]
    assert payload["contact"] == {"email": "fixture@example.test"}
    assert payload["noticeVersion"] == NOTICE and payload["schemaVersion"] == "1"
    assert payload["operation"] == "submit" and payload["sourceSystem"] == "ai-portal"
    assert not {"contactEncrypted", "tenantRef", "leadId", "purpose", "consentAt", "version", "idempotencyKey"} & set(payload)
    assert "13800138000" not in json.dumps(payload)
    assert not {"chat", "transcript", "grades", "idCard", "receiptToken"} & set(payload)


def test_006a_lead_retry_backoff_dead_letter_and_review_branches(settings):
    app, client = _client(settings)
    conn = app.state.db

    # 429 + Retry-After, not-due skip, 503, timeout, then accepted.
    created = _create(client, "retry-lead-1", "13900139001")
    lead_id = created.json()["leadId"]
    event_id = _outbox(app, lead_id)["event_id"]
    calls: list[dict] = []
    outcomes: list = [classify_status(429, retry_after="30"), classify_status(503), TimeoutError("timeout"), classify_status(202, source_lead_id="src-lead-1")]

    seen_keys: list[str] = []

    def transport(payload, *, idempotency_key):
        calls.append(payload)
        seen_keys.append(idempotency_key)
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    first = pe(conn, event_id, transport, now=T0, base_seconds=10, max_backoff_seconds=120, jitter=lambda delay: 0)
    assert first["state"] == "retry_wait" and first["nextRetryAt"] == "2026-12-29T12:00:30Z"
    assert first["code"] == "http_429"
    assert _lead(app, lead_id)["status"] == "retry_wait" and _outbox(app, lead_id)["state"] == "retry_wait"

    not_due = pe(conn, event_id, transport, now=T0 + timedelta(seconds=10), base_seconds=10, jitter=lambda delay: 0)
    assert not_due["state"] == "not_due" and len(calls) == 1

    second = pe(conn, event_id, transport, now=T0 + timedelta(seconds=30), base_seconds=10, max_backoff_seconds=120, jitter=lambda delay: 0)
    assert second["state"] == "retry_wait" and second["attempt"] == 2 and second["code"] == "http_503"
    assert second["nextRetryAt"] == "2026-12-29T12:00:50Z"  # 12:00:30 + 10 * 2^1

    third = pe(conn, event_id, transport, now=T0 + timedelta(seconds=60), base_seconds=10, max_backoff_seconds=120, jitter=lambda delay: 0)
    assert third["state"] == "retry_wait" and third["attempt"] == 3 and third["code"] == "timeout"
    assert third["nextRetryAt"] == "2026-12-29T12:01:40Z"  # 12:01:00 + 10 * 2^2

    fourth = pe(conn, event_id, transport, now=T0 + timedelta(seconds=140), base_seconds=10, max_backoff_seconds=120, jitter=lambda delay: 0)
    assert fourth["state"] == "accepted" and fourth["attempt"] == 4
    lead = _lead(app, lead_id)
    assert lead["status"] == "accepted" and lead["external_ref"] == "src-lead-1"
    assert _outbox(app, lead_id)["state"] == "accepted"
    assert [row["state"] for row in _attempts(app, lead_id)] == ["retry_wait", "retry_wait", "retry_wait", "accepted"]
    assert len(calls) == 4 and all(key == "retry-lead-1" for key in seen_keys)
    assert calls[0]["contact"] == {"email": "fixture@example.test"} and calls[0]["operation"] == "submit"
    # Accepted events are not resent.
    assert pe(conn, event_id, transport, now=T0 + timedelta(seconds=500))["state"] == "skipped"

    # Exhausting retries enters dead-letter with fixed codes and no contact plaintext.
    created2 = _create(client, "dead-lead-1", "13900139002")
    lead2 = created2.json()["leadId"]
    event2 = _outbox(app, lead2)["event_id"]
    events: list[dict] = []

    def always_500(payload, *, idempotency_key):
        return classify_status(500)

    for index in range(3):
        result = pe(
            conn, event2, always_500, now=T0 + timedelta(seconds=1000 * index),
            max_attempts=3, base_seconds=1, on_event=events.append,
        )
    assert result["state"] == "dead_letter" and result["code"] == "http_500"
    assert _lead(app, lead2)["status"] == "dead_letter"
    attempts = _attempts(app, lead2)
    assert [row["state"] for row in attempts] == ["retry_wait", "retry_wait", "dead_letter"]
    assert all("13900139002" not in (row["error"] or "") for row in attempts)
    assert events and all("13900139002" not in json.dumps(item) for item in events)
    assert all(set(item) <= {"action", "leadId", "eventId", "state", "attempt", "code", "operation", "fencingToken"} for item in events)

    # 401/403/schema mismatch go straight to human review, never auto-retry.
    for key, contact, outcome, expected_code in (
        ("review-401", "13900139003", classify_status(401), "http_401"),
        ("review-403", "13900139004", classify_status(403), "http_403"),
        ("review-schema", "13900139005", classify_status(202, schema_ok=False), "schema_mismatch"),
        ("review-missing-id", "13900139006", DeliveryOutcome(kind="accepted", source_lead_id=None), "schema_mismatch"),
    ):
        created3 = _create(client, key, contact)
        lead3 = created3.json()["leadId"]
        event3 = _outbox(app, lead3)["event_id"]
        result3 = pe(conn, event3, lambda payload, *, idempotency_key, _o=outcome: _o, now=T0)
        assert result3["state"] == "needs_review"
        assert _lead(app, lead3)["status"] == "needs_review"
        assert _outbox(app, lead3)["state"] == "needs_review"
        assert _attempts(app, lead3)[-1]["error"] == expected_code
        assert pe(conn, event3, lambda payload, *, idempotency_key: outcome, now=T0)["state"] == "skipped"


def test_006a_withdraw_priority_late_accept_and_manual_takeover(settings):
    app, client = _client(settings)
    conn = app.state.db

    # Withdraw while retry_wait cancels future delivery.
    created = _create(client, "withdraw-wait-1", "13700137001")
    lead_id = created.json()["leadId"]
    receipt = created.json()["receiptToken"]
    event_id = _outbox(app, lead_id)["event_id"]
    calls = []

    def retry_transport(payload, *, idempotency_key):
        calls.append(payload)
        return classify_status(500)

    assert pe(conn, event_id, retry_transport, now=T0)["state"] == "retry_wait"
    withdrawn = client.post("/api/public/leads/withdraw", headers=CORP, json={"receiptToken": receipt})
    assert withdrawn.status_code == 200 and withdrawn.json()["handoffStatus"] == "withdrawn"
    assert _lead(app, lead_id)["status"] == "withdrawn" and _lead(app, lead_id)["consent_state"] == "withdrawn"
    assert _outbox(app, lead_id, "handoff")["state"] == "cancelled"
    assert _outbox(app, lead_id, "withdraw")["state"] == "queued"
    handoff_attempts = [row for row in _attempts(app, lead_id) if "#withdraw" not in row["idempotency_key"]]
    assert all(row["state"] == "cancelled" for row in handoff_attempts)
    assert pe(conn, event_id, retry_transport, now=T0 + timedelta(seconds=10000))["state"] == "skipped"
    assert len(calls) == 1
    replay = _create(client, "withdraw-wait-1", "13700137001")
    assert replay.json()["handoffStatus"] == "withdrawn"

    # Late acceptance during withdrawal never restores consent/status.
    created2 = _create(client, "withdraw-race-1", "13700137002")
    lead2 = created2.json()["leadId"]
    receipt2 = created2.json()["receiptToken"]
    event2 = _outbox(app, lead2)["event_id"]

    def withdraw_during_call(payload, *, idempotency_key):
        response = client.post("/api/public/leads/withdraw", headers=CORP, json={"receiptToken": receipt2})
        assert response.status_code == 200
        return classify_status(202, source_lead_id="src-late-1")

    late = pe(conn, event2, withdraw_during_call, now=T0)
    assert late["state"] == "late_accepted_withdrawn"
    lead2_row = _lead(app, lead2)
    assert lead2_row["status"] == "withdrawn" and lead2_row["consent_state"] == "withdrawn"
    assert lead2_row["external_ref"] is None
    assert any(row["state"] == "late_accepted_withdrawn" for row in _attempts(app, lead2))
    assert _outbox(app, lead2, "handoff")["state"] == "cancelled"
    assert _create(client, "withdraw-race-1", "13700137002").json()["handoffStatus"] == "withdrawn"

    # Manual takeover: minimal permission, no revival of withdrawn, retry still needs source acceptance.
    op_app, operator, _row, _sid = bind_session(settings, "operator")
    operator_client = TestClient(op_app)
    operator_csrf = csrf_token(op_app, operator)
    editor_app, editor, _erow, _esid = bind_session(settings, "editor")
    editor_client = TestClient(editor_app)
    editor_csrf = csrf_token(editor_app, editor)

    denied_editor = editor_client.post(
        f"/api/admin/leads/{lead_id}/takeover",
        cookies={SESSION_COOKIE: editor},
        headers={"X-CSRF-Token": editor_csrf},
        json={"action": "retry"},
    )
    assert denied_editor.status_code == 403
    for action in ("retry", "resolve"):
        revived = operator_client.post(
            f"/api/admin/leads/{lead_id}/takeover",
            cookies={SESSION_COOKIE: operator},
            headers={"X-CSRF-Token": operator_csrf},
            json={"action": action},
        )
        assert revived.status_code == 409
    no_csrf = operator_client.post(
        f"/api/admin/leads/{lead_id}/takeover",
        cookies={SESSION_COOKIE: operator},
        json={"action": "retry"},
    )
    assert no_csrf.status_code == 403

    # needs_review -> manual resolve closes the review without inventing acceptance.
    created3 = _create(client, "manual-resolve-1", "13700137003")
    lead3 = created3.json()["leadId"]
    event3 = _outbox(app, lead3)["event_id"]
    assert pe(conn, event3, lambda payload, *, idempotency_key: classify_status(403), now=T0)["state"] == "needs_review"
    invalid = operator_client.post(
        f"/api/admin/leads/{lead3}/takeover",
        cookies={SESSION_COOKIE: operator},
        headers={"X-CSRF-Token": operator_csrf},
        json={"action": "delete"},
    )
    assert invalid.status_code == 422
    resolved = operator_client.post(
        f"/api/admin/leads/{lead3}/takeover",
        cookies={SESSION_COOKIE: operator},
        headers={"X-CSRF-Token": operator_csrf},
        json={"action": "resolve"},
    )
    assert resolved.status_code == 200 and resolved.json()["handoffStatus"] == "resolved"
    assert _lead(app, lead3)["status"] == "resolved" and _outbox(app, lead3)["state"] == "resolved"
    again = operator_client.post(
        f"/api/admin/leads/{lead3}/takeover",
        cookies={SESSION_COOKIE: operator},
        headers={"X-CSRF-Token": operator_csrf},
        json={"action": "resolve"},
    )
    assert again.status_code == 409

    # needs_review -> manual retry only requeues; acceptance requires the source outcome.
    created4 = _create(client, "manual-retry-1", "13700137004")
    lead4 = created4.json()["leadId"]
    event4 = _outbox(app, lead4)["event_id"]
    assert pe(conn, event4, lambda payload, *, idempotency_key: classify_status(401), now=T0)["state"] == "needs_review"
    retried = operator_client.post(
        f"/api/admin/leads/{lead4}/takeover",
        cookies={SESSION_COOKIE: operator},
        headers={"X-CSRF-Token": operator_csrf},
        json={"action": "retry"},
    )
    assert retried.status_code == 202 and retried.json()["handoffStatus"] == "queued"
    assert _lead(app, lead4)["status"] == "pending" and _outbox(app, lead4)["state"] == "queued"
    assert _lead(app, lead4)["external_ref"] is None
    accepted = pe(conn, event4, lambda payload, *, idempotency_key: classify_status(202, source_lead_id="src-manual-1"), now=T0)
    assert accepted["state"] == "accepted" and _lead(app, lead4)["external_ref"] == "src-manual-1"
    # Existing admin handoff endpoint also rejects withdrawn leads and accepts valid requeues.
    withdrawn_retry = operator_client.post(
        f"/api/admin/leads/{lead_id}/handoff",
        cookies={SESSION_COOKIE: operator},
        headers={"X-CSRF-Token": operator_csrf, "Idempotency-Key": "retry-withdrawn"},
    )
    assert withdrawn_retry.status_code == 409

    # process_outbox drives queued rows in one pass (synthetic transport double).
    created5 = _create(client, "batch-outbox-1", "13700137005")
    lead5 = created5.json()["leadId"]
    results = po(conn, lambda payload, *, idempotency_key: classify_status(202, source_lead_id="src-batch-1"), now=T0)
    assert any(item.get("leadId") == lead5 and item.get("state") == "accepted" for item in results)
    assert _lead(app, lead5)["status"] == "accepted"
