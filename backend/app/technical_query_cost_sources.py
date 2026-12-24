"""THE CONTRACT'S CLAUSES ON WHO BEARS DESIGN WORK AND ITS COST, for the look-through of a query (practice round of 24 Dec 2026: six replies left the cost open
because the clauses on checking, completing and developing the earlier design were not among their sources; a search in the query's own words never finds them).

The same few questions are put to the held contract documents the person may read, in plain general words that belong to no contract; the start of the work, which a
notice period counts from, is looked for in the letters. An older copy of a contract part that is held
newer, and the contractor's own proposal, are not asked. The answers do not depend on the query, so they are kept for a while in this process. What is found is a source like every other: the one who decides picks the clause that fits, or none. Local search only; nothing is stored or logged here."""

from __future__ import annotations

import re
import time
from typing import Any

#: Asked of the contract documents, and how many passages each may give.
OF_THE_CONTRACT = (
    "contractor reviews and accepts the front end engineering design as its basis for detailed design, without cost or schedule impact",
    "front end plot plans and equipment layouts are for reference, contractor checks them and develops them further",
    "missing or incomplete design information, who completes it and at whose cost",
    "approval of drawings by company does not release the contractor, who stays responsible for the final design",
    "notice of a conflict between documents within a number of days after the start, more stringent requirement, change order for the extra cost",
    "no change of the work without a signed change order, no extra payment otherwise",
    "the lump sum price is the full payment for all the work",
)
#: Asked of the letters alone: among all papers the contract's own clauses on a start date stand before the letter that gives it.
OF_LETTERS = ("date on which the work started, commencement of the works",)
HITS = 2
KEPT_FOR = 600.0

HEAD = (
    "THE CONTRACT'S CLAUSES ON DESIGN WORK, COST AND NOTICE (searched by code, the same for every query): {refs}. Read each to its end. Tell apart two cases before a point on cost: "
    "the contractor's own checking, completing or developing of the design, and a real difference between papers or something new from COMPANY. Name in the sources of that point the "
    "clause for the case this query is, and what the held papers say of the start of the works when a notice period matters. Leave out those that do not fit."
)
#: The contractor's own proposal, bound into the contract or not: it says what the contractor offers, never who bears a cost.
_PROPOSAL = re.compile(r"proposal", re.IGNORECASE)
_LETTER = re.compile(r"(?<![A-Za-z])letters?(?![A-Za-z])", re.IGNORECASE)
_kept: dict[tuple[frozenset[str], frozenset[str]], tuple[float, list[dict[str, Any]]]] = {}


def scopes(readable: frozenset[str], contracts: frozenset[str]) -> tuple[frozenset[str], frozenset[str]]:
    """(the contract documents to ask: no older copy of one that is held newer, no proposal; the letters, by the kind the app recorded or by their name), of what
    the person may read."""
    from .db import connect
    from .evidence_authority import facts_of
    from .technical_query_revisions import told_older

    ids = sorted(readable)
    with connect() as conn:
        rows = conn.execute(
            "SELECT d.id, d.filename || ' ' || COALESCE(c.title, '') FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id "
            f"WHERE d.id IN ({','.join('?' for _ in ids)})", ids).fetchall()  # fmt: skip
        letters = {d for d, f in facts_of(conn, ids).items() if f.get("correspondence_kind") == "LETTER"}
        old = {r["document_id"] for r in told_older(conn, [{"document_id": d} for d in sorted(contracts)], readable) if r.get("revision_note")}
    offers = {r[0] for r in rows if _PROPOSAL.search(r[1])}
    return (contracts & readable) - old - offers, frozenset(r[0] for r in rows if r[0] in letters or _LETTER.search(r[1]))


def passages(run: Any, contracts: frozenset[str]) -> list[dict[str, Any]]:
    """The passages that answer those questions, each once, by the look-through's own search (`agentic_rag.Loop._search`) and inside what it may read."""
    readable = frozenset(run.readable)
    key = (contracts, readable)
    kept = _kept.get(key)
    if kept and time.monotonic() - kept[0] < KEPT_FOR:
        return kept[1]
    papers, letters = scopes(readable, contracts)
    found: dict[str, dict[str, Any]] = {}
    for asked, within in [*((q, papers) for q in OF_THE_CONTRACT), *((q, letters) for q in OF_LETTERS)]:
        for hit in run._search(asked, within)[:HITS]:
            found.setdefault(str(hit.get("chunk_id") or (hit.get("document_id"), hit.get("page_start"), hit["text"][:200])), hit)
    if len(_kept) > 20:
        _kept.clear()
    _kept[key] = (time.monotonic(), list(found.values()))
    return _kept[key][1]
