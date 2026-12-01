"""WHAT IN AN UNQUOTED SENTENCE IS A CHECKABLE FACT (blind CFC benchmark, 1 Dec 2026: a Claude query reply lost 8 of its 16 points and
started mid-list, another 5 of 6, because the page check counted these as "a figure, code or abbreviation with no quoted source").
Exactly three things are set aside, each as narrowly as possible:
  * a HEADING line that is nothing but an item label, optionally with a subject in brackets that holds no figure or code:
    "**Item 2 (line sizing)**", "Items 1, 3 and 4:", "Request No. 3" (the reply's own structure, never a sentence after it);
  * a contract party's role word, as a whole word in capitals: COMPANY, CONTRACTOR, LICENSOR ... (a query reply speaks for COMPANY);
  * a DOCUMENT-NUMBER-shaped identifier the question itself names (several hyphen-separated parts with a run of at least three
    digits, e.g. a drawing or query number) when the sentence says that very document is missing: "X is not found / not mentioned /
    not in the sources", "the documents do not mention X" (never "X does not include ...", a claim about what X says).
Everything else stays checkable exactly as before: a value, a unit, a clause number, a grade, a standard, a code, a plain number or an
acronym in an unquoted sentence still drops it ("set point 5 barg", "Item 2 - 3 sets", "API-610 applies", "SS316L" all stay facts).
The quote check of cited claims is not touched.
"""

from __future__ import annotations

import re

_CHECKABLE = re.compile(r"\d|\b[A-Z]{2,}[-/]?\w*")
_HEADING = re.compile(
    r"^[\s>*#\-_]*(?:items?|requests?|questions?)\s+(?:no\.?\s*|#\s*)?\d{1,2}"
    r"(?:\s*(?:,|and|&|to|-|–)\s*\d{1,2})*\s*(?:\((?P<subject>[^()]*)\))?[\s:*_.]*$",
    re.IGNORECASE,
)
ROLE_WORDS = frozenset(
    "COMPANY CONTRACTOR CONTRACTORS LICENSOR LICENSORS SUBCONTRACTOR SUBCONTRACTORS VENDOR VENDORS SUPPLIER SUPPLIERS MANUFACTURER "
    "MANUFACTURERS OWNER ENGINEER PURCHASER SELLER".split()
)
_ROLE = re.compile(r"\b(?:" + "|".join(sorted(ROLE_WORDS)) + r")\b(?:'s|’s)?")
_DOC_NUMBER = re.compile(r"\b[A-Za-z0-9]+(?:-[A-Za-z0-9]+){2,}\b")
_SOURCES = r"(?:sources?|documents?|papers?|library|files?)"
#: "X is not found / not mentioned / not held / not provided / not in the sources": X itself is what is missing (X = the number).
_MISSING_AFTER = re.compile(
    r"^\W*(?:is|are|was|were)?\s*not\s+(?:found|mentioned|held|provided|given|in\s+the\s+(?:\w+\s+)?"
    + _SOURCES
    + r")\b",
    re.IGNORECASE,
)
#: "the sources / the documents provided do not mention / contain X": X is what the sources lack.
_MISSING_BEFORE = re.compile(
    r"\b"
    + _SOURCES
    + r"(?:\s+\w+){0,3}\s+(?:do|does|did)\s+not\s+(?:mention|contain|name|include)\s+(?:the\s+|any\s+)?\W*$",
    re.IGNORECASE,
)


def _doc_numbers(text: str | None) -> frozenset[str]:
    return frozenset(
        m.group(0).casefold()
        for m in _DOC_NUMBER.finditer(text or "")
        if re.search(r"\d{3,}", m.group(0))
    )


def checkable(bare: str, question: str | None = None) -> bool:
    """Does this unquoted sentence state something checkable (a value, unit, clause number, code or abbreviation of a SOURCE)?"""
    heading = _HEADING.match(bare)
    if heading:  # a pure item heading: only its bracketed subject is looked at
        return checkable(heading.group("subject") or "", question)
    text = _ROLE.sub(" ", bare)
    asked = _doc_numbers(question)

    def missing(
        m: re.Match,
    ) -> str:  # set aside only a named document that is itself said to be missing
        said_missing = _MISSING_AFTER.match(text[m.end() :]) or _MISSING_BEFORE.search(
            text[: m.start()]
        )
        return " " if m.group(0).casefold() in asked and said_missing else m.group(0)

    text = _DOC_NUMBER.sub(missing, text)
    return bool(_CHECKABLE.search(text))
