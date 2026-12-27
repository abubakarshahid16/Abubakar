"""Document lifecycle state machine.

Documents were being left at `embedding` forever with `indexed_at` null,
because nothing ever moved them on. Every state is defined here, with the
transitions that are legal, so a finished document always reaches a terminal
state and the UI never has to guess.

Ingestion order matters: the keyword index is built BEFORE embedding, so a
document becomes answerable as soon as chunking and FTS are done. Embedding
then upgrades it from keyword-only to hybrid in the background.
"""

from __future__ import annotations

# ---------------------------------------------------------------- states

QUEUED = "queued"
EXTRACTING = "extracting"
CHUNKING = "chunking"
INDEXING_KEYWORD = "indexing_keyword"
PARTIALLY_SEARCHABLE = "partially_searchable"   # keyword search works, vectors pending
READY = "ready"                                  # keyword + vector both complete
#: Processing completed successfully but produced nothing searchable - a fully
#: scanned PDF, or a document whose every chunk was excluded. Calling that
#: "ready" tells an operator the document is usable when it answers nothing.
NO_SEARCHABLE_CONTENT = "no_searchable_content"
FAILED = "failed"
#: Stored on purpose, and deliberately NEVER indexed.
#:
#: A workbook - a CRS template - is a FORM TO BE FILLED, not corpus content.
#: It is kept so it can be previewed and downloaded, and it is never extracted,
#: OCR'd, chunked, embedded or made retrievable. Nothing in it should ever come
#: back as the answer to an engineering question.
#:
#: This is a DECISION WITH ITS OWN STATE rather than a document that happens to
#: crash in `extract`. A failed extraction would land in `failed`, which says
#: something went wrong, and an operator would keep trying to fix it. This says
#: the opposite: nothing went wrong and nothing is going to happen.
#:
#: It is TERMINAL, which is the load-bearing part. `IngestionWorker.
#: _next_document` selects every status outside `TERMINAL_STATES |
#: {PARTIALLY_SEARCHABLE}`, so a non-terminal state here would have the worker
#: pick the workbook up on every poll, forever, exactly as the
#: `no_searchable_content` omission once did.
STORED_NOT_INDEXED = "stored_not_indexed"
#: A MERGED PDF split into its documents (WP008, `merged_split`). The merged file is kept as the original
#: evidence; each part is its own document and is read in on its own. TERMINAL and not searchable, for the
#: same reason as above: nothing failed, and indexing the whole file again would answer every question twice.
SPLIT_INTO_PARTS = "split_into_parts"

#: A person stopped the reading (owner order of 2 Dec 2026: "Stop reading this document"). The file stays
#: stored with every page already read; nothing more happens until someone asks to read it again, which goes
#: back to EXTRACTING - the universal resume point - so extraction continues from its last checkpoint (every
#: `page_batch_size` pages) and unchanged chunks are not rebuilt. TERMINAL, so the worker never picks it up,
#: and NOT answerable: a half-read document does not answer questions as if it were whole.
STOPPED = "stopped"

#: The states in which a document is still being read, so a person may stop it. `partially_searchable` is
#: one: a scanned document spends most of its reading there (recognition, then vectors).
STOPPABLE_STATES = frozenset({QUEUED, EXTRACTING, CHUNKING, INDEXING_KEYWORD, PARTIALLY_SEARCHABLE})

ALL_STATES = (
    QUEUED,
    EXTRACTING,
    CHUNKING,
    INDEXING_KEYWORD,
    PARTIALLY_SEARCHABLE,
    READY,
    NO_SEARCHABLE_CONTENT,
    STORED_NOT_INDEXED,
    STOPPED,
    SPLIT_INTO_PARTS,
    FAILED,
)

#: States from which no further work happens.
TERMINAL_STATES = frozenset(
    {READY, NO_SEARCHABLE_CONTENT, STORED_NOT_INDEXED, SPLIT_INTO_PARTS, STOPPED, FAILED}
)

#: States in which the document can already answer questions.
ANSWERABLE_STATES = frozenset({PARTIALLY_SEARCHABLE, READY})

#: FINISHED AND NOT ANSWERABLE: `failed`, `no_searchable_content`,
#: `stored_not_indexed`. Search never returns a chunk of a document in one of
#: these (`searchable_scope`, read by fts_index.search and vector_store.search).
#: A `failed` document used to keep answering from the chunks an earlier pass
#: had indexed while the Documents page called it failed - two contradictory
#: statements about one document (audit 2026-09-30).
#:
#: THE DECISION, and why it is not simply "only ANSWERABLE_STATES". A document
#: IN PROGRESS (queued, extracting, chunking, indexing_keyword) that already
#: has chunks is being RE-processed; those chunks are its last complete build,
#: replaced atomically by `chunk_document`, and hiding them would take a
#: document out of search for the length of every re-process. So in-progress
#: documents keep their last build; only a document that has STOPPED without
#: being answerable is excluded. A first-time in-progress document has no
#: chunks, so it is unaffected either way.
NOT_SEARCHABLE_STATES = TERMINAL_STATES - ANSWERABLE_STATES


def searchable_scope(allowed_document_ids: frozenset[str]) -> frozenset[str]:
    """Narrow a caller's scope to documents search may answer from.

    Only ever NARROWS (CLAUDE.md rule 5): the result is a subset of what was
    passed in. Applied before ranking, like the access scope, so a failed
    document cannot take a candidate slot either.
    """
    if not allowed_document_ids:
        return frozenset()
    from . import document_copies
    from .db import connect   # lazy: this module stays importable without a DB

    marks = ",".join("?" * len(NOT_SEARCHABLE_STATES))
    stopped = {r[0] for r in connect().execute(
        f"SELECT id FROM documents WHERE status IN ({marks})",
        tuple(sorted(NOT_SEARCHABLE_STATES)))}
    # one paper held twice takes one place: its copy steps back for the kept file
    return document_copies.without_copies(connect(), frozenset(allowed_document_ids) - stopped)

#: A document is only "ready" when embedding has finished. Anything earlier
#: that can answer is "partially searchable" - never labelled ready.
LEGAL_TRANSITIONS: dict[str, frozenset[str]] = {
    QUEUED: frozenset({EXTRACTING, STOPPED, FAILED}),
    EXTRACTING: frozenset({EXTRACTING, CHUNKING, STOPPED, FAILED}),
    CHUNKING: frozenset({INDEXING_KEYWORD, STOPPED, FAILED}),
    INDEXING_KEYWORD: frozenset({PARTIALLY_SEARCHABLE, NO_SEARCHABLE_CONTENT, STOPPED, FAILED}),
    # embedding runs in the background from here; the document stays
    # answerable throughout and only then becomes ready
    # CHUNKING is legal from here for the same reason it is legal from READY:
    # the page text changed and has to be re-chunked. OCR writes recognised
    # text for a scanned page of an already-answerable document, which is a
    # revision of that page's content - so recognition rounds go back through
    # chunking and the keyword index, and the document becomes progressively
    # searchable. Omitting it made every scanned document reach `failed` with
    # "cannot go from 'partially_searchable' to 'chunking'", which only a run
    # from a clean clone surfaced.
    PARTIALLY_SEARCHABLE: frozenset(
        {PARTIALLY_SEARCHABLE, CHUNKING, READY, NO_SEARCHABLE_CONTENT, STOPPED, FAILED}
    ),
    READY: frozenset({CHUNKING, FAILED}),   # re-ingest on a new revision
    NO_SEARCHABLE_CONTENT: frozenset({CHUNKING, EXTRACTING, FAILED}),
    # A DEAD END, and that is the point. There is no transition out of it,
    # because every state it could move to is a processing state and a
    # workbook is never processed. A document arrives here only by being one,
    # never by failing at something.
    STORED_NOT_INDEXED: frozenset(),
    # Read again: back to the resume point. Nothing else leaves it.
    STOPPED: frozenset({EXTRACTING}),
    SPLIT_INTO_PARTS: frozenset(),
    FAILED: frozenset({QUEUED, EXTRACTING, CHUNKING, FAILED}),
}
# WP008: a merged PDF is split from wherever it stands: at its first pass (automatic), or once read in, when a
# person accepts the offer to split it. Its chunks and pages stay; the terminal state takes it out of search.
# A STOPPED document is never split: a person stopped its reading, and "Read this document again" is its only
# way on (owner order of 2 Dec 2026; #2052 F2).
for _state, _next in LEGAL_TRANSITIONS.items():
    if _state not in (STORED_NOT_INDEXED, SPLIT_INTO_PARTS, STOPPED):
        LEGAL_TRANSITIONS[_state] = _next | {SPLIT_INTO_PARTS}


class IllegalTransition(ValueError):
    pass


def can_transition(current: str, nxt: str) -> bool:
    return nxt in LEGAL_TRANSITIONS.get(current, frozenset())


def check_transition(current: str, nxt: str) -> None:
    if nxt not in ALL_STATES:
        raise IllegalTransition(f"unknown state {nxt!r}")
    if not can_transition(current, nxt):
        raise IllegalTransition(f"cannot go from {current!r} to {nxt!r}")


def is_answerable(state: str) -> bool:
    return state in ANSWERABLE_STATES


def is_terminal(state: str) -> bool:
    return state in TERMINAL_STATES


def label(state: str, embedded: int, total: int) -> str:
    """Honest human label. A partially processed document is never 'ready'."""
    if state == READY:
        return "ready"
    if state == NO_SEARCHABLE_CONTENT:
        return "no searchable content"
    if state == STORED_NOT_INDEXED:
        # Says what it IS and what it is NOT, because the reader's next
        # question is "why does searching not find it".
        return "stored - not searchable"
    if state == STOPPED:
        return "stopped - not searchable"
    if state == SPLIT_INTO_PARTS:
        return "split into parts"
    if state == PARTIALLY_SEARCHABLE:
        return f"partially searchable - {embedded}/{total} embedded"
    return state.replace("_", " ")
