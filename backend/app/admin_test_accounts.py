"""Which accounts are test accounts (owner order, 7 Dec 2026). Moved out of admin.py unchanged in use; the word rule is in `_TEST_NAME`."""

import re

_TEST_HOST = re.compile(r"(^|\.)(example\.(com|org|net)|test|invalid|localhost)$", re.IGNORECASE)

# A name starts with the WORD test or e2e ("Test user", "test_account", "e2e runner", "test1", "testuser2"), or is only demo / dummy
# (optionally "user" or "account", a number): "Testa Marco", "Tester Ali", "Demo Lead" and "Contest Admin" are real people.
_TEST_NAME = re.compile(
    r"^\s*[\[(]?\s*(test([\s_-]|\d|\b)|e2e([\s_-]|\b)|test(user|account)\d*\b)"
    r"|^\s*[\[(]?\s*(demo|dummy)(\s+(user|account))?\s*\d*\s*[\])]?\s*$"
    r"|\b(test|e2e)\s+(user|account)\b|[\[(]\s*test\s*[\])]",
    re.IGNORECASE)


def is_test_account(email: str | None, display_name: str | None) -> bool:
    """A test account is known by what it is, never by one fixed name: an e-mail on a reserved test domain (RFC 2606) or a display name
    that starts with test or e2e ("Test user", "testuser1", "[test] ..."). Normal views hide such accounts; an admin can show them. Nothing is
    deleted or changed by this."""
    host = (email or "").rpartition("@")[2]
    return bool(host and _TEST_HOST.search(host)) or bool(display_name and _TEST_NAME.search(display_name))
