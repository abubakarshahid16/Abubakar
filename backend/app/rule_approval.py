"""A RULE'S APPROVAL STATUS, DISCLOSED (CLAUDE.md, engineering rules: "An applicable rule may be used before an engineer approved
it, with its approval status disclosed"; goal 4: a newly uploaded standard is used in later reviews).

A general-review point that rests on a held rule book (its book id and clause) says, on the team sheet's Source cell, how far that
rule is approved. Decided from RECORDED facts only, never from words:

  * an engineer or the owner approved the rule compiled from this clause (`compiled_rules.status = 'approved'` with `approved_by`)
    -> ENGINEER;
  * two AI readers agreed on the rule's label (`rule_label.state = 'ai_approved'` for a stored requirement of this clause) -> AI_AGREED;
  * the rule was compiled by AI from the book and is held for approval (`compiled_rules.status = 'held'`) -> COMPILED_HELD;
  * anything else (the rule read from the book's own text in the review) -> TEXT_ONLY.

Every status but ENGINEER says "not yet approved by an engineer". Read-only; nothing is written. A missing table means the fact is
not recorded, never that a rule is approved.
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
    ENGINEER: "rule approved by an engineer",
    AI_AGREED: f"rule labelled by two AI readers that agree; {NOT_YET}",
    COMPILED_HELD: f"rule compiled by AI from the rule book, held; {NOT_YET}",
    TEXT_ONLY: f"rule read from the rule book's text in this review; {NOT_YET}",
}


def _tables(conn) -> set[str]:
    return {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def status(conn, book_id: str, clause: str) -> str:
    """The approval status of the rule of `clause` in the rule book `book_id` (one of WORDS' keys)."""
    held = _tables(conn)
    clause = str(clause or "").strip()
    compiled = []
    if "compiled_rules" in held:
        compiled = conn.execute(
            "SELECT status, approved_by FROM compiled_rules WHERE standard_document_id = ? AND clause = ?",
            (str(book_id), clause),
        ).fetchall()
    if any(r[0] == "approved" and r[1] for r in compiled):
        return ENGINEER
    if {"rule_label", "standard_requirements"} <= held:
        agreed = conn.execute(
            "SELECT 1 FROM standard_requirements sr JOIN rule_label rl ON rl.source = 'requirement' AND rl.rule_ref = sr.id"
            " WHERE sr.standard_document_id = ? AND sr.clause = ? AND rl.state = 'ai_approved' LIMIT 1",
            (str(book_id), clause),
        ).fetchone()
        if agreed is not None:
            return AI_AGREED
    if any(r[0] == "held" for r in compiled):
        return COMPILED_HELD
    return TEXT_ONLY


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
