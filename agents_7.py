"""
agents_7.py
-----------
Specialist agents - one per department.

Each agent follows the same contract:
    answer(query, user) -> str

Interview talking point:
"Each agent is a small expert that owns one knowledge domain. It pulls
context from its own KB (and Workday for HR), then asks the LLM to turn
that context into a friendly answer. This is the 'tool-using agent'
pattern - the LLM reasons, the tools fetch grounded facts."
"""

from knowledge_base_2 import search_kb
from llm_client_5 import ask_llm
from workday_connector_6 import get_leave_balance


class BaseAgent:
    department = ""

    def answer(self, query: str, user: dict) -> str:
        context = self._gather_context(query, user)
        prompt = (
            f"You are the {self.department} assistant for an enterprise.\n"
            f"CONTEXT: {context}\n"
            f"QUESTION: {query}"
        )
        return ask_llm(prompt)

    def _gather_context(self, query: str, user: dict) -> str:
        hit = search_kb(self.department, query)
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
        kb_hit = search_kb("HR", query)
        if kb_hit:
            parts.append(kb_hit)

        # 2. Live Workday data if the user is asking about their own leave
        if "leave" in query.lower() and user.get("employee_id"):
            bal = get_leave_balance(user["employee_id"])
            parts.append(f"Your current leave balance is {bal} days.")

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
        from approvals_23 import create_approval, list_approvals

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

        # Employee asking for access -> create an approval ticket
        if any(kw in q for kw in self.ACCESS_KEYWORDS):
            resource = self._extract_resource(query)
            ticket = create_approval(user, resource)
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


# Registry so the router can look up an agent by department
AGENTS = {
    "HR": HRAgent(),
    "LEGAL": LegalAgent(),
    "IT": ITAgent(),
}
