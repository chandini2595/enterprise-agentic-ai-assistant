"""
tasks_38.py
-----------
Role-scoped task inbox aggregation for managers and admins.

The Tasks tab is a notification surface, not a new system of record.
It reads the existing stores and normalizes their pending work:

- mock Workday leave requests awaiting the assigned manager / HR admin
- IT access-approval tickets awaiting an IT admin
- generic universal requests routed to the caller's admin role
- unresolved unanswered-request follow-ups for admins

Employees receive an empty task list and do not see the tab. Managers
see only leave requests assigned to them. HR admins see all pending
leave. IT admins see access tickets. Every admin sees follow-ups.

Interview talking point:
"Agents create governed work items; people need one inbox for the
decisions only they can make. The task feed aggregates those items
without duplicating state, and every action still goes through the
original authorized endpoint."
"""

from datetime import date, datetime, timezone

from analytics_9 import unanswered
from approvals_23 import list_approvals
from rbac_4 import is_admin
from requests_40 import list_pending_generic_requests
from workday_connector_6 import list_leave_requests_for


TASK_ROLES = {"manager", "hr_admin", "legal_admin", "it_admin"}


def can_view_tasks(user: dict) -> bool:
    """Managers and admins get a task inbox; employees do not."""
    return user.get("role") in TASK_ROLES


def _parse_datetime(value: str | None) -> datetime:
    if not value:
        return datetime.min.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _leave_priority(request: dict, today: date) -> tuple[str, int | None]:
    """High when leave starts within seven days (or already started)."""
    try:
        start = date.fromisoformat(request.get("start_date") or "")
    except ValueError:
        return "normal", None
    starts_in_days = (start - today).days
    return ("high" if starts_in_days <= 7 else "normal"), starts_in_days


def _leave_tasks(user: dict, today: date) -> list[dict]:
    # list_leave_requests_for already enforces the exact visibility
    # rule: assigned manager or HR admin, never the requester themself.
    approvals = list_leave_requests_for(user).get("approvals") or []
    tasks = []
    for req in approvals:
        priority, starts_in_days = _leave_priority(req, today)
        request_id = req.get("id")
        tasks.append({
            "id": f"leave:{request_id}",
            "source_id": request_id,
            "type": "leave_approval",
            "title": f"Leave approval: {req.get('employee_name') or 'Employee'}",
            "subtitle": (
                f"{req.get('start_date')} to {req.get('end_date')} · "
                f"{req.get('business_days')} business day(s)"
            ),
            "detail": (
                f"Balance {req.get('balance_before')} → "
                f"{req.get('projected_balance_after')} day(s) if approved"
                + (f" · {req.get('reason')}" if req.get("reason") else "")
            ),
            "requester": req.get("employee_name"),
            "requester_id": req.get("employee_id"),
            "created_at": req.get("created_at"),
            "priority": priority,
            "status": req.get("status") or "pending",
            "starts_in_days": starts_in_days,
            "actions": [
                {
                    "action": "approve",
                    "label": "Approve",
                    "method": "POST",
                    "endpoint": f"/leave/requests/{request_id}/decide",
                    "body": {"decision": "approve"},
                },
                {
                    "action": "reject",
                    "label": "Reject",
                    "method": "POST",
                    "endpoint": f"/leave/requests/{request_id}/decide",
                    "body": {"decision": "reject"},
                },
            ],
        })
    return tasks


def _access_tasks(user: dict) -> list[dict]:
    if user.get("role") != "it_admin":
        return []
    tasks = []
    for ticket in list_approvals(status="pending"):
        ticket_id = ticket.get("id")
        resource = ticket.get("resource") or "resource"
        tasks.append({
            "id": f"access:{ticket_id}",
            "source_id": ticket_id,
            "type": "access_approval",
            "title": f"Access approval: {resource}",
            "subtitle": f"Ticket {ticket_id} · human-in-the-loop IT approval",
            "detail": (
                f"{ticket.get('requester') or 'Employee'} requested "
                f"access to {resource}."
                + (
                    f" {ticket['details']}."
                    if ticket.get("details")
                    else ""
                )
                + " Access is not granted until an IT admin approves."
            ),
            "requester": ticket.get("requester"),
            "requester_id": ticket.get("requester_id"),
            "created_at": ticket.get("created_at"),
            "priority": "normal",
            "status": ticket.get("status") or "pending",
            "actions": [
                {
                    "action": "approve",
                    "label": "Approve",
                    "method": "POST",
                    "endpoint": f"/approvals/{ticket_id}",
                    "body": {"approve": True},
                },
                {
                    "action": "reject",
                    "label": "Reject",
                    "method": "POST",
                    "endpoint": f"/approvals/{ticket_id}",
                    "body": {"approve": False},
                },
            ],
        })
    return tasks


def _generic_request_tasks(user: dict) -> list[dict]:
    tasks = []
    for req in list_pending_generic_requests(user):
        request_id = req.get("id")
        tasks.append({
            "id": f"request:{request_id}",
            "source_id": request_id,
            "type": "generic_request",
            "request_type": req.get("type"),
            "title": f"{req.get('type_label') or 'Request'}: {req.get('title')}",
            "subtitle": (
                f"{request_id} · routed to {req.get('routed_to')} · "
                f"{req.get('department')}"
            ),
            "detail": req.get("details") or "",
            "requester": req.get("requester"),
            "requester_id": req.get("requester_id"),
            "created_at": req.get("created_at"),
            "priority": "normal",
            "status": req.get("status") or "pending",
            "department": req.get("department"),
            "actions": [
                {
                    "action": "approve",
                    "label": "Approve",
                    "method": "POST",
                    "endpoint": f"/requests/{request_id}/decide",
                    "body": {"decision": "approve"},
                },
                {
                    "action": "complete",
                    "label": "Complete",
                    "method": "POST",
                    "endpoint": f"/requests/{request_id}/decide",
                    "body": {"decision": "complete"},
                },
                {
                    "action": "reject",
                    "label": "Reject",
                    "method": "POST",
                    "endpoint": f"/requests/{request_id}/decide",
                    "body": {"decision": "reject"},
                },
            ],
        })
    return tasks


def _follow_up_tasks(user: dict) -> list[dict]:
    if not is_admin(user.get("role")):
        return []
    tasks = []
    for entry in unanswered():
        entry_id = entry.get("id")
        status = entry.get("status") or "no_answer"
        department = entry.get("department") or "UNKNOWN"
        priority = (
            "high"
            if status == "denied" or department.upper() == "SAFETY"
            else "normal"
        )
        detail_parts = [entry.get("masked_query") or "(no query stored)"]
        if entry.get("reason"):
            detail_parts.append(entry["reason"])
        tasks.append({
            "id": f"follow_up:{entry_id}",
            "source_id": entry_id,
            "type": "follow_up",
            "title": f"Follow up: {entry.get('user') or 'Unknown user'}",
            "subtitle": f"{department} · {status.replace('_', ' ')}",
            "detail": " · ".join(detail_parts),
            "requester": entry.get("user"),
            "requester_id": entry.get("employee_id"),
            "created_at": entry.get("ts"),
            "priority": priority,
            "status": status,
            "department": department,
            "confidence": entry.get("confidence"),
            "actions": [
                {
                    "action": "resolve",
                    "label": "Mark resolved",
                    "method": "POST",
                    "endpoint": f"/admin/unanswered/{entry_id}/resolve",
                    "body": {"note": "Followed up from Tasks tab"},
                },
            ],
        })
    return tasks


def list_tasks(user: dict, *, today: date | None = None) -> dict:
    """Return the caller's pending tasks, high priority/newest first.

    Employees intentionally get ``200`` with an empty list rather
    than 403: the UI hides their tab, and polling code can treat the
    endpoint uniformly. No other person's work is exposed.
    """
    if not can_view_tasks(user):
        return {
            "tasks": [],
            "counts": {
                "total": 0, "leave": 0, "access": 0,
                "request": 0, "follow_up": 0,
            },
            "can_view_tasks": False,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    effective_today = today or datetime.now(timezone.utc).date()
    leave = _leave_tasks(user, effective_today)
    access = _access_tasks(user)
    generic = _generic_request_tasks(user)
    follow_up = _follow_up_tasks(user)
    tasks = leave + access + generic + follow_up
    tasks.sort(
        key=lambda task: (
            1 if task.get("priority") == "high" else 0,
            _parse_datetime(task.get("created_at")),
        ),
        reverse=True,
    )
    return {
        "tasks": tasks,
        "counts": {
            "total": len(tasks),
            "leave": len(leave),
            "access": len(access),
            "request": len(generic),
            "follow_up": len(follow_up),
        },
        "can_view_tasks": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
