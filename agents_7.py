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
    department = "IT"


# Registry so the router can look up an agent by department
AGENTS = {
    "HR": HRAgent(),
    "LEGAL": LegalAgent(),
    "IT": ITAgent(),
}
