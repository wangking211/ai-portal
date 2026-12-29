"""MindOS digital-employee task boundary (006A synthetic sandbox contract).

MindOS is not a business authority. This module only builds/approves draft task
descriptions; it never publishes content, sends outreach, charges fees or copies
lead PII. Real MindOS execution and real lead handoff remain blocked until signed
source contracts exist.
"""

from __future__ import annotations

from typing import Any

ALLOWED_DRAFT_ACTIONS = ("draft_faq", "draft_course_candidates", "draft_summary", "draft_candidate_review")


def allowed_draft_actions() -> tuple[str, ...]:
    return ALLOWED_DRAFT_ACTIONS


def synthetic_task(
    *,
    task_id: str,
    lead_id: str,
    site_id: str,
    consent_state: str,
    notice_version: str,
) -> dict[str, Any]:
    if not task_id or not lead_id or not site_id:
        raise ValueError("task_id, lead_id and site_id are required")
    withdrawn = consent_state == "withdrawn"
    return {
        "taskId": task_id,
        "kind": "synthetic_sandbox",
        "leadId": lead_id,
        "siteId": site_id,
        "noticeVersion": notice_version,
        "status": "cancelled" if withdrawn else "pending_human_approval",
        "allowedActions": [] if withdrawn else list(ALLOWED_DRAFT_ACTIONS),
        "requiresHumanApproval": True,
        "humanApproved": False,
        "outboundAllowed": False,
        "autoPublish": False,
        "autoOutreach": False,
        "autoBilling": False,
        "consentWithdrawn": withdrawn,
        "containsContact": False,
    }


def cancel_task(task: dict[str, Any], *, consent_state: str | None = None) -> dict[str, Any]:
    cancelled = bool(task.get("consentWithdrawn")) or consent_state == "withdrawn"
    updated = dict(task)
    if cancelled:
        updated.update(
            {
                "status": "cancelled",
                "consentWithdrawn": True,
                "allowedActions": [],
                "outboundAllowed": False,
                "humanApproved": False,
            }
        )
    return updated


def human_approval(task: dict[str, Any], *, actor: str, approve_draft: bool, approve_outbound: bool = False) -> dict[str, Any]:
    """Only a named human can approve; withdrawal always cancels and blocks outbound."""
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("human actor required")
    if task.get("consentWithdrawn") or task.get("status") == "cancelled":
        return cancel_task(task)
    updated = dict(task)
    if approve_draft:
        updated["humanApproved"] = True
        updated["approvedBy"] = actor
        updated["status"] = "approved_for_draft"
    if approve_outbound and updated.get("humanApproved"):
        # Approval permits a human-reviewed outbound draft only; nothing is sent automatically.
        updated["outboundAllowed"] = True
        updated["status"] = "approved_for_human_outbound"
    else:
        updated["outboundAllowed"] = False
    return updated


def publish_or_send(task: dict[str, Any]) -> dict[str, Any]:
    """Synthetic executor boundary: never auto-publishes, auto-sends or auto-charges."""
    return {
        "taskId": task.get("taskId"),
        "executed": False,
        "reason": "blocked_in_synthetic_sandbox",
        "autoPublish": False,
        "autoOutreach": False,
        "autoBilling": False,
        "requiresSeparate_real_contract": True,
    }
