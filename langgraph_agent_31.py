"""
langgraph_agent_31.py
---------------------
LangGraph orchestration for the Enterprise Agentic AI Assistant.

The request lifecycle is a LangGraph ``StateGraph`` instead of a
hand-written if/else chain, so the control flow is explicit,
inspectable, and traceable:

    START
      -> pii_guard
      -> cross_employee_guard --(denied)--> analytics_log -> END
      -> classify_intent
      -> rbac_check           --(denied)--> analytics_log -> END
      -> request_intake (explicit HR/Legal/Automation/General chat
           request: creates a routed REQ record, no policy data read)
      -> conditional dispatch to one specialist agent node
           hr_agent | legal_agent | it_agent |
           automation_agent | qa_agent | monitoring_agent
      -> analytics_log -> END

The specialist agents themselves (agents_7.py), the structured tool
registry (tools_27.py), and the guardrails are unchanged - LangGraph
owns orchestration, state, and conditional routing. Every node appends
a step to ``state["trace"]`` (including its graph node name), which the
UI renders as the "How it answered" panel.

LangSmith tracing (optional, env-gated): see tracing_35.py for setup.
Set ``LANGSMITH_TRACING=true`` and ``LANGSMITH_API_KEY`` (e.g. Vercel
project env vars) and each request emits one LangSmith run tree -
graph nodes, tool spans, latency, role metadata. No key is hardcoded
and the app and tests run identically without one. PII is masked in
the first node and tool-span inputs are redacted, but the raw
``query`` field is in the initial state, so review data handling
(and ``LANGSMITH_HIDE_INPUTS``) before enabling for HR/Legal data.

Checkpointer: the graph is compiled WITHOUT a checkpointer on
purpose. The API is stateless per request (sessions live in
auth_21.py), and an in-memory checkpointer would accumulate a
checkpoint per request for the life of the process - a poor fit for
serverless. For multi-turn conversations, compile with
``MemorySaver`` (or a Postgres saver in production) and pass
``config={"configurable": {"thread_id": ...}}`` per conversation.
"""

import operator
import time
from typing import Annotated, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from agents_7 import AGENTS
from analytics_9 import log_request
from auth_21 import USERS
from config_1 import (
    ENABLE_ANALYTICS,
    ENABLE_PII_FILTER,
    ENABLE_RBAC,
    LOW_CONFIDENCE_THRESHOLD,
)
from personal_data_guard_24 import is_cross_employee_query
from pii_filter_3 import mask_pii
from rbac_4 import AccessDenied, enforce_access
from requests_40 import REQUEST_TYPES, parse_chat_request
from router_agent_8 import classify_with_confidence
from tools_27 import ToolError, execute_tool
from tracing_35 import configure_tracing, flush_traces, langsmith_enabled  # noqa: F401  (langsmith_enabled re-exported)


class AgentState(TypedDict, total=False):
    """State threaded through every node of the graph."""

    query: str
    user: dict
    safe_query: str
    pii_detected: list
    department: Optional[str]
    confidence: Optional[float]
    # Explicit chat request intake (HR/Legal/Automation/General).
    request_type: Optional[str]
    request_title: Optional[str]
    request_details: Optional[str]
    answer: Optional[str]
    status: str
    # Why a request was denied / unanswered / low-confidence; surfaced
    # to admins in the unanswered queue (analytics_9.unanswered).
    reason: Optional[str]
    tools_used: list
    # Reducer: nodes return {"trace": [step]} and steps accumulate.
    trace: Annotated[list, operator.add]
    started_at: float


# Department -> graph node name for the conditional dispatch edge.
AGENT_NODES = {
    "HR": "hr_agent",
    "LEGAL": "legal_agent",
    "IT": "it_agent",
    "AUTOMATION": "automation_agent",
    "QA": "qa_agent",
    "MONITORING": "monitoring_agent",
}


def _step(state: AgentState, node: str, component: str, action: str,
          status: str, detail: str) -> dict:
    """One trace entry; same shape the UI already renders, plus node."""
    return {
        "step": len(state.get("trace") or []) + 1,
        "node": node,
        "agent": component,
        "action": action,
        "status": status,
        "detail": f"[node: {node}] {detail}",
    }


# ---------------------------------------------------------------------------
# Guardrail / routing nodes
# ---------------------------------------------------------------------------
def pii_guard(state: AgentState) -> dict:
    """Node 1: mask PII before anything else sees the query."""
    if not ENABLE_PII_FILTER:
        return {"safe_query": state["query"], "pii_detected": []}
    safe_query, pii_found = mask_pii(state["query"])
    return {
        "safe_query": safe_query,
        "pii_detected": pii_found,
        "trace": [_step(
            state, "pii_guard", "guardrail:pii_filter", "mask_pii",
            "masked" if pii_found else "ok",
            f"Masked PII types: {pii_found}" if pii_found
            else "No PII detected in query.",
        )],
    }


def cross_employee_guard(state: AgentState) -> dict:
    """Node 2: block queries about another employee's personal data."""
    blocked, reason = is_cross_employee_query(
        state["safe_query"], state["user"], USERS
    )
    if blocked:
        return {
            "status": "denied",
            "department": "SAFETY",
            "answer": reason,
            "reason": reason,
            "trace": [_step(
                state, "cross_employee_guard", "guardrail:personal_data",
                "cross_employee_check", "denied", reason,
            )],
        }
    return {"trace": [_step(
        state, "cross_employee_guard", "guardrail:personal_data",
        "cross_employee_check", "ok",
        "Query is about the requester's own data.",
    )]}


def classify_intent_node(state: AgentState) -> dict:
    """Node 3: classify which specialist agent should handle it.

    Explicit request phrasing ("I need HR help with...", "raise a
    legal request...", "automation idea:...", "general request:...")
    is request intake, not a policy question: it routes to the
    request_intake node which creates a routed REQ record.
    """
    chat_request = parse_chat_request(state["safe_query"])
    if chat_request:
        department = REQUEST_TYPES[chat_request["type"]]["department"]
        return {
            "department": department,
            "confidence": 0.95,
            "request_type": chat_request["type"],
            "request_title": chat_request["title"],
            "request_details": chat_request["details"],
            "trace": [_step(
                state, "classify_intent", "router", "classify_intent", "ok",
                f"Explicit {chat_request['type']} request in chat; "
                f"routing to request intake for {department}.",
            )],
        }
    department, confidence, scores = classify_with_confidence(
        state["safe_query"]
    )
    return {
        "department": department,
        "confidence": confidence,
        "trace": [_step(
            state, "classify_intent", "router", "classify_intent", "ok",
            f"Routed to {department} with confidence {confidence:.2f} "
            f"(scores: { {k: v for k, v in scores.items() if v} or 'no keyword match, default HR'}).",
        )],
    }


def rbac_check(state: AgentState) -> dict:
    """Node 4: role-based access control for the classified department."""
    if not ENABLE_RBAC:
        return {}
    department = state["department"]
    role = state["user"].get("role", "employee")
    if state.get("request_type"):
        # Anyone may raise a request for a team they cannot query:
        # intake writes their own ticket and reads no policy data.
        return {"trace": [_step(
            state, "rbac_check", "guardrail:rbac", "enforce_access", "ok",
            f"Role '{role}' may raise a {state['request_type']} request; "
            "intake does not expose department policy data.",
        )]}
    try:
        enforce_access(role, department)
    except AccessDenied as e:
        return {
            "status": "denied",
            "answer": str(e),
            "reason": str(e),
            "trace": [_step(
                state, "rbac_check", "guardrail:rbac", "enforce_access",
                "denied", str(e),
            )],
        }
    return {"trace": [_step(
        state, "rbac_check", "guardrail:rbac", "enforce_access", "ok",
        f"Role '{role}' may access {department}.",
    )]}


def request_intake(state: AgentState) -> dict:
    """Create the routed REQ record for an explicit chat request."""
    request_type = state["request_type"]
    meta = REQUEST_TYPES[request_type]
    try:
        result = execute_tool(
            "create_routed_request",
            user=state["user"],
            request_type=request_type,
            title=state.get("request_title") or meta["label"],
            details=state.get("request_details") or state["safe_query"],
        )
    except ToolError as e:
        answer = f"I couldn't create that request: {e}"
        return {
            "answer": answer, "status": "no_answer", "reason": str(e),
            "tools_used": ["create_routed_request"],
            "trace": [_step(
                state, "request_intake", "agent:request_intake",
                "create_routed_request", "no_answer", answer,
            )],
        }
    req = result["request"]
    answer = (
        f"{meta['label']} request {req['id']} submitted and routed to "
        f"{meta['routed_to']}. Track it in the Requests tab under "
        "My requests; you'll be notified when a decision is made."
    )
    steps = [_step(
        state, "request_intake", "agent:request_intake", "answer", "ok",
        f"Created {req['id']} via tool(s): create_routed_request.",
    )]
    tool_step = _step(
        state, "request_intake", "tools", "create_routed_request", "ok",
        "Executed structured tool 'create_routed_request'.",
    )
    tool_step["step"] += 1
    steps.append(tool_step)
    return {
        "answer": answer, "status": "ok", "reason": None,
        "tools_used": ["create_routed_request"], "trace": steps,
    }


# ---------------------------------------------------------------------------
# Specialist agent nodes (one per department, same agents as before)
# ---------------------------------------------------------------------------
def _make_agent_node(department: str):
    node_name = AGENT_NODES[department]

    def agent_node(state: AgentState) -> dict:
        agent = AGENTS[department]
        answer = agent.answer(state["safe_query"], state["user"])
        tools_used = list(getattr(agent, "last_tools", []) or [])

        # Outcome classification for the admin unanswered queue:
        # a specialist fallback means the person got no real answer;
        # a low-confidence classification is queued for review even
        # though an answer was produced. no_answer wins over
        # low_confidence (it is the more actionable signal).
        status, reason = "ok", None
        if "don't have a specific" in answer.lower() and \
                "reach out to" in answer.lower():
            status = "no_answer"
            reason = (
                f"{department} agent had no matching policy/answer; "
                "employee was referred to the team directly."
            )
        elif (state.get("confidence") is not None
              and state["confidence"] < LOW_CONFIDENCE_THRESHOLD):
            status = "low_confidence"
            reason = (
                f"Classification confidence {state['confidence']:.2f} "
                f"below threshold {LOW_CONFIDENCE_THRESHOLD}; "
                "answer needs admin review."
            )

        steps = [_step(
            state, node_name, f"agent:{department.lower()}", "answer", status,
            f"{type(agent).__name__} answered"
            + (f" using tool(s): {', '.join(tools_used)}."
               if tools_used else ".")
            + (f" Flagged {status} for admin follow-up." if reason else ""),
        )]
        # Tool steps continue the numbering after the agent step.
        for offset, tool_name in enumerate(tools_used, start=1):
            tool_step = _step(
                state, node_name, "tools", tool_name, "ok",
                f"Executed structured tool '{tool_name}'.",
            )
            tool_step["step"] += offset
            steps.append(tool_step)
        return {
            "answer": answer,
            "status": status,
            "reason": reason,
            "tools_used": tools_used,
            "trace": steps,
        }

    agent_node.__name__ = node_name
    return agent_node


def analytics_log(state: AgentState) -> dict:
    """Terminal node (all paths): adoption analytics, then END.

    Logs the rich entry admins use for monitoring and the unanswered
    queue. Only the PII-masked query is stored - re-masked here so the
    guarantee holds even if the PII guardrail were disabled.
    """
    if not ENABLE_ANALYTICS:
        return {}
    department = state.get("department") or "SAFETY"
    status = state.get("status", "ok")
    masked_query, _ = mask_pii(state.get("safe_query") or state["query"])
    latency_ms = None
    if state.get("started_at") is not None:
        latency_ms = round(
            (time.perf_counter() - state["started_at"]) * 1000, 1
        )
    tools_used = state.get("tools_used", [])
    answer = state.get("answer") or ""
    if "create_routed_request" in tools_used:
        event_type = "routed_request_submitted"
    elif "decide_leave_request" in tools_used:
        event_type = "leave_request_decided"
    elif "submit_leave_request" in tools_used:
        event_type = (
            "leave_request_ineligible"
            if "did not submit" in answer.lower()
            else "leave_request_submitted"
        )
    elif "check_leave_eligibility" in tools_used:
        event_type = "leave_eligibility_checked"
    else:
        event_type = "chat_request"
    log_request(
        state["user"],
        department,
        status=status,
        masked_query=masked_query,
        confidence=state.get("confidence"),
        reason=state.get("reason"),
        tools_used=tools_used,
        latency_ms=latency_ms,
        event_type=event_type,
        metadata={"tools_used": list(tools_used)},
    )
    return {"trace": [_step(
        state, "analytics_log", "analytics", "log_request", "ok",
        f"Logged {department} request with status '{status}'"
        + ("; queued for admin follow-up."
           if status in ("denied", "no_answer", "low_confidence")
           else "."),
    )]}


# ---------------------------------------------------------------------------
# Conditional edges
# ---------------------------------------------------------------------------
def _after_cross_employee_guard(state: AgentState) -> str:
    return "analytics_log" if state.get("status") == "denied" \
        else "classify_intent"


def _after_rbac_check(state: AgentState) -> str:
    if state.get("status") == "denied":
        return "analytics_log"
    if state.get("request_type"):
        return "request_intake"
    return AGENT_NODES[state["department"]]


# ---------------------------------------------------------------------------
# Graph construction / execution
# ---------------------------------------------------------------------------
def build_graph(checkpointer=None):
    """Build and compile the StateGraph.

    Compiled without a checkpointer by default (stateless API - see
    module docstring); pass a checkpointer for multi-turn threads.
    """
    builder = StateGraph(AgentState)
    builder.add_node("pii_guard", pii_guard)
    builder.add_node("cross_employee_guard", cross_employee_guard)
    builder.add_node("classify_intent", classify_intent_node)
    builder.add_node("rbac_check", rbac_check)
    builder.add_node("request_intake", request_intake)
    for department, node_name in AGENT_NODES.items():
        builder.add_node(node_name, _make_agent_node(department))
    builder.add_node("analytics_log", analytics_log)

    builder.add_edge(START, "pii_guard")
    builder.add_edge("pii_guard", "cross_employee_guard")
    builder.add_conditional_edges(
        "cross_employee_guard",
        _after_cross_employee_guard,
        ["classify_intent", "analytics_log"],
    )
    builder.add_edge("classify_intent", "rbac_check")
    builder.add_conditional_edges(
        "rbac_check",
        _after_rbac_check,
        list(AGENT_NODES.values()) + ["request_intake", "analytics_log"],
    )
    builder.add_edge("request_intake", "analytics_log")
    for node_name in AGENT_NODES.values():
        builder.add_edge(node_name, "analytics_log")
    builder.add_edge("analytics_log", END)

    return builder.compile(checkpointer=checkpointer)


# Compiled once at module load; reused for every request.
_GRAPH = build_graph()


def graph_mermaid() -> str:
    """Mermaid diagram of the graph (for README/docs), best-effort."""
    try:
        return _GRAPH.get_graph().draw_mermaid()
    except Exception:
        return ""



def run_graph(query: str, user: dict) -> dict:
    """Run one request through the graph; same result dict as route()."""
    started = time.perf_counter()
    initial: AgentState = {
        "query": query,
        "user": user,
        "safe_query": query,
        "pii_detected": [],
        "department": None,
        "confidence": None,
        "answer": None,
        "status": "ok",
        "reason": None,
        "tools_used": [],
        "trace": [],
        "started_at": started,
    }
    # Normalize LangSmith env (default project, legacy LANGCHAIN_*
    # mirroring) so langchain-core picks it up; no-op when disabled.
    configure_tracing()
    # run_name/tags/metadata label the trace in LangSmith when enabled;
    # harmless no-ops when it is not. Metadata carries role only - no
    # employee_id or name - so traces stay free of personal identifiers.
    role = user.get("role", "employee")
    config = {
        "run_name": "enterprise-agent-request",
        "tags": ["langgraph", "enterprise-assistant", f"role:{role}"],
        "metadata": {"role": role, "app_version": "1.0.0"},
    }
    try:
        final = _GRAPH.invoke(initial, config=config)
    finally:
        # LangSmith uploads from a background queue; on serverless
        # (Vercel) the function may freeze right after the response,
        # stranding queued traces. Flush synchronously (bounded,
        # no-op when tracing is disabled, never raises).
        flush_traces()
    return {
        "query": query,
        "user": user.get("name"),
        "department": final.get("department"),
        "answer": final.get("answer"),
        "pii_detected": final.get("pii_detected", []),
        "status": final.get("status", "ok"),
        "confidence": final.get("confidence"),
        "tools_used": final.get("tools_used", []),
        "trace": final.get("trace", []),
        "latency_ms": round((time.perf_counter() - started) * 1000, 1),
    }
