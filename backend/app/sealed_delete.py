"""What a document delete does to the general reviews that rest on it (owner, 16 Dec 2026; `sealed_access` holds who may read).

Called inside the delete's own transaction (`api/documents.delete_document`); commits nothing. `plan` is read only. A review that is
running or queued for the document (its paper, or a book on its list) refuses the delete first (`in_flight`), and a review whose
paper is gone or sealed is never written again (`refuse_write`: the run's end, the editor pass and Round 2).
"""

from __future__ import annotations

import json
import re

from .sealed_access import BOOK, EARLIER, PAPER, _has, _now, connect, is_sealed

#: The delete confirmation's sentence (owner, 16 Dec 2026, risk 2 of the design).
CONFIRM_LINE = (
    "{cleared} unsigned review(s) will be cleared, {sealed} signed review(s) sealed"
)
CONFIRM_BOOK = ", {n} review(s) that used it as a rule book sealed (re-review needed)"
CONFIRM_EARLIER = (
    ", {n} later review(s) that carried its comments: their copies cleared or sealed"
)
IN_FLIGHT_WORDS = "This document is being reviewed now; delete it when the review ends or stop the review first."
WRITE_REFUSED = "review run {run}: its paper was deleted or the run is sealed, so nothing more is written to it"
_ACTIVE = ("queued", "running")


class WriteRefused(RuntimeError):
    """A write to a run whose paper is gone or that is sealed."""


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
    signed or issued runs of the paper, "seal_book": other runs resting on it, "checklists": saved checklists naming it,
    "clear_earlier" / "seal_earlier": unsigned / signed later runs whose Round 2 carried this paper's comments}."""
    empty = {
        "clear": [],
        "seal_paper": [],
        "seal_book": [],
        "checklists": [],
        "clear_earlier": [],
        "seal_earlier": [],
    }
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
    later: set[str] = set()
    if _has(
        conn, "aim_round2_runs"
    ):  # CRS Round 2: later runs that copied this paper's comments as the earlier revision
        later = (
            {
                r[0]
                for r in conn.execute(
                    "SELECT run_id FROM aim_round2_runs WHERE earlier_document_id = ?",
                    (document_id,),
                )
            }
            - set(papers)
            - book
        )
    later_signed = _signed_or_issued(conn, later)
    return {
        "clear": sorted(set(papers) - signed),
        "seal_paper": sorted(signed),
        "seal_book": sorted(book),
        "checklists": sorted(checklists),
        "clear_earlier": sorted(later - later_signed),
        "seal_earlier": sorted(later_signed),
    }


def confirm_words(conn, document_id: str) -> tuple[str, dict]:
    """The delete confirmation's sentence and its counts: "N unsigned review(s) will be cleared, M signed review(s) sealed"."""
    p = plan(conn, document_id)
    counts = {
        "reviews_cleared": len(p["clear"]),
        "reviews_sealed": len(p["seal_paper"]),
        "reviews_sealed_rule_book": len(p["seal_book"]),
        "later_reviews_carrying_its_comments": len(p["clear_earlier"])
        + len(p["seal_earlier"]),
    }
    words = CONFIRM_LINE.format(
        cleared=counts["reviews_cleared"], sealed=counts["reviews_sealed"]
    )
    if counts["reviews_sealed_rule_book"]:
        words += CONFIRM_BOOK.format(n=counts["reviews_sealed_rule_book"])
    if counts["later_reviews_carrying_its_comments"]:
        words += CONFIRM_EARLIER.format(n=counts["later_reviews_carrying_its_comments"])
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


def clear_unsigned(conn, run_ids, tables=None) -> int:
    """The text of each unsigned run of a deleted paper, erased in place (`document_refs.AIM_COLUMNS`, ERASED_ON_DELETE): every
    row stays, with its ids, counts and dates. A column already null stays null. Every filed table keyed by run is cleared (a
    table filed later is cleared with no change here); `tables` narrows it (a deleted EARLIER revision: Round 2's copies only).
    Returns the rows changed. Inside the delete's transaction; commits nothing."""
    from .document_refs import AIM_COLUMNS, ERASED, aim_erased_columns

    changed = 0
    for run_id in run_ids:
        for table in tables or [t for t in AIM_COLUMNS if aim_erased_columns(t)]:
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
    rows += [(r, EARLIER) for r in p.get("seal_earlier", ())]
    for run_id, cause in rows:
        conn.execute(
            "INSERT INTO record_seals (run_id, cause_document_id, cause, sealed_at, delete_audit_id) VALUES (?,?,?,?,?)",
            (run_id, document_id, cause, now, delete_audit_id),
        )
    return len(rows)


def clear_earlier(conn, run_ids) -> int:
    """A deleted EARLIER revision: the copies of its comments in unsigned later runs' Round 2 rows, erased in place."""
    return clear_unsigned(conn, run_ids, tables=["aim_round2_rows"])


def in_flight(conn, document_id: str) -> list[str]:
    """The general reviews QUEUED or RUNNING that use `document_id`: as their paper, as a book on their list (the books, the
    list shown before the start, a line or an issue), or as the earlier revision of their Round 2. A delete is refused while
    any is (`IN_FLIGHT_WORDS`)."""
    if not _has(conn, "aim_runs"):
        return []
    like = f"%{document_id}%"
    out = set()
    for row in conn.execute(
        "SELECT run_id, paper_document_id, books_json, references_json, listed_papers_json FROM aim_runs WHERE status IN (?, ?)",
        _ACTIVE,
    ):
        if row[1] == document_id or any(_names(row[c], document_id) for c in (2, 3, 4)):
            out.add(row[0])
    for table, column, where in (
        ("review_shown_lists", "documents_json", "documents_json LIKE ?"),
        ("aim_lines", "book_document_id", "book_document_id = ?"),
        ("aim_issues", "book_document_id", "book_document_id = ?"),
        ("aim_round2_runs", "earlier_document_id", "earlier_document_id = ?"),
    ):
        if not _has(conn, table):
            continue
        arg = like if "LIKE" in where else document_id
        for row in conn.execute(
            f"SELECT DISTINCT t.run_id, t.{column} FROM {table} t JOIN aim_runs r ON r.run_id = t.run_id"
            f" WHERE r.status IN (?, ?) AND t.{where}",
            (*_ACTIVE, arg),
        ):
            if row[1] == document_id or _names(row[1], document_id):
                out.add(row[0])
    return sorted(out)


#: The run columns whose values name the documents a run rests on (ids, or JSON holding them).
_NAMING = (
    ("aim_runs", ("paper_document_id", "books_json", "not_held_json", "unlisted_json", "references_json", "listed_papers_json")),
    ("aim_lines", ("book_document_id", "named_books_json")),
    ("aim_issues", ("book_document_id", "source_document_id")),
    ("aim_round2_runs", ("earlier_document_id",)),
)


def _strings(raw) -> set[str]:
    if raw is None:
        return set()
    text = str(raw)
    if text[:1] not in ("[", "{"):
        return {text}
    try:
        stack, out = [json.loads(text)], set()
    except ValueError:
        return {text}
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            out.add(item)
        elif isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return out


def seal_if_rests_on_deleted(conn, run_id: str) -> int:
    """A run that names a document the app's delete removed (a rule book deleted DURING the review: a Local only run, or a book
    the scope step added, that `in_flight` could not see) is SEALED at once, in the caller's transaction (cause "book", naming
    that delete's audit row): it is never stored unsealed. Returns the seal rows written."""
    if not (_has(conn, "audit_events") and _has(conn, "documents") and _has(conn, "record_seals")):
        return 0
    named: set[str] = set()
    for table, columns in _NAMING:
        if not _has(conn, table):
            continue
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        cols = [c for c in columns if c in have]
        if not cols:
            continue
        for row in conn.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE run_id = ?", (run_id,)):
            for value in row:
                named |= _strings(value)
    named.discard("")
    if not named:
        return 0
    ids = sorted(named)
    gone: dict[str, int] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        marks = ",".join("?" * len(chunk))
        for rid, audit_id in conn.execute(
            f"SELECT resource_id, MIN(id) FROM audit_events WHERE action = 'document.deleted' AND resource_id IN ({marks})"
            " GROUP BY resource_id",
            chunk,
        ):
            gone[rid] = audit_id
        for (rid,) in conn.execute(f"SELECT id FROM documents WHERE id IN ({marks})", chunk):
            gone.pop(rid, None)
    already = {r[0] for r in conn.execute("SELECT cause_document_id FROM record_seals WHERE run_id = ?", (run_id,))}
    paper = conn.execute("SELECT paper_document_id FROM aim_runs WHERE run_id = ?", (run_id,)).fetchone()
    now = _now()
    n = 0
    for doc, audit_id in sorted(gone.items()):
        if doc in already:
            continue
        cause = PAPER if paper and paper[0] == doc else BOOK
        conn.execute(
            "INSERT INTO record_seals (run_id, cause_document_id, cause, sealed_at, delete_audit_id) VALUES (?,?,?,?,?)",
            (run_id, doc, cause, now, audit_id),
        )
        n += 1
    return n


def refuse_write(conn, run_id: str) -> None:
    """Belt and braces after `in_flight`: a run that is sealed, or whose paper the app's delete removed (a recorded
    `document.deleted`, the paper no longer in the library), is never written again (its end, the editor pass, Round 2's
    statuses). Raises `WriteRefused`."""
    conn = conn or connect()
    seal_if_rests_on_deleted(conn, run_id)  # a book deleted while the run was working: sealed first, then refused
    if is_sealed(conn, run_id):
        raise WriteRefused(WRITE_REFUSED.format(run=run_id))
    if not all(_has(conn, t) for t in ("aim_runs", "documents", "audit_events")):
        return
    row = conn.execute(
        "SELECT paper_document_id FROM aim_runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    if (
        not row
        or conn.execute("SELECT 1 FROM documents WHERE id = ?", (row[0],)).fetchone()
        is not None
    ):
        return
    deleted = conn.execute(
        "SELECT 1 FROM audit_events WHERE action = 'document.deleted' AND resource_id = ? LIMIT 1",
        (row[0],),
    ).fetchone()
    if deleted is not None:
        raise WriteRefused(WRITE_REFUSED.format(run=run_id))
