"""THE CLAUSE ABOVE A RULE'S WORDS (8 Dec 2026, first live measurement of the focused review: rows cited a clause label the held
book prints, but not the clause the quoted rule stands under; `verify.clause_in_book` asks only whether the book prints the label
ANYWHERE, and a checklist item's clause is written by the checklist step while code checks only its rule words).

`clause_above` finds the rule's WHOLE words in the held book (every word in order, whitespace, punctuation and case folded, "..."
between parts) and reads the nearest BOUNDARY printed before them. Every line that starts with a number-like token is a boundary,
with no title-word or unit exceptions: a whole number, a dotted number ("4.2", "1.5 times ..."), a letter with a dotted number
("A.3"), "Annex X" / "Appendix X", a clause word with a number, a line holding only a number. Positive evidence only (second review
round of #2196 on the same fault kind: a title-word rule skipped real numbered paragraphs and split headings): the cited clause is
shown only when the nearest boundary's token IS the cited clause or one of its sub-clauses ("4.2" shown over "4.2.1", never over
"4.20"). Anything else hides the clause with a team note (`check`): another number above (a body line, a table, a footer), no
boundary before the words, the words not found whole, a rule quote of fewer than three words. The finding stays. A correct clause
hidden is WEAK; a wrong clause shown is WRONG. Pure code, no model, no write.
"""

from __future__ import annotations

import re

#: The team-note flag of a clause that does not stand above its rule's words.
MISMATCH = "clause label does not stand above the rule's words in the held book: clause not shown"
#: The team-note flag of a clause whose rule's words were not found whole in the held book.
NOT_FOUND = "rule's words not found whole in the held book: clause not shown"
_HEADING = re.compile(
    r"^[ \t]*(?:(?i:annex|appendix)[ \t]+(?P<a>[A-Z])\b"
    r"|(?:(?i:clause|section|sec\.?|paragraph|para\.?|\u00a7)[ \t]*)?(?P<t>(?:\d+|[A-Z])(?:\.\d+)+|\d+))",
    re.MULTILINE,
)
_LEAD = re.compile(
    r"^\s*(?:(?i:clause|section|sec\.?|paragraph|para\.?|annex|appendix|\u00a7)\s*)?"
)
_NUMBER = re.compile(r"^(?:\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)(?![A-Za-z])")


def base(clause: str) -> str:
    """The clause's number ("Clause 4.2.1 (a)" -> "4.2.1", "Annex A" -> "A", "A.3" -> "A.3"), or "" when it has none."""
    found = _NUMBER.match(_LEAD.sub("", str(clause or "").strip(), count=1))
    return found.group(0) if found else ""


def _span(quote: str, text: str) -> int | None:
    """Where the quote's WHOLE words stand on the page (every word, in order, "..." between parts); None when not found whole."""
    parts = [re.findall(r"\w+", p) for p in re.split(r"\.\.\.|…", str(quote or ""))]
    parts = [p for p in parts if p]
    if sum(len(p) for p in parts) < 3:
        return None
    pattern = r"[\s\S]*?".join(r"\W+".join(re.escape(w) for w in p) for p in parts)
    found = re.search(pattern, str(text or ""), re.IGNORECASE)
    return found.start() if found else None


def _headings(text: str, before: int | None = None):
    for m in _HEADING.finditer(text):
        if before is not None and m.start() > before:
            return
        yield m.group("a") or m.group("t")


def _last_heading(text: str, before: int | None = None) -> str | None:
    *_, last = [None, *_headings(text, before)]
    return last


#: `clause_above`'s answer when the rule's words are not found whole in the book.
UNFOUND = ""


def _words(quote: str) -> int:
    return sum(
        len(re.findall(r"\w+", p)) for p in re.split(r"\.\.\.|\u2026", str(quote or ""))
    )


def clause_above(quote: str, pages: dict[int, str]) -> str | None:
    """The boundary token printed nearest before the quote's whole words in the book; `UNFOUND` ("") when the words are not
    found whole or the quote has fewer than three words; None when no boundary stands before the words."""
    if _words(quote) < 3:
        return UNFOUND
    for page in sorted(pages):
        at = _span(quote, pages[page])
        if at is None:
            continue
        got = _last_heading(pages[page], at)
        for p in sorted((n for n in pages if n < page), reverse=True):
            if got is not None:
                break
            got = _last_heading(pages[p])
        return got
    return UNFOUND


def same_branch(a: str, b: str) -> bool:
    """True when one clause holds the other ("4.2" holds "4.2.1"); "5.1" never holds "5.10" or "5.12"."""
    return a == b or a.startswith(b + ".") or b.startswith(a + ".")


def shown(clause: str, above: str | None) -> bool:
    """Proven only when the nearest boundary IS the cited clause or one of its sub-clauses."""
    return bool(above) and (above == clause or above.startswith(clause + "."))


#: The team-note flag of a clause with no numbered line before its rule's words.
NO_BOUNDARY = (
    "no numbered line stands before the rule's words in the held book: clause not shown"
)


def check(line: dict, rule_quote: str, text) -> str | None:
    """Clears the line's clause and notes why unless the nearest boundary above the rule's whole words proves it (`shown`);
    returns the boundary read ("" when the words are not found whole), or None when the clause is shown or nothing applies."""
    book, clause = line.get("book_document_id"), base(line.get("clause") or "")
    if not book or not clause or not rule_quote:
        return None
    above = clause_above(rule_quote, text.pages(str(book)))
    if shown(clause, above):
        return None
    if above is None:
        note = NO_BOUNDARY
    else:
        note = (
            f"{MISMATCH} (the rule's words stand under {above})" if above else NOT_FOUND
        )
    line["clause"] = ""
    line["code"] = "; ".join(x for x in (line.get("code"), note) if x)
    return above
