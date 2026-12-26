"""
workday_connector_6.py
----------------------
Workday connector. Runs in two modes, picked by WORKDAY_MODE in config:

  mock  -> seeded directory in code; mutable state (leave
           requests, balances, id counter) persists via store_43
           (Upstash Redis when configured, in-memory otherwise).
  real  -> live calls to Workday REST API over OAuth 2.0.

Interview talking point:
"I kept one connector interface - get_employee, get_leave_balance,
apply_leave, and the leave-request workflow - and hid the transport
behind it. In demos I run against a mock, but the same code path hits
the real Workday REST API when the environment variables are set.
That's the only piece that changes between dev and prod. The agent
never writes leave directly: it validates eligibility, creates a
pending request, and only a manager/HR approval writes back."

------------------------------------------------------------------
REAL WORKDAY SETUP (one-time, done by a Workday admin):
  1. Create an Integration System User (ISU) in Workday.
  2. Put it in an Integration System Security Group with the domains
     you need (e.g. "Worker Data: Time Off").
  3. Register an "API Client for Integrations" to get:
        - client_id
        - client_secret
        - refresh_token
        - token_endpoint
  4. Export these as env vars (see .env.example).
------------------------------------------------------------------
"""

import copy
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

import store_43
from config_1 import (
    WORKDAY_MODE,
    WORKDAY_TENANT,
    WORKDAY_HOST,
    WORKDAY_CLIENT_ID,
    WORKDAY_CLIENT_SECRET,
    WORKDAY_REFRESH_TOKEN,
)


# ---------------------------------------------------------------------------
# MOCK MODE - in-memory data, keeps demos runnable without credentials
# ---------------------------------------------------------------------------
# Demo directory aligned with auth_21.USERS (same employee_ids/names),
# plus one non-login teammate so team-conflict detection has data.
# Priya (employee) -> Rahul (manager) -> Meera (hr_admin) is the
# leave-approval chain used in the demo.
_DEFAULT_WORKDAY_DB = {
    "E1001": {
        "name": "Priya Sharma",
        "manager": "Rahul Verma",
        "manager_id": "E1002",
        "team": "Platform Engineering",
        "leave_balance": 14,
        "hire_date": "2022-03-15",
        "role": "employee",
    },
    "E1002": {
        "name": "Rahul Verma",
        "manager": "Meera Patel",
        "manager_id": "E2001",
        "team": "Platform Engineering",
        "leave_balance": 7,
        "hire_date": "2021-07-01",
        "role": "manager",
    },
    "E1003": {
        "name": "Jordan Lee",
        "manager": "Rahul Verma",
        "manager_id": "E1002",
        "team": "Platform Engineering",
        "leave_balance": 10,
        "hire_date": "2023-06-12",
        "role": "employee",
    },
    "E2001": {
        "name": "Meera Patel",
        "manager": None,
        "manager_id": None,
        "team": "People Operations",
        "leave_balance": 12,
        "hire_date": "2020-02-03",
        "role": "hr_admin",
    },
    "E3001": {
        "name": "Alex Chen",
        "manager": "Meera Patel",
        "manager_id": "E2001",
        "team": "Legal",
        "leave_balance": 9,
        "hire_date": "2021-09-20",
        "role": "legal_admin",
    },
    "E4001": {
        "name": "Sam Lee",
        "manager": "Meera Patel",
        "manager_id": "E2001",
        "team": "IT",
        "leave_balance": 11,
        "hire_date": "2022-01-10",
        "role": "it_admin",
    },
}
_WORKDAY_DB = copy.deepcopy(_DEFAULT_WORKDAY_DB)

# Company holidays (mock Workday holiday calendar). Business-day math
# excludes weekends and these dates; observed dates are used when a
# holiday falls on a weekend.
COMPANY_HOLIDAYS = {
    "2026-01-01": "New Year's Day",
    "2026-01-19": "Martin Luther King Jr. Day",
    "2026-02-16": "Presidents' Day",
    "2026-05-25": "Memorial Day",
    "2026-07-03": "Independence Day (observed)",
    "2026-09-07": "Labor Day",
    "2026-11-26": "Thanksgiving Day",
    "2026-11-27": "Day after Thanksgiving",
    "2026-12-25": "Christmas Day",
    "2027-01-01": "New Year's Day",
    "2027-01-18": "Martin Luther King Jr. Day",
    "2027-02-15": "Presidents' Day",
    "2027-05-31": "Memorial Day",
    "2027-07-05": "Independence Day (observed)",
    "2027-09-06": "Labor Day",
    "2027-11-25": "Thanksgiving Day",
    "2027-11-26": "Day after Thanksgiving",
    "2027-12-24": "Christmas Day (observed)",
    "2027-12-31": "New Year's Day (observed)",
}

# Seeded approved leave so conflict detection is demonstrable:
# Jordan (Priya's teammate) is out 2027-01-12..14, so a Priya request
# overlapping those dates is blocked with a named conflict, while the
# headline demo range 2026-12-29..2027-01-02 stays eligible.
_SEED_LEAVE_REQUESTS = [
    {
        "id": "LR-1000",
        "employee_id": "E1003",
        "employee_name": "Jordan Lee",
        "manager_id": "E1002",
        "manager_name": "Rahul Verma",
        "start_date": "2027-01-12",
        "end_date": "2027-01-14",
        "business_days": 3,
        "reason": "Family trip",
        "status": "approved",
        "balance_before": 13,
        "balance_after": 10,
        "projected_balance_after": 10,
        "created_at": "2026-12-10T17:00:00+00:00",
        "decided_at": "2026-12-11T17:00:00+00:00",
        "decided_by": "Rahul Verma",
        "decided_by_id": "E1002",
        "decision_note": "Approved (seeded demo data).",
        "audit_trail": [
            {"event": "submitted", "actor": "Jordan Lee",
             "at": "2026-12-10T17:00:00+00:00",
             "detail": "Leave request submitted via HR agent."},
            {"event": "approved", "actor": "Rahul Verma",
             "at": "2026-12-11T17:00:00+00:00",
             "detail": "Approved; mock Workday balance updated."},
        ],
        "notifications": [
            {"to": "Rahul Verma", "channel": "mock email/Teams",
             "event": "leave_request_submitted", "status": "sent"},
            {"to": "Jordan Lee", "channel": "mock email/Teams",
             "event": "leave_request_approved", "status": "sent"},
        ],
        "source": "mock Workday (seeded demo data)",
    },
]
_LEAVE_REQUESTS: list[dict] = copy.deepcopy(_SEED_LEAVE_REQUESTS)
_LEAVE_NEXT_ID = 1001

_COLLECTION = "workday_leave"


def _load() -> None:
    """Refresh mutable state from the persistent store.

    The employee directory/holidays stay seeded in code; only
    balances, leave requests (with audit trails), and the id
    counter are persisted. No-op in in-memory mode or when the
    store has no document yet (first run keeps the seed).
    """
    global _WORKDAY_DB, _LEAVE_REQUESTS, _LEAVE_NEXT_ID
    document = store_43.load_collection(_COLLECTION)
    if not isinstance(document, dict):
        return
    _WORKDAY_DB = copy.deepcopy(_DEFAULT_WORKDAY_DB)
    for employee_id, balance in (document.get("balances") or {}).items():
        if employee_id in _WORKDAY_DB:
            _WORKDAY_DB[employee_id]["leave_balance"] = balance
    _LEAVE_REQUESTS = list(document.get("requests") or [])
    _LEAVE_NEXT_ID = int(document.get("next_id") or 1001)


def _save() -> None:
    store_43.save_collection(_COLLECTION, {
        "balances": {
            employee_id: record["leave_balance"]
            for employee_id, record in _WORKDAY_DB.items()
        },
        "requests": _LEAVE_REQUESTS,
        "next_id": _LEAVE_NEXT_ID,
    })


class LeaveRequestError(ValueError):
    """Invalid leave-request input (bad dates, unknown employee...)."""


class LeaveAuthorizationError(PermissionError):
    """Decider is neither the assigned manager nor an HR admin."""


class LeaveRequestNotFound(LookupError):
    """No leave request with that id."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        raise LeaveRequestError(
            f"{field} must be an ISO date (YYYY-MM-DD); got {value!r}."
        )


def get_company_holidays() -> list[dict]:
    """Mock holiday calendar as [{date, name}], sorted by date."""
    return [
        {"date": day, "name": name}
        for day, name in sorted(COMPANY_HOLIDAYS.items())
    ]


def get_team_members(employee_id: str) -> list[dict]:
    """Teammates sharing the employee's manager (including themself)."""
    _load()
    emp = _WORKDAY_DB.get(employee_id)
    if not emp:
        return []
    manager_id = emp.get("manager_id")
    return [
        {"employee_id": eid, **copy.deepcopy(record)}
        for eid, record in _WORKDAY_DB.items()
        if record.get("manager_id") == manager_id and manager_id is not None
    ]


def _date_range(start: date, end: date):
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


def _overlaps(a_start: date, a_end: date, b_start: date, b_end: date) -> bool:
    return a_start <= b_end and b_start <= a_end


def check_leave_eligibility(
    employee_id: str, start_date: str, end_date: str
) -> dict:
    """Validate a leave range against balance, holidays, and conflicts.

    Pure check - creates nothing and deducts nothing. Business days
    exclude weekends and company holidays. Conflicts are approved
    leave overlapping the range for the employee or a teammate (same
    manager), plus the employee's own overlapping pending request
    (duplicate-submission guard). Returns eligible=False with
    human-readable reasons instead of raising for business-rule
    failures; malformed dates raise LeaveRequestError.
    """
    _load()
    start = _parse_date(start_date, "start_date")
    end = _parse_date(end_date, "end_date")
    emp = _WORKDAY_DB.get(employee_id)
    balance_before = emp["leave_balance"] if emp else 0
    reasons: list[str] = []

    if emp is None:
        reasons.append(f"Employee {employee_id} was not found in Workday.")
    if end < start:
        reasons.append(
            f"End date {end.isoformat()} is before start date "
            f"{start.isoformat()}."
        )

    holidays_in_range: list[dict] = []
    business_days = 0
    weekend_days = 0
    if end >= start:
        for day in _date_range(start, end):
            iso = day.isoformat()
            if iso in COMPANY_HOLIDAYS:
                holidays_in_range.append(
                    {"date": iso, "name": COMPANY_HOLIDAYS[iso]}
                )
            elif day.weekday() >= 5:
                weekend_days += 1
            else:
                business_days += 1
        if business_days == 0:
            reasons.append(
                "The selected range contains no business days "
                "(weekends/company holidays only)."
            )
        if business_days > balance_before:
            reasons.append(
                f"Insufficient leave balance: {business_days} business "
                f"day(s) requested but only {balance_before} day(s) "
                "available."
            )

    conflicts: list[dict] = []
    if emp is not None and end >= start:
        team_ids = {
            member["employee_id"] for member in get_team_members(employee_id)
        } or {employee_id}
        for req in _LEAVE_REQUESTS:
            req_start = date.fromisoformat(req["start_date"])
            req_end = date.fromisoformat(req["end_date"])
            if not _overlaps(start, end, req_start, req_end):
                continue
            is_own = req["employee_id"] == employee_id
            if req["status"] == "approved" and (
                is_own or req["employee_id"] in team_ids
            ):
                kind = "own_approved_leave" if is_own else "team_approved_leave"
            elif req["status"] == "pending" and is_own:
                kind = "own_pending_request"
            else:
                continue
            conflicts.append({
                "request_id": req["id"],
                "employee_id": req["employee_id"],
                "employee_name": req["employee_name"],
                "start_date": req["start_date"],
                "end_date": req["end_date"],
                "status": req["status"],
                "kind": kind,
            })
        for conflict in conflicts:
            if conflict["kind"] == "own_pending_request":
                reasons.append(
                    f"You already have a pending leave request "
                    f"({conflict['request_id']}, "
                    f"{conflict['start_date']} to {conflict['end_date']}) "
                    "overlapping these dates."
                )
            elif conflict["kind"] == "own_approved_leave":
                reasons.append(
                    f"You already have approved leave "
                    f"({conflict['start_date']} to {conflict['end_date']}) "
                    "overlapping these dates."
                )
            else:
                reasons.append(
                    f"Team conflict: {conflict['employee_name']} already "
                    f"has approved leave {conflict['start_date']} to "
                    f"{conflict['end_date']}."
                )

    return {
        "employee_id": employee_id,
        "employee_name": emp["name"] if emp else None,
        "manager_id": emp.get("manager_id") if emp else None,
        "manager_name": emp.get("manager") if emp else None,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "calendar_days": (end - start).days + 1 if end >= start else 0,
        "business_days": business_days,
        "weekend_days": weekend_days,
        "holidays_in_range": holidays_in_range,
        "balance_before": balance_before,
        "balance_after": balance_before - business_days,
        "projected_balance_after": balance_before - business_days,
        "conflicts": conflicts,
        "eligible": not reasons,
        "reasons": reasons,
        "source": "Mock Workday connector (demo data)",
    }


def submit_leave_request(
    employee_id: str,
    start_date: str,
    end_date: str,
    reason: str | None = None,
) -> dict:
    """Create a pending leave request after an eligibility check.

    Ineligible requests are NOT created. Eligible ones are stored as
    pending with an audit trail and a queued manager notification;
    the balance is not deducted until approval.
    """
    eligibility = check_leave_eligibility(employee_id, start_date, end_date)
    if not eligibility["eligible"]:
        return {
            "ok": False,
            "created": False,
            "eligible": False,
            "reasons": eligibility["reasons"],
            "eligibility": eligibility,
            "request": None,
        }

    global _LEAVE_NEXT_ID
    emp = _WORKDAY_DB[employee_id]
    request = {
        "id": f"LR-{_LEAVE_NEXT_ID}",
        "employee_id": employee_id,
        "employee_name": emp["name"],
        "manager_id": emp.get("manager_id"),
        "manager_name": emp.get("manager"),
        "start_date": eligibility["start_date"],
        "end_date": eligibility["end_date"],
        "business_days": eligibility["business_days"],
        "holidays_in_range": eligibility["holidays_in_range"],
        "reason": (reason or "").strip() or None,
        "status": "pending",
        "balance_before": eligibility["balance_before"],
        "balance_after": None,
        "projected_balance_after": eligibility["projected_balance_after"],
        "created_at": _now_iso(),
        "decided_at": None,
        "decided_by": None,
        "decided_by_id": None,
        "decision_note": None,
        "audit_trail": [{
            "event": "submitted",
            "actor": emp["name"],
            "at": _now_iso(),
            "detail": (
                "Eligibility checked (balance, holidays, team "
                "conflicts); pending manager approval. Balance not "
                "deducted yet."
            ),
        }],
        "notifications": [{
            "to": emp.get("manager"),
            "channel": "mock email/Teams",
            "event": "leave_request_submitted",
            "status": "queued",
        }],
        "source": "Mock Workday connector (demo data)",
    }
    _LEAVE_NEXT_ID += 1
    _LEAVE_REQUESTS.append(request)
    _save()
    return {
        "ok": True,
        "created": True,
        "eligible": True,
        "reasons": [],
        "eligibility": eligibility,
        "request": copy.deepcopy(request),
    }


def _find_leave_request(request_id: str) -> dict | None:
    for req in _LEAVE_REQUESTS:
        if req["id"].lower() == str(request_id).strip().lower():
            return req
    return None


def decide_leave_request(
    request_id: str,
    manager_id: str,
    decision: str,
    note: str | None = None,
    decider_role: str | None = None,
) -> dict:
    """Approve/reject a pending request (human-in-the-loop write-back).

    Only the assigned manager or an HR admin may decide. Approval
    deducts the mock Workday balance exactly once: deciding an
    already-decided request returns it unchanged (idempotent).
    """
    normalized = str(decision).strip().lower()
    if normalized in ("approve", "approved"):
        normalized = "approved"
    elif normalized in ("reject", "rejected"):
        normalized = "rejected"
    else:
        raise LeaveRequestError(
            "decision must be 'approve' or 'reject'."
        )

    _load()
    request = _find_leave_request(request_id)
    if request is None:
        raise LeaveRequestNotFound(
            f"Leave request {request_id} was not found."
        )

    decider = _WORKDAY_DB.get(manager_id, {})
    role = decider_role or decider.get("role")
    if manager_id != request.get("manager_id") and role != "hr_admin":
        raise LeaveAuthorizationError(
            "Only the assigned manager "
            f"({request.get('manager_name')}) or an HR admin may "
            "decide this leave request."
        )

    if request["status"] != "pending":
        return {
            "ok": True,
            "already_decided": True,
            "request": copy.deepcopy(request),
            "balance_after": request.get("balance_after"),
        }

    decider_name = decider.get("name") or manager_id
    if normalized == "approved":
        # Re-check balance at decision time; it may have changed
        # since submission. Never overdraw the mock Workday balance.
        current_balance = _mock_get_leave_balance(request["employee_id"])
        if current_balance < request["business_days"]:
            return {
                "ok": False,
                "already_decided": False,
                "error": (
                    "Insufficient leave balance at approval time: "
                    f"{request['business_days']} day(s) requested, "
                    f"{current_balance} available. Request left pending."
                ),
                "request": copy.deepcopy(request),
                "balance_after": current_balance,
            }
        write_back = _mock_apply_leave(
            request["employee_id"], request["business_days"]
        )
        request["balance_after"] = write_back["remaining"]
    else:
        request["balance_after"] = _mock_get_leave_balance(
            request["employee_id"]
        )

    request["status"] = normalized
    request["decided_at"] = _now_iso()
    request["decided_by"] = decider_name
    request["decided_by_id"] = manager_id
    request["decision_note"] = (note or "").strip() or None
    request["audit_trail"].append({
        "event": normalized,
        "actor": decider_name,
        "at": request["decided_at"],
        "detail": (
            "Approved; mock Workday balance deducted "
            f"({request['balance_before']} -> "
            f"{request['balance_after']})."
            if normalized == "approved"
            else "Rejected; balance unchanged."
        ),
    })
    request["notifications"].append({
        "to": request["employee_name"],
        "channel": "mock email/Teams",
        "event": f"leave_request_{normalized}",
        "status": "queued",
    })
    _save()
    return {
        "ok": True,
        "already_decided": False,
        "request": copy.deepcopy(request),
        "balance_after": request["balance_after"],
    }


def get_my_leave_requests(employee_id: str) -> list[dict]:
    """The employee's own leave requests, newest first."""
    _load()
    return [
        copy.deepcopy(req)
        for req in reversed(_LEAVE_REQUESTS)
        if req["employee_id"] == employee_id
    ]


def list_leave_requests_for(user: dict) -> dict:
    """Visibility-scoped leave data for the API/UI.

    Everyone sees their own requests and balance. Managers also see
    pending requests assigned to them; HR admins see all requests
    and all pending approvals. Other admins/employees never see
    another person's requests here.
    """
    _load()
    employee_id = user.get("employee_id")
    role = user.get("role")
    own = get_my_leave_requests(employee_id) if employee_id else []

    if role == "hr_admin":
        visible = [copy.deepcopy(req) for req in reversed(_LEAVE_REQUESTS)]
    elif role == "manager":
        visible = [
            copy.deepcopy(req)
            for req in reversed(_LEAVE_REQUESTS)
            if req["employee_id"] == employee_id
            or req.get("manager_id") == employee_id
        ]
    else:
        visible = own

    approvals = [
        req for req in visible
        if req["status"] == "pending"
        and req["employee_id"] != employee_id
        and (role == "hr_admin" or req.get("manager_id") == employee_id)
    ]
    emp = _WORKDAY_DB.get(employee_id, {})
    return {
        "employee_id": employee_id,
        "employee_name": emp.get("name") or user.get("name"),
        "manager_id": emp.get("manager_id"),
        "manager_name": emp.get("manager"),
        "leave_balance_days": _mock_get_leave_balance(employee_id)
        if employee_id else 0,
        "requests": own,
        "visible_requests": visible,
        "approvals": approvals,
        "pending_approval_count": len(approvals),
        "source": "Mock Workday connector (demo data)",
    }


def snapshot_leave_state() -> dict:
    """Deep-copy balances + requests (eval harness isolation)."""
    _load()
    return {
        "db": copy.deepcopy(_WORKDAY_DB),
        "requests": copy.deepcopy(_LEAVE_REQUESTS),
        "next_id": _LEAVE_NEXT_ID,
    }


def restore_leave_state(snapshot: dict) -> None:
    global _WORKDAY_DB, _LEAVE_REQUESTS, _LEAVE_NEXT_ID
    _WORKDAY_DB = copy.deepcopy(snapshot["db"])
    _LEAVE_REQUESTS = copy.deepcopy(snapshot["requests"])
    _LEAVE_NEXT_ID = snapshot["next_id"]
    _save()


def reset_leave_state() -> None:
    """Restore seeded demo balances/requests (tests + eval cases)."""
    global _WORKDAY_DB, _LEAVE_REQUESTS, _LEAVE_NEXT_ID
    _WORKDAY_DB = copy.deepcopy(_DEFAULT_WORKDAY_DB)
    _LEAVE_REQUESTS = copy.deepcopy(_SEED_LEAVE_REQUESTS)
    _LEAVE_NEXT_ID = 1001
    _save()


# Backwards-friendly alias.
reset_leave_requests = reset_leave_state


def _mock_get_employee(employee_id: str) -> dict:
    return copy.deepcopy(_WORKDAY_DB.get(employee_id, {}))


def _mock_get_leave_balance(employee_id: str) -> int:
    return _WORKDAY_DB.get(employee_id, {}).get("leave_balance", 0)


def _mock_apply_leave(employee_id: str, days: int) -> dict:
    emp = _WORKDAY_DB.get(employee_id)
    if not emp:
        return {"ok": False, "error": "employee not found"}
    if emp["leave_balance"] < days:
        return {"ok": False, "error": "insufficient balance"}
    emp["leave_balance"] -= days
    return {"ok": True, "remaining": emp["leave_balance"]}


# ---------------------------------------------------------------------------
# REAL MODE - OAuth 2.0 + Workday REST API
# ---------------------------------------------------------------------------
# Simple in-process token cache so we don't re-auth on every call.
_token_cache: dict[str, Any] = {"access_token": None, "expires_at": 0}


def _get_access_token() -> str:
    """
    Exchange the long-lived refresh token for a short-lived access token.
    Workday access tokens live ~1 hour; we cache and reuse until expiry.
    """
    import requests  # local import so mock mode doesn't need the dependency

    now = time.time()
    if _token_cache["access_token"] and _token_cache["expires_at"] > now + 30:
        return _token_cache["access_token"]

    token_url = f"https://{WORKDAY_HOST}/ccx/oauth2/{WORKDAY_TENANT}/token"
    resp = requests.post(
        token_url,
        data={
            "grant_type": "refresh_token",
            "refresh_token": WORKDAY_REFRESH_TOKEN,
        },
        auth=(WORKDAY_CLIENT_ID, WORKDAY_CLIENT_SECRET),
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()

    _token_cache["access_token"] = data["access_token"]
    _token_cache["expires_at"] = now + int(data.get("expires_in", 3600))
    return _token_cache["access_token"]


def _workday_get(path: str) -> dict:
    """GET {host}/ccx/api/v1/{tenant}{path} with a bearer token."""
    import requests

    url = f"https://{WORKDAY_HOST}/ccx/api/v1/{WORKDAY_TENANT}{path}"
    headers = {"Authorization": f"Bearer {_get_access_token()}"}
    resp = requests.get(url, headers=headers, timeout=15)
    resp.raise_for_status()
    return resp.json()


def _workday_post(path: str, payload: dict) -> dict:
    import requests

    url = f"https://{WORKDAY_HOST}/ccx/api/v1/{WORKDAY_TENANT}{path}"
    headers = {
        "Authorization": f"Bearer {_get_access_token()}",
        "Content-Type": "application/json",
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=15)
    resp.raise_for_status()
    return resp.json()


def _real_get_employee(employee_id: str) -> dict:
    """GET /workers/{id} - real Workday endpoint."""
    try:
        data = _workday_get(f"/workers/{employee_id}")
        return {
            "name":          data.get("descriptor"),
            "manager":       (data.get("manager") or {}).get("descriptor"),
            "leave_balance": data.get("timeOffBalance", 0),
            "hire_date":     data.get("hireDate"),
            "role":          (data.get("primaryJob") or {}).get("descriptor"),
        }
    except Exception as e:
        # Fail safe: log and return empty so the agent can degrade gracefully
        print(f"[workday] get_employee failed: {e}")
        return {}


def _real_get_leave_balance(employee_id: str) -> int:
    try:
        data = _workday_get(f"/workers/{employee_id}/timeOffBalances")
        # Workday returns a list of balance records; sum what's available.
        return sum(int(b.get("balance", 0)) for b in data.get("data", []))
    except Exception as e:
        print(f"[workday] get_leave_balance failed: {e}")
        return 0


def _real_apply_leave(employee_id: str, days: int) -> dict:
    """POST /workers/{id}/timeOffEntries - real Workday endpoint."""
    try:
        payload = {"units": days, "timeOffType": {"id": "Vacation"}}
        _workday_post(f"/workers/{employee_id}/timeOffEntries", payload)
        return {"ok": True, "remaining": _real_get_leave_balance(employee_id)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# PUBLIC INTERFACE - agents call these functions (leave workflow above
# is mock-mode; real mode would map it to Workday time-off APIs)
# ---------------------------------------------------------------------------
def get_employee(employee_id: str) -> dict:
    if WORKDAY_MODE == "real":
        return _real_get_employee(employee_id)
    _load()
    return _mock_get_employee(employee_id)


def get_leave_balance(employee_id: str) -> int:
    if WORKDAY_MODE == "real":
        return _real_get_leave_balance(employee_id)
    _load()
    return _mock_get_leave_balance(employee_id)


def apply_leave(employee_id: str, days: int) -> dict:
    if WORKDAY_MODE == "real":
        return _real_apply_leave(employee_id, days)
    _load()
    result = _mock_apply_leave(employee_id, days)
    if result.get("ok"):
        _save()
    return result
