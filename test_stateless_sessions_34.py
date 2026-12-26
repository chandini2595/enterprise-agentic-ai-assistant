"""
test_stateless_sessions_34.py
-----------------------------
Regression tests for the serverless admin-login failure: sessions
used to live in an in-memory dict, so on Vercel the admin UI's
immediate /analytics + /admin/* calls could land on an instance that
never saw the login, get 401, and bounce back to the login screen.

Tokens are now stateless HMAC-signed payloads; any instance can
verify them. These tests prove roundtrip, tamper/expiry/unknown-user
rejection, and cross-instance validation.
"""

import base64
import importlib
import json

import pytest
from fastapi.testclient import TestClient

import auth_21
from main_10 import app

client = TestClient(app)


def _decode_payload(token: str) -> dict:
    payload_b64 = token.split(".")[0]
    padding = "=" * (-len(payload_b64) % 4)
    return json.loads(base64.urlsafe_b64decode(payload_b64 + padding))


class TestTokenRoundtrip:
    def test_admin_token_roundtrip(self):
        result = auth_21.login("meera", "meera123")
        user = auth_21.get_user_from_token(result["token"])
        assert user["username"] == "meera"
        assert user["role"] == "hr_admin"
        assert "password" not in user

    def test_token_payload_has_username_and_expiry(self):
        token = auth_21.login("alex", "alex123")["token"]
        payload = _decode_payload(token)
        assert payload["username"] == "alex"
        assert payload["exp"] > payload["iat"]
        # Role is NOT carried in the token; it is resolved from the
        # directory at validation time.
        assert "role" not in payload


class TestTokenRejection:
    def test_tampered_payload_rejected(self):
        token = auth_21.login("priya", "priya123")["token"]
        payload_b64, signature = token.split(".")
        payload = _decode_payload(token)
        payload["username"] = "meera"  # employee trying to become admin
        forged_b64 = base64.urlsafe_b64encode(
            json.dumps(payload).encode()
        ).rstrip(b"=").decode()
        assert auth_21.get_user_from_token(f"{forged_b64}.{signature}") is None

    def test_tampered_signature_rejected(self):
        token = auth_21.login("priya", "priya123")["token"]
        payload_b64, signature = token.split(".")
        flipped = ("A" if signature[0] != "A" else "B") + signature[1:]
        assert auth_21.get_user_from_token(f"{payload_b64}.{flipped}") is None

    def test_expired_token_rejected(self):
        token = auth_21.create_session_token("meera", ttl_seconds=-60)
        assert auth_21.get_user_from_token(token) is None

    def test_unknown_user_rejected(self):
        # Even a correctly signed token is rejected if the username is
        # not in the directory.
        token = auth_21.create_session_token("ghost")
        assert auth_21.get_user_from_token(token) is None

    def test_malformed_tokens_rejected(self):
        for bad in ["", "no-dot", "a.b.c", ".", "!!!.???", None]:
            assert auth_21.get_user_from_token(bad) is None

    def test_wrong_secret_rejected(self, monkeypatch):
        token = auth_21.login("meera", "meera123")["token"]
        monkeypatch.setenv("SESSION_SECRET", "a-different-secret")
        assert auth_21.get_user_from_token(token) is None


class TestCrossInstance:
    """Simulate Vercel: token minted by one instance must validate on
    another instance with no shared in-memory state."""

    def test_token_validates_after_state_reset_and_reload(self):
        token = auth_21.login("meera", "meera123")["token"]
        auth_21.reset_sessions()
        fresh = importlib.reload(auth_21)
        user = fresh.get_user_from_token(token)
        assert user is not None
        assert user["role"] == "hr_admin"

    def test_admin_endpoints_accept_token_without_prior_login_state(self):
        # Mint the token directly (as another instance's /login would),
        # clear any local state, then hit the exact endpoints the
        # admin UI calls immediately after login.
        token = auth_21.create_session_token("alex")
        auth_21.reset_sessions()
        headers = {"Authorization": f"Bearer {token}"}
        for path in ["/analytics", "/admin/overview", "/admin/unanswered"]:
            r = client.get(path, headers=headers)
            assert r.status_code == 200, f"{path}: {r.status_code} {r.text}"

    def test_employee_token_still_forbidden_on_admin_endpoints(self):
        token = auth_21.create_session_token("priya")
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get("/admin/overview", headers=headers).status_code == 403


class TestStatelessLogout:
    def test_logout_reports_valid_token(self):
        token = auth_21.login("priya", "priya123")["token"]
        assert auth_21.logout(token) is True
        assert auth_21.logout("nope") is False
