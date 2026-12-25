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

# Which roles can access which department's knowledge base
# AUTOMATION / QA / MONITORING are open to every demo role so the full
# automation lifecycle can be showcased in one login. In production,
# QA and MONITORING would be restricted to analyst/admin roles.
_SHOWCASE = ["AUTOMATION", "QA", "MONITORING"]
ROLE_ACCESS = {
    "employee":    ["HR", "IT"] + _SHOWCASE,              # regular employees: HR + IT self-service
    "manager":     ["HR", "IT", "LEGAL"] + _SHOWCASE,     # managers also see legal policies
    "hr_admin":    ["HR"] + _SHOWCASE,
    "legal_admin": ["LEGAL"] + _SHOWCASE,
    "it_admin":    ["IT"] + _SHOWCASE,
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
