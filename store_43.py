"""
store_43.py
-----------
Persistent document store for mutable demo state, backed by
Upstash Redis over its REST API when configured, in-memory
otherwise.

Why: on Vercel serverless every request can land on a different
instance, so module-level lists (requests, notifications, leave,
approvals, analytics) appear to vanish between logout/login or
between two users. When the Upstash env vars are present, each
collection is stored as one JSON document under
``ea:v1:<collection>`` and modules load-on-read / save-on-write,
so every instance sees the same state. Without the env vars the
app behaves exactly as before (in-memory; local dev and tests).

Configuration (either pair; Vercel's Upstash integration injects
the KV_* names, a manual Upstash database gives UPSTASH_*):

    UPSTASH_REDIS_REST_URL   + UPSTASH_REDIS_REST_TOKEN
    KV_REST_API_URL          + KV_REST_API_TOKEN

No new dependencies: the REST API is one HTTPS POST per command
using the already-required ``requests`` library.

Concurrency limitation (demo-grade, stated honestly): a
collection is one JSON document, so writes are read-modify-write
of the whole document. Two instances mutating the same
collection at the same instant can lose one update (last write
wins). That is acceptable for this demo's traffic; production
would use per-record keys / transactions in Redis or Postgres
row locks.

Failure behavior: if Redis is configured but unreachable, loads
return None and saves return False, and callers keep using their
in-memory copy (degraded, never a 500). The last error is kept
scrubbed (exception type / HTTP status only - never the URL or
token) for the admin status endpoint.
"""

import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone

import requests

NAMESPACE = "ea:v1"
_TIMEOUT_SECONDS = 5

# Suspension depth > 0 disables persistence entirely (loads and
# saves become no-ops). The eval harness runs suspended so golden
# cases never pollute the shared store.
_SUSPEND_DEPTH = 0

_LAST_OK_AT: str | None = None
_LAST_ERROR: str | None = None
_LAST_ERROR_AT: str | None = None


def _credentials() -> tuple[str, str] | None:
    """(url, token) from either env-var pair, else None."""
    url = (
        os.getenv("UPSTASH_REDIS_REST_URL")
        or os.getenv("KV_REST_API_URL")
        or ""
    ).strip().rstrip("/")
    token = (
        os.getenv("UPSTASH_REDIS_REST_TOKEN")
        or os.getenv("KV_REST_API_TOKEN")
        or ""
    ).strip()
    if url and token:
        return url, token
    return None


def configured() -> bool:
    return _credentials() is not None


def backend() -> str:
    """'upstash' when env-configured (and not suspended), else 'memory'."""
    if _SUSPEND_DEPTH > 0:
        return "memory"
    return "upstash" if configured() else "memory"


def persistence_active() -> bool:
    return backend() == "upstash"


@contextmanager
def suspended():
    """Disable persistence inside the block (eval harness isolation)."""
    global _SUSPEND_DEPTH
    _SUSPEND_DEPTH += 1
    try:
        yield
    finally:
        _SUSPEND_DEPTH -= 1


def _record_ok() -> None:
    global _LAST_OK_AT, _LAST_ERROR
    _LAST_OK_AT = datetime.now(timezone.utc).isoformat()
    _LAST_ERROR = None


def _record_error(message: str) -> None:
    global _LAST_ERROR, _LAST_ERROR_AT
    # Scrubbed by construction: callers pass only an exception type
    # name or an HTTP status, never a URL/token/response body.
    _LAST_ERROR = message
    _LAST_ERROR_AT = datetime.now(timezone.utc).isoformat()


def _command(*args: str):
    """Run one Redis command via Upstash REST; result or raise."""
    creds = _credentials()
    if creds is None:
        raise RuntimeError("persistence not configured")
    url, token = creds
    response = requests.post(
        url,
        json=list(args),
        headers={"Authorization": f"Bearer {token}"},
        timeout=_TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Upstash HTTP {response.status_code}")
    payload = response.json()
    if isinstance(payload, dict) and payload.get("error"):
        raise RuntimeError("Upstash command error")
    return payload.get("result") if isinstance(payload, dict) else None


def load_collection(name: str):
    """Stored JSON document for a collection, or None.

    None means: persistence inactive, key absent (first run), or
    Redis unreachable - in every case the caller keeps its
    in-memory/seed state.
    """
    if not persistence_active():
        return None
    try:
        raw = _command("GET", f"{NAMESPACE}:{name}")
        _record_ok()
    except Exception as exc:  # degraded mode, never raise to caller
        _record_error(f"load {name}: {type(exc).__name__}"
                      + (f" {exc}" if isinstance(exc, RuntimeError) else ""))
        return None
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        _record_error(f"load {name}: corrupt JSON document")
        return None


def save_collection(name: str, document) -> bool:
    """Persist a collection document. True on success (or when
    persistence is inactive, where in-memory is the store)."""
    if not persistence_active():
        return True
    try:
        _command("SET", f"{NAMESPACE}:{name}", json.dumps(document))
        _record_ok()
        return True
    except Exception as exc:  # degraded mode, never raise to caller
        _record_error(f"save {name}: {type(exc).__name__}"
                      + (f" {exc}" if isinstance(exc, RuntimeError) else ""))
        return False


def storage_status() -> dict:
    """Admin-safe status. Booleans/enums/timestamps only - the
    URL, host, and token are never returned."""
    return {
        "backend": backend(),
        "configured": configured(),
        "suspended": _SUSPEND_DEPTH > 0,
        "namespace": NAMESPACE,
        "last_ok_at": _LAST_OK_AT,
        "last_error": _LAST_ERROR,
        "last_error_at": _LAST_ERROR_AT,
    }
