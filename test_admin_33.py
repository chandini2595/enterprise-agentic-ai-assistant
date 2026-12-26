"""Admin-only monitoring + unanswered-request queue tests.

Admins (hr/legal/it_admin) see who did not get an answer and how
agents perform; employees and managers must not.
"""

import pytest
from fastapi.testclient import TestClient

import analytics_9
import auth_21
from main_10 import app
from rbac_4 import is_admin
from router_agent_8 import route

client = TestClient(app)

EMPLOYEE = {"name": "Priya Sharma", "role": "employee", "employee_id": "E1001"}
MANAGER = {"name": "Rahul Verma", "role": "manager", "employee_id": "E1002"}
ADMIN = {"name": "Sam Lee", "role": "it_admin", "employee_id": "E4001"}


@pytest.fixture(autouse=True)
def reset_state():
    analytics_9.reset_log()
    auth_21.reset_sessions()
    yield
    analytics_9.reset_log()
    auth_21.reset_sessions()


def auth_headers(username: str) -> dict:
    r = client.post(
        "/login",
        json={"username": username, "password": f"{username}123"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


# ---------------------------------------------------------------------------
# Admin definition + endpoint restrictions
# ---------------------------------------------------------------------------
def test_is_admin_roles():
    assert is_admin("hr_admin") and is_admin("legal_admin")
    assert is_admin("it_admin")
    assert not is_admin("employee")
    assert not is_admin("manager")  # manager is NOT an admin
    assert not is_admin(None)


@pytest.mark.parametrize("path", [
    "/analytics", "/eval", "/tools", "/integrations",
    "/admin/overview", "/admin/unanswered",
])
@pytest.mark.parametrize("username", ["priya", "rahul"])  # employee, manager
def test_monitoring_endpoints_forbidden_for_non_admins(path, username):
    r = client.get(path, headers=auth_headers(username))
    assert r.status_code == 403
    assert "Admin role required" in r.json()["detail"]


@pytest.mark.parametrize("path", [
    "/analytics", "/eval", "/tools", "/integrations",
    "/admin/overview", "/admin/unanswered",
])
def test_monitoring_endpoints_allowed_for_admin(path):
    r = client.get(path, headers=auth_headers("sam"))
    assert r.status_code == 200, r.text


def test_resolve_forbidden_for_non_admin():
    entry = analytics_9.log_request(
        EMPLOYEE, "HR", "no_answer", masked_query="policy?"
    )
    r = client.post(
        f"/admin/unanswered/{entry['id']}/resolve",
        headers=auth_headers("priya"),
        json={"note": "done"},
    )
    assert r.status_code == 403
    assert len(analytics_9.unanswered()) == 1  # still queued


# ---------------------------------------------------------------------------
# QA / MONITORING chat RBAC
# ---------------------------------------------------------------------------
def test_qa_monitoring_denied_for_employee_and_manager():
    for user in (EMPLOYEE, MANAGER):
        for query, dept in [
            ("Run evaluation", "QA"),
            ("Show adoption metrics", "MONITORING"),
        ]:
            result = route(query, dict(user))
            assert result["department"] == dept
            assert result["status"] == "denied"


def test_qa_monitoring_allowed_for_admin():
    qa = route("Run evaluation", dict(ADMIN))
    assert qa["department"] == "QA" and qa["status"] == "ok"
    monitoring = route("Show adoption metrics", dict(ADMIN))
    assert monitoring["department"] == "MONITORING"
    assert monitoring["status"] == "ok"


def test_automation_still_open_to_employee():
    result = route("Assess automating invoice approvals", dict(EMPLOYEE))
    assert result["department"] == "AUTOMATION"
    assert result["status"] == "ok"


# ---------------------------------------------------------------------------
# Unanswered logging: denied / no-answer / low-confidence
# ---------------------------------------------------------------------------
def test_denied_request_queued_with_reason():
    result = route("What is Rahul's salary?", dict(EMPLOYEE))
    assert result["status"] == "denied"
    queue = analytics_9.unanswered()
    assert len(queue) == 1
    entry = queue[0]
    assert entry["user"] == "Priya Sharma"
    assert entry["employee_id"] == "E1001"
    assert entry["status"] == "denied"
    assert entry["reason"]
    assert entry["resolved"] is False


def test_no_answer_fallback_queued():
    result = route("what is our policy", dict(EMPLOYEE))
    assert result["status"] == "no_answer"
    queue = analytics_9.unanswered(status_filter="no_answer")
    assert len(queue) == 1
    assert "no matching policy" in queue[0]["reason"]


def test_low_confidence_queued():
    # HR/LEGAL/IT keywords tie -> confidence 0.33 < 0.34 threshold,
    # but the HR agent still answers (payroll), so low_confidence.
    result = route(
        "leave payroll nda contract vpn password", dict(EMPLOYEE)
    )
    assert result["status"] == "low_confidence"
    assert result["confidence"] < 0.34
    queue = analytics_9.unanswered(status_filter="low_confidence")
    assert len(queue) == 1
    assert "confidence" in queue[0]["reason"]


def test_ok_request_not_queued():
    result = route("how many leave days do I have", dict(EMPLOYEE))
    assert result["status"] == "ok"
    assert analytics_9.unanswered() == []
    assert analytics_9.summary()["unanswered_count"] == 0


def test_masked_query_stored_never_raw_pii():
    route(
        "what is Rahul's salary, email me at priya@acme.com "
        "or 408-555-1234, ssn 123-45-6789",
        dict(EMPLOYEE),
    )
    queue = analytics_9.unanswered()
    assert queue, "denied request should be queued"
    stored = queue[0]["masked_query"]
    assert "priya@acme.com" not in stored
    assert "408-555-1234" not in stored
    assert "123-45-6789" not in stored


def test_unanswered_filters_and_newest_first():
    analytics_9.log_request(EMPLOYEE, "HR", "no_answer", masked_query="a")
    analytics_9.log_request(EMPLOYEE, "IT", "denied", masked_query="b")
    analytics_9.log_request(EMPLOYEE, "HR", "denied", masked_query="c")
    queue = analytics_9.unanswered()
    assert [e["masked_query"] for e in queue] == ["c", "b", "a"]
    assert len(analytics_9.unanswered(department="hr")) == 2
    assert len(analytics_9.unanswered(status_filter="denied")) == 2


# ---------------------------------------------------------------------------
# Resolve flow + overview/performance
# ---------------------------------------------------------------------------
def test_resolve_flow_removes_from_queue():
    route("what is our policy", dict(EMPLOYEE))
    headers = auth_headers("sam")

    r = client.get("/admin/unanswered", headers=headers)
    assert r.status_code == 200
    queue = r.json()["unanswered"]
    assert r.json()["count"] == 1
    entry_id = queue[0]["id"]
    assert queue[0]["user"] == "Priya Sharma"

    r = client.post(
        f"/admin/unanswered/{entry_id}/resolve",
        headers=headers,
        json={"note": "Emailed Priya the policy link"},
    )
    assert r.status_code == 200
    resolved = r.json()["resolved"]
    assert resolved["resolved"] is True
    assert resolved["resolved_by"] == "Sam Lee"
    assert resolved["resolved_at"]
    assert resolved["resolution_note"] == "Emailed Priya the policy link"
    assert r.json()["unanswered_count"] == 0
    assert client.get(
        "/admin/unanswered", headers=headers
    ).json()["count"] == 0


def test_resolve_unknown_entry_404():
    r = client.post(
        "/admin/unanswered/999999/resolve",
        headers=auth_headers("sam"),
        json={},
    )
    assert r.status_code == 404


def test_agent_performance_shape_and_rates():
    route("how many leave days do I have", dict(EMPLOYEE))      # HR ok
    route("what is our policy", dict(EMPLOYEE))                  # HR no_answer
    route("how do I configure vpn", dict(EMPLOYEE))              # IT ok

    perf = analytics_9.agent_performance()
    assert perf["HR"]["requests"] == 2
    assert perf["HR"]["ok"] == 1
    assert perf["HR"]["no_answer"] == 1
    assert perf["HR"]["success_rate"] == 0.5
    assert perf["HR"]["avg_latency_ms"] is not None
    assert perf["HR"]["p95_latency_ms"] is not None
    assert perf["IT"]["success_rate"] == 1.0

    r = client.get("/admin/overview", headers=auth_headers("meera"))
    assert r.status_code == 200
    data = r.json()
    assert data["unanswered_count"] == 1
    assert data["summary"]["total_requests"] == 3
    assert data["summary"]["unanswered_count"] == 1
    assert "HR" in data["agent_performance"]


def test_summary_backward_compatible_keys():
    analytics_9.log_request(EMPLOYEE, "HR", "ok")
    s = analytics_9.summary()
    for key in ("total_requests", "by_department", "by_status",
                "estimated_minutes_saved", "unanswered_count"):
        assert key in s
