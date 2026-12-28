"""A NEW E-MAIL OF THE CONTRACTOR ON A QUERY THE APP HAS WORKED ON ALREADY (audit of 28 Dec 2026: the query went back to "to be looked at" and
nothing was prepared again; a reply that was being written answered the older e-mail and did not say so).

* The question and its sources are prepared again, and a reply the app wrote is written again, in the scope of the mailbox's owner.
* A thank-you or a reminder (`adds_nothing`) starts nothing, and a reply that waits for its engineer or is approved stays as it is.
* No reply is written again over a person's work: a wording a person set, a reply a person wrote or corrected, a remark, or a decision on a reply. There the page
  says that a new e-mail came, and the person asks for a new reply.
* A PAPER read or linked only after the preparation (a scan, a restart in the middle of an import) does the same, through the preparation's own record of what
  was read then (`technical_query_jobs.papers_read_later`): a query prepared before that record was kept is never touched.
* A reply that was begun before the e-mail came says so first (`KEPT`, stored with it); so does one written before it (`BEFORE`, worked out).
"""

from __future__ import annotations

import json
from typing import Any

BEFORE = "A new e-mail from the contractor came after this reply was written. Read it first: this reply does not know it."
PAPER_BEFORE = "A paper of this query was read only after this reply was written. Look at it first: this reply does not know it."
PAPER_KEPT = "A paper of this query was read only while this reply was being written. Look at it first: this reply may not know it."
#: In the query's history: papers were read after its preparation had begun.
PAPER_EVENT = "paper_read_later"
#: A form that came in an e-mail with several forms: a later e-mail of that conversation stands with the first e-mail's query.
PACKAGE = "A later e-mail ({day}) came in the conversation of the e-mail that brought this form with others. The AI was not given it here. Open that e-mail and look whether it changes this form."
KEPT = "A new e-mail from the contractor came while this reply was being written. Read it first: this reply may not answer it."


def _received(item: dict[str, Any]) -> list[dict[str, Any]]:
    return [m for m in item.get("messages") or [] if m.get("is_inbound", 1) not in (0, False) and m.get("provider") != "library"]


def points(item: dict[str, Any], draft: dict[str, Any] | None) -> list[str]:
    """What stands first beside the latest reply, or nothing."""
    package = [PACKAGE.format(day=day)] if (day := item.get("package_mail")) else []
    return [*_of_the_reply(item, draft), *package]


def _of_the_reply(item: dict[str, Any], draft: dict[str, Any] | None) -> list[str]:
    if not draft:
        return []
    if any(str(m.get("created_at") or "") > str(draft.get("created_at") or "~") for m in _received(item)):
        return [BEFORE]
    try:
        stored = json.loads(draft.get("unresolved_json") or "[]")
    except ValueError:
        stored = []
    late = any(e.get("event") == PAPER_EVENT and str(e.get("created_at") or "") >= str(draft.get("created_at") or "~") for e in item.get("events") or [])
    return [*([KEPT] if KEPT in stored else []), *([PAPER_BEFORE] if late else [PAPER_KEPT] if PAPER_KEPT in stored else [])]


def package_mail(conn, query_id: str) -> str | None:
    """The day of the newest e-mail that says something and came, after the e-mail this form was split from, into that e-mail's own query (audit of
    28 Dec 2026: a correction joined the closed package and no form said so). Its files may have their own query: its words may still be about this form."""
    rows = conn.execute(
        "SELECT DISTINCT n.id, n.received_at FROM query_attachments p JOIN query_messages pm ON pm.id=p.message_id JOIN query_attachments w ON w.id=p.split_from "
        "JOIN query_messages m ON m.id=w.message_id JOIN query_messages n ON n.query_id=m.query_id WHERE pm.query_id=? AND m.query_id<>pm.query_id "
        "AND n.rowid>m.rowid AND n.is_inbound=1 AND n.provider<>'library' ORDER BY n.received_at DESC", (query_id,)).fetchall()  # fmt: skip
    return next((str(r["received_at"])[:10] for r in rows if not adds_nothing(conn, r["id"])), None)


def papers_read(conn, query_id: str) -> set[str]:
    """The query's papers that are read whole now; a signature's picture and a file whose forms have their own query are none."""
    return {r[0] for r in conn.execute(
        "SELECT a.document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id JOIN documents d ON d.id=a.document_id "
        "WHERE m.query_id=? AND m.is_inbound=1 AND a.split_at IS NULL AND a.inline_picture=0 AND d.status='ready'", (query_id,))}  # fmt: skip


def with_note(conn, read: dict[str, Any], unresolved: list[str]) -> list[str]:
    """`read`: the query as it was when the reply was begun."""
    known = {str(m.get("id")) for m in read.get("messages") or []}
    now = conn.execute("SELECT id FROM query_messages WHERE query_id=? AND is_inbound=1 AND provider<>'library'", (read["id"],)).fetchall()
    had = {a.get("document_id") for m in read.get("messages") or [] for a in m.get("attachments") or [] if a.get("document_status") == "ready"}
    return [*([KEPT] if any(str(r[0]) not in known and not adds_nothing(conn, r[0]) for r in now) else []),
            *([PAPER_KEPT] if papers_read(conn, read["id"]) - had else []), *unresolved]  # fmt: skip


def adds_nothing(conn, message_id: str) -> bool:
    """True for a thank-you or a reminder: no new words (`technical_query_mail.adds_nothing`), no file, no picture but an icon or a signature. Each
    of them had a whole new reply written (28 Dec 2026)."""
    from .technical_query_mail import adds_nothing as no_new_words
    from .technical_query_unread import ICON

    m = conn.execute("SELECT rowid AS at, * FROM query_messages WHERE id=?", (message_id,)).fetchone()
    if m is None or conn.execute(
            "SELECT 1 FROM query_attachments a WHERE a.message_id=? AND (COALESCE(a.inline_picture,0)=0 OR (a.size_bytes>=? AND NOT EXISTS (SELECT 1 FROM "
            "query_attachments b JOIN query_messages n ON n.id=b.message_id WHERE b.inline_picture=1 AND b.size_bytes=a.size_bytes AND n.query_id<>?))) LIMIT 1",
            (message_id, ICON, m["query_id"])).fetchone():  # fmt: skip
        return False
    before = [(r[0], r[1]) for r in conn.execute("SELECT subject, body FROM query_messages WHERE query_id=? AND rowid<? ORDER BY rowid", (m["query_id"], m["at"]))]
    return bool(before) and no_new_words(m["subject"], m["body"], before)


def came_after(conn, query_id: str, at: str | None) -> bool:
    """An e-mail that says something came after `at`."""
    rows = conn.execute("SELECT id FROM query_messages WHERE query_id=? AND is_inbound=1 AND provider<>'library' AND created_at>?", (query_id, str(at or "~"))).fetchall()
    return any(not adds_nothing(conn, r[0]) for r in rows)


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
    """True while the latest reply is the app's own and does not know the newest e-mail or paper; asked again when the reply's turn comes. A query
    without a reply has none to lose, also when a person set its question."""
    from .db import connect
    from .technical_query_jobs import PREPARABLE

    with connect() as conn:
        if conn.execute("SELECT 1 FROM query_drafts WHERE query_id=? LIMIT 1", (query_id,)).fetchone() is None:
            row = conn.execute("SELECT status FROM technical_queries WHERE id=?", (query_id,)).fetchone()
            return row is not None and row[0] in PREPARABLE
        if persons_work(conn, query_id):
            return False
        last = conn.execute("SELECT created_at, unresolved_json FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
        if {KEPT, PAPER_KEPT} & set(json.loads(last["unresolved_json"] or "[]")) or came_after(conn, query_id, last["created_at"]):
            return True
        return conn.execute("SELECT 1 FROM query_events WHERE query_id=? AND event=? AND created_at>=? LIMIT 1", (query_id, PAPER_EVENT, last["created_at"])).fetchone() is not None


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
