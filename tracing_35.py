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
import threading
from datetime import datetime, timezone
from urllib.parse import urlparse

from pii_filter_3 import mask_pii

DEFAULT_PROJECT = "enterprise-agentic-ai-assistant"
DEFAULT_ENDPOINT = "https://api.smith.langchain.com"
LANGSMITH_UI_URL = "https://smith.langchain.com/"

_TRUTHY = {"true", "1", "yes"}

# In-memory diagnostic for the most recent flush attempt, surfaced to
# admins via GET /admin/tracing so trace delivery can be verified live
# (per serverless instance, like the analytics store). Never holds the
# API key: errors are scrubbed before recording.
_LAST_FLUSH: dict = {"status": None, "at": None, "error": None}
# Set when configure_tracing() had to drop LANGSMITH_AGENT_* vars that
# conflicted with the project destination (see configure_tracing).
_AGENT_VARS_IGNORED = False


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
        # Flush diagnostic (see flush_traces): lets an admin confirm
        # traces are actually leaving the process, not just enabled.
        "last_flush_status": _LAST_FLUSH["status"],
        "last_flush_at": _LAST_FLUSH["at"],
        "last_flush_error": _LAST_FLUSH["error"],
        "agent_vars_ignored": _AGENT_VARS_IGNORED,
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
    - Drops ``LANGSMITH_AGENT_ID`` / ``LANGSMITH_AGENT_ENVIRONMENT``
      from the process env. In langsmith 0.18.x those name an *agent
      address* destination that conflicts with a project destination:
      with both set (and this module always defaults a project), the
      SDK raises EnvAddressError at every tracing entry point, logs
      it, and leaves the call untraced - "enabled" in the admin panel
      but no traces ever arrive. This app traces to a named project,
      so the project wins; remove the agent vars from the deployment
      env to silence this. ``agent_vars_ignored`` in the status says
      whether this happened.
    """
    global _AGENT_VARS_IGNORED
    if os.getenv("LANGSMITH_AGENT_ID") or os.getenv(
        "LANGSMITH_AGENT_ENVIRONMENT"
    ):
        _AGENT_VARS_IGNORED = True
        os.environ.pop("LANGSMITH_AGENT_ID", None)
        os.environ.pop("LANGSMITH_AGENT_ENVIRONMENT", None)
        print(
            "[tracing] LANGSMITH_AGENT_ID/LANGSMITH_AGENT_ENVIRONMENT "
            "ignored: they conflict with the LANGSMITH_PROJECT "
            "destination in this SDK version and would disable tracing."
        )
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
    # langsmith.utils.get_env_var() and get_tracer_project() are
    # lru_cached; if anything read the env before this normalization
    # ran (e.g. the dropped agent vars, or the project before
    # mirroring), the stale values would stick for the life of the
    # process. Clear both best-effort.
    try:
        from langsmith.utils import get_env_var, get_tracer_project

        get_env_var.cache_clear()
        get_tracer_project.cache_clear()
    except Exception:
        pass
    return tracing_status()


def _get_flush_client():
    """The shared LangSmith client whose queue flush_traces drains.

    langchain-core's tracer and @traceable tool spans both post
    through langsmith's cached client, so flushing it covers graph
    node runs and tool spans alike. Separate function so tests can
    substitute a fake without network access.
    """
    try:
        from langchain_core.tracers.langchain import get_client

        return get_client()
    except Exception:
        from langsmith.run_trees import get_cached_client

        return get_cached_client()


def _record_flush(status: str, error: str | None = None) -> dict:
    if error:
        key = _api_key()
        if key:
            error = error.replace(key, "[redacted]")
        error = error[:300]
    _LAST_FLUSH.update(
        status=status,
        at=datetime.now(timezone.utc).isoformat(),
        error=error,
    )
    return dict(_LAST_FLUSH)


def flush_traces(timeout: float = 5.0) -> dict:
    """Synchronously flush buffered traces; never raises.

    The SDK uploads runs from a background thread/queue. On Vercel
    the function can be frozen as soon as the HTTP response returns,
    so queued traces may never leave the process - the project sits
    at "Waiting for traces..." even though requests succeed. Calling
    this after each graph invoke (run_graph) drains the queue while
    the function is still alive.

    Bounded by ``timeout`` overall: client.flush(timeout=...) bounds
    the queue wait, but its compressed-trace drain is synchronous and
    unbounded, so the flush runs on a daemon thread we only join for
    ``timeout`` seconds. A slow LangSmith endpoint can delay a
    response by at most that long and can never fail the request.
    No-op (and no client creation) when tracing is disabled.
    """
    if not langsmith_enabled():
        return _record_flush("disabled")
    errors: list[str] = []

    def _flush() -> None:
        try:
            _get_flush_client().flush(timeout=timeout)
        except Exception as exc:  # tracing must never break requests
            errors.append(f"{type(exc).__name__}: {exc}")

    worker = threading.Thread(target=_flush, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        print(f"[tracing] LangSmith flush timed out after {timeout}s")
        return _record_flush("timeout", f"flush exceeded {timeout}s")
    if errors:
        print(f"[tracing] LangSmith flush failed: {errors[0]}")
        return _record_flush("error", errors[0])
    return _record_flush("ok")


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
