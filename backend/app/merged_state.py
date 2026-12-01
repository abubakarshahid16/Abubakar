"""Where a merged PDF's split stands, decided in ONE place (WP008; reviews A and B of #2051).

A plan (`merged_pdf_plans`) is one of: 'single', 'kept_whole', 'offer' or 'merged'. A 'merged' plan is carried out
(ACTIVE) only while all of these hold:
  - the way-back switch MERGED_PDF_SPLIT_ENABLED is on;
  - it has not finished and holds no error;
  - a person accepted it, or the file has not been read in yet (an automatic split at the file's first pass).
So a plan left unfinished while the switch was off is never carried out on a file read in meanwhile, unless a person
accepts it; and nothing ever blocks extracting, chunking or indexing a file for good.

A split that cannot be finished is never allowed to strand its file: `give_up` turns the plan back into an offer that
holds the error, and the file stays (or becomes) one searchable document. A person may accept it again; the parts
already written stay as library documents and are not made twice.

OFFERS ARE SHOWN (a button on the Documents card) only for at least `OFFER_MIN_PARTS` parts: an ordinary document with
a couple of appendices or exhibits restarts its page numbering too, and must not be offered for splitting. A plan with
fewer parts is kept, and shown only when a split of it failed (so the error is said).

A PART OF A PART is never split again: the grant triggers reach two levels, and no third level can exist.
"""

from __future__ import annotations

from datetime import UTC, datetime

from .config import settings

MERGED, OFFER = "merged", "offer"
OFFER_MIN_PARTS = 5


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def plan_row(conn, document_id: str):
    return conn.execute(
        "SELECT * FROM merged_pdf_plans WHERE document_id = ?", (document_id,)
    ).fetchone()


def read_in(row) -> bool:
    """The file has been read in (pages or passages exist): an automatic split no longer applies to it."""
    return bool(row["pages_done"] or row["chunk_count_total"])


def active(plan, row) -> bool:
    """This plan's split is to be carried out now (see the module note)."""
    if not settings.merged_pdf_split_enabled or plan is None or row is None:
        return False
    if (
        plan["outcome"] != MERGED
        or plan["finished_at"] is not None
        or plan["error"] is not None
    ):
        return False
    return plan["accepted_at"] is not None or not read_in(row)


def active_sql() -> str:
    """`active` as a set of document ids, for a query (`... IN (<this>)`)."""
    if not settings.merged_pdf_split_enabled:
        return "SELECT NULL WHERE 0"
    return (
        "SELECT m.document_id FROM merged_pdf_plans m JOIN documents d ON d.id = m.document_id"
        " WHERE m.outcome = 'merged' AND m.finished_at IS NULL AND m.error IS NULL"
        " AND (m.accepted_at IS NOT NULL OR (COALESCE(d.pages_done, 0) = 0 AND COALESCE(d.chunk_count_total, 0) = 0))"
    )


def kept_apart_sql() -> str:
    """THE merged files left out of every count: split into their documents, or being split. A file being split
    still ANSWERS searches until its split ends (search never has a gap); only the counts leave it out."""
    return f"(SELECT id FROM documents WHERE status = 'split_into_parts' UNION {active_sql()})"


def _held(conn) -> bool:
    """The database holds the split tables (a test database built for another feature may not)."""
    found = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'merged_pdf_plans'"
    )
    return found.fetchone() is not None


def not_kept_apart(conn, column: str) -> str:
    """ " AND <column> NOT IN (<kept apart>)" for a query, or "" on a database without the split tables."""
    return f" AND {column} NOT IN {kept_apart_sql()}" if _held(conn) else ""


def never_books(conn) -> frozenset[str]:
    """Documents the general review never takes as a book (`aim_review.library`): technical-query attachments nobody
    filed, and merged files split or being split into their documents (their parts are the books, so no rule comes
    twice and no comment cites the merged file)."""
    from .technical_queries import unfiled_attachment_ids

    apart = unfiled_attachment_ids(conn)
    if not _held(conn):
        return apart
    return apart | frozenset(
        r[0] for r in conn.execute(f"SELECT id FROM {kept_apart_sql()}")
    )


#: Said when a person tries to split a rule book (review A of #2051, P2-B).
RULE_BOOK_KEPT = "This rule book is used by reviews; it is kept whole"


def rule_book(conn, document_id: str) -> bool:
    """A document reviews use as a rule book: it holds stored rules, or its recorded role makes it one (the company
    standard role, or no role and a public standard's name: `aim_review.library.is_rule_book`). Splitting it would
    take its rules out of every review until its parts' rules were read and labelled again, so it is never offered."""
    from .aim_review import library

    held = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'standard_requirements'"
    )
    if (
        held.fetchone()
        and conn.execute(
            "SELECT 1 FROM standard_requirements WHERE standard_document_id = ? LIMIT 1",
            (document_id,),
        ).fetchone()
    ):
        return True
    row = conn.execute(
        "SELECT d.filename AS filename, c.document_role AS document_role, c.document_number AS document_number"
        " FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id = ?",
        (document_id,),
    ).fetchone()
    return row is not None and library.is_rule_book(dict(row))


#: Why a stopped document is not split (#2052): its reading was stopped on purpose.
STOPPED_NOT_SPLIT = "reading of this document was stopped; read it again first, then split it"


def offer_shown(plan, row, conn=None) -> bool:
    """A person is offered to split this file (the card's button), or told why a split of it stopped. Never a rule
    book (`rule_book`): its plan is kept, and no button is shown."""
    # "stopped": a person stopped its reading; "Read this document again" comes first (#2052)
    if plan is None or row is None or row["status"] in ("split_into_parts", "stopped"):
        return False
    if conn is not None and rule_book(conn, row["id"]):
        return False
    if plan["error"] is not None and plan["outcome"] == OFFER:
        return True
    big = (plan["parts_total"] or 0) >= OFFER_MIN_PARTS
    if plan["outcome"] == OFFER:
        return big
    return (
        big
        and plan["outcome"] == MERGED
        and plan["finished_at"] is None
        and not active(plan, row)
    )


def part_of_a_part(conn, document_id: str) -> bool:
    """This document was split off a document that was itself split off a merged file."""
    return (
        conn.execute(
            "SELECT 1 FROM merged_pdf_parts p JOIN merged_pdf_parts q ON q.child_id = p.parent_id WHERE p.child_id = ?",
            (document_id,),
        ).fetchone()
        is not None
    )


def accept(conn, document_id: str, user_id: str | None) -> int:
    """A person accepts the split. Returns the number of parts. LookupError (in plain words) when there is nothing
    to accept."""
    plan = plan_row(conn, document_id)
    row = conn.execute(
        "SELECT * FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    if part_of_a_part(conn, document_id):
        raise LookupError(
            "a document split off another split document is not split again"
        )
    if rule_book(conn, document_id):
        raise LookupError(RULE_BOOK_KEPT)
    if row is not None and row["status"] == "stopped":
        raise LookupError(STOPPED_NOT_SPLIT)
    if not offer_shown(plan, row, conn):
        raise LookupError("this file holds no offer to split")
    with conn:
        conn.execute(
            "UPDATE merged_pdf_plans SET outcome = ?, accepted_at = ?, accepted_by = ?, error = NULL,"
            " finished_at = NULL WHERE document_id = ?",
            (MERGED, _now(), user_id, document_id),
        )
    return plan["parts_total"]


def withdraw(conn, document_id: str) -> None:
    """Stop an accepted split that has not finished: the file stays one searchable document; the parts already
    written stay as library documents. LookupError when there is no such split."""
    with conn:
        changed = conn.execute(
            "UPDATE merged_pdf_plans SET outcome = ?, accepted_at = NULL, accepted_by = NULL"
            " WHERE document_id = ? AND outcome = ? AND finished_at IS NULL AND accepted_at IS NOT NULL",
            (OFFER, document_id, MERGED),
        ).rowcount
    if not changed:
        raise LookupError("this file is not being split")


def give_up(conn, document_id: str, error: str) -> None:
    """A split that could not be finished: back to an offer that holds the error, never a stranded file."""
    with conn:
        conn.execute(
            "UPDATE merged_pdf_plans SET outcome = ?, error = ?, accepted_at = NULL, accepted_by = NULL,"
            " finished_at = NULL WHERE document_id = ?",
            (OFFER, error, document_id),
        )
