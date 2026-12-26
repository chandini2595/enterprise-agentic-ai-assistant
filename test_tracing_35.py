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
    "LANGSMITH_AGENT_ID", "LANGSMITH_AGENT_ENVIRONMENT",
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


# ---------- flush + destination-conflict regression tests ----------
# Live bug: admin panel said "LangSmith enabled" but the project sat
# at "Waiting for traces...". Two causes: (1) SDK uploads from a
# background queue that Vercel can freeze after the response, so
# run_graph must flush synchronously; (2) LANGSMITH_AGENT_ID +
# LANGSMITH_AGENT_ENVIRONMENT beside a project destination makes
# langsmith 0.18.x raise EnvAddressError and leave calls untraced.


@pytest.fixture(autouse=True)
def reset_flush_diagnostic():
    tracing_35._LAST_FLUSH.update(status=None, at=None, error=None)
    tracing_35._AGENT_VARS_IGNORED = False
    yield


def _enable(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", FAKE_KEY)


def test_flush_not_called_when_disabled(monkeypatch):
    called = []
    monkeypatch.setattr(
        tracing_35, "_get_flush_client",
        lambda: called.append(1),
    )
    result = tracing_35.flush_traces()
    assert called == []
    assert result["status"] == "disabled"
    assert tracing_status()["last_flush_status"] == "disabled"


def test_flush_called_when_enabled(monkeypatch):
    _enable(monkeypatch)
    flushed = []

    class FakeClient:
        def flush(self, timeout=None):
            flushed.append(timeout)

    monkeypatch.setattr(tracing_35, "_get_flush_client", FakeClient)
    result = tracing_35.flush_traces(timeout=3.0)
    assert flushed == [3.0]
    assert result["status"] == "ok"
    assert result["at"]
    status = tracing_status()
    assert status["last_flush_status"] == "ok"
    assert status["last_flush_at"] == result["at"]
    assert status["last_flush_error"] is None


def test_flush_error_recorded_and_key_scrubbed(monkeypatch):
    _enable(monkeypatch)

    class BoomClient:
        def flush(self, timeout=None):
            raise RuntimeError(f"401 for key {FAKE_KEY}")

    monkeypatch.setattr(tracing_35, "_get_flush_client", BoomClient)
    result = tracing_35.flush_traces()  # must not raise
    assert result["status"] == "error"
    assert FAKE_KEY not in result["error"]
    assert "[redacted]" in result["error"]
    assert FAKE_KEY not in repr(tracing_status())


def test_flush_timeout_bounded(monkeypatch):
    import time as _time

    _enable(monkeypatch)

    class SlowClient:
        def flush(self, timeout=None):
            _time.sleep(2)

    monkeypatch.setattr(tracing_35, "_get_flush_client", SlowClient)
    started = _time.perf_counter()
    result = tracing_35.flush_traces(timeout=0.1)
    assert _time.perf_counter() - started < 1.0
    assert result["status"] == "timeout"


def test_run_graph_flushes_after_invoke(monkeypatch):
    import langgraph_agent_31

    flushed = []
    monkeypatch.setattr(
        langgraph_agent_31, "flush_traces", lambda: flushed.append(1)
    )
    result = langgraph_agent_31.run_graph(
        "How many leave days do I have left?",
        {"name": "Priya Sharma", "role": "employee",
         "employee_id": "E1001"},
    )
    assert result["department"] == "HR"
    assert flushed == [1]


def test_agent_vars_dropped_so_project_destination_works(monkeypatch):
    _enable(monkeypatch)
    monkeypatch.setenv("LANGSMITH_PROJECT", "enterprise-agentic-ai-assistant")
    monkeypatch.setenv("LANGSMITH_AGENT_ID", "enterprise-agentic-ai-assistant")
    monkeypatch.setenv("LANGSMITH_AGENT_ENVIRONMENT", "production")
    status = configure_tracing()
    assert os.getenv("LANGSMITH_AGENT_ID") is None
    assert os.getenv("LANGSMITH_AGENT_ENVIRONMENT") is None
    assert os.getenv("LANGSMITH_PROJECT") == "enterprise-agentic-ai-assistant"
    assert status["agent_vars_ignored"] is True
    assert status["enabled"] is True


def test_endpoint_mirrored_both_ways(monkeypatch):
    monkeypatch.setenv(
        "LANGSMITH_ENDPOINT", "https://aws.api.smith.langchain.com"
    )
    configure_tracing()
    assert os.getenv("LANGCHAIN_ENDPOINT") == \
        "https://aws.api.smith.langchain.com"
    assert tracing_status()["endpoint_host"] == \
        "aws.api.smith.langchain.com"


def test_endpoint_mirrored_from_legacy(monkeypatch):
    monkeypatch.setenv(
        "LANGCHAIN_ENDPOINT", "https://aws.api.smith.langchain.com"
    )
    configure_tracing()
    assert os.getenv("LANGSMITH_ENDPOINT") == \
        "https://aws.api.smith.langchain.com"


def test_admin_tracing_includes_flush_diagnostic(monkeypatch):
    _enable(monkeypatch)
    monkeypatch.setattr(
        tracing_35, "_get_flush_client",
        lambda: type("C", (), {"flush": lambda self, timeout=None: None})(),
    )
    tracing_35.flush_traces()
    r = client.get("/admin/tracing", headers=auth_headers("meera"))
    assert r.status_code == 200
    body = r.json()
    assert body["last_flush_status"] == "ok"
    assert body["last_flush_at"]
    assert body["last_flush_error"] is None
    assert "agent_vars_ignored" in body
    assert FAKE_KEY not in r.text
