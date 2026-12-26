"""Tests for the HR leave-request + manager-approval workflow.

Lifecycle under test:
  employee chat request -> eligibility tools (balance / holidays /
  team conflicts) -> pending request -> assigned-manager (or HR
  admin) approval -> mock Workday balance deducted exactly once.

Demo chain: Priya Sharma (E1001, employee, 14 days) -> Rahul Verma
(E1002, manager) -> Meera Patel (E2001, hr_admin). Teammate Jordan
Lee (E1003) has seeded approved leave 2027-01-12..14 for conflicts.
"""

import pytest
from fastapi.testclient import TestClient

import analytics_9
import workday_connector_6 as wd
from main_10 import app
from router_agent_8 import classify_intent, route
from tools_27 import ToolError, execute_tool

client = TestClient(app)

PRIYA = {"name": "Priya Sharma", "role": "employee", "employee_id": "E1001"}
RAHUL = {"name": "Rahul Verma", "role": "manager", "employee_id": "E1002"}
MEERA = {"name": "Meera Patel", "role": "hr_admin", "employee_id": "E2001"}
ALEX = {"name": "Alex Chen", "role": "legal_admin", "employee_id": "E3001"}

DEMO_START, DEMO_END = "2026-12-29", "2027-01-02"


@pytest.fixture(autouse=True)
def reset_state():
    wd.reset_leave_state()
    analytics_9.reset_log()
    yield
    wd.reset_leave_state()
    analytics_9.reset_log()


def auth_headers(username: str) -> dict:
    r = client.post(
        "/login",
        json={"username": username, "password": f"{username}123"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def submit_demo_request() -> dict:
    result = execute_tool(
        "submit_leave_request",
        employee_id="E1001",
        start_date=DEMO_START,
        end_date=DEMO_END,
    )
    assert result["created"] is True
    return result["request"]


# ---------------------------------------------------------------------------
# Eligibility math
# ---------------------------------------------------------------------------
def test_eligibility_demo_range_excludes_holiday_and_weekend():
    # Tue 2026-12-29 .. Sat 2027-01-02: Jan 1 is a company holiday,
    # Jan 2 is Saturday -> 3 business days, 14 -> 11 projected.
    result = execute_tool(
        "check_leave_eligibility",
        employee_id="E1001",
        start_date=DEMO_START,
        end_date=DEMO_END,
    )
    assert result["eligible"] is True
    assert result["business_days"] == 3
    assert result["weekend_days"] == 1
    assert result["holidays_in_range"] == [
        {"date": "2027-01-01", "name": "New Year's Day"}
    ]
    assert result["balance_before"] == 14
    assert result["projected_balance_after"] == 11
    assert result["manager_name"] == "Rahul Verma"
    assert result["conflicts"] == []
    # Pure check: nothing created, nothing deducted.
    assert wd.get_leave_balance("E1001") == 14
    assert wd.get_my_leave_requests("E1001") == []


def test_eligibility_insufficient_balance():
    result = wd.check_leave_eligibility(
        "E1001", "2027-02-01", "2027-03-05"
    )
    assert result["eligible"] is False
    assert result["business_days"] > 14
    assert any("Insufficient leave balance" in r for r in result["reasons"])


def test_eligibility_team_conflict_names_teammate():
    result = wd.check_leave_eligibility(
        "E1001", "2027-01-12", "2027-01-14"
    )
    assert result["eligible"] is False
    assert result["conflicts"][0]["employee_name"] == "Jordan Lee"
    assert result["conflicts"][0]["kind"] == "team_approved_leave"
    assert any("Team conflict" in r for r in result["reasons"])


def test_eligibility_weekend_only_and_bad_dates():
    weekend = wd.check_leave_eligibility(
        "E1001", "2027-01-02", "2027-01-03"  # Sat-Sun
    )
    assert weekend["eligible"] is False
    assert weekend["business_days"] == 0

    backwards = wd.check_leave_eligibility(
        "E1001", "2027-01-10", "2027-01-05"
    )
    assert backwards["eligible"] is False

    with pytest.raises(ToolError):
        execute_tool(
            "check_leave_eligibility",
            employee_id="E1001",
            start_date="29/12/2026",
            end_date=DEMO_END,
        )


def test_submit_ineligible_creates_nothing():
    result = execute_tool(
        "submit_leave_request",
        employee_id="E1001",
        start_date="2027-01-12",
        end_date="2027-01-14",
    )
    assert result["ok"] is False
    assert result["created"] is False
    assert result["request"] is None
    assert wd.get_my_leave_requests("E1001") == []


def test_duplicate_pending_overlap_blocked():
    submit_demo_request()
    again = wd.submit_leave_request("E1001", "2026-12-30", "2026-12-31")
    assert again["created"] is False
    assert any("pending leave request" in r for r in again["reasons"])


# ---------------------------------------------------------------------------
# Submit -> decide lifecycle
# ---------------------------------------------------------------------------
def test_submit_creates_pending_without_deducting():
    request = submit_demo_request()
    assert request["id"] == "LR-1001"
    assert request["status"] == "pending"
    assert request["manager_id"] == "E1002"
    assert request["business_days"] == 3
    assert request["balance_after"] is None
    assert request["audit_trail"][0]["event"] == "submitted"
    assert request["notifications"][0]["to"] == "Rahul Verma"
    assert wd.get_leave_balance("E1001") == 14


def test_manager_approve_deducts_exactly_once():
    request = submit_demo_request()
    decided = execute_tool(
        "decide_leave_request",
        request_id=request["id"],
        manager_id="E1002",
        decision="approve",
        decider_role="manager",
    )
    assert decided["ok"] is True
    assert decided["request"]["status"] == "approved"
    assert decided["request"]["decided_by"] == "Rahul Verma"
    assert decided["balance_after"] == 11
    assert wd.get_leave_balance("E1001") == 11

    # Idempotent: deciding again must not deduct a second time.
    again = execute_tool(
        "decide_leave_request",
        request_id=request["id"],
        manager_id="E1002",
        decision="approve",
        decider_role="manager",
    )
    assert again["already_decided"] is True
    assert wd.get_leave_balance("E1001") == 11


def test_reject_does_not_deduct():
    request = submit_demo_request()
    decided = wd.decide_leave_request(
        request["id"], "E1002", "reject", note="Coverage gap"
    )
    assert decided["request"]["status"] == "rejected"
    assert decided["request"]["decision_note"] == "Coverage gap"
    assert wd.get_leave_balance("E1001") == 14


def test_hr_admin_can_decide_but_others_cannot():
    request = submit_demo_request()
    with pytest.raises(PermissionError):
        wd.decide_leave_request(
            request["id"], "E3001", "approve", decider_role="legal_admin"
        )
    with pytest.raises(PermissionError):
        # The requester can never approve their own leave.
        wd.decide_leave_request(
            request["id"], "E1001", "approve", decider_role="employee"
        )
    decided = wd.decide_leave_request(
        request["id"], "E2001", "approve", decider_role="hr_admin"
    )
    assert decided["request"]["status"] == "approved"
    assert wd.get_leave_balance("E1001") == 11


def test_decide_unknown_request_and_bad_decision():
    with pytest.raises(LookupError):
        wd.decide_leave_request("LR-9999", "E1002", "approve")
    request = submit_demo_request()
    with pytest.raises(ToolError):
        execute_tool(
            "decide_leave_request",
            request_id=request["id"],
            manager_id="E1002",
            decision="maybe",
        )


def test_get_my_leave_requests_tool():
    submit_demo_request()
    result = execute_tool("get_my_leave_requests", employee_id="E1001")
    assert result["count"] == 1
    assert result["leave_balance_days"] == 14
    assert result["requests"][0]["status"] == "pending"


# ---------------------------------------------------------------------------
# Chat flow through the LangGraph router
# ---------------------------------------------------------------------------
def test_chat_leave_request_iso_dates_routes_hr_and_submits():
    assert classify_intent(
        "Request leave from 2026-12-29 to 2027-01-02"
    ) == "HR"
    result = route(
        "Request leave from 2026-12-29 to 2027-01-02", dict(PRIYA)
    )
    assert result["department"] == "HR"
    assert result["status"] == "ok"
    assert "LR-1001" in result["answer"]
    assert "pending approval" in result["answer"]
    assert "Rahul Verma" in result["answer"]
    assert result["tools_used"] == [
        "check_leave_eligibility", "submit_leave_request"
    ]
    trace_actions = [step["action"] for step in result["trace"]]
    assert "check_leave_eligibility" in trace_actions
    assert "submit_leave_request" in trace_actions
    # Analytics logged as a workflow event, not a plain chat.
    events = [e["event_type"] for e in analytics_9.recent(5)]
    assert "leave_request_submitted" in events


def test_chat_leave_request_month_name_dates():
    result = route(
        "Please book leave from Dec 29 to Jan 2", dict(PRIYA)
    )
    # Year inference depends on "today"; assert the flow submitted a
    # pending request or explained ineligibility, never guessed wrong.
    assert result["department"] == "HR"
    assert "check_leave_eligibility" in result["tools_used"]
    assert (
        "pending approval" in result["answer"]
        or "did not submit" in result["answer"]
    )


def test_chat_leave_request_conflict_not_submitted():
    result = route(
        "Request leave from 2027-01-12 to 2027-01-14", dict(PRIYA)
    )
    assert result["status"] == "ok"
    assert "did not submit" in result["answer"]
    assert "Jordan Lee" in result["answer"]
    assert result["tools_used"] == ["check_leave_eligibility"]
    assert wd.get_my_leave_requests("E1001") == []


def test_chat_leave_request_without_dates_asks_clarification():
    result = route("Request leave", dict(PRIYA))
    assert result["department"] == "HR"
    assert result["status"] == "ok"
    assert "exact dates" in result["answer"]
    assert "2026-12-29" in result["answer"]
    assert wd.get_my_leave_requests("E1001") == []


def test_chat_my_leave_requests_and_manager_decide():
    submit_demo_request()
    mine = route("What is the status of my leave requests?", dict(PRIYA))
    assert "LR-1001" in mine["answer"]
    assert "pending" in mine["answer"]

    decided = route("Approve leave request LR-1001", dict(RAHUL))
    assert decided["department"] == "HR"
    assert "approved" in decided["answer"]
    assert "11 day" in decided["answer"]
    assert wd.get_leave_balance("E1001") == 11


def test_chat_cross_employee_leave_still_denied():
    result = route(
        "Request leave for Rahul from 2026-12-29 to 2027-01-02",
        dict(PRIYA),
    )
    assert result["status"] == "denied"
    assert result["department"] == "SAFETY"
    assert wd.get_my_leave_requests("E1001") == []


# ---------------------------------------------------------------------------
# API visibility + authorization
# ---------------------------------------------------------------------------
def test_api_leave_visibility_by_role():
    submit_demo_request()

    priya = client.get("/leave/requests", headers=auth_headers("priya"))
    assert priya.status_code == 200
    assert priya.json()["leave_balance_days"] == 14
    assert [r["id"] for r in priya.json()["requests"]] == ["LR-1001"]
    assert priya.json()["approvals"] == []

    rahul = client.get("/leave/requests", headers=auth_headers("rahul"))
    assert [r["id"] for r in rahul.json()["approvals"]] == ["LR-1001"]

    meera = client.get("/leave/requests", headers=auth_headers("meera"))
    assert "LR-1001" in [r["id"] for r in meera.json()["approvals"]]

    # Legal admin sees only their own (none), never Priya's request.
    alex = client.get("/leave/requests", headers=auth_headers("alex"))
    assert alex.json()["requests"] == []
    assert alex.json()["approvals"] == []
    assert alex.json()["visible_requests"] == []


def test_api_balance_and_structured_submit():
    balance = client.get("/leave/balance", headers=auth_headers("priya"))
    assert balance.status_code == 200
    assert balance.json()["leave_balance_days"] == 14
    assert balance.json()["manager_name"] == "Rahul Verma"

    submitted = client.post(
        "/leave/requests",
        headers=auth_headers("priya"),
        json={"start_date": DEMO_START, "end_date": DEMO_END,
              "reason": "Family trip"},
    )
    assert submitted.status_code == 200
    assert submitted.json()["created"] is True
    assert submitted.json()["request"]["reason"] == "Family trip"

    conflict = client.post(
        "/leave/requests",
        headers=auth_headers("priya"),
        json={"start_date": "2027-01-12", "end_date": "2027-01-14"},
    )
    assert conflict.status_code == 200
    assert conflict.json()["created"] is False

    bad = client.post(
        "/leave/requests",
        headers=auth_headers("priya"),
        json={"start_date": "not-a-date", "end_date": DEMO_END},
    )
    assert bad.status_code == 422


def test_api_decide_authorization_and_idempotency():
    request = submit_demo_request()
    url = f"/leave/requests/{request['id']}/decide"

    # Employee (requester) and legal admin cannot decide.
    assert client.post(
        url, headers=auth_headers("priya"), json={"decision": "approve"}
    ).status_code == 403
    assert client.post(
        url, headers=auth_headers("alex"), json={"decision": "approve"}
    ).status_code == 403
    assert wd.get_leave_balance("E1001") == 14

    decided = client.post(
        url, headers=auth_headers("rahul"),
        json={"decision": "approve", "note": "Enjoy!"},
    )
    assert decided.status_code == 200
    assert decided.json()["request"]["status"] == "approved"
    assert decided.json()["balance_after"] == 11

    again = client.post(
        url, headers=auth_headers("rahul"), json={"decision": "approve"}
    )
    assert again.status_code == 200
    assert again.json()["already_decided"] is True
    assert wd.get_leave_balance("E1001") == 11

    missing = client.post(
        "/leave/requests/LR-9999/decide",
        headers=auth_headers("rahul"),
        json={"decision": "approve"},
    )
    assert missing.status_code == 404

    # Decision was logged as an analytics workflow event.
    events = [e["event_type"] for e in analytics_9.recent(10)]
    assert "leave_request_decided" in events
    assert "leave_request_decision_denied" in events


def test_api_leave_requires_auth():
    assert client.get("/leave/requests").status_code == 401
    assert client.get("/leave/balance").status_code == 401
    assert client.post(
        "/leave/requests/LR-1001/decide", json={"decision": "approve"}
    ).status_code == 401
