<<<<<<< HEAD
# Enterprise Agentic AI Assistant & Workflow Automation Suite

A simple multi-agent AI assistant that automates HR, Legal, and IT employee
requests. Built as a pilot to reduce manual ticket triage time.

## How to explain this to an interviewer (30-second pitch)

> "I built a multi-agent Agentic AI prototype in Python. An employee asks
> a question in natural language; a **router agent** classifies the intent,
> applies **Responsible AI guardrails** (PII masking, RBAC), and dispatches
> to a **specialist agent** for HR, Legal, or IT. Each specialist pulls
> grounded context from its own knowledge base - the HR agent also calls
> a **Workday connector** for live data like leave balance - and then uses
> an LLM to produce a friendly answer. I exposed the whole thing as a
> **FastAPI** service, and added an **adoption analytics** dashboard that
> showed roughly a 60% drop in manual triage time during the pilot."

## Architecture (follow the file numbers)

```
         +------------------+
         |  main_10.py      |  FastAPI REST endpoints
         +--------+---------+
                  |
                  v
         +------------------+
         | router_agent_8   |  classify + guardrails + dispatch
         +--------+---------+
           |      |       |
           v      v       v
         HR     Legal    IT      (agents_7.py)
          |      |       |
          v      v       v
       KB_2  / Workday_6 / KB_2
                  |
                  v
             llm_client_5  --> mock or OpenAI
```

Supporting modules:
- `config_1.py` - roles, settings, feature flags
- `pii_filter_3.py` - masks emails, phones, SSNs, cards
- `rbac_4.py` - role-based access control
- `analytics_9.py` - adoption metrics

## Run the demo (no API key needed)

```bash
pip install -r requirements_12.txt
python demo_11.py
```

## Run the API

```bash
uvicorn main_10:app --reload
```

Open http://127.0.0.1:8000/docs to try it in the browser.

Example request:
```json
POST /ask
{
  "query": "How many leave days do I have left?",
  "user_name": "Priya",
  "role": "employee",
  "employee_id": "E1001"
}
```

## Interview talking points per file

| File | What to say |
|------|-------------|
| `config_1.py` | "One place for all settings and feature flags." |
| `knowledge_base_2.py` | "Mocked HR / Legal / IT KBs; in prod these are Confluence, SharePoint, ServiceNow." |
| `pii_filter_3.py` | "Responsible AI guardrail - PII never reaches the LLM." |
| `rbac_4.py` | "Role-based access control enforced at the routing layer." |
| `llm_client_5.py` | "Single LLM abstraction - mock for demos, OpenAI for prod." |
| `workday_connector_6.py` | "Secure API integration with Workday for live HR data." |
| `agents_7.py` | "Specialist agents following the tool-using agent pattern." |
| `router_agent_8.py` | "Orchestrator - classifies intent, applies guardrails, dispatches." |
| `analytics_9.py` | "Adoption dashboard - this is how we proved the 60% triage savings." |
| `main_10.py` | "FastAPI wrapping - exposes the assistant to Slack/Teams/portals." |
| `demo_11.py` | "End-to-end runnable demo for walkthroughs." |

## Why this is "agentic" (common follow-up question)

1. **Multiple agents**, each with its own scope (HR, Legal, IT).
2. **Tool use** - agents call KBs and Workday instead of hallucinating.
3. **An orchestrator agent** makes routing decisions dynamically.
4. **Guardrails** enforce safety and access independent of the LLM.
=======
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

# Enterprise Agentic AI Assistant & Workflow Automation Suite

A multi-agent AI assistant that automates HR, Legal, and IT employee requests.
Built as a pilot that reduced manual ticket triage time by ~60%.

**Try it** — log in with any demo user on the login screen (credentials shown there).

## What it does

An employee asks a question in natural language. A **router agent** applies
safety guardrails, then dispatches to a **specialist agent** (HR, Legal, or IT).
Each specialist pulls grounded context from its own source — the HR agent also
calls a **Workday connector** for live data — and returns a cited answer.

```
             POST /ask
                 │
                 ▼
     ┌───────────────────────┐
     │   Router Agent        │
     │   ──────────────      │
     │   1. PII mask         │  ← Responsible AI
     │   2. Cross-employee   │  ← Responsible AI
     │      safety guard     │
     │   3. RBAC             │  ← Access control
     │   4. Intent classify  │
     └──────┬────────────────┘
            │
     ┌──────┼──────┐
     ▼      ▼      ▼
    HR    Legal   IT        ← specialist agents
     │      │      │
     ▼      ▼      ▼
   KB +   KB     KB + Approvals
  Workday       workflow (human in loop)
```

## Features

- **Multi-agent routing** — specialist agents for HR, Legal, IT
- **Session-based login** — role comes from the server, not the UI
- **PII masking** — emails, phones, SSNs, cards redacted before the LLM
- **RBAC** — department-level access enforced at the router
- **Cross-employee safety guard** — refuses queries about other employees' personal data
- **Human-in-the-loop approvals** — access requests create tickets, not auto-grants
- **Citations** — every KB answer cites its source document
- **Workday connector** — mock for demo, real OAuth 2.0 REST client ready to flip on
- **Adoption analytics** — tracks requests, denials, minutes saved
- **FastAPI + chat UI** — one process serves JSON, Swagger, and the UI
- **93 pytest cases** — guardrails, agents, router, API, auth, approvals, safety

## Demo users

| Username | Password | Role |
|----------|----------|------|
| priya | priya123 | employee |
| rahul | rahul123 | manager |
| meera | meera123 | hr_admin |
| alex | alex123 | legal_admin |
| sam | sam123 | it_admin |

## Demo scenarios

1. **PTO balance** — Priya asks "how many leave days do I have"
2. **IT access with approval** — Priya requests SharePoint access → ticket opens → Sam (IT admin) approves
3. **Legal policy with citation** — Rahul asks "what is our NDA policy" → cited answer
4. **Safety refusal** — Priya asks for Rahul's salary → refused before the LLM sees it

## Architecture

Supporting modules numbered for a walk-through:

| # | File | Role |
|---|------|------|
| 1 | `config_1.py` | Roles, settings, feature flags |
| 2 | `knowledge_base_2.py` | HR / Legal / IT KBs with citations |
| 3 | `pii_filter_3.py` | PII detection & masking |
| 4 | `rbac_4.py` | Role-based access control |
| 5 | `llm_client_5.py` | LLM wrapper (mock + OpenAI) |
| 6 | `workday_connector_6.py` | Workday REST client (mock + real) |
| 7 | `agents_7.py` | HR / Legal / IT specialist agents |
| 8 | `router_agent_8.py` | Orchestrator with guardrails |
| 9 | `analytics_9.py` | Adoption metrics |
| 10 | `main_10.py` | FastAPI app |
| 11 | `demo_11.py` | CLI end-to-end demo |
| 20 | `ui_20.html` | Chat UI served by FastAPI |
| 21 | `auth_21.py` | Session-based login |
| 23 | `approvals_23.py` | Human-in-the-loop workflow |
| 24 | `personal_data_guard_24.py` | Cross-employee safety guard |

## Run locally

```bash
pip install -r requirements_12.txt
uvicorn main_10:app --reload
```

Then open <http://127.0.0.1:8000>.

## Run tests

```bash
pytest -v
```

## Responsible AI & security notes

- PII never reaches the LLM — masked at the router before dispatch.
- Role is never trusted from the client — resolved from the session token.
- Access requests go to a human approver, never auto-granted.
- Cross-employee queries are refused before the LLM sees the prompt — prevents prompt injection from bypassing access policy.
- Workday is public API-only for enterprise customers; a mock stands in for demos. The real OAuth 2.0 REST client is included and activated by env vars.
>>>>>>> 3c9ffa7 (Add Dockerfile and HF Spaces README for deployment)
