"""Regression tests for the Requests/notifications/logout UI outage.

Root cause (Dec 25, 2026 live verification): updateAttentionTitle()
called itself instead of setting document.title, so every call to
updateNotificationBadge() threw RangeError. That made the
Notifications card permanently show "Couldn't load notifications"
(the fetch had succeeded; renderNotifications never ran), broke
logout (showLogin threw before toggling screens), and killed
polling/tab activation in showApp. Backend endpoints were fine.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

UI = (Path(__file__).parent / "ui_20.html").read_text()


def extract_function(name: str) -> str:
    start = UI.index(f"function {name}(")
    # Body brace follows the parameter list (which may contain {}
    # defaults, e.g. refreshNotifications(options = {})).
    brace = re.search(r"\)\s*\{", UI[start:]).end() + start - 1
    depth = 0
    for i in range(brace, len(UI)):
        if UI[i] == "{":
            depth += 1
        elif UI[i] == "}":
            depth -= 1
            if depth == 0:
                return UI[start : i + 1]
    raise AssertionError(f"unterminated function {name}")


def test_update_attention_title_is_not_recursive():
    body = extract_function("updateAttentionTitle")
    # Only the declaration may mention the name; no self-call.
    assert body.count("updateAttentionTitle") == 1
    assert "document.title" in body
    assert "taskAttentionCount + notificationAttentionCount" in body


def test_task_badge_delegates_title_to_attention_helper():
    body = extract_function("updateTaskBadge")
    assert "updateAttentionTitle()" in body
    assert "document.title" not in body


def test_show_login_switches_screens_before_badge_resets():
    body = extract_function("showLogin")
    assert body.index('loginScreen").style.display = "flex"') < body.index(
        "updateNotificationBadge(0)"
    )
    assert 'appScreen").style.display   = "none"' in body
    assert "stopAttentionPolling()" in body


def test_logout_handler_clears_session_and_shows_login():
    start = UI.index('getElementById("logoutBtn")')
    handler = UI[start : start + 800]
    assert "clearToken()" in handler
    assert "currentUser = null" in handler
    assert "showLogin()" in handler


def test_notifications_render_before_badge_update():
    body = extract_function("refreshNotifications")
    assert body.index("renderNotifications()") < body.index(
        "updateNotificationBadge(unread)"
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_badge_title_and_logout_flow_execute_in_node(tmp_path):
    harness = """
let taskAttentionCount = 0;
let notificationAttentionCount = 0;
const BASE_DOCUMENT_TITLE = "Enterprise Agentic AI Assistant";
const elements = {};
function makeEl() {
  return {
    textContent: "", hidden: false, style: {},
    setAttribute() {},
  };
}
const document = {
  title: "",
  getElementById(id) {
    if (!elements[id]) elements[id] = makeEl();
    return elements[id];
  },
};
let pollingStopped = false;
function stopAttentionPolling() { pollingStopped = true; }
function hideTaskToast() {}
""" + "\n".join(
        extract_function(name)
        for name in (
            "updateAttentionTitle",
            "updateNotificationBadge",
            "updateTaskBadge",
            "showLogin",
        )
    ) + """
const assert = require("assert");
// Notifications badge: previously threw RangeError here.
updateNotificationBadge(2);
assert.strictEqual(document.title, "(2) Enterprise Agentic AI Assistant");
assert.strictEqual(elements.notificationCount.textContent, "2 unread");
// Task + notification counts combine in the title.
updateTaskBadge(1);
assert.strictEqual(document.title, "(3) Enterprise Agentic AI Assistant");
// Logout path: screens toggle, polling stops, title/badge clear.
showLogin();
assert.strictEqual(elements.loginScreen.style.display, "flex");
assert.strictEqual(elements.appScreen.style.display, "none");
assert.strictEqual(pollingStopped, true);
assert.strictEqual(document.title, "Enterprise Agentic AI Assistant");
assert.strictEqual(elements.notificationsBadge.hidden, true);
assert.strictEqual(elements.tasksBadge.hidden, true);
console.log("UI_REGRESSION_OK");
"""
    script = tmp_path / "ui_regression.js"
    script.write_text(harness)
    result = subprocess.run(
        ["node", str(script)], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    assert "UI_REGRESSION_OK" in result.stdout


REMOVED_LEAVE_CARD_IDS = (
    "myLeaveCard", "leaveApprovalsCard", "leaveRefresh",
    "leaveBalanceValue", "leaveManager", "myLeaveRequests",
    "leaveHint", "leaveError", "leaveApprovalCount",
    "leaveApprovals", "leaveApprovalError",
)


def test_assistant_leave_cards_removed():
    # Chandini asked to simplify: no My leave / Leave approvals cards
    # on Assistant; leave flows live in chat chips, Requests, Tasks.
    for element_id in REMOVED_LEAVE_CARD_IDS:
        assert f'id="{element_id}"' not in UI
        assert f'getElementById("{element_id}")' not in UI
    assert "Balance and requests · mock Workday" not in UI
    assert "days available" not in UI
    assert "refreshLeave" not in UI
    assert "renderLeave" not in UI
    assert "decideLeave" not in UI
    assert "canApproveLeave" not in UI


def test_no_dangling_get_element_by_id_refs():
    defined = set(re.findall(r'\bid="([^"]+)"', UI))
    referenced = set(re.findall(r'getElementById\("([^"]+)"\)', UI))
    assert referenced <= defined, sorted(referenced - defined)


def test_leave_chat_chips_and_tabs_kept():
    assert 'data-query="Request leave from 2026-12-29 to 2027-01-02"' in UI
    assert ">My leave requests</button>" in UI
    for tab in ("assistant", "requests", "automation", "tasks",
                "admin", "tracing"):
        assert f'data-tab-panel="{tab}"' in UI


def test_requests_tab_is_tracking_only_no_form():
    # Raising happens in Assistant chat; Requests tracks status.
    for element_id in ("requestForm", "requestType", "requestTitle",
                       "requestDetails", "requestSubmit",
                       "requestResult", "requestRouteHint",
                       "requestLeaveDates", "requestStartDate",
                       "requestEndDate"):
        assert f'id="{element_id}"' not in UI
        assert f'getElementById("{element_id}")' not in UI
    assert "New request" not in UI
    assert "Track your requests" in UI
    assert "Track requests you raised in Assistant" in UI
    assert 'id="notificationsList"' in UI
    assert 'id="myRequestsList"' in UI


def test_request_example_chips_present():
    assert 'data-query="I need HR help with benefits enrollment"' in UI
    assert 'data-query="Raise a legal request about contract review"' in UI
    assert 'data-query="Automation idea: automate invoice approvals"' in UI
