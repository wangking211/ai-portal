from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.portal_app import create_portal_app


def test_health_and_unknown_host(settings):
    create_auth_app(settings)
    client = TestClient(create_portal_app(settings))
    assert client.get("/health").json()["status"] == "ok"
    denied = client.get("/api/public/site", headers={"Host": "evil.example.test"})
    assert denied.status_code == 404
    forged = client.get(
        "/api/public/site",
        headers={"Host": "www.example.test", "X-Forwarded-Host": "edu.example.test"},
    )
    assert forged.status_code == 200
    assert forged.json()["siteId"] == "corporate"


def test_two_hosts_same_build_different_content(settings):
    create_auth_app(settings)
    client = TestClient(create_portal_app(settings))
    corporate = client.get("/", headers={"Host": "www.example.test"})
    education = client.get("/", headers={"Host": "edu.example.test"})
    assert corporate.status_code == 200
    assert education.status_code == 200
    assert "知习行" in corporate.text
    assert "知习行教育" in education.text
    assert "大中专" in education.text
    assert corporate.text != education.text


def test_lead_requires_consent_and_is_idempotent(settings):
    create_auth_app(settings)
    client = TestClient(create_portal_app(settings))
    headers = {"Host": "www.example.test", "Idempotency-Key": "lead-1"}
    denied = client.post(
        "/api/public/leads",
        headers=headers,
        json={"contact": "13800138000", "purpose": "咨询课程", "consent": False},
    )
    assert denied.status_code == 400
    first = client.post(
        "/api/public/leads",
        headers=headers,
        json={"contact": "13800138000", "purpose": "咨询课程", "consent": True, "noticeVersion": "portal-privacy-v1"},
    )
    second = client.post(
        "/api/public/leads",
        headers=headers,
        json={"contact": "13800138000", "purpose": "咨询课程", "consent": True, "noticeVersion": "portal-privacy-v1"},
    )
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["leadId"] == second.json()["leadId"]
    assert first.json()["handoffStatus"] == "queued"


def test_lead_rate_limit(settings):
    create_auth_app(settings)
    client = TestClient(create_portal_app(settings))
    last = None
    for index in range(9):
        last = client.post(
            "/api/public/leads",
            headers={"Host": "www.example.test", "Idempotency-Key": f"rate-{index}"},
            json={"contact": f"1380013800{index}", "purpose": "限流探测", "consent": True, "noticeVersion": "portal-privacy-v1"},
        )
    assert last is not None
    assert last.status_code == 429


def test_workspace_requires_session(settings):
    create_auth_app(settings)
    client = TestClient(create_portal_app(settings), follow_redirects=False)
    denied = client.get("/api/me")
    assert denied.status_code == 401
    launch = client.post("/api/apps/aicourse/launch")
    assert launch.status_code == 401
