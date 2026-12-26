"""Tests for the manager/admin Tasks tab aggregation API.

The task inbox is a notification surface over existing stores:
leave approvals (assigned manager / HR admin), IT access approvals,
and admin unanswered follow-ups. Employees get an empty list.
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import analytics_9
import approvals_23
import requests_40
import workday_connector_6 as wd
from main_10 import app
from tasks_38 import can_view_tasks, list_tasks
from tools_27 import execute_tool

client = TestClient(app)

PRIYA = {"name": "Priya Sharma", "role": "employee", "employee_id": "E1001"}
RAHUL = {"name": "Rahul Verma", "role": "manager", "employee_id": "E1002"}
MEERA = {"name": "Meera Patel", "role": "hr_admin", "employee_id": "E2001"}
ALEX = {"name": "Alex Chen", "role": "legal_admin", "employee_id": "E3001"}
SAM = {"name": "Sam Lee", "role": "it_admin", "employee_id": "E4001"}


@pytest.fixture(autouse=True)
def reset_state():
    wd.reset_leave_state()
    analytics_9.reset_log()
    approvals_23.reset_approvals()
    requests_40.reset_requests_state()
    yield
    wd.reset_leave_state()
    analytics_9.reset_log()
    approvals_23.reset_approvals()
    requests_40.reset_requests_state()


def auth_headers(username: str) -> dict:
    r = client.post(
        "/login",
        json={"username": username, "password": f"{username}123"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def submit_priya_leave() -> dict:
    result = execute_tool(
        "submit_leave_request",
        employee_id="E1001",
        start_date="2026-12-29",
        end_date="2027-01-02",
    )
    assert result["created"] is True
    return result["request"]


def seed_access_ticket() -> dict:
    return approvals_23.create_approval(PRIYA, "SharePoint")


def seed_follow_up(status="denied", department="SAFETY") -> dict:
    return analytics_9.log_request(
        PRIYA,
        department,
        status=status,
        masked_query="What is another employee's salary?",
        reason="Cross-employee personal-data request blocked.",
    )


def test_manager_sees_assigned_leave_task_with_action_endpoints():
    request = submit_priya_leave()

    result = list_tasks(RAHUL, today=date(2026, 12, 25))

    assert result["can_view_tasks"] is True
    assert result["counts"] == {
        "total": 1, "leave": 1, "access": 0, "request": 0, "follow_up": 0,
    }
    task = result["tasks"][0]
    assert task["id"] == f"leave:{request['id']}"
    assert task["source_id"] == request["id"]
    assert task["type"] == "leave_approval"
    assert task["title"] == "Leave approval: Priya Sharma"
    assert task["requester"] == "Priya Sharma"
    assert task["priority"] == "high"  # starts in 4 days
    assert task["starts_in_days"] == 4
    assert "3 business day(s)" in task["subtitle"]
    assert "14 → 11" in task["detail"]
    assert [a["action"] for a in task["actions"]] == ["approve", "reject"]
    assert task["actions"][0]["endpoint"] == (
        f"/leave/requests/{request['id']}/decide"
    )


def test_employee_gets_empty_tasks_and_no_tab_role():
    submit_priya_leave()
    seed_access_ticket()
    seed_follow_up()

    assert can_view_tasks(PRIYA) is False
    result = list_tasks(PRIYA)
    assert result["tasks"] == []
    assert result["counts"]["total"] == 0
    assert result["can_view_tasks"] is False

    r = client.get("/tasks", headers=auth_headers("priya"))
    assert r.status_code == 200
    assert r.json()["tasks"] == []


def test_hr_admin_sees_all_leave_and_follow_ups_not_access():
    submit_priya_leave()
    seed_access_ticket()
    seed_follow_up(status="no_answer", department="HR")

    result = list_tasks(MEERA, today=date(2026, 12, 25))

    assert result["counts"] == {
        "total": 2, "leave": 1, "access": 0, "request": 0, "follow_up": 1,
    }
    assert {t["type"] for t in result["tasks"]} == {
        "leave_approval", "follow_up",
    }


def test_it_admin_sees_access_and_follow_up_tasks():
    submit_priya_leave()
    ticket = seed_access_ticket()
    seed_follow_up()

    result = list_tasks(SAM)

    assert result["counts"] == {
        "total": 2, "leave": 0, "access": 1, "request": 0, "follow_up": 1,
    }
    access = next(t for t in result["tasks"] if t["type"] == "access_approval")
    assert access["source_id"] == ticket["id"]
    assert access["title"] == "Access approval: SharePoint"
    assert access["actions"][0]["endpoint"] == f"/approvals/{ticket['id']}"
    assert access["actions"][0]["body"] == {"approve": True}


def test_legal_admin_sees_follow_ups_only_and_manager_no_follow_ups():
    submit_priya_leave()
    seed_access_ticket()
    seed_follow_up()

    legal = list_tasks(ALEX)
    assert legal["counts"] == {
        "total": 1, "leave": 0, "access": 0, "request": 0, "follow_up": 1,
    }

    manager = list_tasks(RAHUL, today=date(2026, 12, 25))
    assert manager["counts"]["follow_up"] == 0
    assert manager["counts"]["access"] == 0


def test_priority_and_sorting_high_then_newest():
    seed_follow_up(status="no_answer", department="HR")
    seed_follow_up(status="denied", department="SAFETY")
    seed_access_ticket()

    result = list_tasks(SAM)

    # Denied/safety follow-up is high priority and sorts first even
    # though the access ticket was created after it.
    assert result["tasks"][0]["type"] == "follow_up"
    assert result["tasks"][0]["priority"] == "high"
    assert result["tasks"][0]["status"] == "denied"


def test_leave_starting_later_is_normal_priority():
    start = date(2027, 2, 1)
    end = start + timedelta(days=1)
    result = execute_tool(
        "submit_leave_request",
        employee_id="E1001",
        start_date=start.isoformat(),
        end_date=end.isoformat(),
    )
    assert result["created"] is True

    tasks = list_tasks(RAHUL, today=date(2026, 12, 25))["tasks"]
    assert tasks[0]["priority"] == "normal"
    assert tasks[0]["starts_in_days"] > 7


def test_deciding_leave_via_existing_endpoint_removes_task():
    request = submit_priya_leave()
    headers = auth_headers("rahul")

    before = client.get("/tasks", headers=headers)
    assert before.status_code == 200
    assert before.json()["counts"]["leave"] == 1

    decided = client.post(
        f"/leave/requests/{request['id']}/decide",
        json={"decision": "approve"},
        headers=headers,
    )
    assert decided.status_code == 200, decided.text

    after = client.get("/tasks", headers=headers)
    assert after.json()["counts"]["total"] == 0
    assert after.json()["tasks"] == []


def test_access_and_follow_up_actions_remove_tasks():
    ticket = seed_access_ticket()
    entry = seed_follow_up()
    headers = auth_headers("sam")

    assert client.get("/tasks", headers=headers).json()["counts"] == {
        "total": 2, "leave": 0, "access": 1, "request": 0, "follow_up": 1,
    }

    decided = client.post(
        f"/approvals/{ticket['id']}", json={"approve": True}, headers=headers
    )
    assert decided.status_code == 200, decided.text
    resolved = client.post(
        f"/admin/unanswered/{entry['id']}/resolve",
        json={"note": "Followed up from Tasks tab"},
        headers=headers,
    )
    assert resolved.status_code == 200, resolved.text

    assert client.get("/tasks", headers=headers).json()["counts"]["total"] == 0


def test_tasks_endpoint_requires_auth():
    assert client.get("/tasks").status_code == 401
