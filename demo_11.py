"""
demo_11.py
----------
End-to-end demo script. Runs the assistant against a few sample
requests without starting the web server. Great for a live interview
walk-through.

Run it:
    python demo_11.py
"""

from router_agent_8 import route
from analytics_9 import summary


def show(title: str, result: dict) -> None:
    print(f"\n--- {title} ---")
    print(f"User:        {result['user']}")
    print(f"Query:       {result['query']}")
    print(f"Department:  {result['department']}")
    print(f"PII masked:  {result['pii_detected']}")
    print(f"Status:      {result['status']}")
    print(f"Answer:      {result['answer']}")


def main():
    # 1. Regular employee asks an HR question (uses Workday connector)
    show(
        "HR query from employee",
        route(
            "How many leave days do I have left?",
            {"name": "Priya", "role": "employee", "employee_id": "E1001"},
        ),
    )

    # 2. Employee asks an IT question with PII in it (email should be masked)
    show(
        "IT query with PII",
        route(
            "I can't log in with my email priya@company.com, need a password reset",
            {"name": "Priya", "role": "employee", "employee_id": "E1001"},
        ),
    )

    # 3. Employee tries to access Legal - RBAC should block
    show(
        "Legal query from employee (should be denied)",
        route(
            "What is our NDA policy?",
            {"name": "Priya", "role": "employee"},
        ),
    )

    # 4. Manager asks the same Legal question - should succeed
    show(
        "Legal query from manager (allowed)",
        route(
            "What is our NDA policy?",
            {"name": "Rahul", "role": "manager"},
        ),
    )

    # 5. Adoption analytics
    print("\n--- Adoption analytics ---")
    for k, v in summary().items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
