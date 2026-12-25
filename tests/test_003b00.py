from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_portal.auth_app import create_auth_app
from ai_portal.config import load_settings
from ai_portal.directory import DirectoryClient, DirectoryUnavailable, _valid_user
from ai_portal.portal_app import create_portal_app

ROOT = Path(__file__).resolve().parents[1]


def _staging_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("AI_PORTAL_DATA", str(tmp_path / "portal"))
    monkeypatch.setenv("AI_PORTAL_IDENTITY_DATA", str(tmp_path / "identity"))
    monkeypatch.setenv("DEMO_SEED", "false")
    monkeypatch.setenv("LOCAL_RP_ENABLED", "false")
    monkeypatch.setenv("INDEPENDENT_RP_ENABLED", "false")
    monkeypatch.setenv("AI_PORTAL_DEV_SINGLE_HOST", "false")
    monkeypatch.setenv("AI_PORTAL_JINJA_FALLBACK", "false")
    monkeypatch.setenv("AI_PORTAL_COOKIE_SECURE", "true")
    monkeypatch.setenv("AI_PORTAL_AUTH_ISSUER", "https://auth.example")
    monkeypatch.setenv("AI_PORTAL_DIRECTORY_BASE", "https://directory.example")
    monkeypatch.setenv("AI_PORTAL_PUBLIC_BASE", "https://www.example")
    monkeypatch.setenv("AI_PORTAL_DIRECTORY_TOKEN", "directory-token-value")
    monkeypatch.setenv("AI_PORTAL_PROXY_TOKEN", "proxy-token-value")
    monkeypatch.setenv("AI_PORTAL_HMAC_SECRET", "hmac-secret-value")
    monkeypatch.setenv("AI_PORTAL_REGISTRY_TRUSTED_DIGEST", "a" * 64)
    monkeypatch.setenv("AI_PORTAL_STAGING_ACCESS_TOKEN", "staging-access-token")
    monkeypatch.setenv("AI_PORTAL_FRONTEND_ORIGINS", "https://www.example,https://app.example")


def test_https_origin_does_not_append_dev_port(settings, monkeypatch):
    monkeypatch.setenv("AI_PORTAL_COOKIE_SECURE", "true")
    monkeypatch.setenv("AI_PORTAL_CANONICAL_SCHEME", "https")
    loaded = load_settings()
    create_auth_app(loaded)
    app = create_portal_app(loaded)
    token = (loaded.data_dir / "proxy.token").read_text(encoding="utf-8").strip()
    started = TestClient(app, follow_redirects=False).get(
        "/auth/login",
        headers={
            "Host": "admin.portal.test",
            "X-Portal-Site-Host": "admin.portal.test",
            "X-Portal-Internal-Token": token,
            "X-Forwarded-Proto": "https",
        },
    )
    assert started.status_code == 302
    location = started.headers["location"]
    assert "redirect_uri=https%3A%2F%2Fadmin.portal.test%2Fauth%2Fcallback" in location or "redirect_uri=https://admin.portal.test/auth/callback" in location
    assert ":3010" not in location


def test_untrusted_forwarded_headers_are_ignored(settings):
    create_auth_app(settings)
    client = TestClient(create_portal_app(settings))
    denied = client.get(
        "/api/public/site",
        headers={"Host": "www.example.test", "X-Forwarded-Host": "edu.example.test", "X-Forwarded-Proto": "https"},
    )
    assert denied.status_code == 200
    assert denied.json()["siteId"] == "corporate"


def test_directory_adapter_rejects_missing_sid_and_wrong_issuer():
    with pytest.raises(DirectoryUnavailable):
        _valid_user(
            {
                "issuer": "https://auth.example",
                "sub": "user-alice",
                "subjectId": "user-alice",
                "tenantId": "demo-tenant-a",
                "status": "active",
                "roles": ["learner"],
                "organizations": [{"organization_id": "org-a"}],
            },
            issuer="https://auth.example",
            subject_id="user-alice",
        )
    with pytest.raises(DirectoryUnavailable):
        _valid_user(
            {
                "issuer": "https://other.example",
                "sub": "user-alice",
                "subjectId": "user-alice",
                "tenantId": "demo-tenant-a",
                "status": "active",
                "roles": ["learner"],
                "organizations": [{"organization_id": "org-a"}],
                "activeSids": ["sid-1"],
            },
            issuer="https://auth.example",
            subject_id="user-alice",
        )


def test_directory_base_can_split_from_issuer(settings, monkeypatch):
    monkeypatch.setenv("AI_PORTAL_DIRECTORY_BASE", settings.auth_issuer)
    loaded = load_settings()
    assert loaded.directory_base == loaded.auth_issuer
    create_auth_app(loaded)
    token = (loaded.identity_data_dir / "directory.token").read_text(encoding="utf-8").strip()
    client = DirectoryClient(loaded, token)
    client.ping()
    payload = client.lookup("user-alice", max_age=0)
    assert payload is not None
    assert payload["issuer"] == loaded.auth_issuer
    assert isinstance(payload["activeSids"], list)


def test_staging_requires_access_token_and_hides_index(monkeypatch, tmp_path):
    _staging_env(monkeypatch, tmp_path)
    loaded = load_settings()
    app = create_portal_app(loaded)
    conn = app.state.db
    conn.execute(
        "INSERT OR IGNORE INTO sites (site_id, tenant_id, slug, status, locale, theme, canonical_base, organization_id) VALUES ('corporate', 'demo-tenant-a', 'corporate', 'active', 'zh-CN', 'corporate', 'https://www.example', 'org-a')"
    )
    conn.execute(
        "INSERT OR IGNORE INTO site_domains (host, site_id, verified_at, is_primary, surface) VALUES ('www.example', 'corporate', '2026-12-25T00:00:00+00:00', 1, 'public')"
    )
    conn.commit()
    client = TestClient(app)
    denied = client.get("/robots.txt", headers={"Host": "www.example"})
    assert denied.status_code == 401
    allowed = client.get(
        "/robots.txt",
        headers={"Host": "www.example", "X-Portal-Staging-Token": "staging-access-token"},
    )
    assert allowed.status_code == 200
    assert "Disallow: /" in allowed.text
    assert "Allow: /" not in allowed.text.split("Disallow: /preview")[0]
    assert allowed.headers.get("x-robots-tag") == "noindex, nofollow"


def test_staging_boot_requires_access_token(monkeypatch, tmp_path):
    _staging_env(monkeypatch, tmp_path)
    monkeypatch.delenv("AI_PORTAL_STAGING_ACCESS_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="STAGING_ACCESS_TOKEN"):
        load_settings()


def test_scan_failure_writes_safe_summary(tmp_path, monkeypatch):
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    (evidence / "003-e2e-results.json").write_text(json.dumps([{"id": "x", "status": "PASS"}]), encoding="utf-8")
    (evidence / "003-rp-cookies.json").write_text("{}", encoding="utf-8")
    (evidence / "003-surface-cookies.json").write_text("{}", encoding="utf-8")
    (evidence / "003-run-meta.json").write_text("{}", encoding="utf-8")
    (evidence / "leak.json").write_text('{"password":"PortalDemo!23","code":"abc"}', encoding="utf-8")
    env = os.environ.copy()
    env["AI_PORTAL_EVIDENCE_DIR"] = str(evidence)
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "scan_evidence.py")], cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    summary = json.loads((evidence / "scan-summary.json").read_text(encoding="utf-8"))
    dumped = json.dumps(summary)
    assert summary["ok"] is False
    assert "PortalDemo!23" not in dumped
    assert "abc" not in dumped


def test_ci_uploads_raw_evidence_only_after_scan_success():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "if: steps.scan.outcome == 'success'" in text
    assert "portal-browser-scan-summary" in text
    assert "python scripts/e2e_tls/run.py" in text
    assert "ignoreHTTPSErrors" not in text
