"""WHAT IN AN UNQUOTED SENTENCE IS A CHECKABLE FACT (blind CFC benchmark, 1 Dec 2026: a Claude query reply lost 8 of its 16 points and
started mid-list, another 5 of 6, because the page check counted these as "a figure, code or abbreviation with no quoted source"):
  * an item label: "Item 2", "Items 1, 3 and 4", "Request 3", "Question 2" (the reply's own structure, taken from the question);
  * a contract party's role word in capitals: COMPANY, CONTRACTOR, LICENSOR ... (a query reply must speak for COMPANY);
  * an identifier the QUESTION itself contains (a document or query number the contractor named, in a "not found" sentence).
None of these is a fact about a source. Everything else stays checkable exactly as before: a value, a unit, a clause number, a code or
an abbreviation in an unquoted sentence still drops it. The quote check of cited claims is not touched.
"""

from __future__ import annotations

import re

_CHECKABLE = re.compile(r"\d|\b[A-Z]{2,}[-/]?\w*")
_ITEM_LABEL = re.compile(
    r"\b(?:items?|requests?|questions?|queries|points?)\s+\d{1,2}(?:\s*(?:,|and|&|to|-|–)\s*\d{1,2})*\b",
    re.IGNORECASE,
)
ROLE_WORDS = frozenset(
    "COMPANY CONTRACTOR CONTRACTORS LICENSOR LICENSORS SUBCONTRACTOR SUBCONTRACTORS VENDOR VENDORS SUPPLIER SUPPLIERS MANUFACTURER "
    "MANUFACTURERS OWNER ENGINEER PURCHASER SELLER".split()
)
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")


def _from_question(question: str | None) -> frozenset[str]:
    """The document- or query-number-like identifiers the question names (letters AND digits, e.g. a drawing number). Never a plain
    number or a bare acronym: a value the contractor wrote ('19 barg') stays a fact that needs its quote."""
    return frozenset(
        t.casefold()
        for t in _TOKEN.findall(question or "")
        if any(c.isdigit() for c in t) and any(c.isalpha() for c in t) and len(t) >= 6
    )


def checkable(bare: str, question: str | None = None) -> bool:
    """Does this unquoted sentence state something checkable (a value, unit, clause number, code or abbreviation of a SOURCE)?"""
    text = _ITEM_LABEL.sub(" ", bare)
    asked = _from_question(question)
    kept = []
    for token in _TOKEN.findall(text):
        if token in ROLE_WORDS or token.casefold() in asked:
            continue
        kept.append(token)
    return bool(_CHECKABLE.search(" ".join(kept)))
