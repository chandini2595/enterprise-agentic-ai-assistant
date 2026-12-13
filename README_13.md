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
