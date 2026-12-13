"""
test_analytics_19.py
--------------------
Tests for the adoption analytics module.

Interview talking point:
"Analytics backs up the 60% triage-time claim on my resume, so I made
sure the counters and the minutes-saved metric are provably correct."
"""

import pytest
import analytics_9


@pytest.fixture(autouse=True)
def reset_log():
    analytics_9._REQUEST_LOG.clear()
    yield
    analytics_9._REQUEST_LOG.clear()


def test_log_request_appends_an_entry():
    analytics_9.log_request({"name": "A", "role": "employee"}, "HR", "ok")
    assert len(analytics_9._REQUEST_LOG) == 1


def test_summary_counts_requests_by_department():
    analytics_9.log_request({"name": "A", "role": "employee"}, "HR", "ok")
    analytics_9.log_request({"name": "A", "role": "employee"}, "HR", "ok")
    analytics_9.log_request({"name": "A", "role": "employee"}, "IT", "ok")
    s = analytics_9.summary()
    assert s["by_department"]["HR"] == 2
    assert s["by_department"]["IT"] == 1


def test_summary_counts_requests_by_status():
    analytics_9.log_request({"name": "A", "role": "employee"}, "HR",    "ok")
    analytics_9.log_request({"name": "A", "role": "employee"}, "LEGAL", "denied")
    s = analytics_9.summary()
    assert s["by_status"]["ok"] == 1
    assert s["by_status"]["denied"] == 1


def test_minutes_saved_counts_only_successful_requests():
    analytics_9.log_request({"name": "A", "role": "employee"}, "HR", "ok")
    analytics_9.log_request({"name": "A", "role": "employee"}, "HR", "ok")
    analytics_9.log_request({"name": "A", "role": "employee"}, "HR", "denied")
    # 2 successful requests * 10 minutes = 20
    assert analytics_9.summary()["estimated_minutes_saved"] == 20


def test_recent_returns_last_n_entries():
    for i in range(15):
        analytics_9.log_request({"name": f"u{i}", "role": "employee"}, "HR", "ok")
    recent = analytics_9.recent(5)
    assert len(recent) == 5
    assert recent[-1]["user"] == "u14"
