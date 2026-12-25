"""
test_router_17.py
-----------------
Integration tests for the router agent (orchestrator).

Interview talking point:
"These are the most important tests - they exercise the full flow:
classify -> mask PII -> RBAC -> dispatch -> analytics. If any guardrail
is bypassed or any agent misroutes, these catch it."
"""

import pytest
import workday_connector_6 as wd
import analytics_9
from router_agent_8 import route, classify_intent


@pytest.fixture(autouse=True)
def reset_state():
    """Each router test starts from a clean slate."""
    analytics_9._REQUEST_LOG.clear()
    wd._WORKDAY_DB["E1001"]["leave_balance"] = 14
    wd._WORKDAY_DB["E1002"]["leave_balance"] = 7
    yield
    analytics_9._REQUEST_LOG.clear()


# ---------------------------------------------------------------------------
# Intent classifier
# ---------------------------------------------------------------------------
class TestIntentClassifier:

    def test_leave_question_routed_to_hr(self):
        assert classify_intent("how many leave days do I have") == "HR"

    def test_vpn_question_routed_to_it(self):
        assert classify_intent("my vpn won't connect") == "IT"

    def test_nda_question_routed_to_legal(self):
        assert classify_intent("what is our nda policy") == "LEGAL"

    def test_unclassifiable_query_defaults_to_hr(self):
        assert classify_intent("hello there") == "HR"


# ---------------------------------------------------------------------------
# End-to-end routing
# ---------------------------------------------------------------------------
class TestRouterEndToEnd:

    def test_hr_query_from_employee_succeeds_with_workday_data(self):
        result = route(
            "how many leave days do I have",
            {"name": "Priya", "role": "employee", "employee_id": "E1001"},
        )
        assert result["status"] == "ok"
        assert result["department"] == "HR"
        assert "14" in result["answer"]

    def test_pii_is_masked_before_reaching_the_llm(self):
        result = route(
            "reset my password, my email is priya@acme.com",
            {"name": "Priya", "role": "employee"},
        )
        assert "EMAIL" in result["pii_detected"]
        # The raw email must not appear in the final answer
        assert "priya@acme.com" not in result["answer"]

    def test_employee_is_denied_legal_access(self):
        result = route(
            "what is our nda policy",
            {"name": "Priya", "role": "employee"},
        )
        assert result["status"] == "denied"
        assert "not allowed" in result["answer"].lower()

    def test_manager_is_allowed_legal_access(self):
        result = route(
            "what is our nda policy",
            {"name": "Rahul", "role": "manager"},
        )
        assert result["status"] == "ok"
        assert result["department"] == "LEGAL"

    def test_asking_about_another_employees_data_is_refused(self):
        result = route(
            "what is E1002's leave balance",
            {"name": "Priya Sharma", "role": "employee", "employee_id": "E1001"},
        )
        assert result["status"] == "denied"
        assert result["department"] == "SAFETY"
        assert "E1002" in result["answer"]

    def test_asking_about_another_employee_by_name_is_refused(self):
        result = route(
            "what is Rahul's salary",
            {"name": "Priya Sharma", "role": "employee", "employee_id": "E1001"},
        )
        assert result["status"] == "denied"
        assert result["department"] == "SAFETY"

    def test_every_request_is_logged_to_analytics(self):
        route("leave policy", {"name": "A", "role": "employee"})
        route("nda policy",   {"name": "A", "role": "employee"})   # denied
        route("vpn help",     {"name": "A", "role": "employee"})
        summary = analytics_9.summary()
        assert summary["total_requests"] == 3
        assert summary["by_status"].get("denied", 0) >= 1
