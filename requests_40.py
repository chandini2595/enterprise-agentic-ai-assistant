"""
requests_40.py
--------------
Universal employee requests + decision notifications.

Anyone can raise a request in Assistant chat (the Requests tab
is tracking-only: notifications + My requests). This module is the
unified front door, not a replacement for the governed workflows:

- Leave delegates to the mock Workday leave workflow (eligibility ->
  manager approval -> write-back).
- IT access delegates to the human-in-the-loop approval ticket store.
- HR / Legal / Automation / General requests are stored here and
  routed to the responsible admin queue in the Tasks tab.

Decision events create in-app notifications for the requester, so an
employee learns that leave/access/generic work was approved, rejected,
or resolved without having to keep checking. Title/details are
PII-masked before storage. State persists via store_43 (Upstash
Redis when configured, in-memory otherwise) so requests and
notifications survive logout/login and serverless instance hops;
production would add email/Teams/push delivery.

Interview talking point:
"One intake for every employee request, but routing stays governed:
leave still needs manager approval, access still needs IT approval,
and every decision notifies the requester with an audit trail."
"""

import copy
import re
from datetime import datetime, timezone

import store_43
from approvals_23 import create_approval, list_approvals
from pii_filter_3 import mask_pii
from rbac_4 import is_admin
from workday_connector_6 import (
    get_my_leave_requests,
    submit_leave_request,
)


REQUEST_TYPES = {
    "leave": {
        "label": "Leave",
        "department": "HR",
        "routed_to": "Assigned manager / HR admin",
        "routed_roles": ["manager", "hr_admin"],
    },
    "it_access": {
        "label": "IT access",
        "department": "IT",
        "routed_to": "IT admin",
        "routed_roles": ["it_admin"],
    },
    "hr": {
        "label": "HR help",
        "department": "HR",
        "routed_to": "HR admin",
        "routed_roles": ["hr_admin"],
    },
    "legal": {
        "label": "Legal help",
        "department": "LEGAL",
        "routed_to": "Legal admin",
        "routed_roles": ["legal_admin"],
    },
    "automation": {
        "label": "Automation idea",
        "department": "AUTOMATION",
        "routed_to": "Admins",
        "routed_roles": ["hr_admin", "legal_admin", "it_admin"],
    },
    "general": {
        "label": "General",
        "department": "GENERAL",
        "routed_to": "Admins",
        "routed_roles": ["hr_admin", "legal_admin", "it_admin"],
    },
}

# Accept friendly aliases from clients while storing canonical types.
_TYPE_ALIASES = {
    "leave": "leave",
    "pto": "leave",
    "it_access": "it_access",
    "it access": "it_access",
    "access": "it_access",
    "hr": "hr",
    "hr_help": "hr",
    "hr help": "hr",
    "legal": "legal",
    "legal_help": "legal",
    "legal help": "legal",
    "automation": "automation",
    "automation_idea": "automation",
    "automation idea": "automation",
    "general": "general",
}

_GENERIC_TYPES = {"hr", "legal", "automation", "general"}
_GENERIC_REQUESTS: list[dict] = []
_GENERIC_NEXT_ID = 1001

_NOTIFICATIONS: list[dict] = []
_NOTIFICATION_NEXT_ID = 1

_GENERIC_COLLECTION = "generic_requests"
_NOTIFICATION_COLLECTION = "notifications"
_MAX_NOTIFICATIONS = 500


def _load_generic() -> None:
    global _GENERIC_REQUESTS, _GENERIC_NEXT_ID
    document = store_43.load_collection(_GENERIC_COLLECTION)
    if isinstance(document, dict):
        _GENERIC_REQUESTS = list(document.get("requests") or [])
        _GENERIC_NEXT_ID = int(document.get("next_id") or 1001)


def _save_generic() -> None:
    store_43.save_collection(_GENERIC_COLLECTION, {
        "requests": _GENERIC_REQUESTS,
        "next_id": _GENERIC_NEXT_ID,
    })


def _load_notifications() -> None:
    global _NOTIFICATIONS, _NOTIFICATION_NEXT_ID
    document = store_43.load_collection(_NOTIFICATION_COLLECTION)
    if isinstance(document, dict):
        _NOTIFICATIONS = list(document.get("notifications") or [])
        _NOTIFICATION_NEXT_ID = int(document.get("next_id") or 1)


def _save_notifications() -> None:
    store_43.save_collection(_NOTIFICATION_COLLECTION, {
        "notifications": _NOTIFICATIONS[-_MAX_NOTIFICATIONS:],
        "next_id": _NOTIFICATION_NEXT_ID,
    })


class RequestValidationError(ValueError):
    """Invalid universal-request input."""


class RequestAuthorizationError(PermissionError):
    """Caller is not routed to decide this generic request."""


class RequestNotFound(LookupError):
    """No generic request with that id."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _masked(value: str | None) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    masked, _ = mask_pii(text)
    return masked


def normalize_request_type(value: str) -> str:
    key = str(value or "").strip().lower().replace("-", "_")
    normalized = _TYPE_ALIASES.get(key) or _TYPE_ALIASES.get(
        key.replace("_", " ")
    )
    if normalized not in REQUEST_TYPES:
        raise RequestValidationError(
            "type must be one of: leave, it_access, hr, legal, "
            "automation, general."
        )
    return normalized


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------
def notify_user(
    employee_id: str | None,
    *,
    title: str,
    detail: str,
    request_id: str | None = None,
    request_type: str | None = None,
    status: str | None = None,
    event_type: str = "request_decision",
) -> dict | None:
    """Create one unread in-app notification for a requester."""
    if not employee_id:
        return None
    global _NOTIFICATION_NEXT_ID
    _load_notifications()
    record = {
        "id": _NOTIFICATION_NEXT_ID,
        "employee_id": employee_id,
        "event_type": event_type,
        "title": _masked(title),
        "detail": _masked(detail),
        "request_id": request_id,
        "request_type": request_type,
        "status": status,
        "created_at": _now_iso(),
        "read_at": None,
        "unread": True,
    }
    _NOTIFICATION_NEXT_ID += 1
    _NOTIFICATIONS.append(record)
    del _NOTIFICATIONS[:-_MAX_NOTIFICATIONS]
    _save_notifications()
    return copy.deepcopy(record)


def notify_leave_decision(request: dict) -> dict | None:
    """Notify the employee after a manager/HR leave decision."""
    status = request.get("status")
    if status not in ("approved", "rejected"):
        return None
    balance = request.get("balance_after")
    detail = (
        f"{request.get('start_date')} to {request.get('end_date')} · "
        f"decided by {request.get('decided_by') or 'your manager'}"
        + (f" · balance after decision: {balance} day(s)"
           if balance is not None else "")
        + (f" · {request.get('decision_note')}"
           if request.get("decision_note") else "")
    )
    return notify_user(
        request.get("employee_id"),
        title=f"Leave request {request.get('id')} {status}",
        detail=detail,
        request_id=request.get("id"),
        request_type="leave",
        status=status,
        event_type="leave_decision",
    )


def notify_access_decision(ticket: dict) -> dict | None:
    """Notify the employee after an IT access decision."""
    status = ticket.get("status")
    if status not in ("approved", "rejected"):
        return None
    return notify_user(
        ticket.get("requester_id"),
        title=f"IT access request {ticket.get('id')} {status}",
        detail=(
            f"{ticket.get('resource') or 'Requested resource'} · "
            f"decided by {ticket.get('decided_by') or 'IT admin'}"
        ),
        request_id=ticket.get("id"),
        request_type="it_access",
        status=status,
        event_type="access_decision",
    )


def list_notifications(user: dict) -> dict:
    """Own notifications only, newest first, with unread count."""
    _load_notifications()
    employee_id = user.get("employee_id")
    items = [
        copy.deepcopy(item)
        for item in reversed(_NOTIFICATIONS)
        if employee_id and item["employee_id"] == employee_id
    ]
    unread = sum(1 for item in items if item.get("unread"))
    return {
        "notifications": items,
        "count": len(items),
        "unread_count": unread,
        "generated_at": _now_iso(),
    }


def mark_notifications_read(
    user: dict, notification_ids: list[int] | None = None
) -> dict:
    """Mark own notifications read (all when ids are omitted)."""
    _load_notifications()
    employee_id = user.get("employee_id")
    wanted = (
        {int(item) for item in notification_ids}
        if notification_ids is not None else None
    )
    marked = 0
    now = _now_iso()
    for item in _NOTIFICATIONS:
        if item["employee_id"] != employee_id or not item.get("unread"):
            continue
        if wanted is not None and item["id"] not in wanted:
            continue
        item["unread"] = False
        item["read_at"] = now
        marked += 1
    if marked:
        _save_notifications()
    result = list_notifications(user)
    result["marked_read"] = marked
    return result


def snapshot_notification_state() -> dict:
    _load_notifications()
    return {
        "notifications": copy.deepcopy(_NOTIFICATIONS),
        "next_id": _NOTIFICATION_NEXT_ID,
    }


def restore_notification_state(snapshot: dict) -> None:
    global _NOTIFICATIONS, _NOTIFICATION_NEXT_ID
    _NOTIFICATIONS = copy.deepcopy(snapshot["notifications"])
    _NOTIFICATION_NEXT_ID = snapshot["next_id"]
    _save_notifications()


# ---------------------------------------------------------------------------
# Unified request records
# ---------------------------------------------------------------------------
def _base_record(
    *,
    request_id: str,
    request_type: str,
    title: str,
    details: str,
    status: str,
    requester: str | None,
    requester_id: str | None,
    created_at: str | None,
    decided_at: str | None = None,
    decided_by: str | None = None,
    decision_note: str | None = None,
    source: str,
    extra: dict | None = None,
) -> dict:
    meta = REQUEST_TYPES[request_type]
    record = {
        "id": request_id,
        "type": request_type,
        "type_label": meta["label"],
        "department": meta["department"],
        "routed_to": meta["routed_to"],
        "routed_roles": list(meta["routed_roles"]),
        "title": title,
        "details": details,
        "status": status,
        "requester": requester,
        "requester_id": requester_id,
        "created_at": created_at,
        "decided_at": decided_at,
        "decided_by": decided_by,
        "decision_note": decision_note,
        "source": source,
    }
    if extra:
        record.update(extra)
    return record


def unified_leave_request(req: dict) -> dict:
    return _base_record(
        request_id=req["id"],
        request_type="leave",
        title=f"Leave {req.get('start_date')} to {req.get('end_date')}",
        details=(
            f"{req.get('business_days')} business day(s)"
            + (f" · {req.get('reason')}" if req.get("reason") else "")
            + (
                f" · balance {req.get('balance_before')} → "
                f"{req.get('projected_balance_after')} if approved"
                if req.get("status") == "pending"
                else f" · balance after decision: {req.get('balance_after')}"
            )
        ),
        status=req.get("status") or "pending",
        requester=req.get("employee_name"),
        requester_id=req.get("employee_id"),
        created_at=req.get("created_at"),
        decided_at=req.get("decided_at"),
        decided_by=req.get("decided_by"),
        decision_note=req.get("decision_note"),
        source="Mock Workday leave workflow",
        extra={
            "start_date": req.get("start_date"),
            "end_date": req.get("end_date"),
            "business_days": req.get("business_days"),
            "manager_name": req.get("manager_name"),
            "balance_before": req.get("balance_before"),
            "balance_after": req.get("balance_after"),
            "projected_balance_after": req.get("projected_balance_after"),
        },
    )


def unified_access_request(ticket: dict) -> dict:
    resource = ticket.get("resource") or "requested resource"
    return _base_record(
        request_id=ticket["id"],
        request_type="it_access",
        title=f"Access to {resource}",
        details=(
            ticket.get("details")
            or (
                "Access is granted only after IT admin approval."
                if ticket.get("status") == "pending"
                else f"Decided by {ticket.get('decided_by') or 'IT admin'}."
            )
        ),
        status=ticket.get("status") or "pending",
        requester=ticket.get("requester"),
        requester_id=ticket.get("requester_id"),
        created_at=ticket.get("created_at"),
        decided_at=ticket.get("decided_at"),
        decided_by=ticket.get("decided_by"),
        source="IT human-in-the-loop approval queue",
        extra={"resource": resource},
    )


def _public_generic(record: dict) -> dict:
    return copy.deepcopy(record)


def create_universal_request(
    user: dict,
    *,
    request_type: str,
    title: str | None = None,
    details: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    source: str = "Universal Requests intake",
) -> dict:
    """Raise a request for the signed-in user and route it.

    Leave/access delegate to their governed stores. Generic types are
    stored here. Ineligible leave is explained and creates nothing,
    exactly like chat and the structured leave endpoint.
    """
    if not user.get("employee_id"):
        raise RequestValidationError("Employee record required")
    normalized = normalize_request_type(request_type)
    clean_title = _masked(title)
    clean_details = _masked(details)

    if normalized == "leave":
        if not start_date or not end_date:
            raise RequestValidationError(
                "start_date and end_date are required for leave requests."
            )
        reason = clean_details or clean_title or None
        result = submit_leave_request(
            user["employee_id"], start_date, end_date, reason=reason
        )
        if not result.get("created"):
            return {
                "ok": False,
                "created": False,
                "type": normalized,
                "request": None,
                "eligibility": result.get("eligibility"),
                "reasons": result.get("reasons") or [],
                "message": "Leave request was not created: "
                           + " ".join(result.get("reasons") or []),
            }
        unified = unified_leave_request(result["request"])
        return {
            "ok": True,
            "created": True,
            "type": normalized,
            "request": unified,
            "eligibility": result.get("eligibility"),
            "reasons": [],
            "message": (
                f"Leave request {unified['id']} submitted and pending "
                f"approval from {result['request'].get('manager_name')}."
            ),
        }

    if normalized == "it_access":
        resource = clean_title or clean_details
        if not resource:
            raise RequestValidationError(
                "title (resource/system) is required for IT access requests."
            )
        # Keep the ticket resource concise; full context stays in the
        # unified response detail returned to the requester.
        ticket = create_approval(user, resource[:160], details=clean_details or None)
        unified = unified_access_request(ticket)
        return {
            "ok": True,
            "created": True,
            "type": normalized,
            "request": unified,
            "message": (
                f"IT access request {ticket['id']} submitted and pending "
                "IT admin approval."
            ),
        }

    if not clean_title:
        raise RequestValidationError("title is required.")
    if not clean_details:
        raise RequestValidationError("details are required.")

    global _GENERIC_NEXT_ID
    _load_generic()
    meta = REQUEST_TYPES[normalized]
    record = _base_record(
        request_id=f"REQ-{_GENERIC_NEXT_ID}",
        request_type=normalized,
        title=clean_title,
        details=clean_details,
        status="pending",
        requester=user.get("name"),
        requester_id=user.get("employee_id"),
        created_at=_now_iso(),
        source=source,
        extra={
            "requester_role": user.get("role"),
            "audit_trail": [{
                "event": "submitted",
                "actor": user.get("name"),
                "at": _now_iso(),
                "detail": f"Routed to {meta['routed_to']}.",
            }],
        },
    )
    _GENERIC_NEXT_ID += 1
    _GENERIC_REQUESTS.append(record)
    _save_generic()
    return {
        "ok": True,
        "created": True,
        "type": normalized,
        "request": _public_generic(record),
        "message": (
            f"{meta['label']} request {record['id']} submitted and "
            f"routed to {meta['routed_to']}."
        ),
    }



# ---------------------------------------------------------------------------
# Chat request intake (Assistant is the only raising surface)
# ---------------------------------------------------------------------------
# Explicit help/request phrasing creates a routed REQ record; policy
# questions ("what is our benefits policy?") do not match and stay Q&A.
_CHAT_REQUEST_PATTERNS: list[tuple[str, str]] = [
    ("automation", r"^automation idea\s*[:\-]\s*(?P<topic>.+)$"),
    ("automation", r"^(?:please\s+)?(?:i have|raise|open|create|submit|file)\s+(?:an?\s+)?automation\s+(?:idea|request)(?:\s+(?:to|about|for)|\s*[:\-])?\s*(?P<topic>.*)$"),
    ("legal", r"^legal help\s*[:\-]\s*(?P<topic>.+)$"),
    ("legal", r"^(?:please\s+)?(?:i need|i want|need|requesting)\s+legal help(?:\s+(?:with|about|for)|\s*[:\-])?\s*(?P<topic>.*)$"),
    ("legal", r"^(?:please\s+)?(?:raise|open|create|submit|file)\s+(?:an?\s+)?(?:legal\s+(?:help\s+)?(?:request|ticket)|request\s+(?:for|to)\s+legal(?:\s+help)?)(?:\s+(?:with|about|for)|\s*[:\-])?\s*(?P<topic>.*)$"),
    ("hr", r"^hr help\s*[:\-]\s*(?P<topic>.+)$"),
    ("hr", r"^(?:please\s+)?(?:i need|i want|need|requesting)\s+hr help(?:\s+(?:with|about|for)|\s*[:\-])?\s*(?P<topic>.*)$"),
    ("hr", r"^(?:please\s+)?(?:raise|open|create|submit|file)\s+(?:an?\s+)?(?:hr\s+(?:help\s+)?(?:request|ticket)|request\s+(?:for|to)\s+hr(?:\s+help)?)(?:\s+(?:with|about|for)|\s*[:\-])?\s*(?P<topic>.*)$"),
    ("general", r"^general request\s*[:\-]\s*(?P<topic>.+)$"),
    ("general", r"^(?:please\s+)?(?:raise|open|create|submit|file)\s+(?:a\s+)?general request(?:\s+(?:about|for)|\s*[:\-])?\s*(?P<topic>.*)$"),
    ("general", r"^(?:please\s+)?(?:raise|open|create|submit|file)\s+(?:a\s+)?request\s*[:\-]\s*(?P<topic>.+)$"),
]

_FALLBACK_TITLES = {
    "hr": "HR help request",
    "legal": "Legal help request",
    "automation": "Automation idea",
    "general": "General request",
}


def parse_chat_request(query: str) -> dict | None:
    """Detect an explicit chat request to raise a routed ticket.

    Returns {type, title, details} for HR/Legal/Automation/General,
    else None. Leave and IT access keep their dedicated chat flows.
    Title/details are PII-masked again on store.
    """
    text = (query or "").strip()
    if not text:
        return None
    for request_type, pattern in _CHAT_REQUEST_PATTERNS:
        match = re.match(pattern, text, flags=re.IGNORECASE)
        if not match:
            continue
        topic = (match.group("topic") or "").strip().strip(".?!")
        title = topic[:120] if topic else _FALLBACK_TITLES[request_type]
        if request_type == "automation" and topic and not topic.lower().startswith("automat"):
            title = f"Automate {topic}"[:120] if len(topic) < 100 else topic[:120]
        return {"type": request_type, "title": title, "details": text}
    return None


def snapshot_generic_request_state() -> dict:
    _load_generic()
    return {
        "requests": copy.deepcopy(_GENERIC_REQUESTS),
        "next_id": _GENERIC_NEXT_ID,
    }


def restore_generic_request_state(snapshot: dict) -> None:
    global _GENERIC_REQUESTS, _GENERIC_NEXT_ID
    _GENERIC_REQUESTS = copy.deepcopy(snapshot["requests"])
    _GENERIC_NEXT_ID = snapshot["next_id"]
    _save_generic()


def list_my_requests(user: dict) -> dict:
    """All requests raised by the caller, across every type.

    Scoped strictly by employee_id from the session: a user can never
    list another person's requests here, even as an admin. Admin work
    queues live in Tasks/Admin instead.
    """
    employee_id = user.get("employee_id")
    if not employee_id:
        return {"requests": [], "count": 0, "counts": {}}

    records: list[dict] = []
    records.extend(
        unified_leave_request(req)
        for req in get_my_leave_requests(employee_id)
    )
    records.extend(
        unified_access_request(ticket)
        for ticket in list_approvals()
        if ticket.get("requester_id") == employee_id
    )
    _load_generic()
    records.extend(
        _public_generic(record)
        for record in _GENERIC_REQUESTS
        if record.get("requester_id") == employee_id
    )
    records.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    counts: dict[str, int] = {}
    for record in records:
        counts[record["status"]] = counts.get(record["status"], 0) + 1
    return {
        "requests": records,
        "count": len(records),
        "counts": counts,
        "generated_at": _now_iso(),
    }


def list_pending_generic_requests(user: dict) -> list[dict]:
    """Pending generic requests routed to the caller's admin role."""
    role = user.get("role")
    if not is_admin(role):
        return []
    _load_generic()
    return [
        _public_generic(record)
        for record in reversed(_GENERIC_REQUESTS)
        if record.get("status") == "pending"
        and role in record.get("routed_roles", [])
        and record.get("requester_id") != user.get("employee_id")
    ]


def decide_generic_request(
    request_id: str,
    user: dict,
    decision: str,
    note: str | None = None,
) -> dict:
    """Approve/reject/complete a routed generic request.

    Only a routed admin may decide, and never their own request.
    Already-decided requests are idempotent and do not re-notify.
    """
    normalized = str(decision or "").strip().lower()
    status_by_decision = {
        "approve": "approved",
        "approved": "approved",
        "reject": "rejected",
        "rejected": "rejected",
        "complete": "resolved",
        "completed": "resolved",
        "resolve": "resolved",
        "resolved": "resolved",
    }
    if normalized not in status_by_decision:
        raise RequestValidationError(
            "decision must be approve, reject, or complete."
        )

    _load_generic()
    record = next(
        (
            item for item in _GENERIC_REQUESTS
            if item["id"].lower() == str(request_id).strip().lower()
        ),
        None,
    )
    if record is None:
        raise RequestNotFound(f"Request {request_id} was not found.")
    if user.get("role") not in record.get("routed_roles", []):
        raise RequestAuthorizationError(
            f"Only {record.get('routed_to')} may decide this request."
        )
    if record.get("requester_id") == user.get("employee_id"):
        raise RequestAuthorizationError(
            "You cannot decide your own request."
        )
    if record.get("status") != "pending":
        return {
            "ok": True,
            "already_decided": True,
            "request": _public_generic(record),
        }

    status = status_by_decision[normalized]
    record["status"] = status
    record["decided_at"] = _now_iso()
    record["decided_by"] = user.get("name")
    record["decided_by_id"] = user.get("employee_id")
    record["decision_note"] = _masked(note) or None
    record.setdefault("audit_trail", []).append({
        "event": status,
        "actor": user.get("name"),
        "at": record["decided_at"],
        "detail": record["decision_note"] or f"Request {status}.",
    })
    _save_generic()
    notify_user(
        record.get("requester_id"),
        title=f"{record.get('type_label')} request {record['id']} {status}",
        detail=(
            f"{record.get('title')} · decided by {user.get('name')}"
            + (f" · {record['decision_note']}"
               if record.get("decision_note") else "")
        ),
        request_id=record["id"],
        request_type=record["type"],
        status=status,
        event_type="generic_request_decision",
    )
    return {
        "ok": True,
        "already_decided": False,
        "request": _public_generic(record),
    }


def reset_requests_state() -> None:
    """Clear generic requests + notifications (tests)."""
    global _GENERIC_REQUESTS, _GENERIC_NEXT_ID
    global _NOTIFICATIONS, _NOTIFICATION_NEXT_ID
    _GENERIC_REQUESTS = []
    _GENERIC_NEXT_ID = 1001
    _NOTIFICATIONS = []
    _NOTIFICATION_NEXT_ID = 1
    _save_generic()
    _save_notifications()
