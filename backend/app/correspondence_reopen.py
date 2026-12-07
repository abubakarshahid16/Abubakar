"""Reopen for review (owner request, 7 Dec 2026): an engineer's click puts back into the work queue an item the library treated as
answered under an EARLIER rule (a contractor's approval block was read as COMPANY's signed reply, `correspondence.RECOGNISER` before corr-5).

Offered: a correspondence item whose queue action is "answered_in_library" (no query was opened) or "closed_answered" (its query was closed
untouched), whose CURRENT state is not "approved", and for which no other held document of the same number is approved. Generic: no list of
numbers. Never automatic: nothing here runs at start-up, in a re-derive or in a migration; only `reopen` does, from one POST an engineer makes.
A second click does nothing (the action is "reopened" afterwards). Counts and ids only in logs."""

from __future__ import annotations

import logging
from types import SimpleNamespace

from . import correspondence_queue as queue
from . import technical_queries
from .db import connect

log = logging.getLogger(__name__)
ACTIONS = ("answered_in_library", "closed_answered")
EVENT = "reopened"
EVENT_DETAIL = "reopened for review (earlier signed-reply rule)"
#: the exact reason `correspondence_queue._close_answered` wrote: a query closed by anything else (a person) is never reopened here
CLOSED_REASON = "an approved COMPANY reply to this number is held in the library"
_OFFER = (
    "FROM correspondence_items c WHERE c.queue_action IN ('answered_in_library','closed_answered') AND c.state <> 'approved'"
    " AND c.reference IS NOT NULL"
    " AND NOT EXISTS (SELECT 1 FROM correspondence_items o WHERE o.reference = c.reference AND o.state = 'approved' AND o.document_id <> c.document_id)"
    " AND NOT EXISTS (SELECT 1 FROM search_holdout h WHERE h.reference = c.reference)"
)


def offered(readable: frozenset[str] | None) -> list[dict]:
    """The items an engineer may reopen, limited to documents the caller may read (`readable` None = unrestricted). Counts of what is
    hidden are not given: a document the caller may not read is not mentioned."""
    with connect() as conn:
        rows = conn.execute(
            f"SELECT c.document_id, c.reference, c.number, c.subject, c.queue_action, c.query_id {_OFFER} ORDER BY c.reference"
        ).fetchall()
    out = []
    for r in rows:
        if readable is not None and r["document_id"] not in readable:
            continue
        out.append(
            {
                "document_id": r["document_id"],
                "reference": r["reference"],
                "subject": r["subject"],
                "what_happened": "query_closed"
                if r["queue_action"] == "closed_answered"
                else "no_query_opened",
            }
        )
    return out


def reopen(
    document_id: str, actor_user_id: str | None, readable: frozenset[str] | None
) -> dict:
    """Reopen one item. Returns {"result": "reopened" | "linked" | "nothing_to_do", "query_id"}. The caller checked that the person is a reviewer;
    `readable` None = unrestricted; a document the person may not read raises PermissionError."""
    if readable is not None and document_id not in readable:
        raise PermissionError("this document is not readable by this person")
    with connect() as conn:
        row = conn.execute(
            f"SELECT c.document_id, c.reference, c.queue_action, c.query_id {_OFFER} AND c.document_id = ?",
            (document_id,),
        ).fetchone()
    if row is None:
        return {"result": "nothing_to_do", "query_id": None}
    if row["queue_action"] == "closed_answered" and row["query_id"]:
        with connect() as conn:
            done = conn.execute(
                "UPDATE technical_queries SET status='received', resolved_at=NULL, resolution_reason=NULL, updated_at=?"
                " WHERE id=? AND status='resolved' AND resolution_reason=?",
                (technical_queries.now(), row["query_id"], CLOSED_REASON),
            ).rowcount
            if done:
                technical_queries._event(
                    conn, row["query_id"], EVENT, actor_user_id, EVENT_DETAIL
                )
        query_id = row["query_id"]
        if not done:  # a person already changed it: nothing is overwritten; the item is marked so it is not offered again
            queue._record(document_id, query_id, "linked")
            return {"result": "nothing_to_do", "query_id": query_id}
    else:
        with connect() as conn:
            existing = queue._existing(
                conn, row["reference"]
            )  # the check `register` makes first: a number with a query never gets another
        if existing:  # link only: no status change, no message, nothing of a person's work is touched
            queue._record(document_id, existing["id"], "linked")
            return {"result": "linked", "query_id": existing["id"]}
        item = SimpleNamespace(reference=row["reference"])
        query_id = queue._open(
            document_id, item, []
        )  # the same door the queue uses for an unanswered item
        if not query_id:
            return {"result": "nothing_to_do", "query_id": None}
        with connect() as conn:
            technical_queries._event(conn, query_id, EVENT, actor_user_id, EVENT_DETAIL)
    queue._record(document_id, query_id, "reopened")
    log.info("correspondence reopened for review (document id %s)", document_id)
    return {"result": "reopened", "query_id": query_id}
