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
from datetime import date

from llm_client_5 import ask_llm
from tools_27 import ToolError, execute_tool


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
    """HR self-service + leave-request workflow.

    Leave flow (human-in-the-loop, no direct write):
      parse dates -> check_leave_eligibility tool -> if eligible,
      submit_leave_request tool creates a PENDING request for the
      assigned manager -> approval (API/UI/chat) is the only path
      that deducts the mock Workday balance.
    """

    department = "HR"

    _MONTHS = {
        "jan": 1, "january": 1, "feb": 2, "february": 2,
        "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5,
        "jun": 6, "june": 6, "jul": 7, "july": 7,
        "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
        "oct": 10, "october": 10, "nov": 11, "november": 11,
        "dec": 12, "december": 12,
    }

    # ------------------------------------------------------------------
    # Intent helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _is_leave_request_intent(q: str) -> bool:
        if re.search(r"\b(approve|reject)\b.*\blr-\d+\b", q):
            return False  # manager decision, handled separately
        patterns = [
            r"\b(request|book|apply for|take|schedule|submit)\b.*\b(leave|pto|vacation|time off)\b",
            r"\b(leave|pto|vacation|time off)\b.*\b(request|from|between)\b",
            r"\bi (need|want) (leave|pto|vacation|time off)\b",
            r"^request leave\b",
        ]
        return any(re.search(pattern, q) for pattern in patterns)

    @staticmethod
    def _is_my_requests_intent(q: str) -> bool:
        return bool(re.search(
            r"\b(my|mine)\b.*\b(leave|pto|vacation)\b.*\b(request|requests|status)\b"
            r"|\bleave requests?\b.*\b(status|mine|my)\b"
            r"|\bstatus of my\b.*\b(leave|request)\b",
            q,
        ))

    @classmethod
    def _parse_leave_dates(cls, query: str) -> tuple[date, date] | None:
        """Parse ISO or month-name date ranges; None if ambiguous.

        Supports:
          2026-12-29 to 2027-01-02 / 2026-12-29 - 2027-01-02
          Dec 29 to Jan 2 / December 29, 2026 through January 2, 2027
          a single explicit date (one-day request)
        Missing years are inferred from today; an end month earlier
        than the start month rolls into the next year (Dec -> Jan).
        """
        q = query.strip()

        iso = re.findall(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", q)
        if iso:
            try:
                dates = [date(int(y), int(m), int(d)) for y, m, d in iso[:2]]
            except ValueError:
                return None
            return dates[0], dates[-1]

        month_alt = "|".join(sorted(cls._MONTHS, key=len, reverse=True))
        found = re.findall(
            rf"\b({month_alt})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?"
            rf"(?:\s*,?\s*(20\d{{2}}))?\b",
            q.lower(),
        )
        if not found:
            return None
        today = date.today()
        parsed: list[date] = []
        for index, (month_name, day_text, year_text) in enumerate(found[:2]):
            month = cls._MONTHS[month_name]
            day = int(day_text)
            if year_text:
                year = int(year_text)
            elif index == 0:
                year = today.year
                # A bare past month/day almost certainly means next
                # year's occurrence (e.g. asking in Dec for Jan leave).
                try:
                    candidate = date(year, month, day)
                except ValueError:
                    return None
                if candidate < today:
                    year += 1
            else:
                year = parsed[0].year
                if month < parsed[0].month:
                    year += 1
            try:
                parsed.append(date(year, month, day))
            except ValueError:
                return None
        return parsed[0], parsed[-1]

    @staticmethod
    def _extract_reason(query: str) -> str | None:
        match = re.search(
            r"\breason\s*:\s*(.+)$", query, flags=re.IGNORECASE
        )
        if not match:
            return None
        reason = match.group(1).strip().rstrip(".")
        return reason[:200] or None

    # ------------------------------------------------------------------
    # Workflow answers
    # ------------------------------------------------------------------
    def _leave_request_answer(self, query: str, user: dict) -> str:
        employee_id = user.get("employee_id")
        if not employee_id:
            return (
                "I can submit leave only for your own employee record, "
                "and your session has no employee ID. Please sign in "
                "with your employee account."
            )
        parsed = self._parse_leave_dates(query)
        if parsed is None:
            return (
                "I can request leave for you, but I need exact dates "
                "so I don't guess. Please reply with a range like: "
                "\"Request leave from 2026-12-29 to 2027-01-02\" "
                "(or \"Request leave from Dec 29 to Jan 2\"). I'll "
                "check your balance, company holidays, and team "
                "conflicts, then send it to your manager for approval."
            )
        start, end = parsed

        self.last_tools.append("check_leave_eligibility")
        try:
            eligibility = execute_tool(
                "check_leave_eligibility",
                employee_id=employee_id,
                start_date=start.isoformat(),
                end_date=end.isoformat(),
            )
        except ToolError as e:
            return f"I couldn't validate those dates: {e}"

        holiday_text = (
            "; company holiday(s) excluded: "
            + ", ".join(
                f"{h['date']} ({h['name']})"
                for h in eligibility["holidays_in_range"]
            )
            if eligibility["holidays_in_range"] else ""
        )
        summary = (
            f"{start.isoformat()} to {end.isoformat()} is "
            f"{eligibility['business_days']} business day(s)"
            f"{holiday_text}. Balance: "
            f"{eligibility['balance_before']} day(s) now, "
            f"{eligibility['projected_balance_after']} after approval."
        )

        if not eligibility["eligible"]:
            reasons = "\n".join(
                f"- {reason}" for reason in eligibility["reasons"]
            )
            return (
                "I checked eligibility and did not submit a request.\n"
                f"{summary}\nWhy:\n{reasons}\n"
                "Try different dates, or contact HR if you believe "
                "this is wrong."
            )

        self.last_tools.append("submit_leave_request")
        kwargs = {
            "employee_id": employee_id,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        }
        reason = self._extract_reason(query)
        if reason:
            kwargs["reason"] = reason
        result = execute_tool("submit_leave_request", **kwargs)
        if not result.get("created"):
            reasons = "\n".join(
                f"- {item}" for item in result.get("reasons", [])
            )
            return (
                "I re-checked eligibility and did not submit a "
                f"request.\n{summary}\nWhy:\n{reasons}"
            )
        request = result["request"]
        return (
            f"Leave request {request['id']} submitted and pending "
            "approval.\n"
            f"{summary}\n"
            f"Sent to {request['manager_name']} for approval "
            "(mock email/Teams notification queued). Your balance "
            "will be deducted in Workday only if approved; I'll "
            "record the decision in the audit trail and notify you."
        )

    def _my_requests_answer(self, user: dict) -> str:
        employee_id = user.get("employee_id")
        if not employee_id:
            return "Your session has no employee ID, so I can't list leave requests."
        self.last_tools.append("get_my_leave_requests")
        result = execute_tool(
            "get_my_leave_requests", employee_id=employee_id
        )
        lines = [
            f"Your leave balance is {result['leave_balance_days']} day(s)."
        ]
        if not result["requests"]:
            lines.append("You have no leave requests yet.")
        else:
            lines.append("Your leave requests:")
            for req in result["requests"][:10]:
                lines.append(
                    f"- {req['id']}: {req['start_date']} to "
                    f"{req['end_date']} ({req['business_days']} "
                    f"business day(s)) — {req['status']}"
                    + (
                        f", decided by {req['decided_by']}"
                        if req.get("decided_by") else
                        f", awaiting {req.get('manager_name')}"
                    )
                )
        return "\n".join(lines)

    def _decide_answer(self, query: str, user: dict) -> str | None:
        match = re.search(
            r"\b(approve|reject)\b.*?\b(LR-\d+)\b",
            query,
            flags=re.IGNORECASE,
        )
        if not match:
            return None
        decision, request_id = match.group(1).lower(), match.group(2).upper()
        if not user.get("employee_id"):
            return "Your session has no employee ID, so you can't decide leave requests."
        self.last_tools.append("decide_leave_request")
        kwargs = {
            "request_id": request_id,
            "manager_id": user["employee_id"],
            "decision": decision,
        }
        if user.get("role"):
            kwargs["decider_role"] = user["role"]
        try:
            result = execute_tool("decide_leave_request", **kwargs)
        except PermissionError as e:
            return f"Not authorized: {e}"
        except LookupError as e:
            return str(e)
        except ToolError as e:
            return f"I couldn't decide that request: {e}"
        if not result.get("ok"):
            return result.get("error", "The decision could not be completed.")
        req = result["request"]
        already = " (already decided; no duplicate write-back)" \
            if result.get("already_decided") else ""
        return (
            f"Leave request {req['id']} for {req['employee_name']} "
            f"({req['start_date']} to {req['end_date']}) is "
            f"{req['status']}{already}. Balance after decision: "
            f"{result['balance_after']} day(s). Employee notification "
            "queued (mock email/Teams); audit trail updated."
        )

    def answer(self, query: str, user: dict) -> str:
        self.last_tools = []
        q = query.lower()

        decided = self._decide_answer(query, user)
        if decided is not None:
            return decided
        if self._is_my_requests_intent(q):
            return self._my_requests_answer(user)
        if self._is_leave_request_intent(q):
            return self._leave_request_answer(query, user)
        return super().answer(query, user)

    def _gather_context(self, query: str, user: dict) -> str:
        q = query.lower()
        parts = []

        # Policy/KB first (cited). Balance only when actually asked,
        # so "leave policy" stays a pure cited-policy answer.
        kb_hit = self._lookup("HR", query)
        if kb_hit:
            parts.append(kb_hit)

        asks_balance = bool(re.search(
            r"\b(balance|how many|days? (do i have|left|remaining))\b", q
        )) and ("leave" in q or "pto" in q or "vacation" in q)
        if asks_balance and user.get("employee_id"):
            self.last_tools.append("get_leave_balance")
            result = execute_tool(
                "get_leave_balance", employee_id=user["employee_id"]
            )
            parts.append(
                f"Your current leave balance is {result['leave_balance_days']} days."
            )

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

    # Explicit access-request phrasing, in either word order:
    #   "I need access to SharePoint for the Q1 project"
    #   "I need SharePoint access for the Q1 project"
    #   "request access to Jira", "can I get access to GitHub?"
    # Captures the system/resource and an optional justification
    # ("for ..." / "because ...") for the approval ticket.
    _ACCESS_PATTERNS = [
        re.compile(
            r"^(?:please\s+)?(?:i\s+)?(?:need|want|request|requesting|"
            r"require|asking\s+for)\s+(?:access|permission)\s+"
            r"(?:to|for)\s+(?:the\s+)?(?P<resource>.+?)(?:\s+(?:for|because|so\s+that|to\s+work\s+on)\s+(?P<justification>.+?))?\s*$",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?:please\s+)?(?:i\s+)?(?:need|want|request|requesting|"
            r"require)\s+(?:the\s+)?(?P<resource>.+?)\s+"
            r"(?:access|permission)(?:\s+(?:for|because|so\s+that|to\s+work\s+on)\s+(?P<justification>.+?))?\s*$",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?:please\s+)?(?:can|could|may)\s+i\s+(?:get|have)\s+"
            r"(?:access|permission)\s+(?:to|for)\s+(?:the\s+)?"
            r"(?P<resource>.+?)(?:\s+(?:for|because|so\s+that|to\s+work\s+on)\s+(?P<justification>.+?))?\s*$",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?:please\s+)?(?:can|could|may)\s+i\s+(?:get|have)\s+"
            r"(?:the\s+)?(?P<resource>.+?)\s+(?:access|permission)(?:\s+(?:for|because|so\s+that|to\s+work\s+on)\s+(?P<justification>.+?))?\s*$",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?:please\s+)?(?:grant|give)\s+(?:me\s+)?"
            r"(?:access|permission)\s+(?:to|for)\s+(?:the\s+)?"
            r"(?P<resource>.+?)(?:\s+(?:for|because|so\s+that|to\s+work\s+on)\s+(?P<justification>.+?))?\s*$",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?:please\s+)?(?:grant|give)\s+me\s+(?:the\s+)?"
            r"(?P<resource>.+?)\s+(?:access|permission)(?:\s+(?:for|because|so\s+that|to\s+work\s+on)\s+(?P<justification>.+?))?\s*$",
            re.IGNORECASE,
        ),
    ]

    # Information questions about access stay Q&A, never tickets.
    _ACCESS_INFO_MARKERS = (
        "policy", "how do i", "how to", "what is", "what's",
        "who can", "who approves", "process for",
    )

    @classmethod
    def parse_access_request(cls, query: str) -> dict | None:
        """Return {resource, justification} for an access request.

        Returns None for policy/information questions and anything
        that is not an explicit request, so those stay KB Q&A.
        """
        text = (query or "").strip().rstrip("?.!").strip()
        if not text:
            return None
        lowered = text.lower()
        if any(marker in lowered for marker in cls._ACCESS_INFO_MARKERS):
            return None
        for pattern in cls._ACCESS_PATTERNS:
            match = pattern.match(text)
            if not match:
                continue
            tail = (match.group("resource") or "").strip()
            resource, split_justification = cls._split_justification(tail)
            justification = (
                (match.group("justification") or "").strip(" ,")
                or split_justification
            )
            resource = resource.strip(" ,").removesuffix(" please").strip()
            if not resource or resource.lower() in {
                "access", "permission", "help", "it",
            }:
                return None
            return {
                "resource": resource,
                "justification": justification,
            }
        return None

    @staticmethod
    def _split_justification(tail: str) -> tuple[str, str | None]:
        """Split 'SharePoint for the Q1 project' into system + reason."""
        match = re.search(
            r"\s+(?:for|because|so\s+that|to\s+work\s+on)\s+",
            tail,
            flags=re.IGNORECASE,
        )
        if not match:
            return tail, None
        resource = tail[:match.start()].strip()
        justification = tail[match.end():].strip(" ,")
        if not resource or not justification:
            return tail, None
        return resource, justification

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
                line = (
                    f"- {a['id']}: {a['requester']} wants access "
                    f"to '{a['resource']}'"
                )
                if a.get("details"):
                    line += f" ({a['details']})"
                lines.append(line)
            return "\n".join(lines)

        # Employee asking for access -> create an approval ticket via tool
        parsed = self.parse_access_request(query)
        if parsed:
            resource = parsed["resource"]
            justification = parsed["justification"]
            details = (
                f"Justification: {justification}" if justification else None
            )
            self.last_tools.append("create_access_ticket")
            tool_args = {"user": user, "resource": resource}
            if details:
                tool_args["details"] = details
            result = execute_tool("create_access_ticket", **tool_args)
            ticket = result["ticket"]
            reason = f" for {justification}" if justification else ""
            return (
                f"Access request submitted for '{resource}'{reason}. "
                f"Ticket {ticket['id']} is pending approval from an IT admin. "
                f"You'll be notified once a decision is made."
            )

        # Anything else -> normal KB-grounded answer
        return super().answer(query, user)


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
