"""Tests for persistent storage via Upstash Redis REST (store_43).

A fake Upstash REST endpoint (monkeypatched requests.post) holds
the documents; "restart" = wiping every module's in-memory globals
back to seed without saving, like a fresh serverless instance.
State must come back from the fake store, id counters included.
"""

import copy

import pytest
import requests as requests_lib
from fastapi.testclient import TestClient

import analytics_9
import approvals_23
import requests_40
import store_43
import workday_connector_6 as wd
from main_10 import app
from requests_40 import (
    create_universal_request,
    decide_generic_request,
    list_my_requests,
    list_notifications,
    mark_notifications_read,
)

client = TestClient(app)

PRIYA = {"name": "Priya Sharma", "role": "employee", "employee_id": "E1001"}
RAHUL = {"name": "Rahul Verma", "role": "manager", "employee_id": "E1002"}
MEERA = {"name": "Meera Patel", "role": "hr_admin", "employee_id": "E2001"}
SAM = {"name": "Sam Lee", "role": "it_admin", "employee_id": "E4001"}

FAKE_URL = "https://fake-upstash.example.com"
FAKE_TOKEN = "fake-token-do-not-leak"


class _FakeResponse:
    def __init__(self, result, status_code=200):
        self._result = result
        self.status_code = status_code

    def json(self):
        return {"result": self._result}


class FakeUpstash:
    """In-process stand-in for the Upstash REST API (GET/SET)."""

    def __init__(self):
        self.db: dict[str, str] = {}
        self.calls: list[list] = []

    def post(self, url, json=None, headers=None, timeout=None):
        assert url == FAKE_URL
        assert headers["Authorization"] == f"Bearer {FAKE_TOKEN}"
        command = list(json)
        self.calls.append(command)
        verb, key = command[0], command[1]
        assert key.startswith("ea:v1:")
        if verb == "GET":
            return _FakeResponse(self.db.get(key))
        if verb == "SET":
            self.db[key] = command[2]
            return _FakeResponse("OK")
        raise AssertionError(f"unexpected command {command}")


def _wipe_memory_to_seed() -> None:
    """Simulate a fresh serverless instance: seed globals, no saves."""
    wd._WORKDAY_DB = copy.deepcopy(wd._DEFAULT_WORKDAY_DB)
    wd._LEAVE_REQUESTS = copy.deepcopy(wd._SEED_LEAVE_REQUESTS)
    wd._LEAVE_NEXT_ID = 1001
    analytics_9._REQUEST_LOG = []
    analytics_9._NEXT_ID = 1
    approvals_23._APPROVALS = []
    approvals_23._NEXT_SEQ = 1001
    requests_40._GENERIC_REQUESTS = []
    requests_40._GENERIC_NEXT_ID = 1001
    requests_40._NOTIFICATIONS = []
    requests_40._NOTIFICATION_NEXT_ID = 1


def _reset_all() -> None:
    wd.reset_leave_state()
    analytics_9.reset_log()
    approvals_23.reset_approvals()
    requests_40.reset_requests_state()


@pytest.fixture()
def fake_store(monkeypatch):
    fake = FakeUpstash()
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", FAKE_URL)
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", FAKE_TOKEN)
    monkeypatch.delenv("KV_REST_API_URL", raising=False)
    monkeypatch.delenv("KV_REST_API_TOKEN", raising=False)
    monkeypatch.setattr(store_43.requests, "post", fake.post)
    _reset_all()  # seed documents into the fake store
    yield fake
    _reset_all()
    _wipe_memory_to_seed()


@pytest.fixture()
def no_store(monkeypatch):
    for name in ("UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN",
                 "KV_REST_API_URL", "KV_REST_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    _reset_all()
    yield
    _reset_all()


# ---------------------------------------------------------------------------
# Fallback + configuration
# ---------------------------------------------------------------------------
def test_fallback_to_memory_without_env(no_store):
    assert store_43.configured() is False
    assert store_43.backend() == "memory"
    assert store_43.load_collection("generic_requests") is None
    assert store_43.save_collection("generic_requests", {}) is True
    status = store_43.storage_status()
    assert status["backend"] == "memory"
    assert status["configured"] is False
    # In-memory behavior unchanged.
    result = create_universal_request(
        PRIYA, request_type="hr", title="Benefits", details="Help")
    assert result["request"]["id"] == "REQ-1001"
    assert list_my_requests(PRIYA)["count"] == 1


def test_kv_env_names_from_vercel_integration(monkeypatch):
    monkeypatch.delenv("UPSTASH_REDIS_REST_URL", raising=False)
    monkeypatch.delenv("UPSTASH_REDIS_REST_TOKEN", raising=False)
    monkeypatch.setenv("KV_REST_API_URL", FAKE_URL)
    monkeypatch.setenv("KV_REST_API_TOKEN", FAKE_TOKEN)
    assert store_43.configured() is True
    assert store_43.backend() == "upstash"


def test_status_never_leaks_url_or_token(fake_store):
    create_universal_request(
        PRIYA, request_type="hr", title="Benefits", details="Help")
    status = store_43.storage_status()
    assert status["backend"] == "upstash"
    assert status["configured"] is True
    assert status["last_ok_at"] is not None
    assert FAKE_TOKEN not in str(status)
    assert FAKE_URL not in str(status)
    assert "fake-upstash" not in str(status)


# ---------------------------------------------------------------------------
# Round-trips across simulated restarts
# ---------------------------------------------------------------------------
def test_generic_request_and_notification_survive_restart(fake_store):
    created = create_universal_request(
        PRIYA, request_type="hr", title="Benefits enrollment",
        details="Need help with enrollment")
    assert created["request"]["id"] == "REQ-1001"

    _wipe_memory_to_seed()  # fresh instance / logout+login elsewhere
    mine = list_my_requests(PRIYA)
    assert [r["id"] for r in mine["requests"]] == ["REQ-1001"]
    assert mine["requests"][0]["status"] == "pending"

    decided = decide_generic_request("REQ-1001", MEERA, "approve")
    assert decided["request"]["status"] == "approved"

    _wipe_memory_to_seed()
    notes = list_notifications(PRIYA)
    assert notes["unread_count"] == 1
    assert "REQ-1001" in notes["notifications"][0]["title"]
    assert list_my_requests(PRIYA)["requests"][0]["status"] == "approved"

    mark_notifications_read(PRIYA)
    _wipe_memory_to_seed()
    assert list_notifications(PRIYA)["unread_count"] == 0

    # Id counter persisted: no REQ-1001 reuse after restart.
    second = create_universal_request(
        PRIYA, request_type="general", title="Parking",
        details="Badge reader broken")
    assert second["request"]["id"] == "REQ-1002"


def test_leave_request_balance_and_counter_survive_restart(fake_store):
    submitted = wd.submit_leave_request("E1001", "2026-12-29", "2027-01-02")
    assert submitted["request"]["id"] == "LR-1001"

    _wipe_memory_to_seed()
    manager_view = wd.list_leave_requests_for(RAHUL)
    assert [r["id"] for r in manager_view["approvals"]] == ["LR-1001"]

    decided = wd.decide_leave_request("LR-1001", "E1002", "approve")
    assert decided["balance_after"] == 11

    _wipe_memory_to_seed()
    assert wd.get_leave_balance("E1001") == 11
    mine = wd.get_my_leave_requests("E1001")
    assert mine[0]["status"] == "approved"
    assert mine[0]["audit_trail"][-1]["event"] == "approved"

    second = wd.submit_leave_request("E1001", "2027-02-01", "2027-02-02")
    assert second["request"]["id"] == "LR-1002"


def test_access_approval_survives_restart(fake_store):
    ticket = approvals_23.create_approval(PRIYA, "SharePoint")
    assert ticket["id"] == "A1001"

    _wipe_memory_to_seed()
    pending = approvals_23.list_approvals(status="pending")
    assert [t["id"] for t in pending] == ["A1001"]

    approvals_23.decide("A1001", SAM, approve=True)
    _wipe_memory_to_seed()
    assert approvals_23.list_approvals()[0]["status"] == "approved"
    assert approvals_23.create_approval(PRIYA, "VPN")["id"] == "A1002"


def test_analytics_queue_survives_restart(fake_store):
    entry = analytics_9.log_request(
        PRIYA, "LEGAL", "denied", masked_query="NDA policy?",
        confidence=0.9, reason="RBAC")
    assert entry["id"] == 1

    _wipe_memory_to_seed()
    queue = analytics_9.unanswered()
    assert [e["id"] for e in queue] == [1]
    assert analytics_9.summary()["total_requests"] == 1

    analytics_9.mark_resolved(1, MEERA, note="Followed up")
    _wipe_memory_to_seed()
    assert analytics_9.unanswered() == []
    second = analytics_9.log_request(PRIYA, "HR", "ok")
    assert second["id"] == 2


# ---------------------------------------------------------------------------
# Eval isolation + degraded mode + admin status endpoint
# ---------------------------------------------------------------------------
def test_eval_does_not_pollute_persistent_store(fake_store):
    create_universal_request(
        PRIYA, request_type="hr", title="Benefits", details="Help")
    before = copy.deepcopy(fake_store.db)

    from eval_28 import run_evaluation
    result = run_evaluation()
    assert result["passed"] == result["total"] == 38
    assert fake_store.db == before  # no collection was rewritten

    _wipe_memory_to_seed()
    assert [r["id"] for r in list_my_requests(PRIYA)["requests"]] == ["REQ-1001"]


def test_redis_down_degrades_to_memory(monkeypatch):
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", FAKE_URL)
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", FAKE_TOKEN)

    def boom(*args, **kwargs):
        raise requests_lib.ConnectionError("unreachable")

    monkeypatch.setattr(store_43.requests, "post", boom)
    _wipe_memory_to_seed()
    assert store_43.load_collection("generic_requests") is None
    assert store_43.save_collection("generic_requests", {}) is False
    status = store_43.storage_status()
    assert status["last_error"] is not None
    assert FAKE_TOKEN not in status["last_error"]
    assert FAKE_URL not in status["last_error"]
    # The app still works on its in-memory copy.
    result = create_universal_request(
        PRIYA, request_type="hr", title="Benefits", details="Help")
    assert result["ok"] is True
    _wipe_memory_to_seed()


def test_admin_tracing_endpoint_reports_storage(fake_store):
    login = client.post(
        "/login", json={"username": "meera", "password": "meera123"})
    assert login.status_code == 200
    token = login.json()["token"]
    resp = client.get(
        "/admin/tracing", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    storage = resp.json()["storage"]
    assert storage["backend"] == "upstash"
    assert storage["configured"] is True
    assert FAKE_TOKEN not in resp.text
    assert "fake-upstash" not in resp.text
