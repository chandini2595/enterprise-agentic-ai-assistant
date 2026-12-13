"""
pii_filter_3.py
---------------
Responsible AI guardrail: detect and mask PII before it leaves the system
or gets sent to an external LLM.

Interview talking point:
"Before any employee request hits the LLM, I run it through a PII filter
that masks emails, phone numbers, SSNs, and credit cards. This is a
Responsible AI guardrail - the LLM should never see raw personal data."
"""

import re

# Regex patterns for common PII
PII_PATTERNS = {
    "EMAIL":       r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
    "PHONE":       r"\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b",
    "SSN":         r"\b\d{3}-\d{2}-\d{4}\b",
    "CREDIT_CARD": r"\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b",
}


def mask_pii(text: str) -> tuple[str, list[str]]:
    """
    Replace any PII in `text` with a placeholder like [EMAIL].
    Returns (masked_text, list_of_pii_types_found).
    """
    found = []
    masked = text

    for label, pattern in PII_PATTERNS.items():
        if re.search(pattern, masked):
            found.append(label)
            masked = re.sub(pattern, f"[{label}]", masked)

    return masked, found


def contains_pii(text: str) -> bool:
    """Quick yes/no check."""
    _, found = mask_pii(text)
    return len(found) > 0
