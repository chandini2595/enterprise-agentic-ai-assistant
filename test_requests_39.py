"""Tests for the universal Requests tab + employee notifications.

Anyone can raise a request. Leave and IT access delegate to their
governed approval workflows; HR/Legal/Automation/General requests
route to admin Tasks. Decisions notify the requester in-app.
"""

import pytest
from fastapi.testclient import TestClient

import analytics_9
import approvals_23
import requests_40
import workday_connector_6 as wd
from main_10 import app
from requests_40 import (
    create_universal_request,
    decide_generic_request,
    list_my_requests,
    list_notifications,
)
from tasks_38 import list_tasks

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


def raise_request(username: str, payload: dict):
    return client.post(
        "/requests", json=payload, headers=auth_headers(username)
    )


def test_leave_request_delegates_to_manager_workflow():
    r = raise_request("priya", {
        "type": "leave",
        "title": "Annual leave",
        "details": "Family trip",
        "start_date": "2026-12-29",
        "end_date": "2027-01-02",
    })

    assert r.status_code == 200, r.text
    data = r.json()
    assert data["created"] is True
    assert data["request"]["id"] == "LR-1001"
    assert data["request"]["type"] == "leave"
    assert data["request"]["status"] == "pending"
    assert data["request"]["routed_to"] == "Assigned manager / HR admin"
    assert list_tasks(RAHUL)["counts"]["leave"] == 1


def test_ineligible_leave_creates_nothing_and_explains():
    r = raise_request("priya", {
        "type": "leave",
        "start_date": "2027-01-12",
        "end_date": "2027-01-14",
    })

    assert r.status_code == 200, r.text
    data = r.json()
    assert data["created"] is False
    assert data["request"] is None
    assert any("Team conflict" in reason for reason in data["reasons"])
    assert list_my_requests(PRIYA)["count"] == 0


def test_it_access_delegates_to_it_admin_task():
    r = raise_request("priya", {
        "type": "it_access",
        "title": "SharePoint",
        "details": "Need project documents for onboarding.",
    })

    assert r.status_code == 200, r.text
    data = r.json()
    assert data["created"] is True
    assert data["request"]["type"] == "it_access"
    assert data["request"]["status"] == "pending"
    assert data["request"]["routed_roles"] == ["it_admin"]

    sam_tasks = list_tasks(SAM)
    assert sam_tasks["counts"]["access"] == 1
    assert sam_tasks["tasks"][0]["source_id"] == data["request"]["id"]
    assert list_tasks(MEERA)["counts"]["access"] == 0


@pytest.mark.parametrize(
    ("request_type", "routed_admin", "other_admin"),
    [
        ("hr", MEERA, ALEX),
        ("legal", ALEX, MEERA),
        ("automation", SAM, None),
        ("general", ALEX, None),
    ],
)
def test_generic_types_route_to_responsible_admin_tasks(
    request_type, routed_admin, other_admin
):
    result = create_universal_request(
        PRIYA,
        request_type=request_type,
        title=f"{request_type} help",
        details="Please help with this request.",
    )

    assert result["created"] is True
    req = result["request"]
    assert req["id"].startswith("REQ-")
    assert req["status"] == "pending"

    routed = list_tasks(routed_admin)
    assert routed["counts"]["request"] == 1
    task = next(t for t in routed["tasks"] if t["type"] == "generic_request")
    assert task["source_id"] == req["id"]
    assert [a["action"] for a in task["actions"]] == [
        "approve", "complete", "reject",
    ]
    assert task["actions"][0]["endpoint"] == f"/requests/{req['id']}/decide"

    if other_admin is not None:
        assert list_tasks(other_admin)["counts"]["request"] == 0
    # Managers do not receive generic admin requests.
    assert list_tasks(RAHUL)["counts"]["request"] == 0


def test_generic_details_are_pii_masked_on_store():
    result = create_universal_request(
        PRIYA,
        request_type="hr",
        title="Update contact priya@acme.com",
        details="Call 555-123-4567 or email priya@acme.com.",
    )

    req = result["request"]
    assert "priya@acme.com" not in req["title"]
    assert "priya@acme.com" not in req["details"]
    assert "555-123-4567" not in req["details"]
    assert "[EMAIL]" in req["details"]
    assert "[PHONE]" in req["details"]


def test_my_requests_aggregates_types_and_scopes_to_caller():
    raise_request("priya", {
        "type": "leave",
        "start_date": "2026-12-29",
        "end_date": "2027-01-02",
    })
    raise_request("priya", {
        "type": "it_access", "title": "SharePoint", "details": "Docs",
    })
    raise_request("priya", {
        "type": "general", "title": "Office question", "details": "Help",
    })
    raise_request("rahul", {
        "type": "general", "title": "Manager question", "details": "Help",
    })

    mine = client.get("/requests/mine", headers=auth_headers("priya"))
    assert mine.status_code == 200, mine.text
    data = mine.json()
    assert data["count"] == 3
    assert {r["type"] for r in data["requests"]} == {
        "leave", "it_access", "general",
    }
    assert all(r["requester_id"] == "E1001" for r in data["requests"])
    assert data["counts"] == {"pending": 3}

    rahul = client.get("/requests/mine", headers=auth_headers("rahul"))
    assert rahul.json()["count"] == 1
    assert rahul.json()["requests"][0]["title"] == "Manager question"


def test_generic_decide_role_checks_self_decision_and_notification():
    created = create_universal_request(
        PRIYA,
        request_type="hr",
        title="Benefits question",
        details="When does enrollment close?",
    )["request"]

    # Wrong admin and employee cannot decide.
    for username in ("alex", "priya", "rahul"):
        r = client.post(
            f"/requests/{created['id']}/decide",
            json={"decision": "complete", "note": "Answered"},
            headers=auth_headers(username),
        )
        assert r.status_code == 403, (username, r.text)

    decided = client.post(
        f"/requests/{created['id']}/decide",
        json={"decision": "complete", "note": "Enrollment closes Friday."},
        headers=auth_headers("meera"),
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["request"]["status"] == "resolved"
    assert list_tasks(MEERA)["counts"]["request"] == 0

    notes = list_notifications(PRIYA)
    assert notes["unread_count"] == 1
    assert "resolved" in notes["notifications"][0]["title"]
    assert "Enrollment closes Friday" in notes["notifications"][0]["detail"]

    # Idempotent re-decide does not notify twice.
    again = decide_generic_request(created["id"], MEERA, "reject")
    assert again["already_decided"] is True
    assert list_notifications(PRIYA)["unread_count"] == 1

    # An admin cannot decide their own generic request.
    own = create_universal_request(
        MEERA,
        request_type="general",
        title="Admin question",
        details="Needs another admin",
    )["request"]
    assert own["id"] not in {
        t["source_id"] for t in list_tasks(MEERA)["tasks"]
    }
    r = client.post(
        f"/requests/{own['id']}/decide",
        json={"decision": "approve"},
        headers=auth_headers("meera"),
    )
    assert r.status_code == 403
    # Another routed admin can decide it.
    r = client.post(
        f"/requests/{own['id']}/decide",
        json={"decision": "approve"},
        headers=auth_headers("alex"),
    )
    assert r.status_code == 200, r.text
    assert list_notifications(MEERA)["unread_count"] == 1


def test_leave_approve_and_reject_notify_employee_once():
    created = raise_request("priya", {
        "type": "leave",
        "start_date": "2026-12-29",
        "end_date": "2027-01-02",
    }).json()["request"]

    decided = client.post(
        f"/leave/requests/{created['id']}/decide",
        json={"decision": "approve", "note": "Enjoy"},
        headers=auth_headers("rahul"),
    )
    assert decided.status_code == 200, decided.text

    notes = client.get("/notifications", headers=auth_headers("priya"))
    assert notes.status_code == 200
    assert notes.json()["unread_count"] == 1
    note = notes.json()["notifications"][0]
    assert note["title"] == f"Leave request {created['id']} approved"
    assert "balance after decision: 11" in note["detail"]

    # Re-deciding through Tasks/API is idempotent: no second toast.
    client.post(
        f"/leave/requests/{created['id']}/decide",
        json={"decision": "reject"},
        headers=auth_headers("rahul"),
    )
    assert list_notifications(PRIYA)["unread_count"] == 1

    # A rejected request notifies too.
    wd.reset_leave_state()
    requests_40.reset_requests_state()
    created = raise_request("priya", {
        "type": "leave",
        "start_date": "2026-12-29",
        "end_date": "2027-01-02",
    }).json()["request"]
    client.post(
        f"/leave/requests/{created['id']}/decide",
        json={"decision": "reject", "note": "Coverage needed"},
        headers=auth_headers("rahul"),
    )
    note = list_notifications(PRIYA)["notifications"][0]
    assert note["status"] == "rejected"
    assert "Coverage needed" in note["detail"]


def test_access_decision_notifies_employee_and_mark_read_scopes():
    created = raise_request("priya", {
        "type": "it_access",
        "title": "SharePoint",
        "details": "Project docs",
    }).json()["request"]

    decided = client.post(
        f"/approvals/{created['id']}",
        json={"approve": True},
        headers=auth_headers("sam"),
    )
    assert decided.status_code == 200, decided.text
    assert list_notifications(PRIYA)["unread_count"] == 1
    assert "approved" in list_notifications(PRIYA)["notifications"][0]["title"]

    # Another user marking read cannot clear Priya's notification.
    client.post("/notifications/read", json={}, headers=auth_headers("rahul"))
    assert list_notifications(PRIYA)["unread_count"] == 1

    read = client.post(
        "/notifications/read", json={}, headers=auth_headers("priya")
    )
    assert read.status_code == 200, read.text
    assert read.json()["marked_read"] == 1
    assert read.json()["unread_count"] == 0
    assert read.json()["notifications"][0]["unread"] is False


def test_request_validation_and_auth():
    assert client.post("/requests", json={"type": "general"}).status_code == 401
    assert client.get("/requests/mine").status_code == 401
    assert client.get("/notifications").status_code == 401
    assert client.post("/notifications/read", json={}).status_code == 401

    headers = auth_headers("priya")
    bad_type = client.post(
        "/requests",
        json={"type": "finance", "title": "x", "details": "y"},
        headers=headers,
    )
    assert bad_type.status_code == 422

    missing_dates = client.post(
        "/requests", json={"type": "leave"}, headers=headers
    )
    assert missing_dates.status_code == 422

    missing_title = client.post(
        "/requests",
        json={"type": "hr", "details": "help"},
        headers=headers,
    )
    assert missing_title.status_code == 422

    unknown = client.post(
        "/requests/REQ-9999/decide",
        json={"decision": "approve"},
        headers=auth_headers("meera"),
    )
    assert unknown.status_code == 404


def test_requests_tab_and_notification_ui_present():
    html = client.get("/").text
    for marker in (
        'id="navRequests"',
        'data-tab="requests"',
        'id="tabRequests"',
        'id="requestForm"',
        'id="requestType"',
        'id="myRequestsList"',
        'id="notificationBell"',
        'id="notificationsBadge"',
        'id="notificationsList"',
        "/requests/mine",
        "/notifications/read",
    ):
        assert marker in html
