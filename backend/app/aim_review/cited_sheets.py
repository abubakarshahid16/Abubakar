"""WHICH SHEET OF A NUMBERED SET A PAPER NAMES: a company number held in sheets ("-1", "-2" at the end of the file names) is matched with
its sheet, never by the number alone (25 Dec 2026: a paper naming sheet 3 was answered with sheet 1). And where a paper cites a book."""

from __future__ import annotations

import re

from .citations import _number_in
from .library import STANDARD_ROLE, _fold, identifier_of, is_rule_book

#: What a file name puts after the number: a sheet of a numbered set ("-2", "-1A", "-11-02"). A lone "-02" is left as what it mostly is,
#: a revision.
_SHEET = r"[-_](?:\d{1,2}(?:[-_]\d{1,2})+|[1-9]\d?[A-Za-z]?)(?![A-Za-z0-9])"


_AFTER = re.compile(_SHEET)


def _sheet(entry: dict, number: str) -> str:
    """The "-2" the file name puts after `number`, else empty; `identifier_of` leaves it out as if it were a revision."""
    name = entry.get("filename") or ""
    if entry.get("document_number") or name[: len(number)].lower() != number.lower():
        return ""
    found = _AFTER.match(name, len(number))
    return found.group(0) if found else ""


def exactly(lib: list[dict], want: str) -> dict | None:
    """The company standard whose file is called just `want` (folded), else the one whose number with its sheet is `want`: it goes before
    another sheet of the number ("-11-02 Reporting.pdf" before "-11-01 Training.pdf")."""
    books = [e for e in lib if (e.get("document_role") or "") == STANDARD_ROLE]
    stems = (
        e
        for e in books
        if _fold(re.sub(r"\.[A-Za-z0-9]{1,5}$", "", e.get("filename") or "")) == want
    )
    whole = (e for e in books if _fold((n := identifier_of(e)) + _sheet(e, n)) == want)
    return next(stems, None) or next(whole, None)


def numbers_in_sheets(lib: list[dict]) -> frozenset[str]:
    """The numbers (folded) the library holds in sheets."""
    return frozenset(
        _fold(n)
        for e in lib
        if (n := str(identifier_of(e) or "").strip()) and _sheet(e, n)
    )


def named_in(entry: dict, text: str, sheets: frozenset[str]) -> str | None:
    """The number of this held book as `text` names it, whole, or None. For a number held in sheets (`numbers_in_sheets`) the sheet is
    part of it: the sheet named is the sheet found, and the bare number counts only where no sheet follows it in the text (25 Dec 2026:
    a paper naming sheet 3 was answered with sheet 1, and one naming a sheet not held as if it were held)."""
    number = str(identifier_of(entry) or "").strip()
    if not _number_in(number, text):
        return None
    if _fold(number) not in sheets:
        return number
    sheet = _sheet(entry, number)
    if sheet and _number_in(number + sheet, text):
        return number + sheet
    loose = r"[\s\-_./]*".join(map(re.escape, re.findall(r"[A-Za-z0-9]+", number)))
    return (
        number
        if re.search(
            rf"(?<![A-Za-z0-9]){loose}(?![A-Za-z0-9]|{_SHEET})", text, re.IGNORECASE
        )
        else None
    )


def citation_evidence(conn, paper_id: str) -> list[dict]:
    """Read citation names and their exact source lines without a model call."""
    from app import agent_review_standards, standard_ids

    from . import book_names, kept_out_books

    pages, lib = agent_review_standards.read_book(conn, str(paper_id)).pages, kept_out_books.named_books(conn, frozenset({str(paper_id)}))  # fmt: skip
    # a company standard number counts only for a family the library holds (review of update 6a, B1; never a name shape)
    families = frozenset(f for e in lib if is_rule_book(e) and (f := standard_ids.company_family(identifier_of(e))))  # fmt: skip
    held = book_names.held_bodies(lib)  # another number of a readable company family  # fmt: skip
    found = []
    for page, text in sorted(pages.items()):
        cited = standard_ids.find_citations(text, bodies=held) + standard_ids.company_citations(text, families)  # fmt: skip
        for name, start, end in sorted(cited, key=lambda c: c[1]):
            line_start = text.rfind("\n", 0, start) + 1
            line_end = text.find("\n", end)
            quote = text[line_start : line_end if line_end >= 0 else len(text)]
            found.append({"name": name, "page": page, "quote": quote, "verified": True})
    return found
