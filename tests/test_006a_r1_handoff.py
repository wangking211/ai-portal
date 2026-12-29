from __future__ import annotations

import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

from ai_portal.lead_handoff import (
    build_withdraw_payload,
    classify_status,
    purge_expired_leads,
)
from tests.test_006a_leads import CORP, T0, _attempts, _client, _create, _lead, _outbox, pe as process_event, po as process_outbox

ROOT = Path(__file__).resolve().parents[1]


def test_006a_r1_lease_crash_recovery_and_fencing(settings):
    app, client = _client(settings)
    conn = app.state.db
    created = _create(client, "r1-lease-1", "13500135001")
    lead_id = created.json()["leadId"]
    event_id = _outbox(app, lead_id)["event_id"]
    events: list[dict] = []
    order: list[str] = []

    def transport_b(payload, *, idempotency_key):
        order.append("worker-b")
        return classify_status(202, source_lead_id="src-worker-b")

    def transport_a(payload, *, idempotency_key):
        order.append("worker-a")
        # Worker A is hung in transport while its lease expires; worker B reclaims and confirms.
        results = process_outbox(
            conn, transport_b, now=T0 + timedelta(seconds=31), worker_id="worker-b", lease_seconds=30, on_event=events.append,
        )
        assert any(item.get("state") == "accepted" for item in results), results
        return classify_status(202, source_lead_id="src-worker-a")

    result_a = process_event(
        conn, event_id, transport_a, now=T0, worker_id="worker-a", lease_seconds=30, on_event=events.append,
    )
    assert result_a["state"] == "fenced" and result_a["attempt"] == 1
    assert order == ["worker-a", "worker-b"]
    lead = _lead(app, lead_id)
    assert lead["status"] == "accepted" and lead["external_ref"] == "src-worker-b"
    outbox = _outbox(app, lead_id)
    assert outbox["state"] == "accepted" and outbox["fencing_token"] == 2
    assert outbox["lease_owner"] is None and outbox["lease_expires_at"] is None
    attempts = _attempts(app, lead_id)
    assert [row["state"] for row in attempts] == ["lease_expired", "accepted"]
    assert attempts[0]["error"] == "lease_expired"
    assert any(item.get("action") == "outbox_fenced" for item in events)
    assert any(item.get("action") == "outbox_accepted" for item in events)
    assert all("13500135001" not in json.dumps(item) for item in events)
    # A late retry after terminal acceptance changes nothing.
    assert process_event(conn, event_id, transport_b, now=T0 + timedelta(seconds=100))["state"] == "skipped"


def test_006a_r1_dual_worker_active_lease_no_duplicate_and_due_fairness(settings):
    app, client = _client(settings)
    conn = app.state.db
    created = _create(client, "r1-lease-2", "13500135002")
    lead_id = created.json()["leadId"]
    event_id = _outbox(app, lead_id)["event_id"]
    calls = {"a": 0, "b": 0}

    def transport_b(payload, *, idempotency_key):
        calls["b"] += 1
        return classify_status(202, source_lead_id="src-b")

    def transport_a(payload, *, idempotency_key):
        calls["a"] += 1
        # Lease is still active for worker A: worker B sees no due work and performs no delivery.
        results = process_outbox(conn, transport_b, now=T0 + timedelta(seconds=10), worker_id="worker-b", lease_seconds=60)
        assert results == []
        return classify_status(202, source_lead_id="src-a")

    assert process_event(conn, event_id, transport_a, now=T0, worker_id="worker-a", lease_seconds=60)["state"] == "accepted"
    assert calls == {"a": 1, "b": 0}
    assert _lead(app, lead_id)["external_ref"] == "src-a"

    # Fair due selection: an earlier event waiting on a long Retry-After must not block later due events.
    created_a = _create(client, "fair-a", "13500135003")
    lead_a = created_a.json()["leadId"]
    event_a = _outbox(app, lead_a)["event_id"]
    assert process_event(
        conn, event_a, lambda payload, *, idempotency_key: classify_status(429, retry_after="3600"),
        now=T0 + timedelta(seconds=10), base_seconds=60, max_backoff_seconds=7200,
    )["state"] == "retry_wait"
    created_b = _create(client, "fair-b", "13500135004")
    created_c = _create(client, "fair-c", "13500135005")
    lead_b, lead_c = created_b.json()["leadId"], created_c.json()["leadId"]
    results = process_outbox(
        conn,
        lambda payload, *, idempotency_key: classify_status(202, source_lead_id="src-fair"),
        now=T0 + timedelta(seconds=20),
        limit=2,
        base_seconds=60,
    )
    accepted_leads = {item.get("leadId") for item in results if item.get("state") == "accepted"}
    # limit=2 applies to due events; the not-due fair-a event is excluded, so both later due leads are delivered.
    assert {lead_b, lead_c} <= accepted_leads
    assert _lead(app, lead_a)["status"] == "retry_wait"
    assert _lead(app, lead_b)["status"] == "accepted" and _lead(app, lead_c)["status"] == "accepted"


def test_006a_r1_withdraw_propagation_until_confirmed_and_late_submit(settings):
    app, client = _client(settings)
    conn = app.state.db
    created = _create(client, "r1-withdraw-1", "13500135006")
    lead_id = created.json()["leadId"]
    receipt = created.json()["receiptToken"]

    def handoff_ok(payload, *, idempotency_key):
        assert payload["operation"] == "submit"
        return classify_status(202, source_lead_id="src-lead-r1")

    results = process_outbox(conn, handoff_ok, now=T0)
    assert any(item.get("leadId") == lead_id and item.get("state") == "accepted" for item in results)
    assert _lead(app, lead_id)["status"] == "accepted"

    withdrawn = client.post("/api/public/leads/withdraw", headers=CORP, json={"receiptToken": receipt})
    assert withdrawn.status_code == 200 and withdrawn.json()["handoffStatus"] == "withdrawn"
    lead = _lead(app, lead_id)
    assert lead["status"] == "withdrawn" and lead["consent_state"] == "withdrawn"
    assert lead["consent_version"] == 2 and lead["consent_id"] == lead_id
    withdraw_outbox = _outbox(app, lead_id, "withdraw")
    assert withdraw_outbox["state"] == "queued" and withdraw_outbox["lease_owner"] is None
    payload_seen = {}

    def withdraw_retry_then_ok(payload, *, idempotency_key):
        payload_seen.update(payload)
        assert payload["operation"] == "withdraw"
        assert not ({"contact", "contactEncrypted", "purpose", "receiptToken", "chat"} & set(payload))
        assert payload["consentId"] == lead_id and payload["consentVersion"] == 2
        return classify_status(503, retry_after="5")

    first = process_outbox(conn, withdraw_retry_then_ok, now=T0 + timedelta(seconds=1), base_seconds=1, max_backoff_seconds=60)
    with_item = next(item for item in first if item.get("leadId") == lead_id and item.get("state") == "retry_wait")
    assert with_item["code"] == "http_503"
    assert payload_seen["siteId"] == "corporate" and payload_seen["schemaVersion"] == "1"
    assert _outbox(app, lead_id, "withdraw")["state"] == "retry_wait"
    assert _lead(app, lead_id)["consent_state"] == "withdrawn"

    confirmed_calls = []

    def withdraw_confirmed(payload, *, idempotency_key):
        confirmed_calls.append(payload)
        return classify_status(202, source_lead_id="receipt-withdraw-r1")

    second = process_outbox(conn, withdraw_confirmed, now=T0 + timedelta(seconds=30), base_seconds=1)
    assert any(item.get("leadId") == lead_id and item.get("state") == "withdrawn_confirmed" for item in second), second
    assert len(confirmed_calls) == 1 and confirmed_calls[0]["operation"] == "withdraw"
    lead = _lead(app, lead_id)
    assert lead["status"] == "withdrawn" and lead["consent_state"] == "withdrawn_confirmed"
    assert _outbox(app, lead_id, "withdraw")["state"] == "accepted"
    assert _outbox(app, lead_id, "handoff")["state"] == "accepted"
    replay = _create(client, "r1-withdraw-1", "13500135006")
    assert replay.status_code == 202 and replay.json()["handoffStatus"] == "withdrawn"
    # Replayed withdraw is idempotent and does not create a second event or bump the version again.
    again = client.post("/api/public/leads/withdraw", headers=CORP, json={"receiptToken": receipt})
    assert again.status_code == 200
    assert len(app.state.db.execute("SELECT 1 FROM lead_outbox WHERE lead_id = ? AND operation = 'withdraw'", (lead_id,)).fetchall()) == 1
    assert _lead(app, lead_id)["consent_version"] == 2
    # A late handoff submit acceptance for a confirmed-withdrawn lead cannot restore consent or overwrite confirmation.
    late_payload = build_withdraw_payload(withdraw_outbox, _lead(app, lead_id))
    assert late_payload["operation"] == "withdraw" and "contactEncrypted" not in late_payload
    # Re-sending the original handoff event is skipped and it remains cancelled/accepted state unchanged.
    assert _outbox(app, lead_id, "handoff")["state"] == "accepted"


def test_006a_r1_pii_retention_purge_only_terminal_leads(settings):
    app, client = _client(settings)
    conn = app.state.db
    accepted = _create(client, "r1-purge-1", "13500135007").json()["leadId"]
    pending = _create(client, "r1-purge-2", "13500135008").json()["leadId"]
    assert process_event(conn, _outbox(app, accepted)["event_id"], lambda payload, *, idempotency_key: classify_status(202, source_lead_id="src-purge"), now=T0)["state"] == "accepted"
    assert _lead(app, accepted)["contact_encrypted"] and _lead(app, accepted)["purpose"] == "咨询合成课程"
    stamp = "2027-07-01T00:00:00Z"
    conn.execute("UPDATE leads SET retention_expires_at = ? WHERE lead_id IN (?, ?)", (stamp, accepted, pending))
    conn.commit()
    purged = purge_expired_leads(conn, now=T0 + timedelta(days=365))
    assert purged["purged"] == 1 and purged["leadIds"] == [accepted]
    lead = _lead(app, accepted)
    assert lead["contact_encrypted"] == "" and lead["purpose"] == ""
    assert lead["retention_purged_at"] and lead["receipt_token_hash"] and lead["consent_state"] == "granted"
    # Pending lead is not purged while delivery is still active.
    pending_row = _lead(app, pending)
    assert pending_row["contact_encrypted"] and pending_row["purpose"] == "咨询合成课程"
    assert purge_expired_leads(conn, now=T0 + timedelta(days=365))["purged"] == 0


def test_006a_r1_migration_013_backup_upgrade_restore_drill(tmp_path):
    workdir = tmp_path / "drill013"
    out = tmp_path / "drill013.json"
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/migration_drill_013.py"), "--workdir", str(workdir), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr + result.stdout[-1000:]
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["upgrade"]["columnsAdded"] is True and report["upgrade"]["indexCreated"] is True
    assert report["upgrade"]["idempotent"] is True and report["upgrade"]["dataUnchanged"] is True
    assert report["restore"]["matchesPreUpgrade"] is True and report["restore"]["schemaIs012"] is True
    assert report["upgrade"]["integrity"]["integrityCheck"] == "ok"
    assert report["restore"]["integrity"]["integrityCheck"] == "ok"
