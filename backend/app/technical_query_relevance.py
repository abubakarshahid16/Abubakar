"""Does a passage the SYSTEM found bear on the technical query's question? Decided by code, before a draft is written from it (goal 17,
independent live read of 16 Dec 2026: the cited passages were mostly unrelated to the question, 6 of 7 and 3 of 4).

Why a second test beside the reranker's floor (`technical_query_auto.RELEVANCE_FLOOR`): the evidence search lists EVERY searched part's
best passage (`technical_query_contracts.fair_share`, so no part is crowded out), and a part with nothing on the subject still has a
best passage, often scored above the floor. Those passages padded the draft's sources to a count, and the AI cited them.

The rule is deliberately LENIENT (measured 26 Nov 2026: a contractor words a question their own way, so "half the key terms" missed 7
of 10 answered questions; `technical_query_match`). A passage bears on the question when it holds:
  - an IDENTIFIER the question or its subject names (a standard or document code, an equipment tag, a dotted clause number), in its
    text or in its source document's name (the question cites that standard or document), or
  - at least TERMS_NEEDED of the question's and subject's key terms (one when they hold two or fewer).
A clause the form itself cites (stored with no reranker score) and a passage an engineer kept are never dropped. When NONE of the
found passages bears on the question by its words (a question worded quite unlike its sources), the reranker's choice stands as before
(`on_topic`): the words cannot tell, so they do not decide. A dropped passage stays listed among the query's found sources for the
engineer; it is only not handed to the draft. Text handling only, on this computer.
"""

from __future__ import annotations

import re
from typing import Any

from .technical_query_match import WORD, key_terms, stem

#: How many of the question's key terms a passage must hold (when it shares no identifier).
TERMS_NEEDED = 2
#: An identifier: a code with letters AND digits ("SAES-X-901", "P-101A", "316L") or a dotted clause number ("7.4.2").
_CODE = re.compile(r"(?<![\w.-])(?=[A-Za-z0-9-]*\d)(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?![\w-])")
_DOTTED = re.compile(r"(?<![\w.])\d+(?:\.\d+)+(?![\w.]*\d)")
#: Units and short words with a digit that say nothing about the subject on their own ("10mm", "2nd").
_NOT_CODE = re.compile(r"^\d+(?:st|nd|rd|th|mm|cm|m|kg|bar|barg|psi|psig|kpa|mpa|c|f|h|hr|hrs|kw|mw|v|kv|a|hz|in|ft|s)$", re.IGNORECASE)


def identifiers(text: str) -> set[str]:
    """The codes and dotted clause numbers of a text, upper case."""
    out = {m.group(0).upper() for m in _CODE.finditer(text or "") if len(m.group(0)) >= 3 and not _NOT_CODE.match(m.group(0))}
    out |= {m.group(0) for m in _DOTTED.finditer(text or "")}
    return out


def terms_of(question: str, subject: str = "") -> list[str]:
    """The key terms of the question and its subject, each once; a plain number is no term here (it matches any page)."""
    return [t for t in key_terms(f"{question}\n{subject}") if not t.isdigit()]


def bears_on(question: str, subject: str, row: dict[str, Any]) -> bool:
    """True when the found passage `row` (an evidence row: `exact_quote`, `locator`, `rank_score`) bears on the question (module note)."""
    if row.get("rank_score") is None:  # a clause the form itself cites, or an earlier reply the request names: never dropped
        return True
    text = f"{row.get('locator') or ''}\n{row.get('exact_quote') or ''}"
    asked = identifiers(f"{question}\n{subject}")
    # a code the question names (a tag, a standard, a clause) in the passage, or in the name of its source document (the question
    # cites that standard or document): enough on its own
    if asked and asked & (identifiers(text) | identifiers(str(row.get("source_name") or ""))):
        return True
    terms = terms_of(question, subject)
    if not terms:  # nothing to judge by: the reranker's floor alone decides, as before
        return True
    held = {stem(w) for w in WORD.findall(text)}
    shared = sum(1 for t in terms if t in held)
    return shared >= min(TERMS_NEEDED, len(terms))


def on_topic(question: str, subject: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The found passages that bear on the question (`bears_on`), in their order; all of them when none does (module note)."""
    kept = [r for r in rows if bears_on(question, subject, r)]
    scored = [r for r in kept if r.get("rank_score") is not None]  # a cited clause alone proves nothing about the searched ones
    return kept if scored else rows
