"""THE CLAUSE ABOVE A RULE'S WORDS (8 Dec 2026, first live measurement of the focused review: rows cited a clause label the held
book prints, but not the clause the quoted rule stands under; `verify.clause_in_book` asks only whether the book prints the label
ANYWHERE, and a checklist item's clause is written by the checklist step while code checks only its rule words).

`clause_above` finds the rule's words in the held book and reads the nearest clause HEADING printed before them (a dotted number
at the start of a line followed by a word, or a clause word with a number; never a bare whole number, which may be a figure). A
line whose clause is not of the same branch as that heading (neither is the other's parent: "4.2" holds "4.2.1") cites another
clause: on the focused review its clause is not shown and the team note says so with the heading code read (`check`). No heading
read, or the words not found: nothing is proven and nothing changes. Pure code, no model, no write.
"""

from __future__ import annotations

import re

#: The team-note flag of a clause that does not stand above its rule's words.
MISMATCH = "clause label does not stand above the rule's words in the held book: clause not shown"
_HEADING = re.compile(
    r"^[ \t]*(?:(?i:clause|section|sec\.?|paragraph|para\.?|§)[ \t]*(?P<w>\d+(?:\.\d+)*)"
    r"|(?P<d>\d+(?:\.\d+)+)\.?[ \t]+(?=[A-Za-z]))",
    re.MULTILINE,
)
_LEAD = re.compile(r"^\s*(?i:clause|section|sec\.?|paragraph|para\.?|§)\s*")
_NUMBER = re.compile(r"^\d+(?:\.\d+)*")


def base(clause: str) -> str:
    """The clause's number ("Clause 4.2.1 (a)" -> "4.2.1"), or "" when it has none."""
    found = _NUMBER.match(_LEAD.sub("", str(clause or "").strip()))
    return found.group(0) if found else ""


def _start(quote: str, text: str) -> int | None:
    """Where the quote starts on the page: its first words in order, whitespace and case folded; None when not found."""
    words = re.findall(r"\w+", str(quote or ""))[:6]
    if len(words) < 3:
        return None
    found = re.search(r"\W+".join(re.escape(w) for w in words), text, re.IGNORECASE)
    return found.start() if found else None


def _last_heading(text: str, before: int | None = None) -> str | None:
    got = None
    for m in _HEADING.finditer(text):
        if before is not None and m.start() > before:
            break
        got = m.group("w") or m.group("d")
    return got


def clause_above(quote: str, pages: dict[int, str]) -> str | None:
    """The number of the clause heading printed nearest before the quote's words in the book, or None."""
    from .verify import find_page

    page = find_page(quote, pages) if quote else None
    if page is None:
        return None
    at = _start(quote, pages[page])
    if at is None:
        return None
    got = _last_heading(pages[page], at)
    for p in sorted((n for n in pages if n < page), reverse=True):
        if got is not None:
            break
        got = _last_heading(pages[p])
    return got


def same_branch(a: str, b: str) -> bool:
    return a == b or a.startswith(b + ".") or b.startswith(a + ".")


def check(line: dict, rule_quote: str, text) -> str | None:
    """Clears the line's clause and notes `MISMATCH` when the rule's words stand under a clause of another branch; returns the
    heading read, or None (nothing proven, nothing changed)."""
    book, clause = line.get("book_document_id"), base(line.get("clause") or "")
    if not book or not clause or not rule_quote:
        return None
    above = clause_above(rule_quote, text.pages(str(book)))
    if above is None or same_branch(clause, above):
        return None
    line["clause"] = ""
    line["code"] = "; ".join(
        x
        for x in (
            line.get("code"),
            f"{MISMATCH} (the rule's words stand under {above})",
        )
        if x
    )
    return above
