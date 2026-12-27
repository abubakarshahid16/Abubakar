"""A NEW E-MAIL OF THE CONTRACTOR ON A QUERY THE APP HAS WORKED ON ALREADY (audit of 28 Dec 2026: the query went back to "to be looked at" and
nothing was prepared again; a reply that was being written answered the older e-mail and did not say so).

* The question and its sources are prepared again, and a reply the app wrote is written again, in the scope of the mailbox's owner.
* No reply is written again over a person's work: a wording a person set, a reply a person wrote or corrected, a remark, or a decision on a reply. There the page
  says that a new e-mail came, and the person asks for a new reply.
* A reply that was begun before the e-mail came says so first (`KEPT`, stored with it); so does one written before it (`BEFORE`, worked out).
"""

from __future__ import annotations

import json
from typing import Any

BEFORE = "A new e-mail from the contractor came after this reply was written. Read it first: this reply does not know it."
KEPT = "A new e-mail from the contractor came while this reply was being written. Read it first: this reply may not answer it."


def _received(item: dict[str, Any]) -> list[dict[str, Any]]:
    return [m for m in item.get("messages") or [] if m.get("is_inbound", 1) not in (0, False) and m.get("provider") != "library"]


def points(item: dict[str, Any], draft: dict[str, Any] | None) -> list[str]:
    """What stands first beside the latest reply, or nothing."""
    if not draft:
        return []
    if any(str(m.get("created_at") or "") > str(draft.get("created_at") or "~") for m in _received(item)):
        return [BEFORE]
    try:
        stored = json.loads(draft.get("unresolved_json") or "[]")
    except ValueError:
        return []
    return [KEPT] if KEPT in stored else []


def with_note(conn, read: dict[str, Any], unresolved: list[str]) -> list[str]:
    """`read`: the query as it was when the reply was begun."""
    known = {str(m.get("id")) for m in read.get("messages") or []}
    now = conn.execute("SELECT id FROM query_messages WHERE query_id=? AND is_inbound=1 AND provider<>'library'", (read["id"],)).fetchall()
    return [KEPT, *unresolved] if any(str(r[0]) not in known for r in now) else unresolved


def came_after(conn, query_id: str, at: str | None) -> bool:
    row = conn.execute("SELECT MAX(created_at) FROM query_messages WHERE query_id=? AND is_inbound=1 AND provider<>'library'", (query_id,)).fetchone()
    return bool(row and row[0] and str(row[0]) > str(at or "~"))


def persons_work(conn, query_id: str) -> bool:
    """True when a person has set the question, written or corrected the latest reply, left a remark or decided on a reply."""
    from . import technical_query_remark
    from .technical_query_bundle import _UNTOUCHED
    from .technical_query_word_import import is_import

    if conn.execute(_UNTOUCHED, (query_id,)).fetchone() is None:
        return True
    if conn.execute("SELECT 1 FROM query_events WHERE query_id=? AND event=? LIMIT 1", (query_id, technical_query_remark.EVENT)).fetchone():
        return True
    last = conn.execute("SELECT * FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
    return last is not None and is_import(dict(last))


def to_write(query_id: str) -> bool:
    """True while the latest reply is the app's own and does not know the newest e-mail; asked again when the reply's turn comes."""
    from .db import connect

    with connect() as conn:
        if persons_work(conn, query_id):
            return False
        last = conn.execute("SELECT created_at, unresolved_json FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
        return last is None or KEPT in json.loads(last["unresolved_json"] or "[]") or came_after(conn, query_id, last["created_at"])


def take_up(query_id: str) -> bool:
    """The query is set back to being prepared for the new e-mail: a reply may have been saved meanwhile. False when it stands with a person."""
    from .db import connect
    from .technical_query_jobs import PREPARABLE

    again = to_write(query_id)
    with connect() as conn:
        if again:
            conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=? AND status='awaiting_review'", (query_id,))
        row = conn.execute("SELECT status FROM technical_queries WHERE id=?", (query_id,)).fetchone()
    return row is not None and row[0] in PREPARABLE
