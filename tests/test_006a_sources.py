from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

import ai_portal.content_authz as authz
from ai_portal.content_authz import (
    HttpFacultySource,
    HttpOfferSource,
    SourceDenied,
    SourceUnavailable,
    _source_get,
)
from ai_portal.source_gate import validate_source_gate
from ai_portal.source_http import MAX_SOURCE_RESPONSE_BYTES, response_within_limit, validate_source_base

ROOT = Path(__file__).resolve().parents[1]


class _Resp:
    def __init__(self, status_code: int, payload=None, *, headers=None, content: bytes | None = None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.content = content if content is not None else json.dumps(payload if payload is not None else {}).encode("utf-8")

    def json(self):
        if self._payload is None and self.status_code != 200:
            raise ValueError("no json")
        return self._payload


def _patch_get(monkeypatch, response=None, *, error=None):
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        if error is not None:
            raise error
        return response

    monkeypatch.setattr(authz.httpx, "get", fake_get)
    return calls


def test_006a_source_base_guardrails():
    assert validate_source_base("https://source.example.invalid/") == "https://source.example.invalid"
    assert validate_source_base("http://127.0.0.1:9000") == "http://127.0.0.1:9000"
    assert validate_source_base("http://localhost:9000/") == "http://localhost:9000"
    assert validate_source_base("https://source.example.invalid", allowed_hosts=("source.example.invalid",))
    for bad in (
        "http://source.example.invalid",
        "https://user:pass@source.example.invalid",
        "https://source.example.invalid/path",
        "https://source.example.invalid?x=1",
        "https://source.example.invalid#frag",
        "ftp://source.example.invalid",
        "",
    ):
        with pytest.raises(ValueError):
            validate_source_base(bad)
    with pytest.raises(ValueError, match="allowlisted"):
        validate_source_base("https://other.example.invalid", allowed_hosts=("source.example.invalid",))
    with pytest.raises(ValueError, match="allowlisted"):
        validate_source_base("http://127.0.0.1:9000", allowed_hosts=("source.example.invalid",))


def test_006a_response_size_guardrails():
    assert response_within_limit(_Resp(200, {}, headers={"content-length": "10"})) is True
    assert response_within_limit(_Resp(200, {}, headers={"content-length": str(MAX_SOURCE_RESPONSE_BYTES + 1)})) is False
    assert response_within_limit(_Resp(200, {}, headers={"content-length": "not-a-number"})) is False
    assert response_within_limit(_Resp(200, {}, content=b"x" * (MAX_SOURCE_RESPONSE_BYTES + 1))) is False
    assert response_within_limit(_Resp(200, {}, content=b"{}")) is True


def test_006a_source_get_rejects_disallowed_origin_before_network(monkeypatch):
    calls = _patch_get(monkeypatch, _Resp(200, {}))
    with pytest.raises(SourceUnavailable):
        _source_get("http://source.example.invalid", "/x", token="tok", audience="ai-course", timeout=1.0)
    with pytest.raises(SourceUnavailable):
        _source_get("https://other.example.invalid", "/x", token="tok", audience="ai-course", timeout=1.0, allowed_hosts=("source.example.invalid",))
    with pytest.raises(SourceUnavailable):
        _source_get("https://source.example.invalid", "/x", token="", audience="ai-course", timeout=1.0)
    assert calls == []


def test_006a_source_get_timeout_redirect_status_and_size_mapping(monkeypatch):
    calls = _patch_get(monkeypatch, error=httpx.ConnectTimeout("timeout"))
    with pytest.raises(SourceUnavailable, match="timeout"):
        _source_get("https://source.example.invalid", "/x", token="tok", audience="ai-course", timeout=2.0)
    assert calls[0][1]["follow_redirects"] is False and calls[0][1]["timeout"] == 2.0

    for status, expected in (
        (302, SourceUnavailable),
        (301, SourceUnavailable),
        (401, SourceDenied),
        (403, SourceDenied),
        (404, SourceDenied),
        (410, SourceDenied),
        (409, SourceDenied),
        (429, SourceUnavailable),
        (500, SourceUnavailable),
        (503, SourceUnavailable),
        (418, SourceUnavailable),
    ):
        _patch_get(monkeypatch, _Resp(status, {}))
        with pytest.raises(expected):
            _source_get("https://source.example.invalid", "/x", token="tok", audience="ai-course", timeout=2.0)

    _patch_get(monkeypatch, _Resp(200, {}, headers={"content-length": str(MAX_SOURCE_RESPONSE_BYTES + 1)}))
    with pytest.raises(SourceUnavailable, match="large"):
        _source_get("https://source.example.invalid", "/x", token="tok", audience="ai-course", timeout=2.0)
    _patch_get(monkeypatch, _Resp(200, {}, content=b"x" * (MAX_SOURCE_RESPONSE_BYTES + 1)))
    with pytest.raises(SourceUnavailable, match="large"):
        _source_get("https://source.example.invalid", "/x", token="tok", audience="ai-course", timeout=2.0)
    _patch_get(monkeypatch, _Resp(200, ["not", "object"]))
    with pytest.raises(SourceUnavailable):
        _source_get("https://source.example.invalid", "/x", token="tok", audience="ai-course", timeout=2.0)


def test_006a_source_get_request_headers_and_valid_payload(monkeypatch):
    calls = _patch_get(monkeypatch, _Resp(200, {"ok": True}))
    result = _source_get(
        "https://source.example.invalid",
        "/internal/portal/v1/x",
        token="service-token",
        audience="ai-course",
        timeout=3.0,
        params={"sourceCourseId": "GEN-101"},
        allowed_hosts=("source.example.invalid",),
    )
    assert result == {"ok": True}
    url, kwargs = calls[0]
    assert url == "https://source.example.invalid/internal/portal/v1/x"
    assert kwargs["params"] == {"sourceCourseId": "GEN-101"}
    assert kwargs["follow_redirects"] is False and kwargs["timeout"] == 3.0
    assert kwargs["headers"]["Authorization"] == "Bearer service-token"
    assert kwargs["headers"]["X-Portal-Audience"] == "ai-course"
    assert kwargs["headers"]["X-Request-Id"]
    assert kwargs["headers"]["Accept"] == "application/json"


def test_006a_faculty_and_offer_adapters_reject_bad_dto_and_ignore_extra_fields(monkeypatch):
    grant_payload = {
        "kind": "human",
        "providerRef": "provider-1",
        "subjectRef": "subject-1",
        "purpose": "public_faculty",
        "version": "v1",
        "tenantId": "tenant-a",
        "organizationId": "org-a",
        "siteIds": ["education"],
        "expiresAt": "2099-01-01T00:00:00Z",
        "revoked": False,
        "displayName": "Synthetic Teacher",
        "claims": ["mentor"],
        "avatarAllowed": False,
        "secretLeak": "must-not-surface",
        "unexpected": {"nested": True},
    }
    _patch_get(monkeypatch, _Resp(200, grant_payload))
    grant = HttpFacultySource(base="https://source.example.invalid", service_token="tok", allowed_hosts=("source.example.invalid",)).resolve("grant-1")
    assert grant.provider_ref == "provider-1" and grant.subject_ref == "subject-1"
    assert grant.revoked is False and not hasattr(grant, "secretLeak")

    _patch_get(monkeypatch, _Resp(200, {k: v for k, v in grant_payload.items() if k != "providerRef"}))
    with pytest.raises(SourceUnavailable):
        HttpFacultySource(base="https://source.example.invalid", service_token="tok").resolve("grant-1")
    _patch_get(monkeypatch, _Resp(200, {**grant_payload, "kind": "unknown"}))
    with pytest.raises(SourceUnavailable):
        HttpFacultySource(base="https://source.example.invalid", service_token="tok").resolve("grant-1")
    _patch_get(monkeypatch, _Resp(200, {**grant_payload, "revoked": None}))
    revoked = HttpFacultySource(base="https://source.example.invalid", service_token="tok").resolve("grant-1")
    assert revoked.revoked is True  # fail closed unless explicitly not revoked

    offer_payload = {
        "sourceCourseId": "GEN-101",
        "sourceRevision": "rev-7",
        "published": True,
        "available": True,
        "tenantId": "tenant-a",
        "organizationId": "org-a",
        "siteIds": ["education"],
        "validUntil": "2099-01-01T00:00:00Z",
        "launchPath": "https://evil.example.invalid/launch",
        "secretLeak": "must-not-surface",
    }
    _patch_get(monkeypatch, _Resp(200, offer_payload))
    offer = HttpOfferSource(base="https://source.example.invalid", service_token="tok").resolve_offer("GEN-101")
    assert offer.source_revision == "rev-7" and offer.launch_path is None
    assert not hasattr(offer, "secretLeak")
    _patch_get(monkeypatch, _Resp(200, {**offer_payload, "sourceCourseId": "OTHER"}))
    with pytest.raises(SourceUnavailable):
        HttpOfferSource(base="https://source.example.invalid", service_token="tok").resolve_offer("GEN-101")
    _patch_get(monkeypatch, _Resp(200, {k: v for k, v in offer_payload.items() if k != "sourceRevision"}))
    with pytest.raises(SourceUnavailable):
        HttpOfferSource(base="https://source.example.invalid", service_token="tok").resolve_offer("GEN-101")


def test_006a_source_manifest_contracts_block_all_real_sources():
    manifest = json.loads((ROOT / "content/006a/config/source_gate.json").read_text(encoding="utf-8"))
    report = validate_source_gate(manifest)
    assert report["allBlocked"] is True
    for source in manifest["sources"]:
        assert source["status"] == "BLOCKED_REAL_SOURCE"
        assert source["approvedOrigin"] is None and source["ownerApproval"] is None
        assert source["routes"] == [] and source["evidence"] == []
    legacy = json.loads((ROOT / "content/005r5a/config/source_manifest.json").read_text(encoding="utf-8"))
    assert legacy["status"] == "BLOCKED_REAL_SOURCE_UNTIL_OWNER_CONFIRMS"
    assert all(item["status"] == "BLOCKED_REAL_SOURCE" for item in legacy["sources"])
    assert all(item["deployedSha"] is None and item["routes"] == [] for item in legacy["sources"])


def test_006a_real_lead_outbox_worker_fails_closed_blocked_real_source():
    default_env = subprocess.run(
        [sys.executable, str(ROOT / "scripts/lead_outbox_worker.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        env={"PYTHONUTF8": "1"},
    )
    assert default_env.returncode == 2
    assert "NO_GO" in default_env.stdout and "no request sent" in default_env.stdout
    test_env = subprocess.run(
        [sys.executable, str(ROOT / "scripts/lead_outbox_worker.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        env={"PYTHONUTF8": "1", "APP_ENV": "test"},
    )
    assert test_env.returncode == 2
    assert "BLOCKED_REAL_SOURCE" in test_env.stdout and "no request sent" in test_env.stdout
    disabled = subprocess.run(
        [sys.executable, str(ROOT / "scripts/lead_outbox_worker.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        env={"PYTHONUTF8": "1", "APP_ENV": "test", "AI_PORTAL_LEAD_HANDOFF_ENABLED": "1"},
    )
    assert disabled.returncode == 2 and "no request sent" in disabled.stdout
