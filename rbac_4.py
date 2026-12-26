"""
rbac_4.py
---------
Role-Based Access Control.

Interview talking point:
"Not every employee should see Legal policies, and HR docs shouldn't be
exposed to IT admins. I enforced RBAC at the agent-routing layer so the
router agent refuses to dispatch to a department the user can't access."
"""

from config_1 import ADMIN_ROLES, ROLE_ACCESS, ROLES


def is_admin(role: str | None) -> bool:
    """True for admin roles (hr/legal/it_admin); managers are not admins."""
    return role in ADMIN_ROLES


class AccessDenied(Exception):
    """Raised when a user tries to access a department they aren't allowed to."""
    pass


def check_access(role: str, department: str) -> bool:
    """Return True if `role` is allowed to query `department`."""
    if role not in ROLES:
        return False
    return department.upper() in ROLE_ACCESS.get(role, [])


def enforce_access(role: str, department: str) -> None:
    """Raise AccessDenied if the role isn't allowed."""
    if not check_access(role, department):
        raise AccessDenied(
            f"Role '{role}' is not allowed to access {department} data."
        )
