"""The system owner is one level above the administrator (owner, 25 Dec 2026)."""

from __future__ import annotations

import threading

import pytest
from fastapi import HTTPException

from app import access, auth, db, system_owner
from tests.test_admin import auth_headers, call, client, make_user, temp_storage, world  # noqa: F401

OWNERS_ROUTES = [
    "/api/admin/db/tables",
    "/api/admin/db/tables/users",
    "/api/admin/db/tables/users/rows",
    "/api/admin/review-model",
    "/api/admin/database-shape",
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
            "The AI is not available now.",
            "1 step waits for the AI",
        )
        assert (
            client.post(f"{path}/disconnect", headers=auth_headers(user)).status_code
            == 403
        )


def _holds_code(user: str) -> bool:
    return (
        db.connect()
        .execute(
            "SELECT 1 FROM user_setup_tokens WHERE user_id = ? AND redeemed_at IS NULL",
            (user,),
        )
        .fetchone()
        is not None
    )


@pytest.mark.parametrize("owner_too", [False, True])
@pytest.mark.parametrize("made", ["create", "reset"])
def test_a_code_from_before_the_raise_opens_no_raised_account(
    client, two, world, made, owner_too
):  # noqa: F811
    owner, manager = two
    if made == "create":
        body = {"email": "new@example.com", "disciplines": [], "is_admin": False}
        said = call(client, "POST", "/api/admin/users", body, auth_headers(manager))
        user = said.json()["user_id"]
    else:
        user = world["plain"]
        assert (
            client.post(
                f"/api/admin/users/{user}/password-reset", headers=auth_headers(manager)
            ).status_code
            == 200
        )
    assert _holds_code(user)
    assert _rights(client, owner, user, admin=True, owner=owner_too).status_code == 200
    assert not _holds_code(user)
    # the owner's new code is not taken away by saving the same rights again
    assert (
        client.post(
            f"/api/admin/users/{user}/password-reset", headers=auth_headers(owner)
        ).status_code
        == 200
    )
    assert _rights(client, owner, user, admin=True, owner=owner_too).status_code == 200
    assert _holds_code(user)


def test_the_first_naming_ends_an_old_code_of_the_named_owner(client, world):  # noqa: F811
    other = make_user("other@example.com", ("Mechanical",))
    assert _rights(client, world["admin"], other, admin=True).status_code == 200
    assert (
        client.post(
            f"/api/admin/users/{other}/password-reset",
            headers=auth_headers(world["admin"]),
        ).status_code
        == 200
    )
    assert (
        _rights(client, world["admin"], other, admin=True, owner=True).status_code
        == 200
    )
    assert not _holds_code(other)


def test_two_owners_who_close_each_other_at_once_leave_one(client, world):  # noqa: F811
    from app import admin

    a, b = make_user("a@example.com", ()), make_user("b@example.com", ())
    for user in (a, b):
        assert _rights(
            client, world["admin"], user, admin=True, owner=True
        ).status_code in (200, 404)
    system_owner.set_rights(
        b, system_owner.RightsIn(is_admin=True, is_system_owner=True), None
    )
    for _ in range(12):
        start = threading.Barrier(2)

        def close(target, by):
            start.wait()
            try:
                admin.deactivate_user(target, {"id": by, "email": "x@example.com"})
            except Exception:  # noqa: BLE001, S110 - one of the two is refused
                pass

        both = [threading.Thread(target=close, args=pair) for pair in ((a, b), (b, a))]
        [t.start() for t in both]
        [t.join() for t in both]
        assert len(system_owner.named()) == 1
        with db.connect() as conn:
            conn.execute("UPDATE users SET is_active = 1 WHERE id IN (?, ?)", (a, b))


def test_the_last_owner_cannot_be_closed_and_a_closed_owner_does_not_count(
    client, two, world
):  # noqa: F811
    from app import admin

    owner, manager = two
    with pytest.raises(HTTPException) as said:
        admin.deactivate_user(owner, None)
    assert said.value.status_code == 409 and system_owner.named() == {owner}
    assert _rights(client, owner, manager, admin=True, owner=True).status_code == 200
    admin.deactivate_user(owner, None)
    assert system_owner.named() == {manager}
    assert (
        _rights(client, manager, owner, admin=True).status_code == 409
    )  # a closed account is given no rights


def test_an_administrators_account_is_the_owners_work_and_ones_own_stays_ones_own(
    client, two
):  # noqa: F811
    owner, manager = two
    second = make_user("second@example.com", ("Mechanical",))
    assert _rights(client, owner, second, admin=True).status_code == 200
    reset = "/api/admin/users/{}/password-reset"
    assert (
        client.post(reset.format(second), headers=auth_headers(manager)).status_code
        == 403
    )
    assert (
        client.post(reset.format(manager), headers=auth_headers(manager)).status_code
        == 200
    )


def test_an_owner_is_an_administrator_too(client, two, world):  # noqa: F811
    owner, _manager = two
    said = _rights(client, owner, world["plain"], admin=False, owner=True)
    assert said.status_code == 200 and access.scope_for_user(world["plain"]).is_admin


def test_an_administrator_cannot_change_the_engine_setting(client, two):  # noqa: F811
    _owner, manager = two
    assert (
        call(
            client, "PUT", "/api/admin/review-model", {}, auth_headers(manager)
        ).status_code
        == 404
    )


def test_only_the_owner_undoes_a_disconnect(client, two, world, monkeypatch, tmp_path):  # noqa: F811
    from app import claude_connection
    from app.config import settings

    owner, manager = two
    monkeypatch.setattr(settings, "auth_mode", "demo_required")
    monkeypatch.setattr(claude_connection, "root", lambda data_dir=None: tmp_path)  # noqa: ARG005
    path = "/api/reviews/claude-connection"
    assert (
        client.post(f"{path}/disconnect", headers=auth_headers(owner)).status_code
        == 200
    )
    for user in (manager, world["plain"]):
        said = client.post(f"{path}/connect", headers=auth_headers(user)).json()
        assert (tmp_path / "disconnect").exists()
        assert said["may_connect"] is False and "system owner" in said["words"]
    assert (
        client.post(f"{path}/disconnect", headers=auth_headers(owner)).json()["manages"]
        is True
    )
    client.post(f"{path}/connect", headers=auth_headers(owner))
    assert (
        client.get(path, headers=auth_headers(world["plain"])).json()["may_connect"]
        is True
    )
    assert not (tmp_path / "disconnect").exists()


def test_a_library_that_never_gave_a_code_can_name_its_owner(client, world):  # noqa: F811
    with db.connect() as conn:
        conn.execute("DROP TABLE IF EXISTS user_setup_tokens")
    assert (
        _rights(
            client, world["admin"], world["admin"], admin=True, owner=True
        ).status_code
        == 200
    )


def test_a_team_of_that_name_is_said_and_nobody_joins_it(client, world):  # noqa: F811
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO roles (id, name, description, kind, created_at) VALUES ('role_x', 'system_owner', '', 'discipline', '2026-12-25')"
        )
    assert (
        _rights(
            client, world["admin"], world["plain"], admin=True, owner=True
        ).status_code
        == 409
    )
    assert not access.scope_for_user(world["plain"]).is_admin


def test_a_code_asked_for_while_the_person_is_raised_is_not_given(
    client, two, world, monkeypatch
):  # noqa: F811
    from app import admin

    owner, manager = two

    def raised_meanwhile(_n):
        assert (
            _rights(client, owner, world["plain"], admin=True, owner=True).status_code
            == 200
        )
        return "a-code"

    monkeypatch.setattr(admin.secrets, "token_urlsafe", raised_meanwhile)
    with pytest.raises(HTTPException) as said:
        admin.issue_password_reset(
            world["plain"], {"id": manager, "email": "manager@example.com"}
        )
    assert said.value.status_code == 403 and not _holds_code(world["plain"])
