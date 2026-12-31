"""Source lookup for showcase projections. Portal never stores original works."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .sanitize import sanitize_text
from .source_http import request_id, response_within_limit, validate_source_base

DIGEST_PREFIX = "sha256:"
OWNER_PRODUCTS = {"ai-course"}
PURPOSES = {"public_showcase", "org_showcase", "private_portfolio", "commercial", "recruitment_share"}
ELIGIBLE_PAGE_SIZE = 50
ELIGIBLE_MAX_PAGES = 4


class SourceUnavailable(RuntimeError):
    pass


class SourceDenied(RuntimeError):
    pass


@dataclass(frozen=True)
class PublishableProjection:
    owner_product: str
    work_id: str
    revision_id: str
    digest: str
    grant_ref: str
    grant_purpose: str
    grant_state: str
    grant_version: int
    tenant_ref: str
    title: str
    summary: str
    category: str
    creators: list[dict[str, str]]
    contributor_subject_ids: tuple[str, ...]
    review_kind: str
    institution_display_name: str
    preview_media_id: str | None
    preview_alt: str
    public_profile_slug: str | None
    adult: bool
    minor: bool
    age_verified: bool
    team_consents_complete: bool
    experience_href: str | None = None


@dataclass(frozen=True)
class PublicProfileProjection:
    slug: str
    display_name: str
    headline: str
    work_slugs: tuple[str, ...] = ()
    works: tuple[dict[str, str], ...] = ()


class ShowcaseSource(Protocol):
    def resolve_publishable(
        self,
        *,
        owner_product: str,
        work_id: str,
        revision_id: str,
        purpose: str,
    ) -> PublishableProjection: ...

    def get_public_profile(self, slug: str) -> PublicProfileProjection: ...


def digest_ok(value: str) -> bool:
    if not value.startswith(DIGEST_PREFIX):
        return False
    hexdigest = value[len(DIGEST_PREFIX) :]
    return len(hexdigest) == 64 and all(ch in "0123456789abcdef" for ch in hexdigest)


def _required_ref(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if type(value) is not str or not value or len(value) > 256 or value != value.strip() or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise SourceDenied("invalid source reference")
    return value


def _strict_flag(payload: dict[str, Any], key: str) -> bool:
    value = payload.get(key)
    if type(value) is not bool:
        raise SourceDenied("invalid authorization flag")
    return value


def _grant_version(payload: dict[str, Any]) -> int:
    value = payload.get("grant_version")
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise SourceDenied("invalid grant version")
    return value


def projection_from_payload(payload: dict[str, Any], *, owner_product: str, work_id: str, revision_id: str) -> PublishableProjection:
    if not isinstance(payload, dict):
        raise SourceDenied("invalid source payload")
    # Never synthesize trusted identity from request arguments: require an exact
    # response echo from the source (no alias, coercion or silent fallback).
    for key, expected in (("owner_product", owner_product), ("work_id", work_id), ("revision_id", revision_id)):
        if _required_ref(payload, key) != expected:
            raise SourceDenied("source identity mismatch")
    if owner_product not in OWNER_PRODUCTS:
        raise SourceDenied("unknown owner product")
    digest = _required_ref(payload, "digest")
    if not digest_ok(digest):
        raise SourceDenied("invalid digest")
    purpose = _required_ref(payload, "grant_purpose")
    if purpose not in PURPOSES:
        raise SourceDenied("unknown purpose")
    creators_raw = payload.get("creators") or []
    if not isinstance(creators_raw, list):
        raise SourceDenied("invalid creators")
    creators: list[dict[str, str]] = []
    for item in creators_raw:
        if not isinstance(item, dict):
            raise SourceDenied("invalid creators")
        creators.append(
            {
                "display_name": sanitize_text(str(item.get("display_name") or ""), max_length=80),
                "profile_slug": sanitize_text(str(item.get("profile_slug") or ""), max_length=64),
                "role": sanitize_text(str(item.get("role") or ""), max_length=40),
            }
        )
    subjects = payload.get("contributor_subject_ids") or []
    if not isinstance(subjects, list) or not all(isinstance(item, str) and item for item in subjects):
        raise SourceDenied("invalid contributors")
    return PublishableProjection(
        owner_product=owner_product,
        work_id=work_id,
        revision_id=revision_id,
        digest=digest,
        grant_ref=_required_ref(payload, "grant_ref"),
        grant_purpose=purpose,
        grant_state=_required_ref(payload, "grant_state"),
        grant_version=_grant_version(payload),
        tenant_ref=_required_ref(payload, "tenant_ref"),
        title=sanitize_text(str(payload.get("title") or ""), max_length=120),
        summary=sanitize_text(str(payload.get("summary") or ""), max_length=400),
        category=sanitize_text(str(payload.get("category") or "content"), max_length=40),
        creators=creators,
        contributor_subject_ids=tuple(subjects),
        review_kind=_required_ref(payload, "review_kind"),
        institution_display_name=sanitize_text(str(payload.get("institution_display_name") or ""), max_length=80),
        preview_media_id=(str(payload["preview_media_id"]) if payload.get("preview_media_id") else None),
        preview_alt=sanitize_text(str(payload.get("preview_alt") or "作品预览"), max_length=120),
        public_profile_slug=(str(payload["public_profile_slug"]) if payload.get("public_profile_slug") else None),
        adult=_strict_flag(payload, "adult"),
        minor=_strict_flag(payload, "minor"),
        age_verified=_strict_flag(payload, "age_verified"),
        team_consents_complete=_strict_flag(payload, "team_consents_complete"),
        experience_href=(str(payload["experience_href"]) if payload.get("experience_href") else None),
    )


def assert_showcase_grant(projection: PublishableProjection, *, purpose: str, digest: str, grant_ref: str, grant_version: int) -> None:
    if projection.owner_product not in OWNER_PRODUCTS or not projection.work_id or not projection.revision_id:
        raise SourceDenied("invalid source identity")
    if projection.grant_purpose != purpose or purpose == "commercial":
        raise SourceDenied("purpose mismatch")
    if projection.grant_state != "granted":
        raise SourceDenied("grant inactive")
    if projection.digest != digest or projection.grant_ref != grant_ref:
        raise SourceDenied("source mismatch")
    # The listing was reviewed against a pinned authorization version. A newer
    # grant is not authority to revive or silently widen that old listing.
    if type(projection.grant_version) is not int or type(grant_version) is not int or grant_version < 1 or projection.grant_version != grant_version:
        raise SourceDenied("grant version mismatch")
    if not projection.tenant_ref or not all(type(flag) is bool for flag in (
        projection.minor, projection.age_verified, projection.adult, projection.team_consents_complete
    )):
        raise SourceDenied("invalid authorization scope")
    if projection.minor or not projection.age_verified or not projection.adult:
        raise SourceDenied("age gate")
    if not projection.team_consents_complete:
        raise SourceDenied("team consent incomplete")
    if projection.review_kind != "teacher_review":
        raise SourceDenied("review kind")
    if not projection.title or not projection.grant_ref:
        raise SourceDenied("incomplete projection")


class UnavailableShowcaseSource:
    def resolve_publishable(self, **_: Any) -> PublishableProjection:
        raise SourceUnavailable("showcase source unavailable")

    def get_public_profile(self, slug: str) -> PublicProfileProjection:
        raise SourceUnavailable("career public profile unavailable")


class MemoryShowcaseSource:
    """Test-only in-memory source. Never used as a production catalog."""

    def __init__(self) -> None:
        self.works: dict[tuple[str, str, str], PublishableProjection] = {}
        self.profiles: dict[str, PublicProfileProjection] = {}
        self.unavailable = False

    def put(self, projection: PublishableProjection) -> None:
        self.works[(projection.owner_product, projection.work_id, projection.revision_id)] = projection

    def put_profile(self, profile: PublicProfileProjection) -> None:
        self.profiles[profile.slug] = profile

    def resolve_publishable(
        self,
        *,
        owner_product: str,
        work_id: str,
        revision_id: str,
        purpose: str,
    ) -> PublishableProjection:
        if self.unavailable:
            raise SourceUnavailable("showcase source unavailable")
        projection = self.works.get((owner_product, work_id, revision_id))
        if projection is None:
            raise SourceDenied("work not found")
        if projection.grant_purpose != purpose:
            raise SourceDenied("purpose mismatch")
        return projection

    def get_public_profile(self, slug: str) -> PublicProfileProjection:
        if self.unavailable:
            raise SourceUnavailable("career public profile unavailable")
        profile = self.profiles.get(slug)
        if profile is None:
            raise SourceDenied("profile not public")
        return profile

    def list_eligible(self, *, subject_id: str, tenant_id: str, organization_id: str, issuer: str = "") -> list[PublishableProjection]:
        if self.unavailable:
            raise SourceUnavailable("showcase source unavailable")
        items = []
        for projection in self.works.values():
            if projection.grant_purpose != "public_showcase" or projection.tenant_ref != tenant_id:
                continue
            if subject_id not in projection.contributor_subject_ids:
                continue
            try:
                assert_showcase_grant(projection, purpose="public_showcase", digest=projection.digest,
                                      grant_ref=projection.grant_ref, grant_version=projection.grant_version)
            except SourceDenied:
                continue
            items.append(projection)
        return items


@dataclass
class HttpShowcaseSource:
    course_base: str
    career_base: str
    service_token: str
    timeout_seconds: float = 3.0
    allowed_link_hosts: tuple[str, ...] = field(default_factory=tuple)
    allowed_hosts: tuple[str, ...] = field(default_factory=tuple)

    def resolve_publishable(
        self,
        *,
        owner_product: str,
        work_id: str,
        revision_id: str,
        purpose: str,
    ) -> PublishableProjection:
        if owner_product not in OWNER_PRODUCTS or not self.course_base:
            raise SourceUnavailable("course source unavailable")
        payload = self._get(
            self.course_base,
            "/internal/innovation/v1/publishable-projection",
            {
                "owner_product": owner_product,
                "work_id": work_id,
                "revision_id": revision_id,
                "purpose": purpose,
            },
            audience="ai-course",
        )
        projection = projection_from_payload(payload, owner_product=owner_product, work_id=work_id, revision_id=revision_id)
        if projection.grant_purpose != purpose:
            raise SourceDenied("purpose mismatch")
        return projection

    def list_eligible(self, *, subject_id: str, tenant_id: str, organization_id: str, issuer: str = "") -> list[PublishableProjection]:
        """Source decides eligibility from issuer+sub and scope; Portal re-applies the same gates locally."""
        if not self.course_base:
            raise SourceUnavailable("course source unavailable")
        items: list[PublishableProjection] = []
        cursor = ""
        seen_cursors: set[str] = set()
        for _page in range(ELIGIBLE_MAX_PAGES):
            params = {"issuer": issuer, "sub": subject_id, "tenant_id": tenant_id, "organization_id": organization_id, "limit": str(ELIGIBLE_PAGE_SIZE)}
            if cursor:
                params["cursor"] = cursor
            payload = self._get(self.course_base, "/internal/innovation/v1/eligible", params, audience="ai-course")
            raw = payload.get("items")
            if not isinstance(raw, list) or len(raw) > ELIGIBLE_PAGE_SIZE:
                raise SourceUnavailable("eligible payload invalid")
            for entry in raw:
                if not isinstance(entry, dict) or entry.get("owner_product") not in OWNER_PRODUCTS:
                    raise SourceUnavailable("eligible payload invalid")
                work_id = entry.get("work_id")
                revision_id = entry.get("revision_id")
                if type(work_id) is not str or not work_id or type(revision_id) is not str or not revision_id:
                    raise SourceUnavailable("eligible payload invalid")
                try:
                    projection = projection_from_payload(
                        entry,
                        owner_product=str(entry["owner_product"]),
                        work_id=work_id,
                        revision_id=revision_id,
                    )
                except SourceDenied as exc:
                    raise SourceUnavailable("eligible payload invalid") from exc
                if projection.tenant_ref != tenant_id or subject_id not in projection.contributor_subject_ids:
                    continue
                try:
                    assert_showcase_grant(projection, purpose="public_showcase", digest=projection.digest,
                                          grant_ref=projection.grant_ref, grant_version=projection.grant_version)
                except SourceDenied:
                    continue
                items.append(projection)
            next_cursor = payload.get("next_cursor")
            if next_cursor is None or next_cursor == "":
                break
            if not isinstance(next_cursor, str):
                raise SourceUnavailable("eligible cursor invalid")
            if next_cursor in seen_cursors:
                raise SourceUnavailable("eligible cursor loop")
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        return items

    def get_public_profile(self, slug: str) -> PublicProfileProjection:
        if not self.career_base:
            raise SourceUnavailable("career public profile unavailable")
        payload = self._get(
            self.career_base,
            "/internal/innovation/v1/public-profile",
            {"slug": slug},
            audience="career-platform",
        )
        if _required_ref(payload, "slug") != slug:
            raise SourceDenied("profile identity mismatch")
        work_slugs = payload.get("work_slugs") or []
        if not isinstance(work_slugs, list):
            raise SourceDenied("invalid profile")
        raw_works = payload.get("works") or []
        if not isinstance(raw_works, list):
            raise SourceDenied("invalid profile")
        works = []
        for item in raw_works:
            if not isinstance(item, dict):
                continue
            works.append({
                "title": sanitize_text(str(item.get("title") or ""), max_length=120),
                "summary": sanitize_text(str(item.get("summary") or ""), max_length=400),
                "category": sanitize_text(str(item.get("category") or ""), max_length=40),
                "role": sanitize_text(str(item.get("role") or ""), max_length=40),
                "listing_slug": sanitize_text(str(item.get("listing_slug") or item.get("slug") or ""), max_length=64),
            })
        return PublicProfileProjection(
            slug=slug,
            display_name=sanitize_text(str(payload.get("display_name") or ""), max_length=80),
            headline=sanitize_text(str(payload.get("headline") or ""), max_length=160),
            work_slugs=tuple(str(item) for item in work_slugs if isinstance(item, str)),
            works=tuple(works),
        )

    def _get(self, base: str, path: str, params: dict[str, str], *, audience: str) -> dict[str, Any]:
        if not self.service_token:
            raise SourceUnavailable("service identity missing")
        try:
            origin = validate_source_base(base, allowed_hosts=self.allowed_hosts)
        except ValueError as exc:
            raise SourceUnavailable("source base invalid") from exc
        url = origin + "/" + path.lstrip("/")
        try:
            response = httpx.get(
                url,
                params=params,
                headers={
                    "Authorization": f"Bearer {self.service_token}",
                    "X-Portal-Audience": audience,
                    "X-Request-Id": request_id(),
                    "Accept": "application/json",
                },
                timeout=self.timeout_seconds,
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
        if response.status_code >= 500 or response.status_code == 429:
            raise SourceUnavailable("source unavailable")
        if response.status_code != 200:
            raise SourceDenied("source rejected")
        if not response_within_limit(response):
            raise SourceUnavailable("source response too large")
        try:
            payload = response.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise SourceUnavailable("source payload invalid") from exc
        if not isinstance(payload, dict):
            raise SourceDenied("source payload invalid")
        return payload


def body_digest(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
