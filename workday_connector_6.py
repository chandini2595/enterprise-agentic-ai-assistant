"""
workday_connector_6.py
----------------------
Workday connector. Runs in two modes, picked by WORKDAY_MODE in config:

  mock  -> in-memory dict, used for demos and tests.
  real  -> live calls to Workday REST API over OAuth 2.0.

Interview talking point:
"I kept one connector interface - get_employee, get_leave_balance,
apply_leave - and hid the transport behind it. In demos I run against a
mock, but the same code path hits the real Workday REST API when the
environment variables are set. That's the only piece that changes
between dev and prod."

------------------------------------------------------------------
REAL WORKDAY SETUP (one-time, done by a Workday admin):
  1. Create an Integration System User (ISU) in Workday.
  2. Put it in an Integration System Security Group with the domains
     you need (e.g. "Worker Data: Time Off").
  3. Register an "API Client for Integrations" to get:
        - client_id
        - client_secret
        - refresh_token
        - token_endpoint
  4. Export these as env vars (see .env.example).
------------------------------------------------------------------
"""

import time
from typing import Any

from config_1 import (
    WORKDAY_MODE,
    WORKDAY_TENANT,
    WORKDAY_HOST,
    WORKDAY_CLIENT_ID,
    WORKDAY_CLIENT_SECRET,
    WORKDAY_REFRESH_TOKEN,
)


# ---------------------------------------------------------------------------
# MOCK MODE - in-memory data, keeps demos runnable without credentials
# ---------------------------------------------------------------------------
_WORKDAY_DB = {
    "E1001": {
        "name": "Priya Sharma",
        "manager": "Rahul Verma",
        "leave_balance": 14,
        "hire_date": "2022-03-15",
        "role": "employee",
    },
    "E1002": {
        "name": "Alex Chen",
        "manager": "Rahul Verma",
        "leave_balance": 7,
        "hire_date": "2021-07-01",
        "role": "manager",
    },
}


def _mock_get_employee(employee_id: str) -> dict:
    return _WORKDAY_DB.get(employee_id, {})


def _mock_get_leave_balance(employee_id: str) -> int:
    return _WORKDAY_DB.get(employee_id, {}).get("leave_balance", 0)


def _mock_apply_leave(employee_id: str, days: int) -> dict:
    emp = _WORKDAY_DB.get(employee_id)
    if not emp:
        return {"ok": False, "error": "employee not found"}
    if emp["leave_balance"] < days:
        return {"ok": False, "error": "insufficient balance"}
    emp["leave_balance"] -= days
    return {"ok": True, "remaining": emp["leave_balance"]}


# ---------------------------------------------------------------------------
# REAL MODE - OAuth 2.0 + Workday REST API
# ---------------------------------------------------------------------------
# Simple in-process token cache so we don't re-auth on every call.
_token_cache: dict[str, Any] = {"access_token": None, "expires_at": 0}


def _get_access_token() -> str:
    """
    Exchange the long-lived refresh token for a short-lived access token.
    Workday access tokens live ~1 hour; we cache and reuse until expiry.
    """
    import requests  # local import so mock mode doesn't need the dependency

    now = time.time()
    if _token_cache["access_token"] and _token_cache["expires_at"] > now + 30:
        return _token_cache["access_token"]

    token_url = f"https://{WORKDAY_HOST}/ccx/oauth2/{WORKDAY_TENANT}/token"
    resp = requests.post(
        token_url,
        data={
            "grant_type": "refresh_token",
            "refresh_token": WORKDAY_REFRESH_TOKEN,
        },
        auth=(WORKDAY_CLIENT_ID, WORKDAY_CLIENT_SECRET),
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()

    _token_cache["access_token"] = data["access_token"]
    _token_cache["expires_at"] = now + int(data.get("expires_in", 3600))
    return _token_cache["access_token"]


def _workday_get(path: str) -> dict:
    """GET {host}/ccx/api/v1/{tenant}{path} with a bearer token."""
    import requests

    url = f"https://{WORKDAY_HOST}/ccx/api/v1/{WORKDAY_TENANT}{path}"
    headers = {"Authorization": f"Bearer {_get_access_token()}"}
    resp = requests.get(url, headers=headers, timeout=15)
    resp.raise_for_status()
    return resp.json()


def _workday_post(path: str, payload: dict) -> dict:
    import requests

    url = f"https://{WORKDAY_HOST}/ccx/api/v1/{WORKDAY_TENANT}{path}"
    headers = {
        "Authorization": f"Bearer {_get_access_token()}",
        "Content-Type": "application/json",
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=15)
    resp.raise_for_status()
    return resp.json()


def _real_get_employee(employee_id: str) -> dict:
    """GET /workers/{id} - real Workday endpoint."""
    try:
        data = _workday_get(f"/workers/{employee_id}")
        return {
            "name":          data.get("descriptor"),
            "manager":       (data.get("manager") or {}).get("descriptor"),
            "leave_balance": data.get("timeOffBalance", 0),
            "hire_date":     data.get("hireDate"),
            "role":          (data.get("primaryJob") or {}).get("descriptor"),
        }
    except Exception as e:
        # Fail safe: log and return empty so the agent can degrade gracefully
        print(f"[workday] get_employee failed: {e}")
        return {}


def _real_get_leave_balance(employee_id: str) -> int:
    try:
        data = _workday_get(f"/workers/{employee_id}/timeOffBalances")
        # Workday returns a list of balance records; sum what's available.
        return sum(int(b.get("balance", 0)) for b in data.get("data", []))
    except Exception as e:
        print(f"[workday] get_leave_balance failed: {e}")
        return 0


def _real_apply_leave(employee_id: str, days: int) -> dict:
    """POST /workers/{id}/timeOffEntries - real Workday endpoint."""
    try:
        payload = {"units": days, "timeOffType": {"id": "Vacation"}}
        _workday_post(f"/workers/{employee_id}/timeOffEntries", payload)
        return {"ok": True, "remaining": _real_get_leave_balance(employee_id)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# PUBLIC INTERFACE - agents always call these three functions
# ---------------------------------------------------------------------------
def get_employee(employee_id: str) -> dict:
    if WORKDAY_MODE == "real":
        return _real_get_employee(employee_id)
    return _mock_get_employee(employee_id)


def get_leave_balance(employee_id: str) -> int:
    if WORKDAY_MODE == "real":
        return _real_get_leave_balance(employee_id)
    return _mock_get_leave_balance(employee_id)


def apply_leave(employee_id: str, days: int) -> dict:
    if WORKDAY_MODE == "real":
        return _real_apply_leave(employee_id, days)
    return _mock_apply_leave(employee_id, days)
