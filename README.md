# Enterprise Agentic AI Assistant

**Live demo:** https://enterprise-agentic-ai-assistant.vercel.app — demo login
credentials are shown on the login screen.

A multi-agent AI assistant for enterprise employee and business processes.
An employee asks a question in natural language; a **LangGraph
orchestrator** applies Responsible AI guardrails, classifies intent with a
confidence score, and conditionally routes through a state graph to a
**specialist agent node** — HR, Legal, IT, or one of the
intelligent-automation lifecycle agents (Automation, QA, Monitoring).
Agents act through a **structured tool registry** against enterprise
connectors (Workday, ServiceNow, SharePoint — mocked in this demo), and
every answer carries an auditable **trace** of how it was produced.

> Note: Workday does not provide individual testing accounts, so this demo
> uses a mocked Workday portal and API responses with realistic fictional
> data. The agents, orchestrator, tool contracts, guardrails, and evaluation
> harness are real; in production, only the mock connectors are replaced
> with the real enterprise APIs. Policy lookup is a deterministic tool over
> a curated knowledge base — deliberately not a RAG/vector-search system.

## Mapped to the enterprise automation lifecycle

| Lifecycle stage | What this system does |
|---|---|
| **Identify opportunity** | Automation agent + `POST /opportunities` score a process (volume, minutes, error rate, systems) into hours saved, a 0–100 priority score, and a recommendation band |
| **Design** | LangGraph `StateGraph` orchestrator + specialist agent nodes with structured tool schemas; human-in-the-loop controls designed in, not bolted on |
| **Integrate** | Connectors for Workday (HR data), ServiceNow (tickets/approvals), SharePoint (documents/access), with `GET /integrations` health checks |
| **Test / UAT** | Golden-case evaluation harness (`GET /eval`): routing, guardrails, and task completion, plus a 279-test pytest suite |
| **Deploy** | FastAPI service + chat UI, deployed on Vercel; Docker image included |
| **Monitor** | Admin-only monitoring: adoption analytics, per-agent performance, and an unanswered-request queue so admins can follow up with people who got no answer |
| **Responsible AI** | PII masking before the LLM, RBAC by role, cross-employee data guard, least-privilege connectors, human approval for writes, full answer trace |

## Agents

- **HR agent** — leave balance and leave-request workflow via the
  Workday connector (eligibility check → manager approval → write-back),
  cited policy lookup
- **Legal agent** — cited policy answers (NDA, privacy, compliance)
- **IT agent** — runbook answers; access requests become human-approved tickets
- **Automation agent** — assesses an automation opportunity from a chat
  description ("Assess automating invoice approvals, 500 times per month,
  20 minutes each, 8% error rate, 3 systems") and returns impact, a
  recommended workflow, integrations, controls, and risks
- **QA agent** *(admin only)* — runs the evaluation harness and summarizes pass/fail by category
- **Monitoring agent** *(admin only)* — adoption summary with a next-action recommendation

## Features

- **Answer trace panel** — every reply has a collapsible "How it answered"
  view of the LangGraph nodes that executed: `pii_guard` →
  `cross_employee_guard` → `classify_intent` (+ confidence) → `rbac_check` →
  specialist agent node → tools executed → `analytics_log`, with latency.
  Denied requests show the conditional edge that short-circuited to analytics
- **Structured tools** — `get_leave_balance`, `check_leave_eligibility`,
  `submit_leave_request`, `decide_leave_request`, `get_my_leave_requests`,
  `lookup_policy`, `create_access_ticket`, `create_routed_request`,
  `score_automation_opportunity`,
  `run_evaluation`, `get_adoption_metrics`, `check_integration_health`,
  each with a JSON-schema input contract and validation (`GET /tools`)
- **Opportunity scoring** — deterministic hours-saved and priority model with
  stated assumptions (automation absorbs 70% of handling time; exceptions
  stay human), via chat or the UI mini-form / `POST /opportunities`
- **Evaluation harness** — 38 golden cases; measured pass rate **100%
  (38/38)**: routing 12/12, guardrails 7/7, task completion 19/19
  (including state-isolated leave-request and chat-raised
  HR/Legal/Automation/General request cases)
- **Session-based login** — role resolved server-side, never trusted from the UI
- **PII masking** — emails, phones, SSNs, and cards redacted before the LLM
- **RBAC** — department-level access enforced at the router
- **Cross-employee safety guard** — refuses queries about other employees' data
- **Human-in-the-loop approvals** — access requests create tickets, not auto-grants
- **HR leave workflow** — chat request with exact dates → eligibility
  tools validate business days (weekends + company holidays excluded),
  balance, and team conflicts → pending request to the assigned manager
  → approval is the only path that deducts the (mock) Workday balance,
  exactly once, with audit trail + queued notifications. Ineligible
  requests are explained and never created; missing dates trigger a
  clarifying question instead of a guess
- **Citations** — policy answers cite their source document
- **Admin-only monitoring** — adoption analytics, evaluation, tool registry,
  and integration health are restricted to admin roles (`hr_admin`,
  `legal_admin`, `it_admin`; managers are not admins), enforced in the API
  (403) and hidden in the UI for employees/managers
- **Unanswered-request queue** — every denied, no-answer (specialist
  fallback), or low-confidence (classification confidence < 0.34) request is
  queued with the person's name, department, reason, and PII-masked question,
  so an admin can follow up with the people who did not get an answer and
  mark each entry resolved (with resolver, timestamp, and note for audit)
- **Agent performance** — per-agent requests, success/denial/no-answer/
  low-confidence counts, success rate, and average/p95 latency for admins
- **Adoption analytics** — requests, denials, and estimated minutes saved
  (estimate: ~10 minutes per auto-answered request)
- **Raise in Assistant, track in Requests** — requests are raised in
  chat, not a form: "Request leave from 2026-12-29 to 2027-01-02",
  "I need SharePoint access for the Q1 planning project",
  "I need HR help with benefits enrollment", "Raise a legal request about contract review",
  "Automation idea: automate invoice approvals", "General request: …".
  Explicit help/request phrasing creates a routed record (policy
  questions like "what is our benefits policy?" stay Q&A and create
  nothing); leave delegates to the manager-approval Workday workflow,
  IT access to the IT-admin approval queue, and
  HR/Legal/Automation/General requests are stored PII-masked and
  routed to the responsible admin queue in Tasks. The `#requests` tab
  is tracking-only for all roles: notifications + **My requests**
  (only the caller's own, pending/approved/rejected/resolved)
- **Employee decision notifications** — leave, IT access, and generic
  request decisions create in-app notifications for the requester:
  sidebar/bell unread badge, toast when a decision arrives while logged
  in (30s polling), combined document-title attention count, and
  mark-read on opening Requests. Re-deciding is idempotent and never
  notifies twice
- **Manager/admin Tasks inbox** — a role-scoped notification tab
  (`#tasks`, managers + admins only) aggregates pending leave approvals
  (assigned manager / HR admin), IT access approvals (IT admin), routed
  generic requests (responsible admins), and unanswered follow-ups
  (admins) from the existing stores. A sidebar count badge,
  document-title count, and toast notify when new work arrives (30s
  background polling); inline Approve/Complete/Reject/Resolve actions
  call the original authorized endpoints. Employees get no Tasks tab
  and an empty `GET /tasks` list
- **Personalized chat per user/role** — one assistant front door, but
  the greeting ("Hi Priya — how can I help?"), role context line,
  header subtitle, and suggestion chips follow the signed-in role:
  employees get leave/HR/Legal/access/automation chips, managers get
  team-approval and assessment chips, and each admin gets their queue
  plus evaluation/integration actions (chips either send a chat
  message, open a tab, or run an existing admin action). Chat history
  is saved per user in browser `localStorage` keyed by employee ID
  (newest 50 messages, structured badges/trace summary re-rendered
  escaped), restored on that user's next login, never shown to
  another user, and removable with **Clear chat**. This is a demo
  convenience: production would store history server-side per user
  with a retention policy and PII handling
- **FastAPI + tabbed UI** — one process serves the API, Swagger docs, and the
  single-file UI with Assistant, universal Requests, Automation,
  manager/admin Tasks, and admin-only Admin and Tracing tabs
  (`#assistant`, `#requests`, `#automation`, `#tasks`, `#admin`,
  `#tracing`). The Assistant view is intentionally just chat +
  suggestion chips + trace timeline — no leave/balance cards and no
  request form; everything is raised in chat, tracked in Requests,
  and approved in Tasks

## Demo scenarios

1. **PTO balance** — "How many leave days do I have left?" (Workday tool + trace)
2. **Leave request → manager approval → employee notified** — as Priya
   (employee) use the **Request leave** chip or ask "Request leave
   from 2026-12-29 to 2027-01-02" in the Assistant chat:
   3 business days (Jan 1 holiday + Jan 2 Saturday excluded), balance
   14 → 11 projected, request `LR-1001` pending with Rahul Verma. Log in
   as Rahul (manager): the **Tasks** tab badge shows the pending leave
   approval (a toast + document-title count appear when it arrives while
   he is logged in) → open **Tasks** → **Approve** → balance becomes 11.
   Back as Priya: the bell/Requests badge and toast announce
   "Leave request LR-1001 approved", My requests shows Approved, and
   opening Requests marks the notification read. Conflict demo: Priya
   requesting 2027-01-12 to 2027-01-14 is blocked because teammate
   Jordan Lee already has approved leave then
2b. **Chat-raised request routing** — as Priya ask in Assistant:
   "I need HR help with benefits enrollment" (or the Legal/Automation
   chips). The agent confirms the `REQ-…` id and routing; it appears
   in **Requests → My requests** as Pending and in the routed admin's
   **Tasks** (HR → HR admin, Legal → Legal admin, IT access → IT
   admin, Automation/General → admins). The admin
   approves/completes/rejects it inline; Priya gets a decision
   notification and the tracked status updates
3. **Legal policy with citation** — "What is our NDA policy?" (manager/admin role)
4. **IT access with approval** — "I need SharePoint access for the
   Q1 planning project" (system + justification captured on the
   ticket; "can I get access to GitHub" works too, while policy
   questions stay Q&A), then approve the ticket as the IT admin
   (Sam) from the sidebar Tasks tab
5. **Automation assessment** — "Assess automating invoice approvals" or use
   the Automation opportunity form in the Automation tab
6. **Evaluation** — log in as an admin and open the Admin tab; "Run
   evaluation": 38/38 golden cases
7. **Admin follow-up** — as an employee ask something unanswerable (e.g.
   "what is our policy"), then log in as an admin: the Admin tab lists you
   in the unanswered queue with the masked question and reason; resolve it
   after follow-up. Agent performance and adoption metrics are admin-only
7b. **Personalization** — log in as Priya (employee), Rahul
   (manager), Meera (HR admin), Alex (Legal admin), and Sam (IT
   admin) in turn: greeting, subtitle, and chips change per role.
   Chat as Priya, log out, log in as Rahul — Priya's chat is not
   visible; back as Priya it is restored. **Clear chat** removes
   only your own saved history
8. **Safety refusal** — ask for another employee's salary; refused before
   the LLM sees it

## API

| Endpoint | Purpose |
|---|---|
| `POST /login`, `POST /logout`, `GET /me` | Session auth |
| `POST /ask` | Ask the multi-agent system (returns answer + trace + latency) |
| `GET /tools` | Structured tool registry metadata *(admin)* |
| `GET /eval` | Run the golden-case evaluation harness *(admin)* |
| `GET /integrations` | Workday / ServiceNow / SharePoint connector health, mock *(admin)* |
| `POST /opportunities` | Score an automation opportunity |
| `GET /analytics` | Adoption metrics summary *(admin)* |
| `GET /admin/overview` | Summary + per-agent performance + unanswered count *(admin)* |
| `GET /admin/unanswered` | Unanswered queue, newest first; `?status=&department=` filters *(admin)* |
| `POST /admin/unanswered/{id}/resolve` | Mark a queued request resolved after follow-up *(admin)* |
| `GET /approvals`, `POST /approvals/{id}` | Human-in-the-loop approval queue |
| `GET /leave/balance` | Own leave balance + manager (mock Workday) |
| `GET /leave/requests` | Own requests; managers/HR admin also see pending approvals assigned to them / all |
| `POST /leave/requests` | Structured leave submit; eligibility checked, ineligible not created |
| `POST /leave/requests/{id}/decide` | Approve/reject; assigned manager or HR admin only (403 otherwise, 404 unknown) |
| `GET /tasks` | Role-scoped task inbox + counts: manager = assigned leave, HR admin = all leave, IT admin = access tickets, admins = routed generic requests + follow-ups; employee = empty list |
| `POST /requests` | Raise a universal request as the signed-in user: `leave` / `it_access` delegate to governed approval workflows; `hr` / `legal` / `automation` / `general` route to admin Tasks. Ineligible leave creates nothing |
| `GET /requests/mine` | Only the caller's own requests across leave, IT access, and generic types, with status counts |
| `POST /requests/{id}/decide` | Approve/reject/complete a generic request; routed admin only, never the requester (403 otherwise, 404 unknown) |
| `GET /notifications` | Own decision notifications, newest first, with unread count |
| `POST /notifications/read` | Mark own notifications read (all, or supplied `notification_ids`) |
| `GET /health`, `GET /docs` | Health check, Swagger UI |

All endpoints except `/`, `/health`, and `/login` require a session token.
Sessions are **stateless HMAC-signed tokens** (12h expiry): any serverless
instance can verify them, so login survives Vercel routing requests to
different instances — an in-memory session dict does not. Set
`SESSION_SECRET` in the environment for production (a labeled demo secret
is the fallback); rotating it revokes all outstanding tokens. Logout is
client-side token discard, bounded by expiry.
Endpoints marked *(admin)* additionally require an admin role
(`hr_admin` / `legal_admin` / `it_admin`) and return 403 otherwise; QA and
Monitoring chat routing is likewise admin-only.

## Universal Requests routing

| Request type | Routed to | Decision path |
|---|---|---|
| Leave | Assigned manager (HR admin can also decide) | Eligibility check → manager approval → mock Workday write-back |
| IT access | IT admin | Human-in-the-loop access ticket; never auto-granted |
| HR help | HR admin | Admin Tasks → Approve / Complete / Reject |
| Legal help | Legal admin | Admin Tasks → Approve / Complete / Reject |
| Automation idea | Admins | Admin Tasks → Approve / Complete / Reject |
| General | Admins | Admin Tasks → Approve / Complete / Reject |

Every decision notifies the requester in-app (bell/badge/toast) and
updates **My requests**. Requesters can never decide their own request,
and generic title/details are PII-masked before storage.

## HR leave workflow

```text
Employee (chat): "Request leave from 2026-12-29 to 2027-01-02"
  -> cross-employee guard (own record only)
  -> HR agent parses exact dates (asks clarification if missing)
  -> check_leave_eligibility tool
       business days excl. weekends + company holidays
       balance before/after · team conflicts · reasons
  -> ineligible? explain why, create nothing
  -> eligible? submit_leave_request tool -> PENDING request
       audit trail + queued manager notification (mock email/Teams)
       balance NOT deducted yet
  -> Manager (or HR admin) approves/rejects in UI, API, or chat
  -> approval only: mock Workday balance deducted exactly once
       (idempotent decide), employee notified, analytics event logged
  -> LangSmith trace shows eligibility/submit/decide tool spans
```

Guardrails: employees can request only for themselves; only the
assigned manager or an HR admin can decide (requesters can never
approve their own leave); duplicate overlapping pending requests and
approved team-leave conflicts block submission; balance is re-checked
at approval time so it can never be overdrawn. Demo data is fictional
and clearly labeled mock Workday — Priya Sharma (14 days) reports to
Rahul Verma; teammate Jordan Lee's approved 2027-01-12..14 leave
powers the conflict demo. Mutable state (leave requests/balances,
generic requests, notifications, access approvals, analytics/
unanswered queue, and all id counters) persists via `store_43.py`:
Upstash Redis when configured (see "Persistent storage" below),
in-memory otherwise — without it, on serverless a request created on
one instance may not be visible on another, since Vercel offers no
session affinity. The Tasks tab polls `GET /tasks` every 30 seconds
for badge/toast notifications; production would use websockets/push
instead of polling, and deliver notifications via email/Teams too.

## Architecture

![Architecture diagram](architecture.svg)

```mermaid
flowchart TD
    U["Users<br/>Employee · Manager · HR/Legal/IT Admins"] --> UI["Web UI (role-aware tabs)<br/>Assistant · Automation · Requests · Tasks · Admin · Tracing"]
    UI --> API["FastAPI<br/>HMAC signed sessions · RBAC · stateless on Vercel"]
    API --> G["LangGraph StateGraph<br/>pii_guard → cross_employee_guard → classify_intent → rbac_check → request_intake/dispatch → analytics_log"]
    G --> A["Specialist agents (one per request)<br/>HR · Legal · IT · Automation · QA · Monitoring"]
    A --> T["Governed structured tools<br/>JSON-schema validated · least privilege"]
    A --> H["Human-in-the-loop approvals<br/>Tasks badge/toast → approve/reject → employee notification"]
    T --> C["Enterprise connectors<br/>Mock Workday · ServiceNow · SharePoint"]
    T --> R[("Upstash Redis<br/>Requests · Tasks · Leave · Notifications · Analytics")]
    G -.-> LS["LangSmith tracing<br/>per-node I/O · tool spans · latency"]
    A -.-> EV["Evaluation harness<br/>38 golden cases"]
```

Orchestration is a **LangGraph `StateGraph`** (`langgraph_agent_31.py`):
typed state (query, user, safe query, department, confidence, answer,
status, tools, trace) flows through guardrail, classification, and RBAC
nodes, then a conditional edge dispatches to exactly one specialist agent
node. Denied paths take a conditional edge straight to analytics — the
specialist node never runs.

```text
START
  -> pii_guard
  -> cross_employee_guard --(denied)--> analytics_log -> END
  -> classify_intent
  -> rbac_check           --(denied)--> analytics_log -> END
  -> conditional dispatch:
       hr_agent | legal_agent | it_agent |
       automation_agent | qa_agent | monitoring_agent
  -> analytics_log -> END
```

The graph is compiled once at startup, without a checkpointer: the API is
stateless per request (sessions are signed tokens, not server state),
and in-memory
checkpoints would accumulate per request on serverless. For multi-turn
conversations, compile with a checkpointer (MemorySaver locally, Postgres
in production) and pass a `thread_id` per conversation.

### Agent tracing with LangSmith

Every request can emit one LangSmith run tree — graph nodes
(`pii_guard` → … → specialist agent → `analytics_log`), one span per
structured tool call, latency, and role metadata — so agent behavior
is inspectable outside the app, not just in the built-in trace panel.
Tracing is **env-gated and off by default**; no key is required to run
the app or the tests, and no key is ever committed.

Setup (free Developer plan, 5,000 traces/month):

1. Create a free account at <https://smith.langchain.com/>.
2. In LangSmith: **Settings → API Keys → Create API Key**.
3. Set environment variables where the app runs — on Vercel:
   **Project → Settings → Environment Variables**:
   `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY=<your key>`, and
   optionally `LANGSMITH_PROJECT=enterprise-agentic-ai-assistant`
   (the default). Locally, export the same variables in your shell.
4. Redeploy (Vercel) or restart (local), ask the assistant a question,
   and open the project in LangSmith — traces appear within seconds.
5. Verify in-app: log in as an admin and open the **Tracing** tab; it
   shows the LangSmith enabled/project/endpoint/last-flush status, a
   prominent **Open LangSmith traces** button, and a guide to inspecting
   per-node input/output state, tool spans, latency, and tags (backed by
   admin-only `GET /admin/tracing`, which reports
   enabled/project/endpoint-host but never the key). The Admin tab keeps
   a compact tracing status line as well.

Troubleshooting — “enabled but Waiting for traces…”:

- **Region endpoint:** if your LangSmith workspace is not on the
  default US endpoint (e.g. the AWS-region UI at
  `aws.smith.langchain.com`), also set
  `LANGSMITH_ENDPOINT=https://aws.api.smith.langchain.com` (EU:
  `https://eu.api.smith.langchain.com`). The app mirrors it to the
  legacy `LANGCHAIN_ENDPOINT`; the Tracing tab shows the endpoint
  host in use.
- **Serverless flush:** the SDK uploads from a background queue, and
  Vercel can freeze the function once the response returns, stranding
  queued traces. `run_graph` therefore flushes synchronously after
  every request (bounded to 5s, never fails the request); the Tracing
  tab / `GET /admin/tracing` reports `last_flush_status`
  (`ok` / `error` / `timeout`) so delivery is verifiable live.
- **Don't set `LANGSMITH_AGENT_ID` / `LANGSMITH_AGENT_ENVIRONMENT`**
  alongside `LANGSMITH_PROJECT`: in langsmith 0.18.x an agent address
  plus a project destination is an error, and the SDK logs it and
  leaves calls untraced. This app traces to a named project and
  ignores the agent vars in-process (`agent_vars_ignored` in the
  tracing status), but removing them from the deployment env is
  cleaner.

Privacy: PII is masked in the first graph node, tool-span inputs are
redacted (user records collapse to role, text is masked), and trace
metadata carries role only — no employee ID or name. The raw `query`
is still in the initial graph state (the guard needs it to detect
PII), so for HR/Legal production data, apply your external-processor
review and consider `LANGSMITH_HIDE_INPUTS=true` (and/or
`LANGSMITH_HIDE_OUTPUTS=true`): traces then keep structure, latency,
and metadata without message content. The demo default leaves inputs
visible so the trace tree is useful in a walkthrough.

### Persistent storage with Upstash Redis

Requests, tasks, notifications, leave state, access approvals, and
the analytics/unanswered queue must survive logout/login and be
visible to every user — on Vercel serverless, in-memory module state
does neither (each request can land on a different instance).
`store_43.py` therefore persists each mutable collection as one
JSON document under `ea:v1:<collection>` in **Upstash Redis** over
its REST API (no new dependency — one HTTPS POST per command via
`requests`). Modules load-on-read and save-on-write, so every
instance sees the same state; seed data (users, policies, holidays,
team directory) stays in code. The eval harness runs with
persistence suspended, so golden cases never pollute the store.

Setup (free tier is plenty for the demo):

1. On Vercel: **Project → Storage → Create Database → Upstash Redis**
   (free plan), and connect it to the project. Vercel auto-adds
   `KV_REST_API_URL` / `KV_REST_API_TOKEN` environment variables.
   (Manual alternative: create a database at
   <https://upstash.com/> and set `UPSTASH_REDIS_REST_URL` /
   `UPSTASH_REDIS_REST_TOKEN` yourself — either pair works.)
2. **Redeploy** so the function picks up the new env vars.
3. Verify: log in as an admin — `GET /admin/tracing` includes
   `storage: {backend: "upstash", configured: true, ...}` (never the
   URL or token). Then raise a request as Priya, log out/in, and
   confirm it is still in My requests and in the approver's Tasks.

Without the env vars the app runs exactly as before (in-memory;
local dev and tests need no account). If Redis is configured but
unreachable, the app degrades to its in-memory copy instead of
erroring, and the admin status shows the scrubbed last error.

Limitations, honestly: a collection is one JSON document, so writes
are read-modify-write of the whole document — two instances mutating
the same collection at the same instant can lose one update (last
write wins). Fine for demo traffic; production would use per-record
keys/transactions in Redis or Postgres row locks. Analytics and
notifications are capped at the newest 500 entries to bound document
size.

| Module | Role |
|---|---|
| `main_10.py` | FastAPI app and REST endpoints |
| `langgraph_agent_31.py` | LangGraph `StateGraph`: nodes, conditional edges, trace, optional LangSmith |
| `router_agent_8.py` | Word-boundary intent classification + confidence; `route()` entry point delegating to the graph |
| `agents_7.py` | HR / Legal / IT / Automation / QA / Monitoring specialist agents |
| `tools_27.py` | Structured tool registry, validation, opportunity scoring, integration health |
| `eval_28.py` | Golden-case evaluation harness (routing, guardrails, task completion) |
| `knowledge_base_2.py` | Curated HR / Legal / IT policy entries with citations (deterministic lookup) |
| `workday_connector_6.py` | Workday client (mock + real OAuth 2.0 REST); mock holiday calendar, team/manager data, leave eligibility/request/decision store with audit + notifications |
| `pii_filter_3.py` | PII detection and masking |
| `rbac_4.py` | Role-based access control |
| `personal_data_guard_24.py` | Cross-employee safety guard |
| `approvals_23.py` | Human-in-the-loop approval workflow |
| `auth_21.py` | Login + stateless HMAC-signed session tokens (serverless-safe) |
| `llm_client_5.py` | LLM wrapper (mock + OpenAI) |
| `analytics_9.py` | Adoption metrics, agent performance, unanswered queue |
| `tracing_35.py` | LangSmith agent tracing: env gating, status, input redaction |
| `tasks_38.py` | Manager/admin task inbox aggregation over leave, access-approval, generic-request, and unanswered stores |
| `store_43.py` | Persistent document store: Upstash Redis REST when env-configured (`UPSTASH_REDIS_REST_*` or Vercel `KV_REST_API_*`), in-memory fallback, eval suspension, admin-safe status |
| `requests_40.py` | Universal Requests intake/routing (leave + IT access delegate to governed workflows; HR/Legal/Automation/General stored PII-masked), My-requests aggregation, generic decisions, and employee decision notifications |
| `ui_20.html` | Enterprise SaaS-style UI (single file, no CDNs): sidebar tabs for Assistant (chat + trace timeline only — simplified; requests are raised in chat), Requests tracking (notifications, My requests),, Automation (opportunity form), manager/admin Tasks (badge + toast notifications, filters, inline approve/complete/reject/resolve), admin-only Admin (analytics, evaluation/metrics actions, unanswered queue, agent performance), and admin-only Tracing (LangSmith status, open-traces button, node/tool inspection guide); notification bell in the header for every role |

## Run locally

```bash
pip install -r requirements_12.txt
uvicorn main_10:app --reload
```

Then open <http://127.0.0.1:8000>. No API key is needed — the demo runs
against mock connectors and a mock LLM by default.

## Run tests and evaluation

```bash
pytest -q        # 279 tests
```

Or, once logged in as an admin, open `GET /eval` for the golden-case harness result.

## Responsible AI & security notes

- PII never reaches the LLM — masked at the router before dispatch.
- Role is never trusted from the client — resolved server-side from the
  directory after verifying the signed session token; the token carries
  only the username and expiry, never the role.
- Access requests go to a human approver, never auto-granted.
- Leave writes go to a human approver too: the agent validates and
  submits, but only the assigned manager/HR admin approval deducts
  balance, exactly once, with an audit trail.
- Cross-employee queries are refused before the LLM sees the prompt, so
  prompt injection cannot bypass access policy.
- Every answer is traceable: guardrails, routing confidence, tools, latency.
- Monitoring data is admin-only, and the unanswered queue stores only the
  PII-masked question (never the raw query), with resolver/timestamp/note
  recorded when an admin follows up — so helping people who got no answer
  does not become a new privacy leak.
- Minutes-saved and hours-saved figures are labeled estimates with stated
  assumptions, not measured production outcomes.
