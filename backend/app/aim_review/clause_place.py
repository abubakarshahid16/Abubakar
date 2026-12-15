"""A FOCUSED LINE'S CLAUSE COMES ONLY FROM THE RULE RECORD (8 Dec 2026; third review round of #2196 on the same fault kind).

The first live measurement of the focused review found rows citing a clause label the held book prints, but not the clause the
quoted rule stands under. Three rounds of reading the clause from the PAGE TEXT (the heading printed above the rule's words) each
showed a wrong clause on a new layout: body lines starting with a number, annex and whole-number headings, numbered paragraphs
without a title word, split headings, wrapped cross-references, bullets and odd line breaks before a heading, flattened lines.
As REVIEW.md says for values, page text cannot prove which clause a rule belongs to. So page text never proves a clause here.

A clause is shown only from a STRUCTURAL source: the library's stored rule rows (`standard_requirements`, the clause stored at
ingest) of the line's book. The line's rule words must be found, word for word and as whole words (`verify.quote_in`, never
loose), in exactly the rows of ONE stored clause, and the cited clause must be that clause or its parent (dot-aware: "5.1" never
holds "5.10"); a cited sub-clause of the stored clause is not proven (the store often holds the parent section). Anything else (no rule words, a book-only basis, no stored row, a row with no clause, rows of two clauses,
another branch) hides the clause and notes `NOT_CONFIRMED`; the finding stays. A correct clause hidden is WEAK; a wrong clause
shown is WRONG. Read only, no model, no page text.

A STORED CLAUSE THAT CANNOT BE A CLAUSE IS NOT TRUSTED (8 Dec 2026, two live reviews): some books were stored with a
value stored as the clause ("0.2930711") or with one clause number on the rule rows of dozens of pages. Such a clause is never
confirmed (`untrusted`): it looks like a value (a part after the first of 4 or more digits, or a lone "0." number in a book with
no other "0.N" clause), or the book's current rule rows under it span more than `MAX_PAGES` distinct pages (a top-level clause
with no other clause inside its page range excepted). The line shows no clause and gets the `NOT_CONFIRMED` note; the finding stays.
Stored data is not changed (the ingest is a separate task).
"""

from __future__ import annotations

import re

#: The team-note flag of a clause the rule record does not confirm.
NOT_CONFIRMED = "clause not confirmed from the rule record"
_LEAD = re.compile(
    r"^\s*(?:(?i:clause|section|sec\.?|paragraph|para\.?|annex|appendix|§)\s*)?"
)
_NUMBER = re.compile(r"^(?:\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)(?![A-Za-z])")
#: A stored clause whose current rule rows span more than this many distinct pages of one book is not trusted.
MAX_PAGES = 10


def base(clause: str) -> str:
    """The clause's number ("Clause 4.2.1 (a)" -> "4.2.1", "Annex A" -> "A", "A.3" -> "A.3"), or "" when it has none."""
    found = _NUMBER.match(_LEAD.sub("", str(clause or "").strip(), count=1))
    return found.group(0) if found else ""


def same_branch(a: str, b: str) -> bool:
    """True when one clause holds the other ("4.2" holds "4.2.1"); "5.1" never holds "5.10" or "5.12"."""
    return bool(a and b) and (a == b or a.startswith(b + ".") or b.startswith(a + "."))


def stored_clauses(conn, book: str, rule_quote: str) -> set[str]:
    """The stored clause numbers of the book's current rule rows whose own words hold the rule quote word for word ("" for a
    matching row with no clause)."""
    from .verify import quote_in

    if not (conn and book and rule_quote):
        return set()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(standard_requirements)")}
    if not cols:
        return set()
    live = " AND superseded_at IS NULL" if "superseded_at" in cols else ""
    rows = conn.execute(
        "SELECT clause, source_text, requirement_text FROM standard_requirements WHERE standard_document_id = ?"
        + live,
        (str(book),),
    )
    return {
        base(r[0] or "")
        for r in rows
        if any(
            quote_in(rule_quote, str(t or ""), loose=False)
            and _whole_words(rule_quote, str(t or ""))
            for t in (r[1], r[2])
        )
    }


def confirmed(
    clause: str, stored: set[str], book: dict[str, set[int]] | None = None
) -> bool:
    """Proven only by ONE stored clause that IS the cited clause or a sub-clause of it ("5.3" or "Annex A" over a stored "5.3.2"
    or "A.3"). A cited sub-clause of the stored one is not proven: the store often holds the parent section, and the words may
    stand in a sibling. Never by a clause that cannot be a clause (`untrusted`; `book`: the book's clauses and their pages)."""
    if len(stored) != 1:
        return False
    got = next(iter(stored))
    if untrusted(got, book) or untrusted(clause, book):
        return False
    return bool(clause and got) and (got == clause or got.startswith(clause + "."))


def untrusted(clause: str, book: dict[str, set[int]] | None = None) -> bool:
    """A clause number that cannot be a clause (`book`: {clause: its pages} of the book's current rule rows, when known):
    - a part AFTER the first of 4 or more digits ("5.1234", "0.2930711"; "1107.9" stays);
    - it starts "0." and the book holds no other "0.N" clause (an introduction "0.1" beside "0.2" stays);
    - its rows span more than `MAX_PAGES` distinct pages, unless it is a top-level clause (no dot) and no other clause number
      has a row inside its page range (one long chapter stored under its own number)."""
    c = str(clause or "").strip()
    book = book or {}
    if any(len(p) >= 4 and p.isdigit() for p in c.split(".")[1:]):
        return True
    if c.startswith("0.") and not any(k != c and k.startswith("0.") for k in book):
        return True
    pages = book.get(c) or set()
    if len(pages) <= MAX_PAGES:
        return False
    if "." in c:
        return True
    low, high = min(pages), max(pages)
    return any(k != c and any(low <= p <= high for p in ps) for k, ps in book.items())


def book_clauses(conn, book: str) -> dict[str, set[int]]:
    """{clause number: the distinct pages of its rows} of the book's current rule rows ({} when none or no store)."""
    if not (conn and book):
        return {}
    cols = {r[1] for r in conn.execute("PRAGMA table_info(standard_requirements)")}
    if "page" not in cols:
        return {}
    live = " AND superseded_at IS NULL" if "superseded_at" in cols else ""
    rows = conn.execute(
        "SELECT clause, page FROM standard_requirements WHERE standard_document_id = ?"
        + live,
        (str(book),),
    )
    out: dict[str, set[int]] = {}
    for clause, page in rows:
        key = base(clause or "")
        if key:
            out.setdefault(key, set()).update([page] if page is not None else [])
    return out


def _whole_words(quote: str, text: str) -> bool:
    """The quote's words stand as whole words, in order ("..." between parts): "5 mm" never matches inside "15 mm"."""
    parts = [
        re.findall(r"\w+", p) for p in re.split(r"\.\.\.|\u2026", str(quote or ""))
    ]
    parts = [p for p in parts if p]
    if not parts:
        return False
    body = r"[\s\S]*?".join(r"\W+".join(re.escape(w) for w in p) for p in parts)
    return (
        re.search(r"(?<!\w)" + body + r"(?!\w)", str(text or ""), re.IGNORECASE)
        is not None
    )


def check(line: dict, rule_quote: str, conn) -> bool:
    """Keeps the line's clause only when the rule record confirms it (`confirmed`); otherwise clears it and notes
    `NOT_CONFIRMED`. Returns True when the clause is shown. A line with no clause is left as it is."""
    if not str(line.get("clause") or "").strip():
        return False
    clause = base(line.get("clause") or "")
    book = str(line.get("book_document_id") or "")
    stored = stored_clauses(conn, book, rule_quote)
    if clause and confirmed(
        clause, stored, book_clauses(conn, book) if stored else None
    ):
        return True
    line["clause"] = ""
    line["code"] = "; ".join(x for x in (line.get("code"), NOT_CONFIRMED) if x)
    return False
