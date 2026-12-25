"""
router_agent_8.py
-----------------
The orchestrator. It is itself an "agent" - its job is to look at an
incoming query, decide which specialist agent should handle it, enforce
RBAC, mask PII, and return a final answer.

Interview talking point:
"This is the heart of the multi-agent design. The router agent doesn't
answer questions itself - it classifies intent, applies guardrails,
dispatches to a specialist, and collects telemetry. This separation of
concerns is what makes the system 'agentic' rather than one giant prompt."
"""

from agents_7 import AGENTS
from pii_filter_3 import mask_pii
from rbac_4 import enforce_access, AccessDenied
from analytics_9 import log_request
from config_1 import ENABLE_PII_FILTER, ENABLE_RBAC, ENABLE_ANALYTICS
from personal_data_guard_24 import is_cross_employee_query
from auth_21 import USERS


# Simple keyword-based classifier. In production this would be an LLM
# call or an embedding-based classifier.
INTENT_KEYWORDS = {
    "HR":    ["leave", "payroll", "benefit", "onboard", "salary", "vacation"],
    "LEGAL": ["nda", "contract", "privacy", "gdpr", "ip", "compliance", "legal"],
    "IT":    ["vpn", "password", "laptop", "software", "wifi", "login", "it",
              "access", "sharepoint", "permission", "grant", "github", "jira",
              "approval", "approvals", "ticket"],
}


def classify_intent(query: str) -> str:
    """Return the best-matching department for a query."""
    q = query.lower()
    scores = {dept: 0 for dept in INTENT_KEYWORDS}
    for dept, words in INTENT_KEYWORDS.items():
        for w in words:
            if w in q:
                scores[dept] += 1

    # Pick the dept with the highest score; default to HR
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "HR"


def route(query: str, user: dict) -> dict:
    """
    Main entry point. Returns a dict with the answer and metadata so the
    API layer can expose it as JSON.
    """
    result = {
        "query": query,
        "user": user.get("name"),
        "department": None,
        "answer": None,
        "pii_detected": [],
        "status": "ok",
    }

    # 1. Guardrail: mask PII before anything else sees the query
    safe_query = query
    if ENABLE_PII_FILTER:
        safe_query, pii_found = mask_pii(query)
        result["pii_detected"] = pii_found

    # 2. Safety guardrail: block queries about other employees' personal data
    blocked, reason = is_cross_employee_query(safe_query, user, USERS)
    if blocked:
        result["status"]     = "denied"
        result["department"] = "SAFETY"
        result["answer"]     = reason
        if ENABLE_ANALYTICS:
            log_request(user, "SAFETY", status="denied")
        return result

    # 3. Classify which department should handle it
    department = classify_intent(safe_query)
    result["department"] = department

    # 3. RBAC check
    if ENABLE_RBAC:
        try:
            enforce_access(user.get("role", "employee"), department)
        except AccessDenied as e:
            result["status"] = "denied"
            result["answer"] = str(e)
            if ENABLE_ANALYTICS:
                log_request(user, department, status="denied")
            return result

    # 4. Dispatch to the specialist agent
    agent = AGENTS[department]
    result["answer"] = agent.answer(safe_query, user)

    # 5. Analytics
    if ENABLE_ANALYTICS:
        log_request(user, department, status="ok")

    return result
