"""Loopback-only synthetic showcase source for the 005R5A browser fixture.

This is test-fixture infrastructure, separate from production adapters. It speaks the
same HTTP contract as ``HttpShowcaseSource`` and serves only synthetic adult/team/age
cases. One adult grant can be revoked permanently to verify fail-closed public reads.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

TENANT = "r5a-fixture-tenant"
ORG = "r5a-fixture-org"
LEARNER_SUB = "r5a-learner"
PROFILE_SLUG = "r5a-fixture-learner"
ADULT_WORK_ID = "r5a-work-adult"
ADULT_REVISION_ID = "rev-1"
ADULT_SLUG = "r5a-synthetic-work"


def _digest(label: str) -> str:
    return "sha256:" + hashlib.sha256(f"r5a-showcase-fixture|{label}".encode("utf-8")).hexdigest()


def _projection(
    *,
    work_id: str,
    title: str,
    summary: str,
    category: str,
    digest: str,
    grant_ref: str,
    adult: bool,
    minor: bool,
    age_verified: bool,
    team_consents_complete: bool,
    contributors: list[str],
    profile_slug: str | None = PROFILE_SLUG,
    grant_state: str = "granted",
    grant_version: int = 1,
    purpose: str = "public_showcase",
    creators: list[dict[str, str]] | None = None,
) -> dict:
    return {
        "digest": digest,
        "grant_purpose": purpose,
        "grant_state": grant_state,
        "grant_ref": grant_ref,
        "grant_version": grant_version,
        "tenant_ref": TENANT,
        "title": title,
        "summary": summary,
        "category": category,
        "creators": creators or [{"display_name": "R5A 合成学习者", "profile_slug": PROFILE_SLUG, "role": "作者"}],
        "contributor_subject_ids": contributors,
        "review_kind": "teacher_review",
        "institution_display_name": "R5A Fixture School",
        "preview_media_id": None,
        "preview_alt": "合成作品预览占位（非真实作品）",
        "public_profile_slug": profile_slug,
        "adult": adult,
        "minor": minor,
        "age_verified": age_verified,
        "team_consents_complete": team_consents_complete,
        "experience_href": None,
    }


DEFINITIONS = {
    ADULT_WORK_ID: _projection(
        work_id=ADULT_WORK_ID,
        title="合成作品：校园节能数据看板（R5A fixture）",
        summary="仅用于 005R5A 隔离测试的合成作品数据看板说明，不是真实学员成果、学校案例或商业产品。",
        category="software",
        digest=_digest(ADULT_WORK_ID),
        grant_ref="grant-r5a-adult-v1",
        adult=True,
        minor=False,
        age_verified=True,
        team_consents_complete=True,
        contributors=[LEARNER_SUB],
    ),
    "r5a-work-minor": _projection(
        work_id="r5a-work-minor",
        title="合成未成年人作品（不得公开）",
        summary="年龄负例：未成年人不进入候选或公开投影。",
        category="design",
        digest=_digest("r5a-work-minor"),
        grant_ref="grant-r5a-minor-v1",
        adult=False,
        minor=True,
        age_verified=False,
        team_consents_complete=True,
        contributors=[LEARNER_SUB],
    ),
    "r5a-work-team-incomplete": _projection(
        work_id="r5a-work-team-incomplete",
        title="合成团队作品（缺成员同意）",
        summary="团队负例：缺少完整团队许可。",
        category="software",
        digest=_digest("r5a-work-team-incomplete"),
        grant_ref="grant-r5a-team-v1",
        adult=True,
        minor=False,
        age_verified=True,
        team_consents_complete=False,
        contributors=[LEARNER_SUB],
    ),
    "r5a-work-age-unknown": _projection(
        work_id="r5a-work-age-unknown",
        title="合成作品（年龄未核验）",
        summary="年龄负例：未核验成年。",
        category="research",
        digest=_digest("r5a-work-age-unknown"),
        grant_ref="grant-r5a-age-v1",
        adult=True,
        minor=False,
        age_verified=False,
        team_consents_complete=True,
        contributors=[LEARNER_SUB],
    ),
    "r5a-work-other-contributor": _projection(
        work_id="r5a-work-other-contributor",
        title="合成作品（他人贡献者）",
        summary="贡献者负例：当前登录主体不是贡献者。",
        category="content",
        digest=_digest("r5a-work-other-contributor"),
        grant_ref="grant-r5a-other-v1",
        adult=True,
        minor=False,
        age_verified=True,
        team_consents_complete=True,
        contributors=["r5a-other-learner"],
        profile_slug=None,
        creators=[{"display_name": "其他合成作者", "profile_slug": "", "role": "作者"}],
    ),
}


class State:
    def __init__(self) -> None:
        self.adult_grant_state = "granted"
        self.source_unavailable = False
        self.adult_work = dict(DEFINITIONS[ADULT_WORK_ID])

    def projection(self, work_id: str, revision_id: str, purpose: str) -> dict | None:
        if work_id == ADULT_WORK_ID and revision_id == ADULT_REVISION_ID:
            item = dict(self.adult_work)
            item["grant_state"] = self.adult_grant_state
            item["grant_purpose"] = purpose
            item["work_id"] = work_id
            item["revision_id"] = revision_id
            item["owner_product"] = "ai-course"
            return item
        if revision_id != "rev-1":
            return None
        item = DEFINITIONS.get(work_id)
        if item is None:
            return None
        out = dict(item)
        out["grant_purpose"] = purpose
        out["work_id"] = work_id
        out["revision_id"] = revision_id
        out["owner_product"] = "ai-course"
        return out

    def eligible(self, subject_id: str, tenant_id: str, organization_id: str, issuer: str) -> list[dict]:
        if self.source_unavailable:
            raise RuntimeError("unavailable")
        if tenant_id != TENANT:
            return []
        items = []
        for work_id in DEFINITIONS:
            if work_id != ADULT_WORK_ID:
                continue
            if self.adult_grant_state != "granted":
                continue
            item = self.projection(work_id, ADULT_REVISION_ID, "public_showcase")
            if not item:
                continue
            if (
                item["grant_purpose"] == "public_showcase"
                and item["tenant_ref"] == tenant_id
                and subject_id in item["contributor_subject_ids"]
                and item["adult"]
                and item["age_verified"]
                and not item["minor"]
                and item["team_consents_complete"]
            ):
                items.append(item)
        return items


STATE = State()
SERVICE_TOKEN = os.environ.get("AI_PORTAL_SHOWCASE_SERVICE_TOKEN", "")


class Handler(BaseHTTPRequestHandler):
    server_version = "R5AShowcaseFixture/1.0"

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        return

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self, *, audience: str | None = None) -> bool:
        auth = self.headers.get("Authorization", "")
        if not SERVICE_TOKEN or auth != f"Bearer {SERVICE_TOKEN}":
            return False
        if audience is not None and self.headers.get("X-Portal-Audience", "") != audience:
            return False
        return True

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/health":
            self._json(200, {"status": "ok", "service": "r5a-showcase-source", "fixtureOnly": True})
            return
        if parsed.path == "/_r5a/state":
            if not self._authorized():
                self._json(401, {"detail": "unauthorized"})
                return
            self._json(
                200,
                {
                    "adultGrantState": STATE.adult_grant_state,
                    "sourceUnavailable": STATE.source_unavailable,
                    "humanReviewKind": "teacher_review",
                },
            )
            return
        if parsed.path == "/internal/innovation/v1/publishable-projection":
            if not self._authorized(audience="ai-course"):
                self._json(401, {"detail": "unauthorized"})
                return
            if STATE.source_unavailable:
                self._json(503, {"detail": "source unavailable"})
                return
            work_id = (query.get("work_id") or [""])[0]
            revision_id = (query.get("revision_id") or [""])[0]
            purpose = (query.get("purpose") or [""])[0]
            owner = (query.get("owner_product") or [""])[0]
            if owner != "ai-course":
                self._json(404, {"detail": "not found"})
                return
            if work_id == ADULT_WORK_ID and STATE.adult_grant_state != "granted":
                self._json(403, {"detail": "grant revoked"})
                return
            item = STATE.projection(work_id, revision_id, purpose)
            if not item:
                self._json(404, {"detail": "not found"})
                return
            self._json(200, item)
            return
        if parsed.path == "/internal/innovation/v1/eligible":
            if not self._authorized(audience="ai-course"):
                self._json(401, {"detail": "unauthorized"})
                return
            if STATE.source_unavailable:
                self._json(503, {"detail": "source unavailable"})
                return
            subject = (query.get("sub") or [""])[0]
            tenant = (query.get("tenant_id") or [""])[0]
            org = (query.get("organization_id") or [""])[0]
            issuer = (query.get("issuer") or [""])[0]
            try:
                items = STATE.eligible(subject, tenant, org, issuer)
            except RuntimeError:
                self._json(503, {"detail": "source unavailable"})
                return
            self._json(200, {"items": items, "next_cursor": None})
            return
        if parsed.path == "/internal/innovation/v1/public-profile":
            if not self._authorized(audience="career-platform"):
                self._json(401, {"detail": "unauthorized"})
                return
            if STATE.source_unavailable:
                self._json(503, {"detail": "source unavailable"})
                return
            slug = (query.get("slug") or [""])[0]
            if slug != PROFILE_SLUG or STATE.adult_grant_state != "granted":
                self._json(404, {"detail": "not found"})
                return
            adult = dict(STATE.adult_work)
            self._json(
                200,
                {
                    "slug": PROFILE_SLUG,
                    "display_name": "R5A 合成学习者",
                    "headline": "仅用于隔离 fixture 的合成作品主页，不代表真实学生或学校。",
                    "work_slugs": [ADULT_SLUG],
                    "works": [
                        {
                            "title": adult["title"],
                            "summary": adult["summary"],
                            "category": adult["category"],
                            "role": "作者",
                            "listing_slug": ADULT_SLUG,
                        }
                    ],
                },
            )
            return
        self._json(404, {"detail": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/_r5a/state":
            self._json(404, {"detail": "not found"})
            return
        if not self._authorized():
            self._json(401, {"detail": "unauthorized"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 4096:
                raise ValueError("body too large")
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError("object required")
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            self._json(400, {"detail": "invalid payload"})
            return
        if "sourceUnavailable" in payload:
            STATE.source_unavailable = bool(payload["sourceUnavailable"])
        if "adultGrantState" in payload:
            requested = str(payload["adultGrantState"] or "")
            if requested not in {"granted", "revoked"}:
                self._json(422, {"detail": "invalid grant state"})
                return
            # Revocation is permanent for this fixture process: old grants never restore.
            if requested == "revoked" or STATE.adult_grant_state != "revoked":
                STATE.adult_grant_state = requested
        self._json(
            200,
            {
                "adultGrantState": STATE.adult_grant_state,
                "sourceUnavailable": STATE.source_unavailable,
            },
        )


def main() -> int:
    app_env = os.environ.get("APP_ENV", "")
    fixture_opt_in = os.environ.get("AI_PORTAL_R5A_FIXTURE", "")
    bind_host = os.environ.get("AI_PORTAL_R5A_SHOWCASE_BIND", "127.0.0.1")
    port = int(os.environ.get("AI_PORTAL_R5A_SHOWCASE_PORT", "8201"))
    if app_env != "test" or fixture_opt_in != "1":
        print("refusing: showcase fixture source requires APP_ENV=test and AI_PORTAL_R5A_FIXTURE=1", file=sys.stderr)
        return 2
    if bind_host != "127.0.0.1":
        print("refusing: showcase fixture source binds loopback only", file=sys.stderr)
        return 2
    if not SERVICE_TOKEN:
        print("refusing: AI_PORTAL_SHOWCASE_SERVICE_TOKEN required", file=sys.stderr)
        return 2
    server = ThreadingHTTPServer((bind_host, port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
