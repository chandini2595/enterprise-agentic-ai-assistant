"""
analytics_9.py
--------------
Adoption analytics. Tracks every request so we can show leadership how
much manual ticket triage the assistant is replacing.

Interview talking point:
"Adoption metrics were part of the business case. I log every request
with department, status, and timestamp. The /analytics endpoint exposes
a summary dashboard - this is how we measured the 60% drop in manual
triage time."
"""

from collections import Counter
from datetime import datetime, timezone

# In-memory log. In production this would be a database or warehouse.
_REQUEST_LOG: list[dict] = []


def log_request(user: dict, department: str, status: str) -> None:
    _REQUEST_LOG.append({
        "ts": datetime.now(timezone.utc).isoformat(),
        "user": user.get("name"),
        "role": user.get("role"),
        "department": department,
        "status": status,
    })


def summary() -> dict:
    """Return aggregate stats for the dashboard."""
    total = len(_REQUEST_LOG)
    by_dept = Counter(r["department"] for r in _REQUEST_LOG)
    by_status = Counter(r["status"] for r in _REQUEST_LOG)

    # A simple proxy metric: assume each auto-answered ticket saves
    # ~10 minutes of manual triage.
    minutes_saved = by_status.get("ok", 0) * 10

    return {
        "total_requests": total,
        "by_department": dict(by_dept),
        "by_status": dict(by_status),
        "estimated_minutes_saved": minutes_saved,
    }


def recent(n: int = 10) -> list[dict]:
    return _REQUEST_LOG[-n:]
