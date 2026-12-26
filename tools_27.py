"""
tools_27.py
-----------
Structured tool registry for the Enterprise Agentic AI Assistant.

Agents call tools through execute_tool() instead of reaching into modules
directly. Each tool declares a name, a human-readable description, and a
JSON-schema-style input schema, so the same registry can back an API
listing (GET /tools), an MCP server, or LLM tool-calling in production.

Note: lookup_policy is a deterministic policy lookup over a small curated
knowledge base. It is deliberately NOT a RAG/vector-search system.
"""

from analytics_9 import summary as analytics_summary
from tracing_35 import redact_tool_inputs

try:
    # Optional: langsmith ships as a langchain-core dependency, but the
    # app must run without it. @traceable is a no-op unless LangSmith
    # tracing env vars are set (see tracing_35.py).
    from langsmith import traceable as _traceable
except Exception:  # pragma: no cover - langsmith absent
    def _traceable(*dargs, **dkwargs):
        def wrap(fn):
            return fn
        return wrap
from approvals_23 import create_approval
from knowledge_base_2 import search_kb
from requests_40 import (
    RequestValidationError,
    create_universal_request,
    notify_leave_decision,
)
from workday_connector_6 import (
    LeaveAuthorizationError,
    LeaveRequestError,
    LeaveRequestNotFound,
    check_leave_eligibility as _check_leave_eligibility,
    decide_leave_request as _decide_leave_request,
    get_employee as _workday_employee,
    get_leave_balance as _workday_leave_balance,
    get_my_leave_requests as _get_my_leave_requests,
    submit_leave_request as _submit_leave_request,
)


class ToolError(Exception):
    """Raised for unknown tools or invalid tool arguments."""


# ---------------------------------------------------------------------------
# Tool handlers
# ---------------------------------------------------------------------------
def _get_leave_balance(employee_id: str) -> dict:
    emp = _workday_employee(employee_id)
    return {
        "employee_id": employee_id,
        "employee_name": emp.get("name"),
        "manager_id": emp.get("manager_id"),
        "manager_name": emp.get("manager"),
        "leave_balance_days": _workday_leave_balance(employee_id),
        "source": "Workday connector (mock mode in demo)",
    }


def _check_leave(employee_id: str, start_date: str, end_date: str) -> dict:
    """Eligibility only: balance/holidays/conflicts, no write."""
    try:
        return _check_leave_eligibility(employee_id, start_date, end_date)
    except LeaveRequestError as e:
        raise ToolError(str(e))


def _submit_leave(
    employee_id: str,
    start_date: str,
    end_date: str,
    reason: str | None = None,
) -> dict:
    """Create a pending request iff eligible; never deducts balance."""
    try:
        return _submit_leave_request(
            employee_id, start_date, end_date, reason=reason
        )
    except LeaveRequestError as e:
        raise ToolError(str(e))


def _decide_leave(
    request_id: str,
    manager_id: str,
    decision: str,
    note: str | None = None,
    decider_role: str | None = None,
) -> dict:
    """Manager/HR-admin decision; approval writes back exactly once.

    Authorization/not-found errors propagate as PermissionError /
    LookupError so the API can map them to 403/404.
    """
    try:
        result = _decide_leave_request(
            request_id,
            manager_id,
            decision,
            note=note,
            decider_role=decider_role,
        )
    except LeaveRequestError as e:
        raise ToolError(str(e))
    # One notification hook for API, Tasks, and chat decisions.
    # Idempotent re-decisions do not notify twice.
    if result.get("ok") and not result.get("already_decided"):
        notify_leave_decision(result["request"])
    return result


def _my_leave_requests(employee_id: str) -> dict:
    requests = _get_my_leave_requests(employee_id)
    return {
        "employee_id": employee_id,
        "leave_balance_days": _workday_leave_balance(employee_id),
        "requests": requests,
        "count": len(requests),
        "source": "Workday connector (mock mode in demo)",
    }


def _lookup_policy(department: str, query: str) -> dict:
    hit = search_kb(department, query)
    return {
        "department": department.upper(),
        "found": hit is not None,
        "answer": hit,
        "source": "Deterministic policy lookup (curated knowledge base)",
    }


def _create_routed_request(
    user: dict, request_type: str, title: str, details: str
) -> dict:
    """Create a routed HR/Legal/Automation/General request from chat."""
    try:
        return create_universal_request(
            user,
            request_type=request_type,
            title=title,
            details=details,
            source="Assistant chat",
        )
    except RequestValidationError as e:
        raise ToolError(str(e))


def _create_access_ticket(
    user: dict, resource: str, details: str | None = None
) -> dict:
    ticket = create_approval(user, resource, details=details)
    return {"ticket": ticket, "status": ticket["status"]}


def score_automation_opportunity(
    volume_per_month: float,
    minutes_per_task: float,
    error_rate_pct: float,
    systems_count: int,
) -> dict:
    """Deterministically score an automation opportunity.

    Assumptions (stated in the result so the estimate is auditable):
    automation can absorb 70% of the manual handling time; the rest stays
    with humans for exceptions and approvals.
    """
    if volume_per_month < 0 or minutes_per_task < 0:
        raise ToolError("volume_per_month and minutes_per_task must be >= 0")
    if not 0 <= error_rate_pct <= 100:
        raise ToolError("error_rate_pct must be between 0 and 100")
    if systems_count < 1:
        raise ToolError("systems_count must be at least 1")

    automation_coverage = 0.70
    gross_hours = volume_per_month * minutes_per_task / 60.0
    hours_saved = round(gross_hours * automation_coverage, 2)

    # Priority score 0-100 from transparent components.
    hours_component = min(50.0, hours_saved * 1.5)
    error_component = min(25.0, error_rate_pct * 1.5)
    systems_component = min(15.0, systems_count * 3.0)
    volume_component = 10.0 if volume_per_month >= 100 else volume_per_month / 10.0
    priority = round(
        min(100.0, hours_component + error_component + systems_component + volume_component)
    )

    if priority >= 70:
        band = "high"
        recommendation = "Automate now: run a pilot with human-in-the-loop approvals."
    elif priority >= 45:
        band = "medium"
        recommendation = "Validate first: prototype, measure baseline, then decide."
    else:
        band = "low"
        recommendation = "Monitor: low return today; revisit if volume or errors grow."

    return {
        "hours_saved_per_month": hours_saved,
        "gross_manual_hours_per_month": round(gross_hours, 2),
        "priority_score": priority,
        "recommendation_band": band,
        "recommendation": recommendation,
        "assumptions": [
            "Automation absorbs 70% of manual handling time; exceptions stay human.",
            "Volume, minutes per task, and error rate are as supplied by the requester.",
            "Estimate excludes build/run cost; validate in a pilot before scaling.",
        ],
        "score_components": {
            "hours_saved": round(hours_component, 1),
            "error_reduction": round(error_component, 1),
            "systems_integration": round(systems_component, 1),
            "volume": round(volume_component, 1),
        },
    }


def _run_evaluation() -> dict:
    # Lazy import: eval_28 imports the router, which imports agents,
    # which import this module. Importing here avoids the cycle.
    from eval_28 import run_evaluation

    return run_evaluation()


def _get_adoption_metrics() -> dict:
    return analytics_summary()


def check_integration_health() -> dict:
    """Mock connector health for the enterprise systems this demo models.

    Latencies are simulated deterministic values for the demo; in
    production each connector would run a real authenticated ping.
    """
    return {
        "mode": "mock",
        "integrations": [
            {
                "name": "Workday",
                "status": "ok",
                "mode": "mock",
                "latency_ms": 42,
                "capabilities": [
                    "get_employee", "get_leave_balance", "apply_leave",
                    "check_leave_eligibility", "submit_leave_request",
                    "decide_leave_request", "get_my_leave_requests",
                ],
            },
            {
                "name": "ServiceNow",
                "status": "ok",
                "mode": "mock",
                "latency_ms": 58,
                "capabilities": ["create_ticket", "list_approvals", "decide_approval"],
            },
            {
                "name": "SharePoint",
                "status": "ok",
                "mode": "mock",
                "latency_ms": 35,
                "capabilities": ["lookup_policy", "access_request"],
            },
        ],
    }


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
def _schema(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required}


TOOLS: dict[str, dict] = {
    "get_leave_balance": {
        "name": "get_leave_balance",
        "description": "Get an employee's current leave balance from the Workday connector.",
        "input_schema": _schema(
            {"employee_id": {"type": "string"}}, ["employee_id"]
        ),
        "handler": _get_leave_balance,
    },
    "check_leave_eligibility": {
        "name": "check_leave_eligibility",
        "description": (
            "Check leave eligibility without writing: business days "
            "(weekends/company holidays excluded), balance before/after, "
            "team conflicts, and reasons if ineligible."
        ),
        "input_schema": _schema(
            {
                "employee_id": {"type": "string"},
                "start_date": {"type": "string"},
                "end_date": {"type": "string"},
            },
            ["employee_id", "start_date", "end_date"],
        ),
        "handler": _check_leave,
    },
    "submit_leave_request": {
        "name": "submit_leave_request",
        "description": (
            "Submit a pending leave request for manager approval iff "
            "eligible. Does not deduct balance; approval does."
        ),
        "input_schema": _schema(
            {
                "employee_id": {"type": "string"},
                "start_date": {"type": "string"},
                "end_date": {"type": "string"},
                "reason": {"type": "string"},
            },
            ["employee_id", "start_date", "end_date"],
        ),
        "handler": _submit_leave,
    },
    "decide_leave_request": {
        "name": "decide_leave_request",
        "description": (
            "Approve/reject a pending leave request. Only the assigned "
            "manager or an HR admin may decide; approval deducts the "
            "Workday balance exactly once (idempotent)."
        ),
        "input_schema": _schema(
            {
                "request_id": {"type": "string"},
                "manager_id": {"type": "string"},
                "decision": {"type": "string"},
                "note": {"type": "string"},
                "decider_role": {"type": "string"},
            },
            ["request_id", "manager_id", "decision"],
        ),
        "handler": _decide_leave,
    },
    "get_my_leave_requests": {
        "name": "get_my_leave_requests",
        "description": "List an employee's own leave requests and balance.",
        "input_schema": _schema(
            {"employee_id": {"type": "string"}}, ["employee_id"]
        ),
        "handler": _my_leave_requests,
    },
    "lookup_policy": {
        "name": "lookup_policy",
        "description": "Deterministic lookup of a curated HR/Legal/IT policy entry with citation.",
        "input_schema": _schema(
            {
                "department": {"type": "string"},
                "query": {"type": "string"},
            },
            ["department", "query"],
        ),
        "handler": _lookup_policy,
    },
    "create_routed_request": {
        "name": "create_routed_request",
        "description": (
            "Create a routed HR help, Legal help, Automation idea, or "
            "General request (REQ record) for the responsible admin "
            "queue in Tasks. Title/details are PII-masked on store."
        ),
        "input_schema": _schema(
            {
                "user": {"type": "object"},
                "request_type": {"type": "string"},
                "title": {"type": "string"},
                "details": {"type": "string"},
            },
            ["user", "request_type", "title", "details"],
        ),
        "handler": _create_routed_request,
    },
    "create_access_ticket": {
        "name": "create_access_ticket",
        "description": "Create a human-in-the-loop access approval ticket (never auto-grants).",
        "input_schema": _schema(
            {
                "user": {"type": "object"},
                "resource": {"type": "string"},
                "details": {"type": "string"},
            },
            ["user", "resource"],
        ),
        "handler": _create_access_ticket,
    },
    "score_automation_opportunity": {
        "name": "score_automation_opportunity",
        "description": "Score an automation opportunity: hours saved, priority, recommendation.",
        "input_schema": _schema(
            {
                "volume_per_month": {"type": "number"},
                "minutes_per_task": {"type": "number"},
                "error_rate_pct": {"type": "number"},
                "systems_count": {"type": "integer"},
            },
            ["volume_per_month", "minutes_per_task", "error_rate_pct", "systems_count"],
        ),
        "handler": score_automation_opportunity,
    },
    "run_evaluation": {
        "name": "run_evaluation",
        "description": "Run the golden-case evaluation harness (routing, guardrails, task completion).",
        "input_schema": _schema({}, []),
        "handler": _run_evaluation,
    },
    "get_adoption_metrics": {
        "name": "get_adoption_metrics",
        "description": "Adoption analytics: request volume, department mix, denials, estimated minutes saved.",
        "input_schema": _schema({}, []),
        "handler": _get_adoption_metrics,
    },
    "check_integration_health": {
        "name": "check_integration_health",
        "description": "Connector health for Workday, ServiceNow, and SharePoint (mock in demo).",
        "input_schema": _schema({}, []),
        "handler": check_integration_health,
    },
}

_TYPE_CHECKS = {
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "boolean": lambda v: isinstance(v, bool),
}


def list_tools() -> list[dict]:
    """Registry metadata without handlers (safe to expose via API)."""
    return [
        {
            "name": tool["name"],
            "description": tool["description"],
            "input_schema": tool["input_schema"],
        }
        for tool in TOOLS.values()
    ]


def execute_tool(name: str, **kwargs):
    """Validate arguments against the tool schema, then run the handler."""
    tool = TOOLS.get(name)
    if tool is None:
        raise ToolError(f"Unknown tool: {name}. Available: {sorted(TOOLS)}")

    schema = tool["input_schema"]
    properties = schema.get("properties", {})

    for required in schema.get("required", []):
        if required not in kwargs:
            raise ToolError(f"Tool {name} missing required argument: {required}")

    for key, value in kwargs.items():
        if key not in properties:
            raise ToolError(f"Tool {name} got unexpected argument: {key}")
        expected = properties[key].get("type")
        check = _TYPE_CHECKS.get(expected)
        if check is not None and not check(value):
            raise ToolError(
                f"Tool {name} argument {key} must be {expected}, "
                f"got {type(value).__name__}"
            )

    # One LangSmith span per tool call (no-op when tracing disabled);
    # inputs are redacted so spans never carry raw user records/text.
    handler = _traceable(
        name=f"tool:{name}",
        run_type="tool",
        process_inputs=redact_tool_inputs,
    )(tool["handler"])
    return handler(**kwargs)
