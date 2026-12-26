"""
router_agent_8.py
-----------------
Intent classification for the orchestrator. The orchestration itself
(guardrails -> classify -> RBAC -> specialist dispatch -> analytics)
now runs as a LangGraph StateGraph in langgraph_agent_31.py; route()
below is the stable entry point the API, eval harness, and tests call.

The trace (result["trace"]) makes every decision auditable: PII
guardrail, cross-employee guard, intent classification with a
confidence score, RBAC, agent dispatch, tools used, and analytics
logging - plus total latency. The UI renders it as a collapsible
"How it answered" panel.
"""

import re


# Keyword classifier with word-boundary matching, so "it" no longer
# matches inside "policy" / "what is". Multi-word phrases and the
# lifecycle intents carry extra weight. In production this would be an
# LLM call or an embedding-based classifier.
INTENT_KEYWORDS = {
    "HR":    ["leave", "leave request", "request leave", "book leave",
              "apply for leave", "time off", "payroll", "benefit",
              "benefits", "onboard", "onboarding", "salary",
              "vacation", "pto", "holiday", "holidays"],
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
    Main entry point. Delegates to the LangGraph StateGraph in
    langgraph_agent_31.py and returns its result dict: answer,
    department, status, confidence, tools_used, the ordered trace of
    graph nodes, and total latency.

    The import is lazy: langgraph_agent_31 imports classify_with_confidence
    from this module, so importing it at module load would be circular.
    """
    from langgraph_agent_31 import run_graph

    return run_graph(query, user)
