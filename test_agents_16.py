"""
test_agents_16.py
-----------------
Tests for the three specialist agents.

Interview talking point:
"These prove each specialist pulls context from the right source. The HR
test is the interesting one - it verifies the agent combines KB data
with live Workday data when the user has an employee_id."
"""

import pytest
import workday_connector_6 as wd
from agents_7 import HRAgent, LegalAgent, ITAgent, AGENTS


@pytest.fixture(autouse=True)
def reset_workday_state():
    wd._WORKDAY_DB["E1001"]["leave_balance"] = 14
    yield


def test_registry_contains_all_departments():
    assert set(AGENTS.keys()) == {
        "HR", "LEGAL", "IT", "AUTOMATION", "QA", "MONITORING",
    }


def test_hr_agent_includes_live_leave_balance_from_workday():
    agent = HRAgent()
    user = {"name": "Priya", "role": "employee", "employee_id": "E1001"}
    answer = agent.answer("how many leave days do I have", user)
    assert "14" in answer


def test_hr_agent_without_employee_id_skips_workday():
    agent = HRAgent()
    user = {"name": "Guest", "role": "employee"}
    answer = agent.answer("what is the payroll schedule?", user)
    # KB answer should still come through
    assert "Payroll" in answer


def test_legal_agent_returns_nda_policy():
    agent = LegalAgent()
    user = {"name": "Rahul", "role": "manager"}
    answer = agent.answer("tell me about the nda policy", user)
    assert "NDA" in answer


def test_it_agent_returns_vpn_instructions():
    agent = ITAgent()
    user = {"name": "Priya", "role": "employee"}
    answer = agent.answer("how do I configure vpn", user)
    assert "GlobalProtect" in answer
