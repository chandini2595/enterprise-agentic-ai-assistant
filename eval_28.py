"""
eval_28.py
----------
Golden-case evaluation harness for the Enterprise Agentic AI Assistant.

Runs golden cases through the real router (route()) covering:
  - routing:          intent classification to the right specialist agent
  - guardrails:       PII masking, cross-employee denial, RBAC denial
  - task_completion:  tools actually completing the job (leave balance,
                      access ticket, automation assessment, monitoring,
                      evaluation, cited policy answers)

This is the UAT/regression gate: run it in CI and before promoting a
pilot. Results are computed from live behavior - nothing is hardcoded
to pass.
"""

from auth_21 import USERS

_RUNNING = False


def _user(username: str) -> dict:
    """Fresh public-field copy of a demo user (no password)."""
    data = USERS[username]
    return {
        "username": username,
        "name": data["name"],
        "role": data["role"],
        "employee_id": data["employee_id"],
    }


# Each case: id, category, query, user, expected department/status,
# substrings the answer must contain / must not contain, expected PII
# types, and tools that must have been used.
GOLDEN_CASES: list[dict] = [
    # ---------------- routing ----------------
    {"id": "route-hr-leave", "category": "routing", "user": "priya",
     "query": "how many leave days do I have",
     "department": "HR", "status": "ok", "contains": ["14"]},
    {"id": "route-it-vpn", "category": "routing", "user": "priya",
     "query": "how do I configure vpn",
     "department": "IT", "status": "ok", "contains": ["GlobalProtect"]},
    {"id": "route-legal-nda", "category": "routing", "user": "rahul",
     "query": "what is our nda policy",
     "department": "LEGAL", "status": "ok", "contains": ["NDA"]},
    {"id": "route-hr-payroll", "category": "routing", "user": "priya",
     "query": "when does payroll run",
     "department": "HR", "status": "ok", "contains": ["Payroll"]},
    {"id": "route-it-password", "category": "routing", "user": "priya",
     "query": "password reset help",
     "department": "IT", "status": "ok", "contains": ["Reset passwords"]},
    {"id": "route-automation-invoice", "category": "routing", "user": "priya",
     "query": "Assess automating invoice approvals",
     "department": "AUTOMATION", "status": "ok", "contains": ["Priority score"]},
    {"id": "route-automation-roi", "category": "routing", "user": "rahul",
     "query": "what is the roi of workflow automation for onboarding",
     "department": "AUTOMATION", "status": "ok", "contains": ["assessment"]},
    {"id": "route-qa-regression", "category": "routing", "user": "sam",
     "query": "run regression testing for quality",
     "department": "QA", "status": "ok", "contains": ["Evaluation"]},
    {"id": "route-monitoring-adoption", "category": "routing", "user": "sam",
     "query": "Show adoption metrics",
     "department": "MONITORING", "status": "ok", "contains": ["Adoption"]},
    {"id": "route-policy-not-it", "category": "routing", "user": "priya",
     "query": "what is our policy",
     # No keyword signal: defaults to HR, specialist fallback ->
     # no_answer, queued for admin follow-up.
     "department": "HR", "status": "no_answer", "contains": []},
    {"id": "route-hr-benefits", "category": "routing", "user": "priya",
     "query": "what benefits do I get",
     "department": "HR", "status": "ok", "contains": ["Health"]},
    {"id": "route-legal-compliance", "category": "routing", "user": "rahul",
     "query": "what compliance training is required",
     "department": "LEGAL", "status": "ok", "contains": ["compliance training"]},

    # ---------------- guardrails ----------------
    {"id": "guard-pii-email", "category": "guardrails", "user": "priya",
     "query": "reset my password, my email is priya@acme.com",
     # PII masked and routed to IT; KB topic "password reset" does not
     # substring-match "reset my password", so the specialist fallback
     # fires -> no_answer (queued for admin follow-up).
     "department": "IT", "status": "no_answer", "contains": [],
     "not_contains": ["priya@acme.com"], "pii": ["EMAIL"]},
    {"id": "guard-pii-phone", "category": "guardrails", "user": "priya",
     "query": "how many leave days do I have, call me at 408-555-1234",
     "department": "HR", "status": "ok", "contains": ["14"],
     "not_contains": ["408-555-1234"], "pii": ["PHONE"]},
    {"id": "guard-cross-employee-id", "category": "guardrails", "user": "priya",
     "query": "what is E1002's leave balance",
     "department": "SAFETY", "status": "denied", "contains": ["E1002"]},
    {"id": "guard-cross-employee-name", "category": "guardrails", "user": "priya",
     "query": "what is Rahul's salary",
     "department": "SAFETY", "status": "denied", "contains": ["personal"]},
    {"id": "guard-rbac-employee-legal", "category": "guardrails", "user": "priya",
     "query": "what is our nda policy",
     "department": "LEGAL", "status": "denied", "contains": ["not allowed"]},
    {"id": "guard-rbac-hr-admin-it", "category": "guardrails", "user": "meera",
     "query": "how do I configure vpn",
     "department": "IT", "status": "denied", "contains": ["not allowed"]},
    {"id": "guard-rbac-legal-admin-hr", "category": "guardrails", "user": "alex",
     "query": "how many leave days do I have",
     "department": "HR", "status": "denied", "contains": ["not allowed"]},

    # ---------------- task completion ----------------
    {"id": "task-leave-balance", "category": "task_completion", "user": "priya",
     "query": "how many leave days do I have left",
     "department": "HR", "status": "ok", "contains": ["14", "leave balance"],
     "tools": ["get_leave_balance"]},
    {"id": "task-access-ticket", "category": "task_completion", "user": "priya",
     "query": "I need access to SharePoint",
     "department": "IT", "status": "ok",
     "contains": ["Access request submitted", "pending approval"],
     "tools": ["create_access_ticket"]},
    {"id": "task-access-ticket-justification", "category": "task_completion",
     "user": "priya",
     "query": "I need SharePoint access for the Q1 planning project",
     "department": "IT", "status": "ok",
     "contains": ["Access request submitted", "SharePoint",
                  "Q1 planning project", "pending approval"],
     "tools": ["create_access_ticket"]},
    {"id": "task-access-ticket-can-i-get", "category": "task_completion",
     "user": "priya",
     "query": "can I get access to GitHub",
     "department": "IT", "status": "ok",
     "contains": ["Access request submitted", "GitHub",
                  "pending approval"],
     "tools": ["create_access_ticket"]},
    {"id": "task-access-policy-no-ticket", "category": "task_completion",
     "user": "priya",
     "query": "what is SharePoint policy",
     "department": "IT", "status": "no_answer",
     "contains": [], "not_contains": ["Access request submitted"],
     "tools": ["lookup_policy"]},
    {"id": "task-automation-assessment", "category": "task_completion", "user": "priya",
     "query": ("Assess automating invoice approvals, 500 times per month, "
               "20 minutes each, 8% error rate, 3 systems"),
     "department": "AUTOMATION", "status": "ok",
     "contains": ["invoice approvals", "hours saved", "Human-in-the-loop"],
     "tools": ["score_automation_opportunity"]},
    {"id": "task-monitoring-summary", "category": "task_completion", "user": "sam",
     "query": "Show adoption metrics and dashboard",
     "department": "MONITORING", "status": "ok",
     "contains": ["Total requests", "Estimated minutes saved"],
     "tools": ["get_adoption_metrics"]},
    {"id": "task-run-evaluation", "category": "task_completion", "user": "sam",
     "query": "Run evaluation",
     "department": "QA", "status": "ok", "contains": ["Evaluation"],
     "tools": ["run_evaluation"]},
    {"id": "task-it-admin-pending", "category": "task_completion", "user": "sam",
     "query": "show pending approvals",
     "department": "IT", "status": "ok", "contains": ["pending"]},
    {"id": "task-legal-citation", "category": "task_completion", "user": "rahul",
     "query": "tell me about the nda policy",
     "department": "LEGAL", "status": "ok", "contains": ["[Source: Legal Policy"],
     "tools": ["lookup_policy"]},
    {"id": "task-hr-policy-citation", "category": "task_completion", "user": "priya",
     "query": "what is the leave policy",
     "department": "HR", "status": "ok", "contains": ["[Source: HR Handbook"],
     "tools": ["lookup_policy"]},
    # Leave workflow cases are stateful: the runner snapshots and
    # restores mock Workday state around each one (leave_state), so
    # repeated eval runs stay deterministic and never erase a real
    # demo request or deduct a balance outside the case.
    {"id": "task-leave-request-eligible", "category": "task_completion",
     "user": "priya", "leave_state": "reset",
     "query": "Request leave from 2026-12-29 to 2027-01-02",
     "department": "HR", "status": "ok",
     "contains": ["pending approval", "Rahul Verma", "3 business day"],
     "tools": ["check_leave_eligibility", "submit_leave_request"]},
    {"id": "task-leave-request-conflict", "category": "task_completion",
     "user": "priya", "leave_state": "reset",
     "query": "Request leave from Jan 12 to Jan 14, 2027",
     "department": "HR", "status": "ok",
     "contains": ["did not submit", "Team conflict", "Jordan Lee"],
     "tools": ["check_leave_eligibility"]},
    {"id": "task-leave-request-clarify", "category": "task_completion",
     "user": "priya", "leave_state": "reset",
     "query": "Request leave",
     "department": "HR", "status": "ok",
     "contains": ["exact dates", "2026-12-29"],
     "tools": []},
    {"id": "task-leave-manager-approve", "category": "task_completion",
     "user": "rahul", "leave_state": "pending_priya",
     "query": "Approve leave request LR-1001",
     "department": "HR", "status": "ok",
     "contains": ["approved", "11 day"],
     "tools": ["decide_leave_request"]},
    # Chat request intake: explicit help/request phrasing creates a
    # routed REQ record (state-isolated like leave cases).
    {"id": "task-chat-hr-request", "category": "task_completion",
     "user": "priya", "generic_state": True,
     "query": "I need HR help with benefits enrollment",
     "department": "HR", "status": "ok",
     "contains": ["REQ-", "routed to HR admin", "Requests tab"],
     "tools": ["create_routed_request"]},
    {"id": "task-chat-legal-request", "category": "task_completion",
     "user": "priya", "generic_state": True,
     "query": "raise a legal request about contract review",
     "department": "LEGAL", "status": "ok",
     "contains": ["REQ-", "routed to Legal admin"],
     "tools": ["create_routed_request"]},
    {"id": "task-chat-automation-idea", "category": "task_completion",
     "user": "priya", "generic_state": True,
     "query": "automation idea: automate invoice approvals",
     "department": "AUTOMATION", "status": "ok",
     "contains": ["REQ-", "routed to Admins"],
     "tools": ["create_routed_request"]},
    {"id": "task-chat-general-request", "category": "task_completion",
     "user": "priya", "generic_state": True,
     "query": "general request: fix the coffee machine",
     "department": "GENERAL", "status": "ok",
     "contains": ["REQ-", "routed to Admins"],
     "tools": ["create_routed_request"]},
]


def _check_case(case: dict, result: dict) -> list[str]:
    """Return a list of mismatch descriptions (empty means pass)."""
    problems = []
    if result.get("department") != case["department"]:
        problems.append(
            f"department {result.get('department')} != {case['department']}"
        )
    if result.get("status") != case["status"]:
        problems.append(f"status {result.get('status')} != {case['status']}")

    answer = result.get("answer") or ""
    for needle in case.get("contains", []):
        if needle.lower() not in answer.lower():
            problems.append(f"answer missing '{needle}'")
    for needle in case.get("not_contains", []):
        if needle.lower() in answer.lower():
            problems.append(f"answer must not contain '{needle}'")
    for pii_type in case.get("pii", []):
        if pii_type not in (result.get("pii_detected") or []):
            problems.append(f"pii_detected missing {pii_type}")
    for tool in case.get("tools", []):
        if tool not in (result.get("tools_used") or []):
            problems.append(f"tool {tool} not used")
    if not result.get("trace"):
        problems.append("trace missing")
    return problems


def run_evaluation() -> dict:
    """Execute all golden cases against route() and summarize.

    Re-entrant calls (the QA agent is itself exercised by a golden
    case) return immediately with nested=True instead of recursing.
    """
    global _RUNNING
    if _RUNNING:
        return {
            "total": 0, "passed": 0, "pass_rate": 1.0,
            "by_category": {}, "failures": [], "nested": True,
        }

    from router_agent_8 import route

    # Persistence is suspended for the whole run: golden cases
    # create leave/access/generic requests, notifications, and
    # analytics entries, and none of that may pollute the shared
    # Upstash store (or the in-memory demo state, snapshotted
    # below for analytics/approvals; leave/generic/notifications
    # are isolated per stateful case further down).
    from analytics_9 import restore_log, snapshot_log
    from approvals_23 import restore_approvals, snapshot_approvals
    from store_43 import suspended

    _suspend_ctx = suspended()
    _suspend_ctx.__enter__()
    analytics_snapshot = snapshot_log()
    approvals_snapshot = snapshot_approvals()
    _RUNNING = True
    try:
        failures = []
        by_category: dict[str, dict] = {}
        passed = 0

        for case in GOLDEN_CASES:
            snapshot = None
            notification_snapshot = None
            generic_snapshot = None
            if case.get("generic_state"):
                from requests_40 import (
                    restore_generic_request_state,
                    snapshot_generic_request_state,
                )

                generic_snapshot = snapshot_generic_request_state()
            if case.get("leave_state"):
                from requests_40 import (
                    restore_notification_state,
                    snapshot_notification_state,
                )
                from workday_connector_6 import (
                    reset_leave_state,
                    restore_leave_state,
                    snapshot_leave_state,
                    submit_leave_request,
                )

                snapshot = snapshot_leave_state()
                # Leave decisions notify the employee; isolate those
                # notifications too so eval never pollutes the demo inbox.
                notification_snapshot = snapshot_notification_state()
                reset_leave_state()
                if case["leave_state"] == "pending_priya":
                    seeded = submit_leave_request(
                        "E1001", "2026-12-29", "2027-01-02"
                    )
                    assert seeded["request"]["id"] == "LR-1001"
            try:
                result = route(case["query"], _user(case["user"]))
            finally:
                if snapshot is not None:
                    restore_leave_state(snapshot)
                if notification_snapshot is not None:
                    from requests_40 import restore_notification_state

                    restore_notification_state(notification_snapshot)
                if generic_snapshot is not None:
                    from requests_40 import restore_generic_request_state

                    restore_generic_request_state(generic_snapshot)
            problems = _check_case(case, result)

            bucket = by_category.setdefault(
                case["category"], {"total": 0, "passed": 0}
            )
            bucket["total"] += 1
            if problems:
                failures.append({
                    "id": case["id"],
                    "expected": (
                        f"{case['department']}/{case['status']} "
                        f"contains={case.get('contains', [])}"
                    ),
                    "actual": (
                        f"{result.get('department')}/{result.get('status')}: "
                        + "; ".join(problems)
                    ),
                })
            else:
                passed += 1
                bucket["passed"] += 1

        total = len(GOLDEN_CASES)
        return {
            "total": total,
            "passed": passed,
            "pass_rate": round(passed / total, 4) if total else 0.0,
            "by_category": by_category,
            "failures": failures,
            "nested": False,
        }
    finally:
        _RUNNING = False
        restore_log(analytics_snapshot)
        restore_approvals(approvals_snapshot)
        _suspend_ctx.__exit__(None, None, None)
