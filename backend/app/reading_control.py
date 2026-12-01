"""Stop reading a document, and read it again (owner order of 2 Dec 2026).

A 320 MB document can take hours to read. The person who uploaded it, or an administrator, may stop it;
the file stays stored with every page already read, in the `stopped` state (`states.STOPPED`); "Read it
again" sends it back to EXTRACTING, the worker's universal resume point, so extraction continues from its
last checkpoint and work already done is not redone.

NO RACE WITH THE WORKER. A stop is first RECORDED on the row (`documents.stop_requested_at`). The state
itself is then written by exactly one party:
  * nobody is reading it (no live claim): the stop request writes `stopped` at once, in the same
    transaction that checks the claim;
  * the worker holds it: the worker writes `stopped` at its next safe point - between two page batches
    (`extract.extract_document`), between two vector batches, at the top of each pass of `process`, and
    when it lets the document go (`IngestionWorker._release`, one transaction with the release).
    HOW SOON: the step that is running finishes first. For extraction that is one page batch; for chunking,
    the keyword index, one recognition round (`ocr.round_size`, which doubles round by round) or one
    picture-reading pass it is the WHOLE step, which on a large scanned document can take many minutes.
    Those steps have no stop check inside them; adding one is a change to each step, not to this module.
SQLite serialises the two transactions, so either the request sees no claim and stops it, or the worker's
release sees the request and stops it. Nothing else ever writes `stopped`.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime

from . import job_queue, states
from .db import connect

#: The ingestion job's stages (`extract.EXTRACT_STAGES`), repeated to keep this module free of the reader.
_INGEST_STAGES = ("extract", "chunk")


class NotStoppable(Exception):
    """The document is not in a state this action applies to. `message` is an everyday sentence."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def requested(conn: sqlite3.Connection, doc_id: str) -> bool:
    """Has someone asked to stop reading this document?"""
    row = conn.execute(
        "SELECT stop_requested_at FROM documents WHERE id = ?", (doc_id,)
    ).fetchone()
    return row is not None and row["stop_requested_at"] is not None


def apply(conn: sqlite3.Connection, doc_id: str) -> bool:
    """Inside the caller's transaction: write `stopped` if a stop was asked and the document is still being
    read. True when it did. Called only by the worker that holds the document, or by `stop` when nobody does."""
    marks = ",".join("?" * len(states.STOPPABLE_STATES))
    cur = conn.execute(
        f"UPDATE documents SET status = ?, error_code = NULL, error_message = NULL"
        f" WHERE id = ? AND stop_requested_at IS NOT NULL AND status IN ({marks})",
        (states.STOPPED, doc_id, *sorted(states.STOPPABLE_STATES)),
    )
    if cur.rowcount != 1:
        return False
    conn.execute(
        f"UPDATE jobs SET state = ?, updated_at = ? WHERE document_id = ?"
        f" AND stage IN ({','.join('?' * len(_INGEST_STAGES))}) AND state IN (?, ?, ?)",
        (
            job_queue.CANCELLED,
            _now(),
            doc_id,
            *_INGEST_STAGES,
            job_queue.QUEUED,
            job_queue.RUNNING,
            job_queue.RETRYING,
        ),
    )
    return True


def stop(doc_id: str) -> str:
    """Ask to stop reading. Returns `stopped` (done now) or `stopping` (the worker stops at its next safe
    point: after the step running now, see the module note on how soon). Raises `NotStoppable` when the
    document is not being read."""
    conn = connect()
    with conn:
        row = conn.execute(
            "SELECT status, indexed_at FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        if (
            row is not None
            and row["status"] == states.PARTIALLY_SEARCHABLE
            and row["indexed_at"]
        ):
            # Already answerable: only search by meaning is still being prepared. Stopping would take a
            # working document out of search, so it is refused (the button is not offered either).
            raise NotStoppable(
                "This document can already be searched. Only search by meaning is still being prepared, so it is not stopped."
            )
        if row is None or row["status"] not in states.STOPPABLE_STATES:
            if row is not None and row["status"] == states.STOPPED:
                return states.STOPPED
            raise NotStoppable(
                "This document is not being read, so there is nothing to stop."
            )
        conn.execute(
            "UPDATE documents SET stop_requested_at = ? WHERE id = ?", (_now(), doc_id)
        )
        free = conn.execute(
            "SELECT 1 FROM documents WHERE id = ?"
            " AND (claimed_by IS NULL OR claimed_at IS NULL OR claimed_at < ?)",
            (doc_id, job_queue.stale_cutoff()),
        ).fetchone()
        if free is not None and apply(conn, doc_id):
            conn.execute(
                "UPDATE documents SET claimed_by = NULL, claimed_at = NULL WHERE id = ?",
                (doc_id,),
            )
            return states.STOPPED
    return "stopping"


def read_again(doc_id: str) -> None:
    """Read a stopped document again from where it stopped. Raises `NotStoppable` when it was not stopped."""
    conn = connect()
    with conn:
        row = conn.execute(
            "SELECT status FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        if row is None or row["status"] != states.STOPPED:
            raise NotStoppable(
                "Only a document whose reading was stopped can be read again."
            )
        states.check_transition(states.STOPPED, states.EXTRACTING)
        now = _now()
        conn.execute(
            "UPDATE documents SET status = ?, stop_requested_at = NULL, error_code = NULL,"
            " error_message = NULL, claimed_by = NULL, claimed_at = NULL WHERE id = ? AND status = ?",
            (states.EXTRACTING, doc_id, states.STOPPED),
        )
        job = conn.execute(
            f"SELECT id FROM jobs WHERE document_id = ? AND stage IN ({','.join('?' * len(_INGEST_STAGES))})"
            " ORDER BY started_at DESC LIMIT 1",
            (doc_id, *_INGEST_STAGES),
        ).fetchone()
        if job is not None:
            conn.execute(
                "UPDATE jobs SET state = ?, updated_at = ? WHERE id = ?",
                (job_queue.RUNNING, now, job["id"]),
            )
        else:
            # A document stored outside `upload.ingest` has no ingestion job; extraction needs one.
            priority = conn.execute(
                "SELECT priority FROM documents WHERE id = ?", (doc_id,)
            ).fetchone()["priority"]
            conn.execute(
                "INSERT INTO jobs (id, document_id, stage, state, started_at, updated_at, priority)"
                " VALUES (?, ?, 'extract', 'running', ?, ?, ?)",
                (f"job_{uuid.uuid4().hex[:12]}", doc_id, now, now, priority or 0),
            )


def clear_request(conn: sqlite3.Connection, doc_id: str) -> None:
    """A document that finished (or failed) before the worker reached a safe point: the old request is
    dropped so it cannot stop a later, unrelated reading of the same document."""
    marks = ",".join("?" * len(states.STOPPABLE_STATES))
    conn.execute(
        f"UPDATE documents SET stop_requested_at = NULL WHERE id = ? AND status NOT IN ({marks})",
        (doc_id, *sorted(states.STOPPABLE_STATES)),
    )
