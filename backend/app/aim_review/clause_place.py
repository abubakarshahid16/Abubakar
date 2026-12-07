"""THE CLAUSE ABOVE A RULE'S WORDS (8 Dec 2026, first live measurement of the focused review: rows cited a clause label the held
book prints, but not the clause the quoted rule stands under; `verify.clause_in_book` asks only whether the book prints the label
ANYWHERE, and a checklist item's clause is written by the checklist step while code checks only its rule words).

`clause_above` finds the rule's WHOLE words in the held book (every word in order, whitespace, punctuation and case folded, "..."
between parts) and reads the nearest clause HEADING printed at the start of a line before them. A heading is: a clause word with a
number; "Annex X" / "Appendix X"; a dotted number ("4.2", "A.3") followed by a title word (a capitalised word that is not a unit or
"times", or an all-capitals word); a whole number followed by a short title line ("6 Testing"). A body line that starts with a
number ("1.5 times the design pressure", "3.2 mm plus ...") is not a heading.

The clause is shown only when it is proven: the heading read is a dotted number of the same branch ("4.2" holds "4.2.1", never
"4.20"), or the heading read is exactly the cited clause. Otherwise (another branch, a whole-number or annex heading above a dotted
clause, or the rule's words not found whole in the book) the clause is not shown and the team note says why (`check`); the finding
stays. A rule quote of fewer than three words, or no heading anywhere before the words: nothing is proven and nothing changes.
Pure code, no model, no write. Wrong clause shown = WRONG; a correct clause hidden = WEAK: every doubt hides.
"""

from __future__ import annotations

import re

#: The team-note flag of a clause that does not stand above its rule's words.
MISMATCH = "clause label does not stand above the rule's words in the held book: clause not shown"
#: The team-note flag of a clause whose rule's words were not found whole in the held book.
NOT_FOUND = "rule's words not found whole in the held book: clause not shown"
_WORD = r"(?i:clause|section|sec\.?|paragraph|para\.?|§)"
_DOTTED = r"(?:\d+|[A-Z])(?:\.\d+)+"
#: Words that may follow a number at the start of a body line but are never a heading's title.
_NOT_TITLE = frozenset(
    {
        "times",
        "bar",
        "barg",
        "bara",
        "psi",
        "psig",
        "psia",
        "kpa",
        "kpag",
        "mpa",
        "mpag",
        "pa",
        "mm",
        "cm",
        "m",
        "km",
        "in",
    }
    | {
        "inch",
        "inches",
        "ft",
        "deg",
        "degc",
        "degf",
        "kg",
        "kgs",
        "lb",
        "lbs",
        "kw",
        "mw",
        "hz",
        "rpm",
        "percent",
    }
)
_HEADING = re.compile(
    rf"^[ \t]*(?:{_WORD}[ \t]*(?P<w>{_DOTTED}|\d+|[A-Z])\b"
    r"|(?i:annex|appendix)[ \t]+(?P<a>[A-Z])\b"
    rf"|(?P<d>{_DOTTED})\.?[ \t]+(?P<dt>[A-Za-z]+)"
    r"|(?P<n>\d+)\.?[ \t]+(?P<nt>[A-Z][A-Za-z]*(?:[ \t,&/-]+[A-Za-z]+){0,6})[ \t]*$)",
    re.MULTILINE,
)
_LEAD = re.compile(
    r"^\s*(?:(?i:clause|section|sec\.?|paragraph|para\.?|annex|appendix|§)\s*)?"
)
_NUMBER = re.compile(r"^(?:\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)(?![A-Za-z])")


def base(clause: str) -> str:
    """The clause's number ("Clause 4.2.1 (a)" -> "4.2.1", "Annex A" -> "A", "A.3" -> "A.3"), or "" when it has none."""
    found = _NUMBER.match(_LEAD.sub("", str(clause or "").strip(), count=1))
    return found.group(0) if found else ""


def _title(word: str) -> bool:
    """A heading's first title word: capitalised (not a unit, not "times") or all capitals of four letters or more."""
    if word.casefold() in _NOT_TITLE:
        return False
    return (word[0].isupper() and len(word) >= 3 and word[1:].islower()) or (
        len(word) >= 4 and word.isupper()
    )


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
        if m.group("w") or m.group("a"):
            yield m.group("w") or m.group("a")
        elif m.group("d") and _title(m.group("dt")):
            yield m.group("d")
        elif m.group("n") and _title(m.group("nt").split()[0].strip(",&/-")):
            yield m.group("n")


def _last_heading(text: str, before: int | None = None) -> str | None:
    *_, last = [None, *_headings(text, before)]
    return last


#: `clause_above`'s answer when the rule's words are not found whole in the book.
UNFOUND = ""


def clause_above(quote: str, pages: dict[int, str]) -> str | None:
    """The clause heading printed nearest before the quote's whole words in the book; `UNFOUND` ("") when the words are not found
    whole; None when nothing is proven (a quote of fewer than three words, or no heading before the words)."""
    if (
        sum(len(re.findall(r"\w+", p)) for p in re.split(r"\.\.\.|…", str(quote or "")))
        < 3
    ):
        return None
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


def shown(clause: str, above: str) -> bool:
    """The clause is proven by the heading read: a dotted heading of the same branch, or exactly the heading read."""
    if clause == above:
        return True
    return "." in above and same_branch(clause, above)


def check(line: dict, rule_quote: str, text) -> str | None:
    """Clears the line's clause and notes why when the heading above the rule's words does not prove it (`shown`) or the words
    are not found whole; returns the heading read ("" when not found), or None (nothing proven, nothing changed)."""
    book, clause = line.get("book_document_id"), base(line.get("clause") or "")
    if not book or not clause or not rule_quote:
        return None
    above = clause_above(rule_quote, text.pages(str(book)))
    if above is None or (above and shown(clause, above)):
        return None
    note = f"{MISMATCH} (the rule's words stand under {above})" if above else NOT_FOUND
    line["clause"] = ""
    line["code"] = "; ".join(x for x in (line.get("code"), note) if x)
    return above
