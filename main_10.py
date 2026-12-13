"""
main_10.py
----------
FastAPI entry point. Serves both the REST API and the chat UI.

Interview talking point:
"One FastAPI process serves the JSON API, the Swagger docs, and the
chat UI. The UI is a single static HTML file that calls /ask and
/analytics - the same endpoints my tests hit."

Run it:
    pip install -r requirements_12.txt
    uvicorn main_10:app --reload
Then open:
    http://127.0.0.1:8000/          <- chat UI
    http://127.0.0.1:8000/docs      <- Swagger API explorer
    http://127.0.0.1:8000/health    <- health check
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from router_agent_8 import route
from analytics_9 import summary, recent

app = FastAPI(
    title="Enterprise Agentic AI Assistant",
    description="Multi-agent assistant for HR, Legal, and IT.",
    version="1.0.0",
)

UI_FILE = Path(__file__).parent / "ui_20.html"


class AskRequest(BaseModel):
    query: str
    user_name: str
    role: str = "employee"           # employee | manager | hr_admin | ...
    employee_id: str | None = None   # optional, used for Workday lookups


@app.get("/", include_in_schema=False)
def ui():
    """Serve the chat UI at the root URL."""
    return FileResponse(UI_FILE)


@app.get("/health")
def health():
    """Liveness probe."""
    return {"status": "ok", "service": "Enterprise Agentic AI Assistant"}


@app.post("/ask")
def ask(req: AskRequest):
    """
    Main endpoint. Employee sends a question, router agent decides which
    specialist handles it, returns a grounded answer.
    """
    user = {
        "name": req.user_name,
        "role": req.role,
        "employee_id": req.employee_id,
    }
    return route(req.query, user)


@app.get("/analytics")
def analytics():
    """Adoption dashboard data."""
    return {"summary": summary(), "recent": recent(10)}
