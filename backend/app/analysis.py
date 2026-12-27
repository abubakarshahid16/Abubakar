"""The three engines joined to retrieval, the model and the access scope.

`synthesis.py` and `claims.py` are pure: they take evidence and a `generate`
callable and know nothing about SQLite, HTTP or Ollama. That is what let them
be developed and tested in isolation, and it is worth keeping - so everything
impure lives here, in one file, and the engines stay free of it.

WHAT AN EVIDENCE ITEM IS. `evidence_id` is
`sha256(document_id|page_start|page_end|section|exact_span)[:16]` and is
deliberately NOT a chunk id: chunk ids change when a document is re-chunked,
and a citation that moves when the chunker is retuned is not a citation. Two
identical spans on the same page of the same document are the same evidence,
which is the property a cross-document comparison needs.

WHY THE SPAN IS THE WHOLE PASSAGE. `exact_span` is what the reader is shown in
serif on a quote rule, and what every generated number is checked against. It
must be text that appears in the document verbatim, so it is the chunk's own
text and never a summary, a join or a reflow of it.

SCOPE. Every entry point takes an `AccessScope` and passes it to `search()`,
which filters before selection rather than after. Nothing here re-derives
authorisation, and nothing here accepts a document id from the caller that has
not been through `require_document`.
"""

from __future__ import annotations

import collections
import hashlib
import math
import re
import sqlite3
import threading
import time

# Imported for its EXCEPTION TYPES only - `_generate_or_refuse` below turns an
# httpx error into `ModelUnavailable`. This module no longer constructs a
# client or formats a model URL; both live in `model_transport`, which is the
# only module in `app/` allowed to (tests/test_socket_containment.py).
import httpx

from . import access, acronyms, answer_model_choice, claims, market, model_transport, search as search_mod, synthesis
from . import merged_view, reading_state
from .work_budget import WorkBudget
from .config import settings
from .db import connect

COLLECTION_MAX_DOCUMENTS = 20
COLLECTION_MAX_CHUNKS = 6000
COLLECTION_MAX_WORDS = 900
#: Claude reads many passages in one call: a summary of twenty papers of thirty pages each is a few dozen calls on Claude, not the
#: local model's four passages a call (measured 2 Dec 2026: on four a call, twenty papers of ten pages each passed the 100-call limit
#: and were refused). The local model keeps its own sizes.
CLAUDE_COLLECTION_BATCH = 40
CLAUDE_COLLECTION_PROMPT_TOKENS = 24000
_SUMMARY_WORDS = re.compile(r"\b(\d{2,4})\s*[- ]?words?\b", re.IGNORECASE)
_SUMMARY_PAGES = re.compile(r"\b(\d+|one|two)\s*[- ]?pages?\b", re.IGNORECASE)
_COLLECTION_COUNT_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20,
}
_COLLECTION_COUNT = re.compile(
    r"\b(\d+|" + "|".join(_COLLECTION_COUNT_WORDS) +
    r")\s+(?:documents?|files?|pdfs?)\b", re.IGNORECASE)

#: What the plan asks for that this build does not produce. Named on the
#: result so a missing section is visible as missing rather than as an empty
#: one - the same rule the PDF follows on its first page.
NOT_IMPLEMENTED = [
    "conflict resolution across revisions (documents carry no revision or "
    "approval status)",
    # The market line is NOT written here: it states what this build does
    # about the internet, so it is derived from the same settings that decide
    # it (`market_line`). It was the literal "this machine is offline",
    # printed in four API responses whether or not egress was switched on
    # (review finding, 2026-10-02).
    None,
    "analysis lifecycle and cancellation (there is no analyses table)",
]


def market_line() -> str:
    """The public-market-research gap, worded from the settings that decide it
    (`market.egress_state`), never from a literal."""
    state = market.egress_state()
    if state["web_search_enabled"] and state["allow_public_egress"]:
        return ("public market research (not part of this analysis; it runs only "
                "when a search is approved from the market panel)")
    if state["web_search_enabled"]:
        return ("public market research (switched on, but this deployment does not "
                "allow traffic to leave the machine, so nothing is sent; the panel "
                "shows a labelled sample)")
    return ("public market research (switched off in this build's settings; the "
            "panel shows a labelled sample)")


def not_implemented_sections() -> list[str]:
    return [market_line() if item is None else item for item in NOT_IMPLEMENTED]


def evidence_id(hit: dict) -> str:
    """Stable across re-chunking, because it is derived from what is quoted."""
    key = "|".join((
        str(hit.get("document_id") or ""),
        str(hit.get("page_start") or ""),
        str(hit.get("page_end") or ""),
        str(hit.get("section") or ""),
        str(hit.get("text") or ""),
    ))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def to_evidence(hit: dict) -> dict:
    """A retrieval hit as an evidence item.

    `exact_span` is the chunk's own text, unmodified.
    """
    return {
        "evidence_id": evidence_id(hit),
        "chunk_id": hit.get("chunk_id"),
        "document_id": hit["document_id"],
        "filename": hit["filename"],
        "page_start": hit["page_start"],
        "page_end": hit["page_end"],
        "section": hit.get("section"),
        "exact_span": hit.get("text") or "",
        "text_source": hit.get("text_source") or "extracted",
        "ocr_min_conf": hit.get("ocr_min_conf"),
        "ocr_alphabet_violations": hit.get("ocr_alphabet_violations") or 0,
        "relevance_score": hit.get("rerank_score"),
        # WHICH SCALE, not just the number. A rerank score and an RRF score are
        # not comparable, and a bare figure would invite the comparison this
        # system forbids. None when nothing scored it - never 0.0, which sits
        # above the -3.0 floor and would read as credible.
        "relevance_score_type": "rerank" if hit.get("rerank_score") is not None else None,
    }


#: A filename or its stem, as a whole token. "doc17.pdf" and "doc17" both name
#: doc17.pdf; "17 mm" names nothing, because a bare number is a measurement and
#: the stem has to appear as written. Case-insensitive: nobody types NORSOK the
#: way the file is spelled.
def named_documents(question: str, filenames: list[str]) -> list[str]:
    """The corpus filenames the question mentions, in corpus order.

    Nothing in the system parsed document names out of a question before
    this (#82, R.2). Retrieval took a global top-k, so "compare doc17.pdf and
    doc20.pdf" could - and did - gather eight passages of which every doc20
    one ranked below the budget line.
    """
    q = question.lower()
    named: list[str] = []
    for filename in filenames:
        stem = filename.rsplit(".", 1)[0].lower()
        if len(stem) < 3:
            continue
        pattern = rf"(?<![\w.]){re.escape(stem)}(?:\.{re.escape(filename.rsplit('.', 1)[-1].lower())})?(?![\w.])"
        if re.search(pattern, q):
            named.append(filename)
    return named


def interleave_by_document(evidence: list[dict], names: list[str]) -> list[dict]:
    """Reorder so every NAMED document reaches the front before any repeats.

    The context budget keeps a PREFIX of this list and drops the rest, and the
    [S#] markers are positional - so the only safe place to fix "the second
    named document was cut entirely" is here, before the list is numbered.
    Round-robin across the named documents in the order the question named
    them, each document's passages in their original rank; then everything the
    question did not name, in rank order. Nothing is dropped and nothing is
    duplicated: an unnamed document may still be relevant, it just may not
    crowd out one the reader asked about.
    """
    if not names:
        return evidence
    buckets = {n: [e for e in evidence if e.get("filename") == n] for n in names}
    rest = [e for e in evidence if e.get("filename") not in buckets]
    out: list[dict] = []
    while any(buckets.values()):
        for n in names:
            if buckets[n]:
                out.append(buckets[n].pop(0))
    return out + rest


def _corpus_filenames(scope: access.AccessScope) -> list[str]:
    """Filenames the caller may read. A name the caller cannot see is not a
    name they can ask about, so the scope bounds the match as well."""
    ids = sorted(scope.allowed_document_ids)
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    out: list[str] = []
    # BOTH names (WP011): the automatic one and a person's shown name (non-empty), for matching and for the outbound-phrase strip
    for r in connect().execute(
            f"SELECT filename, display_name FROM documents WHERE id IN ({marks}) ORDER BY filename", ids):
        out.extend(n for n in (r["filename"], r["display_name"]) if n)
    return list(dict.fromkeys(out))


def _as_shown(scope: access.AccessScope, names: list[str]) -> list[str]:
    """The named documents under their SHOWN name (what evidence labels carry), in the order named, once each."""
    if not names:
        return names
    ids = sorted(scope.allowed_document_ids)
    if not ids:
        return names
    marks = ",".join("?" * len(ids))
    shown = {}
    try:
        rows = connect().execute(f"SELECT filename, display_name FROM documents WHERE id IN ({marks})", ids).fetchall()
    except sqlite3.Error:
        return names
    for r in rows:
        label = r["display_name"] or r["filename"]
        shown.setdefault(r["filename"], label)
        if r["display_name"]:
            shown.setdefault(r["display_name"], label)
    return list(dict.fromkeys(shown.get(n, n) for n in names))


# ------------------------------------------------- named-document narrowing


def named_document_ids(
    scope: access.AccessScope, filenames: list[str]
) -> frozenset[str]:
    """The ids of these filenames, INTERSECTED with the caller's own scope.

    Naming a file in a question is a way of saying "look here", and it must
    never be a way of saying "look somewhere I am not allowed". So the scope
    bounds the lookup twice: `id IN (allowed)` inside the SQL, and an
    intersection with `allowed_document_ids` on the way out. Either alone
    would be correct; both are here because this is the one function in the
    analysis path that turns text the client wrote into a document id, and a
    single missed bound would make the question box an access-control
    surface. It is an intersection in both directions - there is no code path
    here that can produce an id the scope did not already contain.

    A filename that does not exist, or exists and is not granted, resolves to
    nothing and is simply not in the returned set. The caller then narrows to
    what survived, or - if nothing did - does not narrow at all.
    """
    ids = sorted(scope.allowed_document_ids)
    if not filenames or not ids:
        return frozenset()
    name_marks = ",".join("?" * len(filenames))
    id_marks = ",".join("?" * len(ids))
    try:
        rows = connect().execute(
            f"""SELECT id FROM documents
                WHERE (filename IN ({name_marks}) OR display_name IN ({name_marks}))
                  AND id IN ({id_marks})""",
            [*filenames, *filenames, *ids],
        ).fetchall()
    except sqlite3.Error:
        # A lookup that cannot run must not narrow anything: the fallback is
        # the caller's full authorised scope, which is what the question would
        # have been answered against had it named no documents at all. Failing
        # closed here would turn a database hiccup into an empty answer, and a
        # false refusal is the worse defect. It cannot fail OPEN, because the
        # only thing this function can do is shrink a set it never widens.
        return frozenset()
    return frozenset(r["id"] for r in rows) & scope.allowed_document_ids


def unresolved_names(scope: access.AccessScope, filenames: list[str]) -> list[str]:
    """The named files that resolve to NO document the caller may read
    (misspelt, absent, not granted, or a lookup that failed). Each is a
    document the answer did not examine."""
    unresolved = []
    for name in filenames:
        if not named_document_ids(scope, [name]):
            unresolved.append(name)
    return unresolved


def narrow_to_named(
    scope: access.AccessScope, filenames: list[str]
) -> tuple[frozenset[str], bool]:
    """`(ids to search, whether the narrowing applied)`.

    MEASURED (full corpus, keyword side): "compare design submittal
    percentages in doc13.pdf and doc16.pdf" at limit=24 was answered from a
    13-document candidate set, and a maths textbook won top-1 on the bare word
    "design". When the question names the documents, the other eleven are not
    competing evidence - they are noise the reader did not ask for.

    Three rules, in this order:
      * the question named nothing -> no narrowing;
      * some names resolved -> narrow to those, intersected with the scope;
      * nothing resolved (misspelt, absent, or not granted) -> no narrowing,
        because an empty answer is worse than a broad one.
    """
    if not filenames:
        return scope.allowed_document_ids, False
    named = named_document_ids(scope, filenames)
    if not named:
        return scope.allowed_document_ids, False
    return named, True


# ---------------------------------------------------------- per-document cap


#: How much deeper than the caller's limit the analysis path retrieves.
#:
#: The cap below can only redistribute slots among the passages retrieval
#: actually returned, so it needs a field wider than the number of slots or it
#: has nothing to promote INTO them. `search()` scores its whole pool and then
#: slices `pool[:limit]`, so asking for more of an already-scored pool costs no
#: extra keyword, dense or rerank work - it returns more of what it computed.
#: (On the reranked path the pool itself is bounded by
#: `settings.rerank_candidates`, so the effective depth is whichever is
#: smaller; this widens the field where there is a field to widen.)
ANALYSIS_OVERFETCH = 3

#: The screen sends `limit`: 8 for Quick, 24 for Comprehensive
#: (AnalysisModeScreen.tsx). Until now both ran the same single generation, and
#: the larger number bought the reader LESS.
#:
#: MEASURED, live: "do your deep analysis find all structural models from all
#: documents" in Comprehensive returned "the model reported the sources do not
#: support a summary", and the AI recommendation then correctly stayed silent
#: because it is gated on cited summary sentences. The SAME question had
#: answered minutes earlier on 9 passages. Qwen3.5:4b at num_ctx 4096 on a 15 W
#: CPU DECLINES rather than crashing when the prompt is too large, so the
#: failure arrives looking like a judgement about the evidence.
#:
#: `synthesis._fit` reserves prompt budget for the header of every source it is
#: handed - ~52 tokens each, because the tokenizer charges digits one at a time
#: - including the sources it is about to drop. Twenty-four headers reserve
#: ~1,250 tokens of a 3,846 token budget for passages the model never sees.
#:
#: So the modes are made to mean what they say. Quick is one pass over the top
#: QUICK_PASSAGES. Comprehensive is a map-reduce: every document that has a
#: passage gets its own summary, and the final call runs over those. No
#: frontend change - `limit` already carries the distinction.
QUICK_PASSAGES = 8

#: One document may supply at most a third of the candidate passages.
#:
#: MEASURED: "compare design submittal percentages in doc13.pdf and
#: doc16.pdf" at limit=24 gave doc16 EIGHTEEN of the 24 slots - pages 2, 19,
#: 21, 24, 29, 32, 35, 37 - and doc16 p.18, which carries the clause the
#: question was about ("a draft submission (usually at least a 50% design
#: submission)"), was not among them. One document ate the candidate set and
#: hid its own answer inside itself. Downstream, gap analysis saw doc13's
#: percentage clause and nothing from doc16, and truthfully reported that only
#: one document spoke to the facet - a compliance gap that does not exist.
#:
#: A third is chosen against that measurement: at limit=24 it is 8, less than
#: half of the 18 that caused the failure, and it leaves two thirds of the set
#: for everything else, so a two-document comparison cannot be reduced to a
#: monologue. It is deliberately not a half: a half would have permitted 12 of
#: 24, which is still one document holding the majority of the evidence a
#: cross-document comparison is built from.
#:
#: It is a SHARE, not a count, so it tracks whatever limit the route asks for.
PER_DOCUMENT_SHARE = 3

#: Below this, a share is not a useful quantity: at limit=8 a third is 2.67,
#: and a document that legitimately answers in three consecutive clauses would
#: lose one to arithmetic. Two is the floor only where the share is smaller.
MIN_PER_DOCUMENT = 2


def per_document_cap(limit: int) -> int:
    """The most passages any one document may supply at this limit."""
    return max(MIN_PER_DOCUMENT, math.ceil(max(limit, 1) / PER_DOCUMENT_SHARE))


def is_comprehensive(limit: int) -> bool:
    """Whether this request asked for more than one pass can honestly carry."""
    return limit > QUICK_PASSAGES


def contributing_documents(hits: list[dict]) -> int:
    """How many distinct documents put a passage in this field."""
    return len({str(h.get("document_id") or "") for h in hits})


def document_shares(hits: list[dict]) -> dict[str, int]:
    """How many passages each document supplied. Reported, so a share that
    exceeded the cap is visible rather than silent."""
    counts: collections.Counter[str] = collections.Counter(
        str(h.get("filename") or h.get("document_id") or "") for h in hits)
    return dict(counts)


def cap_per_document(hits: list[dict], limit: int) -> list[dict]:
    """At most `per_document_cap(limit)` passages per document.

    THE INVARIANT, precisely, because the first version of this got it wrong.

      (a) TOTAL. The result is never empty when `hits` is not, and never
          longer than `limit`. It is `min(limit, SUM over documents of
          min(cap, that document's passages))`.
      (b) SHARE. No document supplies more than `cap` - unless only ONE
          document contributed candidates at all, in which case the cap is
          LIFTED to `limit`, because a cap exists to stop one document
          crowding out another and there is no other.

      WHICH WINS. (b) wins. Where the cap and the requested total conflict,
      the result comes back SHORT rather than topped back up.

    WHY, MEASURED. The first version filled the leftover slots from the
    next-best passages of whatever remained, and since one document dominated
    the pool the fill handed the slots straight back to it: at limit=24 with
    cap=8, doc13 supplied 20 of 24 and doc16 supplied 4 - and on a question
    naming doc15 and doc16, doc16 supplied 15 of 16. The cap was reported in
    the metadata and enforced nowhere, which is the exact mechanism that hid
    doc16 p.18 in the first place. A cap that is topped back up is decoration.

    There is nothing to fill from. The first pass takes every document's best
    IN RANK ORDER, so a document under its cap has no passages left over: the
    only passages held back belong to documents already at the cap, and
    admitting those is precisely what (b) forbids. The one case where it is
    not forbidden - a single-document field - is handled by lifting the cap,
    which is honest about what it is doing and is recorded by the caller.
    """
    if not hits:
        return []
    cap = limit if contributing_documents(hits) < 2 else per_document_cap(limit)
    taken: collections.Counter[str] = collections.Counter()
    kept: list[dict] = []
    for hit in hits:
        document = str(hit.get("document_id") or "")
        if taken[document] < cap:
            taken[document] += 1
            kept.append(hit)
        if len(kept) == limit:
            break
    return kept


# ------------------------------------------------------- percentage intent


#: The question is about a proportion. "%" is included as a bare character
#: because that is how an engineer writes it in a question box.
_PERCENTAGE_QUESTION = re.compile(r"%|\bper\s?cent\b|\bpercent(?:s|age|ages)?\b", re.I)

#: A numeric percent AS IT APPEARS IN A DOCUMENT: "50%", "35 %", "50 per cent".
#: This is the marker the word "percentage" does not carry and the clause does.
_PERCENTAGE_IN_TEXT = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:%|per\s?cent\b|percent\b)", re.I)

#: Percent-bearing terms for the SUPPLEMENTARY retrieval call. Two-digit and
#: three-digit only: `fts_index.build_match_query` keeps word tokens of two
#: characters or more, so "5%" would contribute nothing, and the FTS5
#: tokenizer does not index "%" itself - "50%" in a document is the token
#: "50". These are the round figures a design-submittal schedule is written
#: in; they are OR-ed into the query, never required.
_PERCENTAGE_TERMS = (
    "10", "15", "20", "25", "30", "35", "40", "45", "50",
    "60", "65", "70", "75", "80", "90", "95", "100", "percent",
)

#: Words that say nothing about what a question is ABOUT. Small and local on
#: purpose: `lexical.distinctive_terms` is the richer notion of this, and it
#: reads the acronym tables, which is a database dependency this filter does
#: not need and must not acquire.
_NOT_A_SUBJECT = frozenset("""
about across also and any are been between both but compare compared
comparison does each for from give have how into list many more most much
must only over said same shall should than that the their them then there
these this those used using what when where which while with your
""".split())


def percentage_intent(question: str) -> bool:
    """Is this question asking about a proportion?"""
    return bool(_PERCENTAGE_QUESTION.search(question))


def carries_percentage(text: str) -> bool:
    """Does this passage state a proportion AS A NUMBER?

    The predicate the word "percentage" does not satisfy and "a 50% design
    submission" does. Public because it is the claim both the widening below
    and its regression test are about.
    """
    return bool(_PERCENTAGE_IN_TEXT.search(text or ""))


def _subject_terms(text: str) -> frozenset[str]:
    """Lowercased content words of four letters or more.

    Digits are excluded from the token, which is why "doc13.pdf" yields
    nothing: a filename is a place to look, not a subject to match on.
    """
    return frozenset(
        w for w in re.findall(r"[a-z][a-z\-/]{3,}", text.lower())
        if w not in _NOT_A_SUBJECT
    )


#: How deep the recall pass reads. `settings.search_candidates` (30) is tuned
#: for a question whose words are in the passage; this pass is looking for a
#: NUMBER in a document of several hundred pages, and measured, the clause it
#: exists to find sits at bm25 rank 44 within its own document. Read past it.
PERCENTAGE_RECALL_CANDIDATES = 250


def percentage_recall(
    question: str,
    hits: list[dict],
    allowed_document_ids: frozenset[str],
    document_id: str | None,
    limit: int,
    *,
    targets: list[str | None] | None = None,
) -> list[dict]:
    """Extra percent-bearing candidates, appended behind everything retrieved.

    THE DEFECT. "compare design submittal percentages in doc13.pdf and
    doc16.pdf" has to be able to reach "a draft submission (usually at least a
    50% design submission)" - a clause that contains no form of the word
    "percentage" at all. The literal-word overlap that ranks it is absent, so
    on the measured run it never entered the kept set and gap analysis was told
    only one document spoke to the facet.

    WHY A SECOND CALL RATHER THAN A CHANGED QUERY. Rewriting the question -
    adding percent terms to the query the reranker and the primary ordering are
    built from - changes what the question MEANS: "submittal percentages"
    would start scoring against "50" and "100" as if the reader had asked
    about those numbers. The primary retrieval here is untouched, keeps its own
    ordering, and this is a strictly ADDITIVE second pass whose results arrive
    behind it. `fts_index.py` is not modified: the widening is entirely in the
    argument this call passes.

    WHY IT CANNOT FLOOD THE SET. A supplementary hit is kept only if it
    satisfies all three of:
      * it is not already in the primary field;
      * its text carries a NUMERIC percent - which is the whole claim being
        made about it, so a passage without one has no business arriving on a
        query it was retrieved by number;
      * it shares a subject term with the question, the same standard the
        primary OR query applies. Without this, "35" would retrieve a chalking
        rating and a page number.
    """
    wanted = _subject_terms(question)
    seen = {evidence_id(h) for h in hits}
    per_document = per_document_cap(limit)
    widened = " ".join((question, *_PERCENTAGE_TERMS))
    added: list[dict] = []
    for target in (targets if targets is not None else [document_id]):
        # DEEP, LEXICAL, AND PER DOCUMENT. Every argument here was chosen
        # against a measurement on the real 13-document corpus, for the
        # clause "a draft submission (usually at least a 50% design
        # submission)" on doc16 p.18:
        #
        #   * WITHIN DOC16 ALONE it is bm25 rank 75 of 94 matches on the
        #     question, and rank 44 of 94 with the percent terms appended. The
        #     default candidate pool is `settings.search_candidates` = 30, so
        #     the clause was never RETRIEVED at all - it does not even appear
        #     in `shortlist_excluded`, because nothing ever shortlisted it.
        #     Hence `candidates`, deep.
        #   * rerank=False. Reranking re-imposes the `rerank_candidates` (16)
        #     shortlist cut by RRF order, which is the cut that hides the
        #     clause; and measured, the cross-encoder given a question with
        #     eighteen bare numbers appended ranked the clause out of the top
        #     six even when it was in the pool. This pass is asked for RECALL,
        #     and what decides admission is the filter below, not an ordering.
        #   * dense=False. It exists to find a NUMBER in the text; that is
        #     lexical work, and the embedder is the slow part of a search.
        #   * one call PER NAMED DOCUMENT. Measured on the same question, a
        #     single call over both documents returned 15 doc13 passages and
        #     1 doc16 passage: a 300-page document consumes the recall pass
        #     exactly as it consumes the primary one. Per document, doc16
        #     competes only with itself.
        supplementary = search_mod.search(
            widened,
            limit=PERCENTAGE_RECALL_CANDIDATES,
            candidates=PERCENTAGE_RECALL_CANDIDATES,
            document_id=target, rerank=False, dense=False,
            allowed_document_ids=allowed_document_ids,
        )
        admitted = 0
        for hit in supplementary.get("hits") or []:
            if admitted >= per_document:
                # No document may be admitted more than its own cap would
                # keep. Without this the front of the field would be a
                # hundred percent-bearing passages from one document, which is
                # the defect this whole file is about, arriving by a new road.
                break
            key = evidence_id(hit)
            if key in seen:
                continue
            text = str(hit.get("text") or "")
            if not carries_percentage(text):
                continue
            if wanted and not (wanted & _subject_terms(text)):
                continue
            seen.add(key)
            added.append(hit)
            admitted += 1
    return hits + added


def percentage_first(hits: list[dict]) -> list[dict]:
    """Passages carrying a numeric percent, before ones that do not.

    ORDERING, not a score - the same mechanism `search.promote_definitions`
    uses, and for the same reason: the claim is categorical (this passage
    states a proportion, that one does not) and expressing a categorical claim
    as a number tuned against one scale is how a rule comes to fire on every
    query and change no outcome.

    `sorted` is stable, so rank order survives inside both groups: a
    percent-bearing passage does not overtake a better percent-bearing one,
    and nothing is dropped. Applied only when the question asks about a
    proportion.
    """
    return sorted(
        hits,
        key=lambda h: not carries_percentage(str(h.get("text") or "")),
    )


#: More named documents than this and the recall pass stops issuing one call
#: per document. It falls back to a SINGLE unpinned call rather than reading
#: the first few: truncating the list would silently skip a document the
#: reader named, which is the defect this file exists to remove.
_MAX_RECALL_CALLS = 6


def _recall_targets(allowed: frozenset[str], narrowed: bool,
                    document_id: str | None) -> list[str | None]:
    """Which documents the recall pass reads, one call each.

    A caller-pinned document wins outright. Otherwise the named documents get
    a call each, so a 300-page document cannot consume the recall pass; and
    with nothing named there is one unpinned call, as before.
    """
    if document_id:
        return [document_id]
    if narrowed and 0 < len(allowed) <= _MAX_RECALL_CALLS:
        return sorted(allowed)
    return [None]


def gather(question: str, scope: access.AccessScope, *, limit: int = 8,
           document_id: str | None = None) -> tuple[list[dict], dict]:
    """Retrieve, and return evidence plus the raw search result.

    The raw result is kept because the coverage report and the per-document
    rows are built from the census and the eviction record, not from the hits -
    a document that contributed candidates and lost them all is invisible in
    the hits and visible in the census.

    FOUR THINGS HAPPEN HERE, in this order, and none of them changes shared
    retrieval: every one is either an argument passed to `search()` or a
    post-filter over what it returned. `search.py`, `fts_index.py` and
    `passages.py` are shared with Chat and are untouched.

    1. NARROWING. If the question names documents the caller may read, only
       those are searched - the intersection of "named" and "authorised",
       never a union (see `narrow_to_named`). Measured: a maths textbook took
       top-1 on the bare word "design" for a question that named doc13.pdf and
       doc16.pdf.
    2. DEPTH. `limit * ANALYSIS_OVERFETCH` passages are requested, because the
       cap in (4) can only promote passages retrieval actually returned.
    3. PERCENTAGE INTENT. A question about percentages gets a second,
       additive retrieval pass for clauses whose percent is a NUMBER rather
       than the word, and percent-bearing passages are ordered first.
    4. THE PER-DOCUMENT CAP, applied after scoring and before the passage set
       is handed on, then trimmed to `limit`. Measured: doc16 supplied 18 of
       24 slots and hid its own answer, and the honest gap analysis downstream
       reported a compliance gap that does not exist.

    Then, as before, the evidence is interleaved so each named document is
    represented before the context budget cuts the tail. Measured before that
    (#82): 8 passages gathered for a doc17-vs-doc20 comparison, 2 kept by the
    budget, both from other documents; the model, shown no doc20 text,
    correctly refused.

    NOTHING HERE CAN EMPTY A NON-EMPTY RESULT. Narrowing stands down when no
    name resolves, the percentage pass only ever appends, and the cap returns
    exactly `min(limit, len(hits))` passages. The census in `result` is
    untouched - it reports what retrieval found; this decides what the model
    is shown, and records its own decisions alongside it.
    """
    names = _as_shown(scope, named_documents(question, _corpus_filenames(scope)))
    allowed, narrowed = narrow_to_named(scope, names)
    # #633: A NAMED DOCUMENT THAT COULD NOT BE READ IS SAID. Narrowing stands
    # down when nothing resolves (a broad answer beats an empty one), but the
    # answer used to read as if the named document had been examined. The names
    # that resolved to nothing the caller may read are listed on the result.
    not_read = unresolved_names(scope, names)
    depth = max(limit, limit * ANALYSIS_OVERFETCH)

    result = search_mod.search(
        question, limit=depth, document_id=document_id,
        allowed_document_ids=allowed,
    )
    hits = list(result.get("hits") or [])

    wants_percentages = percentage_intent(question)
    added = 0
    if wants_percentages and hits:
        # Only when something was already found. On a question that retrieved
        # nothing, a percent-only second pass would be answering a question
        # nobody asked.
        widened = percentage_recall(
            question, hits, allowed, document_id, limit,
            targets=_recall_targets(allowed, narrowed, document_id))
        added = len(widened) - len(hits)
        hits = percentage_first(widened)

    hits = cap_per_document(hits, limit)

    # What was decided, next to what was found. A narrowing that did not apply
    # is recorded as not having applied rather than being indistinguishable
    # from one that did, and a cap that was LIFTED (a single-document field)
    # is recorded as lifted rather than looking like a cap that failed.
    cap = per_document_cap(limit)
    shares = document_shares(hits)
    result["analysis_named_documents"] = names
    result["analysis_named_scope_applied"] = narrowed
    result["analysis_named_not_read"] = not_read
    result["analysis_per_document_cap"] = cap
    result["analysis_per_document_cap_lifted"] = bool(
        hits and max(shares.values()) > cap)
    result["analysis_document_shares"] = shares
    result["analysis_percentage_intent"] = wants_percentages
    result["analysis_percentage_candidates_added"] = added

    evidence = [to_evidence(h) for h in hits]
    return interleave_by_document(evidence, names), result


# ------------------------------------------------------------------- the model


def ollama_generate(system: str, prompt: str) -> synthesis.Generation:
    """The `Generate` protocol, backed by the local model.

    Injected rather than imported by the engines, which is what let them be
    tested without a model and what lets a caller here swap in a stub.
    """
    from . import claude_only

    claude_only.refuse_local("analysis_summary")  # Claude-only reasoning (owner, 16 Dec 2026): the local model does not write it
    body = {
        "model": answer_model_choice.name(),
        "system": system,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "options": {
            "temperature": settings.temperature,
            "num_predict": settings.max_output_tokens,
            "num_ctx": settings.num_ctx,
            "num_thread": settings.num_thread,
            "num_batch": settings.num_batch,
        },
        "keep_alive": settings.ollama_keep_alive,
    }
    # THROUGH THE ONE TRANSPORT. `prompt` comes from `synthesis.build_prompt`
    # over the evidence, so this request carries document passages verbatim.
    # The destination is re-validated immediately before the socket rather
    # than trusted because the model URL setting merely DEFAULTED to loopback:
    # `OLLAMA_URL` in `backend/.env` used to redirect this POST anywhere with
    # no check, no flag and no audit row.
    return synthesis.Generation.from_ollama(
        model_transport.post_json("/api/generate", body, timeout=180.0))


#: What Claude is told besides the shared rules, for the answer and the advice alike. A marker it still puts after the full stop is NOT moved
#: by code: that gave a sentence the source of the next one (review, 25 Dec 2026); the sentence is left out, as any without a source.
CLAUDE_FORM = "\n- Plain sentences only: no heading, no list, no bold. Put the source markers before the full stop, as [S1][S2]."


def _summary_rules(*, wide: bool) -> str:
    """The summary's rules, with room for a wide answer."""
    rules = synthesis.SUMMARY_SYSTEM_PROMPT
    return rules.replace("- 2 to 4 sentences.", "- 6 to 12 sentences, one paragraph for each point.") if wide else rules


def _may_go(ids: frozenset[str]) -> frozenset[str]:
    """Of these papers (each one the person may open), those the app's own send gate lets the connected Claude app read now."""
    from . import claude_app_lane, claude_approved

    def held(some: frozenset[str]) -> bool:
        with claude_app_lane.chat_documents(some), claude_approved.carrying(some), claude_app_lane.app_request():
            return claude_approved.refusal() is not None

    return ids if not ids or not held(ids) else frozenset(d for d in ids if not held(frozenset([d])))


def app_generate(document_ids: frozenset[str]):
    """The `Generate` protocol, backed by the Claude app connected to this computer (never the Claude API, never the local model).

    The page said "Claude writes an answer" while the route still asked the local model, which Claude-only reasoning refuses: every
    written answer of the Analysis Hub ended in "Something went wrong" (live walk, 25 Dec 2026). `document_ids`: the papers whose
    passages the prompts carry, inside the person's access; the gate is asked again before each request (`HostProvider`).
    """
    from . import chat_model, claude_app_lane, claude_approved, reasoning_provider

    def generate(system: str, prompt: str) -> synthesis.Generation:
        packet = reasoning_provider.Packet(
            prompt=prompt, system=system + CLAUDE_FORM, num_ctx=settings.num_ctx, num_predict=settings.chat_max_output_tokens,
            temperature=settings.temperature, step=chat_model.CHAT_STEP, prompt_version="analysis-summary-v1")
        from .evidence_authority import _plain_tags  # "[S1, S2]" is "[S1][S2]": the checks read only the second

        provider = chat_model.provider(chat_model.CLAUDE)
        provider.waits = False  # this page has no chat turn to say "waiting" in and no Stop: a missing app is said at once, not after 30 minutes
        with claude_app_lane.chat_documents(document_ids), claude_approved.carrying(document_ids):
            response = provider.reason(packet)
        return synthesis.Generation(_plain_tags(response.text), truncated=response.truncated, model=response.model_tag)

    return generate


def requested_summary_words(question: str) -> int:
    """Translate a reader's requested length into a bounded writing target."""
    words = _SUMMARY_WORDS.search(question)
    if words:
        return int(words.group(1))
    pages = _SUMMARY_PAGES.search(question)
    if pages:
        raw = pages.group(1).lower()
        return (int(raw) if raw.isdigit() else {"one": 1, "two": 2}[raw]) * 450
    if re.search(r"\b(?:brief|short|concise|one paragraph)\b", question, re.IGNORECASE):
        return 150
    if re.search(r"\b(?:detailed|in depth|in-depth)\b", question, re.IGNORECASE):
        return 700
    return 450


def collection_generate(system: str, prompt: str, *, target_words: int) -> synthesis.Generation:
    """Generate through the existing loopback-only model transport."""
    from . import claude_only

    claude_only.refuse_local("collection_summary")  # Claude-only reasoning (owner, 16 Dec 2026): the local model does not write it
    final = system.startswith(("You write an overview", "Write the requested overview"))
    retry = system in (synthesis.COLLECTION_RETRY_SYSTEM_PROMPT,
                       synthesis.COLLECTION_REDUCE_RETRY_SYSTEM_PROMPT)
    output_tokens = (min(1900, int(target_words * 2.4) + 200) if final
                     else 384 if retry else 220)
    body = {
        "model": answer_model_choice.name(),
        "system": system,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "options": {
            "temperature": settings.temperature,
            "num_predict": output_tokens,
            "num_ctx": settings.num_ctx,
            "num_thread": settings.num_thread,
            "num_batch": settings.num_batch,
        },
        "keep_alive": settings.ollama_keep_alive,
    }
    return synthesis.Generation.from_ollama(
        model_transport.post_json("/api/generate", body, timeout=180.0))


def collection_claude_generate(
    system: str, prompt: str, *, target_words: int,
) -> synthesis.Generation:
    """One bounded summary stage on Claude: the connected Claude app (MCP, nothing metered) or the metered API provider."""
    from . import chat_model, chat_stream, reasoning_provider

    provider = chat_model.provider(chat_model.CLAUDE)
    if not isinstance(provider, reasoning_provider.ClaudeProvider):
        raise ModelUnavailable("Could not start Claude for this chat request.")
    final = system.startswith(("You write an overview", "Write the requested overview"))
    retry = system in (synthesis.COLLECTION_RETRY_SYSTEM_PROMPT,
                       synthesis.COLLECTION_REDUCE_RETRY_SYSTEM_PROMPT)
    output_tokens = (min(1900, int(target_words * 2.4) + 200) if final
                     else 384 if retry else 220)
    packet = reasoning_provider.Packet(
        prompt=prompt,
        system=system,
        num_ctx=settings.num_ctx,
        num_predict=output_tokens,
        temperature=settings.temperature,
        step=chat_model.CHAT_STEP,
        prompt_version="collection-summary-v1",
    )
    from .claude_host import HostProvider

    if isinstance(provider, HostProvider):
        # The connected Claude app may take minutes per stage: the chat's Stop ends the wait now, not after the stage.
        turn = chat_stream.current()
        response = provider.reason(packet, cancel=turn.cancel if turn is not None else None)
    else:
        response = provider.reason(packet)
    return synthesis.Generation(
        response.text,
        truncated=response.truncated,     # #456: "length" on both engines
        model=response.model_tag,
    )


#: A whole-library summary with nothing picked, the Claude app connected: written on this computer, and how to have the app write it.
APP_PICK_NOTE = ("The Claude app on this computer did not write this summary (the reason is beside it), so it was written on "
                 "this computer; nothing was sent.")
#: A whole-library summary with nothing picked that is larger than one local run covers (the Claude app did not take it).
LIBRARY_TOO_LARGE = ("The Claude app on this computer could not summarise your library now, and one summary on this computer covers "
                     "at most {most} documents, so this one was not written. Ask again when the Claude app answers, or name the "
                     "documents with @ to summarise up to {most} of them here.")
#: The same two when the Claude app is chat's Claude route but is away (its notice beside it says so and what was done): no pick asked.
APP_AWAY_NOTE = "The Claude app on this computer is not connected now, so this summary was written on this computer; nothing was sent."
APP_AWAY_TOO_LARGE = ("The Claude app on this computer is not connected now, and one summary on this computer covers at most {most} "
                      "documents, so this one was not written. Ask again when the Claude app is connected.")


def claude_local_note(*, app_ready: bool, app_away: bool) -> str:
    """Why a summary asked of Claude with nothing picked was written on this computer: the app's fallback, the app away (never a
    pick asked), or the Claude API lane's own rule (nothing picked: nothing is sent)."""
    if app_ready:
        return APP_PICK_NOTE
    if app_away:
        return APP_AWAY_NOTE
    return "Choose one or more documents in the chat document picker to send them to Claude. This request stayed local."


def _page_ranges(pages: list[int]) -> str:
    out, run = [], []
    for n in sorted(pages):
        if run and n == run[-1] + 1:
            run.append(n)
            continue
        if run:
            out.append(run)
        run = [n]
    if run:
        out.append(run)
    return ", ".join(str(r[0]) if len(r) == 1 else f"{r[0]}-{r[-1]}" for r in out)


def unread_pages_notice(documents: list[dict]) -> str | None:
    """One plain sentence naming the pages a summary did not read, per document ("N of M pages read").

    Only documents the caller may read are in `documents` (collection_summary narrows to the allowed set first).
    None when every page was read; never a claim of full coverage."""
    parts = []
    for d in documents:
        unread = d.get("pages_unread") or []
        whole = d.get("chunks_used") == 0
        if not unread and not whole:
            continue
        total = d.get("pages_total")
        name = d.get("filename") or d.get("document_id")
        if whole:
            parts.append(f"{name}: no page could be read, so nothing from it is summarized")
        elif total:
            parts.append(f"{name}: {max(total - len(unread), 0)} of {total} pages read, "
                         f"page{'s' if len(unread) != 1 else ''} {_page_ranges(unread)} not read")
        else:
            parts.append(f"{name}: page{'s' if len(unread) != 1 else ''} {_page_ranges(unread)} not read")
    if not parts:
        return None
    return ("Not every page was read, so this summary does not cover them and is not a complete summary. "
            "Pages not read (no searchable text): " + "; ".join(parts) + ".")


def collection_summary(question: str, document_ids: frozenset[str], *,
                       allowed_document_ids: frozenset[str], generate=None,
                       model: str | None = None,
                       explicit_document_selection: bool = False, app_away: bool = False) -> dict:
    """Summarise the selected local documents with an explicit coverage boundary.

    The caller can only narrow permissions. Every retrievable chunk in every
    selected ready document is supplied to the hierarchical synthesiser. A
    missing or unfinished document stops the run before model generation.
    """
    from . import chat_stream, states

    started = time.monotonic()
    selected = frozenset(document_ids) & allowed_document_ids
    boundary = {"requested": len(document_ids), "processed": 0,
                "cited_documents": 0, "target_words": None,
                "actual_words": None, "documents": []}

    #: the lane that REALLY answered (or was asked), never a claim of one that did not run (MR23, 16 Dec 2026: a summary with no
    #: model recorded read as the paid API although the Claude app was asked): "claude_app" or "claude_api" once Claude is chosen
    lane: dict[str, str | None] = {"lane": None}

    def refused(reason: str, *, provider: str = "ollama") -> dict:
        out = {"question": question, "answer_type": "insufficient_evidence",
               "answer": None, "reason": reason, "passages": [], "cited": [],
               "summary_coverage": boundary, "provider": provider,
               "notices": [reason], "retrieval_mode": "collection",
               "reranked": False, "candidates_considered": 0,
               "seconds": time.monotonic() - started, "timings": {}}
        if provider == "claude" and lane["lane"]:
            out["lane"] = lane["lane"]
            named = next((m for m in reversed(actual_models) if m), None)
            if named or lane["lane"] == "claude_app":
                out["model"] = named or _app_tag()
        return out

    actual_models: list[str] = []

    if not selected or selected != document_ids:
        return refused("No readable documents were selected for this summary.")
    count_match = _COLLECTION_COUNT.search(question)
    if count_match:
        raw_count = count_match.group(1).lower()
        named_count = int(raw_count) if raw_count.isdigit() else _COLLECTION_COUNT_WORDS[raw_count]
        if named_count != len(selected):
            return refused(f"You asked for {named_count} documents, but {len(selected)} are "
                           "selected. Select the intended documents and ask again.")
    if len(selected) > COLLECTION_MAX_DOCUMENTS:
        from . import chat_continuation

        if not explicit_document_selection and model == "claude" and chat_continuation.current_app_turn() is not None:
            # nothing picked on Claude: the app's investigation was the way (chat.ask); this local run is only its fallback
            return refused(LIBRARY_TOO_LARGE.format(most=COLLECTION_MAX_DOCUMENTS))
        if not explicit_document_selection and model == "claude" and app_away:
            return refused(APP_AWAY_TOO_LARGE.format(most=COLLECTION_MAX_DOCUMENTS))
        return refused(f"Select at most {COLLECTION_MAX_DOCUMENTS} documents for one summary.")
    target_words = requested_summary_words(question)
    boundary["target_words"] = target_words
    if target_words < 50 or target_words > COLLECTION_MAX_WORDS:
        return refused(f"Ask for between 50 and {COLLECTION_MAX_WORDS} words "
                       "(up to two pages) in one chat answer.")
    final_output_tokens = min(1900, int(target_words * 2.4) + 200)
    final_prompt_cap = min(synthesis.COLLECTION_PROMPT_TOKEN_CAP,
                           settings.num_ctx - final_output_tokens - 350)
    if final_prompt_cap < 500:
        return refused("The local model context is too small for the requested "
                       "summary length. Ask for a shorter answer.")

    ids = tuple(sorted(selected))
    marks = ",".join("?" for _ in ids)
    rows = connect().execute(
        f"SELECT id, filename, status, page_count, chunk_count_total FROM documents WHERE id IN ({marks})",
        ids).fetchall()
    by_id = {row["id"]: row for row in rows}
    if len(by_id) != len(ids):
        return refused("A selected document is no longer available.")
    for doc_id in ids:
        row = by_id[doc_id]
        boundary["documents"].append({
            "document_id": doc_id, "filename": row["filename"],
            "status": row["status"], "chunks_used": 0,
            "chunks_total": row["chunk_count_total"],
            "pages_total": row["page_count"], "pages_unread": [],
            "pages_excluded": [],
        })
    picked = [d["document_id"] for d in boundary["documents"]]
    if merged_view.kept_apart(connect(), picked):  # WP008: its parts carry its content
        done = {d["status"] for d in boundary["documents"]} & {states.SPLIT_INTO_PARTS}
        return refused(merged_view.SPLIT_WORDS if done else merged_view.SPLITTING_WORDS)
    unfinished = [d for d in boundary["documents"] if d["status"] != states.READY]
    if unfinished:
        return refused(reading_state.not_ready_words(unfinished))

    # The search index can be READY while a nonblank page has no retrievable
    # text. The existing page ledger, not chunk count alone, detects that gap.
    page_rows = connect().execute(
        f"""SELECT document_id, page_no, native_status, ocr_status, index_status
            FROM page_ledger WHERE document_id IN ({marks})""", ids).fetchall()
    pages_by_doc: dict[str, list] = {doc_id: [] for doc_id in ids}
    for page in page_rows:
        pages_by_doc[page["document_id"]].append(page)
    for doc in boundary["documents"]:
        pages = pages_by_doc[doc["document_id"]]
        if doc["pages_total"] is not None and len(pages) != doc["pages_total"]:
            return refused("A selected document has no complete page-coverage record. "
                           "Reprocess it before requesting a full summary.")
        doc["pages_excluded"] = [p["page_no"] for p in pages
                                 if p["index_status"] == "excluded"]
        doc["pages_unread"] = [p["page_no"] for p in pages
                               if p["index_status"] not in ("retrievable", "excluded")
                               and not (p["native_status"] == "empty"
                                        and p["ocr_status"] == "not_required")]
    # Owner rule (6 Dec 2026): a rule labels a result, it does not block it. Pages without
    # searchable text are never treated as content; the summary goes on with the pages that
    # were read and the notice below names what was not (counted, never claimed as covered).
    # ONE document is a summary too (live walk of release d17e373a, 16 Dec 2026: "what is this document about" with one paper picked
    # was refused here, then searched as passages and said "nothing found"); the same reading, the same coverage line
    if not selected:
        return refused("No readable documents were selected for this summary.")

    chunks = connect().execute(
        f"""SELECT id, document_id, filename, ordinal, page_start, page_end,
                   section, text, text_source, ocr_min_conf
            FROM chunks WHERE retrievable = 1 AND document_id IN ({marks})
            ORDER BY document_id, ordinal""", ids).fetchall()
    if len(chunks) > COLLECTION_MAX_CHUNKS:
        return refused("This set is too large for one local summary run. "
                       "Select fewer documents and combine their cited summaries.")
    used = dict.fromkeys(ids, 0)
    evidence: list[dict] = []
    for chunk in chunks:
        used[chunk["document_id"]] += 1
        item = dict(chunk)
        item["chunk_id"] = item["id"]
        evidence.append(to_evidence(item))
    for doc in boundary["documents"]:
        doc["chunks_used"] = used[doc["document_id"]]
    nothing_read = [d for d in boundary["documents"] if used[d["document_id"]] == 0]
    if len(nothing_read) == len(selected):
        return refused("A selected document has no readable source passages to summarize.")
    boundary["documents_not_read"] = len(nothing_read)

    turn = chat_stream.current()

    seen: list[str] = []

    def stage(_name: str, document: str | None) -> None:
        # progress document by document ("Summarizing document 3 of 12"), then the overview
        if document and document not in seen:
            seen.append(document)
        if turn is not None:
            label = (f"Summarizing document {seen.index(document) + 1} of {len(selected)}" if document
                     else "Writing the one-page overview")
            turn.emit("step", {"label": label, "count": None, "done": False})

    actual_provider = "ollama"
    local_note = None
    writer = generate
    if writer is None and model == "claude":
        from . import chat_model, claude_approved, reasoning_provider

        if not explicit_document_selection:
            # Model=Claude is not consent to guess which files the user meant.
            # Do not forward an implicit conversation/library scope.
            local_note = claude_local_note(app_ready=chat_model._host_ready(), app_away=app_away)
        else:
            # Per-request user choice is limited to this selected set. It
            # replaces the broader conversation history declaration only for
            # this summary; all other Claude workflows retain the owner list.
            with claude_approved.per_request_consent(ids):
                provider = chat_model.provider(chat_model.CLAUDE)
                if isinstance(provider, reasoning_provider.ClaudeProvider):
                    actual_provider = "claude"
                    from .claude_host import HostProvider

                    lane["lane"] = "claude_app" if isinstance(provider, HostProvider) else "claude_api"

                    def writer(system: str, prompt: str) -> synthesis.Generation:
                        with claude_approved.per_request_consent(ids):
                            generated = collection_claude_generate(
                                system, prompt, target_words=target_words)
                        actual_models.append(generated.model)
                        return generated
                else:
                    local_note = chat_model.unavailable_words()
    from . import claude_only

    if writer is None and claude_only.on():
        # CLAUDE-ONLY REASONING (owner, 16 Dec 2026): the summary is never written by the local model instead; said plainly
        words = claude_only.LOCAL_OFF_WORDS + (
            "" if explicit_document_selection else " To summarise them on Claude, pick the documents in the chat document picker.")
        return {**refused(words, provider="claude"), "answer_type": "model_unavailable"}
    if writer is None:
        def writer(system: str, prompt: str) -> synthesis.Generation:
            generated = collection_generate(system, prompt, target_words=target_words)
            actual_models.append(generated.model)
            return generated

    sizes = ({"batch_size": CLAUDE_COLLECTION_BATCH, "prompt_token_cap": CLAUDE_COLLECTION_PROMPT_TOKENS}
             if actual_provider == "claude" else {})
    try:
        # on Claude, every prompt fits Claude's window, not the local one (review A1 of 3ae52368)
        with synthesis.provider_window(CLAUDE_COLLECTION_PROMPT_TOKENS if sizes else 0):
            summary = _generate_or_refuse(
                synthesis.map_reduce, question, evidence, writer,
                exhaustive=True, target_words=target_words,
                final_token_cap=CLAUDE_COLLECTION_PROMPT_TOKENS if sizes else final_prompt_cap,
                on_progress=stage, cancelled=chat_stream.cancelled, **sizes)
    except ModelUnavailable:
        return {**refused(f"The {actual_provider} summary model is unavailable.",
                          provider=actual_provider),
                "answer_type": "model_unavailable"}
    except Exception as exc:
        # Claude budget, approval, and transport refusals are deliberate
        # stop conditions. Never turn a partial cloud summary into a complete
        # local answer or expose provider exception text to the chat screen.
        from . import claude_spend, reasoning_provider
        stopped = isinstance(exc, (claude_spend.StopRun,
                                   reasoning_provider.ProviderRefused))
        if actual_provider != "claude" or not stopped:
            raise
        reason = ("Claude stopped before the full summary was complete. "
                  "No partial answer is shown; try again, or shorten the request.")
        result = refused(reason, provider="claude")
        result["answer_type"] = "model_unavailable"
        cost = getattr(exc, "cost_usd", None)
        if cost is not None:
            result["cost_usd"] = cost
        return result
    if summary.refusal:
        if chat_stream.cancelled():  # the reader pressed Stop: say so, never "the model returned nothing usable"
            return {**refused("the reader stopped the summary", provider=actual_provider), "answer_type": "cancelled"}
        why = _limit_words(summary.refusal, actual_provider)
        result = {**refused(why, provider=actual_provider), "answer_type": "insufficient_evidence"}
        unread_docs = [e for e in summary.document_status if e["state"] == synthesis.NOT_PROCESSED]
        if unread_docs:  # each selected document named with why it was not processed (the caller may read every one of them)
            result["notices"] = [*result["notices"], "Not processed: " + "; ".join(
                f"{e['filename']} ({_limit_words(e.get('why') or 'not read', actual_provider)})" for e in unread_docs) + "."]
        return result
    # What each document came to (read whole, read in part, not processed and why): a large selection is read document by
    # document and what was read is kept (MR23, 16 Dec 2026).
    states_by_id = {str(e["document_id"]): e for e in summary.document_status}
    for doc in boundary["documents"]:
        state = states_by_id.get(doc["document_id"])
        if state is not None:
            doc["summary_state"] = state["state"]
            doc["pages_not_summarised"] = list(state.get("pages_not_read") or [])
            doc["summary_why"] = state.get("why")
    done = [e for e in summary.document_status if e["state"] != synthesis.NOT_PROCESSED]
    boundary["processed"] = len(done) if summary.document_status else len(selected) - len(nothing_read)
    ledger = {str(item["evidence_id"]): {**item, "text": item["exact_span"]}
              for item in evidence}
    summary, originals = synthesis.original_citations(summary, ledger)
    if summary.refusal or not summary.text:
        return refused(summary.refusal or "The final summary could not be verified against source pages.",
                       provider=actual_provider)
    # the words a person reads: a source mark "[S12]" is no word (on Claude one sentence may carry forty of them, which counted as
    # words refused a summary of the right length; measured 2 Dec 2026)
    from .citations import _CITATION

    actual_words = len(_CITATION.sub(" ", summary.text).split())
    boundary["actual_words"] = actual_words
    if actual_words > int(target_words * 1.25) + 25 and not summary.overview_missing:
        return refused("The model exceeded the requested length; no unverified "
                       "truncation was shown.", provider=actual_provider)

    passages = []
    for source in originals:
        passages.append({
            "chunk_id": source["chunk_id"], "document_id": source["document_id"],
            "filename": source["filename"], "page_start": source["page_start"],
            "page_end": source["page_end"], "section": source.get("section"),
            "text": source["text"], "kind": "prose", "score": 0.0,
            "text_source": source.get("text_source") or "extracted",
            "ocr_min_conf": source.get("ocr_min_conf"),
        })
    cited_ids = {p["document_id"] for p in passages}
    boundary["cited_documents"] = len(cited_ids)
    names = {d["document_id"]: d.get("filename") or d["document_id"] for d in boundary["documents"]}
    partial_notices: list[str] = []
    if summary.overview_missing:
        partial_notices.append(f"Partial result: {_limit_words(summary.overview_missing, actual_provider)}. Shown instead: the notes written on each document "
                               "that was read, each checked against its page.")
    not_processed = [e for e in summary.document_status if e["state"] == synthesis.NOT_PROCESSED]
    if not_processed:
        partial_notices.append(
            f"Partial summary: {boundary['processed']} of {len(selected)} selected documents were processed. Not processed: "
            + "; ".join(f"{names.get(str(e['document_id']), e['filename'])} "
                        f"({_limit_words(e.get('why') or 'not read', actual_provider)})" for e in not_processed)
            + ".")
    in_part = [e for e in summary.document_status if e["state"] == synthesis.PARTLY]
    if in_part:
        partial_notices.append(
            "Read in part (the rest of these pages was not summarised): "
            + "; ".join(f"{names.get(str(e['document_id']), e['filename'])}: pages {_page_ranges(e['pages_not_read'])} not read"
                        + (f" ({e['why']})" if e.get("why") else "") for e in in_part)
            + ".")
    processed_ids = {str(e["document_id"]) for e in done} if summary.document_status else set(names) - {
        d["document_id"] for d in nothing_read}
    uncited = [d for d in processed_ids if d not in cited_ids]
    if uncited:  # read, but no point of it stands in the summary: said, never a refusal of what does stand (owner, 6 Dec 2026)
        partial_notices.append(
            f"{len(uncited)} processed document(s) have no point in this summary: "
            + "; ".join(str(names.get(d, d)) for d in sorted(uncited)) + ".")
    boundary["complete"] = not partial_notices
    excluded_pages = sum(len(doc["pages_excluded"]) for doc in boundary["documents"])
    excluded_label = "page" if excluded_pages == 1 else "pages"
    excluded_verb = "was" if excluded_pages == 1 else "were"
    uncounted_pages = sum(doc["pages_total"] is None for doc in boundary["documents"])
    coverage_notice = (f" Page totals are unavailable for {uncounted_pages} document(s)."
                       if uncounted_pages else "")
    length_notice = (f" The model wrote {actual_words} words, shorter than the "
                     f"requested {target_words}-word target."
                     if actual_words < target_words * 0.6 else "")
    unread_notice = unread_pages_notice(boundary["documents"])
    # a page too long for one summary even in pieces: its first parts were read, and the answer says which (never silently)
    partly_notices = [
        f"{r.get('filename') or 'a document'}, page {r.get('page_start')}: read parts 1 to {r['parts_read']} of about "
        f"{r['parts_total']}; the page is too long for one summary and the rest of it was not read."
        for r in summary.evidence_removed if r.get("action") == synthesis.PARTLY_READ
    ]
    citation_notice = (" Unsupported draft sentences were removed by the source checks."
                       if summary.dropped_sentences else "")
    return {"question": question, "answer_type": "generated",
            "answer": summary.text, "reason": None, "passages": passages,
            "cited": list(range(1, len(passages) + 1)),
            "summary_coverage": boundary, "provider": actual_provider,
            "model": (actual_models[-1] if actual_models and actual_models[-1]
                      else _app_tag() if lane["lane"] == "claude_app" else answer_model_choice.name()), "truncated": False,
            **({"lane": lane["lane"]} if lane["lane"] else {}),
            "retrieval_mode": "collection", "reranked": False,
            "candidates_considered": len(evidence), "timings": {},
            "notices": [(f"Summarized searchable content from {len(selected)} selected "
                         if boundary["processed"] == len(selected) else
                         f"Summarized searchable content from {boundary['processed']} of {len(selected)} selected ")
                        + f"documents ({len(evidence)} readable chunks in all). "
                        f"{excluded_pages} intentionally excluded {excluded_label} "
                        f"{excluded_verb} not used."
                        f"{coverage_notice}{length_notice}{citation_notice}"]
                       + partial_notices + ([unread_notice] if unread_notice else []) + partly_notices,
            "seconds": time.monotonic() - started,
            **({"provider_note": local_note} if local_note else {})}


def _limit_words(words: str, provider: str) -> str:
    """The summary's own work limit in the Claude app's terms when Claude answered (review A6): requests and minutes."""
    if provider == "claude" and synthesis.LIMIT_WORDS in words:
        return words.replace(synthesis.LIMIT_WORDS, (
            f"the summary reached its limit of {synthesis.COLLECTION_MAX_CALLS} requests to the Claude app or "
            f"{synthesis.COLLECTION_MAX_SECONDS // 60} minutes before every document was read"))
    return words


def _app_tag() -> str:
    from .claude_host import MODEL_PREFIX

    return MODEL_PREFIX


class ModelUnavailable(Exception):
    """The model could not be reached. Not a crash, and not an answer. `words`: what the screen says instead, when it is known."""

    def __init__(self, why: str, words: str | None = None) -> None:
        super().__init__(why)
        self.words = words


CLAUDE_DID_NOT_WRITE = "Claude did not write the answer this time. Ask again."
CLAUDE_AWAY = "The Claude app is not connected to this computer, so nothing was written. Open Settings, Connect Claude, then ask again."
CLAUDE_OFF = "The Claude connection is switched off on this computer, so nothing was written."
CLAUDE_BUSY = "Claude is busy with other work and did not reach your question in time. Ask again in a few minutes."
CLAUDE_TOOK_TOO_LONG = "Claude did not answer in time. Ask again, or choose fewer papers."
NONE_MAY_GO = "Claude may not read any of the papers found for this question, so no answer was written."


def _claude_words(exc: Exception) -> str:
    """Why Claude did not write, in plain words."""
    from . import claude_host

    if getattr(exc, "app_words", None):
        return exc.app_words
    state = claude_host.state(claude_host.CHAT)
    if isinstance(exc, claude_host.HostTimeout):  # it was connected when asked; a long answer makes it look away afterwards
        return CLAUDE_BUSY if state == "busy" else CLAUDE_TOOK_TOO_LONG
    return {"switched_off": CLAUDE_OFF, "not_connected": CLAUDE_AWAY}.get(state, CLAUDE_DID_NOT_WRITE)


def _generate_or_refuse(fn, *args, **kwargs):
    from . import claude_spend, reasoning_provider

    try:
        return fn(*args, **kwargs)
    except httpx.HTTPError as exc:
        # httpx errors ONLY. `model_transport.ModelHostRefused` is not an
        # httpx error on purpose and is not caught here: a refused destination
        # is a privacy-boundary misconfiguration, and downgrading it to "the
        # model is unavailable" would hide the one failure that must be loud.
        raise ModelUnavailable(type(exc).__name__) from exc
    except (reasoning_provider.ProviderRefused, claude_spend.StopRun) as exc:  # Claude is away, took too long, or may not read it
        raise ModelUnavailable(type(exc).__name__, _claude_words(exc)) from exc


# ------------------------------------------------------------------ stage 3


def summary(question: str, scope: access.AccessScope, *, limit: int = 8,
            generate=None) -> dict:
    """Generated prose over the retrieved evidence, every sentence cited.

    On Claude: one request, over the top `QUICK_PASSAGES` (short) or over all passages found (wide). What follows is the local
    model's way, reached by tests only.

    Quick is ONE pass over the top `QUICK_PASSAGES`. Comprehensive is a
    map-reduce over every document that has a passage. See QUICK_PASSAGES for
    why the single pass could not be made to mean "more documents" simply by
    handing it more passages.
    """
    if read := _read_by_claude(question, scope, limit, generate):
        return read
    evidence, raw = gather(question, scope, limit=limit)
    given, held_back = _for_the_writer(evidence, generate)
    result = _synthesise(question, given, limit, generate)
    return {
        "question": question,
        "evidence_ledger": evidence,
        "papers_not_given": held_back,
        "named_documents_not_read": raw.get("analysis_named_not_read") or [],
        **synthesis.summary_to_api(result),
        **({"refusal": NONE_MAY_GO} if held_back and not given else {}),
        "not_implemented_sections": not_implemented_sections(),
    }


#: The longest the reader may take here (seconds): 17 questions on real papers took 103 at most. After it the passages answer.
READER_SECONDS = 240.0


def _read_by_claude(question: str, scope: access.AccessScope, limit: int, generate) -> dict | None:
    """The short answer by the reader the Chat page and the assistant use: Claude searches and opens the papers itself, revisions in
    force first, and code checks each quote. None: that reader is off, busy or gave none, and the passages below answer.

    One search of eight passages left the deciding page out (live, 25 Dec 2026: spare parts, answered from an older revision)."""
    from . import chat_analyst, claude_host, claude_only

    if generate is not None or not claude_only.on() or is_comprehensive(limit) or not chat_analyst.enabled() or not scope.allowed_document_ids:
        return None
    if claude_host.state(claude_host.CHAT) in ("switched_off", "not_connected"):  # as in Chat: nobody is asked while the app is away
        return None
    said = chat_analyst.answer(question, user_id=scope.user_id, is_admin=False, allowed=scope.allowed_document_ids, with_questions=False, seconds=READER_SECONDS)
    if said is None or not (read := said.get("analysis")) or not any(e["found"] for e in read["evidence"]):
        return None  # this page answers from the papers: an answer with no proven quote is none
    named = _as_shown(scope, named_documents(question, _corpus_filenames(scope)))
    opened = frozenset(said["opened"]) | {e["document_id"] for e in read["evidence"] if e["found"]}
    held = frozenset(said["held_back"])
    asked_for = {name: named_document_ids(scope, [name]) for name in named}
    held_back = {name for name, ids in asked_for.items() if ids and frozenset(ids) <= held}
    if held:  # a paper on this subject that Claude may not read is named even when the question does not name it
        held_back |= {str(e["filename"]) for e in gather(question, scope, limit=limit)[0] if e["document_id"] in held}
    return {
        "question": question,
        "analysis": read,
        "evidence_ledger": [],
        "papers_not_given": sorted(held_back),
        "named_documents_not_read": [n for n, ids in asked_for.items() if n not in held_back and not opened & frozenset(ids or ())],
        **synthesis.summary_to_api(synthesis.Summary(None, False, (), (), ())),
        "not_implemented_sections": not_implemented_sections(),
    }


def _for_the_writer(evidence: list[dict], generate) -> tuple[list[dict], list[str]]:
    """(the evidence the writer may be given, the names of the papers held back). A paper the send gate holds back (a file the owner
    blocked, an attachment not filed yet) is left out and named; it never stops the answer from the others."""
    from . import claude_only

    if generate is not None or not claude_only.on():
        return evidence, []
    may = _may_go(frozenset(e["document_id"] for e in evidence))
    return ([e for e in evidence if e["document_id"] in may],
            sorted({str(e["filename"]) for e in evidence if e["document_id"] not in may}))


def _synthesise(question: str, evidence: list[dict], limit: int,
                generate) -> synthesis.Summary:
    """The one place the mode is decided, so the summary route and the
    recommendation route cannot drift into running different engines over the
    same question."""
    from . import claude_only

    if generate is None and claude_only.on():
        # one request for the short and the wide answer alike: Claude reads all of these passages together, so nothing is gained by
        # a request a paper, each a minute long
        wide = is_comprehensive(limit)
        shown = evidence if wide else evidence[:QUICK_PASSAGES]
        with synthesis.provider_window(CLAUDE_COLLECTION_PROMPT_TOKENS):
            return _generate_or_refuse(
                synthesis.summarise, question, shown, app_generate(frozenset(e["document_id"] for e in shown)),
                system=_summary_rules(wide=wide))
    model = generate or ollama_generate
    if is_comprehensive(limit):
        return _generate_or_refuse(synthesis.map_reduce, question, evidence, model)
    # Quick is a PREFIX of the same ranked list, cut here rather than at
    # retrieval, so the evidence ledger the reader is shown and the passages
    # the model saw come from one gather.
    return _generate_or_refuse(
        synthesis.summarise, question, evidence[:QUICK_PASSAGES], model)


# ------------------------------------------------------------------ stage 6


class _Flight:
    """One in-progress gap run that identical concurrent requests wait on."""

    def __init__(self) -> None:
        self.done = threading.Event()
        self.result: dict | None = None
        self.error: BaseException | None = None


_flights: dict[tuple, _Flight] = {}
_flights_lock = threading.Lock()


def gaps(question: str, scope: access.AccessScope, *, limit: int = 8,
         baseline_document_id: str | None = None,
         comparison_type: str | None = None) -> dict:
    """`_gaps` run at most ONCE for identical concurrent requests (#606).

    The dev frontend and a double click send the same request twice; both used
    to run the whole analysis. The second caller now waits for the first and
    gets its result, marked `coalesced`. The key includes the caller's allowed
    documents, so a result is only ever shared between callers who may read
    exactly the same documents. Nothing is cached after the run finishes.
    """
    key = (question, limit, baseline_document_id, comparison_type,
           scope.allowed_document_ids)
    with _flights_lock:
        flight = _flights.get(key)
        leader = flight is None
        if leader:
            flight = _flights[key] = _Flight()
    if not leader:
        flight.done.wait()
        if flight.error is not None:
            raise flight.error
        return {**flight.result, "coalesced": True}
    try:
        flight.result = _gaps(question, scope, limit=limit,
                              baseline_document_id=baseline_document_id,
                              comparison_type=comparison_type)
        return flight.result
    except BaseException as exc:
        flight.error = exc
        raise
    finally:
        with _flights_lock:
            _flights.pop(key, None)
        flight.done.set()


def _gaps(question: str, scope: access.AccessScope, *, limit: int = 8,
          baseline_document_id: str | None = None,
          comparison_type: str | None = None) -> dict:
    """Mechanical claim comparison. No model call, and no baseline invented.

    BOUNDED (#606). A `WorkBudget` (seconds, evidence rows, claims) stops the
    run and returns a PARTIAL result with `truncated: true` and the reason.
    The acronym maps are never built inside this request
    (`acronyms.request_scope`): documents whose map is not ready are skipped,
    counted in `acronym_map`, and a background build is started.

    THE BASELINE MUST COME FROM THE USER. Choosing one here - the oldest
    document, the one with "standard" in its name - would be the system
    deciding which document is authoritative, which is an engineering
    judgement it has no basis for. With no baseline the applicability is
    `not_applicable` and the items are still returned, so the reader sees the
    comparison without being told which side is right.
    """
    budget = WorkBudget(settings.analysis_gaps_budget_seconds,
                        max_claims=settings.analysis_max_claims,
                        max_evidence=settings.analysis_max_evidence)
    if limit > budget.max_evidence:
        budget.note(f"evidence capped at {budget.max_evidence} passages "
                    f"(asked for {limit})")
        limit = budget.max_evidence
    with acronyms.request_scope() as not_ready:
        evidence, raw = gather(question, scope, limit=limit)
        rows = claims.extract_claims(
            evidence, allowed_document_ids=scope.allowed_document_ids,
            budget=budget)
        clusters = claims.cluster(rows, claims.question_terms(
            question, allowed_document_ids=scope.allowed_document_ids),
            budget=budget)
    not_ready_documents = sorted(set(not_ready))
    if not_ready_documents:
        acronyms.warm_in_background()
    applicability = "applicable" if baseline_document_id else "not_applicable"
    baseline = None
    if baseline_document_id:
        baseline = {
            "kind": "document",
            "document_id": baseline_document_id,
            "section": None,
            "text": None,
        }
    return {
        "question": question,
        "comparison_type": comparison_type,
        "evidence_ledger": evidence,
        # #633: documents the question named that could not be read; the
        # comparison did NOT examine them.
        "named_documents_not_read": raw.get("analysis_named_not_read") or [],
        "claim_clusters": claims.to_api(clusters),
        "gaps": {
            "applicability": applicability,
            "baseline": baseline,
            # Items are produced from the clusters, not invented: a facet with
            # no baseline to compare against is `insufficient_evidence`, never
            # `met`.
            "items": _gap_items(
                clusters,
                baseline_document_id,
                # Claim carries filename and exact_span, not document_id - it
                # is a claim about a sentence, not about a row in a table. The
                # mapping back to a document lives here, where the evidence is.
                {e["evidence_id"]: e["document_id"] for e in evidence},
            ),
        },
        "not_implemented_sections": not_implemented_sections(),
        **budget.to_api(),
        "acronym_map": {"documents_not_ready": len(not_ready_documents),
                        "complete": not not_ready_documents},
    }


#: Where each status sits when the list is ordered. A conflict is the thing a
#: reader most needs to see; "nothing to compare" is the thing they least need
#: and it was arriving first.
_STATUS_RANK = {
    "conflict": 0,
    "possible_gap": 1,
    "met": 2,
    "insufficient_evidence": 3,
    "beyond_requirement": 4,
    "not_applicable": 5,
}


#: Every label `claims.label_cluster` can return, and the gap status it earns
#: WHEN THE PROJECT DOCUMENTS SPOKE. Written as a table rather than an if/else
#: chain because the chain ended in `else: status = "possible_gap"`, and two
#: labels fell through it into a status that means the opposite of what they
#: say:
#:
#:   "addition"   one row carries a measurement or identifier the others lack;
#:                NOTHING IS CONTRADICTED. Measured live, that arrived on screen
#:                as "Possible gap - Retrieval found nothing addressing this"
#:                directly above its own note saying nothing is contradicted.
#:   "unresolved" the unit could not be normalised, so the values could not be
#:                COMPARED. Retrieval found plenty; it is the comparison that
#:                failed, which is what `insufficient_evidence` means.
#:
#: `addition` is ITS OWN BUCKET, never `met` (#1055, planner decision under
#: rule 1, 17 Oct 2026, on #633 item 3). An addition is something the project
#: documents state that no clause of the baseline asks for: there was nothing
#: to check it against, so "met" would be a positive label where no
#: comparison was possible (rule 4: not mentioned is never compliant). It is
#: shown separately as "beyond requirement, not checked" and kept out of the
#: met / possible-gap / conflict tally. Until 17 Oct it mapped to `met`, on
#: the argument that `met` only ever meant "addressed, nothing contradicted";
#: the owner's rule is that a count of met facets must contain only facets
#: a requirement was compared on.
#:
#: A label added to claims.py and not added here becomes
#: `insufficient_evidence` - which overstates nothing - and
#: test_the_label_to_status_mapping_is_exhaustive_and_honest fails, so the
#: omission is loud rather than silent.
STATUS_FOR_LABEL: dict[str, str] = {
    "possible_conflict": "conflict",
    "agreement": "met",
    "addition": "beyond_requirement",
    "unresolved": "insufficient_evidence",
}


def _gap_items(clusters, baseline_document_id: str | None,
               document_of: dict[str, str]) -> list[dict]:
    """Gap items, with the measured facets first and the singletons collapsed.

    THE FINDING WAS BURIED. "Minimum coating thickness shall be 125 µm" - the
    answer - arrived below nine items reading `insufficient_evidence`, each of
    them a facet only one document mentions and therefore nothing to compare.
    Nine rows of "nothing to compare" ahead of the answer is a list that
    hides its own conclusion.

    So: single-row clusters collapse into ONE entry, facets that carry a
    measurement sort above ones that do not, and citation ids are deduplicated
    (7a86abdc251ea774 appeared five times in a single item, which reads as
    five sources and is one).
    """
    items: list[dict] = []
    singletons: list = []
    for c in clusters:
        # A facet only one row speaks to cannot be COMPARED with anything -
        # but if that row carries a measurement it is still a FINDING, and
        # "Minimum coating thickness shall be 125 um" is the answer to the
        # question whether or not a second document repeats it. So only
        # unmeasured singletons collapse; measured ones sort to the top with
        # everything else.
        if (len(c.rows) == 1 and not baseline_document_id
                and not any(r.measurements for r in c.rows)):
            singletons.append(c)
            continue
        rows = list(c.rows)
        baseline_row = next(
            (r for r in rows
             if document_of.get(r.evidence_id) == baseline_document_id), None
        ) if baseline_document_id else None
        others = [r for r in rows if r is not baseline_row]
        if baseline_row is None:
            # NO BASELINE. "met" and "possible_gap" both mean "measured
            # against the authority", and there is no authority, so neither
            # can be assessed - `not_applicable` says that, and the flat
            # `insufficient_evidence` this used to emit said something else
            # and said it about every single row.
            #
            # A DISAGREEMENT is knowable without a baseline: two documents
            # stating different values contradict each other whoever is
            # right. That one keeps its status so it can lead the list.
            status = ("conflict" if c.label == "possible_conflict"
                      else "not_applicable")
        elif others:
            # THE PROJECT DOCUMENTS SPOKE. Whatever the label says about HOW
            # they agree, retrieval did not come back empty - so nothing here
            # may claim it did.
            status = STATUS_FOR_LABEL.get(c.label, "insufficient_evidence")
        else:
            # Only the baseline is in this cluster: no project document
            # addressed the facet at all. That is what `possible_gap` is for,
            # and it is the finding this panel exists to make - so a conflict
            # aside, it stands regardless of the label.
            status = "conflict" if c.label == "possible_conflict" else "possible_gap"
        items.append({
            "facet": c.facet or "(unnamed)",
            "status": status,
            "baseline_citation_id": baseline_row.evidence_id if baseline_row else None,
            "baseline_span": baseline_row.exact_span if baseline_row else "",
            # dict.fromkeys, not set: the same evidence id appeared five times
            # in one item, which reads as five sources and is one - and the
            # ORDER is the rank order retrieval produced, so it is kept.
            "project_citation_ids": list(dict.fromkeys(r.evidence_id for r in others)),
            "note": c.note,
            "_measured": any(r.measurements for r in c.rows),
            # How much of the QUESTION this facet is about. facet_key is
            # already (question terms ∩ claim terms), so this is the question's
            # own words rather than a similarity score invented here.
            "_shared": len([k for k in c.key
                            if not k.startswith(("dim:", "designator:"))]),
        })

    # Measured facets first; then the ones the question actually asked about;
    # then by how much the reader needs to see them.
    #
    # Alphabetical order put "coating (%)" above "coating thickness (µm)" on a
    # question about coating thickness - the answer arriving sixth in a list
    # of fourteen, which is the burial this ordering exists to prevent.
    items.sort(key=lambda i: (not i.pop("_measured"),
                              -i.pop("_shared"),
                              _STATUS_RANK.get(i["status"], 9),
                              i["facet"]))

    if singletons:
        # ONE entry for all of them, naming what they are rather than
        # repeating "insufficient_evidence" once per facet.
        facets = sorted({c.facet for c in singletons if c.facet})
        cited = list(dict.fromkeys(
            r.evidence_id for c in singletons for r in c.rows))
        items.append({
            "facet": f"stated once, nothing to compare ({len(singletons)})",
            "status": "insufficient_evidence",
            "baseline_citation_id": None,
            "baseline_span": "",
            "project_citation_ids": cited,
            "note": (
                "Only one document speaks to each of these, so there is "
                "nothing to compare them against: "
                + "; ".join(facets[:8])
                + ("; and others" if len(facets) > 8 else "")
            ),
        })
    return items


# ------------------------------------------------------- the advisory gate

#: The document layer produced nothing to advise on. Prefixed to the summary's
#: OWN refusal so the reader is told which of them happened - the model
#: declined, the model returned nothing, the evidence did not fit - rather than
#: being handed a second sentence that means "something went wrong".
REFUSAL_NO_DOCUMENT_LAYER = (
    "no recommendation: the document layer produced no cited sentence"
)

#: What the advice rests on when the summary produced nothing but the gap
#: analysis did. Rendered as the FIRST sentence of the recommendation and
#: carrying its citations, because advice built on a different footing than
#: last time, presented identically, is the reader being misled by omission.
#:
#: No digits in it, deliberately: a numeral here would be measured against the
#: cited spans by the same gate that measures the model's.
GAP_EVIDENCE_PREFACE = (
    "This advice rests on the gap analysis evidence cited here rather than on a "
    "documented summary, because no summary sentence survived the citation check."
)

#: A facet nothing could be compared against is not evidence that something is
#: there. Every other status - conflict, possible gap, met, insufficient
#: evidence - was reached because a document SPOKE, and the passage it spoke in
#: is cited on the item.
NOT_APPLICABLE = "not_applicable"

#: The generation ran and produced nothing that could be cited. Not the same
#: fact as "the document layer was silent", so not the same sentence.
REFUSAL_NO_ADVICE = (
    "no recommendation: the advisory generation produced no sentence a "
    "supplied source supported"
)


def advisory_refusal(summarised: synthesis.Summary) -> str | None:
    """Why the advisory layer has nothing to stand on, or None.

    The gate is on the SENTENCES, not on the refusal string: a summary with no
    finding has nothing cited in it whatever it says about itself, and a new
    refusal reason added to synthesis.py is gated on the day it is written
    rather than on the day someone remembers to add it to a list here.
    """
    if summarised.findings:
        return None
    why = summarised.refusal or "the summary produced no cited sentence"
    return f"{REFUSAL_NO_DOCUMENT_LAYER} ({why})"


def gap_evidence_ids(gap: dict) -> list[str]:
    """Evidence ids cited by gap items that found something, in item order.

    `not_applicable` means "there is no baseline to measure this against", so
    the facet is not a finding and its citations are not a footing for advice.
    Everything else on the list was reached because a document said something,
    and what it said is cited - so it is evidence a recommendation may rest on
    even when the summary generation produced nothing.
    """
    ids: list[str] = []
    for item in gap.get("gaps", {}).get("items", []):
        if item.get("status") == NOT_APPLICABLE:
            continue
        for eid in (item.get("baseline_citation_id"),
                    *item.get("project_citation_ids", [])):
            if eid and eid not in ids:
                ids.append(eid)
    return ids


# ------------------------------------------------------------------ stage 4


def recommendation(question: str, scope: access.AccessScope, *, limit: int = 8,
                   baseline_document_id: str | None = None,
                   generate=None) -> dict:
    """One advisory recommendation, with its confidence derived from checks.

    `high` is structurally unreachable - the same rule that forbids
    `coverage.complete === true`. Confidence comes from checks that FIRED,
    each named, so a reader can see why it is what it is rather than being
    handed a number.
    """
    evidence, _raw = gather(question, scope, limit=limit)
    gap = gaps(question, scope, limit=limit,
               baseline_document_id=baseline_document_id)
    given, held_back = _for_the_writer(evidence, generate)
    summarised = _synthesise(question, given, limit, generate)

    checks = synthesis.confidence_checks(
        gaps_applicability=gap["gaps"]["applicability"],
        document_statuses=[],
        cluster_labels=[c["label"] for c in gap["claim_clusters"]],
        evidence_text_sources=[e["text_source"] for e in evidence],
        # This build computes no coverage object for an analysis, and a
        # missing check must not read as a passing one.
        coverage_complete=None,
        summary_truncated=summarised.truncated,
        evidence_was_removed=bool(summarised.evidence_removed),
    )
    # THE GATE (#90), partially opened. Advice used to require cited summary
    # sentences and nothing else, so a summary the model declined took the
    # recommendation down with it even when the mechanical comparison - which
    # needs no model at all - had found conflicts and cited them. Two footings
    # are now allowed and they are not interchangeable:
    #
    #   * the summary stood: advise over the whole evidence ledger, as before;
    #   * the summary produced nothing but gap facets did: advise over THOSE
    #     facets' evidence only, and say so in the first sentence.
    #
    # What has NOT been weakened: with no cited summary sentence AND no gap
    # facet, nothing cited exists, the model is not called, and the reader is
    # told the document layer was silent and why.
    why = advisory_refusal(summarised)
    preface = None
    if why is None:
        rec_evidence = given
    else:
        cited = set(gap_evidence_ids(gap))
        rec_evidence = [e for e in given if e["evidence_id"] in cited]
        preface = GAP_EVIDENCE_PREFACE
    if not rec_evidence:
        return {
            "question": question,
            "evidence_ledger": evidence,
            "papers_not_given": held_back,
            "recommendation": None,
            "recommendation_refusal": why or REFUSAL_NO_DOCUMENT_LAYER,
            "public_market_findings": market.findings()["findings"],
            "not_implemented_sections": not_implemented_sections(),
        }

    removed: list[tuple[str, str]] = []
    from . import claude_only

    writer = generate or (app_generate(frozenset(e["document_id"] for e in rec_evidence)) if claude_only.on() else ollama_generate)
    with synthesis.provider_window(CLAUDE_COLLECTION_PROMPT_TOKENS if generate is None and claude_only.on() else 0):
        rec = _generate_or_refuse(
            synthesis.recommend, question, rec_evidence, writer,
            checks=checks, basis="documents_only", preface=preface, removed_out=removed)
    return {
        "question": question,
        "evidence_ledger": evidence,
        "papers_not_given": held_back,
        "recommendation": synthesis.recommendation_to_api(rec),
        # B34: what the checks took out of the advice, with why. Present
        # whether or not a recommendation survived - "every sentence was
        # removed" is when a reader needs it most.
        "removed": [{"sentence": s, "reason": r} for s, r in removed],
        # Null recommendation, named reason. A card that renders nothing and a
        # card that was refused look identical, and mean opposite things.
        "recommendation_refusal": (
            None if rec is not None
            else why or REFUSAL_NO_ADVICE
        ),
        "public_market_findings": market.findings()["findings"],
        "not_implemented_sections": not_implemented_sections(),
    }

