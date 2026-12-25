"""
agents_7.py
-----------
Specialist agents - one per department/function.

Each agent follows the same contract:
    answer(query, user) -> str

Agents reach enterprise systems through the structured tool registry
(tools_27.execute_tool) and record which tools they used in
``last_tools`` so the router can include them in the answer trace.

HR / Legal / IT answer employee questions. Automation / QA / Monitoring
cover the intelligent-automation lifecycle: identify and score an
opportunity, evaluate quality (UAT/regression), and monitor adoption.
Policy lookup is a deterministic tool over a curated knowledge base -
deliberately not a RAG/vector-search system.
"""

import re

from llm_client_5 import ask_llm
from tools_27 import execute_tool


class BaseAgent:
    department = ""

    def __init__(self):
        self.last_tools: list[str] = []

    def answer(self, query: str, user: dict) -> str:
        self.last_tools = []
        context = self._gather_context(query, user)
        prompt = (
            f"You are the {self.department} assistant for an enterprise.\n"
            f"CONTEXT: {context}\n"
            f"QUESTION: {query}"
        )
        return ask_llm(prompt)

    def _lookup(self, department: str, query: str) -> str | None:
        self.last_tools.append("lookup_policy")
        result = execute_tool("lookup_policy", department=department, query=query)
        return result["answer"] if result["found"] else None

    def _gather_context(self, query: str, user: dict) -> str:
        hit = self._lookup(self.department, query)
        if hit:
            return hit
        return (
            f"I don't have a specific {self.department} policy for that. "
            f"Please reach out to the {self.department} team directly."
        )


class HRAgent(BaseAgent):
    department = "HR"

    def _gather_context(self, query: str, user: dict) -> str:
        parts = []

        # 1. Static policy from the KB (only if it actually matched)
        kb_hit = self._lookup("HR", query)
        if kb_hit:
            parts.append(kb_hit)

        # 2. Live Workday data if the user is asking about their own leave
        if "leave" in query.lower() and user.get("employee_id"):
            self.last_tools.append("get_leave_balance")
            result = execute_tool(
                "get_leave_balance", employee_id=user["employee_id"]
            )
            parts.append(
                f"Your current leave balance is {result['leave_balance_days']} days."
            )

        # 3. Friendly fallback if neither source had anything useful
        if not parts:
            parts.append(
                "I don't have a specific HR policy for that. "
                "Please reach out to the HR team directly."
            )

        return " ".join(parts)


class LegalAgent(BaseAgent):
    department = "LEGAL"


class ITAgent(BaseAgent):
    """
    The IT agent handles two intents:
      1. Information queries (VPN, password reset, etc.) via the KB.
      2. Access requests - these DON'T get auto-answered; they create a
         pending approval ticket that an IT admin has to decide on.
    """
    department = "IT"

    ACCESS_KEYWORDS = ["need access", "request access", "grant access", "give me access", "give access"]

    def answer(self, query: str, user: dict) -> str:
        from approvals_23 import list_approvals

        self.last_tools = []
        q = query.lower()

        # IT admins asking for pending tickets get the queue in-chat
        if user.get("role") == "it_admin" and ("pending" in q and "approval" in q):
            pending = list_approvals(status="pending")
            if not pending:
                return "No pending approval requests."
            lines = [f"{len(pending)} pending request(s):"]
            for a in pending:
                lines.append(f"- {a['id']}: {a['requester']} wants access to '{a['resource']}'")
            return "\n".join(lines)

        # Employee asking for access -> create an approval ticket via tool
        if any(kw in q for kw in self.ACCESS_KEYWORDS):
            resource = self._extract_resource(query)
            self.last_tools.append("create_access_ticket")
            result = execute_tool(
                "create_access_ticket", user=user, resource=resource
            )
            ticket = result["ticket"]
            return (
                f"Access request submitted for '{resource}'. "
                f"Ticket {ticket['id']} is pending approval from an IT admin. "
                f"You'll be notified once a decision is made."
            )

        # Anything else -> normal KB-grounded answer
        return super().answer(query, user)

    @staticmethod
    def _extract_resource(query: str) -> str:
        q = query.lower()
        for marker in ["access to the ", "access to ", "access ", "permission for "]:
            if marker in q:
                tail = query[q.index(marker) + len(marker):].strip()
                return tail.rstrip("?.!,").strip() or "requested resource"
        return "requested resource"


class AutomationAgent(BaseAgent):
    """Assesses an automation opportunity described in natural language.

    Extracts volume / minutes / error-rate / systems from the query when
    present (otherwise uses stated defaults), scores it with the
    score_automation_opportunity tool, and returns a structured
    assessment: impact, workflow, integrations, controls, risks.
    """
    department = "AUTOMATION"

    DEFAULTS = {
        "volume_per_month": 100,
        "minutes_per_task": 15,
        "error_rate_pct": 5,
        "systems_count": 2,
    }

    def answer(self, query: str, user: dict) -> str:
        self.last_tools = ["score_automation_opportunity"]
        process = self._extract_process(query)
        inputs = self._extract_inputs(query)
        score = execute_tool("score_automation_opportunity", **inputs)

        lines = [
            f"Automation opportunity assessment: {process}",
            "",
            f"Estimated impact: ~{score['hours_saved_per_month']} hours saved/month "
            f"(from ~{score['gross_manual_hours_per_month']} manual hours; "
            "estimate assumes automation absorbs 70% of handling time).",
            f"Priority score: {score['priority_score']}/100 ({score['recommendation_band']})",
            f"Recommendation: {score['recommendation']}",
            "",
            "Recommended workflow:",
            "1. Intake: capture the request via form/chat with structured fields.",
            "2. Validate: check data quality and policy rules before acting.",
            "3. Agent step: classify, enrich, and prepare the transaction via APIs.",
            "4. Human-in-the-loop: a person approves exceptions and any write action.",
            "5. Execute + log: write back to the system of record with a full audit trail.",
            "",
            "Systems to integrate: Workday (HR data), ServiceNow (tickets/approvals), "
            "SharePoint (documents/policy) - via APIs/connectors, mock in this demo.",
            "",
            "Controls: least-privilege service accounts, PII masking before the LLM, "
            "RBAC by role, human approval for writes, audit logging of every action.",
            "",
            "Risks: poor source data, exception-heavy cases, and change management. "
            "Mitigate with a pilot, UAT with the process owners, and adoption monitoring.",
            "",
            f"Inputs used: {inputs['volume_per_month']} tasks/month, "
            f"{inputs['minutes_per_task']} min/task, {inputs['error_rate_pct']}% error rate, "
            f"{inputs['systems_count']} system(s). Share real numbers for a sharper estimate.",
        ]
        return "\n".join(lines)

    @staticmethod
    def _extract_process(query: str) -> str:
        q = query.strip().rstrip("?.!")
        for marker in [
            "automating ", "automate ", "automation of ", "automation for ",
            "assess ", "opportunity for ", "opportunity: ",
        ]:
            idx = q.lower().find(marker)
            if idx != -1:
                tail = q[idx + len(marker):].strip()
                # Drop trailing numbers clause, e.g. ", 500 times a month"
                tail = re.split(r",?\s+\d", tail)[0].strip()
                if tail:
                    return tail
        return "the described process"

    @classmethod
    def _extract_inputs(cls, query: str) -> dict:
        q = query.lower()
        inputs = dict(cls.DEFAULTS)

        m = re.search(r"(\d[\d,]*)\s*(?:times|tasks|requests|invoices|tickets)?\s*(?:per|a|/)\s*month", q)
        if m:
            inputs["volume_per_month"] = int(m.group(1).replace(",", ""))
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:minutes|min)\b", q)
        if m:
            inputs["minutes_per_task"] = float(m.group(1))
        m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:error|errors|rework)?", q)
        if m:
            inputs["error_rate_pct"] = float(m.group(1))
        m = re.search(r"(\d+)\s*systems?\b", q)
        if m:
            inputs["systems_count"] = int(m.group(1))
        return inputs


class QAAgent(BaseAgent):
    """Runs / explains the evaluation harness (UAT + regression)."""
    department = "QA"

    def answer(self, query: str, user: dict) -> str:
        self.last_tools = ["run_evaluation"]
        result = execute_tool("run_evaluation")

        if result.get("nested"):
            return (
                "Evaluation is already running; this request is part of the "
                "golden-case suite itself (routing, guardrails, task completion)."
            )

        lines = [
            "Evaluation summary (golden-case harness):",
            f"Passed {result['passed']}/{result['total']} cases "
            f"({result['pass_rate']:.0%} pass rate).",
        ]
        for category, stats in sorted(result["by_category"].items()):
            lines.append(
                f"- {category}: {stats['passed']}/{stats['total']} passed"
            )
        if result["failures"]:
            lines.append("Failures:")
            for failure in result["failures"]:
                lines.append(
                    f"- {failure['id']}: expected {failure['expected']}, "
                    f"got {failure['actual']}"
                )
        else:
            lines.append("No failures. Safe to promote after UAT sign-off.")
        lines.append(
            "Coverage: intent routing, PII masking, cross-employee denial, "
            "RBAC denial, and tool/task completion."
        )
        return "\n".join(lines)


class MonitoringAgent(BaseAgent):
    """Summarizes adoption analytics and recommends next actions."""
    department = "MONITORING"

    def answer(self, query: str, user: dict) -> str:
        self.last_tools = ["get_adoption_metrics"]
        metrics = execute_tool("get_adoption_metrics")

        total = metrics["total_requests"]
        by_dept = metrics["by_department"]
        by_status = metrics["by_status"]
        denied = by_status.get("denied", 0)
        minutes = metrics["estimated_minutes_saved"]

        dept_text = (
            ", ".join(f"{k}: {v}" for k, v in sorted(by_dept.items()))
            if by_dept else "no requests yet"
        )

        if total == 0:
            recommendation = (
                "No usage yet - seed the pilot with HR/IT champions and "
                "track weekly active users before scaling."
            )
        elif denied / max(total, 1) > 0.3:
            recommendation = (
                "Denial rate is high - review RBAC rules and guardrail "
                "false positives with HR/Legal/IT owners."
            )
        else:
            recommendation = (
                "Adoption looks healthy - expand to the next automation "
                "opportunity and keep monitoring denials and latency."
            )

        return "\n".join([
            "Adoption monitoring summary:",
            f"Total requests: {total}",
            f"By department: {dept_text}",
            f"Denied by guardrails/RBAC: {denied}",
            f"Estimated minutes saved: {minutes} "
            "(estimate: ~10 minutes per auto-answered request).",
            f"Recommendation: {recommendation}",
        ])


# Registry so the router can look up an agent by department
AGENTS = {
    "HR": HRAgent(),
    "LEGAL": LegalAgent(),
    "IT": ITAgent(),
    "AUTOMATION": AutomationAgent(),
    "QA": QAAgent(),
    "MONITORING": MonitoringAgent(),
}
