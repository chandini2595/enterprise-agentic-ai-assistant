"""
analytics_9.py
--------------
Adoption analytics + admin unanswered-request queue.

Every request is logged (persisted via store_43 - Upstash Redis
when configured, in-memory otherwise) so admins can answer two
questions:

1. How are the agents performing?  -> summary() / agent_performance()
2. Who did NOT get an answer, so a human can follow up?
   -> unanswered() / mark_resolved()

Privacy: only the PII-masked query is stored, never the raw query,
and the queue/overview endpoints that expose it are admin-only
(see main_10.py). Statuses: "ok", "denied" (guardrail/RBAC),
"no_answer" (specialist fallback), "low_confidence" (answered, but
classification confidence below config_1.LOW_CONFIDENCE_THRESHOLD).
The last three are the unanswered queue until an admin resolves them.
"""

import copy
import math
from collections import Counter
from datetime import datetime, timezone

import store_43

# Request log, persisted as one JSON document via store_43 when
# Upstash is configured; plain in-memory list otherwise. Capped so
# the document stays small (oldest entries drop off).
_REQUEST_LOG: list[dict] = []
_NEXT_ID = 1
_COLLECTION = "analytics"
_MAX_ENTRIES = 500


def _load() -> None:
    """Refresh from the persistent store (no-op in-memory mode)."""
    global _REQUEST_LOG, _NEXT_ID
    document = store_43.load_collection(_COLLECTION)
    if isinstance(document, dict):
        _REQUEST_LOG = list(document.get("log") or [])
        _NEXT_ID = int(document.get("next_id") or 1)


def _save() -> None:
    store_43.save_collection(_COLLECTION, {
        "log": _REQUEST_LOG[-_MAX_ENTRIES:],
        "next_id": _NEXT_ID,
    })

UNANSWERED_STATUSES = ("denied", "no_answer", "low_confidence")


def log_request(
    user: dict,
    department: str,
    status: str,
    *,
    masked_query: str | None = None,
    confidence: float | None = None,
    reason: str | None = None,
    tools_used: list | None = None,
    latency_ms: float | None = None,
    event_type: str | None = None,
    metadata: dict | None = None,
) -> dict:
    """Append one request entry and return it.

    ``masked_query`` must already be PII-masked by the caller (the
    router passes the post-guardrail query); the raw query is never
    accepted here.
    """
    global _NEXT_ID
    _load()
    entry = {
        "id": _NEXT_ID,
        "ts": datetime.now(timezone.utc).isoformat(),
        "user": user.get("name"),
        "employee_id": user.get("employee_id"),
        "role": user.get("role"),
        "department": department,
        "status": status,
        "confidence": confidence,
        "masked_query": masked_query,
        "reason": reason,
        "tools_used": list(tools_used or []),
        "latency_ms": latency_ms,
        # Workflow events (e.g. leave_request_submitted/decided) ride
        # the same log so admins can monitor outcomes, not just chats.
        "event_type": event_type or "chat_request",
        "metadata": dict(metadata or {}),
        # Unanswered entries start unresolved so admins can follow up;
        # answered ones need no follow-up (None = not applicable).
        "resolved": False if status in UNANSWERED_STATUSES else None,
        "resolved_by": None,
        "resolved_at": None,
        "resolution_note": None,
    }
    _NEXT_ID += 1
    _REQUEST_LOG.append(entry)
    del _REQUEST_LOG[:-_MAX_ENTRIES]
    _save()
    return copy.deepcopy(entry)


def summary() -> dict:
    """Return aggregate stats for the (admin-only) dashboard."""
    _load()
    total = len(_REQUEST_LOG)
    by_dept = Counter(r["department"] for r in _REQUEST_LOG)
    by_status = Counter(r["status"] for r in _REQUEST_LOG)
    by_event = Counter(r.get("event_type", "chat_request") for r in _REQUEST_LOG)

    # A simple proxy metric: assume each auto-answered ticket saves
    # ~10 minutes of manual triage (estimate, stated in the UI/README).
    minutes_saved = by_status.get("ok", 0) * 10

    return {
        "total_requests": total,
        "by_department": dict(by_dept),
        "by_status": dict(by_status),
        "by_event_type": dict(by_event),
        "estimated_minutes_saved": minutes_saved,
        "unanswered_count": len(unanswered()),
    }


def recent(n: int = 10) -> list[dict]:
    _load()
    return [dict(r) for r in _REQUEST_LOG[-n:]]


def unanswered(
    status_filter: str | None = None,
    department: str | None = None,
) -> list[dict]:
    """Unresolved denied/no-answer/low-confidence entries, newest first.

    This is the admin follow-up queue: people who did not get a
    satisfactory answer. Copies are returned so callers cannot mutate
    the log.
    """
    _load()
    entries = [
        r for r in _REQUEST_LOG
        if r["status"] in UNANSWERED_STATUSES and not r["resolved"]
    ]
    if status_filter:
        entries = [r for r in entries if r["status"] == status_filter]
    if department:
        entries = [
            r for r in entries
            if r["department"].upper() == department.upper()
        ]
    return [dict(r) for r in reversed(entries)]


def mark_resolved(
    entry_id: int,
    admin_user: dict,
    note: str | None = None,
) -> dict | None:
    """Mark an unanswered entry resolved by an admin; None if unknown.

    Idempotent: resolving an already-resolved entry returns it as-is.
    """
    _load()
    for entry in _REQUEST_LOG:
        if entry["id"] == entry_id:
            if not entry["resolved"]:
                entry["resolved"] = True
                entry["resolved_by"] = admin_user.get("name")
                entry["resolved_at"] = datetime.now(
                    timezone.utc
                ).isoformat()
                entry["resolution_note"] = note
                _save()
            return dict(entry)
    return None


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(pct / 100 * len(ordered)) - 1)
    return round(ordered[index], 1)


def agent_performance() -> dict:
    """Per-department (per-agent) performance for the admin overview."""
    _load()
    departments: dict[str, list[dict]] = {}
    for entry in _REQUEST_LOG:
        departments.setdefault(entry["department"], []).append(entry)

    performance = {}
    for department, entries in departments.items():
        by_status = Counter(r["status"] for r in entries)
        latencies = [
            r["latency_ms"] for r in entries if r["latency_ms"] is not None
        ]
        total = len(entries)
        performance[department] = {
            "requests": total,
            "ok": by_status.get("ok", 0),
            "denied": by_status.get("denied", 0),
            "no_answer": by_status.get("no_answer", 0),
            "low_confidence": by_status.get("low_confidence", 0),
            "success_rate": round(by_status.get("ok", 0) / total, 4)
            if total else 0.0,
            "avg_latency_ms": round(sum(latencies) / len(latencies), 1)
            if latencies else None,
            "p95_latency_ms": _percentile(latencies, 95),
        }
    return performance


def snapshot_log() -> dict:
    """Deep-copy state (eval harness isolation)."""
    _load()
    return {"log": copy.deepcopy(_REQUEST_LOG), "next_id": _NEXT_ID}


def restore_log(snapshot: dict) -> None:
    global _REQUEST_LOG, _NEXT_ID
    _REQUEST_LOG = copy.deepcopy(snapshot["log"])
    _NEXT_ID = snapshot["next_id"]
    _save()


def reset_log() -> None:
    """Clear the log and id counter (tests)."""
    global _REQUEST_LOG, _NEXT_ID
    _REQUEST_LOG = []
    _NEXT_ID = 1
    _save()
