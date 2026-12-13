"""
knowledge_base_2.py
-------------------
Simulated knowledge bases for HR, Legal, and IT.

In a real deployment, each of these would be a call to a system like
Confluence, SharePoint, ServiceNow, or Workday. Here we use simple
in-memory dicts so the project is easy to run and demo.

Interview talking point:
"Each department has its own knowledge source. The specialist agent for
that department is the only one that talks to it; this keeps the design
modular and matches how enterprises actually silo data."
"""

HR_KB = {
    "leave policy": "Employees get 20 paid leaves and 10 sick leaves per year.",
    "payroll":      "Payroll runs on the last working day of each month.",
    "benefits":     "Health, dental, and 401k are available after 30 days.",
    "onboarding":   "New hires should complete Workday profile within 48 hours.",
}

LEGAL_KB = {
    "nda":           "All vendor contracts require a signed NDA before sharing data.",
    "data privacy":  "We follow GDPR and CCPA. PII must never leave approved systems.",
    "ip policy":     "All code written during employment belongs to the company.",
    "compliance":    "Annual compliance training is mandatory for all employees.",
}

IT_KB = {
    "vpn":           "Use GlobalProtect VPN. Download from the IT portal.",
    "password reset":"Reset passwords at https://sso.company.com/reset.",
    "laptop issue":  "Raise a ticket in ServiceNow under 'Hardware > Laptop'.",
    "software request":"Request software via the IT self-service portal.",
}

KNOWLEDGE_BASES = {
    "HR": HR_KB,
    "LEGAL": LEGAL_KB,
    "IT": IT_KB,
}


def search_kb(department: str, query: str) -> str | None:
    """
    Very simple keyword search over a department's knowledge base.
    Returns the best-matching snippet, or None if nothing matched.
    Returning None lets each agent decide how to handle a miss cleanly.
    """
    kb = KNOWLEDGE_BASES.get(department.upper(), {})
    query_lower = query.lower()

    for topic, answer in kb.items():
        if topic in query_lower:
            return answer

    return None
