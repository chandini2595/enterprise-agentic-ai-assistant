"""
test_knowledge_15.py
--------------------
Tests for the knowledge base search and the Workday connector (mock mode).

Interview talking point:
"These tests cover the 'data plane' of the agents. The KB tests prove
the keyword search finds the right snippet; the Workday tests prove the
connector interface behaves correctly in mock mode, which is the same
interface the real OAuth 2.0 connector implements."
"""

import pytest
from knowledge_base_2 import search_kb
import workday_connector_6 as wd


# ---------------------------------------------------------------------------
# Knowledge base search
# ---------------------------------------------------------------------------
class TestKnowledgeBase:

    def test_hr_leave_policy_is_found(self):
        result = search_kb("HR", "what is the leave policy?")
        assert "20 paid leaves" in result

    def test_legal_nda_is_found(self):
        result = search_kb("LEGAL", "tell me about our nda")
        assert "NDA" in result

    def test_it_vpn_is_found(self):
        result = search_kb("IT", "how do I set up vpn?")
        assert "GlobalProtect" in result

    def test_unknown_query_returns_none(self):
        assert search_kb("HR", "do we have a nap room") is None

    def test_unknown_department_returns_none(self):
        assert search_kb("FINANCE", "salary") is None


# ---------------------------------------------------------------------------
# Workday connector (mock mode)
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def reset_workday_state():
    """Reset the mock Workday DB before each test so they don't bleed into
    each other."""
    wd._WORKDAY_DB["E1001"]["leave_balance"] = 14
    wd._WORKDAY_DB["E1002"]["leave_balance"] = 7
    yield


class TestWorkdayConnectorMock:

    def test_get_employee_returns_record_for_known_id(self):
        emp = wd.get_employee("E1001")
        assert emp["name"] == "Priya Sharma"
        assert emp["leave_balance"] == 14

    def test_get_employee_returns_empty_for_unknown_id(self):
        assert wd.get_employee("E9999") == {}

    def test_get_leave_balance_returns_current_value(self):
        assert wd.get_leave_balance("E1002") == 7

    def test_apply_leave_decrements_balance_on_success(self):
        result = wd.apply_leave("E1001", 3)
        assert result["ok"] is True
        assert result["remaining"] == 11

    def test_apply_leave_fails_when_balance_insufficient(self):
        result = wd.apply_leave("E1001", 100)
        assert result["ok"] is False
        assert "insufficient" in result["error"]

    def test_apply_leave_fails_for_unknown_employee(self):
        result = wd.apply_leave("E9999", 1)
        assert result["ok"] is False
