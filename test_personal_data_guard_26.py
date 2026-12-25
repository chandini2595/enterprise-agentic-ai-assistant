"""
test_personal_data_guard_26.py
------------------------------
Tests for the safety guardrail that prevents one employee from querying
another employee's personal data.
"""

from personal_data_guard_24 import is_cross_employee_query
from auth_21 import USERS


PRIYA = {"name": "Priya Sharma", "role": "employee", "employee_id": "E1001"}
RAHUL = {"name": "Rahul Verma",  "role": "manager",  "employee_id": "E1002"}


class TestCrossEmployeeGuard:

    def test_asking_about_own_data_is_allowed(self):
        blocked, _ = is_cross_employee_query(
            "how many leave days do I have", PRIYA, USERS
        )
        assert blocked is False

    def test_asking_about_another_employees_id_is_blocked(self):
        blocked, reason = is_cross_employee_query(
            "what is E1002's leave balance", PRIYA, USERS
        )
        assert blocked is True
        assert "E1002" in reason

    def test_own_employee_id_in_query_is_allowed(self):
        blocked, _ = is_cross_employee_query(
            "show me E1001 details", PRIYA, USERS
        )
        assert blocked is False

    def test_colleague_name_plus_sensitive_topic_is_blocked(self):
        blocked, reason = is_cross_employee_query(
            "what is Rahul's salary", PRIYA, USERS
        )
        assert blocked is True
        assert "Rahul" in reason

    def test_colleague_name_without_sensitive_topic_is_allowed(self):
        # Mentioning a colleague in a non-personal context should pass
        blocked, _ = is_cross_employee_query(
            "did Rahul approve the policy", PRIYA, USERS
        )
        assert blocked is False

    def test_generic_possessive_about_someone_else_is_blocked(self):
        blocked, _ = is_cross_employee_query(
            "what is another employee's salary", PRIYA, USERS
        )
        assert blocked is True

    def test_his_her_sensitive_pattern_is_blocked(self):
        blocked, _ = is_cross_employee_query(
            "what's her leave balance", PRIYA, USERS
        )
        assert blocked is True

    def test_no_user_directory_still_works(self):
        # Rule 1 and rule 3 should fire even without the user directory
        blocked, _ = is_cross_employee_query(
            "what is E1002's leave balance", PRIYA, None
        )
        assert blocked is True
