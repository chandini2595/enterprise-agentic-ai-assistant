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
    # Chips are rendered per role from ROLE_PERSONALIZATION now.
    assert 'query: "Request leave from 2026-12-29 to 2027-01-02"' in UI
    assert 'label: "My leave requests"' in UI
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
    assert 'query: "I need HR help with benefits enrollment"' in UI
    assert 'query: "Raise a legal request about contract review"' in UI
    assert 'query: "Automation idea: automate invoice approvals"' in UI


# ---- per-user / per-role chat personalization ----

def test_personalized_greeting_and_clear_chat_markup():
    for element_id in ("greetingTitle", "greetingContext",
                       "greetingExamples", "clearChatBtn", "chips"):
        assert f'id="{element_id}"' in UI
    assert "Hi ${firstName(currentUser)} — how can I help?" in UI
    assert "personalizeChat(user)" in extract_function("showApp")
    # Header subtitle carries name + role context on Assistant.
    assert "personalizationFor(currentUser).label" in UI


def test_history_is_keyed_by_employee_and_survives_logout():
    assert 'CHAT_HISTORY_PREFIX = "ea_chat_history:"' in UI
    assert "user.employee_id || user.username" in UI
    assert "CHAT_HISTORY_MAX = 50" in UI
    # Logout / showLogin clear the visible chat, never stored history.
    start = UI.index('getElementById("logoutBtn")')
    handler = UI[start:start + 800]
    assert "ea_chat_history" not in handler
    assert "chatHistoryKey" not in handler
    login_body = extract_function("showLogin")
    assert 'messages.innerHTML = ""' in login_body
    assert "localStorage.removeItem" not in login_body
    # Clear chat removes only the current user's key.
    clear_start = UI.index('getElementById("clearChatBtn").addEventListener')
    clear_handler = UI[clear_start:clear_start + 600]
    assert "localStorage.removeItem(key)" in clear_handler
    assert "chatHistoryKey(currentUser)" in clear_handler


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_role_chips_greeting_and_history_isolation_in_node(tmp_path):
    block = UI[UI.index("const ROLE_PERSONALIZATION"):
               UI.index("const TAB_COPY")]
    harness = """
let currentUser = null;
let currentChatHistory = [];
const store = {};
const localStorage = {
  getItem: k => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
  removeItem: k => { delete store[k]; },
};
const document = { getElementById: () => null };
""" + block + "\n".join(
        extract_function(name)
        for name in ("escapeHtml", "badgesHtml")
    ) + """
const assert = require("assert");
// Greeting data per role.
const priya = { name: "Priya Sharma", role: "employee", employee_id: "E1001" };
const rahul = { name: "Rahul Verma", role: "manager", employee_id: "E1002" };
assert.strictEqual(firstName(priya), "Priya");
assert.strictEqual(personalizationFor(priya).label, "Employee");
assert.strictEqual(personalizationFor(rahul).label, "Manager");
assert.strictEqual(personalizationFor({ role: "hr_admin" }).label, "HR Admin");
assert.strictEqual(personalizationFor({ role: "legal_admin" }).label, "Legal Admin");
assert.strictEqual(personalizationFor({ role: "it_admin" }).label, "IT Admin");
// Role chips: right actions, no dead/admin chips for employee+manager.
const labels = role => personalizationFor({ role }).chips.map(c => c.label);
assert.ok(labels("employee").includes("Leave balance"));
assert.ok(labels("employee").includes("SharePoint access"));
assert.ok(!labels("employee").some(l => l.includes("evaluation")));
assert.ok(labels("manager").includes("Team leave approvals \u2192"));
assert.ok(!labels("manager").some(l => /evaluation|metrics/i.test(l)));
assert.ok(labels("hr_admin").includes("Run evaluation"));
assert.ok(labels("hr_admin").includes("Unanswered queue \u2192"));
assert.ok(labels("legal_admin").includes("NDA policy"));
assert.ok(labels("it_admin").includes("Integration health"));
for (const role of Object.keys(ROLE_PERSONALIZATION)) {
  for (const chip of ROLE_PERSONALIZATION[role].chips) {
    assert.ok(chip.query || chip.tab || chip.action, role + " " + chip.label);
    if (chip.tab === "admin") assert.ok(role.endsWith("_admin"));
  }
}
// History isolation: Priya's chat never loads for Rahul, and back.
currentUser = priya;
currentChatHistory = [{ cls: "user", text: "my secret question" }];
saveChatHistory();
assert.strictEqual(loadChatHistory(rahul).length, 0);
assert.strictEqual(loadChatHistory(priya)[0].text, "my secret question");
// Cap at 50 newest.
currentChatHistory = Array.from({ length: 60 },
  (_, i) => ({ cls: "user", text: "m" + i }));
saveChatHistory();
const capped = loadChatHistory(priya);
assert.strictEqual(capped.length, 50);
assert.strictEqual(capped[0].text, "m10");
// Corrupt stored history loads as empty, not a crash.
store[chatHistoryKey(rahul)] = "not json";
assert.deepStrictEqual(loadChatHistory(rahul), []);
// Restored badges are rebuilt escaped, never raw stored HTML.
const html = badgesHtml({ department: "<script>x</script>",
  status: "ok", confidence: 0.9, pii_detected: ["email"] });
assert.ok(!html.includes("<script>"));
assert.ok(html.includes("&lt;script&gt;"));
console.log("PERSONALIZATION_OK");
"""
    script = tmp_path / "personalization.js"
    script.write_text(harness)
    result = subprocess.run(
        ["node", str(script)], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    assert "PERSONALIZATION_OK" in result.stdout


def test_nav_clicks_use_delegation_and_badge_never_intercepts():
    # Live failure: Sam (it_admin) clicking sidebar Tasks did not
    # switch views, while #tasks hash worked. Nav clicks are now
    # delegated on the container via closest(), and badge/icon
    # children are pointer-events:none so the anchor is the target.
    assert 'document.querySelector(".nav").addEventListener("click"' in UI
    assert 'e.target.closest("a[data-tab]")' in UI
    assert ".nav a svg, .nav a .nav-badge, .nav a .nav-count-badge" in UI
    assert "pointer-events: none" in UI
    # Every tab link carries data-tab for the delegated handler.
    for tab in ("assistant", "automation", "requests", "tasks",
                "admin", "tracing"):
        assert f'data-tab="{tab}"' in UI
