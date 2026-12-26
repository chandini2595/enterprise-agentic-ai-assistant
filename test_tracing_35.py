"""LangSmith tracing integration tests (tracing_35.py).

Tracing is env-gated and off by default; these tests use fake env
values only and never make network calls (no graph/tool invocation
with tracing enabled).
"""

import os

import pytest
from fastapi.testclient import TestClient

import tracing_35
from main_10 import app
from tracing_35 import (
    configure_tracing,
    langsmith_enabled,
    redact_tool_inputs,
    tracing_status,
)

client = TestClient(app)
FAKE_KEY = "lsv2_fake_test_key_do_not_use"
ENV_VARS = [
    "LANGSMITH_TRACING", "LANGSMITH_API_KEY", "LANGSMITH_PROJECT",
    "LANGSMITH_ENDPOINT", "LANGSMITH_HIDE_INPUTS",
    "LANGCHAIN_TRACING_V2", "LANGCHAIN_API_KEY", "LANGCHAIN_PROJECT",
    "LANGCHAIN_ENDPOINT",
]


@pytest.fixture(autouse=True)
def clean_tracing_env(monkeypatch):
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    yield


def auth_headers(username: str) -> dict:
    r = client.post(
        "/login",
        json={"username": username, "password": f"{username}123"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_disabled_by_default():
    assert langsmith_enabled() is False
    status = tracing_status()
    assert status["enabled"] is False
    assert status["key_configured"] is False
    assert status["project"] == "enterprise-agentic-ai-assistant"
    assert status["endpoint_host"] == "api.smith.langchain.com"
    assert status["url"] == "https://smith.langchain.com/"


def test_flag_without_key_stays_disabled(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    assert langsmith_enabled() is False


def test_key_without_flag_stays_disabled(monkeypatch):
    monkeypatch.setenv("LANGSMITH_API_KEY", FAKE_KEY)
    assert langsmith_enabled() is False
    assert tracing_status()["key_configured"] is True


def test_enabled_with_flag_and_key(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", FAKE_KEY)
    monkeypatch.setenv("LANGSMITH_PROJECT", "my-project")
    assert langsmith_enabled() is True
    status = tracing_status()
    assert status["enabled"] is True
    assert status["project"] == "my-project"


def test_legacy_env_names_enable(monkeypatch):
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    monkeypatch.setenv("LANGCHAIN_API_KEY", FAKE_KEY)
    assert langsmith_enabled() is True


def test_status_never_leaks_key(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", FAKE_KEY)
    assert FAKE_KEY not in repr(tracing_status())
    assert FAKE_KEY not in repr(configure_tracing())


def test_configure_mirrors_legacy_vars(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", FAKE_KEY)
    configure_tracing()
    assert os.getenv("LANGCHAIN_TRACING_V2") == "true"
    assert os.getenv("LANGCHAIN_API_KEY") == FAKE_KEY
    assert os.getenv("LANGSMITH_PROJECT") == "enterprise-agentic-ai-assistant"
    assert os.getenv("LANGCHAIN_PROJECT") == "enterprise-agentic-ai-assistant"


def test_configure_mirrors_back_and_keeps_existing(monkeypatch):
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    monkeypatch.setenv("LANGCHAIN_API_KEY", FAKE_KEY)
    monkeypatch.setenv("LANGSMITH_PROJECT", "keep-me")
    configure_tracing()
    assert os.getenv("LANGSMITH_TRACING") == "true"
    assert os.getenv("LANGSMITH_API_KEY") == FAKE_KEY
    assert os.getenv("LANGSMITH_PROJECT") == "keep-me"  # never overwritten


def test_endpoint_host_only(monkeypatch):
    monkeypatch.setenv(
        "LANGSMITH_ENDPOINT", "https://user:pass@eu.api.smith.langchain.com"
    )
    assert tracing_status()["endpoint_host"] == "eu.api.smith.langchain.com"


def test_admin_tracing_endpoint(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", FAKE_KEY)
    r = client.get("/admin/tracing", headers=auth_headers("meera"))
    assert r.status_code == 200
    body = r.json()
    assert body["enabled"] is True
    assert body["url"] == "https://smith.langchain.com/"
    assert FAKE_KEY not in r.text


@pytest.mark.parametrize("username", ["priya", "rahul"])  # employee, manager
def test_admin_tracing_forbidden_for_non_admins(username):
    r = client.get("/admin/tracing", headers=auth_headers(username))
    assert r.status_code == 403


def test_admin_tracing_requires_auth():
    assert client.get("/admin/tracing").status_code == 401


def test_redact_tool_inputs():
    redacted = redact_tool_inputs({
        "user": {"name": "Priya Sharma", "employee_id": "E1001",
                 "role": "employee"},
        "query": "email me at priya@example.com about leave",
        "volume_per_month": 500,
    })
    assert redacted["user"] == {"role": "employee"}
    assert "priya@example.com" not in redacted["query"]
    assert redacted["volume_per_month"] == 500


def test_langgraph_reexports_langsmith_enabled():
    from langgraph_agent_31 import langsmith_enabled as graph_enabled
    assert graph_enabled is tracing_35.langsmith_enabled
