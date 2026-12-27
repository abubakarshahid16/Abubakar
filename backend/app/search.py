"""Hybrid retrieval: FTS5 + dense vectors, fused with RRF, then reranked.

Design constraints that shaped this:

* It must work with NO vectors at all. A document is answerable seconds after
  upload, long before embedding finishes, so dense retrieval is an upgrade
  rather than a dependency. Every stage degrades to keyword-only cleanly.
* Lexical matching is what gets identifiers right. `API 610`, clause `5.3.2`,
  `ASTM A216 WCB` - embeddings blur these, BM25 does not. Exact identifier
  matches are boosted explicitly rather than hoped for.
* Brute-force cosine over stored vectors, no ANN index. At this scale it is
  both faster and exact, and an approximate index would add a recall question
  nobody has asked for.
"""

from __future__ import annotations

import collections
import contextvars
import copy
import hashlib
import itertools
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from . import acronyms, chunker, document_names
from . import glossary
from . import fts_index
from . import progress
from . import scores
from . import vector_store
from .db import connect, rows_at_once
from .config import settings
from .embedder import Embedder, EmbedderConfig
from .rates import Timer

#: RRF damping. 60 is the value from the original paper and behaves well when
#: one of the two lists is empty, which is the normal case before embedding.
RRF_K = 60

#: How much an exact identifier match is worth, as a fraction of the top RRF
#: score. Deliberately additive rather than multiplicative so it cannot
#: dominate a result that matches nothing else.
#:
#: RRF SCALE ONLY. It orders the pool before reranking and is the ordering
#: when the reranker is unavailable. After reranking it is NOT used: at most
#: 0.5 x 2/61 = 0.016, it was added to cross-encoder scores spanning about
#: -11..+10 and could never change an outcome (retrieval audit R6). On the
#: rerank scale the identifier is carried by `apply_identifier_rerank_boost`
#: and `keep_identifier_match` instead.
IDENTIFIER_BOOST = 0.5

# Decimal values in a table question are lookup keys, not conversational
# filler.  The cross-encoder often prefers the table heading over the row
# containing the requested value, so an exact decimal match gets a small
# categorical boost after reranking.  This is deliberately limited to
# decimals; ordinary clause/standard numbers continue through the existing
# identifier rules.
DECIMAL_TOKEN_BOOST = 2.0

#: Two chunks whose texts share this proportion of tokens are near-duplicates.
DUPLICATE_OVERLAP = 0.85

#: Below this cross-encoder score a passage is not about the question at all.
#:
#: A structural-engineering question retrieved "7.42 Which of the following
#: models do you think would produce very accurate results?" from a
#: differential-equations textbook, on the bare word "models". RRF fuses ranks,
#: so a document's WORST candidates still enter the field when nothing better
#: exists in it, and the reranker then scores them honestly at the bottom - and
#: nothing read that score.
#:
#: SET FROM MEASUREMENT, not from taste. eval/rerank-distribution.json holds
#: the per-query score field for 35 questions (30 answerable, 5 unanswerable)
#: against the test corpus:
#:
#:   correct passage, answerable queries   -8.01 .. 9.67   (min -8.01)
#:   top candidate, unanswerable queries   -9.99 .. -1.41
#:   field minimum, every query           -11.44 .. -4.40
#:
#: The two populations OVERLAP badly at the top end - an unanswerable query's
#: best candidate reached -1.41 and a correct answer sank to -8.01 - so no
#: floor can separate "off topic" from "correct" on score alone, and any floor
#: high enough to catch that -1.41 would refuse a right answer. What the floor
#: CAN do safely is cut the tail that no query ever answers from: -9.5 sits
#: 1.5 points below the worst correct passage ever measured and above the
#: field minimum of every one of the 35 queries, so on this evidence it drops
#: only material the reader was never going to be shown as an answer.
#:
#: It is therefore a NOISE CUT, not a topicality gate. The per-document cap
#: below is what actually stops one off-topic book crowding the field.
RELEVANCE_FLOOR = -9.5

#: How many passages one document may contribute to the returned field.
#:
#: A verbose document contributes candidates in proportion to its length, not
#: its relevance, and the summary layer now reads document by document - so one
#: book supplying eight of ten passages does not merely add noise, it decides
#: what the answer is about.
#:
#: THREE, and only when the field spans more than one document. On a
#: single-document corpus - which is every one of the 35 measured queries -
#: capping would cut a correct answer to tidy nothing, so the cap stands down
#: entirely. This is the same reasoning as MIN_CORPUS_FOR_COMMONNESS in
#: lexical.py: a proportion of a corpus does not transfer to a corpus too small
#: to take proportions of.
MAX_PASSAGES_PER_DOCUMENT = 3

#: When the floor would empty the field, this many top passages are kept
#: anyway and the result is marked low confidence.
#:
#: A FALSE REFUSAL IS THE WORSE DEFECT. A weak answer the reader can see and
#: judge beats "I cannot answer that" on a corpus that contains the answer, and
#: the floor is a measured noise cut, not a verdict. So it can never be the
#: reason a question goes unanswered: it removes passages only while passages
#: remain.
LOW_CONFIDENCE_KEEP = 3

#: A passage whose heading names a DIFFERENT member of the designator the
#: question asked about is not merely less relevant - it is about something
#: else. Quoting coating system 4's film thickness for a question about system
#: 1 reads perfectly plausible and is simply false, so it is pushed below every
#: passage that does not contradict the question. Expressed as a fraction of
#: the observed score spread, so it works on the rerank scale and the RRF scale
#: alike.
CONFLICT_PENALTY = 1.0

_TOKEN = re.compile(r"[\w.\-/]+")


@dataclass
class Candidate:
    chunk_id: str
    document_id: str
    filename: str
    section: str | None
    page_start: int
    page_end: int
    text: str
    #: 'extracted' | 'recognised'. Carried on the chunk row rather than joined
    #: back to pages, so retrieval and the UI see provenance without a join.
    #: This is what stops recognised text reaching a "quoted verbatim" label.
    text_source: str = "extracted"
    ocr_min_conf: float | None = None
    ocr_alphabet_violations: int = 0
    ocr_alphabet_sample: str | None = None
    #: Word documents: "4.2 > para 3", cited instead of a page. None for a PDF.
    locator: str | None = None
    keyword_rank: int | None = None
    dense_rank: int | None = None
    bm25: float | None = None
    cosine: float | None = None
    rrf: float = 0.0
    identifier_hits: list[str] = field(default_factory=list)
    numeric_hits: list[str] = field(default_factory=list)
    phrase_hits: list[str] = field(default_factory=list)
    #: designators this passage names that the question did NOT ask for
    conflicts: list[str] = field(default_factory=list)
    boost: float = 0.0
    #: The decimal row-key part of `boost`, which is on the RERANK scale and
    #: so is the only part of it carried onto the cross-encoder score.
    numeric_boost: float = 0.0
    #: Share of the question's identifiers, designators and phrases this
    #: passage names (0..1). Scale-free, so each scale can express it.
    identifier_share: float = 0.0
    #: The identifier boost on the RERANK scale - see
    #: apply_identifier_rerank_boost. Part of `score`, never of rerank_score,
    #: so it can reorder but can never make a passage look credible.
    rerank_boost: float = 0.0
    #: Names EVERY identifier the question itself asked for (carried-forward
    #: follow-up identifiers excluded). What keep_identifier_match protects.
    names_identifiers: bool = False
    penalty: float = 0.0
    rerank_score: float | None = None
    #: this passage defines the term a definitional question asked about
    defines_term: bool = False
    #: this passage's HEADING declares the designator the question asked for,
    #: rather than merely mentioning it in the body. See
    #: apply_heading_precedence - authority, not a score.
    heading_declares: bool = False
    #: Distance below the winner as a fraction of the whole field's spread.
    #: None when the field is too small for the fraction to mean anything.
    separation: float | None = None
    #: The chunk's heading chain (`chunks.context`, CHUNKER_VERSION 8): where
    #: it sits, e.g. "4 Piping > 4.2 Pipes larger than 2 inch > 4.2.1". Used
    #: only for matching and reranking; never shown or quoted.
    context: str | None = None

    @property
    def searchable_text(self) -> str:
        """Heading plus body. What the passage actually is, for matching and
        reranking - the heading carries the clause number and designator.

        The heading is the chunk's heading CHAIN when it has one (it ends
        with the section itself), so a clause filed only as "4.2.1" is read
        with the "4.2 Pipes larger than 2 inch" above it."""
        heading = self.context or self.section
        return heading + "\n" + self.text if heading else self.text

    @property
    def score(self) -> float:
        """Final ordering score. Rerank wins when available."""
        if self.rerank_score is not None:
            return self.rerank_score + self.rerank_boost - self.penalty
        return self.rrf + self.boost - self.penalty

    def to_dict(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "filename": self.filename,
            "section": self.section,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "locator": self.locator,
            "text": self.text,
            "score": round(self.score, 6),
            "rrf": round(self.rrf, 6),
            "boost": round(self.boost, 6),
            "rerank_boost": round(self.rerank_boost, 6),
            "names_identifiers": self.names_identifiers,
            "penalty": round(self.penalty, 6),
            "conflicts": self.conflicts,
            "rerank_score": None if self.rerank_score is None else round(self.rerank_score, 6),
            "bm25": None if self.bm25 is None else round(self.bm25, 4),
            "cosine": None if self.cosine is None else round(self.cosine, 6),
            "keyword_rank": self.keyword_rank,
            "dense_rank": self.dense_rank,
            "identifier_hits": self.identifier_hits,
            "numeric_hits": self.numeric_hits,
            "phrase_hits": self.phrase_hits,
            "text_source": self.text_source,
            "ocr_min_conf": self.ocr_min_conf,
            "ocr_alphabet_violations": self.ocr_alphabet_violations,
            "ocr_alphabet_sample": self.ocr_alphabet_sample,
            "defines_term": self.defines_term,
            "heading_declares": self.heading_declares,
            "separation": self.separation,
            # index-only heading chain; read by answer._searchable_text
            "context": self.context,
        }


# --------------------------------------------------------------- dense side


def dense_search(
    question: str,
    limit: int = 30,
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> list[dict]:
    """Exact cosine over the current vectors. Returns [] when nothing is
    embedded yet, and never loads the model when nothing is in scope.

    `allowed_document_ids` is REQUIRED and keyword-only - see fts_index.search
    for why it has no default.

    Storage, the backend (sqlite-vec or the exact numpy matrix), and the scope
    filter live in `vector_store.search`. The scope is applied BEFORE top-k
    there, on every backend: taking the top k and then dropping unauthorised
    rows would silently shrink the result set, and the size of that shrinkage
    would itself leak how much matching material exists in documents the
    caller cannot see.
    """
    return vector_store.search(
        lambda: Embedder.instance(EmbedderConfig()).embed_queries([question])[0],
        limit=limit, document_id=document_id,
        allowed_document_ids=allowed_document_ids,
    )


def _keyword_candidates(
    question: str,
    limit: int,
    document_id: str | None,
    allowed_document_ids: frozenset[str],
    corrections: dict[str, str],
    soft_identifiers,
) -> list[dict]:
    """The keyword side, with carried-forward identifiers made SOFT.

    fts_index.search requires every identifier in its question (AND). For an
    identifier the reader typed that is right; for one a follow-up carried
    in from up to three turns back it is not - "what is the tolerance there?"
    became `"6.9.3" AND "API 610" AND ...` and every passage not naming all
    of them co-occurring was excluded (retrieval audit R4).

    So with soft identifiers the side runs twice: as asked (identifiers
    required) and without the soft ones, and the two ranked lists are
    INTERLEAVED, strict first. The carried subject keeps first place at each
    rank - a preference - and passages without it still enter the pool.
    """
    soft = tuple(s for s in soft_identifiers if s)
    # An identifier that names the ONE document the search is already narrowed
    # to is satisfied by the scope itself: a standard almost never prints its
    # own designation, so requiring it in the passage returned nothing at all
    # ("What does STD-A-001 say about PWHT" found 0 keyword candidates inside
    # STD-A-001 although the passage was there). It becomes soft: tried as
    # asked first, then without, interleaved. Narrowing only - the scope is
    # still the caller's.
    if document_id and allowed_document_ids and document_id in allowed_document_ids:
        from . import lexical

        soft = tuple(dict.fromkeys([
            *soft,
            *(i for i in fts_index.IDENTIFIER.findall(question)
              if lexical._scope_wholly_named(i, frozenset({document_id})))]))
    strict = fts_index.search(
        question, limit=limit, document_id=document_id,
        allowed_document_ids=allowed_document_ids,
        corrections=corrections,
    )
    if not soft:
        return strict
    relaxed_question = without_terms(question, soft)
    if not relaxed_question or relaxed_question == question:
        return strict
    relaxed = fts_index.search(
        relaxed_question, limit=limit, document_id=document_id,
        allowed_document_ids=allowed_document_ids,
        corrections=corrections,
    )
    merged: list[dict] = []
    seen: set[str] = set()
    for pair in itertools.zip_longest(strict, relaxed):
        for hit in pair:
            if hit is not None and hit["chunk_id"] not in seen:
                seen.add(hit["chunk_id"])
                merged.append(hit)
    return merged[:limit]


def every_document_id() -> frozenset[str]:
    """Every document in the corpus.

    A PLACEHOLDER FOR AN ACCESS SCOPE, and deliberately something a caller has
    to type. Authentication does not exist yet, so a call site with no scope of
    its own says so out loud by passing this; when auth arrives each one is a
    line somebody has to change on purpose. The alternative - defaulting the
    parameter to "everything" - is the same behaviour with nobody accountable
    for it, and it is what this refactor exists to make impossible.
    """
    from . import technical_queries

    # never a technical-query attachment nobody filed into the library (update 12): it is kept out of every library path
    return frozenset(i for (i,) in rows_at_once(connect(), "SELECT id FROM documents")) - technical_queries.unfiled_attachment_ids(connect())


# ---------------------------------------------------------------- fusion


def rrf_fuse(
    keyword_hits: list[dict],
    dense_hits: list[dict],
    k: int = RRF_K,
) -> dict[str, dict]:
    """Reciprocal Rank Fusion.

    BM25 scores and cosine similarities are not comparable - different scales,
    different signs, different distributions. RRF discards the magnitudes and
    fuses the RANKS, which is what makes a hybrid of the two meaningful.
    """
    fused: dict[str, dict] = {}
    for rank, hit in enumerate(keyword_hits, start=1):
        entry = fused.setdefault(hit["chunk_id"], {"rrf": 0.0})
        entry["rrf"] += 1.0 / (k + rank)
        entry["keyword_rank"] = rank
        entry["bm25"] = hit.get("bm25")
    for rank, hit in enumerate(dense_hits, start=1):
        entry = fused.setdefault(hit["chunk_id"], {"rrf": 0.0})
        entry["rrf"] += 1.0 / (k + rank)
        entry["dense_rank"] = rank
        entry["cosine"] = hit.get("cosine")
    return fused


def find_identifiers(text: str) -> list[str]:
    return fts_index.IDENTIFIER.findall(text)


def find_designators(text: str) -> list[str]:
    return fts_index.find_designators(text)


def without_terms(text: str, terms) -> str:
    """`text` with every whole-word occurrence of `terms` removed.

    How a carried-forward follow-up identifier is kept OUT of the parts of the
    pipeline that would make it a requirement (the keyword AND, the lexical
    gate's named-subject check, document naming) while the rest of the
    question is left as typed.
    """
    for term in sorted({t for t in terms if t}, key=len, reverse=True):
        text = re.sub(r"(?<![\w-])" + re.escape(term) + r"(?![\w-])", " ", text,
                      flags=re.IGNORECASE)
    return " ".join(text.split())


def apply_identifier_boost(
    question: str,
    candidates: list[Candidate],
    soft_identifiers: tuple[str, ...] | list[str] = (),
) -> None:
    """Reward chunks that literally contain the question's identifiers.

    A question about `API 610` is about API 610. Semantic similarity will
    happily rank a passage about vibration limits generally above the one that
    names the standard, which is the wrong answer for an engineering lookup.

    Designators are treated the same way and matter more, because getting one
    wrong is not a missing answer but a confidently wrong one: quoting coating
    system 4's film thickness in answer to a question about system 1 reads
    perfectly plausible and is simply false.

    `soft_identifiers` are identifiers a follow-up CARRIED from an earlier
    turn (chat.resolve_followup). They still count towards the boost - they
    are context - but not towards `names_identifiers`, the guarantee
    keep_identifier_match gives to identifiers the reader actually asked for.
    """
    soft = {s.lower() for s in soft_identifiers}
    required = [i.lower() for i in find_identifiers(question) if i.lower() not in soft]
    wanted: dict[str, list[str]] = {}
    for ident in find_identifiers(question):
        # with or without an optional prefix: "UNS N06625" is named by a
        # table row that prints "N06625" (fts_index.unprefixed_forms)
        wanted[ident.lower()] = [ident.lower(), *(
            f.lower() for f in fts_index.unprefixed_forms(ident))]
    for designator in fts_index.find_designators(question):
        wanted[designator.lower()] = [
            v.lower() for v in fts_index.designator_variants(designator)
        ]
    phrases = [phrase.lower() for phrase in fts_index.content_phrases(question)]
    decimals = sorted(set(re.findall(r"(?<![\w.])\d+\.\d+(?![\w.])", question)))
    if not wanted and not phrases and not decimals:
        return

    top_rrf = max((c.rrf for c in candidates), default=0.0) or 1.0
    wanted_designators = fts_index.find_designators(question)
    for c in candidates:
        # The section heading is part of the passage's identity, and in a
        # specification it is where the designator usually lives: annex A.1's
        # body never says "system 1", its heading does. Matching the body
        # alone ranked system 4's table first for a question about system 1 -
        # a confidently wrong answer, not a missing one.
        lowered = c.searchable_text.lower()
        hits = sorted(
            key for key, spellings in wanted.items()
            if any(v in lowered for v in spellings)
        )
        if hits:
            c.identifier_hits = hits
        c.names_identifiers = bool(required) and all(
            any(v in lowered for v in wanted[i]) for i in required)
        c.numeric_hits = [value for value in decimals if re.search(
            r"(?<![\w.])" + re.escape(value) + r"(?![\w.])", lowered
        )]
        lowered_tokens = [t.lower() for t in _TOKEN.findall(c.searchable_text)]
        c.phrase_hits = []
        for phrase in phrases:
            phrase_tokens = phrase.split()
            width = len(phrase_tokens)
            if any(
                lowered_tokens[start:start + width] == phrase_tokens
                for start in range(len(lowered_tokens) - width + 1)
            ):
                c.phrase_hits.append(phrase)
        matched = len(hits) + len(c.phrase_hits)
        wanted_count = len(wanted) + len(phrases)
        if matched:
            c.identifier_share = matched / wanted_count
            c.boost = IDENTIFIER_BOOST * top_rrf * c.identifier_share
        if c.numeric_hits:
            # A requested decimal is a row locator (for example, time 4.00),
            # so it must remain effective on the reranker score scale rather
            # than being diluted into the tiny RRF boost above.
            c.numeric_boost = DECIMAL_TOKEN_BOOST * (len(c.numeric_hits) / len(decimals))
            c.boost += c.numeric_boost

        # Which member does the HEADING declare? In a specification the clause
        # heading is the authoritative scope of the passage; a mention in the
        # body is usually a cross-reference. Annex A.4's text really does say
        # "Coating system no. 1 may be used on other deck areas", so matching
        # body text alone cannot tell A.1 from A.4 - and getting that wrong
        # quotes system 4's film thickness as system 1's.
        #
        # Recorded as a FLAG, not added to a score. It used to be
        # `IDENTIFIER_BOOST * top_rrf * 2` = 0.0313, computed on the RRF scale
        # and applied to the rerank scale, where it could never move an
        # outcome: clause 4.5's cross-reference to "coating system no. 1"
        # beat annex A.1's own table by 0.15 and the boost was a fifth of
        # that. A rule that fires and cannot change the result is counted as
        # protection and provides none. It is applied as precedence in
        # apply_heading_precedence instead.
        heading = c.section or ""
        for want in wanted_designators:
            word, _, value = want.partition(" ")
            declared = {
                m.group(2).upper()
                for m in fts_index.DESIGNATOR.finditer(heading)
                if m.group(1).lower() == word
            }
            if not declared:
                continue
            if value.upper() in declared:
                c.identifier_hits = sorted(set(c.identifier_hits) | {want})
                c.heading_declares = True
            else:
                c.conflicts = sorted(f"{word} {v}" for v in declared)


def apply_identifier_rerank_boost(candidates: list[Candidate]) -> None:
    """The identifier boost, expressed on the RERANK scale.

    IDENTIFIER_RERANK_SHARE of the field's own spread (scores.spread, the
    denominator every relative rule here uses), times the share of the
    question's identifiers the passage names. So a passage naming every
    identifier beats one naming none whenever the cross-encoder put them
    within the band this module already measured as indistinguishable
    (INDISTINGUISHABLE) - and never overrides a decisive preference, the same
    principle as apply_heading_precedence.

    Stored in `rerank_boost`, which `score` adds and `rerank_score` does not:
    the credibility floor (answer.MIN_RERANK_SCORE), the relevance floor and
    `separation` keep reading the cross-encoder's own judgement.
    """
    field = [c.rerank_score for c in candidates
             if c.rerank_score is not None and np.isfinite(c.rerank_score)]
    if len(field) < 2:
        return
    width = scores.spread(field)
    for c in candidates:
        c.rerank_boost = (
            IDENTIFIER_RERANK_SHARE * width * c.identifier_share
            if c.rerank_score is not None else 0.0
        )


def keep_identifier_match(candidates: list[Candidate], k: int) -> str | None:
    """Guarantee that an exact identifier match is inside the top `k`.

    A question naming `API 610` is asking about API 610. If the final field
    holds a passage naming every identifier the question asked for but none
    of the first `k` does, the best such passage takes slot `k`. Only
    candidates that already SURVIVED the relevance floor and the document cap
    are eligible, so this can neither resurrect noise nor break the cap, and
    a passage that contradicts the question (`conflicts`) is never promoted.
    An ordering rule, reported, never a score.
    """
    if k < 1 or len(candidates) <= k:
        return None
    if any(c.names_identifiers for c in candidates[:k]):
        return None
    for c in candidates[k:]:
        if c.names_identifiers and not c.conflicts:
            candidates.remove(c)
            candidates.insert(k - 1, c)
            return (f"{c.section or c.chunk_id} names the identifier the question "
                    f"asked for and was kept in the top {k}")
    return None


def _apply_conflict_penalty(candidates: list[Candidate], reranked: bool = False) -> None:
    """Push contradicting passages below every non-contradicting one.

    Scaled to the spread of whatever scores are in play, because the RRF scale
    (~0.03) and the cross-encoder scale (~1-8) differ by two orders of
    magnitude - a boost tuned for one is numerically invisible on the other,
    which is exactly how a passage about coating system 4 stayed top for a
    question about system 1.
    """
    if not any(c.conflicts for c in candidates):
        return
    scores = [
        c.rerank_score if (reranked and c.rerank_score is not None) else c.rrf
        for c in candidates
    ]
    scores = [s for s in scores if s is not None and s != float("-inf")]
    spread = (max(scores) - min(scores)) if len(scores) > 1 else 1.0
    step = max(spread, 1e-6) * CONFLICT_PENALTY
    for c in candidates:
        c.penalty = step if c.conflicts else 0.0


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall(text.lower()))


#: Why a candidate that reached the RRF pool is not in the returned field.
#: Stable slugs rather than prose: these are grouped and counted, and a
#: coverage report has to be able to tell "displaced by better candidates"
#: from "no longer exists" without parsing a sentence.
EVICTION_REASONS = (
    "chunk_no_longer_exists",     # fused id has no row: the document was re-chunked
    "not_retrievable",            # excluded by a quality gate since indexing
    "empty_after_tokenisation",   # no tokens to compare, so nothing to rank
    "near_duplicate",             # a better-scoring chunk carries the same text
    "displaced_before_rerank",    # ranked below the shortlist cut
    "below_relevance_floor",      # the cross-encoder scored it off-topic
    "document_cap",               # its document had already supplied its share
)


def _eviction(
    chunk_id: str, document_id: str | None, rrf: float | None, reason: str
) -> dict:
    assert reason in EVICTION_REASONS, reason
    return {
        "chunk_id": chunk_id,
        "document_id": document_id,
        "rrf": rrf,
        "reason": reason,
    }


def deduplicate(
    candidates: list[Candidate], dropped: list[dict] | None = None
) -> list[Candidate]:
    """Drop near-identical chunks, keeping the better-scoring one.

    Overlapping chunks legitimately share text, so an exact-match check is not
    enough; this compares token overlap against the shorter of the two.

    `dropped`, when given, is appended to with one record per discarded
    candidate. An out-parameter rather than a second return value so the
    signature stays a list of candidates for every caller that does not care.
    """
    kept: list[Candidate] = []
    kept_tokens: list[set[str]] = []
    kept_ids: list[str] = []
    for c in sorted(candidates, key=lambda x: -x.score):
        # two annex tables can share almost all their body text and differ
        # only by heading, so dedup must see the heading too
        tokens = _tokens(c.searchable_text)
        if not tokens:
            if dropped is not None:
                dropped.append(_eviction(c.chunk_id, c.document_id, c.rrf,
                                         "empty_after_tokenisation"))
            continue
        duplicate_of = None
        for existing, existing_id in zip(kept_tokens, kept_ids, strict=True):
            shorter = min(len(tokens), len(existing)) or 1
            if len(tokens & existing) / shorter >= DUPLICATE_OVERLAP:
                duplicate_of = existing_id
                break
        if duplicate_of is not None and dropped is not None:
            # B6C: WHICH kept chunk it repeats - report-only. The same text
            # in another DOCUMENT means "which document" is ambiguous, and
            # question understanding must be able to say so.
            dropped.append({**_eviction(c.chunk_id, c.document_id, c.rrf,
                                        "near_duplicate"),
                            "duplicate_of": duplicate_of})
        if duplicate_of is None:
            kept.append(c)
            kept_tokens.append(tokens)
            kept_ids.append(c.chunk_id)
    return kept


def apply_relevance_floor(
    candidates: list[Candidate],
    floor: float | None = None,
    dropped: list[dict] | None = None,
    keep: int | None = None,
) -> tuple[list[Candidate], bool]:
    """Cut the tail the cross-encoder scored as off-topic.

    Returns (survivors, low_confidence).

    Three rules, and the third is the important one:

    1. Only RERANKED candidates are judged. A candidate with no rerank score
       was never scored against the floor, and a floor applied to an RRF value
       of 0.012 is a number from the wrong scale - the mistake that let a
       leftover candidate outrank properly scored ones before the shortlist
       became the pool.
    2. The floor is compared against `rerank_score`, not `score`. `score`
       carries the conflict penalty, which is deliberately the size of the
       whole field's spread; a penalised passage would fail any floor, and
       being about coating system 4 is not the same defect as being about
       differential equations.
    3. IT CAN NEVER EMPTY THE FIELD. If nothing clears the floor the top
       `keep` passages are returned unchanged and low_confidence is True. A
       false refusal is a tracked defect on this product and a weak answer is
       not; the caller is told the field is weak rather than told there is
       nothing.

    Candidates are expected in score order - `search` sorts before calling.
    """
    floor = RELEVANCE_FLOOR if floor is None else floor
    keep = LOW_CONFIDENCE_KEEP if keep is None else keep
    scored = [c for c in candidates if c.rerank_score is not None]
    if not scored:
        return candidates, False

    survivors = [
        c for c in candidates
        if c.rerank_score is None or c.rerank_score >= floor
    ]
    if not survivors:
        # Rule 3. Nothing is dropped and nothing is recorded as dropped,
        # because nothing was: the reader is shown the best of a weak field.
        return candidates[:keep], True

    if dropped is not None:
        kept = {c.chunk_id for c in survivors}
        for c in candidates:
            if c.chunk_id not in kept:
                dropped.append(_eviction(
                    c.chunk_id, c.document_id, c.rrf, "below_relevance_floor"
                ))
    return survivors, False


def apply_document_cap(
    candidates: list[Candidate],
    cap: int | None = None,
    dropped: list[dict] | None = None,
) -> list[Candidate]:
    """Stop one document supplying the whole field.

    Applied only when the field ALREADY spans more than one document. On a
    single-document corpus every passage comes from the same file by
    definition, and capping there would cut a correct multi-passage answer to
    fix a crowding problem that cannot occur - see MAX_PASSAGES_PER_DOCUMENT.

    Order is preserved exactly: each document keeps its own best `cap`
    passages and its surplus is dropped. Rebalancing WHICH document leads is
    `analysis.interleave_by_document`'s job and is deliberately not duplicated
    here - the cap decides how much a document may say, not who speaks first.
    """
    cap = MAX_PASSAGES_PER_DOCUMENT if cap is None else cap
    if cap < 1 or len({c.document_id for c in candidates}) < 2:
        return candidates
    seen: collections.Counter[str] = collections.Counter()
    kept: list[Candidate] = []
    for c in candidates:
        if seen[c.document_id] >= cap:
            if dropped is not None:
                dropped.append(_eviction(
                    c.chunk_id, c.document_id, c.rrf, "document_cap"
                ))
            continue
        seen[c.document_id] += 1
        kept.append(c)
    return kept


# ----------------------------------------------------------------- lookup


def _hydrate(chunk_ids: list[str]) -> dict[str, sqlite3.Row]:
    if not chunk_ids:
        return {}
    conn = connect()
    marks = ",".join("?" * len(chunk_ids))
    rows = conn.execute(
        f"""SELECT id, document_id, filename, section, page_start, page_end,
                   text, retrievable, text_source, ocr_min_conf,
                   ocr_alphabet_violations, ocr_alphabet_sample, context, locator,
                   kind, quality_flags
            FROM chunks WHERE id IN ({marks})""",
        chunk_ids,
    ).fetchall()
    # WP011: a document's SHOWN name (a person's correction) replaces the copy stored on the chunk; the chunk rows stay as they are
    shown = document_names.shown_by_ids({r["document_id"] for r in rows})
    return {r["id"]: {**dict(r), "filename": shown.get(r["document_id"], r["filename"])} for r in rows}


# ------------------------------------------------------------------ search


#: A question asking what a term MEANS, not what value it takes. The captured
#: group is the term itself.
_DEFINITIONAL = (
    re.compile(r"^\s*what\s+(?:is|are|was|were)\s+(?:an?\s+|the\s+)?(.+?)\s*$", re.I),
    re.compile(r"^\s*what\s+do(?:es)?\s+(.+?)\s+(?:mean|stand\s+for)\b", re.I),
    re.compile(
        r"^\s*(?:(?:can|could|would)\s+you\s+)?tell\s+me\s+about\s+"
        r"(?:an?\s+|the\s+)?(.+?)\s*$",
        re.I,
    ),
    re.compile(r"^\s*define\s+(?:the\s+)?(.+?)\s*$", re.I),
    re.compile(r"^\s*(?:the\s+)?meaning\s+of\s+(.+?)\s*$", re.I),
    re.compile(r"^\s*(?:what\s+is\s+)?(?:the\s+)?definition\s+of\s+(.+?)\s*$", re.I),
)

#: A section that exists to define terms. These are labelled as such by the
#: document itself, which is why this is a rule over metadata rather than a
#: weight tuned into the reranker.
_GLOSSARY_SECTION = re.compile(
    r"abbreviation|definition|terms|terminology|nomenclature|glossary|acronym", re.I
)

#: A definitional question names a term, not a clause. "what is ndft" asks for
#: a definition; "what is the NDFT for coating system no. 1" asks for a value,
#: and must keep answering from A.1.
_MAX_DEFINITIONAL_TERM_WORDS = 3


def definitional_term(question: str) -> str | None:
    """The term a definitional question is asking about, or None.

    "What does X mean" is the first question anyone asks a specification, and
    answering it out of a coating-system table gives the reader a number where
    they asked for a meaning.
    """
    for pattern in _DEFINITIONAL:
        m = pattern.match(question)
        if not m:
            continue
        term = m.group(1).strip(" ?.!,")
        if not term or len(term.split()) > _MAX_DEFINITIONAL_TERM_WORDS:
            return None
        return term
    return None


def promote_definitions(question: str, candidates: list[Candidate]) -> bool:
    """Mark passages that DEFINE the asked-about term.

    Three conditions, all of them metadata already present: the question is
    definitional, the passage sits in a section the document itself labels as
    abbreviations or definitions, and the passage actually contains the term.
    A passage that merely uses the term does not qualify.
    """
    term = definitional_term(question)
    if not term:
        return False
    contains = re.compile(r"\b" + re.escape(term) + r"\b", re.I)
    found = False
    for c in candidates:
        if not c.section or not _GLOSSARY_SECTION.search(c.section):
            continue
        if contains.search(c.text):
            c.defines_term = True
            found = True
    return found


#: Trailing punctuation an engineer types without thinking. It carries no
#: meaning and the cross-encoder is measurably hostile to it: on the NORSOK
#: corpus the identical question scored +1.44 as "what is ndft", +0.18 as
#: "what is ndft?" and -0.14 as "what is ndft ??" - and the last of those fell
#: below the credibility threshold and refused a question the document
#: answers, in 3.2 Abbreviations, with "NDFT nominal dry film thickness".
#:
#: The fix belongs here, at the input, and NOT in the threshold. Loosening the
#: gate to admit a -0.14 would admit every genuinely unrelated passage too.
_TRAILING_PUNCTUATION = re.compile(r"[\s?!.,;:]+$")


def normalise_question(question: str) -> str:
    """The question as the scorers should see it: no trailing punctuation
    noise, no repeated whitespace. Case is deliberately left alone - the
    cross-encoder is uncased (measured: 1.437 vs 1.426 for the same question
    in either case), and identifiers like CA6NM read better as written."""
    return _TRAILING_PUNCTUATION.sub("", " ".join(question.split()))


#: Two candidates are INDISTINGUISHABLE when the gap between them is under
#: this fraction of the field's own spread.
#:
#: Measured over 35 queries with known ground truth. Only 4 of 30 present
#: queries had a top-to-second gap under 1.0 raw point, and in the one that
#: mattered - "system 1 coats and thickness" - the gap was 0.150 against a
#: field spread of 6.11, i.e. 0.025 of the spread. A 0.15 margin on a scale
#: spanning 20 points is noise, not a preference.
#:
#: Expressed as a fraction so it survives a document whose scores sit
#: somewhere else entirely, which the raw-point version would not.
INDISTINGUISHABLE = 0.15

#: The identifier boost on the rerank scale, as a fraction of the field's
#: spread. DELIBERATELY the noise band above, not a new tuned number: an
#: identifier match decides between passages the scores cannot tell apart.
IDENTIFIER_RERANK_SHARE = INDISTINGUISHABLE

#: Below this many scored candidates, "a fraction of the field's spread" is
#: not a meaningful quantity - with three candidates the median is the second
#: one, so every second-place separation computes to exactly 1.0. The relative
#: rules stand down rather than producing a confident number from nothing.
_MIN_FIELD_FOR_SEPARATION = 5


def apply_heading_precedence(candidates: list[Candidate]) -> str | None:
    """Within the noise band, a heading that DECLARES the identifier wins.

    Not a boost. The previous mechanism added 0.0313 to a scale spanning about
    20 points, so the rule fired on every query and could never change an
    outcome - clause 4.5's cross-reference to "coating system no. 1" beat annex
    A.1's own table by 0.15 and the boost was a fifth of that.

    Precedence is the right mechanism because the claim is categorical: a
    clause whose heading declares the subject IS about that subject, and a
    clause that mentions it in passing is a cross-reference. That is not a
    matter of degree, so it should not be expressed as one.

    Applied only where the scores cannot tell the two apart. Where the field
    genuinely prefers one - measured at 26 of 30 queries with a gap above 1.0
    point - the scores are left alone, because a categorical rule overriding a
    decisive score would be the same mistake in the other direction.
    """
    if len(candidates) < 2:
        return None
    field = [c.rerank_score for c in candidates if c.rerank_score is not None]
    if len(field) < 2:
        return None

    top = candidates[0]
    if top.heading_declares:
        return None  # already right

    for other in candidates[1:]:
        if not other.heading_declares or other.rerank_score is None:
            continue
        if top.rerank_score is None:
            continue
        apart = scores.separation(top.rerank_score, other.rerank_score, field)
        if apart.value > INDISTINGUISHABLE:
            break  # the field has a real preference; leave it
        candidates.remove(other)
        candidates.insert(0, other)
        return (
            f"{other.section} declares the identifier in its heading; "
            f"{top.section} only mentions it, and the two were "
            f"{apart.value:.3f} of the field apart"
        )
    return None


#: A second passage is shown only while it remains close to the first, as a
#: fraction of the field's spread.
#:
#: Fact 3's user-worded phrasing returned FOUR pages - the correct 21-22 plus
#: two unrelated - because the count was fixed regardless of how many
#: candidates were actually credible. Capping at two was rejected: fact 7
#: legitimately spans pages 7 and 16, and cutting by a constant would break a
#: right answer to tidy a noisy one. The count follows the separation instead.
SUPPORTING_WITHIN = 0.35


# ---------------------------------------------------------------- result cache
#
# Several engineers on the same question, or a chat asked again, repeat a search
# exactly. The final result of a search is kept for a short time and served to
# the same question, with the same parameters, from the same READABLE SCOPE, on
# the same library. Never shared across scopes (a different set of readable
# documents is a different key: access, rule 5). A library change (a chunk added,
# removed, made retrievable or not) changes the stamp, so an old result is never
# served after it. The lifetime is short on purpose: the vectors and a document's
# shown name can change without moving the stamp.

#: Seconds a result is kept; 0 switches the cache off.
SEARCH_CACHE_SECONDS = 120.0
SEARCH_CACHE_MAX = 256
_cache: "collections.OrderedDict[tuple, tuple[float, dict]]" = collections.OrderedDict()
_cache_lock = threading.Lock()


#: THE RANKED FIELD, KEPT (goal 7, 20 people at once). Everything `_search` does before it cuts the field to `limit` - the
#: keyword and dense sides, fusion, the cross-encoder, the floor and the document cap - does not depend on `limit` or on the
#: labelled passages. The search page (10 passages, labelled), an answer (its top k) and a chat turn asked the same question
#: in the same readable scope each ran all of it, cross-encoder included, on the same cores at the same time. The field is now
#: built once per (question, scope, library state) and each caller cuts its own `limit` from it: the same passages in the same
#: order as before. Same key discipline and lifetime as the result cache above (`_library_stamp`: any chunk write ends it).
#: A field whose rerank was asked for and did not run (no free slot, no model) is never kept: the next caller tries again.
_fields: collections.OrderedDict[tuple, tuple[float, dict]] = collections.OrderedDict()
#: The fields being built now, by key: the same field asked meanwhile waits for this one (single flight), at most
#: FIELD_WAIT_SECONDS, then builds its own.
_building: dict[tuple, threading.Event] = {}
FIELD_WAIT_SECONDS = 30.0
#: The library stamp `search` already read for this call (None: read it here).
_STAMP: contextvars.ContextVar[tuple | None] = contextvars.ContextVar("search_library_stamp", default=None)


def clear_search_cache() -> None:
    with _cache_lock:
        _cache.clear()
        _fields.clear()


def _library_stamp() -> tuple:
    """What the library holds, cheaply: per retrievable flag, how many chunks and
    the newest chunk row; plus the database it is. Any add, delete or flip moves it."""
    rows = connect().execute(
        "SELECT retrievable, COUNT(*), MAX(rowid) FROM chunks GROUP BY retrievable"
    ).fetchall()
    # the corpus generation token: a trigger replaces it with a random value on EVERY chunk or vector write (db.VECTOR_GENERATION_SQL),
    # so a re-index that reuses the same row numbers and the same count still moves the stamp
    token = connect().execute("SELECT token FROM vector_generation WHERE document_id = ''").fetchone()
    return (str(settings.db_path), tuple(sorted(tuple(r) for r in rows)), None if token is None else token[0])


def _scope_hash(allowed: frozenset[str]) -> str:
    return hashlib.sha256("\n".join(sorted(allowed)).encode()).hexdigest()


def search(question: str, limit: int = 10, candidates: int | None = None,
           document_id: str | None = None, rerank: bool = True, dense: bool = True,
           *, allowed_document_ids: frozenset[str], progress_id: str | None = None,
           soft_identifiers: tuple[str, ...] | list[str] = (),
           rerank_candidates: int | None = None, labelled: bool = False) -> dict:
    """`_search`, with a short-lived cache of its final result (see above).

    `labelled=True` adds `labelled_passages`: searchable passages that are not
    body text (`chunker.LABELLED`), kept APART from `hits` and never ranked among
    them, each with its label. Off by default, so every review, answer and query
    caller gets exactly the result it got before (owner C.3)."""
    ttl = SEARCH_CACHE_SECONDS
    if ttl <= 0:
        return _search(question, limit, candidates, document_id, rerank, dense,
                       allowed_document_ids=allowed_document_ids, progress_id=progress_id,
                       soft_identifiers=soft_identifiers, rerank_candidates=rerank_candidates,
                       labelled=labelled)
    stamp = None
    try:
        stamp = _library_stamp()
        key = (
            " ".join(str(question).split()), limit,
            candidates or settings.search_candidates,
            rerank_candidates or settings.rerank_candidates,
            document_id, bool(rerank), bool(dense), tuple(soft_identifiers),
            _scope_hash(frozenset(allowed_document_ids)), stamp, bool(labelled),
        )
    except (sqlite3.Error, OSError):  # a cache problem never breaks a search
        key = None
    now = time.monotonic()
    if key is not None:
        with _cache_lock:
            hit = _cache.get(key)
            if hit is not None and now - hit[0] <= ttl:
                _cache.move_to_end(key)
                out = copy.deepcopy(hit[1])
                out["query"] = question
                out["cached"] = True
                progress.stage(progress_id, "reading", f"{len(out.get('hits') or [])} passages")
                return out
    # the stamp just read is handed to `_search`'s ranked-field memory, so one search reads the library's state once
    token = _STAMP.set(stamp)
    left_out = acronyms.left_out()
    try:
        result = _search(question, limit, candidates, document_id, rerank, dense,
                         allowed_document_ids=allowed_document_ids, progress_id=progress_id,
                         soft_identifiers=soft_identifiers, rerank_candidates=rerank_candidates,
                         labelled=labelled)
    finally:
        _STAMP.reset(token)
    if key is not None and acronyms.left_out() == left_out:  # found without some papers' abbreviations: right now, not worth keeping
        with _cache_lock:
            _cache[key] = (time.monotonic(), copy.deepcopy(result))
            _cache.move_to_end(key)
            while len(_cache) > SEARCH_CACHE_MAX:
                _cache.popitem(last=False)
    return result


def _search(
    question: str,
    limit: int = 10,
    candidates: int | None = None,
    document_id: str | None = None,
    rerank: bool = True,
    dense: bool = True,
    *,
    allowed_document_ids: frozenset[str],
    progress_id: str | None = None,
    soft_identifiers: tuple[str, ...] | list[str] = (),
    rerank_candidates: int | None = None,
    labelled: bool = False,
) -> dict:
    """Hybrid retrieval end to end.

    Returns the ordered passages plus how they were found, so a result can
    always be explained: which side retrieved it, at what rank, and what the
    rerank thought.

    `soft_identifiers`: identifiers present in `question` only because a
    follow-up carried them from an earlier turn. They steer (dense, rerank,
    boost, and first place in the keyword list) but are never REQUIRED - see
    _keyword_candidates.
    """
    timer = Timer()
    asked = question
    field = _ranked_field(question, candidates, document_id, rerank, dense,
                          allowed_document_ids=allowed_document_ids, progress_id=progress_id,
                          soft_identifiers=soft_identifiers, rerank_candidates=rerank_candidates)
    question = field["question"]
    # Each caller cuts its own `limit` from the kept field: a copy of the order (keep_identifier_match moves one passage into
    # the top `limit`), the passages themselves are only read from here on.
    pool: list[Candidate] = list(field["pool"])
    keyword_hits, dense_hits = field["keyword_candidates"], field["dense_candidates"]
    reranked, precedence_note, low_confidence = field["reranked"], field["heading_precedence"], field["low_confidence"]
    timings = copy.deepcopy(field["timings"])
    corrections = copy.deepcopy(field["spelling_corrections"])
    synonyms = copy.deepcopy(field["synonyms_searched"])
    evicted = copy.deepcopy(field["shortlist_excluded"])
    census = copy.deepcopy(field["document_census"])

    # Last of all, over survivors only: a passage naming the question's
    # identifier is in what the caller receives.
    identifier_note = keep_identifier_match(pool, limit)

    progress.stage(progress_id, "reading", f"{len(pool[:limit])} passages")

    extra = ({"labelled_passages": labelled_passages(
        question, min(limit, LABELLED_LIMIT), document_id, allowed_document_ids)}
        if labelled else {})
    return {
        "query": asked,
        "mode": "hybrid" if dense_hits else "keyword_only",
        "reranked": reranked,
        "keyword_candidates": keyword_hits,
        "dense_candidates": dense_hits,
        "total": len(pool),
        "seconds": timer.seconds(),
        "timings": timings,
        # Stated so a reordering is auditable rather than mysterious.
        "heading_precedence": precedence_note,
        "identifier_kept": identifier_note,
        # The field cleared nothing but the floor's own exemption: every
        # passage here scored below RELEVANCE_FLOOR and is shown anyway,
        # because refusing a question the corpus may answer is the worse
        # defect. A caller presenting these must say so.
        "low_confidence": low_confidence,
        "relevance_floor": RELEVANCE_FLOOR,
        "document_cap": MAX_PASSAGES_PER_DOCUMENT,
        # {word as typed: word as the corpus spells it}, when a keyword miss
        # was retried tolerantly. Empty for a query that needed no help.
        "spelling_corrections": corrections,
        "synonyms_searched": synonyms,
        # A dropped candidate now has a reason attached. `total` still counts
        # what survived, so a candidate below `limit` is accounted for by the
        # difference between `total` and the number of hits, not by this list:
        # it was not dropped, only not asked for.
        "shortlist_excluded": evicted,
        # Report-only, like shortlist_excluded. Not on the HTTP surface.
        "document_census": census,
        "hits": [c.to_dict() for c in pool[:limit]],
        **extra,
    }


def _ranked_field(question: str, candidates: int | None, document_id: str | None, rerank: bool, dense: bool, *,
                  allowed_document_ids: frozenset[str], progress_id: str | None,
                  soft_identifiers: tuple[str, ...] | list[str], rerank_candidates: int | None) -> dict:
    """The ranked field of `question` in this scope, built once and kept (see `_fields`). Never handed out to be changed: the
    caller copies the order and the reported lists before it changes them."""
    ttl = SEARCH_CACHE_SECONDS
    key = None
    if ttl > 0:
        try:
            stamp = _STAMP.get() or _library_stamp()
            key = (normalise_question(question), candidates or settings.search_candidates,
                   rerank_candidates or settings.rerank_candidates, document_id, bool(rerank), bool(dense),
                   tuple(soft_identifiers), _scope_hash(frozenset(allowed_document_ids)), stamp)
        except (sqlite3.Error, OSError):  # a memory problem never breaks a search
            key = None
    if key is None:
        return _build_field(question, candidates, document_id, rerank, dense, allowed_document_ids=allowed_document_ids,
                            progress_id=progress_id, soft_identifiers=soft_identifiers, rerank_candidates=rerank_candidates)
    leader = None
    while leader is None:
        with _cache_lock:
            hit = _fields.get(key)
            if hit is not None and time.monotonic() - hit[0] <= ttl:
                _fields.move_to_end(key)
                return hit[1]
            running = _building.get(key)
            if running is None:
                leader = _building[key] = threading.Event()
                break
        # THE SAME FIELD IS BEING BUILT NOW (twenty people, one question): wait for it rather than build it again beside it on
        # the same cores; a bounded wait, then this caller builds its own
        if not running.wait(FIELD_WAIT_SECONDS):
            break
    left_out = acronyms.left_out()
    try:
        field = _build_field(question, candidates, document_id, rerank, dense, allowed_document_ids=allowed_document_ids,
                             progress_id=progress_id, soft_identifiers=soft_identifiers, rerank_candidates=rerank_candidates)
        if acronyms.left_out() == left_out and not (rerank and field["pool_before_rerank"] and not field["reranked"]):
            with _cache_lock:
                _fields[key] = (time.monotonic(), field)
                _fields.move_to_end(key)
                while len(_fields) > SEARCH_CACHE_MAX:
                    _fields.popitem(last=False)
        return field
    finally:
        if leader is not None:
            with _cache_lock:
                if _building.get(key) is leader:
                    del _building[key]
            leader.set()


def _build_field(question: str, candidates: int | None, document_id: str | None, rerank: bool, dense: bool, *,
                 allowed_document_ids: frozenset[str], progress_id: str | None,
                 soft_identifiers: tuple[str, ...] | list[str], rerank_candidates: int | None) -> dict:
    """Hybrid retrieval up to the field `_search` cuts its `limit` from: the keyword and dense sides, fusion, the
    cross-encoder, ordering rules, separation, the relevance floor and the document cap, and the per-document census."""
    timings: dict[str, float] = {}
    candidates = candidates or settings.search_candidates
    # How many fused candidates the reranker reads: the setting, unless the caller asks for a wider shortlist (the technical-query reach).
    shortlist_size = rerank_candidates or settings.rerank_candidates

    # Everything that scores sees the normalised question. The original is
    # kept for the response (`_search`), so the reader is always shown what they typed.
    question = normalise_question(question)

    t = Timer()
    # Filled in by fts_index.search when a word the corpus does not contain was
    # retried against the spelling the index does have. Reported, never
    # hidden: the reader is told what was actually searched.
    corrections: dict[str, str] = {}
    # The engineering synonyms fts_index.search OR-s in for this question
    # (app/glossary.py). Reported like the corrections, never hidden.
    synonyms = {word: list(phrases)
                for word, phrases in glossary.expansions(question).items()}
    keyword_hits = _keyword_candidates(
        question, candidates, document_id, allowed_document_ids,
        corrections, soft_identifiers,
    )
    timings["keyword_ms"] = round(t.elapsed * 1000, 2)

    dense_hits: list[dict] = []
    if dense:
        t = Timer()
        dense_hits = dense_search(
            question, limit=candidates, document_id=document_id,
            allowed_document_ids=allowed_document_ids,
        )
        timings["dense_ms"] = round(t.elapsed * 1000, 2)

    fused = rrf_fuse(keyword_hits, dense_hits)
    rows = _hydrate(list(fused))

    # Every candidate that entered the RRF pool and did not come back out is
    # recorded here with a reason. This was the pipeline's one unaccounted
    # loss: a document could contribute candidates, lose all of them, and the
    # result was indistinguishable from that document having matched nothing
    # at all. A coverage report built on the second reading would be wrong,
    # and there was no way to tell from the response which reading applied.
    evicted: list[dict] = []

    #: How many candidates each document contributed to the RRF pool, counted
    #: here because this is the only place the whole field exists - the same
    #: reason `separation` is computed here rather than downstream. A document
    #: with 0 is a document that genuinely matched nothing.
    contributed: collections.Counter[str] = collections.Counter()

    pool: list[Candidate] = []
    for chunk_id, meta in fused.items():
        row = rows.get(chunk_id)
        # a chunk that has since been excluded or re-chunked must not surface
        if row is None or not row["retrievable"]:
            evicted.append(_eviction(
                chunk_id,
                None if row is None else row["document_id"],
                meta.get("rrf"),
                "chunk_no_longer_exists" if row is None else "not_retrievable",
            ))
            continue
        contributed[row["document_id"]] += 1
        pool.append(
            Candidate(
                chunk_id=chunk_id,
                document_id=row["document_id"],
                filename=row["filename"],
                section=row["section"],
                page_start=row["page_start"],
                page_end=row["page_end"],
                text=row["text"],
                text_source=row["text_source"],
                ocr_min_conf=row["ocr_min_conf"],
                ocr_alphabet_violations=row["ocr_alphabet_violations"] or 0,
                ocr_alphabet_sample=row["ocr_alphabet_sample"],
                # rows from a caller that selects no context (older fakes,
                # older databases) simply carry none
                context=row["context"] if "context" in row.keys() else None,
                locator=row["locator"] if "locator" in row.keys() else None,
                keyword_rank=meta.get("keyword_rank"),
                dense_rank=meta.get("dense_rank"),
                bm25=meta.get("bm25"),
                cosine=meta.get("cosine"),
                rrf=meta["rrf"],
            )
        )

    apply_identifier_boost(question, pool, soft_identifiers)
    _apply_conflict_penalty(pool)
    pool = deduplicate(pool, evicted)
    # heading_declares is a TIEBREAK here, not a score.
    #
    # It has to be in this sort as well as in apply_heading_precedence, because
    # precedence only runs on the reranked path and this is the ordering used
    # when the reranker is unavailable. Converting the old additive boost to
    # precedence removed heading authority from the RRF-only path entirely,
    # leaving annex A.1 tied with annex A.4 at 0.035 - which would quote system
    # 4's film thickness as system 1's, the exact defect the rule exists for.
    pool.sort(key=lambda c: (-c.score, not c.heading_declares))

    # Recorded HERE, when the reranker is about to run, rather than guessed
    # from a clock on the client. See progress.py.
    reranked = False
    pool_before_rerank = bool(pool)
    if rerank and pool:
        progress.stage(progress_id, "reranking",
                       f"{min(len(pool), shortlist_size)} of "
                       f"{len(pool)} candidates")
        from . import reranker

        t = Timer()
        shortlist = pool[:shortlist_size]
        # Recorded before the rerank runs, so the record is of the cut itself
        # and does not depend on the reranker having produced scores. If the
        # reranker returns nothing the pool is left whole below, and these
        # candidates were never actually dropped - so the record is discarded
        # with them.
        cut = [
            _eviction(c.chunk_id, c.document_id, c.rrf, "displaced_before_rerank")
            for c in pool[shortlist_size:]
        ]
        # rerank on heading + body, so the cross-encoder can see which coating
        # system, clause or annex a passage belongs to
        scored = reranker.rerank(
            question, [(c.chunk_id, c.searchable_text) for c in shortlist]
        )
        # ENGINEERING SYNONYMS, ON THE RERANK SCALE (app/glossary.py). The
        # cross-encoder scores meaning against WORDING: "how humid" scored
        # below the credibility floor against the relative-humidity clause it
        # was about. The question is also scored as the document words it and
        # each passage keeps the HIGHER of the two - a passage that fits
        # neither wording still scores low, so an absent answer stays absent.
        # Only when an entry fired; reported as `synonyms_searched`.
        worded = glossary.rewrite(question) if synonyms else None
        # The same for abbreviations: the question spelled out / abbreviated
        # the way this library writes it (app/acronyms.py), highest score wins.
        rewordings = ([worded] if worded else []) + acronyms.rewrites(
            question, document_id, allowed_document_ids=allowed_document_ids)
        for alt in rewordings:
            if not scored:
                break
            also = dict(reranker.rerank(
                alt, [(c.chunk_id, c.searchable_text) for c in shortlist]))
            scored = [(cid, max(score, also.get(cid, score))) for cid, score in scored]
        timings["rerank_ms"] = round(t.elapsed * 1000, 2)
        if scored:
            reranked = True
            by_id = dict(scored)
            for c in shortlist:
                # Only the decimal row-key boost is on this scale. The RRF
                # identifier boost used to be added here too, and at <= 0.016
                # against a -11..+10 field it could not move anything - so
                # the comment that stood here ("a plausible passage that
                # omits the identifier cannot displace the one that names
                # it") was false. The identifier now acts on the rerank
                # scale in apply_identifier_rerank_boost, and the final top k
                # is guaranteed a match by keep_identifier_match.
                c.rerank_score = by_id.get(c.chunk_id, float("-inf")) + c.numeric_boost

            # Only the shortlist was reranked, and the two scales are not
            # comparable: an unrelated passage scores about -11 from the
            # cross-encoder while an unreranked candidate keeps a raw RRF of
            # about 0.012. Mixing them let a leftover candidate outrank every
            # properly scored one - and because its RRF sat just above the
            # fallback threshold, an unanswerable question returned a
            # confident-looking passage instead of refusing.
            pool = shortlist
            evicted.extend(cut)
            _apply_conflict_penalty(pool, reranked=True)
            apply_identifier_rerank_boost(pool)
            pool.sort(key=lambda c: -c.score)

    # A definition outranks a usage, when one was asked for. Applied last and
    # as an ordering rule rather than a score, so it cannot leak into the
    # credibility threshold: a passage promoted here still had to be retrieved
    # and scored on its own merits first.
    if promote_definitions(question, pool):
        pool.sort(key=lambda c: (not c.defines_term, -c.score))

    # And within the noise band, an authoritative heading beats a passing
    # mention. Ordering again, never a score.
    precedence_note = apply_heading_precedence(pool) if reranked else None


    # Separation from the winner, computed against the WHOLE candidate field
    # and carried on each hit.
    #
    # It has to be computed HERE because this is the only place the full field
    # exists. Recomputing it downstream from the returned slice made it
    # degenerate: with three hits the median IS the second one, so the second
    # passage's separation came out as exactly 1.000 every time and a correct
    # two-page answer was cut to one. A normaliser whose denominator depends on
    # how many rows the caller asked for is not a normaliser.
    field = [c.rerank_score for c in pool if c.rerank_score is not None]
    if len(field) >= _MIN_FIELD_FOR_SEPARATION:
        top_score = field[0]
        for c in pool:
            if c.rerank_score is not None:
                c.separation = scores.separation(top_score, c.rerank_score, field).value

    # THEN the two rules that decide what the field is allowed to CONTAIN.
    # Both run last: after every reordering, because each takes the order as
    # given, and after `separation`, which is computed against the whole scored
    # field on purpose - measuring a passage's distance from the winner using
    # only the passages that survived a cut is the degenerate denominator that
    # made every second place come out at exactly 1.000.
    low_confidence = False
    if pool:
        pool, low_confidence = apply_relevance_floor(pool, dropped=evicted)
        pool = apply_document_cap(pool, dropped=evicted)
    # A per-document census of what survived, for coverage reporting. Built
    # from the final pool, so `best_rerank_score` is None on the unreranked
    # path rather than 0.0 - a 0.0 sits above RELEVANCE_FLOOR and would read
    # as credible when in fact nothing scored it.
    census: dict[str, dict] = {
        doc_id: {"candidates": n, "shortlisted": 0, "best_rerank_score": None}
        for doc_id, n in contributed.items()
    }
    for c in pool:
        row = census.setdefault(
            c.document_id,
            {"candidates": 0, "shortlisted": 0, "best_rerank_score": None},
        )
        row["shortlisted"] += 1
        if c.rerank_score is not None:
            best = row["best_rerank_score"]
            if best is None or c.rerank_score > best:
                row["best_rerank_score"] = c.rerank_score


    return {
        "question": question,
        "pool": tuple(pool),
        "pool_before_rerank": pool_before_rerank,
        "keyword_candidates": len(keyword_hits),
        "dense_candidates": len(dense_hits),
        "reranked": reranked,
        "heading_precedence": precedence_note,
        "low_confidence": low_confidence,
        "timings": timings,
        "spelling_corrections": corrections,
        "synonyms_searched": dict(synonyms),
        "shortlist_excluded": evicted,
        "document_census": census,
    }


#: The most labelled passages one search shows beside its hits.
LABELLED_LIMIT = 5


def labelled_passages(question: str, limit: int, document_id: str | None,
                      allowed_document_ids: frozenset[str]) -> list[dict]:
    """Searchable passages that are not body text - a contents page, a header, a
    short fragment, a loose table piece (`chunker.LABELLED`) - that hold the
    question's words, in keyword order, each with its label.

    The SAME scope as the hits (`fts_index.search` narrows it to what the caller
    may read and to searchable documents, inside the SQL), the same question; a
    genuine duplicate is never here (it stays 0). Shown APART from the hits and
    never ranked among them: a contents line holds a clause's words without its
    requirement, so it must not displace the clause."""
    if limit <= 0:
        return []
    found = fts_index.search(question, limit=limit, document_id=document_id,
                             allowed_document_ids=allowed_document_ids, labelled=True)
    rows = _hydrate([h["chunk_id"] for h in found])
    out = []
    for h in found:
        row = rows.get(h["chunk_id"])
        # a row since re-chunked into body text (or out) is not a labelled passage any more
        if row is None or row["retrievable"] != chunker.LABELLED:
            continue
        out.append({
            "chunk_id": row["id"], "document_id": row["document_id"], "filename": row["filename"],
            "section": row["section"], "page_start": row["page_start"], "page_end": row["page_end"],
            "locator": row["locator"], "text": row["text"], "text_source": row["text_source"],
            "label": chunker.search_label(row["kind"], row["quality_flags"]),
            "bm25": None if h.get("bm25") is None else round(h["bm25"], 4),
        })
    return out
