"""Tests for the evaluation harness, router trace, and new intents."""

from eval_28 import GOLDEN_CASES, run_evaluation
from router_agent_8 import classify_intent, route

EMPLOYEE = {"name": "Priya Sharma", "role": "employee", "employee_id": "E1001"}
ADMIN = {"name": "Sam Lee", "role": "it_admin", "employee_id": "E4001"}


def test_evaluation_harness_passes_all_golden_cases():
    result = run_evaluation()
    assert result["total"] == len(GOLDEN_CASES) >= 24
    assert result["failures"] == []
    assert result["passed"] == result["total"]
    assert result["pass_rate"] == 1.0
    for category in ("routing", "guardrails", "task_completion"):
        stats = result["by_category"][category]
        assert stats["passed"] == stats["total"] > 0


def test_router_returns_trace_and_latency():
    result = route("how many leave days do I have", dict(EMPLOYEE))
    assert result["status"] == "ok"
    assert result["latency_ms"] is not None and result["latency_ms"] >= 0
    assert result["confidence"] is not None
    actions = [s["action"] for s in result["trace"]]
    assert "mask_pii" in actions
    assert "classify_intent" in actions
    assert "enforce_access" in actions
    assert "get_leave_balance" in result["tools_used"]
    steps = [s["step"] for s in result["trace"]]
    assert steps == list(range(1, len(steps) + 1))
    for step in result["trace"]:
        assert set(step) >= {"step", "agent", "action", "status", "detail"}


def test_denied_route_also_returns_trace():
    result = route("what is Rahul's salary", dict(EMPLOYEE))
    assert result["status"] == "denied"
    assert result["department"] == "SAFETY"
    assert result["trace"]
    assert any(s["status"] == "denied" for s in result["trace"])


def test_word_boundary_fix_policy_is_not_it():
    # "policy" / "what is" contain the substring "it" but must not route IT.
    assert classify_intent("what is our policy") != "IT"
    assert classify_intent("what is our policy") == "HR"
    # A real standalone "it" still routes to IT.
    assert classify_intent("it is broken, my laptop won't login") == "IT"


def test_new_intents_route_to_lifecycle_agents():
    assert classify_intent("Assess automating invoice approvals") == "AUTOMATION"
    assert classify_intent("what is the roi of workflow automation") == "AUTOMATION"
    assert classify_intent("Run evaluation") == "QA"
    assert classify_intent("uat regression quality check") == "QA"
    assert classify_intent("Show adoption metrics") == "MONITORING"
    assert classify_intent("monitoring dashboard performance") == "MONITORING"


def test_automation_agent_assessment_via_router():
    result = route(
        "Assess automating invoice approvals, 500 times per month, "
        "20 minutes each, 8% error rate, 3 systems",
        dict(EMPLOYEE),
    )
    assert result["department"] == "AUTOMATION"
    assert "score_automation_opportunity" in result["tools_used"]
    assert "hours saved" in result["answer"]
    assert "Human-in-the-loop" in result["answer"]


def test_monitoring_agent_via_router():
    result = route("Show adoption metrics", dict(ADMIN))
    assert result["department"] == "MONITORING"
    assert "Total requests" in result["answer"]
