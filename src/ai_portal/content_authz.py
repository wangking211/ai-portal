"""Faculty grants and course offers. Unavailable sources fail closed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol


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


@dataclass(frozen=True)
class CourseOffer:
    source_course_id: str
    source_revision: str
    published: bool
    available: bool
    launch_path: str | None = None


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


PUBLIC_CARD_FIELDS = (
    "entityId",
    "type",
    "slug",
    "href",
    "title",
    "summary",
    "hours",
    "audience",
    "category",
    "availability",
    "aiLabeled",
    "courseSelection",
)
PUBLIC_PAYLOAD_BLOCK = {
    "consentGrant",
    "verificationRef",
    "proofRef",
    "sourceRegistryId",
    "registryRef",
    "idNumber",
    "phone",
    "credentialNumber",
    "grant",
    "token",
    "actor",
    "tenantId",
    "organizationId",
}


def sanitize_public_payload(payload: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in payload.items():
        if key in PUBLIC_PAYLOAD_BLOCK:
            continue
        if key == "features" and isinstance(value, list):
            cleaned[key] = [
                {"text": item.get("text"), "claimState": item.get("claimState") if item.get("claimState") == "verified" else "planned"}
                if isinstance(item, dict)
                else item
                for item in value
            ]
            continue
        cleaned[key] = value
    return cleaned
