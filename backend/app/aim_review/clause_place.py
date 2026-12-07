"""A FOCUSED LINE'S CLAUSE COMES ONLY FROM THE RULE RECORD (8 Dec 2026; third review round of #2196 on the same fault kind).

The first live measurement of the focused review found rows citing a clause label the held book prints, but not the clause the
quoted rule stands under. Three rounds of reading the clause from the PAGE TEXT (the heading printed above the rule's words) each
showed a wrong clause on a new layout: body lines starting with a number, annex and whole-number headings, numbered paragraphs
without a title word, split headings, wrapped cross-references, bullets and odd line breaks before a heading, flattened lines.
As REVIEW.md says for values, page text cannot prove which clause a rule belongs to. So page text never proves a clause here.

A clause is shown only from a STRUCTURAL source: the library's stored rule rows (`standard_requirements`, the clause stored at
ingest) of the line's book. The line's rule words must be found, word for word (`verify.quote_in`, never loose), in exactly the
rows of ONE stored clause, and the cited clause must be that clause or its parent or sub-clause (`same_branch`, dot-aware: "5.1"
never holds "5.10"). Anything else (no rule words, a book-only basis, no stored row, a row with no clause, rows of two clauses,
another branch) hides the clause and notes `NOT_CONFIRMED`; the finding stays. A correct clause hidden is WEAK; a wrong clause
shown is WRONG. Read only, no model, no page text.
"""

from __future__ import annotations

import re

#: The team-note flag of a clause the rule record does not confirm.
NOT_CONFIRMED = "clause not confirmed from the rule record"
_LEAD = re.compile(
    r"^\s*(?:(?i:clause|section|sec\.?|paragraph|para\.?|annex|appendix|§)\s*)?"
)
_NUMBER = re.compile(r"^(?:\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)(?![A-Za-z])")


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
        if any(quote_in(rule_quote, str(t or ""), loose=False) for t in (r[1], r[2]))
    }


def confirmed(clause: str, stored: set[str]) -> bool:
    """Proven only by ONE stored clause of the same branch as the cited one."""
    return len(stored) == 1 and same_branch(clause, next(iter(stored)))


def check(line: dict, rule_quote: str, conn) -> bool:
    """Keeps the line's clause only when the rule record confirms it (`confirmed`); otherwise clears it and notes
    `NOT_CONFIRMED`. Returns True when the clause is shown. A line with no clause is left as it is."""
    if not str(line.get("clause") or "").strip():
        return False
    clause = base(line.get("clause") or "")
    book = str(line.get("book_document_id") or "")
    if clause and confirmed(clause, stored_clauses(conn, book, rule_quote)):
        return True
    line["clause"] = ""
    line["code"] = "; ".join(x for x in (line.get("code"), NOT_CONFIRMED) if x)
    return False
