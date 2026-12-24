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
    "contractor checks and endorses the FEED package and accepts it as the basis for detailed design without any cost and schedule impact",
    "plot plans and equipment layouts prepared during FEED are for reference only, contractor verifies and develops them",
    "missing or incomplete design information, who completes it and at whose cost",
    "approval of drawings by company does not release the contractor, who stays responsible for the final design",
    "contractor notifies company of a conflict within the days after commencement, change order for increased cost, more stringent requirement",
    "contractor does not proceed with changed work without a signed change order, no additional compensation",
    "the lump sum price is the full payment for all the work",
    "edition of codes and standards that applies to the work, those in effect on a date, standards referenced in the FEED package",
)
#: Asked of the letters alone: among all papers the contract's own clauses on a start date stand before the letter that gives it.
OF_LETTERS = ("date on which the work started, commencement of the works",)
HITS = 2
KEPT_FOR = 600.0

HEAD = (
    "THE CONTRACT'S CLAUSES ON DESIGN WORK, COST, NOTICE AND THE EDITION OF STANDARDS (searched by code, the same for every query): {refs}. Read each to its end. Tell apart two cases before a point on cost: "
    "the contractor's own checking, completing or developing of the design, and a real difference between papers or something new from COMPANY. Name in the sources of that point the "
    "clause for the case this query is, and what the held papers say of the start of the works when a notice period matters. When a source says that another edition of it is held, the clause on editions decides: use the edition that applies here and give its date. Leave out those that do not fit."
)
#: The contractor's own offer, bound into the contract or not: it says what the contractor offers, never who bears a cost. Read in the name, or at the head of page 1.
_OFFER = re.compile(r"\b(?:technical|commercial|contractor['\u2019]?s?|bidder['\u2019]?s?)[\s_-]{1,3}(?:proposals?|submittals?)\b", re.IGNORECASE)
HEAD_CHARS = 400
_LETTER = re.compile(r"(?<![A-Za-z])letters?(?![A-Za-z])", re.IGNORECASE)
_kept: dict[tuple[frozenset[str], frozenset[str]], tuple[float, list[dict[str, Any]]]] = {}


LETTERS_HEAD = "WHEN THE WORKS STARTED, from letters held (context, never cited with a number; only for the date that a notice period is counted from):"
LETTER_CHARS = 1500


def letters_text(letters) -> str:
    """What the letters found say, for the one who decides; "" when none was found."""
    return "\n\n".join([LETTERS_HEAD, *(f"({x['name']}, page {x['page']})\n{x['text'][:LETTER_CHARS]}" for x in letters)]) if letters else ""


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
    offers = {r[0] for r in rows if _OFFER.search(r[1].replace('_', ' '))}
    return (contracts & readable) - old - offers, frozenset(r[0] for r in rows if r[0] in letters or _LETTER.search(r[1]))


def _offers(document_id: str) -> bool:
    from . import technical_query_revisions as R
    from .db import connect

    with connect() as conn:
        return R._once(conn, "offer", document_id, lambda texts: bool(texts and _OFFER.search(" ".join(texts[0].split())[:HEAD_CHARS])))


def passages(run: Any, contracts: frozenset[str]) -> list[dict[str, Any]]:
    """The passages that answer those questions, each once, by the look-through's own search (`agentic_rag.Loop._search`) and inside what it may read."""
    readable = frozenset(run.readable)
    key = (contracts, readable)
    kept = _kept.get(key)
    if kept and time.monotonic() - kept[0] < KEPT_FOR:
        return kept[1]
    papers, letters = scopes(readable, contracts)
    found: dict[str, dict[str, Any]] = {}
    offers: dict[str, bool] = {}
    for asked, within in [*((q, papers) for q in OF_THE_CONTRACT), *((q, letters) for q in OF_LETTERS)]:
        hits = run._search(asked, within)
        for doc in {str(h["document_id"]) for h in hits} & contracts - offers.keys():
            offers[doc] = _offers(doc)
        for hit in [h for h in hits if not offers.get(str(h["document_id"]))][:HITS]:
            found.setdefault(str(hit.get("chunk_id") or (hit.get("document_id"), hit.get("page_start"), hit["text"][:200])), hit)
    if len(_kept) > 20:
        _kept.clear()
    _kept[key] = (time.monotonic(), list(found.values()))
    return _kept[key][1]
