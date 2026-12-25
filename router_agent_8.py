"""
router_agent_8.py
-----------------
The orchestrator. It is itself an "agent" - its job is to look at an
incoming query, decide which specialist agent should handle it, enforce
RBAC, mask PII, and return a final answer with a step-by-step trace.

The trace (result["trace"]) makes every decision auditable: PII
guardrail, cross-employee guard, intent classification with a
confidence score, RBAC, agent dispatch, tools used, and analytics
logging - plus total latency. The UI renders it as a collapsible
"How it answered" panel.
"""

import re
import time

from agents_7 import AGENTS
from pii_filter_3 import mask_pii
from rbac_4 import enforce_access, AccessDenied
from analytics_9 import log_request
from config_1 import ENABLE_PII_FILTER, ENABLE_RBAC, ENABLE_ANALYTICS
from personal_data_guard_24 import is_cross_employee_query
from auth_21 import USERS


# Keyword classifier with word-boundary matching, so "it" no longer
# matches inside "policy" / "what is". Multi-word phrases and the
# lifecycle intents carry extra weight. In production this would be an
# LLM call or an embedding-based classifier.
INTENT_KEYWORDS = {
    "HR":    ["leave", "payroll", "benefit", "benefits", "onboard", "onboarding",
              "salary", "vacation", "pto"],
    "LEGAL": ["nda", "contract", "privacy", "gdpr", "ip", "compliance", "legal"],
    "IT":    ["vpn", "password", "laptop", "software", "wifi", "login", "it",
              "access", "sharepoint", "permission", "grant", "github", "jira",
              "approval", "approvals", "ticket"],
    "AUTOMATION": ["automation", "automate", "automating", "automation opportunity",
                   "workflow", "process improvement", "roi", "manual effort",
                   "streamline", "opportunity"],
    "QA":    ["test", "testing", "evaluate", "evaluation", "uat", "quality",
              "regression", "golden dataset"],
    "MONITORING": ["metrics", "adoption", "performance", "dashboard",
                   "monitoring", "monitor", "analytics"],
}

# Specific lifecycle phrases should beat generic department words,
# e.g. "assess automating invoice approvals" is AUTOMATION, not IT.
_INTENT_WEIGHTS = {"AUTOMATION": 2, "QA": 2, "MONITORING": 2}


def _keyword_matches(keyword: str, query_lower: str) -> bool:
    return re.search(rf"\b{re.escape(keyword)}\b", query_lower) is not None


def classify_with_confidence(query: str) -> tuple[str, float, dict]:
    """Return (department, confidence 0-1, raw scores per department)."""
    q = query.lower()
    scores = {}
    for dept, words in INTENT_KEYWORDS.items():
        weight = _INTENT_WEIGHTS.get(dept, 1)
        scores[dept] = weight * sum(
            1 for w in words if _keyword_matches(w, q)
        )

    best = max(scores, key=scores.get)
    if scores[best] == 0:
        # No signal at all: default to HR self-service, low confidence.
        return "HR", 0.25, scores

    total = sum(scores.values())
    confidence = round(scores[best] / total, 2) if total else 0.25
    return best, confidence, scores


def classify_intent(query: str) -> str:
    """Return the best-matching department for a query."""
    department, _, _ = classify_with_confidence(query)
    return department


def route(query: str, user: dict) -> dict:
    """
    Main entry point. Returns a dict with the answer, metadata, an
    ordered trace of every step, and total latency - so the API/UI can
    show exactly how the answer was produced.
    """
    started = time.perf_counter()
    trace: list[dict] = []

    def step(component: str, action: str, status: str, detail: str) -> None:
        trace.append({
            "step": len(trace) + 1,
            "agent": component,
            "action": action,
            "status": status,
            "detail": detail,
        })

    result = {
        "query": query,
        "user": user.get("name"),
        "department": None,
        "answer": None,
        "pii_detected": [],
        "status": "ok",
        "confidence": None,
        "tools_used": [],
        "trace": trace,
        "latency_ms": None,
    }

    def finish() -> dict:
        result["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
        return result

    def log_analytics(department: str, status: str) -> None:
        if ENABLE_ANALYTICS:
            log_request(user, department, status=status)
            step("analytics", "log_request", "ok",
                 f"Logged {department} request with status '{status}'.")

    # 1. Guardrail: mask PII before anything else sees the query
    safe_query = query
    if ENABLE_PII_FILTER:
        safe_query, pii_found = mask_pii(query)
        result["pii_detected"] = pii_found
        step(
            "guardrail:pii_filter", "mask_pii",
            "masked" if pii_found else "ok",
            f"Masked PII types: {pii_found}" if pii_found
            else "No PII detected in query.",
        )

    # 2. Safety guardrail: block queries about other employees' personal data
    blocked, reason = is_cross_employee_query(safe_query, user, USERS)
    if blocked:
        step("guardrail:personal_data", "cross_employee_check", "denied", reason)
        result["status"]     = "denied"
        result["department"] = "SAFETY"
        result["answer"]     = reason
        log_analytics("SAFETY", "denied")
        return finish()
    step("guardrail:personal_data", "cross_employee_check", "ok",
         "Query is about the requester's own data.")

    # 3. Classify which department should handle it
    department, confidence, scores = classify_with_confidence(safe_query)
    result["department"] = department
    result["confidence"] = confidence
    step(
        "router", "classify_intent", "ok",
        f"Routed to {department} with confidence {confidence:.2f} "
        f"(scores: { {k: v for k, v in scores.items() if v} or 'no keyword match, default HR'}).",
    )

    # 4. RBAC check
    if ENABLE_RBAC:
        try:
            enforce_access(user.get("role", "employee"), department)
            step("guardrail:rbac", "enforce_access", "ok",
                 f"Role '{user.get('role', 'employee')}' may access {department}.")
        except AccessDenied as e:
            step("guardrail:rbac", "enforce_access", "denied", str(e))
            result["status"] = "denied"
            result["answer"] = str(e)
            log_analytics(department, "denied")
            return finish()

    # 5. Dispatch to the specialist agent
    agent = AGENTS[department]
    result["answer"] = agent.answer(safe_query, user)
    tools_used = list(getattr(agent, "last_tools", []) or [])
    result["tools_used"] = tools_used
    step(
        f"agent:{department.lower()}", "answer", "ok",
        f"{type(agent).__name__} answered"
        + (f" using tool(s): {', '.join(tools_used)}." if tools_used else "."),
    )
    for tool_name in tools_used:
        step("tools", tool_name, "ok", f"Executed structured tool '{tool_name}'.")

    # 6. Analytics
    log_analytics(department, "ok")

    return finish()
