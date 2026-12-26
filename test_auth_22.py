"""
test_auth_22.py
---------------
Tests for the session-based auth module.

Interview talking point:
"These tests prove login succeeds for valid users and fails for bad
credentials. Tokens are stateless signed payloads (serverless-safe);
logout is client-side discard, bounded by token expiry."
"""

import pytest
import auth_21


@pytest.fixture(autouse=True)
def reset_sessions():
    auth_21.reset_sessions()
    yield
    auth_21.reset_sessions()


class TestLogin:

    def test_valid_credentials_return_token_and_user(self):
        result = auth_21.login("priya", "priya123")
        assert result is not None
        assert "token" in result
        assert result["user"]["role"] == "employee"
        assert result["user"]["employee_id"] == "E1001"

    def test_wrong_password_fails(self):
        assert auth_21.login("priya", "wrong") is None

    def test_unknown_user_fails(self):
        assert auth_21.login("ghost", "whatever") is None

    def test_username_is_case_insensitive(self):
        assert auth_21.login("PRIYA", "priya123") is not None

    def test_password_is_not_returned_in_user_payload(self):
        result = auth_21.login("priya", "priya123")
        assert "password" not in result["user"]

    def test_each_login_creates_a_unique_token(self):
        t1 = auth_21.login("priya", "priya123")["token"]
        t2 = auth_21.login("priya", "priya123")["token"]
        assert t1 != t2


class TestSessionLookup:

    def test_valid_token_returns_user(self):
        token = auth_21.login("rahul", "rahul123")["token"]
        user = auth_21.get_user_from_token(token)
        assert user["role"] == "manager"

    def test_invalid_token_returns_none(self):
        assert auth_21.get_user_from_token("not-a-real-token") is None

    def test_none_token_returns_none(self):
        assert auth_21.get_user_from_token(None) is None


class TestLogout:

    def test_logout_is_stateless_client_side_discard(self):
        # No server-side session exists to delete; logout reports the
        # token was valid and the client discards it. The signed token
        # itself remains valid until expiry (rotate SESSION_SECRET to
        # revoke everything).
        token = auth_21.login("priya", "priya123")["token"]
        assert auth_21.logout(token) is True
        assert auth_21.get_user_from_token(token) is not None

    def test_logout_of_unknown_token_returns_false(self):
        assert auth_21.logout("nope") is False
