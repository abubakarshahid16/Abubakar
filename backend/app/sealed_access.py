"""SEALED REVIEW RECORDS: what a document delete does to the general reviews that rest on it, and who may read a sealed one.

Owner decision of 16 Dec 2026 (DOCUMENT-DELETION-RETENTION-DESIGN, approved in session chat): signed engineering review records are
never erased automatically; audit history stays; text from a deleted document is not readable by people who should not see it.

WHEN A DOCUMENT IS DELETED (inside the delete's own transaction, `api/documents.delete_document`):
  * a general review OF THAT PAPER that is signed or issued is SEALED: kept byte for byte (the issued file and `team_sha256` are
    never touched), with one `record_seals` row naming the delete's audit row;
  * a general review of that paper that is NOT signed has its text ERASED IN PLACE (`document_refs.AIM_COLUMNS`, its
    ERASED_ON_DELETE columns): ids, counts and dates stay;
  * a general review RESTING ON THAT DOCUMENT as a rule book (a line, an issue, its book list, its references, or the saved checklist
    it reused) is SEALED, signed or not: the run says "re-review needed";
  * a saved checklist naming that book is RETIRED (`current = 0`, `retired_at`): it is never reused.

WHO MAY READ A SEALED RUN: ONE function, `may_read(scope, run_id)` -> "full" | "frame". "full" needs the admin capability, or the
engineer who signed it (`aim_signoffs.signed_by`) when they may also open the paper and every document the run used
(`readable_refs.run_hidden`: a deleted document counts as hidden for a narrow caller); and the run not purged. Everyone else, and
every machine reader (chat, the learner, Claude through the API or MCP, a later review), gets the FRAME only (`frame`): ids, counts,
dates, the review code, the checksums and "source deleted on <date>". Every "full" read writes ONE `audit_events` row
`sealed.read` (ids only), once per request (`main.unreadable_book_gate`). A sealed run is read only: no decision or sign-off is
written on it.

NO PURGE. Removing a sealed record needs the owner's approved list (ids, dates, counts), a verified backup and one audit row; that
is not built: `purge` refuses every call.
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
from contextvars import ContextVar
from datetime import UTC, datetime


def connect():
    """The app's connection, imported only when no connection is handed in: the MCP server passes its own read-only one and never
    loads the app's settings to answer a step (`scripts/mcp_review_server.py`)."""
    from .db import connect as app_connect

    return app_connect()


FULL = "full"
FRAME = "frame"

PAPER = "paper"
BOOK = "book"

#: What a sealed run says where its content would stand. Counts and dates only.
SEALED_LINE = "This review record is sealed: a document it rests on was deleted on {day}. Only an administrator can open it."
REREVIEW_LINE = "A rule book this review used was deleted on {day}: re-review needed."
SOURCE_DELETED = "source deleted on {day}"
#: The delete confirmation's sentence (owner, 16 Dec 2026, risk 2 of the design).
CONFIRM_LINE = (
    "{cleared} unsigned review(s) will be cleared, {sealed} signed review(s) sealed"
)
CONFIRM_BOOK = ", {n} review(s) that used it as a rule book sealed (re-review needed)"
PURGE_REFUSED = (
    "A purge of sealed review records needs the owner's approved list, a verified backup and one audit row. "
    "It is not built: nothing was removed."
)
AUDIT_ACTION = "sealed.read"


class Refused(RuntimeError):
    """A call this module will not carry out (a purge)."""


class _Machine:
    """A reader that is not a person (chat, the learner, Claude through the API or MCP, a later review, a list): never "full"."""

    user_id = None
    unrestricted = False
    is_admin = False
    allowed_document_ids = frozenset()
    query_attachment_ids = frozenset()


#: Pass this to `may_read` from any reader that is not a person's own request for one run.
MACHINE = _Machine()

#: The runs a request was granted "full" for by the path gate (`main.unreadable_book_gate`); `aim_review_view.build` and every
#: reader under the route read a sealed run only when it is in here. None outside a request: nothing is granted.
_GRANTED: ContextVar[frozenset[str] | None] = ContextVar("sealed_granted", default=None)
#: The runs whose full read this request already wrote to the audit log (one row per run per request).
_AUDITED: ContextVar[set | None] = ContextVar("sealed_audited", default=None)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _has(conn, table: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
        is not None
    )


# ------------------------------------------------------------------------------------------------------------------ reading seals


def sealed_ids(conn=None, run_ids=None) -> frozenset[str]:
    """Of `run_ids` (every run when None), the ones that are sealed (purged or not: a purged run shows its frame too)."""
    conn = conn or connect()
    try:
        if run_ids is None:
            return frozenset(
                r[0] for r in conn.execute("SELECT DISTINCT run_id FROM record_seals")
            )
        ids = sorted({str(r) for r in run_ids if r})
        out: set[str] = set()
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            out.update(
                r[0]
                for r in conn.execute(
                    f"SELECT DISTINCT run_id FROM record_seals WHERE run_id IN ({marks})",
                    chunk,
                )
            )
        return frozenset(out)
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return frozenset()  # a database made before seals holds none
        raise


def exclude(conn, alias: str = "r") -> str:
    """` AND <alias>.id NOT IN (the sealed runs)` for a reader's WHERE over `review_runs`; "" on a database with no seal table."""
    return (
        f" AND {alias}.id NOT IN (SELECT run_id FROM record_seals)"
        if _has(conn, "record_seals")
        else ""
    )


def is_sealed(conn, run_id: str) -> bool:
    return bool(run_id) and run_id in sealed_ids(conn, [run_id])


def seals_of(conn, run_id: str) -> list[dict]:
    try:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT id, run_id, cause_document_id, cause, sealed_at, delete_audit_id, purged_at FROM record_seals"
                " WHERE run_id = ? ORDER BY id",
                (run_id,),
            )
        ]
    except sqlite3.OperationalError:
        return []


def _signers(conn, run_id: str) -> set[str]:
    if not _has(conn, "aim_signoffs"):
        return set()
    return {
        str(r[0])
        for r in conn.execute(
            "SELECT signed_by FROM aim_signoffs WHERE run_id = ?", (run_id,)
        )
    }


def _paper(conn, run_id: str) -> str | None:
    if not _has(conn, "aim_runs"):
        return None
    row = conn.execute(
        "SELECT paper_document_id FROM aim_runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    return row[0] if row else None


# ------------------------------------------------------------------------------------------------------------ THE access function


def may_read(scope, run_id: str, conn=None, *, audit: bool = True) -> str:
    """THE ONE ACCESS RULE for a review run's text: "full" or "frame". A run that is not sealed: "full" (the run-level gate of
    `readable_refs` stays the rule for it). A sealed run: "full" only for the admin capability, or for the engineer who signed it
    when they may open the paper and every document the run used (a deleted one counts as not openable), and only while not
    purged; everyone else, and `MACHINE`, gets "frame". A "full" answer writes one `sealed.read` audit row (ids only) per run per
    request, unless `audit` is False."""
    conn = conn or connect()
    if not is_sealed(conn, run_id):
        return FULL
    seals = seals_of(conn, run_id)
    if not seals or any(s["purged_at"] for s in seals):
        return FRAME
    if scope is None or scope is MACHINE:
        return FRAME
    from . import readable_refs

    user = getattr(scope, "user_id", None)
    if getattr(scope, "is_admin", False):
        ok = True
    elif user and str(user) in _signers(conn, run_id):
        paper = _paper(conn, run_id)
        allowed = getattr(scope, "allowed_document_ids", None) or frozenset()
        exists = (
            paper is not None
            and conn.execute(
                "SELECT 1 FROM documents WHERE id = ?", (paper,)
            ).fetchone()
            is not None
        )
        ok = (
            exists
            and paper in allowed
            and not readable_refs.run_hidden(scope, [run_id], conn)
        )
    else:
        ok = False
    if not ok:
        return FRAME
    if audit:
        _audit_full_read(conn, scope, run_id)
    return FULL


def frames(who, run_ids, conn=None) -> frozenset[str]:
    """Of `run_ids`, the ones `who` may see as their frame only (for a list: never audited, never "full" for a machine)."""
    conn = conn or connect()
    sealed = sealed_ids(conn, run_ids)
    return frozenset(r for r in sealed if may_read(who, r, conn, audit=False) == FRAME)


def _audit_full_read(conn, scope, run_id: str) -> None:
    done = _AUDITED.get()
    if done is not None:
        if run_id in done:
            return
        done.add(run_id)
    user = getattr(scope, "user_id", None)
    seals = seals_of(conn, run_id)
    detail = f"run {run_id} seals={','.join(str(s['id']) for s in seals)}"
    with conn:
        conn.execute(
            """INSERT INTO audit_events (at, actor_user_id, actor_username, action, resource_type, resource_id, outcome, detail)
               VALUES (?, ?, ?, ?, 'review_run', ?, 'ok', ?)""",
            (
                _now(),
                user,
                str(user or "unauthenticated")[:200],
                AUDIT_ACTION,
                run_id,
                detail,
            ),
        )


@contextlib.contextmanager
def request_context():
    """One request's audit memory (`main.unreadable_book_gate`): a run read in full is written to the audit log once."""
    token = _AUDITED.set(set())
    try:
        yield
    finally:
        _AUDITED.reset(token)


@contextlib.contextmanager
def granted(run_ids):
    """The runs this request may read in full (the path gate said "full" for each); readers under the route check `closed`."""
    token = _GRANTED.set(frozenset(str(r) for r in run_ids or ()))
    try:
        yield
    finally:
        _GRANTED.reset(token)


def closed(conn, run_id: str) -> bool:
    """True when `run_id` is sealed and this request was not granted it in full: its text must not be read here."""
    if not is_sealed(conn, run_id):
        return False
    return run_id not in (_GRANTED.get() or frozenset())


def open_run(conn, run_id: str) -> str:
    """`run_id` when its text may be read here; raises `aim_review_unbuilt.Sealed` (a NotFinished) for a sealed run this
    request was not granted in full. The page builder and the signed groups ask it before they read a line."""
    from .aim_review_unbuilt import Sealed

    if closed(conn, run_id):
        raise Sealed(frame(conn, run_id)["note"])
    return run_id


#: What a request of a sealed run, or one carrying a deleted document, is refused with (ids only).
SEALED_RUN_WORDS = "review run {run} is a sealed record (a document it rests on was deleted), so nothing of it is sent"
DELETED_WORDS = "{n} of {of} document(s) in this prompt were deleted (ids: {ids}), so nothing is sent"


def claude_stop(run_id: str | None = None, carried_ids=None) -> tuple[str, str] | None:
    """`claude_approved.refusal`'s question (API and the connected Claude app): a request of a SEALED review run, or one
    carrying a document the app's delete recorded, is refused whatever any list says: sealed text never goes to Claude.
    Without arguments it reads the request's own run and carried ids. (code, words) or None."""
    from . import claude_approved
    from .claude_approved import NOT_APPROVED

    run_id = run_id if run_id is not None else claude_approved.review_run()
    carried_ids = carried_ids if carried_ids is not None else claude_approved.carried()
    try:
        conn = connect()
        if run_id and may_read(MACHINE, run_id, conn) == FRAME:
            return NOT_APPROVED, SEALED_RUN_WORDS.format(run=run_id)
        ids = sorted({str(d) for d in carried_ids or () if d})
        if not ids:
            return None
        marks = ",".join("?" * len(ids))
        gone = {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT resource_id FROM audit_events WHERE action = 'document.deleted' "
                f"AND resource_id IN ({marks})",
                ids,
            )
        }
        gone -= {
            r[0]
            for r in conn.execute(
                f"SELECT id FROM documents WHERE id IN ({marks})", ids
            )
        }
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return None  # a bare database: no seal and no recorded delete exist
        raise
    if gone:
        return NOT_APPROVED, DELETED_WORDS.format(
            n=len(gone), of=len(ids), ids=", ".join(sorted(gone))
        )
    return None


# ---------------------------------------------------------------------------------------------------------------------- the frame


def _deleted_on(conn, document_ids) -> str | None:
    ids = sorted({str(d) for d in document_ids if d})
    if not ids:
        return None
    marks = ",".join("?" * len(ids))
    row = conn.execute(
        f"SELECT MIN(at) FROM audit_events WHERE action = 'document.deleted' AND resource_id IN ({marks})",
        ids,
    ).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def frame(conn, run_id: str) -> dict:
    """What anyone who may see the run at all is shown of a sealed run: ids, counts, dates, the review code, the checksums and the
    line. Never a word of its text."""
    seals = seals_of(conn, run_id)
    out: dict = {
        "run_id": run_id,
        "sealed": True,
        "paper_document_id": _paper(conn, run_id),
    }
    if _has(conn, "aim_runs"):
        row = conn.execute(
            "SELECT status, created_at, finished_at FROM aim_runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        if row:
            out |= {
                "status": row["status"],
                "created_at": row["created_at"],
                "finished_at": row["finished_at"],
            }
    if _has(conn, "aim_lines"):
        out["points"] = conn.execute(
            "SELECT COUNT(*) FROM aim_lines WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
    if _has(conn, "aim_signoffs"):
        sign = conn.execute(
            "SELECT signed_at, review_code, team_sha256 FROM aim_signoffs WHERE run_id = ? ORDER BY signed_at DESC, rowid DESC LIMIT 1",
            (run_id,),
        ).fetchone()
        out["signed_at"] = sign["signed_at"] if sign else None
        out["review_code"] = sign["review_code"] if sign else None
        out["team_sha256"] = sign["team_sha256"] if sign else None
    if _has(conn, "aim_issued_copies"):
        out["issued_sha256"] = [
            r[0]
            for r in conn.execute(
                "SELECT sha256 FROM aim_issued_copies WHERE run_id = ? ORDER BY issued_at, rowid",
                (run_id,),
            )
        ]
    day = _deleted_on(conn, [s["cause_document_id"] for s in seals]) or (
        min(s["sealed_at"] for s in seals)[:10] if seals else ""
    )
    out["sealed_at"] = min((s["sealed_at"] for s in seals), default=None)
    out["source_deleted_at"] = day or None
    out["causes"] = sorted({s["cause"] for s in seals})
    out["re_review_needed"] = BOOK in out["causes"]
    out["note"] = SEALED_LINE.format(day=day) + (
        " " + REREVIEW_LINE.format(day=day) if out["re_review_needed"] else ""
    )
    return out


# --------------------------------------------------------------------------------------------------------------- on a delete

#: The app's document id shape (`upload.py`), as a whole word inside stored text.
_WORD = r"(?<![A-Za-z0-9_-]){}(?![A-Za-z0-9_-])"


def _names(text, document_id: str) -> bool:
    return (
        bool(text)
        and re.search(_WORD.format(re.escape(document_id)), str(text)) is not None
    )


def _signed_or_issued(conn, run_ids) -> set[str]:
    out: set[str] = set()
    ids = sorted(set(run_ids))
    for table in ("aim_signoffs", "aim_issued_copies"):
        if not _has(conn, table):
            continue
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            out.update(
                r[0]
                for r in conn.execute(
                    f"SELECT DISTINCT run_id FROM {table} WHERE run_id IN ({marks})",
                    chunk,
                )
            )
    return out


def plan(conn, document_id: str) -> dict:
    """What deleting `document_id` does to the general reviews (read only): {"clear": unsigned runs of the paper, "seal_paper":
    signed or issued runs of the paper, "seal_book": other runs resting on it, "checklists": saved checklists naming it}."""
    empty = {"clear": [], "seal_paper": [], "seal_book": [], "checklists": []}
    if not _has(conn, "aim_runs"):
        return empty
    papers = [
        r[0]
        for r in conn.execute(
            "SELECT run_id FROM aim_runs WHERE paper_document_id = ? ORDER BY run_id",
            (document_id,),
        )
    ]
    signed = _signed_or_issued(conn, papers)
    like = f"%{document_id}%"
    book: set[str] = set()
    for row in conn.execute(
        "SELECT run_id, books_json, not_held_json, unlisted_json, references_json, listed_papers_json FROM aim_runs"
        " WHERE paper_document_id != ? AND (books_json LIKE ? OR not_held_json LIKE ? OR unlisted_json LIKE ?"
        " OR references_json LIKE ? OR listed_papers_json LIKE ?)",
        (document_id, like, like, like, like, like),
    ):
        if any(_names(row[c], document_id) for c in range(1, 6)):
            book.add(row[0])
    if _has(conn, "aim_lines"):
        for row in conn.execute(
            "SELECT DISTINCT run_id, book_document_id, named_books_json FROM aim_lines"
            " WHERE book_document_id = ? OR named_books_json LIKE ?",
            (document_id, like),
        ):
            if row[1] == document_id or _names(row[2], document_id):
                book.add(row[0])
    if _has(conn, "aim_issues"):
        book.update(
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT run_id FROM aim_issues WHERE book_document_id = ?",
                (document_id,),
            )
        )
    checklists: list[tuple[str, str]] = []
    if _has(conn, "aim_checklists"):
        for row in conn.execute(
            "SELECT key, sha256, books_json FROM aim_checklists WHERE books_json LIKE ?",
            (like,),
        ):
            if _names(row[2], document_id):
                checklists.append((row[0], row[1]))
        for (
            key,
            sha,
        ) in (
            checklists
        ):  # a run that reused a checklist written from the book rests on it too
            book.update(
                r[0]
                for r in conn.execute(
                    "SELECT run_id FROM aim_runs WHERE checklist_key = ? AND checklist_sha256 = ?",
                    (key, sha),
                )
            )
    book -= set(papers)
    return {
        "clear": sorted(set(papers) - signed),
        "seal_paper": sorted(signed),
        "seal_book": sorted(book),
        "checklists": sorted(checklists),
    }


def confirm_words(conn, document_id: str) -> tuple[str, dict]:
    """The delete confirmation's sentence and its counts: "N unsigned review(s) will be cleared, M signed review(s) sealed"."""
    p = plan(conn, document_id)
    counts = {
        "reviews_cleared": len(p["clear"]),
        "reviews_sealed": len(p["seal_paper"]),
        "reviews_sealed_rule_book": len(p["seal_book"]),
    }
    words = CONFIRM_LINE.format(
        cleared=counts["reviews_cleared"], sealed=counts["reviews_sealed"]
    )
    if counts["reviews_sealed_rule_book"]:
        words += CONFIRM_BOOK.format(n=counts["reviews_sealed_rule_book"])
    return words + ".", counts


def _erased_json(value):
    """A JSON column's erased form, in the shape its readers expect: an object says it was erased, a list is empty."""
    from .document_refs import ERASED

    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return ERASED
    if isinstance(parsed, dict):
        return json.dumps({"erased": ERASED})
    if isinstance(parsed, list):
        return "[]"
    return json.dumps(ERASED)


def clear_unsigned(conn, run_ids) -> int:
    """The text of each unsigned run of a deleted paper, erased in place (`document_refs.AIM_COLUMNS`, ERASED_ON_DELETE): every
    row stays, with its ids, counts and dates. A column already null stays null. Returns the rows changed. Inside the delete's
    transaction; commits nothing."""
    from .document_refs import ERASED, aim_erased_columns

    changed = 0
    for run_id in run_ids:
        for table in ("aim_runs", "aim_lines", "aim_comment_decisions", "aim_issues"):
            if not _has(conn, table):
                continue
            have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            cols = [c for c in aim_erased_columns(table) if c in have]
            if not cols:
                continue
            for row in conn.execute(
                f"SELECT rowid, {', '.join(cols)} FROM {table} WHERE run_id = ?",
                (run_id,),
            ).fetchall():
                sets = {}
                for c in cols:
                    value = row[c]
                    if value is None:
                        continue
                    sets[c] = _erased_json(value) if c.endswith("_json") else ERASED
                if sets:
                    conn.execute(
                        f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in sets)} WHERE rowid = ?",
                        (*sets.values(), row["rowid"]),
                    )
                    changed += 1
    return changed


def retire_checklists(conn, checklists) -> int:
    """Each saved checklist naming a deleted book: `current = 0` and `retired_at`, so it is never reused. Commits nothing."""
    now = _now()
    n = 0
    for key, sha in checklists:
        n += max(
            conn.execute(
                "UPDATE aim_checklists SET current = 0, retired_at = COALESCE(retired_at, ?)"
                " WHERE key = ? AND sha256 = ?",
                (now, key, sha),
            ).rowcount,
            0,
        )
    return n


def seal(conn, document_id: str, p: dict, delete_audit_id: int | None) -> int:
    """One append-only `record_seals` row per sealed run, naming the delete's audit row. The run's rows (the issued file and
    `team_sha256` included) are not touched. Inside the delete's transaction; commits nothing. Returns the rows written."""
    now = _now()
    rows = [(r, PAPER) for r in p["seal_paper"]] + [(r, BOOK) for r in p["seal_book"]]
    for run_id, cause in rows:
        conn.execute(
            "INSERT INTO record_seals (run_id, cause_document_id, cause, sealed_at, delete_audit_id) VALUES (?,?,?,?,?)",
            (run_id, document_id, cause, now, delete_audit_id),
        )
    return len(rows)


def purge(*_args, **_kwargs):
    """Not built: removing a sealed record needs the owner's approved list (owner, 16 Dec 2026). Every call is refused."""
    raise Refused(PURGE_REFUSED)


# -------------------------------------------------------------------------------------------------------- the readers of aim tables

_PATH = "served only under a run or paper route: the path gate answers the frame (`main.unreadable_book_gate`)"
_BUILD = "reads a run's text through `aim_review_view.build`, which refuses a sealed run outside a request granted in full"
_WORK = "review work or bookkeeping (writes a run, its counts, its sign-off or the delete); serves no caller"
_SCRIPT = "an offline tool the builder runs on a copy; it reads through `aim_review_view.build` or counts only"

#: EVERY module that reads the general review's tables (`aim_runs`, `aim_lines`, `aim_comment_decisions`, `aim_signoffs`,
#: `aim_issued_copies`, `aim_issues`, `aim_checklists`, or the store module), and how a sealed run is kept from it.
#: `tests/test_o14_sealed_records.py` greps backend/app and scripts and fails on a module not listed here; a module listed as
#: calling this module must call it.
READERS: dict[str, str] = {
    "aim_review/__init__": _WORK,
    "aim_review/book_names": _WORK,
    "aim_review/book_owner": _BUILD,
    "aim_review/checklist": _WORK
    + " (builds checklists; a retired one is never current)",
    "aim_review/editor": _WORK,
    "aim_review/engine": _WORK,
    "aim_review/not_compared": _BUILD,
    "aim_review/relations": _BUILD,
    "aim_review/roles": _WORK,
    "aim_review/scope_books": _WORK,
    "aim_review_ai_first": _BUILD,
    "aim_review_book_why": _PATH,
    "aim_review_card": _BUILD,
    "aim_review_completeness": _BUILD,
    "aim_review_contractor": _BUILD,
    "aim_review_decisions": _PATH
    + "; a decision on a sealed run is refused by the gate (read only)",
    "aim_review_editor_pass": _BUILD,
    "aim_review_held_quality": _BUILD,
    "aim_review_history": "paper history: counts through `aim_review_runs.counts_of` (null for a sealed run)",
    "aim_review_issues": _WORK,
    "aim_review_jobs": _WORK,
    "aim_review_learner": "CALLS sealed_access: an earlier sealed review never teaches a later one",
    "aim_review_live": _BUILD,
    "aim_review_local_view": _BUILD,
    "aim_review_merge": _BUILD,
    "aim_review_pages": _PATH,
    "aim_review_runs": "CALLS sealed_access: a sealed run is listed as its frame (no equipment, no counts built)",
    "aim_review_signed_groups": "CALLS sealed_access: refuses a sealed run outside a request granted in full",
    "aim_review_signoff": _PATH
    + "; a sign-off on a sealed run is refused by the gate (read only)",
    "aim_review_store": "storage; its readers are listed here",
    "aim_review_to_confirm": _BUILD,
    "aim_review_view": "CALLS sealed_access: `build` refuses a sealed run outside a request granted in full",
    "aim_round2": _BUILD,
    "api/aim_history": _PATH,
    "api/aim_review": _PATH,
    "chat_db_tools": "CALLS sealed_access: a sealed review answers its frame line only (chat never gets sealed text)",
    "crs_completeness": _BUILD,
    "document_refs": _WORK + " (dispositions, on delete)",
    "export_status": "CALLS sealed_access: the export's latest run leaves general and sealed runs out",
    "finding_query": _WORK + " (leaves general runs out: `aim_review_store.exclude`)",
    "form_reader_run": _WORK,
    "kind_standards": _WORK,
    "main": "CALLS sealed_access: the path gate (`unreadable_book_gate`)",
    "readable_refs": "the run gate; reads ids only",
    "review_engine": _WORK,
    "review_engine_general": _WORK,
    "review_leaving": _WORK + " (the plan: ids and kinds)",
    "review_points_service": _WORK + " (leaves general runs out)",
    "sealed_access": "this module",
    "standards_inventory": _WORK + " (counts of books used)",
    "submittal_review": _WORK + " (leaves general runs out)",
    "scripts/aim_numeric_replay": _SCRIPT,
    "scripts/crs_classes_replay": _SCRIPT,
    "scripts/crs_count_check": _SCRIPT,
    "scripts/ds_compare_replay": _SCRIPT,
    "scripts/mcp_review_server": "CALLS sealed_access: a sealed run's steps and documents are never handed to the Claude app",
    "scripts/nine_record_check": _SCRIPT,
    "scripts/run_crs_editor_pass": _SCRIPT,
    "scripts/verdict_path": _SCRIPT,
}

#: Gates that read no review table themselves but must ask this module (the same test checks each calls it).
GATES: dict[str, str] = {
    "claude_approved": "CALLS sealed_access: a request of a sealed run, or carrying a deleted document, is refused (API and MCP)",
}
