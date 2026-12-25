"""Search inside one sort of paper: the contract's own papers, or the standards.

Thousands of standards, drawings and data sheets push the contract's own clauses out of a search over the whole library. Measured on the
places that 62 real queries cite (25 Dec 2026): the first search found 40 of 407 contract places over the whole library, and 76 when it
looked at the contract's own papers alone.

What a paper is, is decided in one place (`document_register_list.kinds_among`, the same answer as on Documents), never by the package it
came in: a contract package also holds drawings and data sheets. This only narrows: every id it gives was in `allowed` before (rule 5).
"""

from __future__ import annotations

CONTRACT, STANDARD = "contract", "standard"

#: What each choice searches, by the kind on Documents. The contract's own papers: the contract, its schedules and its specifications.
KINDS = {
    CONTRACT: frozenset({"contract", "specification"}),
    STANDARD: frozenset({"standard"}),
}

#: The one description a search tool offers for the choice (an input named `only_in`).
CHOICE = {
    "type": "string",
    "enum": list(KINDS),
    "description": (
        "Optional. contract: only the contract's own papers (its terms, schedules, scope of work and specifications). standard: only the "
        "standards. Use it when a search over everything does not show the clause that decides; without it everything is searched."
    ),
}


def ids(allowed: frozenset[str], only_in: object) -> frozenset[str]:
    """The papers of `allowed` (ids the person may read) that this choice searches. No choice, or a word that is no choice: `allowed`."""
    kinds = KINDS.get(only_in.strip().lower()) if isinstance(only_in, str) else None
    if kinds is None:
        return frozenset(allowed)
    from .document_register_list import kinds_among

    return frozenset(
        i for i, kind in kinds_among(allowed, allowed).items() if kind in kinds
    )
