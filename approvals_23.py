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
workflow; here tickets persist via store_43 (Upstash Redis when
configured, in-memory otherwise)."
"""

import copy
from datetime import datetime, timezone

import store_43

# Ticket store, persisted as one JSON document via store_43 when
# Upstash is configured; plain in-memory list otherwise.
_APPROVALS: list[dict] = []
_NEXT_SEQ = 1001
_COLLECTION = "approvals"


def _load() -> None:
    """Refresh from the persistent store (no-op in-memory mode)."""
    global _APPROVALS, _NEXT_SEQ
    document = store_43.load_collection(_COLLECTION)
    if isinstance(document, dict):
        _APPROVALS = list(document.get("approvals") or [])
        _NEXT_SEQ = int(document.get("next_seq") or 1001)


def _save() -> None:
    store_43.save_collection(_COLLECTION, {
        "approvals": _APPROVALS,
        "next_seq": _NEXT_SEQ,
    })


def create_approval(user: dict, resource: str, details: str | None = None) -> dict:
    """Open a new pending approval ticket."""
    global _NEXT_SEQ
    _load()
    tid = f"A{_NEXT_SEQ}"
    _NEXT_SEQ += 1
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
    _save()
    return copy.deepcopy(record)


def list_approvals(status: str | None = None) -> list[dict]:
    """List all tickets, optionally filtered by status."""
    _load()
    if status is None:
        return copy.deepcopy(_APPROVALS)
    return [copy.deepcopy(a) for a in _APPROVALS if a["status"] == status]


def decide(approval_id: str, approver: dict, approve: bool) -> dict | None:
    """Approve or reject a pending ticket. Idempotent for already-decided tickets."""
    _load()
    for a in _APPROVALS:
        if a["id"] == approval_id:
            if a["status"] != "pending":
                return copy.deepcopy(a)
            a["status"]     = "approved" if approve else "rejected"
            a["decided_at"] = datetime.now(timezone.utc).isoformat()
            a["decided_by"] = approver.get("name")
            _save()
            return copy.deepcopy(a)
    return None


def snapshot_approvals() -> dict:
    """Deep-copy state (eval harness isolation)."""
    return {"approvals": copy.deepcopy(_APPROVALS), "next_seq": _NEXT_SEQ}


def restore_approvals(snapshot: dict) -> None:
    global _APPROVALS, _NEXT_SEQ
    _APPROVALS = copy.deepcopy(snapshot["approvals"])
    _NEXT_SEQ = snapshot["next_seq"]
    _save()


def reset_approvals() -> None:
    """Used by tests to clear state between runs."""
    global _APPROVALS, _NEXT_SEQ
    _APPROVALS = []
    _NEXT_SEQ = 1001
    _save()
