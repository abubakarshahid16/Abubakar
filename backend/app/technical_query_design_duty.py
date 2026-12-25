"""WHERE THE CONTRACT PUTS DESIGN RESPONSIBILITY, FOUND FOR EVERY CLAUDE-APP REPLY (owner, 16 Dec 2026: an independent score of the
seven-query benchmark found that where the data source that governs a point is not held, the reply deferred to COMPANY instead of
stating the contractor's responsibility where the contract places it).

Before the connected Claude app writes a reply on its own selection, code searches the HELD contract documents the person may read
(`technical_query_contracts.contract_ids`; read access only narrows) for the passages on the contractor's responsibility for its
design and for checking the data it designs from, with one search for
that duty (`QUERY`) and one for what it checks again about the query's subject (`SUBJECT_QUESTION`; `search.search`, dense and reranked, the evidence lane's relevance floor). The search words are general plus the query's own subject words; no clause number or contract wording is written in
code: whatever the held contract says is found by the search, or nothing is. At most `MAX_PASSAGES` for the first and one for the second are kept as proposed sources of
the query (`technical_queries.store_found`: verbatim on their pages, located at their clause), given to the draft with its other
sources, and named in a line beside the draft (`MARK_START`). The reply prompt (`answer._QUERY_REPLY_LEAD`) tells the AI to use them
where a governing value is not held. Local search only; nothing leaves the machine here; no document text is logged.
"""

from __future__ import annotations

import logging
import re
from typing import Any

log = logging.getLogger(__name__)

#: The start of the line beside the draft (the evidence panel finds it: `technical_query_letter.checks`).
MARK_START = "Design responsibility:"
#: General words of the search (no contract's wording): the contractor's responsibility for its design and for the data it uses.
QUERY = ("Contractor responsibility for the design: the Contractor shall be responsible for the design, for verifying the data, "
         "information and drawings provided, and for any errors, omissions or discrepancies in them")  # fmt: skip
#: One more search, made from the query's own SUBJECT (22 Dec 2026: fixed duty phrases brought the same unrelated pages to every query; a
#: question about the subject itself brought the row that names who checks it). The query's text is left out: it pulls the search away.
SUBJECT_QUESTION = "What must the Contractor confirm or verify again about {subject}?"
#: Its own, stricter floor: an unrelated page still passed the evidence lane's one.
SUBJECT_FLOOR = 1.0
#: A document's own code in a title: it pulled the search to other papers with a like number (measured 22 Dec 2026).
_CODE = re.compile(r"(?<![\w-])(?=[A-Z0-9-]*\d)[A-Z0-9]{1,12}(?:-[A-Z0-9]{1,12}){3,8}(?![\w-])")
MAX_PASSAGES = 2
CANDIDATES = 12


def _topic(subject: str, form_title: str) -> str | None:
    """What the query is about: its subject as the letter shows it; when that is only a number or a file name (half of the live list), the
    title its own form gives it. None when neither says it: the asked text matched any question of a bidder (measured 22 Dec 2026)."""
    from . import technical_query_docx
    from .technical_query_about import a_file_name, only_a_number

    if only_a_number(subject) or a_file_name(subject):
        return form_title or None
    shown = technical_query_docx.letter_subject({"subject": subject})
    says_nothing = only_a_number(shown.replace("Technical query", "").replace("Conflict finding clarification", ""))
    if form_title and (says_nothing or len(shown.split()) < 2):  # nothing, or one word, is left of it
        return form_title
    return None if says_nothing else shown


def find(question: str, subject: str, contracts: list[str], form_title: str = "") -> list[dict[str, Any]]:
    """The best contract passages above the relevance floor, one per page: at most MAX_PASSAGES on design responsibility, and one on what the
    contractor checks again about this query's subject. A search that fails is left out, never the other."""
    from .technical_query_auto import RELEVANCE_FLOOR

    seen: set[tuple[str, Any]] = set()
    out: list[dict[str, Any]] = []
    searches = [(f"{QUERY}. {subject or ''} {question or ''}", MAX_PASSAGES, RELEVANCE_FLOOR)]
    title = " ".join(_CODE.sub(" ", _topic(subject, form_title) or "").split())
    if title:
        searches.append((SUBJECT_QUESTION.format(subject=title), 1, SUBJECT_FLOOR))
    for words, most, floor in searches:
        try:
            out += _search(words, most, floor, contracts, seen)
        except Exception as exc:  # noqa: BLE001 - a help for the reply; logged by its class
            log.info("technical query: one duty not searched (%s)", type(exc).__name__)
    return out


def _search(words: str, most: int, floor: float, contracts: list[str], seen: set) -> list[dict[str, Any]]:
    from . import search

    if not contracts:
        return []
    res = search.search(words[:1200], limit=CANDIDATES, rerank=True, dense=True, allowed_document_ids=frozenset(contracts))
    out: list[dict[str, Any]] = []
    for hit in res.get("hits") or []:
        score = hit.get("rerank_score")
        if score is not None and float(score) < floor:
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
    from .technical_query_contracts import contracts_in_use
    from .technical_query_match import key_terms
    from .technical_query_questions import form_subject

    question = working(item)[0]
    if not question or item.get("status") not in (*PREPARABLE, "awaiting_review"):
        return []
    try:
        hits = find(question, str(item.get("subject") or ""), contracts_in_use(frozenset(str(d) for d in allowed or ())),
                    form_subject(item.get("attachment_context") or []))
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
