"""THE SAME PAPER HELD TWICE (owner, 24 Dec 2026: no duplicates): one file is used and shown, the other is SET ASIDE as its copy.

Nothing is deleted: the copy stays stored, and a reply, a finding or a link that names it still opens it. It only leaves the searches,
the counts and the lists, and no new review chooses it (`kept_out_books.kept_out`). A person's decision, recorded with the words that
differ and an audit row, and taken back with `take_back`.

A copy is aside ONLY WHILE the kept paper can stand in for it (`_conditions`, the one list): it is read as far, serves the same role,
has rules when the copy has them, is not replaced, not waiting for confirmation, not a copy itself, and every role that may open the copy
may open it too. Otherwise the copy is simply in use again: nobody loses a paper or a rule. `back_in_use` names those for a person.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

SET_ASIDE, TAKEN_BACK = "document_copy.set_aside", "document_copy.taken_back"


class NotACopy(ValueError):
    """The two papers may not be tied together; says why."""


def _conditions(conn) -> list[tuple[str, str, list]]:
    """(what is wrong, SQL true when it is, its parameters) for a pair `c` (document_id, kept_id). The one list: `aside` and the words
    said to a person are both read from it."""
    from . import states
    from .company_standard_confirm import held_clause
    from .standards import COMPANY_STANDARD

    held, held_params = held_clause("c.kept_id")
    answerable = ",".join(f"'{s}'" for s in sorted(states.ANSWERABLE_STATES))
    role = "COALESCE((SELECT document_role FROM document_classification WHERE document_id = {}), '')"
    status = "(SELECT status FROM documents WHERE id = {})"
    has_rules = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'standard_requirements'"
    ).fetchone()  # made when the first standard is read
    rules = (
        "EXISTS (SELECT 1 FROM standard_requirements WHERE standard_document_id = {} AND superseded_at IS NULL)"
        if has_rules
        else "0"
    )
    return [
        (
            "the paper to keep is not in the library",
            "NOT EXISTS (SELECT 1 FROM documents WHERE id = c.kept_id)",
            [],
        ),
        (
            "the paper to keep cannot be searched yet",
            f"{status.format('c.kept_id')} NOT IN ({answerable})",
            [],
        ),
        (
            "the paper to keep is not read to the end, and the copy is",
            f"{status.format('c.kept_id')} <> '{states.READY}' AND {status.format('c.document_id')} = '{states.READY}'",
            [],
        ),
        (
            "the paper to keep is itself set aside as a copy",
            "EXISTS (SELECT 1 FROM document_copies x WHERE x.document_id = c.kept_id)",
            [],
        ),
        (
            "the paper to keep is marked as replaced",
            "EXISTS (SELECT 1 FROM document_classification WHERE document_id = c.kept_id AND superseded_by IS NOT NULL)",
            [],
        ),
        (
            "the two papers have different roles",
            f"{role.format('c.document_id')} <> {role.format('c.kept_id')}",
            [],
        ),
        (
            "the copy has rules and the paper to keep has none",
            f"{rules.format('c.document_id')} AND NOT {rules.format('c.kept_id')}",
            [],
        ),
        (
            "the paper to keep waits for confirmation",
            f"{role.format('c.kept_id')} = '{COMPANY_STANDARD}' AND {held}",
            held_params,
        ),
        (
            "not everyone who may open the copy may open the paper to keep",
            "EXISTS (SELECT 1 FROM document_role_access a WHERE a.document_id = c.document_id AND NOT EXISTS (SELECT 1 FROM"
            " document_role_access b WHERE b.document_id = c.kept_id AND b.role_id = a.role_id AND b.permission = a.permission))",
            [],
        ),
    ]


def _why_not(conn, document_id: str, kept_id: str) -> str | None:
    """Why `kept_id` cannot stand in for `document_id` now, or None: the first of `_conditions` that is true."""
    for why, sql, params in _conditions(conn):
        if conn.execute(
            f"WITH c(document_id, kept_id) AS (SELECT ?, ?) SELECT 1 FROM c WHERE {sql}",
            [document_id, kept_id, *params],
        ).fetchone():
            return why
    return None


def aside(conn) -> dict[str, str]:
    """{copy: the paper that stands in for it now}. The one reading every search, count, list and review goes by."""
    try:
        if conn.execute("SELECT 1 FROM document_copies LIMIT 1").fetchone() is None:
            return {}
    except sqlite3.OperationalError as exc:
        if "document_copies" not in str(exc):
            raise
        return {}  # a database made before this table: nothing is set aside
    tests = _conditions(conn)
    where = " AND ".join(f"NOT ({sql})" for _, sql, _ in tests)
    rows = conn.execute(
        f"SELECT c.document_id, c.kept_id FROM document_copies c WHERE {where}",
        [p for _, _, ps in tests for p in ps],
    ).fetchall()
    return {str(r[0]): str(r[1]) for r in rows}


def back_in_use(conn) -> dict[str, str]:
    """{copy: why} of the copies in use again because the kept paper cannot stand in for them now: for a person to settle."""
    pairs = conn.execute("SELECT document_id, kept_id FROM document_copies").fetchall()
    now = aside(conn)
    return {
        str(r[0]): _why_not(conn, r[0], r[1]) or "" for r in pairs if r[0] not in now
    }


def without_copies(conn, allowed) -> frozenset[str]:
    """`allowed` less the copies whose kept paper is in it too. Only ever narrows (rule 5); a copy asked for by itself stays."""
    allowed = frozenset(allowed)
    return allowed - {copy for copy, kept in aside(conn).items() if kept in allowed}


def copies_of(
    conn, kept_id: str, allowed, now: dict[str, str] | None = None
) -> list[dict]:
    """The copies set aside for one paper that the reader may open: {id, filename, difference, set_at}. `now`: `aside`, when known."""
    mine = [
        c
        for c, k in (aside(conn) if now is None else now).items()
        if k == kept_id and c in allowed
    ]
    marks = ",".join("?" * len(mine))
    rows = conn.execute(
        "SELECT c.document_id AS id, d.filename AS filename, c.difference AS difference, c.set_at AS set_at FROM document_copies c"
        f" JOIN documents d ON d.id = c.document_id WHERE c.document_id IN ({marks}) ORDER BY c.set_at, d.filename",
        mine,
    ).fetchall()
    return [{k: r[k] for k in ("id", "filename", "difference", "set_at")} for r in rows]


def _audit(
    conn, action: str, document_id: str, actor: tuple[str | None, str], detail: dict
) -> None:
    conn.execute(
        "INSERT INTO audit_events (at, actor_user_id, actor_username, action, resource_type, resource_id, outcome, detail)"
        " VALUES (?, ?, ?, ?, 'document', ?, 'ok', ?)",
        (
            datetime.now(UTC).isoformat(timespec="seconds"),
            *actor,
            action,
            document_id,
            json.dumps(detail),
        ),
    )


def refusal(conn, document_id: str, kept_id: str) -> str | None:
    """Why `document_id` may not be set aside as a copy of `kept_id`, or None."""
    if document_id == kept_id:
        return "a paper is not its own copy"
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'document_copies'"
    ).fetchone():
        return "this database has no table for copies yet: start the new version on it once"
    if (
        conn.execute("SELECT 1 FROM documents WHERE id = ?", (document_id,)).fetchone()
        is None
    ):
        return "the copy is not in the library"
    if conn.execute(
        "SELECT 1 FROM document_copies WHERE kept_id = ?", (document_id,)
    ).fetchone():
        return "another paper is set aside as a copy of this one"
    now = conn.execute(
        "SELECT kept_id FROM document_copies WHERE document_id = ?", (document_id,)
    ).fetchone()
    if now is not None and now[0] != kept_id:
        return "it is set aside as a copy of another paper already"
    return _why_not(conn, document_id, kept_id)


def set_aside(
    conn,
    document_id: str,
    kept_id: str,
    *,
    difference: str,
    actor: tuple[str | None, str],
) -> bool:
    """Set one paper aside as the copy of another. `difference`: the words that differ, "" when none. False when it was so already."""
    if conn.execute(
        "SELECT 1 FROM document_copies WHERE document_id = ? AND kept_id = ?",
        (document_id, kept_id),
    ).fetchone():
        return False
    why = refusal(conn, document_id, kept_id)
    if why:
        raise NotACopy(why)
    with conn:
        conn.execute(
            "INSERT INTO document_copies (document_id, kept_id, difference, set_by_name, set_at) VALUES (?, ?, ?, ?, ?)",
            (
                document_id,
                kept_id,
                difference,
                actor[1],
                datetime.now(UTC).isoformat(timespec="seconds"),
            ),
        )
        _audit(conn, SET_ASIDE, document_id, actor, {"kept": kept_id})
    return True


def take_back(conn, document_id: str, *, actor: tuple[str | None, str]) -> bool:
    """The paper is in use again. False when it was not set aside."""
    with conn:
        if (
            conn.execute(
                "DELETE FROM document_copies WHERE document_id = ?", (document_id,)
            ).rowcount
            == 0
        ):
            return False
        _audit(conn, TAKEN_BACK, document_id, actor, {})
    return True
