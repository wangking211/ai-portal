from __future__ import annotations

from datetime import datetime, timezone

import pytest

from ai_portal.consult import (
    FALLBACK_MESSAGE,
    UNSAFE_MESSAGE,
    recommend,
    validate_faq,
    validate_rule,
    visible_faqs,
)
from ai_portal.mindos_boundary import (
    allowed_draft_actions,
    cancel_task,
    human_approval,
    publish_or_send,
    synthetic_task,
)

NOW = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
FAQ = {
    "id": "faq-1",
    "siteId": "education",
    "locale": "zh-CN",
    "question": "课程如何咨询？",
    "approvedAnswer": "请通过咨询表单提交，具体开班与费用以授权源为准。",
    "sourceRefs": [{"sourceId": "AICourse", "revision": "rev-1", "publicUrl": "https://source.example.invalid/courses/gen-101"}],
    "approvedAt": "2026-12-01T00:00:00Z",
    "expiry": "2027-03-01T00:00:00Z",
    "reviewStatus": "approved",
}
SOURCE_OK = {("AICourse", "rev-1"): {"state": "published", "siteIds": ["education"], "publicUrl": FAQ["sourceRefs"][0]["publicUrl"]}}
RULE = {
    "version": "rule-2026-12-r1",
    "siteId": "education",
    "locale": "zh-CN",
    "audience": ["career-switcher"],
    "goal": "ai data",
    "prerequisites": ["basic"],
    "publishedEntityRefs": [{"entityId": "course-a", "revision": 2}, "course-b", "course-d", {"entityId": "course-a-old", "revision": 2}],
    "exclusions": ["course-b", "excluded-tag"],
}
CANDIDATES = [
    {
        "entityId": "course-a", "type": "course", "siteId": "education", "locale": "zh-CN", "tenantId": "tenant-a",
        "state": "published", "revision": 2, "title": "AI 数据分析", "summary": "面向转岗者的数据分析基础",
        "hours": 4, "audience": ["career-switcher"], "tags": ["ai", "data"],
    },
    {
        "entityId": "course-a-old", "type": "course", "siteId": "education", "locale": "zh-CN", "tenantId": "tenant-a",
        "state": "published", "revision": 1, "title": "AI 数据旧版", "summary": "旧版本不应选中",
        "hours": 2, "audience": ["career-switcher"], "tags": ["ai", "data"],
    },
    {
        "entityId": "course-b", "type": "course", "siteId": "education", "locale": "zh-CN", "tenantId": "tenant-a",
        "state": "published", "revision": 3, "title": "AI 数据排除项", "summary": "excluded",
        "hours": 1, "audience": ["career-switcher"], "tags": ["ai", "data"],
    },
    {
        "entityId": "course-c", "type": "course", "siteId": "education", "locale": "zh-CN", "tenantId": "tenant-a",
        "state": "published", "revision": 1, "title": "AI 数据规则外", "summary": "不在 publishedEntityRefs",
        "hours": 1, "audience": ["career-switcher"], "tags": ["ai", "data"],
    },
    {
        "entityId": "course-d", "type": "course", "siteId": "education", "locale": "zh-CN", "tenantId": "tenant-a",
        "state": "draft", "revision": 1, "title": "AI 数据草稿", "summary": "草稿不可推荐",
        "hours": 1, "audience": ["career-switcher"], "tags": ["ai", "data"],
    },
    {
        "entityId": "course-a", "type": "course", "siteId": "global-education", "locale": "zh-CN", "tenantId": "tenant-a",
        "state": "published", "revision": 2, "title": "AI 数据跨站", "summary": "跨站不可推荐",
        "hours": 1, "audience": ["career-switcher"], "tags": ["ai", "data"],
    },
    {
        "entityId": "course-a", "type": "course", "siteId": "education", "locale": "en-US", "tenantId": "tenant-a",
        "state": "published", "revision": 2, "title": "AI data locale",
        "summary": "locale mismatch", "hours": 1, "audience": ["career-switcher"], "tags": ["ai", "data"],
    },
    {
        "entityId": "course-a", "type": "course", "siteId": "education", "locale": "zh-CN", "tenantId": "tenant-b",
        "state": "published", "revision": 2, "title": "AI 数据跨租户", "summary": "跨租户不可推荐",
        "hours": 1, "audience": ["career-switcher"], "tags": ["ai", "data"],
    },
]
REQUEST = {
    "siteId": "education",
    "locale": "zh-CN",
    "goal": "AI data",
    "audience": "career-switcher",
    "prerequisite": "basic",
    "availableHours": 6,
    "tenantId": "tenant-a",
}


def test_006a_faq_validation_visibility_expiry_revocation_and_isolation():
    assert validate_faq(FAQ)["id"] == "faq-1"
    for bad in (
        {**FAQ, "sourceRefs": []},
        {**FAQ, "sourceRefs": [{**FAQ["sourceRefs"][0], "publicUrl": "javascript:alert(1)"}]},
        {**FAQ, "sourceRefs": [{**FAQ["sourceRefs"][0], "publicUrl": "http://source.example.invalid/x"}]},
        {**FAQ, "expiry": "2026-11-01T00:00:00Z"},
        {k: v for k, v in FAQ.items() if k != "expiry"},
    ):
        with pytest.raises((ValueError, TypeError)):
            validate_faq(bad)
    with pytest.raises(ValueError, match="publicUrl"):
        validate_faq(FAQ, allowed_hosts=("other.example.invalid",))

    draft = {**FAQ, "id": "faq-draft", "reviewStatus": "draft"}
    retired = {**FAQ, "id": "faq-retired", "reviewStatus": "retired"}
    other_site = {**FAQ, "id": "faq-site", "siteId": "global-education"}
    other_locale = {**FAQ, "id": "faq-locale", "locale": "en-US"}
    expired = {**FAQ, "id": "faq-expired", "approvedAt": "2025-01-01T00:00:00Z", "expiry": "2026-12-29T11:59:59Z"}
    future = {**FAQ, "id": "faq-future", "approvedAt": "2026-12-30T00:00:00Z", "expiry": "2027-03-01T00:00:00Z"}
    bad_url = {**FAQ, "id": "faq-bad", "sourceRefs": [{**FAQ["sourceRefs"][0], "publicUrl": "javascript:alert(1)"}]}
    payload = [FAQ, draft, retired, other_site, other_locale, expired, future, bad_url]
    visible = visible_faqs(payload, site_id="education", locale="zh-CN", now=NOW, source_status=SOURCE_OK)
    assert [item["id"] for item in visible] == ["faq-1"]
    # Source revocation, unpublish, missing citation or site-scope mismatch hide the FAQ immediately.
    for status in (
        {("AICourse", "rev-1"): {"state": "revoked", "siteIds": ["education"], "publicUrl": FAQ["sourceRefs"][0]["publicUrl"]}},
        {("AICourse", "rev-1"): {"state": "unpublished", "siteIds": ["education"], "publicUrl": FAQ["sourceRefs"][0]["publicUrl"]}},
        {("AICourse", "rev-1"): {"state": "published", "revoked": True, "siteIds": ["education"]}},
        {("AICourse", "rev-1"): {"state": "published", "siteIds": ["global-education"]}},
        {("AICourse", "rev-1"): {"state": "published", "publicUrl": "https://other.example.invalid/x"}},
        {},
    ):
        assert visible_faqs([FAQ], site_id="education", locale="zh-CN", now=NOW, source_status=status) == []
    # Expiry boundary: exactly at expiry is hidden, one second before is visible.
    assert visible_faqs([FAQ], site_id="education", locale="zh-CN", now=datetime(2027, 3, 1, 0, 0, 0, tzinfo=timezone.utc), source_status=SOURCE_OK) == []
    assert len(visible_faqs([FAQ], site_id="education", locale="zh-CN", now=datetime(2027, 2, 28, 23, 59, 59, tzinfo=timezone.utc), source_status=SOURCE_OK)) == 1


def test_006a_recommendation_published_only_explainable_consult_only_and_isolation():
    assert validate_rule(RULE)["version"] == RULE["version"]
    for bad in (
        {k: v for k, v in RULE.items() if k != "version"},
        {**RULE, "prerequisites": "basic"},
        {**RULE, "publishedEntityRefs": None},
    ):
        with pytest.raises(ValueError):
            validate_rule(bad)
    result = recommend(RULE, REQUEST, CANDIDATES, now=NOW)
    assert result["ruleVersion"] == RULE["version"]
    assert result["consultOnly"] is True and result["uncertain"] is False
    assert [item["entityId"] for item in result["highlights"]] == ["course-a"]
    assert result["refs"] == [{"entityId": "course-a", "revision": 2, "source": "published"}]
    assert all(set(item) == {"entityId", "title", "reason"} for item in result["highlights"])
    assert not ({"price", "tuition", "admission", "visa", "teacher", "salary"} & set(result))
    assert "不确定，建议咨询" not in result["message"]

    # Deterministic output and input immutability.
    snapshot = (dict(RULE), dict(REQUEST), [dict(item) for item in CANDIDATES])
    assert recommend(RULE, REQUEST, CANDIDATES, now=NOW) == result
    assert RULE == snapshot[0] and REQUEST == snapshot[1] and CANDIDATES == snapshot[2]

    # Published-only: removing the only published eligible candidate yields fallback, drafts never leak.
    only_draft = [item for item in CANDIDATES if item["state"] != "published" or item["entityId"] == "course-d"]
    fallback = recommend(RULE, REQUEST, only_draft, now=NOW)
    assert fallback["uncertain"] is True and fallback["message"] == FALLBACK_MESSAGE
    assert fallback["highlights"] == [] and fallback["refs"] == [] and fallback["consultOnly"] is True

    # Hours limit, audience, prerequisite and knowledge unavailability all fall back safely.
    assert recommend(RULE, {**REQUEST, "availableHours": 2}, CANDIDATES, now=NOW)["uncertain"] is True
    assert recommend(RULE, {**REQUEST, "availableHours": 0}, CANDIDATES, now=NOW)["uncertain"] is True
    assert recommend(RULE, {**REQUEST, "audience": "parent"}, CANDIDATES, now=NOW)["uncertain"] is True
    assert recommend(RULE, {**REQUEST, "prerequisite": "advanced"}, CANDIDATES, now=NOW)["uncertain"] is True
    assert recommend(RULE, {**REQUEST, "prerequisite": ""}, CANDIDATES, now=NOW)["uncertain"] is True
    assert recommend(RULE, REQUEST, None, now=NOW)["uncertain"] is True
    assert recommend(RULE, REQUEST, [], now=NOW)["uncertain"] is True
    assert recommend(RULE, {**REQUEST, "goal": ""}, CANDIDATES, now=NOW)["uncertain"] is True
    # Cross-site / cross-locale request is out of scope and never sees other-site candidates.
    out = recommend(RULE, {**REQUEST, "siteId": "global-education"}, CANDIDATES, now=NOW)
    assert out["outOfScope"] is True and out["highlights"] == [] and out["consultOnly"] is True
    out_locale = recommend(RULE, {**REQUEST, "locale": "en-US"}, CANDIDATES, now=NOW)
    assert out_locale["outOfScope"] is True and out_locale["highlights"] == []
    # Cross-tenant candidate is filtered out even for the right site.
    cross_tenant = [item for item in CANDIDATES if item["tenantId"] == "tenant-b" and item["entityId"] == "course-a"]
    assert recommend(RULE, REQUEST, cross_tenant, now=NOW)["uncertain"] is True


def test_006a_recommendation_refuses_fabricated_fees_admissions_and_promises():
    for goal in ("学费多少钱", "保证录取", "签证和就业保过", "tuition and admission", "班期和开课时间"):
        result = recommend(RULE, {**REQUEST, "goal": goal}, CANDIDATES, now=NOW)
        assert result["consultOnly"] is True and result["uncertain"] is True
        assert result["highlights"] == [] and result["refs"] == []
        assert result["message"] == UNSAFE_MESSAGE
        assert "不确定，建议咨询" in result["message"]


def test_006a_mindos_synthetic_task_consent_cancel_and_human_approval_boundary():
    task = synthetic_task(task_id="task-1", lead_id="lead-1", site_id="education", consent_state="granted", notice_version="portal-privacy-v1")
    assert task["status"] == "pending_human_approval" and task["requiresHumanApproval"] is True
    assert task["outboundAllowed"] is False and task["autoPublish"] is False and task["autoOutreach"] is False and task["autoBilling"] is False
    assert task["containsContact"] is False
    assert set(task["allowedActions"]) == set(allowed_draft_actions())

    not_approved = human_approval(task, actor="operator", approve_draft=False, approve_outbound=True)
    assert not_approved["outboundAllowed"] is False and not_approved["humanApproved"] is False
    draft = human_approval(task, actor="operator-1", approve_draft=True)
    assert draft["status"] == "approved_for_draft" and draft["humanApproved"] is True and draft["outboundAllowed"] is False
    outbound = human_approval(draft, actor="operator-2", approve_draft=True, approve_outbound=True)
    assert outbound["status"] == "approved_for_human_outbound" and outbound["outboundAllowed"] is True
    with pytest.raises(ValueError):
        human_approval(task, actor="", approve_draft=True)
    executed = publish_or_send(outbound)
    assert executed["executed"] is False and executed["autoPublish"] is False and executed["autoOutreach"] is False

    cancelled = cancel_task(draft, consent_state="withdrawn")
    assert cancelled["status"] == "cancelled" and cancelled["consentWithdrawn"] is True
    assert cancelled["allowedActions"] == [] and cancelled["outboundAllowed"] is False
    withdrawn_task = synthetic_task(task_id="task-2", lead_id="lead-2", site_id="education", consent_state="withdrawn", notice_version="portal-privacy-v1")
    assert withdrawn_task["status"] == "cancelled" and withdrawn_task["allowedActions"] == []
    assert human_approval(withdrawn_task, actor="operator", approve_draft=True, approve_outbound=True)["status"] == "cancelled"
    assert human_approval(cancelled, actor="operator", approve_draft=True, approve_outbound=True)["outboundAllowed"] is False
