"""Test accounts are known by what they are (owner order, 7 Dec 2026): a reserved test e-mail domain or a display name marked as a
test. Never by one fixed name. Invented values only."""

from __future__ import annotations

import pytest

from app.admin import is_test_account


@pytest.mark.parametrize(
    "email,name",
    [
        ("a@example.com", "Dana"),
        ("a@corp.test", "Dana"),
        ("a@host.invalid", None),
        ("a@localhost", None),
        ("dana@realco.com", "Test user"),
        ("dana@realco.com", "[test] Dana"),
        ("dana@realco.com", "e2e runner"),
        ("dana@realco.com", "testuser1"),
        ("dana@realco.com", "test_account"),
        ("dana@realco.com", "Test-admin"),
        ("dana@realco.com", "test1"),
        ("dana@realco.com", "Demo"),
        ("dana@realco.com", "dummy user 2"),
    ],
)
def test_a_test_account_is_recognised(email, name):
    assert is_test_account(email, name) is True


@pytest.mark.parametrize(
    "email,name",
    [
        ("dana@realco.com", "Dana Engineer"),
        ("dana@realco.com", "Latest Contest"),
        ("dana@realco.com", None),
        ("dana@realco.com", "Testa Marco"),
        ("dana@realco.com", "Tester Ali"),
        ("dana@realco.com", "Demo Lead"),
        ("dana@realco.com", "Contest Admin"),
        ("dana@realco.com", "Dummyan Khan"),
        ("dana@example.company.com", "Dana"),
    ],
)
def test_a_real_account_is_not(email, name):
    assert is_test_account(email, name) is False
