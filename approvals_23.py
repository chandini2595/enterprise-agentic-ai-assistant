"""
approvals_23.py
---------------
Human-in-the-loop approval workflow. When an employee asks the IT agent
for access to a resource, the agent doesn't grant it - it creates a
pending approval ticket that an IT admin has to decide on.

Interview talking point:
"Not every agent action should be autonomous. Anything that changes
access or spends money needs a human in the loop. This module is the
hook - the agent creates a ticket, an admin reviews it, and only then
does it move forward. In production this becomes a ServiceNow or Jira
workflow; here it's an in-memory list for the demo."
"""

from datetime import datetime, timezone

# In-memory ticket store. In production this is a database or a
# ServiceNow/Jira integration.
_APPROVALS: list[dict] = []


def create_approval(user: dict, resource: str, details: str | None = None) -> dict:
    """Open a new pending approval ticket."""
    tid = f"A{1001 + len(_APPROVALS)}"
    record = {
        "id": tid,
        "requester":   user.get("name"),
        "requester_id": user.get("employee_id"),
        "resource":    resource,
        "details":     details,
        "status":      "pending",   # pending | approved | rejected
        "created_at":  datetime.now(timezone.utc).isoformat(),
        "decided_at":  None,
        "decided_by":  None,
    }
    _APPROVALS.append(record)
    return record


def list_approvals(status: str | None = None) -> list[dict]:
    """List all tickets, optionally filtered by status."""
    if status is None:
        return list(_APPROVALS)
    return [a for a in _APPROVALS if a["status"] == status]


def decide(approval_id: str, approver: dict, approve: bool) -> dict | None:
    """Approve or reject a pending ticket. Idempotent for already-decided tickets."""
    for a in _APPROVALS:
        if a["id"] == approval_id:
            if a["status"] != "pending":
                return a
            a["status"]     = "approved" if approve else "rejected"
            a["decided_at"] = datetime.now(timezone.utc).isoformat()
            a["decided_by"] = approver.get("name")
            return a
    return None


def reset_approvals() -> None:
    """Used by tests to clear state between runs."""
    _APPROVALS.clear()
