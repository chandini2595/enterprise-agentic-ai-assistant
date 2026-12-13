"""
test_guardrails_14.py
---------------------
Tests for the two Responsible AI guardrails: PII masking and RBAC.

Interview talking point:
"Guardrails are the first thing I test because they're security-critical.
Each test asserts one specific policy decision - 'employees cannot see
Legal', 'emails must be masked' - so a regression in any rule shows up
with a clear failure name."
"""

import pytest
from pii_filter_3 import mask_pii, contains_pii
from rbac_4 import check_access, enforce_access, AccessDenied


# ---------------------------------------------------------------------------
# PII filter
# ---------------------------------------------------------------------------
class TestPIIFilter:

    def test_masks_email(self):
        masked, found = mask_pii("Email me at jane@acme.com please")
        assert "jane@acme.com" not in masked
        assert "[EMAIL]" in masked
        assert "EMAIL" in found

    def test_masks_phone(self):
        masked, found = mask_pii("Call me at 415-555-1234")
        assert "415-555-1234" not in masked
        assert "PHONE" in found

    def test_masks_ssn(self):
        masked, found = mask_pii("My SSN is 123-45-6789")
        assert "[SSN]" in masked
        assert "SSN" in found

    def test_masks_credit_card(self):
        _, found = mask_pii("Card 4111-1111-1111-1111 expired")
        assert "CREDIT_CARD" in found

    def test_masks_multiple_pii_in_one_message(self):
        masked, found = mask_pii("Contact jane@acme.com or 415-555-1234")
        assert "EMAIL" in found and "PHONE" in found
        assert "[EMAIL]" in masked and "[PHONE]" in masked

    def test_clean_text_is_unchanged(self):
        text = "What is the leave policy?"
        masked, found = mask_pii(text)
        assert masked == text
        assert found == []

    def test_contains_pii_true(self):
        assert contains_pii("ping me at jane@acme.com")

    def test_contains_pii_false(self):
        assert not contains_pii("how do I apply for leave")


# ---------------------------------------------------------------------------
# RBAC
# ---------------------------------------------------------------------------
class TestRBAC:

    def test_employee_can_access_hr(self):
        assert check_access("employee", "HR")

    def test_employee_can_access_it(self):
        assert check_access("employee", "IT")

    def test_employee_cannot_access_legal(self):
        assert not check_access("employee", "LEGAL")

    def test_manager_can_access_legal(self):
        assert check_access("manager", "LEGAL")

    def test_hr_admin_cannot_access_it(self):
        assert not check_access("hr_admin", "IT")

    def test_department_check_is_case_insensitive(self):
        assert check_access("employee", "hr")

    def test_unknown_role_is_denied(self):
        assert not check_access("intern", "HR")

    def test_enforce_access_raises_for_denied_user(self):
        with pytest.raises(AccessDenied):
            enforce_access("employee", "LEGAL")

    def test_enforce_access_allows_permitted_user(self):
        # Should not raise
        enforce_access("manager", "LEGAL")
