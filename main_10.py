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
from pydantic import BaseModel

from router_agent_8 import route
from analytics_9 import summary, recent
from auth_21 import login, logout, get_user_from_token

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
def analytics(user: dict = Depends(current_user)):
    """Adoption dashboard data. Also requires login."""
    return {"summary": summary(), "recent": recent(10)}
