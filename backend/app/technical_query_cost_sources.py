"""THE CONTRACT'S CLAUSES ON WHO BEARS DESIGN WORK AND ITS COST, for the look-through of a query (practice round of 24 Dec 2026: six replies left the cost open
because the clauses on checking, completing and developing the earlier design were not among their sources; a search in the query's own words never finds them).

The same few questions are put to the held contract documents the person may read, in plain general words that belong to no contract; the start of the work, which a
notice period counts from, is looked for in every readable document. The answers do not depend on the query, so they are kept for a while in this process. What is
found is a source like every other: the one who decides picks the clause that fits, or none. Local search only; nothing is stored or logged here."""

from __future__ import annotations

import re
import time
from typing import Any

#: Asked of the contract documents, and how many passages each may give.
OF_THE_CONTRACT = (
    "contractor verifies and completes the earlier design, effect on cost and time",
    "missing or incomplete design information, who completes it and at whose cost",
    "drawings and layouts are indicative, contractor develops them in detailed design",
    "documents differ, stricter requirement, who bears the additional cost",
    "change order, notice period, work done without an approved change",
)
OF_ALL = ("start date of the works, notice to commence",)
HITS = 2
KEPT_FOR = 600.0

HEAD = (
    "THE CONTRACT'S CLAUSES ON DESIGN WORK, COST AND NOTICE (searched by code, the same for every query): {refs}. Read each to its end. Tell apart two cases before a point on cost: "
    "the contractor's own checking, completing or developing of the design, and a real difference between papers or something new from COMPANY. Name in the sources of that point the "
    "clause for the case this query is, and what the held papers say of the start of the works when a notice period matters. Leave out those that do not fit."
)
_ASKED = re.compile(r"\b(?:conflicts?|discrepanc\w*|contradict\w*|inconsisten\w*|differ(?:s|ences?)?|mismatch\w*|deviat\w*|stricter|strictest|stringent|waivers?|costs?|price|change[ ]orders?|variations?|(?:schedule|time)[ ]impact|(?:extension|impact)[ ](?:of|on)[ ]time)\b", re.IGNORECASE)
_kept: dict[tuple[frozenset[str], frozenset[str]], tuple[float, list[dict[str, Any]]]] = {}


def wanted(question: str) -> bool:
    """The query reports a difference, or speaks of cost, time or a change."""
    return _ASKED.search(question or "") is not None


def passages(run: Any, contracts: frozenset[str]) -> list[dict[str, Any]]:
    """The passages that answer those questions, each once, by the look-through's own search (`agentic_rag.Loop._search`) and inside what it may read."""
    key = (contracts, frozenset(run.readable))
    kept = _kept.get(key)
    if kept and time.monotonic() - kept[0] < KEPT_FOR:
        return kept[1]
    found: dict[str, dict[str, Any]] = {}
    for asked, within in [*((q, contracts) for q in OF_THE_CONTRACT), *((q, frozenset(run.readable)) for q in OF_ALL)]:
        for hit in run._search(asked, within)[:HITS]:
            found.setdefault(str(hit.get("chunk_id") or (hit.get("document_id"), hit.get("page_start"), hit["text"][:200])), hit)
    if len(_kept) > 20:
        _kept.clear()
    _kept[key] = (time.monotonic(), list(found.values()))
    return _kept[key][1]
