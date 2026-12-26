"""Chat is the only request-raising surface (Requests tab tracks).

Explicit help/request phrasing in Assistant chat creates routed REQ
records for HR/Legal/Automation/General; policy questions stay Q&A
and create nothing. Intake is allowed for roles that cannot query
that department's policy data (e.g. employee -> Legal).
"""

import pytest

import analytics_9
import approvals_23
import requests_40
import workday_connector_6 as wd
from requests_40 import list_my_requests, parse_chat_request
from router_agent_8 import route
from tasks_38 import list_tasks

PRIYA = {"name": "Priya Sharma", "role": "employee", "employee_id": "E1001"}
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


@pytest.mark.parametrize("query,request_type,department,routed_to", [
    ("I need HR help with benefits enrollment", "hr", "HR", "HR admin"),
    ("raise a legal request about contract review",
     "legal", "LEGAL", "Legal admin"),
    ("automation idea: automate invoice approvals",
     "automation", "AUTOMATION", "Admins"),
    ("general request: fix the coffee machine",
     "general", "GENERAL", "Admins"),
])
def test_chat_creates_routed_request(query, request_type, department,
                                     routed_to):
    result = route(query, PRIYA)
    assert result["department"] == department
    assert result["status"] == "ok"
    assert result["tools_used"] == ["create_routed_request"]
    assert "REQ-1001" in result["answer"]
    assert f"routed to {routed_to}" in result["answer"]
    assert "Requests tab" in result["answer"]
    mine = list_my_requests(PRIYA)["requests"]
    assert len(mine) == 1
    assert mine[0]["id"] == "REQ-1001"
    assert mine[0]["type"] == request_type
    assert mine[0]["status"] == "pending"
    assert mine[0]["source"] == "Assistant chat"
    # Trace shows intake node, guardrails still ran.
    nodes = [step["node"] for step in result["trace"]]
    assert nodes[:4] == ["pii_guard", "cross_employee_guard",
                         "classify_intent", "rbac_check"]
    assert "request_intake" in nodes


def test_chat_hr_request_reaches_hr_admin_tasks():
    route("I need HR help with benefits enrollment", PRIYA)
    tasks = list_tasks(MEERA)
    assert tasks["counts"]["request"] == 1
    assert "benefits enrollment" in tasks["tasks"][0]["title"]
    assert list_tasks(ALEX)["counts"]["request"] == 0


def test_chat_legal_request_reaches_legal_admin_tasks():
    # Employee cannot read Legal policy, but may raise a legal request.
    result = route("raise a legal request about contract review", PRIYA)
    assert result["status"] == "ok"
    assert list_tasks(ALEX)["counts"]["request"] == 1
    assert list_tasks(SAM)["counts"]["request"] == 0


@pytest.mark.parametrize("query", [
    "what is our benefits policy",
    "what benefits do I get",
    "Assess automating invoice approvals",
    "how many leave days do I have left",
])
def test_policy_questions_create_no_request(query):
    assert parse_chat_request(query) is None
    result = route(query, PRIYA)
    assert "create_routed_request" not in result["tools_used"]
    assert list_my_requests(PRIYA)["requests"] == []


def test_employee_legal_policy_still_rbac_denied():
    result = route("what is our nda policy", PRIYA)
    assert result["department"] == "LEGAL"
    assert result["status"] == "denied"
    assert list_my_requests(PRIYA)["requests"] == []


def test_chat_request_pii_masked_on_store():
    route("I need HR help with benefits, email priya@acme.com", PRIYA)
    mine = list_my_requests(PRIYA)["requests"]
    assert len(mine) == 1
    assert "priya@acme.com" not in mine[0]["title"]
    assert "priya@acme.com" not in mine[0]["details"]


def test_parse_chat_request_titles():
    assert parse_chat_request(
        "I need HR help with benefits enrollment")["title"] == \
        "benefits enrollment"
    assert parse_chat_request(
        "automation idea: automate invoice approvals")["title"] == \
        "automate invoice approvals"
    assert parse_chat_request("Request leave from 2026-12-29") is None
    assert parse_chat_request("I need access to SharePoint") is None
