"""Tests for the LangGraph StateGraph orchestration (langgraph_agent_31)."""

from langgraph_agent_31 import AGENT_NODES, build_graph, graph_mermaid, run_graph
from router_agent_8 import route

EMPLOYEE = {"name": "Priya Sharma", "role": "employee", "employee_id": "E1001"}
MANAGER = {"name": "Rahul Verma", "role": "manager", "employee_id": "E1002"}
ADMIN = {"name": "Sam Lee", "role": "it_admin", "employee_id": "E4001"}


def _nodes(result):
    return [s["node"] for s in result["trace"]]


def test_graph_builds_with_all_nodes():
    graph = build_graph()
    node_names = set(graph.get_graph().nodes)
    expected = {
        "pii_guard", "cross_employee_guard", "classify_intent",
        "rbac_check", "analytics_log",
    } | set(AGENT_NODES.values())
    assert expected <= node_names
    assert len(AGENT_NODES) == 6


def test_mermaid_description_available():
    diagram = graph_mermaid()
    assert "pii_guard" in diagram
    assert "hr_agent" in diagram


def test_hr_leave_query_flows_through_expected_nodes():
    result = run_graph("how many leave days do I have", dict(EMPLOYEE))
    assert result["status"] == "ok"
    assert result["department"] == "HR"
    assert "14" in result["answer"]
    assert "get_leave_balance" in result["tools_used"]
    assert _nodes(result) == [
        "pii_guard", "cross_employee_guard", "classify_intent",
        "rbac_check", "hr_agent", "hr_agent", "hr_agent", "analytics_log",
    ]  # hr_agent x3: agent step + lookup_policy + get_leave_balance tools
    steps = [s["step"] for s in result["trace"]]
    assert steps == list(range(1, len(steps) + 1))
    assert result["latency_ms"] is not None and result["latency_ms"] >= 0
    assert result["confidence"] is not None
    # LangGraph execution is visible in the trace detail for the UI.
    assert all("[node:" in s["detail"] for s in result["trace"])


def test_route_delegates_to_graph_with_same_result_keys():
    result = route("how many leave days do I have", dict(EMPLOYEE))
    assert set(result) == {
        "query", "user", "department", "answer", "pii_detected",
        "status", "confidence", "tools_used", "trace", "latency_ms",
    }
    assert result["user"] == "Priya Sharma"
    assert "hr_agent" in _nodes(result)


def test_cross_employee_denial_skips_classify_and_agents():
    result = run_graph("what is Rahul's salary", dict(EMPLOYEE))
    assert result["status"] == "denied"
    assert result["department"] == "SAFETY"
    assert _nodes(result) == [
        "pii_guard", "cross_employee_guard", "analytics_log",
    ]
    assert result["tools_used"] == []
    assert result["confidence"] is None


def test_rbac_denial_keeps_classified_department():
    result = run_graph("what is our nda policy", dict(EMPLOYEE))
    assert result["status"] == "denied"
    assert result["department"] == "LEGAL"
    assert "not allowed" in result["answer"].lower()
    assert _nodes(result) == [
        "pii_guard", "cross_employee_guard", "classify_intent",
        "rbac_check", "analytics_log",
    ]
    assert "legal_agent" not in _nodes(result)


def test_manager_reaches_legal_agent_node():
    result = run_graph("what is our nda policy", dict(MANAGER))
    assert result["status"] == "ok"
    assert result["department"] == "LEGAL"
    assert "legal_agent" in _nodes(result)


def test_automation_routing_through_graph():
    result = run_graph(
        "Assess automating invoice approvals, 500 times per month, "
        "20 minutes each, 8% error rate, 3 systems",
        dict(EMPLOYEE),
    )
    assert result["department"] == "AUTOMATION"
    assert "automation_agent" in _nodes(result)
    assert "score_automation_opportunity" in result["tools_used"]
    assert "hours saved" in result["answer"]


def test_qa_and_monitoring_nodes():
    qa = run_graph("Run evaluation", dict(ADMIN))
    assert qa["department"] == "QA"
    assert "qa_agent" in _nodes(qa)

    monitoring = run_graph("Show adoption metrics", dict(ADMIN))
    assert monitoring["department"] == "MONITORING"
    assert "monitoring_agent" in _nodes(monitoring)
    assert "Total requests" in monitoring["answer"]


def test_pii_masked_in_graph_trace():
    result = run_graph(
        "reset my password, my email is priya@acme.com", dict(EMPLOYEE)
    )
    assert "EMAIL" in result["pii_detected"]
    assert "priya@acme.com" not in result["answer"]
    pii_step = result["trace"][0]
    assert pii_step["node"] == "pii_guard"
    assert pii_step["status"] == "masked"
