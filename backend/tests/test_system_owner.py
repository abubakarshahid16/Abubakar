"""The system owner is one level above the administrator (owner, 25 Dec 2026)."""

from __future__ import annotations

import pytest

from app import access, auth, db, system_owner
from tests.test_admin import auth_headers, call, client, make_user, temp_storage, world  # noqa: F401

OWNERS_ROUTES = [
    "/api/admin/db/tables",
    "/api/admin/db/tables/users",
    "/api/admin/db/tables/users/rows",
    "/api/admin/review-model",
]


def _rights(client, by: str, user: str, *, admin: bool, owner: bool = False):  # noqa: F811
    return call(
        client,
        "PUT",
        f"/api/admin/users/{user}/rights",
        {"is_admin": admin, "is_system_owner": owner},
        auth_headers(by),
    )


@pytest.fixture
def two(client, world):  # noqa: F811
    """`world["admin"]` named as the owner, and a second administrator."""
    manager = make_user("manager@example.com", ("Mechanical",))
    assert (
        _rights(
            client, world["admin"], world["admin"], admin=True, owner=True
        ).status_code
        == 200
    )
    assert _rights(client, world["admin"], manager, admin=True).status_code == 200
    return world["admin"], manager


def test_until_an_owner_is_named_every_administrator_is_one(client, world):  # noqa: F811
    assert system_owner.is_owner(world["admin"]) and not system_owner.is_owner(
        world["plain"]
    )
    assert auth.describe(world["admin"])["is_system_owner"] is True
    assert (
        client.get(OWNERS_ROUTES[0], headers=auth_headers(world["admin"])).status_code
        == 200
    )


@pytest.mark.parametrize("route", OWNERS_ROUTES)
def test_the_engine_and_the_database_are_the_owners_alone(client, two, route):  # noqa: F811
    owner, manager = two
    assert client.get(route, headers=auth_headers(owner)).status_code == 200
    assert client.get(route, headers=auth_headers(manager)).status_code == 404
    assert (
        client.get("/api/admin/users", headers=auth_headers(manager)).status_code == 200
    )  # the rest of the page stays
    assert access.scope_for_user(manager).is_admin
    assert auth.describe(manager)["is_system_owner"] is False


def test_an_administrator_cannot_climb(client, two, world):  # noqa: F811
    owner, manager = two
    assert _rights(client, manager, manager, admin=True, owner=True).status_code == 404
    assert _rights(client, manager, world["plain"], admin=True).status_code == 404
    new = {"email": "new@example.com", "disciplines": [], "is_admin": True}
    assert (
        call(client, "POST", "/api/admin/users", new, auth_headers(manager)).status_code
        == 403
    )
    for method, path in (
        ("POST", f"/api/admin/users/{owner}/password-reset"),
        ("DELETE", f"/api/admin/users/{owner}"),
        ("POST", f"/api/auth/revoke/{owner}"),
    ):
        assert (
            client.request(method, path, headers=auth_headers(manager)).status_code
            == 403
        ), path
    # an engineer's account is still the administrator's work
    assert (
        client.post(
            f"/api/admin/users/{world['plain']}/password-reset",
            headers=auth_headers(manager),
        ).status_code
        == 200
    )


def test_one_owner_always_remains(client, two):  # noqa: F811
    owner, manager = two
    assert _rights(client, owner, owner, admin=True).status_code == 409
    assert _rights(client, owner, owner, admin=False).status_code == 409
    assert system_owner.named() == {owner}
    assert _rights(client, owner, manager, admin=True, owner=True).status_code == 200
    assert _rights(client, manager, owner, admin=False).status_code == 200
    assert (
        system_owner.named() == {manager} and not access.scope_for_user(owner).is_admin
    )
    said = [
        r[0]
        for r in db.connect().execute(
            "SELECT detail FROM audit_events WHERE action = 'admin_user_rights' ORDER BY rowid"
        )
    ]
    assert said == ["system owner", "administrator", "system owner", "none"]


def test_only_the_owner_reads_the_engines_name_in_the_connection(
    client, two, world, monkeypatch
):  # noqa: F811
    from app import claude_connection

    state = {
        "enabled": True,
        "connected": False,
        "state": "off",
        "words": "Claude is off. Open the Claude app.",
        "since": None,
        "waiting": 1,
        "waiting_words": "1 step waits for the Claude app",
        "place_words": None,
    }
    monkeypatch.setattr(claude_connection, "state_of", lambda **_: state)
    path = "/api/reviews/claude-connection"
    from app.config import settings

    monkeypatch.setattr(settings, "auth_mode", "demo_required")
    owner, manager = two
    assert (
        client.get(path, headers=auth_headers(owner)).json()["words"] == state["words"]
    )
    for user in (manager, world["plain"]):
        said = client.get(path, headers=auth_headers(user)).json()
        assert (said["words"], said["waiting_words"]) == (
            "The AI is not available now. The system owner can start it again.",
            "1 step waits for the AI",
        )
        assert (
            client.post(f"{path}/disconnect", headers=auth_headers(user)).status_code
            == 403
        )
