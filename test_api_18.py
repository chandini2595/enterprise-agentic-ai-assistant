"""
test_api_18.py
--------------
FastAPI endpoint tests using the built-in TestClient.

Interview talking point:
"These hit the actual HTTP surface. If somebody breaks the request
schema, the routing, or the response shape, these tests fail. FastAPI's
TestClient runs the app in-process so no server has to be started."
"""

import pytest
from fastapi.testclient import TestClient

from main_10 import app
import workday_connector_6 as wd
import analytics_9

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_state():
    analytics_9._REQUEST_LOG.clear()
    wd._WORKDAY_DB["E1001"]["leave_balance"] = 14
    wd._WORKDAY_DB["E1002"]["leave_balance"] = 7
    yield
    analytics_9._REQUEST_LOG.clear()


def test_health_endpoint_returns_ok():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_root_serves_ui_html():
    r = client.get("/")
    assert r.status_code == 200
    assert "Enterprise Agentic AI Assistant" in r.text
    assert "<html" in r.text.lower()


def test_ask_endpoint_handles_hr_query():
    r = client.post("/ask", json={
        "query": "how many leave days do I have",
        "user_name": "Priya",
        "role": "employee",
        "employee_id": "E1001",
    })
    assert r.status_code == 200
    data = r.json()
    assert data["department"] == "HR"
    assert data["status"] == "ok"


def test_ask_endpoint_enforces_rbac():
    r = client.post("/ask", json={
        "query": "what is our nda policy",
        "user_name": "Priya",
        "role": "employee",
    })
    assert r.status_code == 200
    assert r.json()["status"] == "denied"


def test_ask_endpoint_masks_pii():
    r = client.post("/ask", json={
        "query": "reset my password, email priya@acme.com",
        "user_name": "Priya",
        "role": "employee",
    })
    data = r.json()
    assert "EMAIL" in data["pii_detected"]


def test_ask_endpoint_rejects_malformed_request():
    # Missing required 'query' field
    r = client.post("/ask", json={"user_name": "Priya"})
    assert r.status_code == 422


def test_analytics_endpoint_returns_summary():
    client.post("/ask", json={
        "query": "leave policy", "user_name": "A", "role": "employee",
    })
    r = client.get("/analytics")
    assert r.status_code == 200
    data = r.json()
    assert data["summary"]["total_requests"] >= 1
    assert "by_department" in data["summary"]
    assert "estimated_minutes_saved" in data["summary"]
