"""Reopen for review (owner request, 7 Dec 2026): an engineer's click puts back into the work queue an item the library treated as
answered under an EARLIER rule (a contractor's approval block was read as COMPANY's signed reply, `correspondence.RECOGNISER` before corr-5).

Offered: a correspondence item whose queue action is "answered_in_library" (no query was opened) or "closed_answered" (its query was closed
untouched), whose CURRENT state is not "approved", and for which no other held document of the same number is approved. Generic: no list of
numbers. Never automatic: nothing here runs at start-up, in a re-derive or in a migration; only `reopen` does, from one POST an engineer makes.
ONE entry per query reference (the form and its reply copy are items of one query); a click reopens that query once and marks every item of it.
A second click does nothing (the action is "reopened" afterwards). Counts and ids only in logs."""

from __future__ import annotations

import logging
import re
from types import SimpleNamespace

from . import correspondence_queue as queue
from . import technical_queries
from .correspondence_store import RECOGNISER_VERSION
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
    " AND NOT EXISTS (SELECT 1 FROM correspondence_items o WHERE o.reference = c.reference AND o.state = 'approved' AND o.document_id <> c.document_id"
    " AND o.recogniser_version = ?)"
    " AND NOT EXISTS (SELECT 1 FROM search_holdout h WHERE h.reference = c.reference)"
)


def _group(conn, document_id: str) -> list:
    """The offered items of the clicked item's query reference (the clicked item alone when its reference is empty). Closed ones first."""
    row = conn.execute(
        f"SELECT c.reference {_OFFER} AND c.document_id = ?", (RECOGNISER_VERSION, document_id)
    ).fetchone()
    if row is None:
        return []
    if not row["reference"]:
        return conn.execute(
            f"SELECT c.document_id, c.reference, c.queue_action, c.query_id {_OFFER} AND c.document_id = ?",
            (RECOGNISER_VERSION, document_id),
        ).fetchall()
    return conn.execute(
        f"SELECT c.document_id, c.reference, c.queue_action, c.query_id {_OFFER} AND c.reference = ?"
        " ORDER BY (c.queue_action = 'closed_answered' AND c.query_id IS NOT NULL) DESC, c.document_id",
        (RECOGNISER_VERSION, row["reference"]),
    ).fetchall()


#: A document's own number ("DOC-X1-AB-01": four parts or more, so that a tag such as "P-101-A" stays in the title), and what a scan makes of a word it could not read.
_DOC_NUMBER = re.compile(r"^(?=.*\d)[A-Za-z0-9]+(?:-[A-Za-z0-9]+){3,}$")
_WORD = re.compile(r"^\(?(?:[A-Z]?[a-z]+|[A-Z]{2,}|\d{1,4}[A-Za-z]{0,3}|[A-Z]\d{1,4})(?:[-/](?:[A-Z]?[a-z]+|[A-Z]{2,}|\d{1,4}[A-Za-z]{0,3}))?\)?[.,:]?$|^[&+/-]$")


def _title(stored: str | None) -> tuple[float, str]:
    """(how much of the stored title reads as words, the title without the codes in front of it)."""
    words = (stored or "")[:400].replace("_", " ").split()
    numbered = next((i for i, w in reversed(list(enumerate(words[:5]))) if _DOC_NUMBER.match(w)), None)
    if numbered is not None and all(w.isupper() and len(w) <= 4 for w in words[:numbered]):  # only codes stand before it
        words = words[numbered + 1 :]
    elif "_" in (stored or ""):  # "AB_CD_Shed Paint": the codes joined to the first word
        while len(words) > 2 and words[0].isupper() and len(words[0]) <= 4:
            words = words[1:]
    said = " ".join(words).strip(" -:;.")
    if not re.search(r"[^\W\d_]{3}", said):
        return 0.0, ""
    return sum(bool(_WORD.match(w)) for w in words) / len(words), said


def plain_title(stored: str | None) -> str | None:
    """The title as a person reads it, or None when the scan of it cannot be read."""
    share, said = _title(stored)
    return said if share >= 0.6 else None


def offered(readable: frozenset[str] | None) -> list[dict]:
    """The queries an engineer may reopen: ONE entry per query reference, with the ids of the items it covers that the caller may read.
    An entry is offered only if the caller may read at least one of its items; an unreadable item is never mentioned."""
    with connect() as conn:
        rows = conn.execute(
            f"SELECT c.document_id, c.reference, c.number, c.subject, c.queue_action, c.query_id {_OFFER} ORDER BY c.reference, c.document_id",
            (RECOGNISER_VERSION,),
        ).fetchall()
        # a number that already stands open in the queries list has nothing to bring back
        shut = technical_queries.CLOSED_STATUSES
        waiting = {r[0] for r in conn.execute(f"SELECT ref_key FROM technical_queries WHERE ref_key IS NOT NULL AND status NOT IN ({','.join('?' * len(shut))})", shut)}
        titles: dict[str, list[tuple[float, str]]] = {}
        for r in conn.execute("SELECT document_id, reference, subject FROM correspondence_items WHERE reference IS NOT NULL"):
            if readable is None or r["document_id"] in readable:  # only what the caller may read is ever shown
                titles.setdefault(r["reference"], []).append(_title(r["subject"]))
    groups: dict[str, dict] = {}
    for r in rows:
        if (readable is not None and r["document_id"] not in readable) or r["reference"] in waiting:
            continue
        key = r["reference"] or r["document_id"]
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "document_id": r["document_id"],
                "document_ids": [],
                "reference": r["reference"],
                "subject": next((said for share, said in [max(titles.get(r["reference"], [(0.0, "")]), key=lambda t: (t[0] >= 0.6, len(t[1]) if t[0] >= 0.6 else t[0]))] if share >= 0.6), None),
                "what_happened": "no_query_opened",
            }
        g["document_ids"].append(r["document_id"])
        if r["queue_action"] == "closed_answered":
            g["what_happened"] = "query_closed"
    return list(groups.values())


def _mark(ids: list[str], query_id: str | None, action: str) -> None:
    for d in ids:
        queue._record(d, query_id, action)


def reopen(
    document_id: str, actor_user_id: str | None, readable: frozenset[str] | None
) -> dict:
    """Reopen one query (all items of its reference). Returns {"result": "reopened" | "linked" | "nothing_to_do", "query_id"}. The caller
    checked that the person is a reviewer; `readable` None = unrestricted; a clicked document the person may not read raises PermissionError.
    A query is reopened or opened only through an item the person may read."""
    if readable is not None and document_id not in readable:
        raise PermissionError("this document is not readable by this person")

    def ok(d: str) -> bool:
        return readable is None or d in readable

    with connect() as conn:
        group = _group(conn, document_id)
    if not group:
        return {"result": "nothing_to_do", "query_id": None}
    ids = [r["document_id"] for r in group]
    closed = next(
        (r for r in group if r["queue_action"] == "closed_answered" and r["query_id"] and ok(r["document_id"])),
        None,
    )
    reference = group[0]["reference"]
    if closed is not None:
        query_id = closed["query_id"]
        with connect() as conn:
            from . import technical_query_approval

            was_approved = technical_query_approval.approved_in_store(conn, query_id)
            done = conn.execute(
                "UPDATE technical_queries SET status='received', resolved_at=NULL, resolution_reason=NULL, updated_at=?"
                " WHERE id=? AND status='resolved' AND resolution_reason=?",
                (technical_queries.now(), query_id, CLOSED_REASON),
            ).rowcount
            if done:
                technical_queries._event(conn, query_id, EVENT, actor_user_id, EVENT_DETAIL)
                if was_approved:  # reopened out of an approved reply: the approval stops counting, said in the audit (#2328 review A, S4)
                    technical_query_approval.withdrawn(conn, query_id, actor_user_id, "reopened")
        if not done:  # a person already changed it: nothing is overwritten; the items are marked so they are not offered again
            _mark(ids, query_id, "linked")
            return {"result": "nothing_to_do", "query_id": query_id}
    else:
        existing = None
        if reference:
            with connect() as conn:
                existing = queue._existing(conn, reference)  # a number with a query never gets another
        if existing:  # link only: no status change, no message, nothing of a person's work is touched
            _mark(ids, existing["id"], "linked")
            return {"result": "linked", "query_id": existing["id"]}
        item = SimpleNamespace(reference=reference)
        query_id = queue._open(document_id, item, [])  # the clicked item (readable) is the query's paper
        if not query_id:
            return {"result": "nothing_to_do", "query_id": None}
        with connect() as conn:
            technical_queries._event(conn, query_id, EVENT, actor_user_id, EVENT_DETAIL)
    _mark(ids, query_id, "reopened")
    log.info("correspondence reopened for review (%d items)", len(ids))
    return {"result": "reopened", "query_id": query_id}
