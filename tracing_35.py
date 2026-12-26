"""
tracing_35.py
-------------
Explicit LangSmith agent-tracing integration (env-gated, free tier).

LangGraph/LangChain already know how to emit traces; this module makes
the integration deliberate and inspectable instead of incidental:

- ``langsmith_enabled()``  - tracing flag on AND an API key present.
- ``tracing_status()``     - admin-safe status dict (never the key).
- ``configure_tracing()``  - default project + legacy env mirroring so
  both current (``LANGSMITH_*``) and older (``LANGCHAIN_*``) LangChain
  versions pick the settings up.
- ``redact_tool_inputs()`` - input redaction for ``@traceable`` tool
  spans, so tool traces never carry raw user records or unmasked text.

Setup (one-time, ~2 minutes):
    1. Create a free account at https://smith.langchain.com/
       (Developer plan: 5,000 traces/month included).
    2. In LangSmith: Settings -> API Keys -> Create API Key.
    3. Set environment variables where the app runs - on Vercel:
       Project -> Settings -> Environment Variables:
           LANGSMITH_TRACING=true
           LANGSMITH_API_KEY=<the key from step 2>
           LANGSMITH_PROJECT=enterprise-agentic-ai-assistant   (optional)
       Locally, export the same variables in your shell instead.
    4. Redeploy (Vercel) or restart (local). Traces appear in the
       LangSmith project within seconds of each request: one run tree
       per request - graph nodes, tool calls, latency, role metadata.
    5. Verify in the app: log in as an admin; the Admin panel shows
       "Agent tracing: LangSmith enabled - project ..." (backed by
       ``GET /admin/tracing``).

Never commit the API key or paste it into chat/code - environment
variables only. The app and the full test suite run identically with
tracing disabled (the default); no key is required.

PII / data-handling note: the first graph node (``pii_guard``) masks
PII into ``safe_query`` before any specialist agent or tool runs, and
tool spans redact their inputs (see ``redact_tool_inputs``). However,
the initial graph state still contains the raw ``query`` field (the
guard needs it to detect PII), so a LangSmith trace of the root run
can include the unmasked question. For HR/Legal production use, apply
the same data-handling review as any external processor, and consider
``LANGSMITH_HIDE_INPUTS=true`` (and/or ``LANGSMITH_HIDE_OUTPUTS=true``)
so traces keep structure/latency/metadata but not message content.
The demo default leaves inputs visible so the trace tree is useful in
a walkthrough; the choice is documented in the README.
"""

import os
from urllib.parse import urlparse

from pii_filter_3 import mask_pii

DEFAULT_PROJECT = "enterprise-agentic-ai-assistant"
DEFAULT_ENDPOINT = "https://api.smith.langchain.com"
LANGSMITH_UI_URL = "https://smith.langchain.com/"

_TRUTHY = {"true", "1", "yes"}


def _flag(*names: str) -> bool:
    return any(os.getenv(n, "").strip().lower() in _TRUTHY for n in names)


def _api_key() -> str | None:
    return os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY")


def langsmith_enabled() -> bool:
    """True only when tracing is switched on AND a key is configured.

    A flag without a key (or a key without the flag) means no traces
    leave the process - the safe default for local dev and tests.
    """
    return _flag("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2") and bool(_api_key())


def tracing_project() -> str:
    return (
        os.getenv("LANGSMITH_PROJECT")
        or os.getenv("LANGCHAIN_PROJECT")
        or DEFAULT_PROJECT
    )


def tracing_status() -> dict:
    """Admin-safe tracing status. NEVER includes the API key value."""
    endpoint = (
        os.getenv("LANGSMITH_ENDPOINT")
        or os.getenv("LANGCHAIN_ENDPOINT")
        or DEFAULT_ENDPOINT
    )
    return {
        "provider": "langsmith",
        "enabled": langsmith_enabled(),
        "project": tracing_project(),
        # Host only: an endpoint URL could in principle embed
        # credentials, and admins only need to know where traces go.
        "endpoint_host": urlparse(endpoint).hostname or endpoint,
        "key_configured": bool(_api_key()),
        "hide_inputs": _flag("LANGSMITH_HIDE_INPUTS"),
        "url": LANGSMITH_UI_URL,
    }


def configure_tracing() -> dict:
    """Normalize tracing env vars; returns ``tracing_status()``.

    - Defaults the project name so traces land in a named project
      instead of LangSmith's catch-all "default".
    - Mirrors ``LANGSMITH_*`` to the legacy ``LANGCHAIN_*`` names (and
      vice versa) so older langchain-core versions, which only read
      the legacy names, still trace. Existing values are never
      overwritten, and the key is only copied between env vars in the
      same process - never logged or returned.
    """
    os.environ.setdefault("LANGSMITH_PROJECT", tracing_project())
    mirrors = [
        ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"),
        ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"),
        ("LANGSMITH_PROJECT", "LANGCHAIN_PROJECT"),
        ("LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT"),
    ]
    for current, legacy in mirrors:
        if os.getenv(current) and not os.getenv(legacy):
            os.environ[legacy] = os.environ[current]
        elif os.getenv(legacy) and not os.getenv(current):
            os.environ[current] = os.environ[legacy]
    return tracing_status()


def redact_tool_inputs(inputs: dict) -> dict:
    """Redact ``@traceable`` tool-span inputs before they are traced.

    Tool kwargs can include a full user record (access tickets) or
    free-text queries. Traces keep the shape - tool arguments, role -
    without the personal data: user dicts collapse to their role and
    strings are PII-masked.
    """
    redacted = {}
    for key, value in (inputs or {}).items():
        if key == "user" and isinstance(value, dict):
            redacted[key] = {"role": value.get("role", "employee")}
        elif isinstance(value, str):
            redacted[key], _ = mask_pii(value)
        elif isinstance(value, dict):
            redacted[key] = redact_tool_inputs(value)
        else:
            redacted[key] = value
    return redacted
