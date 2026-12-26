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
    mark_resolved,
    recent,
    summary,
    unanswered,
)
from rbac_4 import is_admin
from auth_21 import login, logout, get_user_from_token
from approvals_23 import list_approvals, decide
from tools_27 import list_tools, execute_tool, ToolError
from tracing_35 import configure_tracing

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
    result = decide(approval_id, user, decision.approve)
    if result is None:
        raise HTTPException(status_code=404, detail="Approval not found")
    return result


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
    API key itself. Setup: see tracing_35.py / README.
    """
    return configure_tracing()
