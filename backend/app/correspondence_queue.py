"""An open TQ / CFC found in the library joins the technical-query work queue ONCE per reference (`correspondence_store` says the rule).

The query is made through `technical_queries.import_message`, the same door a mailed or hand-entered query uses (provider "library", one
provider message id per reference, so a second item with the same number can never open a second query), and its paper is the library
document itself, filed (not an unfiled attachment), so it stays searchable and the query's reply reads it like any other paper.
From then on it is an ordinary query: the same "Write the reply" button, the same evidence search and quote check as every other route.
"""

from __future__ import annotations

import logging
import mimetypes
from datetime import UTC, datetime

from . import correspondence, technical_queries
from .config import settings
from .db import connect

log = logging.getLogger(__name__)
#: The "sender" written on a query made from a library paper (no e-mail came in): a placeholder, never a company or a person.
LIBRARY_SENDER = "library upload"

_OPEN_STATES = (
    "unanswered",
)  # a written but undated reply is a draft or proposal: "needs a person", never opened on a guess
#: The states of a query nobody has worked on. "drafting" and "awaiting review" count only when the SYSTEM alone got it there (its
#: automatic preparation and a model's draft): a person's typed draft, decision, edit, assignment or any other event is work.
_UNTOUCHED = ("received", "triage", "drafting", "awaiting_review")
#: The history lines the system writes by itself on a query; any other line is a person's work. Only a preparation no person asked for
#: writes the automatic names (`technical_queries.AUTOMATIC`); a person's "Prepare evidence" or "Write the reply", and every line written
#: before those names existed, keep the plain names and count as work (the safe side: such a query is never closed by itself).
_SYSTEM_EVENTS = ("received", "auto_evidence_prepared", "auto_draft_created", "auto_prepare_skipped")
_PERSON_EVENT = "e.query_id={q}.id AND e.event NOT IN (" + ",".join(f"'{e}'" for e in _SYSTEM_EVENTS) + ")"
_TYPED_DRAFT = "SELECT 1 FROM query_drafts d WHERE d.query_id={q}.id AND COALESCE(d.model,'')=''"
_JOB_RUNNING = "SELECT 1 FROM query_evidence_jobs j WHERE j.query_id={q}.id AND j.state='running'"
#: A queued preparation of a query being closed never runs: it is stopped in the same step, with this reason.
CLOSED_BEFORE_PREPARED = "not prepared: an approved COMPANY reply to this number is held in the library, so the query was closed"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _record(document_id: str, query_id: str | None, action: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE correspondence_items SET query_id=?, queue_action=? WHERE document_id=?",
            (query_id, action, document_id),
        )


def _held_out(conn, reference: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM search_holdout WHERE reference=?", (reference,)
        ).fetchone()
        is not None
    )


def _existing(conn, reference: str):
    return conn.execute(
        f"SELECT q.id, q.status, q.assignee_user_id, EXISTS ({_TYPED_DRAFT.format(q='q')}) AS worked,"
        f" EXISTS (SELECT 1 FROM query_events e WHERE {_PERSON_EVENT.format(q='q')}) AS acted,"
        " EXISTS (SELECT 1 FROM query_messages m WHERE m.query_id=q.id AND m.provider=?) AS from_library"
        " FROM technical_queries q WHERE q.ref_key=? ORDER BY q.created_at LIMIT 1",
        ("library", reference),
    ).fetchone()


def _close_answered(conn, query) -> str:
    """An approved COMPANY reply is held: close a query THIS import opened and nobody worked on; never touch any other."""
    untouched = query["from_library"] and not (
        query["worked"] or query["acted"] or query["assignee_user_id"]
    )
    if not (untouched and query["status"] in _UNTOUCHED):
        return "linked"
    t = "technical_queries"
    done = conn.execute(  # the status is checked again in the same statement: a person acting at this moment is never overwritten,
        # and a preparation running at this moment is left to finish (its draft would set the status again)
        "UPDATE technical_queries SET status='resolved', resolved_at=?, resolution_reason=?, updated_at=? WHERE id=?"
        f" AND status IN ({','.join('?' * len(_UNTOUCHED))}) AND assignee_user_id IS NULL"
        f" AND NOT EXISTS (SELECT 1 FROM query_events e WHERE {_PERSON_EVENT.format(q=t)})"
        f" AND NOT EXISTS ({_TYPED_DRAFT.format(q=t)}) AND NOT EXISTS (SELECT 1 FROM query_decisions x WHERE x.query_id={t}.id)"
        f" AND NOT EXISTS ({_JOB_RUNNING.format(q=t)})",
        (
            _now(),
            "an approved COMPANY reply to this number is held in the library",
            _now(),
            query["id"],
            *_UNTOUCHED,
        ),
    ).rowcount
    if done:  # a preparation still waiting in the queue for this query is stopped, never run on a closed query
        conn.execute(
            "UPDATE query_evidence_jobs SET state='failed', error=?, label='stopped', updated_at=? WHERE query_id=? AND state='queued'",
            (CLOSED_BEFORE_PREPARED, _now(), query["id"]),
        )
    return "closed_answered" if done else "linked"


def _answered_elsewhere(conn, document_id: str, reference: str) -> bool:
    """Another document with the same number already holds a signed and dated COMPANY reply: the number is answered, whatever the order
    the two arrived in."""
    from .correspondence_store import (
        RECOGNISER_VERSION,  # a row of an older recogniser is not trusted (corr-5)
    )

    return (
        conn.execute(
            "SELECT 1 FROM correspondence_items WHERE reference=? AND state='approved' AND document_id<>? AND recogniser_version=? LIMIT 1",
            (reference, document_id, RECOGNISER_VERSION),
        ).fetchone()
        is not None
    )


def _own_library_query(conn, document_id: str, reference: str) -> str | None:
    """The library-made query this document is already the paper of (a re-read of the same document keeps its link)."""
    row = conn.execute(
        "SELECT q.id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id JOIN technical_queries q ON q.id=m.query_id"
        " WHERE a.document_id=? AND m.provider='library' AND q.ref_key=? LIMIT 1",
        (document_id, reference),
    ).fetchone()
    return row[0] if row else None


def _is_query_attachment(conn, document_id: str) -> bool:
    """A document that arrived as a query's attachment belongs to that query: never opened as another query, and never FILED by this
    step (filing would put an attachment nobody chose into library search: `technical_queries.unfiled_attachment_ids`)."""
    return (
        conn.execute(
            "SELECT 1 FROM query_attachments WHERE document_id=? LIMIT 1",
            (document_id,),
        ).fetchone()
        is not None
    )


def _open(document_id: str, item: correspondence.Item, pages: list[str]) -> str | None:
    with connect() as conn:
        doc = conn.execute(
            "SELECT filename, size_bytes, sha256 FROM documents WHERE id=?",
            (document_id,),
        ).fetchone()
    if doc is None:
        return None
    # the form's text is NOT copied into the message: a message body is shown to whoever the query is assigned to, outside the
    # document's own grants; the question is read from the paper itself by the query's normal preparation (review B of #2050)
    body = "Found in the library: an open form with this number. Its paper is the form itself."
    envelope = {
        "provider": "library",
        "mailbox_id": None,
        "provider_message_id": f"library-{item.reference}",
        "from_address": LIBRARY_SENDER,
        "to_addresses": [],
        "cc_addresses": [],
        "subject": f"{item.reference} - {doc['filename']}"[
            :500
        ],  # never the form's own words: shown outside its grants
        "body": body,
        "attachments": [
            {
                "filename": doc["filename"],
                "media_type": mimetypes.guess_type(doc["filename"])[0]
                or "application/octet-stream",
                "size_bytes": doc["size_bytes"],
                "sha256": doc["sha256"],
            }
        ],
    }
    query, _duplicate = technical_queries.import_message(envelope, None, True, True)
    if not query:
        return None
    with connect() as conn:
        conn.execute(
            "UPDATE query_attachments SET document_id=?, filed_at=?, parse_status='ready' WHERE document_id IS NULL AND sha256=? AND message_id IN"
            " (SELECT id FROM query_messages WHERE query_id=?)",
            (document_id, _now(), doc["sha256"], query["id"]),
        )
    _prepare(query["id"])
    return query["id"]


def _prepare(query_id: str) -> None:
    """A query the library opened has no owner, so nothing else prepares it: it is queued at once with the admin button's own read scope
    (`technical_query_jobs.prepare_unowned`), as a mailed query is with its mailbox owner's. A fault here never stops the import."""
    from . import technical_query_jobs

    try:
        with connect() as conn:
            if technical_query_jobs.latest(conn, query_id) is not None:
                return
        technical_query_jobs.prepare_unowned(query_id)
    except Exception as exc:  # noqa: BLE001 - logged by class; the start-up backlog and the admin button still prepare it
        log.info("correspondence: query not queued for preparation (%s)", type(exc).__name__)


def register(document_id: str, item: correspondence.Item, pages: list[str]) -> str:
    """Apply the one rule; returns the action recorded on the item (also kept in `correspondence_items.queue_action`)."""
    if item.kind not in correspondence.QUEUE_KINDS or not item.reference:
        _record(document_id, None, "not_queued")
        return "not_queued"
    if (
        not technical_queries.enabled()
    ):  # the work queue is switched off: recognised and searchable, nothing queued
        _record(document_id, None, "queue_off")
        return "queue_off"
    if str(settings.db_path) != technical_queries._READY_FOR:
        technical_queries.ensure_schema()
    with connect() as conn:
        if _held_out(conn, item.reference):
            action, query_id = "held_out", None
        elif own := _own_library_query(conn, document_id, item.reference):
            query, query_id = _existing(conn, item.reference), own
            closable = item.state == "approved" and query and query["id"] == own
            action = _close_answered(conn, query) if closable else "linked"
        elif _is_query_attachment(conn, document_id):
            action, query_id = "query_attachment", None
        else:
            query = _existing(conn, item.reference)
            query_id = query["id"] if query else None
            if query and item.state == "approved":
                action = _close_answered(conn, query)
            elif query:
                action = "linked"
            else:
                action = None
    if action is None:
        with connect() as conn:
            answered = _answered_elsewhere(conn, document_id, item.reference)
        if item.state in _OPEN_STATES and not answered:
            query_id, action = _open(document_id, item, pages), "opened"
        else:  # approved with no query, a written undated reply, or a scan not read yet: never an open item on a guess
            states = {
                "approved": "answered_in_library",
                "reply_unsigned": "needs_person",
            }
            action = (
                "answered_in_library"
                if answered
                else states.get(item.state, "not_queued")
            )
    _record(document_id, query_id, action)
    return action
