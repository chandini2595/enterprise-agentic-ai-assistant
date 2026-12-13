"""
llm_client_5.py
---------------
Thin wrapper around an LLM. Defaults to a deterministic MOCK so the
project runs with zero setup. Swap LLM_MODE to "openai" (and set an
API key) to use a real model.

Interview talking point:
"I kept LLM access behind one small interface. That way the agents don't
care whether they're hitting GPT-4, Claude, or a mock. It also makes
unit testing and offline demos trivial."
"""

from config_1 import LLM_MODE, LLM_MODEL


def _mock_llm(prompt: str) -> str:
    """
    A fake LLM. It returns the grounded context the agent already gathered,
    without adding extra boilerplate. A real LLM would rephrase this; the
    mock keeps answers short and clean so the demo UI reads well.
    """
    if "CONTEXT:" in prompt and "QUESTION:" in prompt:
        context = prompt.split("CONTEXT:")[1].split("QUESTION:")[0].strip()
        return context
    return prompt[:200]


def _openai_llm(prompt: str) -> str:
    """Real OpenAI call. Only used if LLM_MODE == 'openai'."""
    try:
        from openai import OpenAI
        client = OpenAI()
        response = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
        )
        return response.choices[0].message.content
    except Exception as e:
        return f"[LLM error, falling back to mock] {_mock_llm(prompt)} ({e})"


def ask_llm(prompt: str) -> str:
    """Single entry point used by every agent."""
    if LLM_MODE == "openai":
        return _openai_llm(prompt)
    return _mock_llm(prompt)
