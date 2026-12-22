"""A RULE'S APPROVAL STATUS, DISCLOSED (CLAUDE.md, engineering rules: "An applicable rule may be used before an engineer approved
it, with its approval status disclosed"; goal 4: a newly uploaded standard is used in later reviews).

A general-review point that rests on a held rule book (its book id and clause) says, on the team sheet's Source cell, how far the
rule IT USED is approved. The general review reads a book either through its labelled rules (`standard_requirements` with a
`rule_label` the two AI readers agreed on: `aim_review.library` / `aim_review.material`) or through the book's own pages. It never
reads `compiled_rules`, so a point never claims a compiled rule (review B of #2316: that would describe a record the review did
not use). Decided from RECORDED facts only, never from words:

  * the clause has a stored requirement whose label two AI readers agreed on (`rule_label.state = 'ai_approved'`) -> AI_AGREED;
  * anything else (the rule read from the book's own pages in the review) -> TEXT_ONLY.

Both say "not yet approved by an engineer": an engineer's approval of a labelled rule is not recorded anywhere the review reads.

`compiled_status` is the separate fact about the standards compiler's own record of a clause (ENGINEER when an engineer approved
the compiled rule, COMPILED_HELD when it is held for approval, None when nothing is compiled), in the same words. It is never put
on a review point while reviews do not read compiled rules. Read-only; nothing is written. A missing table means the fact is not recorded, never that a rule
is approved.
"""

from __future__ import annotations

import logging
import sqlite3

log = logging.getLogger(__name__)

ENGINEER, AI_AGREED, COMPILED_HELD, TEXT_ONLY = (
    "engineer_approved",
    "ai_agreed",
    "compiled_held",
    "text_only",
)
NOT_YET = "not yet approved by an engineer"
WORDS = {
    ENGINEER: "compiled rule approved by an engineer",
    AI_AGREED: f"rule labelled by two AI readers that agree; {NOT_YET}",
    COMPILED_HELD: f"rule compiled by AI from the rule book, held; {NOT_YET}",
    TEXT_ONLY: f"rule read from the rule book's text; no compiled rule used; {NOT_YET}",
}


def _tables(conn) -> set[str]:
    return {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def status(conn, book_id: str, clause: str) -> str:
    """What a review point on `clause` of the rule book `book_id` rests on: AI_AGREED or TEXT_ONLY (never a compiled rule)."""
    held = _tables(conn)
    if {"rule_label", "standard_requirements"} <= held:
        agreed = conn.execute(
            # CROSS JOIN fixes the order: the book's rows first (by its index), then each one's label by primary key. A plain JOIN let
            # SQLite scan every 'requirement' label (tens of thousands) for each clause: 18 ms a clause, a runs list of 12 s.
            "SELECT 1 FROM standard_requirements sr CROSS JOIN rule_label rl ON rl.source = 'requirement' AND rl.rule_ref = sr.id"
            " WHERE sr.standard_document_id = ? AND sr.clause = ? AND rl.state = 'ai_approved' LIMIT 1",
            (str(book_id), str(clause or "").strip()),
        ).fetchone()
        if agreed is not None:
            return AI_AGREED
    return TEXT_ONLY


def compiled_status(conn, book_id: str, clause: str) -> str | None:
    """The standards compiler's record of `clause` in `book_id`: ENGINEER, COMPILED_HELD or None (nothing compiled)."""
    if "compiled_rules" not in _tables(conn):
        return None
    rows = conn.execute(
        "SELECT status, approved_by FROM compiled_rules WHERE standard_document_id = ? AND clause = ?",
        (str(book_id), str(clause or "").strip()),
    ).fetchall()
    if any(r[0] == "approved" and r[1] for r in rows):
        return ENGINEER
    if any(r[0] == "held" for r in rows):
        return COMPILED_HELD
    return None


def label_points(conn, points: list[dict]) -> None:
    """Each point resting on a held rule book gets `rule_approval` (its status words); any other point gets "". In place."""
    seen: dict[tuple[str, str], str] = {}
    for p in points:
        book = str(p.get("book_document_id") or "")
        if not book:
            p["rule_approval"] = ""
            continue
        key = (book, str(p.get("clause") or ""))
        if key not in seen:
            try:
                seen[key] = WORDS[status(conn, *key)]
            except (
                sqlite3.Error
            ) as exc:  # not recorded: said as not yet approved, never as approved
                log.info("rule approval: status not read (%s)", type(exc).__name__)
                seen[key] = WORDS[TEXT_ONLY]
        p["rule_approval"] = seen[key]
