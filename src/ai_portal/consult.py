"""Deterministic FAQ visibility and consultation recommendation rules (006A).

Pure functions over synthetic/in-memory records so contracts can be verified without
contacting any real source. No prices, schedules, admissions, visas or employment
promises are generated; anything uncertain returns the consultation-only fallback.
"""

from __future__ import annotations

import copy
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from .source_http import LOOPBACK_HOSTS

FAQ_FIELDS = {"id", "siteId", "locale", "question", "approvedAnswer", "sourceRefs", "approvedAt", "expiry", "reviewStatus"}
SOURCE_REF_FIELDS = {"sourceId", "revision", "publicUrl"}
RULE_FIELDS = {"version", "siteId", "locale", "audience", "goal", "prerequisites", "publishedEntityRefs", "exclusions"}
REVIEW_STATUSES = {"approved", "draft", "retired"}
UNSAFE_GOAL_TOKENS = (
    "学费",
    "费用",
    "价格",
    "多少钱",
    "班期",
    "开课时间",
    "录取",
    "保录",
    "签证",
    "就业",
    "保过",
    "tuition",
    "price",
    "admission",
    "visa",
    "salary",
    "job guarantee",
)
FALLBACK_MESSAGE = "不确定，建议咨询"
UNSAFE_MESSAGE = "不确定，建议咨询；不承诺费用、班期、录取、签证或就业"
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]{2,}")


def _parse_time(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp required")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _utcnow(now: datetime | None) -> datetime:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _public_url_ok(url: Any, *, allowed_hosts: tuple[str, ...] = ()) -> bool:
    if not isinstance(url, str) or not url or len(url) > 500:
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not host or parsed.username is not None or parsed.password is not None:
        return False
    if parsed.scheme != "https" and not (parsed.scheme == "http" and host in LOOPBACK_HOSTS):
        return False
    if allowed_hosts and host not in {item.lower() for item in allowed_hosts}:
        return False
    return True


def validate_faq(record: dict[str, Any], *, allowed_hosts: tuple[str, ...] = ()) -> dict[str, Any]:
    if not isinstance(record, dict) or not FAQ_FIELDS <= set(record):
        raise ValueError("faq fields missing")
    if record["reviewStatus"] not in REVIEW_STATUSES:
        raise ValueError("faq review status invalid")
    for field in ("id", "siteId", "locale", "question", "approvedAnswer"):
        if not isinstance(record[field], str) or not record[field].strip():
            raise ValueError(f"faq {field} required")
    refs = record["sourceRefs"]
    if not isinstance(refs, list) or not refs:
        raise ValueError("faq sourceRefs required")
    for ref in refs:
        if not isinstance(ref, dict) or not SOURCE_REF_FIELDS <= set(ref):
            raise ValueError("faq sourceRef invalid")
        for field in ("sourceId", "revision"):
            if not isinstance(ref[field], str) or not ref[field].strip():
                raise ValueError("faq sourceRef id required")
        if not _public_url_ok(ref["publicUrl"], allowed_hosts=allowed_hosts):
            raise ValueError("faq sourceRef publicUrl invalid")
    approved = _parse_time(record["approvedAt"])
    expiry = _parse_time(record["expiry"])
    if expiry <= approved:
        raise ValueError("faq expiry must be after approval")
    return copy.deepcopy(record)


def visible_faqs(
    faqs: list[dict[str, Any]],
    *,
    site_id: str,
    locale: str,
    now: datetime | None = None,
    source_status: dict[tuple[str, str], dict[str, Any]] | None = None,
    allowed_hosts: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Return only approved, unexpired FAQs whose every cited source revision is published on this site."""
    stamp = _utcnow(now)
    status_map = source_status or {}
    visible: list[dict[str, Any]] = []
    for record in faqs or []:
        try:
            faq = validate_faq(record, allowed_hosts=allowed_hosts)
        except (ValueError, TypeError):
            continue
        if faq["reviewStatus"] != "approved" or faq["siteId"] != site_id or faq["locale"] != locale:
            continue
        if _parse_time(faq["approvedAt"]) > stamp or _parse_time(faq["expiry"]) <= stamp:
            continue
        valid = True
        for ref in faq["sourceRefs"]:
            status = status_map.get((ref["sourceId"], ref["revision"]))
            if not isinstance(status, dict):
                valid = False
                break
            if status.get("state") != "published" or status.get("revoked") is True:
                valid = False
                break
            site_ids = status.get("siteIds")
            if site_ids is not None and site_id not in site_ids:
                valid = False
                break
            expected_url = status.get("publicUrl")
            if expected_url is not None and expected_url != ref["publicUrl"]:
                valid = False
                break
        if valid:
            visible.append(faq)
    return sorted(visible, key=lambda item: (item["id"], item["approvedAt"]))


def validate_rule(rule: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(rule, dict) or not RULE_FIELDS <= set(rule):
        raise ValueError("rule fields missing")
    for field in ("version", "siteId", "locale", "goal"):
        if not isinstance(rule[field], str) or not rule[field].strip():
            raise ValueError(f"rule {field} required")
    audience = rule["audience"]
    audience_ok = (isinstance(audience, str) and bool(audience.strip())) or (
        isinstance(audience, list) and bool(audience) and all(isinstance(item, str) and item.strip() for item in audience)
    )
    if not audience_ok:
        raise ValueError("rule audience required")
    for field in ("prerequisites", "publishedEntityRefs", "exclusions"):
        if not isinstance(rule[field], list):
            raise ValueError(f"rule {field} must be a list")
    return copy.deepcopy(rule)


def _tokens(value: Any) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, (list, tuple, set)):
        result: set[str] = set()
        for item in value:
            result |= _tokens(item)
        return result
    return {token.lower() for token in _TOKEN_RE.findall(str(value).lower()) if token.strip()}


def _as_texts(value: Any) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, (list, tuple, set)):
        return {str(item).strip().lower() for item in value if str(item).strip()}
    return {str(value).strip().lower()} if str(value).strip() else set()


def _ref_matches(ref: Any, candidate: dict[str, Any]) -> bool:
    if isinstance(ref, str):
        return ref == candidate.get("entityId")
    if not isinstance(ref, dict):
        return False
    if ref.get("entityId") != candidate.get("entityId"):
        return False
    if "revision" in ref and ref["revision"] is not None:
        return int(ref["revision"]) == int(candidate.get("revision") or 0)
    return True


def _fallback(rule_version: str, *, message: str = FALLBACK_MESSAGE, out_of_scope: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ruleVersion": rule_version,
        "highlights": [],
        "refs": [],
        "consultOnly": True,
        "uncertain": True,
        "message": message,
    }
    if out_of_scope:
        result["outOfScope"] = True
    return result


def recommend(
    rule: dict[str, Any],
    request: dict[str, Any],
    candidates: list[dict[str, Any]] | None,
    *,
    now: datetime | None = None,
    limit: int = 3,
) -> dict[str, Any]:
    """Deterministic, explainable recommendation over published candidates only.

    ``request`` accepts only non-sensitive planning inputs: siteId, locale, goal,
    audience, prerequisite, availableHours and optional tenantId.
    """
    validated = validate_rule(rule)
    version = validated["version"]
    if not isinstance(request, dict):
        return _fallback(version)
    site_id = str(request.get("siteId") or "")
    locale = str(request.get("locale") or "")
    if site_id != validated["siteId"] or locale != validated["locale"]:
        return _fallback(version, out_of_scope=True)
    goal = str(request.get("goal") or "").strip()
    if not goal:
        return _fallback(version)
    lowered_goal = goal.lower()
    if any(token in lowered_goal for token in UNSAFE_GOAL_TOKENS):
        return _fallback(version, message=UNSAFE_MESSAGE)
    available_hours = request.get("availableHours")
    if available_hours is not None:
        try:
            available_hours = float(available_hours)
        except (TypeError, ValueError):
            return _fallback(version)
        if available_hours <= 0:
            return _fallback(version)
    if not isinstance(candidates, list) or not candidates:
        return _fallback(version)
    request_audience = _as_texts(request.get("audience"))
    rule_audience = _as_texts(validated["audience"])
    prerequisite = str(request.get("prerequisite") or "").strip().lower()
    rule_prerequisites = _as_texts(validated["prerequisites"])
    if rule_prerequisites and prerequisite not in rule_prerequisites:
        return _fallback(version)
    goal_tokens = _tokens(goal) | _tokens(validated["goal"])
    if not goal_tokens:
        return _fallback(version)
    exclusions = _as_texts(validated["exclusions"])
    tenant_id = str(request.get("tenantId") or "")
    matched: list[dict[str, Any]] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        if candidate.get("state") != "published":
            continue
        if candidate.get("siteId") != site_id or candidate.get("locale") != locale:
            continue
        if tenant_id and candidate.get("tenantId") and candidate.get("tenantId") != tenant_id:
            continue
        entity_id = str(candidate.get("entityId") or "")
        if not entity_id:
            continue
        if not any(_ref_matches(ref, candidate) for ref in validated["publishedEntityRefs"]):
            continue
        if entity_id in exclusions or _as_texts(candidate.get("tags")) & exclusions:
            continue
        candidate_audience = _as_texts(candidate.get("audience"))
        if request_audience and candidate_audience and not (request_audience & candidate_audience):
            continue
        if request_audience and rule_audience and not (request_audience & rule_audience):
            continue
        text = " ".join(
            [
                str(candidate.get("title") or ""),
                str(candidate.get("summary") or ""),
                " ".join(sorted(_as_texts(candidate.get("tags")))),
            ]
        ).lower()
        if not any(token in text for token in goal_tokens):
            continue
        hours = candidate.get("hours")
        if available_hours is not None and isinstance(hours, (int, float)) and float(hours) > available_hours:
            continue
        matched.append(candidate)
    matched.sort(key=lambda item: (float(item.get("hours") or 0), str(item.get("entityId"))))
    selected = matched[: max(0, int(limit))]
    if not selected:
        return _fallback(version)
    highlights = [
        {
            "entityId": str(item["entityId"]),
            "title": str(item.get("title") or ""),
            "reason": f"已发布且匹配规则 {version}",
        }
        for item in selected
    ]
    refs = [
        {
            "entityId": str(item["entityId"]),
            "revision": int(item.get("revision") or 0),
            "source": "published",
        }
        for item in selected
    ]
    return {
        "ruleVersion": version,
        "highlights": highlights,
        "refs": refs,
        "consultOnly": True,
        "uncertain": False,
        "message": "以下为已发布内容的确定性匹配，不作费用、班期、录取、签证或就业承诺；最终以咨询确认为准。",
    }
