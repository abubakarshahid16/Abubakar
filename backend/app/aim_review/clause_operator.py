"""A held rule's comparison word read from the rule's OWN sentence (Milestone 2, 2 Dec 2026). The verified quote of a held rule may
hold the limit ("3 mm for carbon steel") while its direction sits just before it in the same sentence ("shall not be less than").
Code then reads the direction from that ONE sentence of the book's stored clause, only when it is unambiguous and the AI agrees.
The clause text reaches code on a COPY of the item (`with_clause`): the stored checklist and every prompt are unchanged."""

from __future__ import annotations

import re
import sqlite3
from contextvars import ContextVar

from .checklist import HELD
from .verify import norm

#: Said on a line whose comparison word code read from the rule's own sentence around the verified quote.
CLAUSE_OPERATOR = (
    "code read the comparison from the rule's own sentence around the quote"
)
_SENTENCE_END = re.compile(r"(?<=[.;:])\s+(?=[A-Z(])|\n{2,}")
#: The clause text of the item being decided, set by `steps._compare` for `steps._numbers` (one item at a time, per thread).
CLAUSE: ContextVar[str] = ContextVar("aim_clause_text", default="")
_WAY = {"<=": "<=", "<": "<=", ">=": ">=", ">": ">="}


#: How much of a held clause's stored page is shown around its verified quote (to the judge, and to code's comparison word).
CLAUSE_WINDOW = 900


def clause_context(text, it: dict) -> str:
    """The stored words of a held item's book page around its verified rule quote ("" for any other item)."""
    if it["source"] != HELD or not it.get("book_id"):
        return ""
    page_text = text.page(it["book_id"], int(it.get("page") or 0)) or ""
    flat = re.sub(r"\s+", " ", page_text)
    q = norm(it["rule_quote"])[:40]
    i = norm(flat).find(q) if q else -1
    if i < 0:
        return flat[: 2 * CLAUSE_WINDOW]
    return flat[max(0, i - CLAUSE_WINDOW // 2) : i + CLAUSE_WINDOW]


def with_clauses(items: list[dict], text) -> list[dict]:
    return [with_clause(it, text) for it in items]


def with_clause(it: dict, text) -> dict:
    """A COPY of a held item carrying its clause's stored words (`clause_context`), for code's comparison only."""
    if it.get("source") != HELD or not it.get("rule_quote") or not it.get("book_id"):
        return it
    try:
        return {**it, "_clause_text": clause_context(text, it)}
    except (
        OSError,
        ValueError,
        LookupError,
        sqlite3.Error,
    ):  # a book page that cannot be read: compared as before, without it
        return it


def figures_with_units(text: str) -> set[str]:
    """Each figure followed by a unit or a sign (the app's one number reader, `numparse`): "3 mm", "1.5 bar"."""
    from app import numparse

    out = set()
    for n in numparse.find_numbers(text or ""):
        rest = text[n.end : n.end + 3].lstrip()
        if n.value is not None and rest[:1] and (rest[0].isalpha() or rest[0] in "%°"):
            out.add(numparse.canonical(n))
    return out


def clause_operator(clause_text: str, rule_quote: str, nums: dict | None) -> str | None:
    """The comparison from the ONE sentence of the stored clause that holds the quote, only when that sentence names one comparison
    (`verify.rule_operator`, and `comparators.direction_of` one direction, the same), it AGREES with the AI's operator, and the
    sentence states no other figure with a unit than the quote's own (no second limit nearby). Otherwise None: a Question."""
    from app import comparators

    from .verify import rule_operator

    said = str((nums or {}).get("operator") or "").strip()
    flat, q = re.sub(r"\s+", " ", clause_text or ""), norm(rule_quote)[:40]
    if not said or not flat or not q:
        return None
    sentence = next((x for x in _SENTENCE_END.split(flat) if q in norm(x)), None)
    if sentence is None:
        return None
    op = rule_operator(sentence)
    way = _WAY.get(str(op or ""))
    others = figures_with_units(sentence) - figures_with_units(rule_quote)
    agreed = way is not None and comparators.direction_of(sentence) == way
    return op if agreed and op == said and not others else None


def directed(
    rule: dict, clause_text: str, rule_quote: str, nums: dict | None, notes: list[str]
) -> dict:
    """The rule as read from its verified quote; when that gives no comparison, with the one from its own sentence (`clause_operator`,
    said in the notes). Unchanged otherwise."""
    if rule.get("op"):
        return rule
    op = clause_operator(clause_text, rule_quote, nums)
    if op:
        notes.append(CLAUSE_OPERATOR)
        return {**rule, "op": op}
    return rule
