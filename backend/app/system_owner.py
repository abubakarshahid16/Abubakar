"""The system owner: one level above the administrator (owner, 25 Dec 2026).

WHAT IS THE OWNER'S ALONE. Which AI engine works and its connection, the raw database, and who is an administrator. An administrator runs
the library, the people and who opens which paper, and is not told the engine.

A CAPABILITY, like `admin`: a role `system_owner` of kind `capability`. It opens no paper by itself (an owner is an administrator too).

UNTIL SOMEBODY IS NAMED, every administrator is the owner, so an update takes nothing from anybody. From the first name on only the named
hold it, and one active owner must always remain.

NOBODY CLIMBS. Only an owner makes or unmakes an administrator or an owner, and only an owner may reset the password of, sign out or close
the account of one: whoever sets a person's password can be that person.
"""

from __future__ import annotations

import sqlite3

from fastapi import Depends
from pydantic import BaseModel

from . import admin
from .db import connect

ROLE, ROLE_ID = "system_owner", "role_system_owner"
OWNER_ONLY = "system_owner_only"
LAST_OWNER = "last_system_owner"
LAST_ADMIN = "last_administrator"


class RightsIn(BaseModel):
    model_config = {"extra": "forbid"}
    is_admin: bool
    is_system_owner: bool = False


def named(conn: sqlite3.Connection | None = None) -> frozenset[str]:
    """The active people who hold the capability by name."""
    rows = (conn or connect()).execute(
        "SELECT u.id FROM users u JOIN user_roles ur ON ur.user_id = u.id JOIN roles r ON r.id = ur.role_id "
        "WHERE r.name = ? AND r.kind = 'capability' AND u.is_active = 1",
        (ROLE,),
    )
    return frozenset(r[0] for r in rows)


def is_owner(user_id: str | None) -> bool:
    if not user_id or not admin.is_admin(user_id):
        return False
    owners = named()
    return user_id in owners or not owners


def current_owner(actor: dict | None = Depends(admin.current_admin)) -> dict | None:
    """The owner making this request, or the same silent 404 as every administrator's route gives to others."""
    if actor is not None and not is_owner(actor["id"]):
        raise admin._not_found()
    return actor


def check_may_manage(user_id: str, actor: dict | None) -> None:
    """An administrator who is not the owner may not touch the account of an administrator or an owner (their own aside)."""
    if actor is None or actor["id"] == user_id or is_owner(actor["id"]):
        return
    if admin.is_admin(user_id) or user_id in named():
        raise admin._fail(
            403,
            OWNER_ONLY,
            "only the system owner may change an administrator's account",
        )


def check_may_make_admin(actor: dict | None) -> None:
    if actor is not None and not is_owner(actor["id"]):
        raise admin._fail(
            403, OWNER_ONLY, "only the system owner may make an administrator"
        )


def check_not_last(user_id: str) -> None:
    if named() == {user_id}:
        raise admin._fail(
            409,
            LAST_OWNER,
            "this is the only system owner; name another system owner first",
        )


def set_rights(user_id: str, body: RightsIn, actor: dict | None) -> dict:
    """Whether a person is an administrator and a system owner. An owner is always an administrator."""
    admin.ensure_schema()
    conn = connect()
    wanted_admin = body.is_admin or body.is_system_owner
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT is_active FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row is None:
            raise admin._not_found()
        if wanted_admin and not row["is_active"]:
            raise admin._fail(
                409,
                "account_closed",
                "this account is closed; it cannot be given rights",
            )
        if not body.is_system_owner:
            check_not_last(user_id)
        if not wanted_admin and admin._is_last_active_admin(user_id):
            raise admin._fail(409, LAST_ADMIN, "this is the only active administrator")
        admin_role = conn.execute(
            "SELECT id FROM roles WHERE name = ? AND kind = 'capability'",
            (admin.ADMIN_ROLE,),
        ).fetchone()
        if admin_role is None:
            raise admin._fail(
                409, "admin_role_missing", "the administrator role does not exist"
            )
        conn.execute(
            "INSERT OR IGNORE INTO roles (id, name, description, kind, created_at) VALUES (?, ?, 'The system owner', 'capability', ?)",
            (ROLE_ID, ROLE, admin._now()),
        )
        gains = (wanted_admin and not admin.is_admin(user_id)) or (
            body.is_system_owner and user_id not in named(conn)
        )
        if gains:
            # whoever holds an unused code for this account (an administrator who made it) could set its password and be that person
            conn.execute(
                "DELETE FROM user_setup_tokens WHERE user_id = ? AND redeemed_at IS NULL",
                (user_id,),
            )
        owner_role = conn.execute(
            "SELECT id FROM roles WHERE name = ? AND kind = 'capability'", (ROLE,)
        ).fetchone()
        if owner_role is None:
            raise admin._fail(
                409, "owner_role_taken", f"a team is already named {ROLE}"
            )
        for role, wanted in (
            (admin_role["id"], wanted_admin),
            (owner_role["id"], body.is_system_owner),
        ):
            if wanted:
                conn.execute(
                    "INSERT OR IGNORE INTO user_roles (user_id, role_id, granted_at, granted_by) VALUES (?, ?, ?, ?)",
                    (user_id, role, admin._now(), (actor or {}).get("id")),
                )
            else:
                conn.execute(
                    "DELETE FROM user_roles WHERE user_id = ? AND role_id = ?",
                    (user_id, role),
                )
        said = (
            "system owner"
            if body.is_system_owner
            else "administrator"
            if wanted_admin
            else "none"
        )
        admin._audit(
            "admin_user_rights", actor, "user", user_id, detail=said, conn=conn
        )
    return {
        "user_id": user_id,
        "is_admin": wanted_admin,
        "is_system_owner": body.is_system_owner,
    }
