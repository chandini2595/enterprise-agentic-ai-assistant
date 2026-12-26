"""Tests for the structured tool registry (tools_27)."""

import pytest

from tools_27 import TOOLS, ToolError, execute_tool, list_tools


def test_registry_has_all_tools_with_schemas():
    expected = {
        "get_leave_balance", "check_leave_eligibility",
        "submit_leave_request", "decide_leave_request",
        "get_my_leave_requests", "lookup_policy",
        "create_access_ticket", "create_routed_request",
            "score_automation_opportunity",
        "run_evaluation", "get_adoption_metrics",
        "check_integration_health",
    }
    assert set(TOOLS) == expected
    for tool in list_tools():
        assert tool["description"]
        assert tool["input_schema"]["type"] == "object"
        assert "handler" not in tool


def test_execute_leave_balance_and_policy_lookup():
    result = execute_tool("get_leave_balance", employee_id="E1001")
    assert result["leave_balance_days"] == 14

    hit = execute_tool("lookup_policy", department="LEGAL", query="nda policy")
    assert hit["found"] is True
    assert "NDA" in hit["answer"]

    miss = execute_tool("lookup_policy", department="HR", query="zzzz unknown")
    assert miss["found"] is False


def test_execute_validation_errors():
    with pytest.raises(ToolError):
        execute_tool("no_such_tool")
    with pytest.raises(ToolError):
        execute_tool("get_leave_balance")  # missing required
    with pytest.raises(ToolError):
        execute_tool("get_leave_balance", employee_id=123)  # wrong type
    with pytest.raises(ToolError):
        execute_tool("get_leave_balance", employee_id="E1001", bogus=1)


def test_score_automation_opportunity_high_volume():
    score = execute_tool(
        "score_automation_opportunity",
        volume_per_month=500, minutes_per_task=20,
        error_rate_pct=8, systems_count=3,
    )
    # 500*20/60 = 166.67 gross hours; 70% coverage -> 116.67 saved.
    assert score["hours_saved_per_month"] == pytest.approx(116.67, abs=0.01)
    assert 0 <= score["priority_score"] <= 100
    assert score["recommendation_band"] == "high"
    assert score["assumptions"]


def test_score_automation_opportunity_low_volume():
    score = execute_tool(
        "score_automation_opportunity",
        volume_per_month=5, minutes_per_task=5,
        error_rate_pct=0, systems_count=1,
    )
    assert score["recommendation_band"] == "low"
    assert score["priority_score"] < 45


def test_score_validation():
    with pytest.raises(ToolError):
        execute_tool(
            "score_automation_opportunity",
            volume_per_month=10, minutes_per_task=5,
            error_rate_pct=150, systems_count=1,
        )


def test_integration_health_mock_connectors():
    health = execute_tool("check_integration_health")
    assert health["mode"] == "mock"
    names = {i["name"] for i in health["integrations"]}
    assert names == {"Workday", "ServiceNow", "SharePoint"}
    for integration in health["integrations"]:
        assert integration["status"] == "ok"
        assert integration["capabilities"]
        assert isinstance(integration["latency_ms"], int)


def test_create_access_ticket_via_tool():
    user = {"name": "Priya Sharma", "role": "employee", "employee_id": "E1001"}
    result = execute_tool(
        "create_access_ticket", user=user, resource="SharePoint"
    )
    assert result["status"] == "pending"
    assert result["ticket"]["resource"] == "SharePoint"
