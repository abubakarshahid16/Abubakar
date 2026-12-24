"""THE SAME PAPER HELD TWICE (owner, 24 Dec 2026: no duplicates): one file is used and shown, the other is SET ASIDE as its copy.

Nothing is deleted: the copy stays stored, and a reply, a finding or a link that names it still opens it. It only leaves the searches,
the counts and the lists, and no new review chooses it (`kept_out_books.kept_out`). A person's decision, recorded with the words that
differ and an audit row, and taken back with `take_back`.

A copy is aside ONLY WHILE the kept paper can stand in for it: it can be searched, it is not replaced, not waiting for confirmation, not
a copy itself, and every role that may open the copy may open it too. Otherwise the copy is simply in use again: nobody loses a paper.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

SET_ASIDE, TAKEN_BACK = "document_copy.set_aside", "document_copy.taken_back"


class NotACopy(ValueError):
    """The two papers may not be tied together; says why."""


def _why_not(conn, document_id: str, kept_id: str) -> str | None:
    """Why `kept_id` cannot stand in for `document_id` now, or None. Every condition of `aside`, said in words."""
    from . import states
    from .company_standard_confirm import held_clause

    kept = conn.execute(
        "SELECT status FROM documents WHERE id = ?", (kept_id,)
    ).fetchone()
    if kept is None:
        return "the paper to keep is not in the library"
    if kept[0] not in states.ANSWERABLE_STATES:
        return "the paper to keep cannot be searched yet"
    if conn.execute(
        "SELECT 1 FROM document_copies WHERE document_id = ?", (kept_id,)
    ).fetchone():
        return "the paper to keep is itself set aside as a copy"
    if conn.execute(
        "SELECT 1 FROM document_classification WHERE document_id = ? AND superseded_by IS NOT NULL",
        (kept_id,),
    ).fetchone():
        return "the paper to keep is marked as replaced"
    held, params = held_clause("d.id")
    if conn.execute(
        "SELECT 1 FROM documents d JOIN document_classification c ON c.document_id = d.id"
        f" WHERE d.id = ? AND c.document_role = 'COMPANY_STANDARD' AND {held}",
        [kept_id, *params],
    ).fetchone():
        return "the paper to keep waits for confirmation"
    if conn.execute(
        "SELECT 1 FROM document_role_access a WHERE a.document_id = ? AND NOT EXISTS (SELECT 1 FROM document_role_access b"
        " WHERE b.document_id = ? AND b.role_id = a.role_id AND b.permission = a.permission)",
        (document_id, kept_id),
    ).fetchone():
        return "not everyone who may open the copy may open the paper to keep"
    return None


def aside(conn) -> dict[str, str]:
    """{copy: the paper that stands in for it now}. The one reading every search, count, list and review goes by."""
    try:
        rows = conn.execute(
            "SELECT document_id, kept_id FROM document_copies"
        ).fetchall()
    except (
        sqlite3.OperationalError
    ):  # a database made before this table: nothing is set aside
        return {}
    return {str(r[0]): str(r[1]) for r in rows if _why_not(conn, r[0], r[1]) is None}


def without_copies(conn, allowed) -> frozenset[str]:
    """`allowed` less the copies whose kept paper is in it too. Only ever narrows (rule 5); a copy asked for by itself stays."""
    allowed = frozenset(allowed)
    return allowed - {copy for copy, kept in aside(conn).items() if kept in allowed}


def copies_of(conn, kept_id: str, allowed) -> list[dict]:
    """The copies set aside for one paper that the reader may open: {id, filename, difference, set_at}."""
    mine = [c for c, k in aside(conn).items() if k == kept_id and c in allowed]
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
