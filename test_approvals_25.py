"""
test_approvals_25.py
--------------------
Tests for the human-in-the-loop approval workflow.
"""

import pytest
import approvals_23
from agents_7 import ITAgent


@pytest.fixture(autouse=True)
def reset_state():
    approvals_23.reset_approvals()
    yield
    approvals_23.reset_approvals()


# ---------------------------------------------------------------------------
# Approval store
# ---------------------------------------------------------------------------
class TestApprovalStore:

    def test_create_opens_a_pending_ticket(self):
        rec = approvals_23.create_approval(
            {"name": "Priya", "employee_id": "E1001"}, "Finance SharePoint"
        )
        assert rec["status"] == "pending"
        assert rec["resource"] == "Finance SharePoint"
        assert rec["id"].startswith("A")

    def test_ticket_ids_are_sequential(self):
        a = approvals_23.create_approval({"name": "A"}, "resource 1")
        b = approvals_23.create_approval({"name": "B"}, "resource 2")
        assert a["id"] != b["id"]

    def test_approve_updates_status_and_approver(self):
        rec = approvals_23.create_approval({"name": "Priya"}, "GitHub org")
        updated = approvals_23.decide(rec["id"], {"name": "Sam"}, approve=True)
        assert updated["status"] == "approved"
        assert updated["decided_by"] == "Sam"
        assert updated["decided_at"] is not None

    def test_reject_updates_status(self):
        rec = approvals_23.create_approval({"name": "Priya"}, "Prod DB")
        updated = approvals_23.decide(rec["id"], {"name": "Sam"}, approve=False)
        assert updated["status"] == "rejected"

    def test_decide_is_idempotent_for_already_decided(self):
        rec = approvals_23.create_approval({"name": "Priya"}, "resource")
        approvals_23.decide(rec["id"], {"name": "Sam"}, True)
        second = approvals_23.decide(rec["id"], {"name": "Sam"}, False)
        assert second["status"] == "approved"   # unchanged

    def test_decide_on_unknown_id_returns_none(self):
        assert approvals_23.decide("A9999", {"name": "Sam"}, True) is None

    def test_list_filters_by_status(self):
        a = approvals_23.create_approval({"name": "A"}, "r1")
        b = approvals_23.create_approval({"name": "B"}, "r2")
        approvals_23.decide(a["id"], {"name": "Sam"}, True)
        pending = approvals_23.list_approvals(status="pending")
        approved = approvals_23.list_approvals(status="approved")
        assert len(pending) == 1 and pending[0]["id"] == b["id"]
        assert len(approved) == 1 and approved[0]["id"] == a["id"]


# ---------------------------------------------------------------------------
# IT agent integration
# ---------------------------------------------------------------------------
class TestITAgentApprovalFlow:

    def test_access_request_creates_a_pending_ticket(self):
        agent = ITAgent()
        user = {"name": "Priya", "role": "employee", "employee_id": "E1001"}
        reply = agent.answer("I need access to the Finance SharePoint", user)
        assert "Ticket A" in reply
        assert "pending approval" in reply.lower()
        # Ticket should be in the store
        pending = approvals_23.list_approvals(status="pending")
        assert len(pending) == 1
        assert "Finance SharePoint" in pending[0]["resource"]

    def test_normal_it_query_still_uses_kb(self):
        agent = ITAgent()
        user = {"name": "Priya", "role": "employee", "employee_id": "E1001"}
        reply = agent.answer("how do I configure vpn", user)
        assert "GlobalProtect" in reply
        # No ticket created
        assert approvals_23.list_approvals() == []

    def test_it_admin_can_list_pending_approvals_via_chat(self):
        # Create a ticket as an employee
        approvals_23.create_approval(
            {"name": "Priya", "employee_id": "E1001"}, "Finance SharePoint"
        )
        # Admin asks via chat
        agent = ITAgent()
        admin = {"name": "Sam", "role": "it_admin", "employee_id": "E4001"}
        reply = agent.answer("show pending approval requests", admin)
        assert "1 pending request" in reply
        assert "Finance SharePoint" in reply

    @pytest.mark.parametrize(
        "query,resource,justification",
        [
            (
                "I need SharePoint access for the Q1 planning project",
                "SharePoint",
                "the Q1 planning project",
            ),
            ("I need access to SharePoint", "SharePoint", None),
            (
                "request access to Jira for sprint tracking",
                "Jira",
                "sprint tracking",
            ),
            ("can I get access to GitHub", "GitHub", None),
            (
                "can I get GitHub access for the migration",
                "GitHub",
                "the migration",
            ),
        ],
    )
    def test_access_request_phrasing_variants_create_tickets(
        self, query, resource, justification
    ):
        agent = ITAgent()
        user = {"name": "Priya", "role": "employee", "employee_id": "E1001"}
        reply = agent.answer(query, user)
        assert "Access request submitted" in reply
        assert "pending approval" in reply.lower()
        pending = approvals_23.list_approvals(status="pending")
        assert len(pending) == 1
        assert pending[0]["resource"] == resource
        if justification:
            assert justification in reply
            assert justification in pending[0]["details"]
        else:
            assert pending[0]["details"] is None

    @pytest.mark.parametrize(
        "query",
        [
            "what is SharePoint policy",
            "what is our SharePoint access policy",
            "how do I request access to SharePoint",
        ],
    )
    def test_access_policy_questions_create_no_ticket(self, query):
        agent = ITAgent()
        user = {"name": "Priya", "role": "employee", "employee_id": "E1001"}
        reply = agent.answer(query, user)
        assert "Access request submitted" not in reply
        assert approvals_23.list_approvals() == []
