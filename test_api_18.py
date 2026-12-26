"""
test_api_18.py
--------------
FastAPI endpoint tests using the built-in TestClient. Covers the login
flow and auth-gated endpoints.

Interview talking point:
"These hit the actual HTTP surface including the auth guard. Every
protected endpoint is tested both with and without a valid token, so a
regression that opens up an endpoint anonymously would fail here."
"""

import pytest
from fastapi.testclient import TestClient

from main_10 import app
import workday_connector_6 as wd
import analytics_9
import auth_21

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_state():
    analytics_9._REQUEST_LOG.clear()
    auth_21.reset_sessions()
    wd._WORKDAY_DB["E1001"]["leave_balance"] = 14
    wd._WORKDAY_DB["E1002"]["leave_balance"] = 7
    yield
    analytics_9._REQUEST_LOG.clear()
    auth_21.reset_sessions()


# Each demo user's password is "{username}123" - keep the helper honest
# by looking it up instead of hardcoding one default.
_PASSWORDS = {u: f"{u}123" for u in ["priya", "rahul", "meera", "alex", "sam"]}


def auth_headers(username: str = "priya") -> dict:
    """Helper: log in and return the Authorization header for a user."""
    password = _PASSWORDS[username]
    r = client.post("/login", json={"username": username, "password": password})
    assert r.status_code == 200, f"login failed for {username}: {r.text}"
    return {"Authorization": f"Bearer {r.json()['token']}"}


# ---------------------------------------------------------------------------
# Public endpoints
# ---------------------------------------------------------------------------
def test_health_endpoint_is_public():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_root_serves_ui_html():
    r = client.get("/")
    assert r.status_code == 200
    assert "Enterprise Agentic AI Assistant" in r.text


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------
def test_login_returns_token_for_valid_credentials():
    r = client.post("/login", json={"username": "priya", "password": "priya123"})
    assert r.status_code == 200
    assert "token" in r.json()
    assert r.json()["user"]["role"] == "employee"


def test_login_rejects_bad_credentials():
    r = client.post("/login", json={"username": "priya", "password": "wrong"})
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# Auth guard
# ---------------------------------------------------------------------------
def test_ask_without_token_is_unauthorized():
    r = client.post("/ask", json={"query": "leave policy"})
    assert r.status_code == 401


def test_analytics_without_token_is_unauthorized():
    r = client.get("/analytics")
    assert r.status_code == 401


def test_me_without_token_is_unauthorized():
    r = client.get("/me")
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# Authenticated flows
# ---------------------------------------------------------------------------
def test_ask_handles_hr_query_with_workday_data():
    r = client.post("/ask", headers=auth_headers("priya"), json={
        "query": "how many leave days do I have",
    })
    assert r.status_code == 200
    data = r.json()
    assert data["department"] == "HR"
    assert data["status"] == "ok"
    assert "14" in data["answer"]


def test_ask_enforces_rbac_based_on_logged_in_role():
    # Priya is an employee - should be denied Legal
    r = client.post("/ask", headers=auth_headers("priya"), json={
        "query": "what is our nda policy",
    })
    assert r.status_code == 200
    assert r.json()["status"] == "denied"


def test_manager_is_allowed_legal_access():
    # Rahul is a manager
    r = client.post("/ask", headers=auth_headers("rahul"), json={
        "query": "what is our nda policy",
    })
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_ask_masks_pii():
    r = client.post("/ask", headers=auth_headers("priya"), json={
        "query": "reset my password, email priya@acme.com",
    })
    assert "EMAIL" in r.json()["pii_detected"]


def test_ask_rejects_malformed_request():
    r = client.post("/ask", headers=auth_headers("priya"), json={})
    assert r.status_code == 422


def test_me_returns_logged_in_user():
    r = client.get("/me", headers=auth_headers("rahul"))
    assert r.status_code == 200
    assert r.json()["role"] == "manager"
    assert r.json()["name"] == "Rahul Verma"


def test_analytics_endpoint_returns_summary():
    # /analytics is admin-only; sam is it_admin.
    headers = auth_headers("sam")
    client.post("/ask", headers=headers, json={"query": "leave policy"})
    r = client.get("/analytics", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert data["summary"]["total_requests"] >= 1


def test_logout_is_stateless_client_side_discard():
    headers = auth_headers("priya")
    # Session works
    assert client.get("/me", headers=headers).status_code == 200
    # Logout succeeds; the client discards the token. Stateless
    # signed tokens cannot be revoked server-side, so the token
    # remains valid until expiry (12h) — this is the trade-off that
    # makes sessions work across serverless instances.
    assert client.post("/logout", headers=headers).status_code == 200
    assert client.get("/me", headers=headers).status_code == 200
