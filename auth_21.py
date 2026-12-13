"""
auth_21.py
----------
Simple session-based auth. Replaces the old 'pick your own role' dropdown
with a real login flow: credentials in, session token out, role resolved
server-side.

Interview talking point:
"Letting the UI pick the role was a demo shortcut. I replaced it with a
login endpoint - the server looks up the user in a directory, issues a
session token, and the role comes from the server from that point on.
In production the user table is Okta or Workday HRIS and the token is a
JWT; here it's an in-memory dict and a random token so the demo runs
offline."
"""

import secrets
from typing import Optional

# ---------------------------------------------------------------------------
# User directory (DEMO ONLY)
# In production this is Workday HRIS, Okta, Azure AD, etc. Passwords would
# never be stored in plaintext - use bcrypt/argon2 and never roll your own.
# ---------------------------------------------------------------------------
USERS = {
    "priya": {
        "password": "priya123",
        "name": "Priya Sharma",
        "role": "employee",
        "employee_id": "E1001",
    },
    "rahul": {
        "password": "rahul123",
        "name": "Rahul Verma",
        "role": "manager",
        "employee_id": "E1002",
    },
    "meera": {
        "password": "meera123",
        "name": "Meera Patel",
        "role": "hr_admin",
        "employee_id": "E2001",
    },
    "alex": {
        "password": "alex123",
        "name": "Alex Chen",
        "role": "legal_admin",
        "employee_id": "E3001",
    },
    "sam": {
        "password": "sam123",
        "name": "Sam Lee",
        "role": "it_admin",
        "employee_id": "E4001",
    },
}

# In-memory session store: token -> user dict (without password)
_SESSIONS: dict[str, dict] = {}


def login(username: str, password: str) -> Optional[dict]:
    """
    Verify credentials and create a session.
    Returns {"token": "...", "user": {...}} or None on failure.
    """
    user = USERS.get(username.lower())
    if not user or user["password"] != password:
        return None

    token = secrets.token_urlsafe(24)
    user_public = {k: v for k, v in user.items() if k != "password"}
    user_public["username"] = username.lower()
    _SESSIONS[token] = user_public
    return {"token": token, "user": user_public}


def get_user_from_token(token: Optional[str]) -> Optional[dict]:
    """Return the user dict for a valid session token, else None."""
    if not token:
        return None
    return _SESSIONS.get(token)


def logout(token: str) -> bool:
    """Invalidate a session. Returns True if it existed."""
    return _SESSIONS.pop(token, None) is not None


def reset_sessions() -> None:
    """Used by tests to clear state between runs."""
    _SESSIONS.clear()
