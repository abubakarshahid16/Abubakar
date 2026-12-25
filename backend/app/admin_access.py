"""The administrator decides who opens which paper: a team or one person, one paper or many at once.

ONE STORE. A person's own access is a role of kind `person`, held by that person alone, with ordinary `document_role_access` rows. So every
reader (`access.scope_for_user`) and both triggers that keep a part no wider than its file hold for it unchanged; there is no second
place that says who may read a paper. `person` is neither a team nor a capability: no list of teams shows it.

OPENING IS NOT CONFIRMING. A standard waits for an administrator's confirmation until a row on it was granted by one
(`company_standard_confirm`). Rows written here name no granter, so opening a held standard never brings it into reviews; the audit
line says who opened it.

ONE TRANSACTION. Many papers change together or not at all, with one audit line for each paper that was asked for.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from . import admin
from .db import connect

PERSON = "person"
MOST = 20_000
NOT_ONE_TARGET = "not_one_target"
ADMIN_OPENS_ALL = "admin_opens_everything"
UNKNOWN_USER = "unknown_user"


class AccessChange(BaseModel):
    """Open or close papers for ONE team or ONE person."""

    model_config = {"extra": "forbid"}
    document_ids: list[str] = Field(min_length=1, max_length=MOST)
    discipline: str | None = Field(None, examples=["Mechanical"])
    user_id: str | None = Field(None, examples=["usr_a1b2c3d4"])
    open: bool


class TeamsIn(BaseModel):
    model_config = {"extra": "forbid"}
    disciplines: list[str] = Field(max_length=50)


def _person(user_id: str) -> dict[str, Any]:
    row = (
        connect()
        .execute("SELECT id, email FROM users WHERE id = ?", (user_id,))
        .fetchone()
    )
    if row is None:
        raise admin._fail(404, UNKNOWN_USER, "no person with that id")
    return dict(row)


def _own_role(conn, user_id: str, actor_id: str | None) -> str:
    """The id of the person's own role, made when it is first needed."""
    role = f"role_person_{user_id}"
    now = admin._now()
    conn.execute(
        "INSERT OR IGNORE INTO roles (id, name, description, kind, created_at) VALUES (?, ?, 'Papers opened for one person', ?, ?)",
        (role, f"person:{user_id}", PERSON, now),
    )
    conn.execute(
        "INSERT OR IGNORE INTO user_roles (user_id, role_id, granted_at, granted_by) VALUES (?, ?, ?, ?)",
        (user_id, role, now, actor_id),
    )
    return role


_PARTS = (
    "WITH RECURSIVE tree(id) AS (SELECT value FROM json_each(?) UNION SELECT p.child_id FROM merged_pdf_parts p "
    "JOIN tree t ON p.parent_id = t.id WHERE p.state = 'written' AND p.child_id IS NOT NULL) SELECT id FROM tree"
)


def _still_shown_in(conn, role: str, ids: list[str]) -> list[dict[str, Any]]:
    """The merged files that are still open to this team or person and show the pages of papers just closed."""
    rows = conn.execute(
        # a file shows a paper as a part of its own, or as a repeat of one that is held (`duplicate_of`)
        "WITH RECURSIVE inside(paper, file) AS (SELECT child_id, parent_id FROM merged_pdf_parts WHERE state = 'written' "
        "AND child_id IS NOT NULL UNION SELECT duplicate_of, parent_id FROM merged_pdf_parts WHERE state = 'duplicate' "
        "AND duplicate_of IS NOT NULL), "
        "up(paper, file) AS (SELECT i.paper, i.file FROM inside i WHERE i.paper IN (SELECT value FROM json_each(?)) "
        "UNION SELECT u.paper, i.file FROM up u JOIN inside i ON i.paper = u.file) "
        "SELECT d.id AS document_id, d.filename, COUNT(DISTINCT u.paper) AS papers FROM up u JOIN documents d ON d.id = u.file "
        "JOIN document_role_access a ON a.document_id = d.id AND a.role_id = ? AND a.permission = 'read' "
        "GROUP BY d.id ORDER BY papers DESC, d.filename",
        (json.dumps(ids), role),
    )
    out = [dict(r) for r in rows]
    listed = set(ids)
    for file in out:
        inside = conn.execute(
            f"SELECT document_id FROM document_role_access WHERE role_id = ? AND permission = 'read' AND document_id IN ({_PARTS})",
            (role, json.dumps([file["document_id"]])),
        )
        file["others"] = sum(
            r[0] != file["document_id"] and r[0] not in listed for r in inside
        )
    return out


def change(body: AccessChange, actor: dict | None) -> dict[str, Any]:
    """Every paper of the list, for one team or one person. `changed` counts the access lines that really changed, the parts of a merged
    file among them: a part is never open wider than its file, so it follows (the triggers on `document_role_access`)."""
    if (body.discipline is None) == (body.user_id is None):
        raise admin._fail(422, NOT_ONE_TARGET, "name one team or one person")
    ids = list(dict.fromkeys(body.document_ids))
    conn = connect()
    known = {
        r[0]
        for r in conn.execute(
            "SELECT id FROM documents WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(ids),),
        )
    }
    if missing := [d for d in ids if d not in known]:
        raise admin._fail(
            404,
            admin.UNKNOWN_DOCUMENT,
            f"{len(missing)} of the papers are not in the library",
        )
    actor_id = (actor or {}).get("id")
    team = person = None
    if body.discipline is not None:
        team = admin._resolve_discipline(body.discipline)
    else:
        person = _person(body.user_id or "")
        if admin.is_admin(person["id"]):
            raise admin._fail(
                409, ADMIN_OPENS_ALL, "an administrator opens every paper already"
            )
    with conn:
        conn.execute("BEGIN IMMEDIATE")  # the two counts and the change belong together
        role = team["id"] if team else _own_role(conn, person["id"], actor_id)  # type: ignore[index]
        count = "SELECT COUNT(*) FROM document_role_access WHERE role_id = ? AND permission = 'read'"
        before = conn.execute(count, (role,)).fetchone()[0]
        now, listed = admin._now(), json.dumps(ids)
        if body.open:
            conn.execute(
                "INSERT OR IGNORE INTO document_role_access (document_id, role_id, permission, granted_at, granted_by) "
                "SELECT value, ?, 'read', ?, NULL FROM json_each(?)",
                (role, now, listed),
            )
        else:
            conn.execute(
                "DELETE FROM document_role_access WHERE role_id = ? AND permission = 'read' "
                f"AND document_id IN ({_PARTS})",  # a part opened alone closes with its file too
                (role, listed),
            )
        still = [] if body.open else _still_shown_in(conn, role, ids)
        after = conn.execute(count, (role,)).fetchone()[0]
        for document_id in ids:
            admin._audit(
                "admin_grant" if body.open else "admin_revoke",
                actor,
                "document",
                document_id,
                detail=team["name"] if team else person["id"],
                conn=conn,
            )  # type: ignore[index]
    return {
        "documents": len(ids),
        "changed": abs(after - before),
        "open": body.open,
        "still_shown_in": still,
        "discipline": team["name"] if team else None,
        "user_id": person["id"] if person else None,
    }


def set_teams(user_id: str, body: TeamsIn, actor: dict | None) -> dict[str, Any]:
    """The teams a person works in, whole: what is not named is taken away. The capabilities and the papers opened for this person stay."""
    person = _person(user_id)
    teams = {
        t["id"]: t["name"]
        for t in (admin._resolve_discipline(n) for n in body.disciplines)
    }
    conn = connect()
    with conn:
        conn.execute(
            "DELETE FROM user_roles WHERE user_id = ? AND role_id IN (SELECT id FROM roles WHERE kind = 'discipline') "
            "AND role_id NOT IN (SELECT value FROM json_each(?))",
            (user_id, json.dumps(list(teams))),
        )
        for role in teams:
            conn.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id, granted_at, granted_by) VALUES (?, ?, ?, ?)",
                (user_id, role, admin._now(), (actor or {}).get("id")),
            )
        admin._audit(
            "admin_user_teams",
            actor,
            "user",
            user_id,
            detail=",".join(sorted(teams.values())) or "none",
            conn=conn,
        )
    return {"user_id": person["id"], "disciplines": sorted(teams.values())}


def people(conn) -> dict[str, list[str]]:
    """Per paper, the persons it was opened for by name (ids; the screen has their addresses from the list of users)."""
    out: dict[str, list[str]] = {}
    for doc, user in conn.execute(
        "SELECT a.document_id, u.user_id FROM document_role_access a JOIN roles r ON r.id = a.role_id AND r.kind = ? "
        "JOIN user_roles u ON u.role_id = r.id WHERE a.permission = 'read' ORDER BY u.user_id",
        (PERSON,),
    ):
        out.setdefault(doc, []).append(user)
    return out


def kinds() -> dict[str, str]:
    """Per paper, the kind the Documents page shows, so an administrator can choose all letters or all contract papers at once."""
    from . import access, document_register_list

    return {
        r["document_id"]: r["type_words"]
        for r in document_register_list.all_rows(access.unrestricted_scope())
    }
