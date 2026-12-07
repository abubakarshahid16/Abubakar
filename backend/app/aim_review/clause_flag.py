"""THE CLAUSE A LINE CITES, CHECKED BY CODE: kept and flagged, never removed under AI-first output (owner decision of 7 Dec 2026).

  * `keep_clause_if_found` (moved here from `verify.py`, unchanged while the AI-first switch is off): a line's clause is kept only when
    its book prints it (`verify.clause_in_book`); else the clause is blank and the code note says `verify.CLAUSE_NOT_FOUND`. With the
    switch on (CRS_AI_FIRST_ENABLED) the AI's clause STAYS and the same note is the flag: code never rewrites what the AI cited.
  * A NUMBER IN A TABLE OF FIGURES IS NO CLAUSE HEADING (`table_value`; independent reader's marks of a live datasheet CRS, 7 Dec
    2026: a comment cited a dotted "clause" whose only match in the book was a cell of a table of sizes, printed on a line of its own).
    It is such a cell when its line holds the number alone and the nearest non-empty line before or after it is a bare figure too; a
    neighbour of the same branch ("4.2" over "4.2.1": a heading and its first sub-clause) and a page number (a bare whole number on
    the page's first or last non-empty line) never make a table. Used ONLY to FLAG a line (`table_only`), never to change it.

Pure code, no model, no write.
"""

from __future__ import annotations

import re

#: A line that holds one bare figure and nothing else (a sign or comparator before it, a "%" after it allowed).
BARE_FIGURE = re.compile(r"^[ \t]*[-+±<>≤≥~]?\d+(?:[.,]\d+)*[ \t]*%?[ \t]*$")
#: A bare whole number on the first or last non-empty line of a page: its page number, never a figure of a table.
_PAGE_NUMBER = re.compile(r"^[ \t]*\d+[ \t]*$")
#: The flag a line carries when the book prints its clause number only as a figure in a table (`aim_review_ai_first`).
TABLE_ONLY = "the clause number is found in the book only as a figure in a table"


def _ai_first() -> bool:
    from app.config import settings

    return bool(getattr(settings, "crs_ai_first_enabled", False))


def keep_clause_if_found(line: dict, text) -> None:
    """A line's clause is kept only when its book prints it (`verify.clause_in_book`); else the standard stays, the clause is blank
    and the code note says CLAUSE_NOT_FOUND ("not confirmed": never a claim that the book lacks it). With AI-first output on, the
    clause stays and the note is its flag."""
    from .verify import CLAUSE_NOT_FOUND, _whole_notes, clause_in_book

    book = line.get("book_document_id")
    if not book or not line.get("clause"):
        return
    if not clause_in_book(str(line["clause"]), text.pages(str(book))):
        if not _ai_first():
            line["clause"] = ""
        # a line never judged keeps its one note (it is no finding)
        if line.get("code") not in _whole_notes():
            line["code"] = "; ".join(
                x for x in (line.get("code"), CLAUSE_NOT_FOUND) if x
            )


def _line_at(text: str, start: int, end: int) -> tuple[int, int]:
    """[start, end) of the whole line holding text[start:end]."""
    ls = text.rfind("\n", 0, start) + 1
    le = text.find("\n", end)
    return ls, len(text) if le < 0 else le


def _nearest(text: str, ls: int, le: int, step: int) -> tuple[int, int] | None:
    """[start, end) of the nearest non-empty line before (`step` -1) or after (`step` 1) the line [ls, le), the page's number
    skipped (`_PAGE_NUMBER` on the page's first or last non-empty line); None when there is none."""
    while True:
        if step < 0:
            if ls == 0:
                return None
            le = ls - 1
            ls = text.rfind("\n", 0, le) + 1
        else:
            if le >= len(text):
                return None
            ls = le + 1
            le = text.find("\n", ls)
            le = len(text) if le < 0 else le
        line = text[ls:le]
        if not line.strip():
            continue
        edge = not text[:ls].strip() or not text[le:].strip()
        if not (edge and _PAGE_NUMBER.match(line)):
            return ls, le


def _figure_beside(text: str, number: str, span: tuple[int, int] | None) -> bool:
    """The line `span` is a bare figure, and not a clause number of the same branch ("4.2" beside "4.2.1")."""
    if span is None:
        return False
    other = text[span[0] : span[1]].strip()
    branch = other.startswith(number + ".") or number.startswith(other + ".")
    return bool(BARE_FIGURE.match(other)) and not branch


def table_value(text: str, match: re.Match) -> bool:
    """Is this match of a clause number a cell of a table of figures: its line holds the bare number alone, and the nearest
    non-empty line before or after it (`_nearest`) is a bare figure too, not a clause number of its branch (`_figure_beside`)?"""
    ls, le = _line_at(text, match.start(), match.end())
    if not BARE_FIGURE.match(text[ls:le]):
        return False
    number = text[ls:le].strip()
    return any(_figure_beside(text, number, _nearest(text, ls, le, s)) for s in (-1, 1))


def _candidate_pages(conn, book: str, number: str) -> dict[int, str]:
    """The book's pages whose text holds `number` (the stored text; a page with none: its recognised text). `clause_in_book` finds a
    number only on a page that holds it, so no other page can change its answer."""
    import sqlite3

    like = f"%{number}%"
    out = {int(n): t or "" for n, t in conn.execute(
        "SELECT page_no, text FROM pages WHERE document_id = ? AND text LIKE ?", (book, like))}  # fmt: skip
    try:
        rows = conn.execute(
            "SELECT o.page_no, o.text FROM page_ocr o WHERE o.document_id = ? AND o.error IS NULL AND o.text LIKE ? AND NOT "
            "EXISTS (SELECT 1 FROM pages p WHERE p.document_id = o.document_id AND p.page_no = o.page_no AND "
            "TRIM(COALESCE(p.text, '')) <> '')",
            (book, like),
        ).fetchall()
    except (
        sqlite3.Error
    ):  # an old database without the table: the pages table stands alone
        rows = []
    for n, t in rows:
        out.setdefault(int(n), t or "")
    return out


def table_only(conn, book: str, clause: str) -> bool:
    """The book prints `clause` only as a cell of a table of figures: found by the check as it is, not found when a table cell does not
    count. A book with no page holding the number (not held, not read) proves nothing: False."""
    from .verify import _LEAD_WORD, _NUMBER, clause_in_book

    number = _NUMBER.match(_LEAD_WORD.sub("", " ".join(str(clause or "").split())))
    if not book or not number:
        return False
    pages = _candidate_pages(conn, book, number.group(0))
    return clause_in_book(clause, pages) and not clause_in_book(
        clause, pages, table_cells=False
    )
