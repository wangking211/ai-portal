from __future__ import annotations

import csv
import json
from pathlib import Path

from ai_portal.lead_handoff import build_handoff_payload, build_withdraw_payload

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_STATUSES = {
    "NOT_RUN",
    "PASS_FIXTURE",
    "PASS_REAL",
    "FAIL",
    "BLOCKED_REAL_SOURCE",
    "BLOCKED_DEVICE",
    "BLOCKED",
    "NO_GO",
}


def _load(rel: str):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def test_006a_r1_ownership_freeze_reuses_authoritative_products():
    ownership = _load("content/006a-r1/config/ownership.json")
    assert len(ownership) == 15 and len({item["capability"] for item in ownership}) == 15
    by_cap = {item["capability"]: item for item in ownership}
    assert by_cap["lead-crm-nurture-trial"]["authority"] == "ai-course"
    assert by_cap["lead-crm-nurture-trial"]["decision"] == "REUSE"
    assert "CRM" in by_cap["lead-crm-nurture-trial"]["portalAction"]
    for capability in ("campaign-partner-commission", "class-scheduling-attendance", "supervision-studyplan"):
        assert by_cap[capability]["authority"] == "ai-course" and by_cap[capability]["decision"] == "REUSE"
    assert by_cap["course-catalog-outline"]["authority"] == "ai-course" and by_cap["course-catalog-outline"]["decision"] == "PROJECTION"
    assert by_cap["faculty-human"]["authority"] == "ai-course" and by_cap["faculty-ai"]["authority"] == "deeptutor-platform"
    assert by_cap["identity"]["authority"] == "ai-platform" and by_cap["identity"]["decision"] == "REUSE"
    assert by_cap["agent-runtime"]["authority"] == "mind-os" and by_cap["agent-runtime"]["decision"] == "REUSE"
    assert by_cap["portal-brand-cms"]["authority"] == "ai-portal" and by_cap["portal-brand-cms"]["decision"] == "KEEP"
    assert by_cap["public-consultation"]["authority"] == "ai-portal" and by_cap["public-consultation"]["decision"] == "ADAPT"
    assert by_cap["delivery-outbox"]["authority"] == "ai-portal" and by_cap["delivery-outbox"]["decision"] == "ADAPT"
    # Portal must not own CRM/class/campaign/supervision/identity/runtime authority.
    for capability in (
        "lead-crm-nurture-trial", "campaign-partner-commission", "class-scheduling-attendance",
        "supervision-studyplan", "learning-tutor", "identity", "agent-runtime",
    ):
        assert by_cap[capability]["authority"] != "ai-portal"
    # Portal outbox must explicitly stay technical delivery, not CRM funnel.
    assert "CRM" in by_cap["delivery-outbox"]["portalAction"] or "技术" in by_cap["delivery-outbox"]["portalAction"]


def test_006a_r1_lead_event_fixture_and_portal_payloads_match_contract():
    events = _load("content/006a-r1/config/lead_events.json")
    assert events["mode"] == "TEST_FIXTURE_ONLY"
    submit, withdraw = events["submit"], events["withdraw"]
    assert submit["schemaVersion"] == withdraw["schemaVersion"] == "1"
    assert submit["sourceSystem"] == withdraw["sourceSystem"] == "ai-portal"
    assert withdraw["consentId"] == submit["consentId"] and withdraw["consentVersion"] > submit["consentVersion"]
    assert "contact" not in withdraw
    assert submit["contact"]["email"].endswith(".test")
    assert events["response"]["receiptRef"] and "sourceLeadRef" in events["response"]
    assert not any(key.lower() in {"password", "secret", "apikey", "api_key", "token"} for key in json.dumps(events).split('"'))

    outbox = {"event_id": "evt-1", "idempotency_key": "idem-1"}
    lead = {
        "lead_id": "lead-1",
        "tenant_id": "tenant-a",
        "site_id": "ai-engineer",
        "purpose": "咨询合成课程",
        "contact_encrypted": "gAAAA-ciphertext",
        "notice_version": "portal-privacy-v1",
        "consent_at": "2026-12-29T00:00:00Z",
        "consent_id": "consent-1",
        "consent_version": 2,
        "consent_withdrawn_at": "2026-12-29T00:05:00Z",
    }
    submit_payload = build_handoff_payload(outbox, lead, {"email": "fixture@example.test"})
    assert submit_payload["schemaVersion"] == "1" and submit_payload["operation"] == "submit"
    assert submit_payload["sourceSystem"] == "ai-portal" and submit_payload["siteId"] == "ai-engineer"
    assert submit_payload["consentId"] == "consent-1" and submit_payload["consentVersion"] == 2
    assert submit_payload["noticeVersion"] == "portal-privacy-v1" and submit_payload["consent"] is True
    assert submit_payload["occurredAt"] == "2026-12-29T00:00:00Z"
    assert submit_payload["contact"] == {"email": "fixture@example.test"}
    assert not ({"contactEncrypted", "tenantRef", "leadId", "purpose", "version", "idempotencyKey"} & set(submit_payload))
    assert "咨询合成课程" not in json.dumps(submit_payload)
    assert "gAAAA-ciphertext" not in json.dumps(submit_payload)
    assert not ({"chat", "transcript", "grades", "idCard", "receiptToken"} & set(submit_payload))

    withdraw_payload = build_withdraw_payload(outbox, lead)
    assert withdraw_payload["schemaVersion"] == "1" and withdraw_payload["operation"] == "withdraw"
    assert withdraw_payload["sourceSystem"] == "ai-portal" and withdraw_payload["siteId"] == "ai-engineer"
    assert withdraw_payload["consentId"] == "consent-1" and withdraw_payload["consentVersion"] == 2
    assert withdraw_payload["occurredAt"] == "2026-12-29T00:05:00Z"
    assert set(withdraw_payload) == {"schemaVersion", "eventId", "operation", "sourceSystem", "siteId", "consentId", "consentVersion", "occurredAt"}
    assert not ({"contact", "contactEncrypted", "purpose", "receiptToken", "idempotencyKey", "tenantRef"} & set(withdraw_payload))


def test_006a_r1_frontend_proxy_allows_consult_route_only_as_public_post():
    proxy = (ROOT / "frontend/lib/proxy.ts").read_text(encoding="utf-8")
    assert '/^\\/api\\/public\\/consult\\/recommendations$/' in proxy
    component = (ROOT / "frontend/components/PublicConsult.tsx").read_text(encoding="utf-8")
    assert "/api/public/consult/recommendations" in component
    assert "requiresContact" in component and "consultOnly" in component
    page = (ROOT / "frontend/app/[...route]/page.tsx").read_text(encoding="utf-8")
    assert "PublicConsult" in page and 'path === "/contact"' in page


def test_006a_r1_acceptance_matrix_and_report_structure():
    report = (ROOT / "docs/REPORT-006A-R1.md").read_text(encoding="utf-8")
    for needle in (
        "REPORT-006A-R1", "90120b31d291187a4c39ac8955e4b03ecf844ec0", "eba5c3c7df3e75f824d58bfe304ff180c168518d",
        "BLOCKED_REAL_SOURCE", "BLOCKED_DEVICE", "NO_GO", "migration_drill_013", "lead_handoff.py",
    ):
        assert needle in report, needle
    assert "{{" not in report
    with (ROOT / "tests/acceptance-006a-r1.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 45 and len({row["checkId"] for row in rows}) == 45
    assert [row["checkId"] for row in rows] == [f"R1-C{i:02d}" for i in range(1, 46)]
    assert {row["taskId"] for row in rows} == {f"T{i:02d}" for i in range(10)}
    for row in rows:
        assert row["status"] in ALLOWED_STATUSES
        if row["status"] == "PASS_FIXTURE":
            assert row["testedSha"] and row["evidence"], row["checkId"]
        if row["status"] != "NOT_RUN":
            assert row["evidence"], row["checkId"]
        assert row["status"] != "PASS_REAL", "real-source evidence absent; PASS_REAL is not allowed"
