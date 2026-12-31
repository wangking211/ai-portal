"""Faculty grants and course offers. Unavailable sources fail closed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from .source_http import request_id, response_within_limit, validate_source_base


class SourceUnavailable(RuntimeError):
    pass


class SourceDenied(RuntimeError):
    pass


@dataclass(frozen=True)
class FacultyGrant:
    provider_ref: str
    subject_ref: str
    purpose: str
    version: str
    tenant_id: str
    organization_id: str
    site_ids: tuple[str, ...]
    expires_at: str
    revoked: bool
    display_name: str
    claims: tuple[str, ...]
    avatar_allowed: bool
    kind: str
    ai_teacher_ref: str | None = None
    course_revision: str | None = None
    knowledge_revision: str | None = None
    approved_aliases: tuple[str, ...] = ()
    portrait_ref: str | None = None


@dataclass(frozen=True)
class CourseOffer:
    source_course_id: str
    source_revision: str
    published: bool
    available: bool
    launch_path: str | None = None
    tenant_id: str = ""
    organization_id: str = ""
    site_ids: tuple[str, ...] = ()
    valid_until: str | None = None


class FacultyGrantSource(Protocol):
    def resolve(self, consent_grant: str) -> FacultyGrant: ...


class CourseOfferSource(Protocol):
    def resolve_offer(self, source_course_id: str) -> CourseOffer: ...


class UnavailableFacultySource:
    def resolve(self, consent_grant: str) -> FacultyGrant:
        raise SourceUnavailable("faculty grant source unavailable")


class UnavailableOfferSource:
    def resolve_offer(self, source_course_id: str) -> CourseOffer:
        raise SourceUnavailable("course offer source unavailable")


class MemoryFacultySource:
    def __init__(self) -> None:
        self._grants: dict[str, FacultyGrant] = {}
        self.unavailable = False

    def put(self, grant_id: str, grant: FacultyGrant) -> None:
        self._grants[grant_id] = grant

    def resolve(self, consent_grant: str) -> FacultyGrant:
        if self.unavailable:
            raise SourceUnavailable("faculty grant source unavailable")
        grant = self._grants.get(consent_grant)
        if not grant:
            raise SourceDenied("faculty grant not found")
        return grant


class MemoryOfferSource:
    def __init__(self) -> None:
        self._offers: dict[str, CourseOffer] = {}
        self.unavailable = False

    def put(self, offer: CourseOffer) -> None:
        self._offers[offer.source_course_id] = offer

    def resolve_offer(self, source_course_id: str) -> CourseOffer:
        if self.unavailable:
            raise SourceUnavailable("course offer source unavailable")
        offer = self._offers.get(source_course_id)
        if not offer:
            raise SourceDenied("offer not found")
        return offer


def _source_url(base: str, path: str, *, allowed_hosts: tuple[str, ...] = ()) -> str:
    try:
        origin = validate_source_base(base, allowed_hosts=allowed_hosts)
    except ValueError as exc:
        raise SourceUnavailable("source base must be https") from exc
    return origin + path


def _source_get(
    base: str,
    path: str,
    *,
    token: str,
    audience: str,
    timeout: float,
    params: dict[str, str] | None = None,
    allowed_hosts: tuple[str, ...] = (),
) -> dict[str, Any]:
    if not token:
        raise SourceUnavailable("service identity missing")
    url = _source_url(base, path, allowed_hosts=allowed_hosts)
    try:
        response = httpx.get(
            url,
            params=params,
            headers={
                "Authorization": f"Bearer {token}",
                "X-Portal-Audience": audience,
                "X-Request-Id": request_id(),
                "Accept": "application/json",
            },
            timeout=timeout,
            follow_redirects=False,
        )
    except httpx.HTTPError as exc:
        raise SourceUnavailable("source timeout") from exc
    if 300 <= response.status_code < 400:
        raise SourceUnavailable("source redirect rejected")
    if response.status_code in {401, 403, 404, 410}:
        raise SourceDenied("source denied")
    if response.status_code == 409:
        raise SourceDenied("source stale")
    if response.status_code == 429 or response.status_code >= 500:
        raise SourceUnavailable("source unavailable")
    if response.status_code != 200:
        raise SourceUnavailable("source unavailable")
    if not response_within_limit(response):
        raise SourceUnavailable("source response too large")
    try:
        payload = response.json()
    except ValueError as exc:
        raise SourceUnavailable("source payload invalid") from exc
    if not isinstance(payload, dict):
        raise SourceUnavailable("source payload invalid")
    return payload


def _required_str(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value or len(value) > 200:
        raise SourceUnavailable(f"source field {key} invalid")
    return value


def _str_tuple(payload: dict[str, Any], key: str) -> tuple[str, ...]:
    value = payload.get(key) or []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise SourceUnavailable(f"source field {key} invalid")
    return tuple(value)


@dataclass
class HttpFacultySource:
    """AICourse/DeepTutor faculty grant lookup. Contract path is a proposal until the source ships it."""

    base: str
    service_token: str
    audience: str = "ai-course"
    timeout_seconds: float = 3.0
    path: str = "/internal/portal/v1/faculty-grants"
    allowed_hosts: tuple[str, ...] = ()

    def resolve(self, consent_grant: str) -> FacultyGrant:
        if not consent_grant:
            raise SourceDenied("faculty grant missing")
        payload = _source_get(
            self.base,
            f"{self.path}/{quote(consent_grant, safe='')}",
            token=self.service_token,
            audience=self.audience,
            timeout=self.timeout_seconds,
            allowed_hosts=self.allowed_hosts,
        )
        kind = _required_str(payload, "kind")
        if kind not in {"human", "ai"}:
            raise SourceUnavailable("source field kind invalid")
        return FacultyGrant(
            provider_ref=_required_str(payload, "providerRef"),
            subject_ref=_required_str(payload, "subjectRef"),
            purpose=_required_str(payload, "purpose"),
            version=_required_str(payload, "version"),
            tenant_id=_required_str(payload, "tenantId"),
            organization_id=_required_str(payload, "organizationId"),
            site_ids=_str_tuple(payload, "siteIds"),
            expires_at=_required_str(payload, "expiresAt"),
            revoked=payload.get("revoked") is not False,
            display_name=_required_str(payload, "displayName"),
            claims=_str_tuple(payload, "claims"),
            avatar_allowed=payload.get("avatarAllowed") is True,
            kind=kind,
            ai_teacher_ref=payload.get("aiTeacherRef") if isinstance(payload.get("aiTeacherRef"), str) else None,
            course_revision=payload.get("courseRevision") if isinstance(payload.get("courseRevision"), str) else None,
            knowledge_revision=payload.get("knowledgeRevision") if isinstance(payload.get("knowledgeRevision"), str) else None,
            approved_aliases=_str_tuple(payload, "approvedAliases"),
            portrait_ref=payload.get("portraitRef") if isinstance(payload.get("portraitRef"), str) else None,
        )


@dataclass
class HttpOfferSource:
    """AICourse offer lookup. Portal only reads availability; enrollment and entitlement stay in AICourse."""

    base: str
    service_token: str
    audience: str = "ai-course"
    timeout_seconds: float = 3.0
    path: str = "/internal/portal/v1/offers"
    allowed_hosts: tuple[str, ...] = ()

    def resolve_offer(self, source_course_id: str) -> CourseOffer:
        if not source_course_id:
            raise SourceDenied("offer missing")
        payload = _source_get(
            self.base,
            self.path,
            token=self.service_token,
            audience=self.audience,
            timeout=self.timeout_seconds,
            params={"sourceCourseId": source_course_id},
            allowed_hosts=self.allowed_hosts,
        )
        if payload.get("sourceCourseId") != source_course_id:
            raise SourceUnavailable("offer does not match request")
        return CourseOffer(
            source_course_id=source_course_id,
            source_revision=_required_str(payload, "sourceRevision"),
            published=payload.get("published") is True,
            available=payload.get("available") is True,
            launch_path=None,
            tenant_id=_required_str(payload, "tenantId"),
            organization_id=_required_str(payload, "organizationId"),
            site_ids=_str_tuple(payload, "siteIds"),
            valid_until=_required_str(payload, "validUntil"),
        )


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_expiry(value: str) -> datetime:
    text = str(value or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("expiresAt must be UTC")
    return parsed.astimezone(timezone.utc)


def assert_faculty_grant(
    grant: FacultyGrant,
    *,
    tenant_id: str,
    organization_id: str,
    site_id: str,
    kind: str,
    payload: dict[str, Any] | None = None,
) -> None:
    if grant.revoked or grant.purpose != "public_faculty":
        raise SourceDenied("faculty grant revoked")
    if grant.tenant_id != tenant_id or grant.organization_id != organization_id:
        raise SourceDenied("faculty grant scope mismatch")
    if site_id not in grant.site_ids:
        raise SourceDenied("faculty grant site mismatch")
    if parse_expiry(grant.expires_at) <= utc_now():
        raise SourceDenied("faculty grant expired")
    if kind == "ai":
        if grant.kind != "ai" or not grant.ai_teacher_ref or not grant.course_revision or not grant.knowledge_revision:
            raise SourceDenied("AI faculty evidence missing")
    elif grant.kind != "human":
        raise SourceDenied("faculty kind mismatch")
    if payload is not None:
        assert_profile_matches_grant(grant, payload, kind=kind)


def assert_profile_matches_grant(grant: FacultyGrant, payload: dict[str, Any], *, kind: str) -> None:
    """The frozen profile may only display what the source approved for this subject and grant version."""
    if not payload.get("providerRef") or not payload.get("subjectRef") or not payload.get("grantVersion"):
        raise SourceDenied("faculty source metadata missing")
    if (
        str(payload["providerRef"]) != grant.provider_ref
        or str(payload["subjectRef"]) != grant.subject_ref
        or str(payload["grantVersion"]) != str(grant.version)
    ):
        raise SourceDenied("faculty source metadata mismatch")
    if str(payload.get("publicDisplayName") or "") not in {grant.display_name, *grant.approved_aliases}:
        raise SourceDenied("display name not approved by source")
    if not set(payload.get("verifiedCredentialClaims") or []) <= set(grant.claims):
        raise SourceDenied("credential claims not approved by source")
    portrait = payload.get("portraitRef")
    if portrait and (not grant.avatar_allowed or portrait != grant.portrait_ref):
        raise SourceDenied("portrait not licensed by source")
    if kind == "ai" and (
        payload.get("aiTeacherRef") != grant.ai_teacher_ref
        or payload.get("courseRevision") != grant.course_revision
        or payload.get("knowledgeRevision") != grant.knowledge_revision
    ):
        raise SourceDenied("AI tutor versions do not match source")


def _texts(value: Any) -> list[str]:
    return [str(item) for item in value if isinstance(item, (str, int, float))] if isinstance(value, list) else []


def _objects(value: Any, fields: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [_pick(item, fields) for item in value if isinstance(item, dict)]


def _pick(source: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    picked: dict[str, Any] = {}
    for key, rule in fields.items():
        if key not in source or source[key] is None:
            continue
        value = source[key]
        if rule is str:
            if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                picked[key] = value
        elif rule is bool:
            picked[key] = bool(value)
        elif rule is list:
            picked[key] = _texts(value)
        elif callable(rule):
            picked[key] = rule(value)
    return picked


def _feature(value: Any) -> list[dict[str, Any]]:
    items = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict):
            items.append({"text": str(item.get("text") or ""), "claimState": "verified" if item.get("claimState") == "verified" else "planned"})
        elif isinstance(item, str):
            items.append({"text": item, "claimState": "planned"})
    return items


_MODULE = {"id": str, "title": str, "hours": str, "summary": str, "objectives": list, "practice": str}
_SERVICE_PATH = {"stage": str, "title": str, "summary": str}
_SERVICE_MODULE = {"title": str, "summary": str}
_SERVICE_COMPONENT = {"product": str, "componentType": str, "title": str, "summary": str}
_INSIGHT_SECTION = {"heading": str, "paragraphs": list}
_STAGE = {"id": str, "title": str, "goal": str, "courseRefs": list, "required": bool}
_RUBRIC = {"criterion": str, "description": str}
_FAQ = {"q": str, "a": str}
_SOURCE_REF = {"sourceId": str, "revision": str, "publicUrl": str}


def _seo_object(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, str] = {}
    for key in ("title", "description"):
        if isinstance(value.get(key), str):
            result[key] = value[key]
    return result


def _page_blocks(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    from .content_schema import validate_blocks

    try:
        return validate_blocks(value, schema_version="portal.cms/v2", allowed_external_hosts=set())
    except ValueError:
        return []


def _showcase_public(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    out: dict[str, Any] = {}
    for key in (
        "slug", "title", "summary", "category", "creators", "preview", "review_kind",
        "institution_display_name", "published_at", "commercial_availability", "profile_slug",
    ):
        if key in value:
            out[key] = value[key]
    out["commercial_availability"] = "not_for_sale"
    return out


def _article_blocks(value: Any) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for block in value if isinstance(value, list) else []:
        if not isinstance(block, dict) or not isinstance(block.get("id"), str) or not isinstance(block.get("kind"), str):
            continue
        kind = block["kind"]
        data = block.get("data") if isinstance(block.get("data"), dict) else {}
        if kind == "hero":
            blocks.append({"id": block["id"], "kind": kind, "data": {"headline": str(data.get("headline") or ""), "summary": str(data.get("summary") or "")}})
        elif kind == "rich_text":
            blocks.append({"id": block["id"], "kind": kind, "data": {"paragraphs": [str(item) for item in data.get("paragraphs") or [] if isinstance(item, (str, int, float))]}})
        elif kind == "content_ref":
            blocks.append({"id": block["id"], "kind": kind, "data": {"entityId": str(data.get("entityId") or ""), "expectedKind": str(data.get("expectedKind") or ""), "locale": str(data.get("locale") or "")}})
        elif kind == "cta":
            blocks.append({"id": block["id"], "kind": kind, "data": {"label": str(data.get("label") or ""), "href": str(data.get("href") or "")}})
        elif kind == "live_query":
            allowed_kind = data.get("allowedKind")
            limit = data.get("limit")
            if allowed_kind in {"course", "product", "program"} and type(limit) is int and 1 <= limit <= 12:
                blocks.append({"id": block["id"], "kind": kind, "data": {"allowedKind": allowed_kind, "limit": limit}})
    return blocks


def _rule_refs(value: Any) -> list[Any]:
    items: list[Any] = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, str) and item:
            items.append(item)
        elif isinstance(item, dict) and isinstance(item.get("entityId"), str):
            entry: dict[str, Any] = {"entityId": item["entityId"]}
            if isinstance(item.get("revision"), (int, float)) and not isinstance(item.get("revision"), bool):
                entry["revision"] = int(item["revision"])
            items.append(entry)
    return items


PUBLIC_FIELDS: dict[str, dict[str, Any]] = {
    "course": {
        "id": str, "slug": str, "title": str, "hours": str, "priority": str, "description": str, "audience": str,
        "prerequisites": str, "teachingMode": str, "outcome": str, "acceptance": str, "evaluation": str,
        "aiTutorRole": str, "direction": str, "level": str, "stage": str, "objectives": list,
        "relatedProgramRefs": list, "projectRefs": list,
        "modules": lambda value: _objects(value, _MODULE),
    },
    "program": {
        "id": str, "slug": str, "title": str, "audience": str, "hours": str, "courseRefs": list, "courseSelection": str,
        "prerequisites": str, "outcome": str, "projectRefs": list, "facultyRoleRefs": list,
        "stages": lambda value: _objects(value, _STAGE),
    },
    "product": {
        "id": str, "slug": str, "name": str, "tagline": str, "summary": str, "audience": str, "problem": str,
        "scenario": str, "deliverables": str, "workflow": list, "relatedSiteIds": list, "asset": str,
        "features": _feature,
        "faq": lambda value: _objects(value, _FAQ),
        "cta": lambda value: {"kind": "consult", "label": str(value.get("label") or "")} if isinstance(value, dict) else {"kind": "consult", "label": ""},
    },
    "faculty_role": {
        "id": str, "slug": str, "title": str, "kind": str, "expertise": str, "verificationRequired": str, "aiLabeled": bool,
    },
    "faculty_profile": {
        "slug": str, "publicDisplayName": str, "kind": str, "aiLabeled": bool, "approvedBio": str, "fields": list,
        "verifiedCredentialClaims": list, "courseRefs": list,
    },
    "project_template": {
        "id": str, "slug": str, "title": str, "brief": str, "audience": str, "courseRefs": list, "programRefs": list,
        "taskSteps": list, "deliverables": str, "evidenceRequirements": str,
        "rubric": lambda value: _objects(value, _RUBRIC),
    },
    "faq": {
        "id": str, "slug": str, "question": str, "approvedAnswer": str,
        "sourceRefs": lambda value: _objects(value, _SOURCE_REF),
        "approvedAt": str, "expiry": str, "reviewStatus": str,
    },
    "consult_rule": {
        "id": str, "slug": str, "title": str, "version": str,
        "audience": lambda value: [str(item) for item in value] if isinstance(value, list) else ([str(value)] if isinstance(value, str) else []),
        "goal": str, "prerequisites": list, "publishedEntityRefs": _rule_refs, "exclusions": list,
    },
    "service_offer": {
        "id": str, "slug": str, "title": str, "summary": str, "audience": str,
        "durationText": str, "format": str, "outcomes": list, "deliverables": list,
        "prerequisites": str, "consultHref": str, "purchaseMode": str,
        "learningPath": lambda value: _objects(value, _SERVICE_PATH),
        "modules": lambda value: _objects(value, _SERVICE_MODULE),
        "serviceComponents": lambda value: _objects(value, _SERVICE_COMPONENT),
    },
    # permissionsStatus is an authorization gate, never part of the public payload:
    # only approved cases can be published and projected (see ContentStore.public_from_release).
    "case_study": {
        "id": str, "slug": str, "title": str, "summary": str, "clientName": str, "industry": str,
        "challenge": str, "solution": str, "productRefs": list, "outcomes": list, "quote": str,
        "publishedAt": str, "seoTitle": str, "seoDescription": str,
    },
    "insight": {
        "id": str, "slug": str, "title": str, "category": str, "excerpt": str, "author": str,
        "body": lambda value: _objects(value, _INSIGHT_SECTION), "tags": list,
        "publishedAt": str, "updatedAt": str, "seoTitle": str, "seoDescription": str,
    },
}


def public_payload(entity_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Per-type nested allowlist. Anything not listed (grants, source refs, scope, proofs) never leaves the server."""
    fields = PUBLIC_FIELDS.get(entity_type)
    if not fields or not isinstance(payload, dict):
        return {}
    return _pick(payload, fields)
