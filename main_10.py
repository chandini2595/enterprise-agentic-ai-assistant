"""
main_10.py
----------
FastAPI entry point. Serves the REST API and the chat UI, with login.

Interview talking point:
"One FastAPI process serves the JSON API, the Swagger docs, the chat UI,
and session-based auth. The role is never trusted from the client - it
comes from the server's user directory after login."

Run it:
    pip install -r requirements_12.txt
    uvicorn main_10:app --reload
Then open:
    http://127.0.0.1:8000/          <- chat UI (shows login first)
    http://127.0.0.1:8000/docs      <- Swagger API explorer
    http://127.0.0.1:8000/health    <- health check
"""

from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from router_agent_8 import route
from analytics_9 import (
    agent_performance,
    log_request,
    mark_resolved,
    recent,
    summary,
    unanswered,
)
from rbac_4 import is_admin
from auth_21 import login, logout, get_user_from_token
from approvals_23 import list_approvals, decide
from tools_27 import list_tools, execute_tool, ToolError
from store_43 import storage_status
from tracing_35 import configure_tracing
from workday_connector_6 import list_leave_requests_for
from tasks_38 import list_tasks
from requests_40 import (
    RequestAuthorizationError,
    RequestNotFound,
    RequestValidationError,
    create_universal_request,
    decide_generic_request,
    list_my_requests,
    list_notifications,
    mark_notifications_read,
    notify_access_decision,
)

app = FastAPI(
    title="Enterprise Agentic AI Assistant",
    description="Multi-agent assistant for HR, Legal, and IT.",
    version="1.0.0",
)

UI_FILE = Path(__file__).parent / "ui_20.html"


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------
class LoginRequest(BaseModel):
    username: str
    password: str


class AskRequest(BaseModel):
    """Only the query comes from the client. User identity comes from
    the session token, not the request body."""
    query: str


# ---------------------------------------------------------------------------
# Auth dependency
# ---------------------------------------------------------------------------
def current_user(authorization: str | None = Header(default=None)) -> dict:
    """Extract and validate a bearer token from the Authorization header."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = authorization.split(" ", 1)[1]
    user = get_user_from_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return user


def require_admin(user: dict = Depends(current_user)) -> dict:
    """Monitoring/evaluation/unanswered data is admin-only.

    Admins (hr_admin, legal_admin, it_admin) need to see who did not
    get an answer and how agents perform; employees and managers do
    not. The role comes from the session, never the request.
    """
    if not is_admin(user.get("role")):
        raise HTTPException(
            status_code=403,
            detail=(
                "Admin role required: monitoring, evaluation, and "
                "unanswered-request data are restricted to admin roles "
                "(hr_admin, legal_admin, it_admin)."
            ),
        )
    return user


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def ui():
    """Serve the chat UI at the root URL."""
    return FileResponse(UI_FILE)


@app.get("/health")
def health():
    return {"status": "ok", "service": "Enterprise Agentic AI Assistant"}


@app.post("/login")
def login_endpoint(req: LoginRequest):
    """Exchange username/password for a session token."""
    result = login(req.username, req.password)
    if not result:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    return result


@app.post("/logout")
def logout_endpoint(authorization: str | None = Header(default=None)):
    if authorization and authorization.startswith("Bearer "):
        logout(authorization.split(" ", 1)[1])
    return {"ok": True}


@app.get("/me")
def me(user: dict = Depends(current_user)):
    """Return the currently logged-in user. Used by the UI on page load."""
    return user


@app.post("/ask")
def ask(req: AskRequest, user: dict = Depends(current_user)):
    """
    Main endpoint. The authenticated user's role and employee_id come
    from the session, not the request body - so a client can't lie about
    who they are.
    """
    return route(req.query, user)


@app.get("/analytics")
def analytics(user: dict = Depends(require_admin)):
    """Adoption dashboard data. Admin only."""
    return {"summary": summary(), "recent": recent(10)}


# ---------------------------------------------------------------------------
# Human-in-the-loop approvals (IT admin only)
# ---------------------------------------------------------------------------
class ApprovalDecision(BaseModel):
    approve: bool


def _require_it_admin(user: dict) -> None:
    if user.get("role") != "it_admin":
        raise HTTPException(status_code=403, detail="IT admin role required")


@app.get("/approvals")
def get_approvals(status: str | None = None, user: dict = Depends(current_user)):
    """List approval tickets. IT admins see everything; others see only
    their own."""
    if user.get("role") == "it_admin":
        return list_approvals(status=status)
    return [a for a in list_approvals(status=status)
            if a.get("requester_id") == user.get("employee_id")]


@app.post("/approvals/{approval_id}")
def decide_approval(
    approval_id: str,
    decision: ApprovalDecision,
    user: dict = Depends(current_user),
):
    """Approve or reject a pending ticket. IT admin only."""
    _require_it_admin(user)
    before = next(
        (a for a in list_approvals() if a.get("id") == approval_id), None
    )
    was_pending = bool(before and before.get("status") == "pending")
    result = decide(approval_id, user, decision.approve)
    if result is None:
        raise HTTPException(status_code=404, detail="Approval not found")
    if was_pending and result.get("status") in ("approved", "rejected"):
        notify_access_decision(result)
    return result


# ---------------------------------------------------------------------------
# HR leave workflow: request -> manager approval -> Workday write-back
# Identity/role always come from the session token. Employees see only
# their own requests; managers also see pending requests assigned to
# them; HR admins see all. Approval is the only balance write.
# ---------------------------------------------------------------------------
class LeaveSubmitRequest(BaseModel):
    start_date: str
    end_date: str
    reason: str | None = None


class LeaveDecisionRequest(BaseModel):
    decision: str  # "approve" | "reject"
    note: str | None = None


@app.get("/leave/balance")
def leave_balance(user: dict = Depends(current_user)):
    """Own leave balance + manager (mock Workday)."""
    data = list_leave_requests_for(user)
    return {
        "employee_id": data["employee_id"],
        "employee_name": data["employee_name"],
        "manager_id": data["manager_id"],
        "manager_name": data["manager_name"],
        "leave_balance_days": data["leave_balance_days"],
        "source": data["source"],
    }


@app.get("/leave/requests")
def leave_requests(user: dict = Depends(current_user)):
    """Own requests; managers/HR admin also get pending approvals."""
    return list_leave_requests_for(user)


@app.post("/leave/requests")
def submit_leave(req: LeaveSubmitRequest, user: dict = Depends(current_user)):
    """Structured submit (chat uses the same governed tools).

    Eligibility is checked first; ineligible requests are not
    created and the reasons are returned with ok=False.
    """
    if not user.get("employee_id"):
        raise HTTPException(status_code=403, detail="Employee record required")
    try:
        eligibility = execute_tool(
            "check_leave_eligibility",
            employee_id=user["employee_id"],
            start_date=req.start_date,
            end_date=req.end_date,
        )
        if not eligibility["eligible"]:
            log_request(
                user, "HR", status="ok",
                masked_query="leave request (structured form)",
                tools_used=["check_leave_eligibility"],
                event_type="leave_request_ineligible",
                metadata={"reasons": eligibility["reasons"]},
            )
            return {
                "ok": False, "created": False,
                "eligibility": eligibility, "request": None,
            }
        kwargs = {
            "employee_id": user["employee_id"],
            "start_date": req.start_date,
            "end_date": req.end_date,
        }
        if req.reason:
            kwargs["reason"] = req.reason
        result = execute_tool("submit_leave_request", **kwargs)
    except ToolError as e:
        raise HTTPException(status_code=422, detail=str(e))
    log_request(
        user, "HR", status="ok",
        masked_query="leave request (structured form)",
        tools_used=["check_leave_eligibility", "submit_leave_request"],
        event_type="leave_request_submitted",
        metadata={
            "request_id": (result.get("request") or {}).get("id"),
            "business_days": eligibility["business_days"],
        },
    )
    return result


@app.post("/leave/requests/{request_id}/decide")
def decide_leave(
    request_id: str,
    req: LeaveDecisionRequest,
    user: dict = Depends(current_user),
):
    """Approve/reject. Assigned manager or HR admin only (403 else)."""
    if not user.get("employee_id"):
        raise HTTPException(status_code=403, detail="Employee record required")
    kwargs = {
        "request_id": request_id,
        "manager_id": user["employee_id"],
        "decision": req.decision,
        "decider_role": user.get("role") or "employee",
    }
    if req.note:
        kwargs["note"] = req.note
    try:
        result = execute_tool("decide_leave_request", **kwargs)
    except PermissionError as e:
        log_request(
            user, "HR", status="denied",
            masked_query=f"leave decision {request_id}",
            reason=str(e),
            tools_used=["decide_leave_request"],
            event_type="leave_request_decision_denied",
            metadata={"request_id": request_id},
        )
        raise HTTPException(status_code=403, detail=str(e))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ToolError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if not result.get("ok"):
        raise HTTPException(
            status_code=409,
            detail=result.get("error", "Decision could not be completed"),
        )
    decided = result["request"]
    log_request(
        user, "HR", status="ok",
        masked_query=f"leave decision {request_id}",
        tools_used=["decide_leave_request"],
        event_type="leave_request_decided",
        metadata={
            "request_id": request_id,
            "decision": decided["status"],
            "already_decided": result.get("already_decided", False),
            "business_days": decided["business_days"],
        },
    )
    return result


# ---------------------------------------------------------------------------
# Manager/admin task inbox + notifications
# Aggregates existing pending work without duplicating state. Actions
# still go through the original leave/access/follow-up endpoints.
# ---------------------------------------------------------------------------
@app.get("/tasks")
def tasks(user: dict = Depends(current_user)):
    """Role-scoped pending tasks for the Tasks tab badge/toast.

    Manager: assigned leave approvals. HR admin: all leave approvals.
    IT admin: access approvals. Admins: routed generic requests and
    unanswered follow-ups. Employee: 200 with an empty list (and no
    Tasks tab in the UI).
    """
    return list_tasks(user)


# ---------------------------------------------------------------------------
# Universal Requests tab (everyone) + employee notifications
# Anyone can raise a request; routing stays governed by type. Leave
# and IT access delegate to their existing approval workflows, while
# HR/Legal/Automation/General requests route to admin Tasks.
# ---------------------------------------------------------------------------
class UniversalRequestCreate(BaseModel):
    type: str
    title: str | None = None
    details: str | None = None
    start_date: str | None = None
    end_date: str | None = None


class UniversalRequestDecision(BaseModel):
    decision: str  # approve | reject | complete
    note: str | None = None


class NotificationsReadRequest(BaseModel):
    notification_ids: list[int] | None = None


@app.post("/requests")
def create_request(
    req: UniversalRequestCreate, user: dict = Depends(current_user)
):
    """Raise a request as the signed-in user.

    Ineligible leave returns ok=False/created=False with reasons and
    creates nothing, mirroring chat and POST /leave/requests.
    """
    try:
        result = create_universal_request(
            user,
            request_type=req.type,
            title=req.title,
            details=req.details,
            start_date=req.start_date,
            end_date=req.end_date,
        )
    except RequestValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    created = result.get("request") or {}
    log_request(
        user,
        created.get("department") or req.type.upper(),
        status="ok",
        masked_query=f"universal request: {result.get('type')}",
        tools_used=(
            ["check_leave_eligibility", "submit_leave_request"]
            if result.get("type") == "leave" and result.get("created")
            else ["create_access_ticket"]
            if result.get("type") == "it_access"
            else []
        ),
        event_type=(
            "universal_request_created"
            if result.get("created")
            else "universal_request_ineligible"
        ),
        metadata={
            "request_id": created.get("id"),
            "request_type": result.get("type"),
            "routed_to": created.get("routed_to"),
        },
    )
    return result


@app.get("/requests/mine")
def my_requests(user: dict = Depends(current_user)):
    """Only the caller's own requests, across leave/access/generic."""
    return list_my_requests(user)


@app.post("/requests/{request_id}/decide")
def decide_request(
    request_id: str,
    req: UniversalRequestDecision,
    user: dict = Depends(current_user),
):
    """Decide a generic request. Routed admin only, never requester."""
    try:
        result = decide_generic_request(
            request_id, user, req.decision, note=req.note
        )
    except RequestAuthorizationError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except RequestNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except RequestValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    decided = result["request"]
    log_request(
        user,
        decided.get("department") or "GENERAL",
        status="ok",
        masked_query=f"universal request decision {request_id}",
        event_type="universal_request_decided",
        metadata={
            "request_id": request_id,
            "request_type": decided.get("type"),
            "decision": decided.get("status"),
            "already_decided": result.get("already_decided", False),
        },
    )
    return result


@app.get("/notifications")
def notifications(user: dict = Depends(current_user)):
    """Own decision notifications + unread count for bell/badge."""
    return list_notifications(user)


@app.post("/notifications/read")
def read_notifications(
    req: NotificationsReadRequest | None = None,
    user: dict = Depends(current_user),
):
    """Mark own notifications read (all when no ids are supplied)."""
    return mark_notifications_read(
        user, req.notification_ids if req else None
    )


# ---------------------------------------------------------------------------
# Automation lifecycle: tools, evaluation, integrations, opportunities
# ---------------------------------------------------------------------------
@app.get("/tools")
def tools(user: dict = Depends(require_admin)):
    """Structured tool registry metadata (names, descriptions, schemas)."""
    return {"tools": list_tools()}


@app.get("/eval")
def evaluation(user: dict = Depends(require_admin)):
    """Run the golden-case evaluation harness (routing/guardrails/tasks)."""
    return execute_tool("run_evaluation")


@app.get("/integrations")
def integrations(user: dict = Depends(require_admin)):
    """Connector health for Workday / ServiceNow / SharePoint (mock demo)."""
    return execute_tool("check_integration_health")


class OpportunityRequest(BaseModel):
    process_name: str
    department: str = "Operations"
    volume_per_month: float = Field(ge=0)
    minutes_per_task: float = Field(ge=0)
    error_rate_pct: float = Field(ge=0, le=100)
    systems_count: int = Field(ge=1)


@app.post("/opportunities")
def score_opportunity(req: OpportunityRequest, user: dict = Depends(current_user)):
    """Score an automation opportunity and recommend a workflow."""
    try:
        score = execute_tool(
            "score_automation_opportunity",
            volume_per_month=req.volume_per_month,
            minutes_per_task=req.minutes_per_task,
            error_rate_pct=req.error_rate_pct,
            systems_count=req.systems_count,
        )
    except ToolError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {
        "process_name": req.process_name,
        "department": req.department,
        **score,
        "recommended_workflow": [
            "Intake: capture the request with structured fields.",
            "Validate: data-quality and policy checks before acting.",
            "Agent step: classify, enrich, prepare the transaction via APIs.",
            "Human-in-the-loop: approve exceptions and every write action.",
            "Execute + log: write to the system of record with an audit trail.",
            "Monitor: adoption, denial rate, latency, and business outcome.",
        ],
        "controls": [
            "Least-privilege service accounts per connector",
            "PII masking before any LLM call",
            "RBAC by role; human approval for writes",
            "Audit logging and evaluation gate before promotion",
        ],
    }


# ---------------------------------------------------------------------------
# Admin monitoring: unanswered queue + agent performance (admin only)
# ---------------------------------------------------------------------------
@app.get("/admin/overview")
def admin_overview(user: dict = Depends(require_admin)):
    """Admin dashboard: adoption summary, per-agent performance, and
    how many people are waiting for follow-up."""
    queue = unanswered()
    return {
        "summary": summary(),
        "agent_performance": agent_performance(),
        "unanswered_count": len(queue),
    }


@app.get("/admin/unanswered")
def admin_unanswered(
    status: str | None = None,
    department: str | None = None,
    user: dict = Depends(require_admin),
):
    """People who did not get a satisfactory answer (denied /
    no-answer / low-confidence), newest first, PII-masked queries
    only, so an admin can follow up with them."""
    queue = unanswered(status_filter=status, department=department)
    return {"unanswered": queue, "count": len(queue)}


class ResolveRequest(BaseModel):
    note: str | None = None


@app.post("/admin/unanswered/{entry_id}/resolve")
def admin_resolve_unanswered(
    entry_id: int,
    req: ResolveRequest | None = None,
    user: dict = Depends(require_admin),
):
    """Mark an unanswered request resolved after human follow-up."""
    entry = mark_resolved(entry_id, user, note=req.note if req else None)
    if entry is None:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"resolved": entry, "unanswered_count": len(unanswered())}


@app.get("/admin/tracing")
def admin_tracing(user: dict = Depends(require_admin)):
    """LangSmith agent-tracing status (admin only).

    Returns enabled/project/endpoint-host/key-configured - never the
    API key itself. Setup: see tracing_35.py / README. Also carries
    persistent-storage status (backend/configured/last error only -
    never the Redis URL or token; see store_43.py).
    """
    status = configure_tracing()
    status["storage"] = storage_status()
    return status
