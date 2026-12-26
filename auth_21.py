"""
auth_21.py
----------
Login + stateless signed session tokens.

Why stateless: on serverless hosting (Vercel) consecutive requests can
land on different instances, so an in-memory token -> user dict loses
sessions the moment a request hits an instance that never saw the
login. That is exactly what broke admin login: POST /login succeeded
on one instance, then the admin UI's immediate GET /analytics +
/admin/overview + /admin/unanswered hit other instances, got 401, and
the UI bounced back to the login screen. Employee login made no
immediate API calls, so it appeared to work.

Fix: the token carries its own proof. Payload {username, iat, exp,
jti} is base64url-encoded and HMAC-SHA256-signed with SESSION_SECRET
(env var; a clearly-labeled demo secret is the fallback so the demo
runs with zero setup). Any instance can verify the signature and
expiry and resolve the user/role from the directory — no shared
session store needed.

Trade-off: logout is client-side (discard the token); a stateless
token stays valid until expiry unless the secret is rotated. Short
expiry (12h) bounds that. Production would use an IdP (Okta / Azure
AD) issuing JWTs, with revocation handled there.

Interview talking point:
"The role is never trusted from the client. Login verifies
credentials server-side and issues a signed, expiring token; every
request re-derives the user and role from the directory after
verifying the signature. Stateless tokens are what make auth work on
serverless, where there is no single process holding sessions."
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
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

TOKEN_TTL_SECONDS = 12 * 60 * 60  # 12 hours

# Demo-only fallback so the app runs with zero setup. Set a real
# SESSION_SECRET in the environment (e.g. Vercel project env vars) for
# anything beyond a demo; rotating it invalidates all outstanding
# tokens.
_DEMO_SECRET = "demo-only-session-secret-change-me-in-production"


def _secret() -> bytes:
    return os.environ.get("SESSION_SECRET", _DEMO_SECRET).encode("utf-8")


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def _sign(payload_b64: str) -> str:
    digest = hmac.new(
        _secret(), payload_b64.encode("ascii"), hashlib.sha256
    ).digest()
    return _b64url_encode(digest)


def create_session_token(username: str, ttl_seconds: int = TOKEN_TTL_SECONDS) -> str:
    """Mint a signed token for a known username.

    Format: base64url(json payload) + "." + base64url(HMAC-SHA256).
    The random jti keeps every login's token unique.
    """
    now = int(time.time())
    payload = {
        "username": username.lower(),
        "iat": now,
        "exp": now + ttl_seconds,
        "jti": secrets.token_urlsafe(12),
    }
    payload_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    return f"{payload_b64}.{_sign(payload_b64)}"


def _public_user(username: str) -> Optional[dict]:
    user = USERS.get(username)
    if not user:
        return None
    public = {k: v for k, v in user.items() if k != "password"}
    public["username"] = username
    return public


def validate_session_token(token: Optional[str]) -> Optional[dict]:
    """Verify signature + expiry, then resolve the user from the
    directory. Returns the public user dict, or None for any failure
    (malformed, tampered, expired, unknown user)."""
    if not token or not isinstance(token, str):
        return None
    parts = token.split(".")
    if len(parts) != 2:
        return None
    payload_b64, signature = parts
    try:
        expected = _sign(payload_b64)
    except (UnicodeEncodeError, ValueError):
        return None
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or exp <= time.time():
        return None
    username = payload.get("username")
    if not isinstance(username, str):
        return None
    return _public_user(username.lower())


def login(username: str, password: str) -> Optional[dict]:
    """
    Verify credentials and issue a signed session token.
    Returns {"token": "...", "user": {...}} or None on failure.
    """
    user = USERS.get(username.lower())
    if not user or not hmac.compare_digest(user["password"], password):
        return None
    return {
        "token": create_session_token(username.lower()),
        "user": _public_user(username.lower()),
    }


def get_user_from_token(token: Optional[str]) -> Optional[dict]:
    """Return the user dict for a valid session token, else None.

    Stateless: works on any instance, including one that never saw
    the login (the serverless case that broke admin login)."""
    return validate_session_token(token)


def logout(token: str) -> bool:
    """Stateless logout: the client discards the token.

    Returns True if the token was valid. The token itself remains
    technically valid until expiry — there is no server-side session
    to delete; rotate SESSION_SECRET to revoke everything."""
    return validate_session_token(token) is not None


def reset_sessions() -> None:
    """Kept for test compatibility. Sessions are stateless now, so
    there is no server-side state to clear."""
    return None


# Aliases matching the create/validate/delete naming, for callers that
# prefer it. delete_session is the stateless logout above.
create_session = create_session_token
validate_session = validate_session_token
delete_session = logout
