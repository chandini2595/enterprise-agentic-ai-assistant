---
title: Enterprise Agentic AI Assistant
emoji: 🤖
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: true
license: mit
short_description: Multi-agent AI assistant for HR, Legal, and IT with RBAC and Responsible AI guardrails.
---

# Enterprise Agentic AI Assistant

A multi-agent AI assistant that automates HR, Legal, and IT employee requests,
built to reduce manual ticket triage. An employee asks a question in natural
language; a **router agent** applies safety guardrails, then dispatches to a
**specialist agent** (HR, Legal, or IT). Each specialist pulls grounded context
from its own source — the HR agent also calls a **Workday connector** — and
returns a cited answer.

**Try the live demo** — demo login credentials are shown on the login screen.

> Note: Workday does not provide individual testing accounts, so this demo uses
> a mocked Workday portal and API responses with realistic fictional data. The
> agents, orchestrator, tool contracts, guardrails, and evaluation are real; in
> production, only the mock connector is replaced with the real Workday API.

## Features

- **Multi-agent routing** — specialist agents for HR, Legal, and IT
- **Session-based login** — role resolved server-side, never trusted from the UI
- **PII masking** — emails, phones, SSNs, and cards redacted before the LLM
- **RBAC** — department-level access enforced at the router
- **Cross-employee safety guard** — refuses queries about other employees' personal data
- **Human-in-the-loop approvals** — access requests create tickets, not auto-grants
- **Citations** — every knowledge-base answer cites its source document
- **Workday connector** — mock for demo; real OAuth 2.0 REST client included
- **Adoption analytics** — tracks requests, denials, and minutes saved
- **FastAPI + chat UI** — one process serves the API, Swagger docs, and the UI
- **Pytest suite** — guardrails, agents, router, API, auth, approvals, and safety

## Demo scenarios

1. **PTO balance** — ask "How many leave days do I have left?"
2. **IT access with approval** — request SharePoint access, then approve the ticket as the IT admin
3. **Legal policy with citation** — ask "What is our NDA policy?"
4. **Safety refusal** — ask for another employee's salary and watch it get refused before the LLM sees it

## Architecture

| Module | Role |
|---|---|
| `main_10.py` | FastAPI app and REST endpoints |
| `router_agent_8.py` | Orchestrator: guardrails, intent classification, dispatch |
| `agents_7.py` | HR / Legal / IT specialist agents |
| `knowledge_base_2.py` | HR / Legal / IT knowledge bases with citations |
| `workday_connector_6.py` | Workday client (mock + real OAuth 2.0 REST) |
| `pii_filter_3.py` | PII detection and masking |
| `rbac_4.py` | Role-based access control |
| `personal_data_guard_24.py` | Cross-employee safety guard |
| `approvals_23.py` | Human-in-the-loop approval workflow |
| `auth_21.py` | Session-based login |
| `llm_client_5.py` | LLM wrapper (mock + OpenAI) |
| `analytics_9.py` | Adoption metrics |
| `ui_20.html` | Chat UI served by FastAPI |

## Run locally

```bash
pip install -r requirements_12.txt
uvicorn main_10:app --reload
```

Then open <http://127.0.0.1:8000>. No API key is needed for the demo — it runs
against the mock Workday connector and mock LLM by default.

## Run tests

```bash
pytest -v
```

## Responsible AI & security notes

- PII never reaches the LLM — masked at the router before dispatch.
- Role is never trusted from the client — resolved from the session token.
- Access requests go to a human approver, never auto-granted.
- Cross-employee queries are refused before the LLM sees the prompt, so prompt
  injection cannot bypass access policy.
