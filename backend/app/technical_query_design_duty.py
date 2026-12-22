"""WHERE THE CONTRACT PUTS DESIGN RESPONSIBILITY, FOUND FOR EVERY CLAUDE-APP REPLY (owner, 16 Dec 2026: an independent score of the
seven-query benchmark found that where the data source that governs a point is not held, the reply deferred to COMPANY instead of
stating the contractor's responsibility where the contract places it).

Before the connected Claude app writes a reply on its own selection, code searches the HELD contract documents the person may read
(`technical_query_contracts.contract_ids`; read access only narrows) for the passages on the contractor's responsibility for its
design and for checking the data it designs from, with one search for
each duty (`QUERY`, `MORE`; `search.search`, dense and reranked, the evidence lane's relevance floor). The search words are general plus the query's own subject words; no clause number or contract wording is written in
code: whatever the held contract says is found by the search, or nothing is. At most `MAX_PASSAGES` for the first duty and two for each other are kept as proposed sources of
the query (`technical_queries.store_found`: verbatim on their pages, located at their clause), given to the draft with its other
sources, and named in a line beside the draft (`MARK_START`). The reply prompt (`answer._QUERY_REPLY_LEAD`) tells the AI to use them
where a governing value is not held. Local search only; nothing leaves the machine here; no document text is logged.
"""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

#: The start of the line beside the draft (the evidence panel finds it: `technical_query_letter.checks`).
MARK_START = "Design responsibility:"
#: General words of the search (no contract's wording): the contractor's responsibility for its design and for the data it uses.
QUERY = ("Contractor responsibility for the design: the Contractor shall be responsible for the design, for verifying the data, "
         "information and drawings provided, and for any errors, omissions or discrepancies in them")  # fmt: skip
#: Two more duties, each its own search (22 Dec 2026: a reply left out that the contractor checks the FEED data again, and who defines
#: what a package supplies, when the look-through did not come across the clause): general words of any EPC contract.
MORE = (
    "Contractor confirms again the design basis and feed data when its work begins and takes later changes of them into its design",
    "Contractor defines and delivers every material, chemical, lubricant, consumable and spare part that its equipment needs",
)
MAX_PASSAGES = 2
CANDIDATES = 12


def find(question: str, subject: str, contracts: list[str]) -> list[dict[str, Any]]:
    """The best contract passages on each duty above the relevance floor: at most MAX_PASSAGES on design responsibility, and for each of
    `MORE` one found by its own words alone (the query's text pulled the search away from the clause, measured 22 Dec 2026) and one found
    with the query's text; one per page. A search that fails is left out, never the others."""
    seen: set[tuple[str, Any]] = set()
    out: list[dict[str, Any]] = []
    about = f". {subject or ''} {question or ''}"
    for words, most in ((QUERY + about, MAX_PASSAGES), *((duty + more, 1) for duty in MORE for more in ("", about))):
        try:
            out += _search(words, most, contracts, seen)
        except Exception as exc:  # noqa: BLE001 - a help for the reply; logged by its class
            log.info("technical query: one duty not searched (%s)", type(exc).__name__)
    return out


def _search(words: str, most: int, contracts: list[str], seen: set) -> list[dict[str, Any]]:
    from . import search
    from .technical_query_auto import RELEVANCE_FLOOR

    if not contracts:
        return []
    res = search.search(words[:1200], limit=CANDIDATES, rerank=True, dense=True, allowed_document_ids=frozenset(contracts))
    out: list[dict[str, Any]] = []
    for hit in res.get("hits") or []:
        score = hit.get("rerank_score")
        if score is not None and float(score) < RELEVANCE_FLOOR:
            continue
        if hit.get("page_start") is None or hit.get("page_end") is None or not str(hit.get("text") or "").strip():
            continue
        where = (str(hit.get("document_id")), hit.get("page_start"))
        if where in seen:
            continue
        seen.add(where)
        out.append(hit)
        if len(out) >= most:
            break
    return out


def prepare(item: dict[str, Any], allowed) -> list[str]:
    """Search and keep the design-responsibility passages as proposed sources of the query; the evidence ids kept ([] when none or when
    it cannot be read: logged by its class, and the reply is still written)."""
    from . import technical_queries
    from .db import connect
    from .technical_query_auto import PREPARABLE, key, working
    from .technical_query_contracts import contract_ids
    from .technical_query_match import key_terms

    question = working(item)[0]
    if not question or item.get("status") not in (*PREPARABLE, "awaiting_review"):
        return []
    try:
        hits = find(question, str(item.get("subject") or ""), contract_ids(frozenset(str(d) for d in allowed or ())))
        kept: list[str] = []
        with connect() as conn:
            for hit in hits:
                stored = technical_queries.store_found(conn, item["id"], hit, terms=key_terms(question), found_for=key(question),
                                                     refresh=False)  # a row already kept for the query stays exactly as it is
                if stored is not None:
                    kept.append(stored["evidence_id"])
        return kept
    except Exception as exc:  # noqa: BLE001 - a help for the reply, never a reason to lose it
        log.info("technical query: design-responsibility passages not found (%s)", type(exc).__name__)
        return []


def with_rows(usable: list[dict[str, Any]], item: dict[str, Any], kept: list[str]) -> list[dict[str, Any]]:
    """The draft's sources with the kept design-responsibility rows added at the end (each once; only rows of this query's evidence as
    read for the person, so read access is the evidence rows' own)."""
    have = {e.get("id") for e in usable}
    extra = [e for e in item.get("evidence") or [] if e.get("id") in kept and e.get("id") not in have
             and e.get("evidence_state") != "rejected" and e.get("supersession_state") != "superseded"]  # an engineer's rejection stands
    return usable + extra


def mark(kept: list[str]) -> str | None:
    if not kept:
        return None
    n = len(kept)
    return f"{MARK_START} {n} contract passage{'s' if n != 1 else ''} on the contractor's responsibilities found by search and given to the AI."
