"""THE BOOKS A REVIEW IS NOT GIVEN though the library holds them: a company standard waiting for an administrator's confirmation, and any
document marked as replaced. No new review chooses one; a paper that cites one is told so, and it is never called "not held".

Which reader hears the reason: one who may open the book (`shown_kept_out`, `plan_kept_out`). A run stores only neutral words.
"""

from __future__ import annotations

import re

from openpyxl.styles import Font

from app import document_copies, evidence_authority, merged_state
from app.db import dicts_at_once

from . import library as L
from .citations import _starts_with_identifier


def named_books(conn, exclude: frozenset[str] = frozenset()) -> list[dict]:
    """The held documents whose NAMES are read in a paper: the books of `library.library`, and those kept out of new reviews. A paper that
    cites a book waiting for confirmation is still told so; without its name here the citation would not be seen at all."""
    exclude = exclude | merged_state.never_books(conn)  # attachments, split files
    rows = dicts_at_once(
        conn,
        """SELECT d.id AS id, d.filename AS filename, d.page_count AS page_count, c.document_number AS document_number,
                  c.document_role AS document_role, c.discipline_canonical AS committee, c.title AS title
           FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id
           WHERE COALESCE(c.document_role, '') <> ?""",
        (L.SUBMITTAL_ROLE,),
    )
    return [r for r in rows if r["id"] not in exclude]


#: Why a document the library holds serves no new review (`kept_out`).
WAITING = "in the library, waiting for confirmation"
REPLACED = "in the library, but marked as replaced"
COPY = "in the library twice: the review uses the other file"
GUIDANCE = "in the library: a best practice, guidance and not a rule"
#: The same said to a reader who may not open the book, and in what a run stores for every reader.
NOT_AVAILABLE = "not available to this review"


def kept_out(conn) -> dict[str, str]:
    """{document id: why} of the documents no new review may choose: a company standard a non-administrator uploaded and no
    administrator confirmed (#620, the one rule `company_standard_confirm.held_clause`), any document marked as replaced, a best practice
    (`evidence_authority.guidance_ids`), and a copy of a paper that is used (`document_copies.aside`). The same rules as the submittal check's own list (`standards.selectable_standard_ids`)."""
    from app.company_standard_confirm import held_clause

    held, params = held_clause("c.document_id")
    rows = conn.execute(
        f"""SELECT c.document_id AS id, c.superseded_by AS later FROM document_classification c
            WHERE c.superseded_by IS NOT NULL OR (c.document_role = ? AND {held})""",
        [L.STANDARD_ROLE, *params],
    ).fetchall()
    out = {r["id"]: REPLACED if r["later"] else WAITING for r in rows}
    guidance = dict.fromkeys(evidence_authority.guidance_ids(conn), GUIDANCE)
    return {**out, **guidance, **dict.fromkeys(document_copies.aside(conn), COPY)}


def _kept_out_books(conn, paper_id: str) -> tuple[list[dict], dict[str, str]]:
    """(the kept-out books that can be named, those waiting first, {id: why})."""
    out_of_use = kept_out(conn)
    if not out_of_use:
        return [], {}
    books = [
        e
        for e in named_books(conn, frozenset({str(paper_id)}))
        if e["id"] in out_of_use
    ]
    return sorted(books, key=lambda e: out_of_use[e["id"]] != WAITING), out_of_use


def _named_by(books: list[dict], out_of_use: dict[str, str], name) -> dict | None:
    """The kept-out book `name` names; a waiting copy counts before a replaced one."""
    from .cited_papers import _names, norm

    name = str(name or "")
    waiting = [e for e in books if out_of_use[e["id"]] == WAITING]
    found = L.resolve(waiting, name) or L.resolve(books, name)
    if found is not None or not norm(name):
        return found
    # its whole title or file name (`cited_papers.Held`'s rule), or its number with more words; several copies are all kept out
    return next((e for e in books if norm(name) in _names(e["title"], e["filename"]) or _starts_with_identifier(name, L.identifier_of(e))), None)  # fmt: skip


def is_kept_out(row) -> bool:
    """Is this row of a "not held" list a book the library holds and keeps out (`say_kept_out`)?"""
    return isinstance(row, dict) and str(row.get("why") or "").endswith(NOT_AVAILABLE)


def say_kept_out(conn, paper_id: str, not_held: list[dict]) -> list[dict]:
    """The rows "not held" as a run stores them, corrected where the library does hold the named book and keeps it out: such a book is
    never called "not held". ONLY the neutral words are stored: no id and no reason, for a run is read by people who may not open the
    book, its access gate reads every id a run holds as a book it used, and so does the delete (`readable_refs`, `sealed_delete`)."""
    books, out_of_use = _kept_out_books(conn, paper_id) if not_held else ([], {})
    if not books:
        return not_held
    done = []
    for row in not_held:
        if _named_by(books, out_of_use, row.get("name")) is not None:
            row = {**row, "why": _neutral(row)}
        done.append(row)
    return done


def _neutral(row: dict) -> str:
    why = re.sub(r"; not held$", "", str(row.get("why") or "")).strip()
    return f"{why}; {NOT_AVAILABLE}" if why else NOT_AVAILABLE


def plan_kept_out(conn, paper_id: str, not_held: list[dict], allowed) -> tuple[list[dict], int]:  # fmt: skip
    """(the plan's rows, how many more books are counted only): a kept-out book the caller may open carries its `reason`; one they may
    not open is counted with the other unreadable books, never named (rule 5), as it was before books were kept out."""
    books, out_of_use = _kept_out_books(conn, paper_id) if not_held else ([], {})
    if not books:
        return not_held, 0
    rows, hidden = [], 0
    for row in not_held:
        name = row.get("name")
        mine = _named_by([e for e in books if e["id"] in allowed], out_of_use, name)
        if mine is not None:
            row = {**row, "why": _neutral(row), "reason": out_of_use[mine["id"]]}
        elif _named_by(books, out_of_use, name) is not None:
            hidden += 1
            continue
        rows.append(row)
    return rows, hidden


def shown_kept_out(conn, paper_id: str, rows: list[dict], may_read) -> list[dict]:
    """A run's kept-out rows (`is_kept_out`) for one reader: {name, why, reason}. The reason is looked up now, by name, among the kept-out
    books this reader may open; None for a book they may not open, and for one that is no longer kept out."""
    rows = [r for r in rows if is_kept_out(r)]
    if not rows:
        return []
    books, out_of_use = _kept_out_books(conn, paper_id)
    books = [e for e in books if may_read(e["id"])]
    out = []
    for row in rows:
        found = _named_by(books, out_of_use, row.get("name"))
        out.append({"name": str(row.get("name") or ""), "why": str(row.get("why") or ""), "reason": out_of_use[found["id"]] if found else None})  # fmt: skip
    return out


def usable(conn, allowed_books) -> frozenset[str]:
    """The books a run may use now: a plan made before a book was replaced, or before it was held for confirmation, never brings it in."""
    return frozenset(allowed_books) - set(kept_out(conn))


def rests_on(conn, saved: dict) -> bool:
    """Does a saved checklist rest on a book now kept out? It is then built again without it."""
    return bool(set(L.saved_books(saved)) & set(kept_out(conn)))


def sheet_part(ws, row: int, model: dict, put) -> int:
    """The section of the sheet on these books, and the next row. No reason: the file is read by people who may not open the book."""
    kept = model.get("books_kept_out") or []
    if not kept:
        return row
    put(ws, row + 1, 1, "Rule books not available to this review").font = Font(
        bold=True
    )
    row += 2
    for b in kept:
        put(ws, row, 1, b["name"])
        put(ws, row, 2, b["why"])
        row += 1
    return row
