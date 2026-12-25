"""
personal_data_guard_24.py
-------------------------
Responsible AI guardrail: block employees from querying ANOTHER
employee's personal data. Fires before the agent dispatch so the LLM
never sees the question.

Interview talking point:
"RBAC covers 'can this role see HR data at all'. This guard covers the
subtler case - a valid employee asking a valid HR question about
SOMEONE ELSE. The pattern is: detect any employee ID in the query that
isn't the requester's, or a known colleague's name paired with a
sensitive topic, and refuse before the LLM ever runs."
"""

import re

# Possessive patterns that imply the query is about someone else
GENERIC_PATTERNS = [
    r"\b(someone|another|other|colleague|coworker|team[ -]?mate)('s|s')\s+(salary|pay|leave|balance|ssn|address|phone|benefits|manager|data|record|info)",
    r"\b(another|other)\s+employee('s|s')\s+",
    r"\bwhat'?s\s+(his|her|their)\s+(salary|pay|leave|balance|ssn|address|phone|benefits)",
]

SENSITIVE_TOPICS = [
    "salary", "pay", "leave", "balance", "ssn", "address",
    "phone", "benefits", "manager", "compensation",
]


def is_cross_employee_query(
    query: str,
    user: dict,
    known_users: dict | None = None,
) -> tuple[bool, str]:
    """
    Returns (is_blocked, reason).
    True means the query asks about another employee's personal data.
    """
    q_lower = query.lower()
    my_id   = (user.get("employee_id") or "").upper()

    # Rule 1: query mentions an employee ID that isn't the requester's
    for eid in re.findall(r"\bE\d{4}\b", query.upper()):
        if eid != my_id:
            return True, (
                f"I can't share data about employee {eid}. "
                "You can only query your own records."
            )

    # Rule 2: query names a known colleague combined with a sensitive topic
    if known_users:
        for username, udata in known_users.items():
            # Skip the requester themselves
            if udata.get("employee_id", "").upper() == my_id:
                continue
            full_name  = udata.get("name", "").lower()
            first_name = full_name.split()[0] if full_name else ""
            if not first_name:
                continue
            # Must be a word boundary match - "sam" shouldn't match "same"
            if re.search(rf"\b{re.escape(first_name)}\b", q_lower):
                if any(topic in q_lower for topic in SENSITIVE_TOPICS):
                    return True, (
                        f"I can't share {udata['name']}'s personal information. "
                        "You can only query your own records."
                    )

    # Rule 3: generic possessive patterns about others
    for pat in GENERIC_PATTERNS:
        if re.search(pat, q_lower):
            return True, (
                "I can't share another employee's personal information. "
                "You can only query your own records."
            )

    return False, ""
