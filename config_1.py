"""
config_1.py
-----------
Central configuration for the Enterprise Agentic AI Assistant.

Interview talking point:
"I centralized all the knobs here so roles, departments, and model
settings live in one place and the rest of the code stays clean."
"""

# Departments our agents know about
DEPARTMENTS = ["HR", "LEGAL", "IT", "AUTOMATION", "QA", "MONITORING"]

# Roles allowed in the system (used by RBAC)
ROLES = ["employee", "manager", "hr_admin", "legal_admin", "it_admin"]

# Admin roles: only admins may see monitoring / evaluation /
# unanswered-request data (who asked, what went unanswered, agent
# performance). A manager is deliberately NOT an admin.
ADMIN_ROLES = {"hr_admin", "legal_admin", "it_admin"}

# Classification confidence below this is flagged "low_confidence" and
# queued for admin follow-up even though an answer was produced.
LOW_CONFIDENCE_THRESHOLD = 0.34

# Which roles can access which department. AUTOMATION is open to every
# role (anyone can propose/score an automation opportunity); QA and
# MONITORING are admin-only, matching the /eval, /analytics and
# /admin/* API restrictions.
ROLE_ACCESS = {
    "employee":    ["HR", "IT", "AUTOMATION"],
    "manager":     ["HR", "IT", "LEGAL", "AUTOMATION"],
    "hr_admin":    ["HR", "AUTOMATION", "QA", "MONITORING"],
    "legal_admin": ["LEGAL", "AUTOMATION", "QA", "MONITORING"],
    "it_admin":    ["IT", "AUTOMATION", "QA", "MONITORING"],
}

# LLM settings (we use a mock LLM by default so the demo runs without a key)
LLM_MODE = "mock"          # "mock" or "openai"
LLM_MODEL = "gpt-4o-mini"  # used only when LLM_MODE == "openai"

# Responsible AI guardrails
ENABLE_PII_FILTER = True
ENABLE_RBAC = True
ENABLE_ANALYTICS = True

# Workday connector mode. "mock" uses an in-memory dict so the demo runs
# offline. "real" hits the actual Workday REST API using OAuth 2.0.
# Set this to "real" only when the env vars in .env are populated.
import os
WORKDAY_MODE = os.getenv("WORKDAY_MODE", "mock")   # "mock" or "real"

# Workday REST API settings (used only when WORKDAY_MODE == "real")
WORKDAY_TENANT        = os.getenv("WORKDAY_TENANT", "")        # e.g. "acme"
WORKDAY_HOST          = os.getenv("WORKDAY_HOST", "")          # e.g. "wd2-impl-services1.workday.com"
WORKDAY_CLIENT_ID     = os.getenv("WORKDAY_CLIENT_ID", "")
WORKDAY_CLIENT_SECRET = os.getenv("WORKDAY_CLIENT_SECRET", "")
WORKDAY_REFRESH_TOKEN = os.getenv("WORKDAY_REFRESH_TOKEN", "")
