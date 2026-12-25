"""Search inside one sort of paper: the contract's own papers, or the standards.

Thousands of standards, drawings and data sheets push the contract's own clauses out of a search over the whole library. Measured on the
places that 62 real queries cite (25 Dec 2026): the first search found 40 of 407 contract places over the whole library, and 76 when it
looked at the contract's own papers alone.

What a paper is, is decided in one place (`document_register_list.kinds_among`, the same answer as on Documents), never only by the package
it came in: a contract package also holds drawings and data sheets. This only narrows: every id it gives was in `allowed` before (rule 5).
"""

from __future__ import annotations

from .db import connect, rows_at_once

CONTRACT, STANDARD = "contract", "standard"
CHOICES = (CONTRACT, STANDARD)

#: The papers of the contract package that set requirements: its specifications, plans and procedures, and what has no known kind (searched
#: sooner than lost). Its drawings, data sheets, lists, studies and calculations are searched only without the choice.
_OF_THE_PACKAGE = frozenset(
    {"specification", "procedure", "company", "design", "other"}
)

#: The one description a search tool offers for the choice (an input named `only_in`).
CHOICE = {
    "type": "string",
    "enum": list(CHOICES),
    "description": (
        "Optional. contract: only the contract's own papers (its terms, schedules, scope of work, specifications, plans and procedures; not "
        "its drawings, data sheets, studies and calculations). standard: only the standards, with their standard drawings and forms, and the "
        "company's own procedures. Use it when a search over everything does not show the clause that decides; without it everything is "
        "searched."
    ),
}


def _is(only_in: str, kind: str, role: str | None) -> bool:
    if only_in == STANDARD:
        return role == "COMPANY_STANDARD" or (
            kind in ("standard", "company") and role != "CONTRACT_DOCUMENT"
        )
    return (role != "COMPANY_STANDARD" and kind == "contract") or (
        role == "CONTRACT_DOCUMENT" and kind in _OF_THE_PACKAGE
    )


def ids(allowed: frozenset[str], only_in: object) -> frozenset[str]:
    """The papers of `allowed` (ids the person may read) that this choice searches. No choice, or a word that is no choice: `allowed`."""
    chosen = only_in.strip().lower() if isinstance(only_in, str) else None
    if chosen not in CHOICES:
        return frozenset(allowed)
    from .document_register_list import kinds_among

    roles = dict(
        rows_at_once(
            connect(), "SELECT document_id, document_role FROM document_classification"
        )
    )
    return frozenset(
        i
        for i, kind in kinds_among(allowed, allowed).items()
        if _is(chosen, kind, roles.get(i))
    )
