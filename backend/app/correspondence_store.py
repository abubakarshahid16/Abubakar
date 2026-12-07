"""EVERY UPLOADED DOCUMENT IS CHECKED FOR PROJECT CORRESPONDENCE, AUTOMATICALLY (owner, 2 Dec 2026: permanent ingestion; "Register open
TQs/CFCs in the existing work queue. Prevent duplicates. Protect CFC-00001 to CFC-00007 approved answers before indexing").

Two moments, both inside the normal upload path (no script, no manual step):
  * `on_upload` (upload.ingest, before any page is read): the file name alone names the kind and number, so a HELD-OUT reference is out
    of search before the document is indexed;
  * `on_indexed` (the ingestion worker, when the document is ready): the page text (and the app's own reading of scanned pages) gives
    the reply state (`correspondence.recognise`); an open TQ or CFC joins the technical-query work queue once per reference.

THE WORK QUEUE, one rule per reference (the same identity a mailed query gets, `technical_query_subject.parse`):
  * a query with that reference already exists (mail, hand entry or an earlier item): no new query; the item is linked to it;
  * none exists and the form is unanswered (or holds an unsigned reply): ONE query is made from the form, with the document as its
    paper (a library document already through the guarded pipeline, so it is filed, not an unfiled attachment);
  * an APPROVED COMPANY reply: never a new open query; a query this import itself opened for the reference and that nobody has worked on
    (no reply written) is closed as answered, with the reason. A query a person made or worked on is never changed: it is linked only.
Nothing is ever deleted. Letters and IQs are recognised and searchable, never queued.

HELD OUT OF SEARCH (`search_holdout`): a reference an administrator holds out (the strict benchmark's own questions) keeps every document
carrying it out of every person's readable set (`access` subtracts `held_out_ids`, a filter that only narrows: rule 5), out of the queue,
and so out of search, chat, reviews and every Claude route. The list is data in the database, written through the admin route, never in code.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime

from . import correspondence, correspondence_signature
from .config import settings
from .db import connect

log = logging.getLogger(__name__)
#: corr-5 (7 Dec 2026): page text never reads a reply as signed ("approved"); a written reply is "reply_unsigned" until the AI reading
#: of the signature table says otherwise. The start-up re-derive therefore DOWNGRADES every reply an older recogniser read as signed.
RECOGNISER_VERSION = "corr-5"
LIBRARY_PROVIDER = "library"
_MAX_PAGES = 80  # a correspondence item is short; a longer document is read for its first pages only
_QUESTION_CHARS = 20_000
_SCHEMA = """
CREATE TABLE IF NOT EXISTS correspondence_items (
    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, reference TEXT, number TEXT, state TEXT NOT NULL, subject TEXT,
    reply_chars INTEGER NOT NULL DEFAULT 0, query_id TEXT, queue_action TEXT, read_from TEXT NOT NULL, numbers TEXT,
    recogniser_version TEXT NOT NULL, recognised_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_correspondence_reference ON correspondence_items(reference);
CREATE TABLE IF NOT EXISTS search_holdout (
    reference TEXT PRIMARY KEY, reason TEXT NOT NULL, added_by TEXT, added_at TEXT NOT NULL);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    columns = {r[1] for r in conn.execute("PRAGMA table_info(correspondence_items)")}
    if (
        "numbers" not in columns
    ):  # every number the document carries (space separated): the hold-out fails closed
        conn.execute("ALTER TABLE correspondence_items ADD COLUMN numbers TEXT")
    for column in (
        "form_date",
        "reply_date",
        "form_date_latest",
    ):  # ISO dates for the benchmark's "dated before" rule (`not_dated_before_ids`)
        if column not in columns:
            conn.execute(f"ALTER TABLE correspondence_items ADD COLUMN {column} TEXT")
    if "signed_by" not in columns:  # "ai_reading" when the signed state rests on the AI reading of the signature table; else NULL
        conn.execute("ALTER TABLE correspondence_items ADD COLUMN signed_by TEXT")


def approved_clause() -> str:
    """SQL for a signed COMPANY reply: state 'approved', and, with the AI signature reading switched off, never one that rests on it
    (the way back is corr-5 alone)."""
    from . import correspondence_signature

    return "state = 'approved'" + ("" if correspondence_signature.on() else " AND signed_by IS NULL")


def enabled() -> bool:
    return bool(getattr(settings, "correspondence_recognition_enabled", True))


#: Three retrieval policies (owner, 2 Dec 2026): "normal" (everyday authorized retrieval: the held-out numbers are historical COMPANY
#: knowledge like any other), "operational" (the operational benchmark: only the approved answer to the query being tested is out) and
#: "strict" (the strict benchmark: every held-out number is out of every scope). An unknown value is read as "strict" (fails closed).
POLICIES = ("normal", "operational", "strict")


def policy() -> str:
    raw = getattr(settings, "search_holdout_policy", "") or ""
    said = str(raw).strip().lower() or "normal"  # blank reads as the default
    return said if said in POLICIES else "strict"


def own_answer_ids(
    conn: sqlite3.Connection,
    reference: str | None,
    kind: str | None = None,
    number: str | None = None,
) -> frozenset[str]:
    """In a benchmark (operational or strict), the documents that may hold the tested query's OWN answer: EVERY document carrying its
    number, whatever its reply state (a short signed reply can read as unanswered: fails closed; the question reaches the query through
    its own request text).
    Matched by its full number AND by its bare type and running number under ANY prefix (wider, fails closed). Normal use: nothing."""
    if policy() == "normal":
        return frozenset()
    bare = (
        f"{str(kind).upper()}-{int(number)}"
        if kind and str(number or "").isdigit()
        else None
    )
    parts: list[str] = []
    args: list[str] = []
    if reference:
        parts.append(
            "reference = ? OR instr(' ' || COALESCE(numbers, '') || ' ', ' ' || ? || ' ') > 0"
        )
        args += [reference, reference]
    if bare:  # a reply filed as "CFC-00003 ..." or under another prefix
        parts.append(
            "(kind = ? AND number = ?) OR instr(' ' || COALESCE(numbers, '') || ' ', ' ' || ? || ' ') > 0"
        )
        args += [str(kind).upper(), str(int(str(number))), bare]
    if not parts:
        return frozenset()
    where = " OR ".join(f"({p})" for p in parts)
    try:
        rows = conn.execute(
            f"SELECT document_id FROM correspondence_items WHERE ({where})",
            args,
        ).fetchall()
    except sqlite3.OperationalError:  # no correspondence table yet (or an older one without `numbers`): by the identity alone
        try:
            rows = conn.execute(
                "SELECT document_id FROM correspondence_items WHERE reference = ?",
                (reference,),
            ).fetchall()
        except sqlite3.OperationalError:
            return frozenset()
    return frozenset(r[0] for r in rows)


def query_date(conn: sqlite3.Connection, own: frozenset[str]) -> str | None:
    """The tested query's date for the "dated before" rule: the earliest raise date on any form of its own number (`own_answer_ids`;
    the earliest reading, so the rule fails closed). Never its arrival time (a query entered by hand arrives today). None when no
    form of its number carries a raise date: the benchmark then holds every correspondence item out."""
    if not own:
        return None
    try:
        rows = conn.execute(
            f"SELECT form_date FROM correspondence_items WHERE form_date IS NOT NULL AND document_id IN ({','.join('?' * len(own))})",
            sorted(own),
        ).fetchall()
    except sqlite3.OperationalError:  # an older table without the date columns: no date known
        return None
    days = [r[0] for r in rows]
    return min(days) if days else None


def not_dated_before_ids(conn: sqlite3.Connection, day: str | None) -> frozenset[str]:
    """In a benchmark (operational or strict), every correspondence item NOT proven to be dated before the tested query (`day`, ISO):
      * a signed COMPANY reply ("approved") whose reply date is not before it, or not known;
      * a written reply whose signing is not proven ("reply_unsigned"): its reply date is never known, so it is always out;
      * any other item (unanswered, no form, unread) whose own raise date is not before it, or not known;
      * every item when the query's own date is not known.
    Second reviewer of #2181 (7 Dec 2026): what a benchmark query sees must be earlier than it. Normal use: nothing."""
    if policy() == "normal":
        return frozenset()
    try:
        rows = conn.execute(
            "SELECT document_id FROM correspondence_items WHERE ? IS NULL OR state = 'reply_unsigned'"
            " OR (state = 'approved' AND (reply_date IS NULL OR reply_date >= ?))"
            " OR (state NOT IN ('approved', 'reply_unsigned') AND (form_date_latest IS NULL OR form_date_latest >= ?))",
            (day, day, day),
        ).fetchall()
    except sqlite3.OperationalError:  # an older table without the date columns: every item is out (fails closed)
        try:
            rows = conn.execute("SELECT document_id FROM correspondence_items").fetchall()
        except sqlite3.OperationalError:  # no table yet
            return frozenset()
    return frozenset(r[0] for r in rows)


def benchmark_out_ids(
    conn: sqlite3.Connection,
    reference: str | None,
    kind: str | None = None,
    number: str | None = None,
) -> frozenset[str]:
    """In a benchmark, what one tested query may never see: its own answer (`own_answer_ids`) and every correspondence item not proven
    to be dated before it (`not_dated_before_ids`). Normal use: nothing. ONE home for the evidence job, the draft, the look-through
    and the query's own material."""
    if policy() == "normal":
        return frozenset()
    own = own_answer_ids(conn, reference, kind, number)
    return own | not_dated_before_ids(conn, query_date(conn, own))


def held_out_ids(conn: sqlite3.Connection) -> frozenset[str]:
    """Documents carrying a held-out reference, under the STRICT benchmark policy only (`policy`); the other policies hold nothing out of
    the scope (the operational benchmark takes out the tested query's own answer instead: `own_answer_ids`). No table yet -> nothing."""
    if policy() != "strict":
        return frozenset()
    try:
        rows = conn.execute(
            "SELECT DISTINCT c.document_id FROM correspondence_items c JOIN search_holdout h ON h.reference = c.reference"
            " OR instr(' ' || COALESCE(c.numbers, '') || ' ', ' ' || h.reference || ' ') > 0"
        ).fetchall()
    except sqlite3.OperationalError:  # an older table without `numbers`: fall back to the identity alone, never to nothing
        try:
            rows = conn.execute(
                "SELECT DISTINCT c.document_id FROM correspondence_items c JOIN search_holdout h ON h.reference = c.reference"
            ).fetchall()
        except (
            sqlite3.OperationalError
        ):  # tables not made yet (a database no upload has touched since this release)
            return frozenset()
    return frozenset(r[0] for r in rows)


def normalise_reference(text: str) -> str | None:
    """A full TQ / CFC / IQ number as the identity it is stored under; None for a bare number (two projects can share "CFC-1")."""
    item = correspondence.recognise_name(text or "")
    return item.reference if item.kind in ("TQ", "CFC", "IQ") else None


def hold_out(references: list[str], reason: str, user_id: str | None) -> dict:
    """Add references to the held-out list (idempotent). Returns {"added": [...], "refused": [count of bare or unreadable numbers]}."""
    added, refused = [], 0
    with connect() as conn:
        ensure(conn)
        for raw in references:
            ref = normalise_reference(raw)
            if ref is None:
                refused += 1
                continue
            conn.execute(
                "INSERT OR IGNORE INTO search_holdout(reference, reason, added_by, added_at) VALUES (?,?,?,?)",
                (ref, reason[:300], user_id, _now()),
            )
            added.append(ref)
    return {"added": added, "refused": refused}


def holdout_summary() -> (
    list[dict]
):  # each row also says which policy applies now ("normal": nothing is held out of search)
    """Each held-out reference with how many documents it holds out (ids are not listed: a held-out document is out of every list)."""
    with connect() as conn:
        ensure(conn)
        rows = conn.execute(
            "SELECT h.reference, h.reason, h.added_at, COUNT(c.document_id) AS documents, ? AS policy FROM search_holdout h "
            "LEFT JOIN correspondence_items c ON c.reference = h.reference GROUP BY h.reference ORDER BY h.reference",
            (policy(),),
        ).fetchall()
    return [dict(r) for r in rows]


def _upsert(conn, document_id: str, item: correspondence.Item, read_from: str) -> None:
    conn.execute(
        "INSERT INTO correspondence_items(document_id, kind, reference, number, state, subject, reply_chars, read_from, recogniser_version,"
        " recognised_at, numbers, form_date, reply_date, form_date_latest) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(document_id) DO UPDATE SET"
        " kind=excluded.kind, reference=excluded.reference, numbers=excluded.numbers, form_date=excluded.form_date,"
        " reply_date=excluded.reply_date, form_date_latest=excluded.form_date_latest,"
        " number=excluded.number, state=excluded.state, subject=excluded.subject, reply_chars=excluded.reply_chars,"
        " read_from=excluded.read_from, recogniser_version=excluded.recogniser_version, recognised_at=excluded.recognised_at",
        (
            document_id,
            item.kind or "UNKNOWN",
            item.reference,
            item.number,
            item.state,
            item.subject,
            item.reply_chars,
            read_from,
            RECOGNISER_VERSION,
            _now(),
            " ".join(item.numbers),
            item.form_date,
            item.reply_date,
            item.form_date_latest,
        ),
    )
    conn.execute("UPDATE correspondence_items SET signed_by = NULL WHERE document_id = ?", (document_id,))
    correspondence_signature.apply(conn, document_id)  # the stored AI reading of the signature table, when it is current


def _stored_state(conn, document_id: str, item: correspondence.Item) -> correspondence.Item:
    """The item with the state and reply date the store now holds (an engineer-confirmed AI reading of the signature table may have signed it)."""
    row = conn.execute("SELECT state, reply_date FROM correspondence_items WHERE document_id = ?", (document_id,)).fetchone()
    if row is None or row["state"] == item.state:
        return item
    return correspondence.Item(**{**item.__dict__, "state": row["state"], "reply_date": row["reply_date"]})


def on_upload(document_id: str, filename: str) -> None:
    """From the file name, before indexing. Never raises: a fault here never stops an upload."""
    if not enabled():
        return
    item = correspondence.recognise_name(filename)
    if item.kind is None and not item.numbers:
        return
    try:
        with connect() as conn:
            ensure(conn)
            known = conn.execute(
                "SELECT read_from FROM correspondence_items WHERE document_id=?",
                (document_id,),
            ).fetchone()
            if known is None or known["read_from"] == "name":
                _upsert(conn, document_id, item, "name")
    except Exception as exc:  # noqa: BLE001 - logged by type only; a fault here never fails an upload
        log.warning("correspondence: name check not stored (%s)", type(exc).__name__)


def page_texts(conn, document_id: str, limit: int = _MAX_PAGES) -> list[str]:
    """The page text in order: the text layer, or the app's own reading of a scanned page when that is longer."""
    rows = conn.execute(
        "SELECT p.page_no, p.text, o.text AS ocr FROM pages p LEFT JOIN page_ocr o ON o.document_id = p.document_id AND o.page_no = p.page_no"
        " WHERE p.document_id = ? ORDER BY p.page_no LIMIT ?",
        (document_id, limit),
    ).fetchall()
    return [
        (
            r["ocr"]
            if r["ocr"] and len(r["ocr"]) > len(r["text"] or "")
            else (r["text"] or "")
        )
        for r in rows
    ]


def on_indexed(document_id: str) -> None:
    """When a document is ready: recognise it from its pages; register an open TQ / CFC. Never raises into the worker."""
    if not enabled():
        return
    try:
        with connect() as conn:
            ensure(conn)
            row = conn.execute(
                "SELECT filename FROM documents WHERE id=?", (document_id,)
            ).fetchone()
            if row is None:
                return
            first = page_texts(conn, document_id, 1)
            look = correspondence.recognise(row["filename"], first)
            if look.kind is None and not look.numbers:
                return
            pages = page_texts(conn, document_id)
            item = correspondence.recognise(row["filename"], pages)
            _upsert(conn, document_id, item, "pages")
        from . import correspondence_queue

        with connect() as conn:
            item = _stored_state(conn, document_id, item)
        correspondence_queue.register(document_id, item, pages)
        if item.state == "reply_unsigned":
            correspondence_signature.enqueue(document_id)
    except Exception as exc:  # noqa: BLE001 - logged by type only; a fault here never fails the ingestion worker, the document stays ready
        log.warning(
            "correspondence: not recognised after indexing (%s)", type(exc).__name__
        )


_RECHECK: dict = {"running": False, "done": 0, "of": 0}
_RECHECK_LOCK = __import__("threading").Lock()


def recheck_all() -> dict:
    """Recognise every ready document once more (those uploaded before this check existed): on a background line, one at a time,
    never twice at once. Returns the progress {"running", "done", "of"}."""
    import threading

    with _RECHECK_LOCK:
        if _RECHECK["running"]:
            return dict(_RECHECK)
        _RECHECK["running"] = True
    try:
        with connect() as conn:
            ids = [
                r[0]
                for r in conn.execute(
                    "SELECT id FROM documents WHERE status IN ('ready','no_searchable_content') ORDER BY id"
                )
            ]
    except Exception:  # noqa: BLE001 - released for the next try, then raised to the caller
        _RECHECK["running"] = False
        raise
    _RECHECK.update(running=True, done=0, of=len(ids))

    def run() -> None:
        try:
            for doc in ids:
                on_indexed(doc)
                _RECHECK["done"] += 1
        finally:
            _RECHECK["running"] = False

    threading.Thread(target=run, name="correspondence-recheck", daemon=True).start()
    return dict(_RECHECK)


def recheck_progress() -> dict:
    return dict(_RECHECK)


def refresh_states() -> dict:
    """Read the reply state again for every item a page reading stored under an OLDER recogniser (`RECOGNISER_VERSION`): its state and
    reply size and its two dates only, never its identity or the work queue (a query already opened or linked stays as a person sees it). Run once per
    version at start-up, on a background line; the next start finds nothing older. Returns {"read", "changed"} (counts only)."""
    if not enabled():
        return {"read": 0, "changed": 0}
    read = changed = 0
    with connect() as conn:
        ensure(conn)
        rows = conn.execute(
            "SELECT c.document_id, c.state, d.filename FROM correspondence_items c JOIN documents d ON d.id = c.document_id"
            " WHERE c.read_from = 'pages' AND c.recogniser_version <> ?",
            (RECOGNISER_VERSION,),
        ).fetchall()
    for row in rows:
        try:
            with connect() as conn:
                item = correspondence.recognise(
                    row["filename"], page_texts(conn, row["document_id"])
                )
                conn.execute(
                    "UPDATE correspondence_items SET state = ?, reply_chars = ?, form_date = ?, reply_date = ?, form_date_latest = ?, recogniser_version = ?,"
                    " recognised_at = ? WHERE document_id = ?",
                    (
                        item.state,
                        item.reply_chars,
                        item.form_date,
                        item.reply_date,
                        item.form_date_latest,
                        RECOGNISER_VERSION,
                        _now(),
                        row["document_id"],
                    ),
                )
                conn.execute("UPDATE correspondence_items SET signed_by = NULL WHERE document_id = ?", (row["document_id"],))
                correspondence_signature.apply(conn, row["document_id"])
            read += 1
            changed += item.state != row["state"]
        except Exception as exc:  # noqa: BLE001 - one item that cannot be read again keeps its stored state; logged by type only
            log.warning(
                "correspondence: a stored item was not read again (%s)",
                type(exc).__name__,
            )
    if changed:
        log.warning(
            "correspondence: %d of %d stored items read again by %s changed their reply state",
            changed,
            read,
            RECOGNISER_VERSION,
        )
    return {"read": read, "changed": changed}


def refresh_states_in_background() -> None:
    """`refresh_states` on its own line, so a start-up never waits for it. Never raises."""
    import threading

    def run() -> None:
        try:
            refresh_states()
            with connect() as conn:
                correspondence_signature.demote_all(conn)  # the way back: a confirmed form is corr-5 again while the switch is off
            correspondence_signature.enqueue_pending()  # forms with a written reply and no current signature reading
        except Exception as exc:  # noqa: BLE001 - the stored states stay as they were; logged by type only
            log.warning(
                "correspondence: stored items not read again (%s)", type(exc).__name__
            )

    threading.Thread(target=run, name="correspondence-refresh", daemon=True).start()
