"""Typed response models.

Every 200 was documented as `string` and every error as "Undocumented", which means the
frontend types were guesses. The UI is generated against this contract, so an untyped
contract is a UI that cannot be trusted to match the API.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer

from .paging import ListPage
from .review_progress import ReviewProgressDetail

DocStatus = Literal[
    "queued",
    "extracting",
    "chunking",
    "indexing_keyword",
    "partially_searchable",
    "ready",
    "no_searchable_content",
    #: A workbook: stored and previewable, deliberately never indexed. See
    #: `states.STORED_NOT_INDEXED` for why this is its own state rather than a document
    #: that failed to extract.
    "stored_not_indexed",
    #: A person stopped the reading; the file stays stored and can be read again (`states.STOPPED`).
    "stopped",
    #: WP008: a merged PDF split into its documents; kept as the original, not indexed (`states.SPLIT_INTO_PARTS`).
    "split_into_parts",
    "failed",
]

ChunkKind = Literal["prose", "table", "toc", "frontmatter", "index", "references",
                  "revision_history", "header_footer", "tracked_change", "comment",
                  "unsupported_script"]

#: What part a document plays in a submittal review.
#:
#: THIS IS THE ENFORCEMENT POINT for the five legal roles. The column is plain
#: TEXT with no CHECK constraint, deliberately - this schema carries exactly
#: one CHECK (roles.kind), and SQLite cannot ALTER-ADD a CHECK, so a second one
#: would force a table rebuild at the next column migration. Validating here
#: instead means a bad value is refused at the API boundary with a message
#: naming the field, rather than raising sqlite3.IntegrityError from inside a
#: write. A value that never crosses this boundary is not validated by it, so
#: any writer that bypasses the API must state its own vocabulary check.
#:
#: NOT ACCESS CONTROL (CLAUDE.md rule 5). A role says what a document is for;
#: the grant tables say who may read it.
DocumentRole = Literal[
    "CONTRACTOR_SUBMITTAL",
    "COMPANY_STANDARD",
    "CONTRACT_DOCUMENT",
    "SPECIFICATION",
    "SUPPORTING_DOCUMENT",
    "CRS_TEMPLATE",
]

#: Where a DOCUMENT stands in the review workflow.
#:
#: MASTER-PLAN SECTION 6 METADATA MAPPING, RESOLVED: "review status" is
#: **derived, never stored**. There is no `review_status` column and there must
#: not be one. The authority is `review_runs.status` for the latest run over
#: that submittal, and a document with no run is `not_reviewed`. A column here
#: would be a second home for a claim `review_runs` already owns, which is
#: CLAUDE.md rule 8 - "fix a claim in every home it lives in" - broken at
#: design time rather than discovered later.
#:
#: `not_reviewed` is a real answer and NOT null: the question "has this been
#: reviewed" has a definite answer for every document, and it is "no".
#: The remaining values mirror `review_runs.status` exactly, so the two cannot
#: drift into two vocabularies. That mirror had gone stale: `review_jobs.py`
#: sets `review_runs.status` to `queued` on insert and again when a job is
#: restored to the queue after a retry, and to `cancelled` on cancellation,
#: but neither value was listed here - `review_status_for()` passes the raw
#: `review_runs.status` straight through with no translation, so either value
#: made `GET /api/documents` fail its own response validation for every
#: caller, not just the one document in that state (2026-09-28, found live
#: while uploading standards: a review run had gone back to `queued`).
#: `pending` is the column's DEFAULT and is kept even though nothing sets it
#: explicitly today (`review_jobs.py` inserts a row with status already
#: `queued`) - it is a real state, not the same as an empty documents list.
#: Named apart from the guided-review finding status on purpose - that one is
#: where a single FINDING stands (`open`, `resolved`...). Two different
#: questions about two different things; one name for both is how a finding's
#: state ends up rendered on a document card. `contracts/types.ts` carries the
#: same distinction.
DocumentReviewStatus = Literal[
    "not_reviewed",
    "pending",
    "queued",
    "running",
    "cancelled",
    "completed",
    "failed",
    # a general review that ended early (P8, 27 Nov 2026): its lines are kept, but it is never "Review complete"
    "stopped",
]

#: Whether a submittal meets one requirement. A SECOND vocabulary beside the
#: guided-review `status`/`disposition`, never a replacement for them.
#:
#: The seven are not collapsible to a boolean, and that is the point:
#:   * MISSING_INFORMATION is NOT NON_COMPLIANT - "the submittal does not say"
#:     is not "the submittal is wrong", and the honesty invariant that "not
#:     mentioned is never compliant" has an equal and opposite half.
#:   * CONDITIONAL carries a verdict that holds only if something else is true.
#:   * NOT_APPLICABLE means the requirement does not govern this submittal.
#:   * NEEDS_ENGINEER_REVIEW is the machine declining to answer, which is a
#:     result and must be storable as one rather than rounded to a guess.
#:   * NOT_IN_DOCUMENT_SCOPE (B9) is a requirement this SUBMITTAL TYPE cannot
#:     answer - it is checked in another document. Not an omission by the
#:     contractor (that is MISSING_INFORMATION) and not a failure.
#: NULL (no value at all) is distinct from every one of these: it means no
#: verdict was ever recorded, which is what every pre-existing finding row is.
ComplianceStatus = Literal[
    "COMPLIANT",
    "NON_COMPLIANT",
    "MISSING_INFORMATION",
    "CONDITIONAL",
    "NOT_APPLICABLE",
    "NEEDS_ENGINEER_REVIEW",
    "NOT_IN_DOCUMENT_SCOPE",
]


class ApiError(BaseModel):
    """The only error shape the API returns. Never carries internal detail."""

    code: str = Field(examples=["not_found"])
    message: str = Field(examples=["no document with that id"])
    document_id: str | None = None
    stage: str | None = None
    at: str | None = Field(default=None, examples=["2026-09-04T00:00:00Z"])


class ErrorEnvelope(BaseModel):
    """FastAPI wraps HTTPException detail under `detail`."""

    detail: ApiError


class MergedSplit(BaseModel):
    """WP008: on a merged PDF, its split into parts, or the OFFER to split it (`merged_view`). Counts only."""

    method: Literal["outline", "footer"] = Field(
        description="outline: file-name bookmarks; footer: 'Page N of M' restarting at 1"
    )
    offer: bool = Field(
        False,
        description="read in whole; a person may choose to split it (POST /api/documents/{id}/split)",
    )
    may_split: bool = Field(
        False,
        description="this caller may accept the offer: an administrator or the uploader",
    )
    may_withdraw: bool = Field(
        False,
        description="this caller may stop the split under way: an administrator or the person who accepted it",
    )
    error: str | None = Field(
        None,
        description="why the last split stopped (its kind and counts); the file stayed one searchable document",
    )
    parts_total: int
    parts_done: int
    parts_added: int = Field(description="parts read in as their own documents")
    parts_held_other_access: int = Field(
        0,
        description="parts the library already holds where a reader of this file may not read them",
    )
    parts_already_held: int = Field(
        description="parts the library already held (same bytes or same words)"
    )
    finished: bool


class MergedPartOf(BaseModel):
    """WP008: on a part of a merged PDF, where it sits in the merged file. Its page n is the merged file's page
    first_page + n - 1. Absent when the caller may not read the merged file."""

    parent_id: str
    parent_filename: str
    first_page: int
    last_page: int
    method: Literal["outline", "footer", "gap"]
    incomplete_note: str | None = None


class MergedPart(BaseModel):
    """WP008: one part of a merged PDF (GET /api/documents/{id}/parts). A linked document the caller may not
    read is null, never named."""

    part_no: int
    first_page: int
    last_page: int
    method: Literal["outline", "footer", "gap"]
    title: str
    incomplete_note: str | None = None
    state: Literal["planned", "written", "duplicate"]
    document_id: str | None = None
    already_held_as: str | None = None
    already_held_note: str | None = Field(
        None,
        description="why it is held, or why it may be a new revision of a held document",
    )
    held_other_access: bool = False
    may_be_revision_of: str | None = None
    error: str | None = Field(
        None, description="why this part could not be made on the last try (its kind)"
    )


class SplitAccepted(BaseModel):
    """WP008: a person accepted the offer to split a merged PDF; the worker splits it."""

    document_id: str
    parts_total: int


class SplitProgress(BaseModel):
    """WP008: the merged PDF being split now, as counts."""

    parts_done: int
    parts_total: int


class DocumentError(BaseModel):
    code: str
    message: str


class Document(BaseModel):
    id: str
    filename: str = Field(description="the name shown: a person's correction if one was made, else the automatic name")
    display_name: str | None = Field(None, description="the name a person chose to show; null = none chosen")
    automatic_name: str | None = Field(None, description="the automatic name, never changed by a rename")
    sha256: str
    size_bytes: int
    page_count: int | None = Field(None, description="null until the manifest is read")
    pages_done: int
    chunk_count: int = Field(description="retrievable chunks - what search can see")
    chunk_count_total: int = Field(description="every chunk row, including excluded")
    embedded_count: int
    status: DocStatus
    needs_ocr_pages: int = Field(
        description="pages routed to recognition (`ocr.route_page`): no usable "
        "text layer, or mostly scanned image with only a thin text layer (a "
        "digital header or stamp over a scan). Not the same as recognised_pages: "
        "some are blank, some failed, and on a page that also has a text layer "
        "recognition may add nothing new"
    )
    recognised_pages: int = Field(
        0,
        description="pages OCR actually read text from. A COUNT, never a "
        "badge: a 546-page document with 12 recognised pages must not be "
        "presented as 'OCR'd'. State the fraction.",
    )
    equation_pages: int = Field(description="maths did not survive extraction")
    pagination: str | None = Field(
        None,
        description="'flow' for a Word document: it has no fixed pages, its "
        "'pages' are reading units and a citation is the chunk's locator "
        "(heading path and paragraph). null for a PDF, which is cited by page.")
    error: DocumentError | None = None
    pages_excluded: int = Field(
        0, description="pages search cannot see at all - not a quiet count"
    )
    pages_excluded_characters: int = 0
    pages_excluded_with_clause_headings: int = Field(
        0,
        description="excluded pages that carried numbered clause headings AND "
        "real prose. Should always be zero; if it is not, real content was "
        "almost certainly dropped",
    )
    uploaded_at: str
    indexed_at: str | None = None
    classification: DocumentClassification | None = Field(
        None, description="this document's classification, carried on the "
                          "list so the Documents page makes ONE request, not "
                          "one per document. Same shape as "
                          "GET /documents/{id}/classification. Only on the "
                          "list; null elsewhere")
    disciplines: list[str] = Field(
        description="The disciplines this document is granted to - its category "
        "as the access model defines it. Empty means no discipline holds it and "
        "only an administrator can read it. Read from the grant tables, never "
        "inferred from the filename or the content."
    )
    # ----------------------------------------- AI submittal review, phase 2
    # The Documents page columns. Every one is null on every document
    # classified before this workflow existed, and null renders as nothing.
    document_role: DocumentRole | None = None
    document_number: str | None = None
    title: str | None = Field(
        None, description="the human title. Null means none recorded; the UI "
                          "falls back to the filename rather than inventing one")
    revision: str | None = None
    equipment_type: str | None = None
    project: str | None = None
    superseded_by: str | None = Field(
        None, description="the document id that replaced this one. Null means "
                          "this document is current, unless superseded_by_unreadable")
    superseded_by_unreadable: bool = Field(
        False, description="replaced by a document the caller cannot open: its id is left out (rule 5)")
    #: DERIVED from the latest review_runs row, never stored. `not_reviewed` is
    #: a real answer, not a null - see `ReviewStatus`.
    review_status: DocumentReviewStatus = "not_reviewed"
    #: When the document's newest COMPLETE review finished (a run that did not stop early); None when there is none. Derived.
    last_complete_review_at: str | None = None
    #: WP008: a merged PDF's split, and a part's place in its merged file (`merged_view`). Null when neither.
    split: MergedSplit | None = None
    part_of: MergedPartOf | None = None


class OkfReport(BaseModel):
    """#513: the OKF build report for one standard. Counts and ids only."""

    document_id: str
    version: int
    standards_asked: int
    not_readable: list[str]
    not_held: list[str]
    concepts: dict[str, int] = Field(description="concepts built, by kind")
    links: dict[str, int] = Field(description="cited links written, by relation")
    unresolved: dict[str, int] = Field(
        description="requirements whose citation does not resolve, by closed reason; "
                    "they are written with no link")
    requirements_without_a_clause: int
    problems: int = Field(description="links that break the rule 'no link without a "
                                      "resolving citation'; a built set has 0")


class OkfApproval(BaseModel):
    """R29/#833: an engineer's decision on one OKF concept, read back fresh
    every time - `stale` when the standard's own text has changed since."""

    status: Literal["draft", "confirmed", "rejected", "stale"]
    decided_by: str | None
    decided_at: str | None
    previous_status: Literal["confirmed", "rejected"] | None = None


class StandardClause(BaseModel):
    """One clause of a standard, resolving to the chunk it was read from."""

    clause: str
    parent_clause: str | None = Field(
        None, description="null for a top-level clause - a real answer, not a "
                          "missing one: it is the root of the hierarchy")
    depth: int
    title: str | None = None
    page: int
    chunk_id: str = Field(
        description="the chunk this clause was read from, so it resolves to a "
                    "passage a reader can open")


class StandardRequirement(BaseModel):
    """One atomic requirement, with its resolving citation.

    Phase 3A carries no requirement_type, operator, value, unit, condition or
    exceptions. Those are 3B, and half a numeric limit is worse than none: a
    row carrying `value: 90` with no operator reads as a limit and is not one.
    """

    id: str
    standard_document_id: str
    clause: str | None = Field(
        None, description="NULL when the parser could not identify one. Never "
                          "guessed and never inherited from the preceding "
                          "clause - an inherited number is a citation that "
                          "resolves to the wrong place")
    page: int | None
    chunk_id: str | None
    requirement_text: str
    source_text: str | None = Field(
        None, description="the verbatim span. Separate from requirement_text "
                          "because 3B will normalise one and must not lose the "
                          "other")
    category: str | None = None
    extraction_method: str | None = Field(
        None, description="'extracted' until a human confirms it: a guess "
                          "stays labelled a guess")
    confidence: float | None = Field(
        None, description="A HEURISTIC, not a probability. Its only job is to "
                          "decide whether a row is presented as a requirement "
                          "or as one awaiting verification")
    confirmed_by: str | None = None
    confirmed_at: str | None = None
    needs_verification: bool = Field(
        description="true while a human has not confirmed a row this extractor "
                    "is unsure of")
    # ------------------------------------------------------------ phase 3B
    requirement_type: RequirementType | None = None
    field: str | None = Field(
        None, description="what is being limited. From a table this is the "
                          "column header the document wrote; from a sentence "
                          "it is null rather than guessed")
    operator: str | None = None
    value: float | None = Field(
        None, description="the NORMALISED number, or null. NULL WHEN THE UNIT "
                          "IS UNKNOWN - never 0, which would read as a limit "
                          "of zero, a real and very different requirement")
    unit: str | None = Field(
        None, description="the canonical unit, or null when the spelling is "
                          "not in claims.py's table")
    raw_value: str | None = Field(
        None, description="exactly as the document wrote it. Preserved so an "
                          "un-normalisable value is still quotable")
    raw_unit: str | None = None
    condition: str | None = Field(
        None, description="the circumstance the requirement holds under. A "
                          "wrong condition NARROWS a requirement and silently "
                          "excuses a real deviation, so it is parsed "
                          "conservatively and is null when unclear")
    exceptions: list[dict] = Field(
        default_factory=list,
        description="carve-outs with their own limits. An exception that is "
                    "dropped turns a compliant PSV into a false finding")
    discipline: str | None = None
    table_row: int | None = None
    unit_from: str | None = Field(
        None, description="'column_header' when the unit was printed only in "
                          "the table's column header, not in the cell")
    needs_verification_reason: str | None = Field(
        None, description="'text_quality' when the text looks garbled or "
                          "mirrored; null when the row is held for confidence "
                          "alone or not held")
    evidence_pages: list[dict] = Field(
        default_factory=list,
        description="every page a repeated table cell was read from, as "
                    "{page, chunk_id}; empty for a row without table identity")
    citation_resolves: bool = Field(
        description="false when the cited chunk is gone - re-extract. Shown "
                    "rather than the row being silently dropped")
    created_at: str
    updated_at: str


#: What kind of thing a requirement states. Phase 3B.
#:
#: NOTHING IS INVENTED FOR TEXT THE PARSER DID NOT UNDERSTAND. An obligation
#: with no recognisable limit is a `statement`, which is a true description of
#: it - not a `numeric_limit` carrying a null value, a shape that reads as a
#: limit nobody bothered to record.
#: Every type `requirements_3b` can STORE - the three core types plus the
#: three it writes for shapes it will not force into a limit
#: (`APPLICABILITY_TRIGGER`, `RELATIVE_LIMIT`, `TABLE_ROW`). The response model
#: listed only three, so a standard holding any of the others failed its
#: requirements list with a 500 (found 2026-09-30 by the frontend contract check).
#: `requirements_3b.STORED_REQUIREMENT_TYPES` is the other home; tests/test_requirement_types_contract.py keeps them equal.
RequirementType = Literal["numeric_limit", "statement", "table_value",
                          "applicability_trigger", "relative_limit", "table_row",
                          "definition", "table_range", "range_limit", "nominal_value", "cross_field_limit"]
RequirementType = Literal[RequirementType, "recommendation"]  # order 288.2

#: An engineer's decision on an extracted requirement.
RequirementDecision = Literal["confirm", "edit", "reject"]


class TableParseResult(BaseModel):
    """One table chunk, parsed or explicitly not."""

    chunk_id: str
    document_id: str
    page: int
    columns: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    parsed: bool
    unparsed_reason: str | None = Field(
        None, description="why this table could not be read. A table that "
                          "could not be parsed is a FACT to report, never an "
                          "absence to skip over")


class TableReport(BaseModel):
    document_id: str
    tables: list[TableParseResult] = Field(default_factory=list)
    tables_total: int
    tables_parsed: int
    tables_unparsed: int
    parsed_fraction: float | None = Field(
        None, description="NONE when the standard has no tables at all, which "
                          "is not 0% and must not render as a failure. A rate "
                          "is never published without its denominator")


class RequirementDecisionRequest(BaseModel):
    decision: RequirementDecision
    edits: dict | None = Field(
        None, description="field -> new value, for `edit`. A correction sets "
                          "extraction_method to 'human': after it the row is a "
                          "person's statement, not a machine's guess")


class ClauseCheckDraft(BaseModel):
    """#645: a check the AI proposed for a clause sentence and code verified,
    waiting for the engineer. Never used for a verdict until accepted."""
    id: str
    requirement_id: str
    standard_document_id: str
    clause: str | None = None
    page: int | None = None
    #: the clause sentence the draft stands on
    source_text: str | None = None
    field: str
    operator: str | None = None
    value: str
    unit: str | None = None
    condition: str | None = None
    #: the exact words of the sentence the limit stands on
    quote: str
    model: str | None = None
    #: draft / accepted / rejected / replaced
    status: str
    decided_at: str | None = None
    new_requirement_id: str | None = None


class ClauseCheckDecisionRequest(BaseModel):
    decision: Literal["accept", "reject"]


class ClauseCheckDecisionResult(BaseModel):
    id: str
    decision: str
    status: str
    #: the confirmed requirement an accepted draft became
    new_requirement_id: str | None = None


class Job(BaseModel):
    """B11: one background job, as its caller may see it.

    Only jobs on documents the caller may read are ever returned. `pages_*` are
    null when the stage does not count pages - never 0."""

    id: str
    document_id: str
    stage: str
    state: str
    priority: int
    retries: int
    error_code: str | None = None
    pages_total: int | None = None
    pages_done: int | None = None
    next_attempt_at: str | None = None
    started_at: str | None = None
    updated_at: str | None = None
    created_by: str | None = None
    code_version: str | None = Field(None, description="the extractor code the output came from")
    config_version: str | None = Field(None, description="config.config_version() at enqueue")
    #: P3: set on review jobs.
    review_run_id: str | None = None
    progress_done: int | None = None
    progress_total: int | None = None
    progress_label: str | None = None
    cancel_requested: bool = False


class JobList(ListPage):
    jobs: list[Job]


class ExtractionJob(BaseModel):
    """A queued or finished background extraction.

    Typed rather than a bare dict because `test_every_endpoint_declares_a_
    typed_success_response` forbids an untyped success body - and it is right
    to: an `additionalProperties: true` response is a contract that promises
    nothing, and the client generator has nothing to generate.
    """

    document_id: str | None = None
    job_id: str | None = None
    state: str = Field(
        description="'none' when no extraction has ever been queued for this "
                    "standard - a real answer, not a missing one")
    error_code: str | None = None
    started_at: str | None = None
    updated_at: str | None = None


class RequirementDecisionResult(BaseModel):
    """What an engineer's decision did.

    `deleted` is true only for a reject, where the row is gone and the audit
    row is what survives.
    """

    id: str
    decision: RequirementDecision
    deleted: bool = False
    extraction_method: str | None = Field(
        None, description="'human' after any confirm or edit: the row is a "
                          "person's statement, not a machine's guess")
    confirmed_by: str | None = None
    confirmed_at: str | None = None
    requirement_text: str | None = None
    clause: str | None = None
    field: str | None = None
    operator: str | None = None
    value: float | None = None
    unit: str | None = None


class RequirementConflict(BaseModel):
    """Two standards limiting the same field differently.

    SURFACED, NEVER RESOLVED. Picking one silently would hide exactly the thing
    an engineer needs to decide, and seniority between two company standards is
    not something this system can know.
    """

    field: str
    requirements: list[dict]


class StandardSummary(BaseModel):
    """One row of the Standards Library list."""

    id: str
    filename: str
    status: DocStatus
    page_count: int | None
    uploaded_at: str
    title: str | None = None
    document_number: str | None = None
    revision: str | None = None
    effective_date: str | None = None
    #: WHAT THE STANDARD'S OWN COVER PAGE SAYS. Evidence, never rewritten.
    discipline: str | None = None
    #: The editorial answer to "are these two the same discipline", derived
    #: from `discipline` and stored beside it. A screen shows this one and
    #: keeps the raw spelling in a tooltip when the two differ - an unmapped
    #: value is simply equal to the raw one, so there is nothing to show.
    discipline_canonical: str | None = None
    superseded_by: str | None = None
    #: replaced by a document the caller cannot open: its id is left out (rule 5); `superseded` stays true
    superseded_by_unreadable: bool = False
    superseded: bool = Field(
        description="excluded from SELECTION for new reviews, and still fully "
                    "readable and citable. Two different questions")
    requirement_count: int = Field(
        description="0 is a real answer meaning NONE EXTRACTED. It never means "
                    "'none required' and never renders as readiness")
    awaiting_verification: int
    held_for_confirmation: bool | None = Field(
        None, description="true while it waits for an administrator to confirm it (#620). "
                          "null on a list that does not say")
    kind: str | None = Field(
        None, description="what the paper itself is, in the Documents page's own words: a paper used as a standard can be a company "
                          "procedure. null on a list that does not say")
    set_kind: str | None = Field(
        None, description="a drawing, or a form for one kind of equipment, of a set of standards; null for a standard to read, and on a list "
                          "that does not say")
    shown_title: str | None = Field(
        None, description="the title read from its own cover or file name when none is stored (shown only, never stored). null when "
                          "neither states one, or on a list that does not say")


class StandardInventoryEntry(StandardSummary):
    """One row of the standards inventory (B5 part 2): `StandardSummary`
    plus family, licence status, source-file hash, and whether any
    submittal the caller may read cites this standard."""

    standard_family: str = Field(
        description="SAES/SAMSS/API/ASME/ASTM/ISO/IEC/NFPA/NACE/KOC/OTHER, "
                    "read from the document number - never a guess beyond "
                    "what the number itself states")
    licence_status: str = Field(
        description="held/licensed_not_held/not_licensed/unknown. A row "
                    "here is always 'held' - it is in the local library")
    source_file_sha256: str | None = None
    cited_by_submittal: bool = Field(
        description="computed live from the same citation detector "
                    "applicability.py uses for review selection - never "
                    "stored, so it can never go stale on re-chunk")


class StandardCitation(BaseModel):
    """Where a missing standard was cited from - one submittal or one SAES
    requirement clause."""

    source_type: str = Field(description="'submittal', 'company paper' (a contract document or a specification) or 'requirement'")
    document_id: str
    filename: str
    clause: str | None = None
    page: int | None = None


class CitedButNotHeld(BaseModel):
    """One standard cited by a submittal or a SAES requirement that is NOT
    in the local library - the missing list for the CRS and for the owner
    to take to the standards body. Every citation is listed; a standard
    cited from three places is one row, not three."""

    identifier: str = Field(description="as it was cited, not normalised")
    standard_family: str
    licence_status: str = Field(
        description="never 'held' here by construction - this list is only "
                    "standards NOT in the library")
    cited_by: list[StandardCitation]


class StandardObtainPointer(BaseModel):
    """Where a missing standard is obtained. A fixed publisher catalogue page,
    never a search URL carrying the identifier; no url for a company standard
    or an unrecognised publisher - never a guessed site."""

    publisher: str | None = None
    url: str | None = None
    note: str


class MissingStandard(CitedButNotHeld):
    """A cited-but-not-held standard, with where to get it and what has been
    done about it: MISSING_LOCALLY (nothing recorded), REQUESTED, OBTAINED."""

    status: str
    note: str | None = None
    requested_by: str | None = None
    requested_at: str | None = None
    obtain: StandardObtainPointer


class StandardRequestBody(BaseModel):
    identifier: str = Field(min_length=1, max_length=200)
    note: str | None = Field(default=None, max_length=1000)


class StandardRequestResult(BaseModel):
    identifier: str
    status: str
    requested_by: str
    requested_at: str


class ExternalCopyBody(BaseModel):
    identifier: str = Field(min_length=1, max_length=200,
                            description="the standard's number, as cited")
    obtained_from: str = Field(min_length=1, max_length=500,
                               description="publisher, order or licence reference")


class StandardProvenance(BaseModel):
    """A held standard recorded as obtained externally. `current` is false
    when the file was replaced after the record was made."""

    document_id: str
    source_type: str
    identifier: str
    obtained_from: str
    sha256: str
    recorded_by: str
    recorded_at: str
    current: bool


class StandardProvenanceRead(BaseModel):
    """GET provenance: `provenance` is null when nothing was recorded - not
    claimed either way, never read as "company"."""

    provenance: StandardProvenance | None = None


class ApplicabilityStatus(BaseModel):
    """One standard, classified for one submittal (B5, per the master
    order): applicable and assessable, applicable but needs another
    document, not applicable (with a reason), or unknown."""

    standard_document_id: str
    document_number: str | None = None
    filename: str
    status: str = Field(
        description="applicable_assessable | applicable_needs_another_"
                    "document | not_applicable | unknown")
    reason: str


class StandardExtraction(BaseModel):
    """What one extraction run did. Counts, with their boundary stated."""

    document_id: str
    chunks_read: int
    requirements: int
    awaiting_verification: int


class SupersedeRequest(BaseModel):
    superseded_by: str | None = Field(
        None, description="the document id that replaces this one, or null to "
                          "clear the mark")


class WorkbookSheet(BaseModel):
    """One sheet of a read-only workbook preview."""

    name: str
    rows: list[list[str]] = Field(
        default_factory=list,
        description="POPULATED ROWS ONLY, row-major. Ragged rows are normal - "
                    "a sheet is not a rectangle. An empty cell is an empty "
                    "string and renders as nothing, never as 0")
    truncated: bool = Field(
        False,
        description="the preview stopped short of the sheet's full extent. "
                    "Stated rather than applied silently: a preview that "
                    "quietly stops at row 500 lies about what the file holds")


class WorkbookPreview(BaseModel):
    sheets: list[WorkbookSheet] = Field(default_factory=list)
    truncated: bool = False


class DocumentPage(BaseModel):
    """A bounded document listing; authorization and filtering happen before paging."""
    items: list[Document]
    total_matching: int
    limit: int
    offset: int


class UploadAccepted(BaseModel):
    document: Document | None = Field(
        None,
        description="ABSENT when the bytes duplicate a document this caller "
                    "may not read (#79). Not an error and not an empty "
                    "record: the response says nothing about a document "
                    "outside the caller's scope, the same answer every read "
                    "path gives. Present in every other case.",
    )
    job_id: str = Field(description="empty when the upload was a duplicate")
    duplicate_of: str | None = Field(
        None,
        description="The document these bytes already match, and null when "
                    "the caller may not read it - the id is derived from the "
                    "content hash, so stating it would confirm the content "
                    "as well as the existence.",
    )
    awaiting_grant: bool = Field(
        False,
        description="The upload was accepted and there is nothing for this "
                    "caller to see until an administrator grants it. About "
                    "the CALLER's request, never about the corpus: it does "
                    "not distinguish a duplicate from anything else, so it "
                    "is not an existence oracle.",
    )


class UploadStart(BaseModel):
    """Start a resumable upload (`POST /api/uploads`): what the one-request upload's form carries, plus the
    file's size and its whole-file SHA-256, which the finished file must match."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=400)
    size: int = Field(ge=1)
    sha256: str = Field(description="lower-case hex SHA-256 of the whole file")
    disciplines: list[str] | None = None
    document_role: str | None = None
    uploaded_from: str | None = None


class UploadFinish(BaseModel):
    """`POST /api/uploads/{id}/complete`, optional: who the person NOW wants the file visible to, and the page.
    A finish whose choice differs from the one the upload started with is refused, never quietly granted."""
    model_config = ConfigDict(extra="forbid")
    disciplines: list[str] | None = None
    uploaded_from: str | None = None


class UploadProgress(BaseModel):
    """A resumable upload as the person who started it sees it: which parts arrived, so a page reloaded or
    a connection dropped continues from there, and the answer once it is finished."""
    id: str
    name: str
    size: int
    chunk_bytes: int = Field(description="the size of every part but the last")
    total_chunks: int
    received: list[int] = Field(description="part numbers stored, from 0")
    received_bytes: int
    finished: bool = Field(description="the file was handed to the one upload path; `result` holds its answer")
    result: UploadAccepted | None = None


class UploadPartStored(BaseModel):
    part: int
    already_had: bool = Field(description="this part had arrived before; it was stored again, no harm done")
    received_count: int


class UploadCancelled(BaseModel):
    cancelled: bool


class ReadingControl(BaseModel):
    """`POST /api/documents/{id}/stop-reading` and `/read-again`."""
    document_id: str
    status: Literal["stopped", "stopping", "extracting"]
    message: str


class UploadDisciplines(BaseModel):
    """Who an upload may be made visible to (#609). Names only, never ids."""

    required: bool = Field(description="false only with authentication off, "
                                       "where every caller reads every document")
    choices: list[str] = Field(description="disciplines this caller may choose: "
                                           "their own, or every discipline for "
                                           "an administrator")
    default: list[str] = Field(description="the caller's own disciplines")


class WorkerStatus(BaseModel):
    alive: bool
    current_document: str | None
    seconds_since_heartbeat: float
    seconds_since_progress: float = Field(
        description="since a document last reached a terminal state"
    )
    documents_completed: int
    pending_count: int
    oldest_pending_age_seconds: float | None
    stalled: bool = Field(
        description="not running, or no heartbeat, or work pending with no progress"
    )
    stalled_reasons: list[str]
    reviewing: bool = Field(
        False, description="a review is running on the worker's review lane; uploads are read beside it (busy, not stopped)"
    )
    uploads_waiting_for_review: int = Field(
        0, description="uploads waiting now because the review lane holds the local model; 0 when none waits"
    )
    splitting: SplitProgress | None = Field(
        None,
        description="WP008: a merged PDF's split under way, parts done of N; null when none",
    )
    last_error: ApiError | None = Field(
        None, description="response-safe only; tracebacks go to the local log"
    )


class HealthWorker(BaseModel):
    """The only worker facts an unauthenticated caller may have.

    Deliberately NOT WorkerStatus. Adding a field to WorkerStatus must never
    silently widen what /api/health exposes, and a separate model is what makes
    that impossible rather than merely discouraged.
    """

    alive: bool
    stalled: bool = Field(
        description="up but not making progress - distinct from down"
    )
    busy: bool = Field(
        description="a document or a review is being processed. WHETHER, never "
        "WHICH: the badge needs this so a healthy long job does not read as a "
        "fault; a boolean says work is under way where an id would say whose."
    )


class Health(BaseModel):
    ok: bool
    embed_model_present: bool
    answer_model_configured: bool = Field(
        description="whether an answer model is configured, NOT which one. The "
        "exact name and version is fingerprinting material and lives on the "
        "scoped /api/metrics."
    )
    ingestion: HealthWorker


class Chunk(BaseModel):
    id: str
    ordinal: int
    page_start: int
    page_end: int
    section: str | None
    kind: ChunkKind
    token_count: int
    content_hash: str
    retrievable: bool
    search_label: str | None = Field(
        None, description="searchable but not body text: what it is ('contents page', 'short fragment')")
    quality_flags: str | None = Field(None, description="why the gate excluded it")
    locator: str | None = Field(
        None, description="Word documents: where the chunk sits, '4.2 > para 3'")
    text: str


class ChunkPage(BaseModel):
    total_matching: int
    limit: int
    offset: int
    chunks: list[Chunk]


class Page(BaseModel):
    page_no: int
    char_count: int
    needs_ocr: bool
    equation_heavy: bool
    batch_no: int
    preview: str


class PagesResponse(BaseModel):
    total: int
    limit: int
    offset: int
    pages: list[Page]


class ExclusionSummary(BaseModel):
    scope: Literal["page", "chunk"]
    rule: str
    count: int
    characters_dropped: int
    clause_heading_pages: int = 0


class Exclusion(BaseModel):
    scope: Literal["page", "chunk"]
    page_start: int | None
    page_end: int | None
    chunk_id: str | None
    rule: str
    reason: str | None
    text_length: int
    text_sample: str
    clause_headings: int = Field(
        0, description="non-zero means this exclusion probably dropped real content"
    )


class ExclusionsResponse(BaseModel):
    total: int
    summary: list[ExclusionSummary]
    limit: int
    offset: int
    excluded: list[Exclusion]


class ExtractResult(BaseModel):
    document_id: str
    filename: str
    pages_total: int | None
    pages_extracted: int
    pages_extracted_this_run: int
    needs_ocr: int
    equation_heavy_pages: int | None = None
    seconds: float
    pages_per_sec: float | None = Field(
        None, description="null when nothing ran or the interval is unmeasurable"
    )
    resumed_from_batch: int
    error: str | None = None


class ChunkResult(BaseModel):
    document_id: str
    filename: str
    pages: int
    chunks: int
    chunks_retrievable: int | None = None
    chunks_non_retrievable: int | None = None
    chunks_by_kind: dict[str, int] | None = None
    chunks_rejected_by_quality_gate: int | None = None
    pages_excluded: int | None = None
    exclusions_recorded: int | None = None
    chunks_this_run: int
    skipped: bool
    reason: str | None = None
    chunks_per_page: float | None = None
    tables_kept_whole: int | None = None
    chunks_spanning_pages: int | None = None
    running_lines_detected: int | None = None
    running_lines_removed: int | None = None
    token_min: int | None = None
    token_median: int | None = None
    token_max: int | None = None
    token_ceiling: int | None = None
    seconds: float
    chunks_per_sec: float | None = None


class EmbedResult(BaseModel):
    document_id: str
    embedded_this_run: int
    embedded_count: int
    chunk_count: int
    status: DocStatus
    indexed_at: str | None


class KeywordHit(BaseModel):
    chunk_id: str
    document_id: str
    filename: str
    section: str | None
    page_start: int
    page_end: int
    bm25: float = Field(description="lower is a better match")
    text: str



class Passage(BaseModel):
    chunk_id: str
    document_id: str
    filename: str
    section: str | None
    locator: str | None = Field(
        None, description="Word documents: '4.2 > para 3', shown instead of a page")
    page_start: int
    page_end: int
    text: str
    score: float
    rrf: float
    boost: float = Field(description="added for exact identifier matches")
    rerank_score: float | None
    bm25: float | None
    cosine: float | None
    keyword_rank: int | None
    dense_rank: int | None
    identifier_hits: list[str]
    text_source: Literal["extracted", "recognised"] = Field(
        "extracted",
        description="'extracted' means the characters came out of the PDF's own "
        "text layer and CAN be called a verbatim quotation. 'recognised' means "
        "OCR read them off a page image - a guess about pixels, which must NEVER "
        "carry the verbatim label. A chunk spanning one recognised page and one "
        "extracted page is 'recognised': the reader cannot tell which sentence "
        "came from where.",
    )
    ocr_min_conf: float | None = Field(
        None,
        description="lowest OCR confidence across the chunk's recognised pages - "
        "the weakest evidence governs. null for extracted text. A number here is "
        "data, not a quality gate: nothing is hidden on the strength of it.",
    )
    ocr_alphabet_violations: int = 0
    ocr_alphabet_sample: str | None = None


# ----------------------------------------------------- classification
#
# WHAT A DOCUMENT IS. Not who may read it - `disciplines` and
# `document_role_access` decide that, and nothing here touches them.
#
# Typed because tests/test_no_internal_leaks.py requires every 2xx to declare
# a schema: an untyped 200 documents itself as `string`, and every frontend
# type written against it is then a guess.


class SubjectRow(BaseModel):
    id: str
    name: str
    kind: Literal["system", "facility", "project_wide"] = Field(
        description="'project_wide' is a KIND, not a system that happens to "
                    "be called Project-wide: 18% of the register applies to "
                    "everything, and those are the documents gap analysis "
                    "holds as baselines")


class ClassificationVocabulary(BaseModel):
    """The filter vocabulary. NOT SCOPED - the COUNTS are.

    A discipline the caller cannot read stays VISIBLE here. Discipline names
    are project structure, effectively the client's org chart, and not
    evidence that any document exists. Hiding one teaches a user the system is
    broken rather than that they need access; showing it beside a zero count
    tells them the truth.
    """

    register_revision: str | None = Field(
        None, description="null when no register has been imported. The "
                          "frontend must not compute a percentage against a "
                          "denominator it was not handed")
    types: list[str]
    disciplines: list[str]
    subjects: list[SubjectRow]
    needs_classification: int = Field(
        description="documents IN THIS CALLER'S SCOPE awaiting confirmation (scoped)")
    awaiting_type: int
    not_in_register: int


class DocumentSubject(BaseModel):
    id: str
    name: str
    kind: str
    suggested_by: str
    confirmed_by: str | None


class DocumentClassification(BaseModel):
    """One document's classification. EVERY FIELD NULLABLE, and NULLs are real.

    `doc_type`/`discipline` null means nothing matched and nothing was
    guessed. `confirmed_by` null means SUGGESTED, NOT CONFIRMED - which is
    the state the needs-classification queue is built from.
    """

    document_id: str
    doc_type: str | None
    discipline: str | None
    document_kind: str | None = Field(
        None, description="W5b-02: datasheet | procedure | study | report | feed | letter, "
        "from the document-type router. NULL is an answer: with state needs_engineer the "
        "router could not decide and an engineer is asked; otherwise it has not run.")
    equipment_type_used: bool | None = Field(
        None, description="True when a review uses the stored equipment type. False for an unconfirmed type on a "
        "procedure, contract or similar paper whose own title does not name it (the header shows no type then). "
        "Null when not judged (a list row).")
    document_kind_state: str | None = Field(
        None, description="suggested (a guess, until a person confirms) | needs_engineer | "
        "confirmed | null (not routed yet)")
    document_kind_evidence: dict | None = Field(
        None, description="the scores and the cue ids that fired; never document text")
    doc_class: str | None = Field(
        None, description="P&ID, DATASHEET, SLD... A CHIP ONLY. Measured: 88% "
                          "derivable and nobody searches by it, so it is "
                          "deliberately not a filter axis")
    register_id: str | None = Field(
        None, description="the register row this document IS, or null when it "
                          "is not in the register at all")
    suggested_by: str = Field(
        description="'register' | 'pattern' | 'none' - WHICH TIER produced "
                    "the value. Kept after confirmation: an admin confirming "
                    "what the register already said is a different fact from "
                    "an admin confirming a guess")
    confirmed_by: str | None
    confirmed_at: str | None
    confirmed: bool
    subjects: list[DocumentSubject]
    # --------------------------------------------- AI submittal review, phase 1
    # Every one of these is null on every document classified before this
    # workflow existed, and null renders as nothing - never as a default role,
    # never as 0, never as "unknown" dressed up as a value.
    document_role: DocumentRole | None = None
    document_number: str | None = None
    title: str | None = Field(
        None, description="the human title, which is NOT the filename. Null "
                          "means none recorded and the UI falls back to the "
                          "filename rather than inventing one")
    revision: str | None = None
    effective_date: str | None = None
    project: str | None = None
    contractor_vendor: str | None = None
    equipment_type: str | None = None
    equipment_tags: list[str] = Field(
        default_factory=list,
        description="flat tag list; stored as a JSON array in one TEXT column "
                    "because nothing joins on it. An empty list means none "
                    "recorded")
    service: str | None = None
    transmittal_number: str | None = None
    superseded_by: str | None = Field(
        None, description="the document id that replaced this one, or null. "
                          "Not a foreign key: deleting the superseding "
                          "document must not erase the fact of supersession")
    superseded_by_unreadable: bool = Field(
        False, description="replaced by a document the caller cannot open: its id is left out (rule 5)")


class DocumentKindUpdate(BaseModel):
    """An administrator confirms (or changes) what sort of document this is."""

    kind: str


class DocumentKindVocabulary(BaseModel):
    kinds: list[dict]
    counts: dict


class DocumentReviewKind(BaseModel):
    """GET /api/documents/{id}/review-kind: the kind the AI reviewer would decide, how, and which review it would get."""

    document_id: str
    kind: str
    known: bool
    source: str
    decided_by: str
    guess: bool
    candidates: list[str] = []
    not_sure_choose: bool = False
    confirmed: bool
    review: str
    rules_of_kind: list[str]
    checklist: str
    equipment_type: str | None = None
    choices: list[dict]
    correct_with: str


class TransmittalCheck(BaseModel):
    """GET /api/documents/{id}/transmittal-check: documents listed on a transmittal against documents held (code only, no AI)."""

    document_id: str
    rows: list[dict]
    counts: dict
    boundary: str


class DocumentKindRouted(BaseModel):
    routed: int
    suggested: int
    needs_engineer: int


class ClassificationUpdate(BaseModel):
    """An administrator's decision. THE ADMIN CAPABILITY IS REQUIRED.

    A wrong classification misroutes searches for EVERYONE, not only for the
    person who set it, so it needs a role that answers for everyone.

    `subject_ids` REPLACES the set rather than merging: an administrator
    removing a subject must be able to remove it, and merging would leave a
    document permanently attached to a comparison it does not belong in.
    """

    doc_type: str | None = None
    discipline: str | None = None
    doc_class: str | None = None
    subject_ids: list[str] = Field(default_factory=list)
    # ----------------------------------------- AI submittal review, phase 2
    # THE ENFORCEMENT POINT for the role vocabulary on the way IN. The column
    # is plain TEXT with no CHECK (see `DocumentRole`), so this annotation is
    # the only thing standing between a typo and a document that no filter
    # will ever match. `DocumentRole` and not `str`: widening this field is
    # mutation M12, and the test that catches it is
    # test_an_invalid_role_is_rejected.
    #
    # Every field is optional and None means "clear it". That is deliberate
    # and is why the route sends the whole record: a PUT replaces the
    # classification, the same way `subject_ids` already replaces the subject
    # set, so an administrator removing a value can actually remove it.
    document_role: DocumentRole | None = None
    document_number: str | None = None
    title: str | None = None
    revision: str | None = None
    effective_date: str | None = None
    project: str | None = None
    contractor_vendor: str | None = None
    equipment_type: str | None = None
    equipment_tags: list[str] = Field(default_factory=list)
    service: str | None = None
    transmittal_number: str | None = None
    superseded_by: str | None = None


class PairChoice(BaseModel):
    """The model's answer when asked which candidate a clause governs.

    THE MODEL CHOOSES; IT NEVER NAMES. `choice` is an INDEX into a list Python
    built, so the model cannot invent a field that was not offered - the worst
    failure available to it is picking the wrong number, which the validation
    chain then checks against the list it was given.

    `extra="forbid"` because a model asked for JSON will happily return extra
    keys, and a response carrying a `field_name` or a `value` it was never
    shown is a response that did not follow the contract. Refusing it is
    `model_malformed`, and the requirement falls back to MISSING_INFORMATION.
    """

    model_config = ConfigDict(extra="forbid")

    #: The candidate index, or None for "none of these". Null is offered
    #: explicitly in the prompt so declining is a sanctioned answer rather than
    #: something the model has to invent a way to say.
    choice: int | None = None
    #: One short sentence. Bounded because it is stored on the finding and
    #: shown to an engineer, and an unbounded field lets a model write an essay
    #: into a column meant for a reason.
    reason: str = Field(default="", max_length=200)


class BulkRoleUpdate(BaseModel):
    """Set ONE role on MANY documents.

    ONE ROLE, NOT A MAP. A per-document role would let a single request mix
    standards and submittals, and the confirmation the UI can show for that is
    "40 documents updated" - which tells a reviewer nothing about what they
    just asserted. One role per request means the sentence on screen is
    "40 documents set to COMPANY_STANDARD", and that is a claim somebody can
    actually check.

    THE VOCABULARY IS ENFORCED HERE, same as `ClassificationUpdate`, and for
    the same reason: the column is plain TEXT with no CHECK, so this annotation
    is what stands between a typo and documents no filter will ever match.
    `document_role` is NOT optional on this model - an omitted role on a bulk
    write would mean "clear the role on all forty", which no caller should be
    able to ask for by leaving a field out.
    """

    document_ids: list[str] = Field(
        min_length=1,
        description="the documents to set the role on. An empty list is "
                    "refused rather than treated as a no-op: it almost always "
                    "means the UI lost its selection, and answering 200/'0 "
                    "updated' to that looks like success",
    )
    document_role: DocumentRole


class BulkRoleFailure(BaseModel):
    """One document the bulk write did NOT touch, and why."""

    document_id: str
    reason: Literal["not_found"] = Field(
        description="`not_found` covers both an id that does not exist and one "
                    "outside the caller's scope - deliberately the SAME answer, "
                    "because a distinct 'forbidden' here would turn this "
                    "endpoint into an existence oracle for documents the caller "
                    "may not read, which is the leak every single-document read "
                    "path already refuses"
    )


class BulkRoleResult(BaseModel):
    """What the bulk write actually did.

    IT REPORTS FAILURES BY ID, NOT AS A COUNT. A bulk endpoint that returns
    "37 updated" for a request naming 40 documents has told the caller that
    something went wrong and made it impossible to find out what - and the UI's
    only honest options are then to say nothing or to re-fetch everything and
    diff. Every id that did not get the role is named here, so the screen can
    say which ones and the person can act on it.
    """

    document_role: DocumentRole
    requested: int = Field(description="ids in the request, after duplicates "
                                       "were collapsed")
    updated: list[str] = Field(
        description="documents whose role this request CHANGED")
    unchanged: list[str] = Field(
        description="documents that already held this exact role. Not a "
                    "failure and not an update - re-applying the same value is "
                    "a no-op, and counting it as a change would inflate every "
                    "confirmation message"
    )
    failed: list[BulkRoleFailure] = Field(
        description="documents that were NOT written, each with a reason. "
                    "Empty on a fully successful request")


class CoverageByType(BaseModel):
    type: str
    in_register: int | None = Field(
        None, description="NULL when no register is loaded. A zero "
                          "denominator invites a percentage; a null cannot be "
                          "divided by")
    uploaded: int
    unconfirmed: int


class CoverageByDiscipline(BaseModel):
    discipline: str
    in_register: int | None
    uploaded: int
    unconfirmed: int


class CoverageBySubject(BaseModel):
    subject: str
    kind: str
    uploaded: int
    disciplines_spanned: int = Field(
        description="the measurement that made subject the comparison axis - "
                    "5.5 on average across the register - reported per "
                    "subject so a reader sees it on their own corpus")


class ClassificationCoverage(BaseModel):
    register_loaded: bool
    register_revision: str | None
    by_type: list[CoverageByType]
    by_discipline: list[CoverageByDiscipline]
    by_subject: list[CoverageBySubject]
    needs_classification: int
    #: The documents awaiting a type: the one count the Documents page and the Dashboard both say (scoped like the rest).
    awaiting_type: int = 0
    #: owner C.6: documents by kind, THE one count (`document_register_list.kind_counts`): {kind, label, count}, the buttons' order.
    by_kind: list[dict] = []
    #: what `by_kind` covers, in one sentence (rule 4)
    kind_boundary: str | None = None
    corpus_wide: bool = Field(
        description="whether these counts are the WHOLE corpus or only what "
                    "this caller may read. The screen must say which")


class ClassificationScope(BaseModel):
    """An OPTIONAL classification filter. Absent means today's behaviour.

    IT MAY ONLY EVER NARROW. Applied by intersecting with the caller's
    `allowed_document_ids` before retrieval runs, so a filter naming a subject
    whose documents the caller may not read yields nothing rather than a leak -
    and yields it without saying whether any such document exists.
    """

    types: list[str] = Field(default_factory=list)
    disciplines: list[str] = Field(default_factory=list)
    subject_ids: list[str] = Field(default_factory=list)
    #: what the papers ARE, by the ids of the Documents page's type buttons (`document_register.BUTTONS`)
    kinds: list[str] = Field(default_factory=list, max_length=30)


class AppliedScope(BaseModel):
    """The filter that WAS applied, echoed on every response.

    Echoed rather than assumed, so the frontend can print "Searched: ..." on
    an answer and a report can print the same line. A reader who cannot see
    which slice of the corpus was searched cannot judge an absence: "no
    evidence" and "no evidence in the three documents you filtered to" are
    different findings.
    """

    applied: bool
    types: list[str] = Field(default_factory=list)
    disciplines: list[str] = Field(default_factory=list)
    subject_ids: list[str] = Field(default_factory=list)
    kinds: list[str] = Field(default_factory=list)
    documents_in_scope: int = Field(
        description="how many documents the search could actually reach after "
                    "the filter and the caller's own grants were intersected")


class PictureReadingHit(BaseModel):
    """A stored reading of a picture (`document_parts`, `part_search`) that holds the search's words: an AI's words, kept APART from
    the passages (`hits`, the author's text) and labelled with the AI mark (`aim_review_gate.AI_MARK`) in `label` and `status`, never extracted text."""
    document_id: str
    filename: str | None = None
    page_no: int | None = None
    part: str
    how: str
    status: str
    label: str
    text: str


class LabelledPassage(BaseModel):
    """A searchable passage that is not body text (owner C.3), with the label saying what it is."""

    chunk_id: str
    document_id: str
    filename: str | None = None
    section: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    locator: str | None = None
    text: str
    text_source: str | None = None
    label: str | None = None
    bm25: float | None = None


class SearchResult(BaseModel):
    query: str
    mode: Literal["hybrid", "keyword_only"] = Field(
        description="keyword_only until embeddings exist; upgrades automatically"
    )
    reranked: bool
    keyword_candidates: int
    dense_candidates: int
    total: int
    seconds: float
    timings: dict[str, float]
    hits: list[Passage]
    picture_readings: list[PictureReadingHit] = Field(
        [], description="readings of pictures holding the search's words: an AI's words, apart from the passages, labelled")
    labelled_passages: list[LabelledPassage] = Field(
        [], description="owner C.3: searchable passages that are not body text (a contents page, a header, a short fragment), "
                        "kept apart from the hits and never ranked among them, each with its label; the caller's scope only")
    #: THE FILTER THAT WAS APPLIED, echoed so a reader can judge an absence. "no
    #: evidence" and "no evidence in the slice you filtered to" are different findings,
    #: and a screen that cannot tell them apart will show the first when it means the
    #: second. Optional so a response predating the filter still validates.
    applied_scope: AppliedScope | None = None


AnswerType = Literal[
    "extract",
    "generated",
    "insufficient_evidence",
    "model_unavailable",
    # the input was never a document question - a greeting, thanks, chitchat
    "guidance",
    "metadata",
    # chat redesign 2026-09-26: model general knowledge (never cited) and a
    # workflow-records search
    "general",
    "records",
    # chat redesign PR 3: the reader pressed Stop; `answer` is what they were shown
    "cancelled",
    # chat redesign PR 6: a web question, asked first (nothing sent), and
    # the result of the one search the reader approved
    "web_consent",
    "web",
    # plan C3: a comparison, retrieved and cited per named side
    "comparison",
]


class AnswerPassage(BaseModel):
    chunk_id: str
    document_id: str
    filename: str
    page_start: int
    page_end: int
    section: str | None
    locator: str | None = Field(
        None, description="Word documents: '4.2 > para 3', shown instead of a page")
    text: str
    highlight: list[int] | None = Field(
        None, description="character offsets of the answering span within text"
    )
    match_span: list[int] | None = Field(
        None,
        description="offsets of the chunk that actually matched, inside the "
        "expanded passage - retrieval works small, the reader is shown big",
    )
    chunks_joined: int = Field(
        1, description="how many chunks were joined to form this passage"
    )
    kind: ChunkKind = Field(
        "prose",
        description="a table cannot be reflowed as prose - its column pairing "
        "is positional, so wrapping it destroys the only structure it has",
    )
    score: float
    identifier_hits: list[str] = []
    text_source: Literal["extracted", "recognised"] = Field(
        "extracted",
        description="'recognised' means OCR read this off a page image. It must "
        "NEVER be presented under the verbatim-quotation label; render the "
        "OCR label with the page image expanded instead.",
    )
    ocr_min_conf: float | None = None
    ocr_alphabet_violations: int = Field(
        0,
        description="characters in this passage the document's script cannot "
        "contain. PROOF of a substitution, not an opinion about one - two "
        "passages can both sit at 0.95 confidence and one of them contains a "
        "CJK ideograph. Escalates the OCR label; never hides the passage.",
    )
    ocr_alphabet_sample: str | None = None
    ai_reading: bool = Field(
        False,
        description="True when this passage is an AI's reading of a picture (its section says 'AI reading of the picture, to be "
        "checked'): a quote from it was checked against that reading, never against the document's own text.",
    )


DocumentCoverageStatus = Literal[
    "answered",
    "supporting",
    "credible_not_cited",
    "retrieved_not_credible",
    "expected_not_shortlisted",
    "expected_not_retrieved",
    "searched_no_match",
]


class DocumentCoverage(BaseModel):
    document_id: str
    filename: str
    status: DocumentCoverageStatus = Field(
        description="credible_not_cited is the one that matters to a reader: a "
        "passage from this document cleared the credibility floor and the "
        "answer used others instead"
    )
    expected: bool = Field(
        description="carries a distinguishing term from the question. Presence, "
        "NOT relevance - no completeness claim rests on this field"
    )
    distinguishing_terms: list[str] = []
    candidates: int = Field(description="reached the fused pool. 0 is a real 0")
    shortlisted: int
    best_rerank_score: float | None = Field(
        None,
        description="null unless a passage from this document was scored in the "
        "final rerank batch. NEVER 0.0 as a stand-in: 0.0 sits above the -3.0 "
        "floor and would read as credible",
    )
    reason: str | None = None


class Coverage(BaseModel):
    basis: Literal["credible_uncited", "single_document_scope", "none"] = Field(
        description="what the completeness verdict rests on. term_incidence is "
        "absent by measurement, not oversight: it made all twelve documents "
        "'expected' on the gold question this feature exists to measure"
    )
    expected_documents: int | None = Field(
        None, description="documents that produced a credible passage. Null "
        "when no completeness claim is made - never 0"
    )
    found_documents: int | None = None
    searched_documents: int
    complete: bool | None = Field(
        None,
        description="false when a credible passage went unused; otherwise NULL. "
        "Never true. A null MUST render as nothing at all - no tick, no green - "
        "because rendering it as a checkmark turns 'I did not check' into "
        "'I checked and it is fine'",
    )
    documents: list[DocumentCoverage] = []
    note: str | None = None


class LoginRequest(BaseModel):
    email: str
    password: str
    session: Literal["token", "cookie"] = "token"  # cookie: the browser's login


class PasswordResetRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)
    password: str = Field(min_length=12, max_length=1024)


class PasswordResetResult(BaseModel):
    reset: Literal[True] = True


class Me(BaseModel):
    """What a client may know about itself. Roles, never grants (plus one display switch).
    The document ids a user may see are deliberately absent: the scope is derived server-side
    on every request, and handing the client the list gives it something to check its guesses against.
    """

    id: str
    email: str
    display_name: str
    roles: list[str]
    session_expired_notice: bool = False  # a display switch, not a grant
    #: The system owner: the only one who sees the engine and says who is an administrator (`system_owner`).
    is_system_owner: bool = False


class AuthStatus(BaseModel):
    """Whether signing in is required here, and who is signed in.

    `/api/health` deliberately does NOT carry this. Health is unauthenticated
    and was narrowed on purpose; adding `auth_mode` to it would re-widen the
    surface that was just reduced.

    Under `disabled` this returns `required: false, user: null` to an
    anonymous caller. That tells them authentication is off - which is not a
    leak, because under `disabled` the same caller can already read every
    document. Under `demo_required` an anonymous caller gets 401 instead, and
    that 401 is how the frontend knows to show a login screen.
    """

    required: bool = Field(
        description="whether a token is needed. False means AUTH_MODE is "
        "disabled and every request already sees everything"
    )
    user: Me | None = None
    technical_queries: bool = Field(
        default=False,
        description="whether the technical-query feature is switched on here (default off); the menu entry is shown only when true",
    )


class LoginResult(BaseModel):
    token: str | None = Field(
        description="bearer token, for a tool. null when the login went into "
        "the HttpOnly cookie (session 'cookie'): the page never holds it."
    )
    user: Me
    expires_in_seconds: int
    technical_queries: bool = Field(
        default=False,
        description="whether the technical-query feature is switched on here (default off); the menu entry follows it from the first screen",
    )


class TokenRevocationResult(BaseModel):
    user_id: str
    revoked: bool


class ProgressStep(BaseModel):
    stage: str
    at_seconds: float


class Progress(BaseModel):
    """Reported by the work itself, never inferred from a clock.

    There is deliberately NO percentage: the generation length is unknown
    until it ends, so any bar would be a guess. A stage, a count and an
    elapsed time are all true.
    """

    stage: Literal["retrieving", "reranking", "reading", "generating", "done"]
    detail: str | None = Field(
        None, description="e.g. '3 passages' - a count, never a percentage")
    seconds: float
    history: list[ProgressStep] = Field(
        description="every transition that actually happened, with when")


class EvidenceItem(BaseModel):
    """One retrieved passage, as everything downstream cites it.

    `evidence_id` is sha256 over the document, page span, section and the
    quoted text - NOT a chunk id. A chunk id changes when a document is
    re-chunked, and a citation that moves when the chunker is retuned is not a
    citation.
    """

    evidence_id: str
    document_id: str
    filename: str
    page_start: int
    page_end: int
    section: str | None
    exact_span: str = Field(description="verbatim; rendered in serif, never as prose")
    text_source: Literal["extracted", "recognised"]
    ocr_min_conf: float | None
    ocr_alphabet_violations: int
    relevance_score: float | None = Field(
        None, description="null unless scored in the final rerank batch. Never "
        "0.0 as a stand-in - 0.0 sits above the -3.0 floor and reads as credible")
    relevance_score_type: Literal["rerank"] | None = Field(
        None, description="WHICH SCALE the number is on. A rerank score and an "
        "RRF score are not comparable, so a bare number would invite exactly "
        "the comparison this system forbids. Null when nothing scored it")


class DocumentedFinding(BaseModel):
    claim: str
    citation_ids: list[str]
    source_kind: Literal["document", "user_stated"] = Field(
        description="nothing generated here is user_stated: a typed "
        "requirement is the requirement, not evidence")
    text_source: Literal["extracted", "recognised", "mixed"]


class RemovedSentence(BaseModel):
    """A sentence the checks took out of generated prose, and why (B34).
    Shown to the reader greyed; never part of the answer text."""

    sentence: str
    reason: str


class AnalysisSummary(BaseModel):
    question: str
    evidence_ledger: list[EvidenceItem]
    #: #633: documents the question NAMED that could not be read (misspelt,
    #: absent, not granted). The answer did not examine them.
    named_documents_not_read: list[str] = []
    #: Papers among the evidence that Claude was not given (a blocked file, an attachment not filed yet), by name.
    papers_not_given: list[str] = []
    analysis: dict | None = Field(
        None, description="the short answer by the reader of the Chat page (`chat_analyst`, same form as in chat); `summary` is null then")
    summary: str | None = Field(
        None, description="null when synthesis did not run or was refused. "
        "Null renders as nothing - never an empty prose block")
    summary_truncated: bool
    summary_cited_evidence_ids: list[str]
    documented_findings: list[DocumentedFinding]
    rejected_citations: list[int]
    evidence_removed: list[EvidenceRemoved]
    refusal: str | None
    removed: list[RemovedSentence] = Field(
        description="sentences removed from the prose, with why (e.g. 'value "
        "300 not in cited passage'). Excluded from `summary`; shown greyed")
    not_implemented_sections: list[str]
    #: THE FILTER THAT WAS APPLIED. Echoed so a reader can judge an
    #: absence and a report can print the same line: "no gap" and "no
    #: gap among the documents you filtered to" are different findings.
    applied_scope: AppliedScope | None = None


class ClaimClusterOut(BaseModel):
    facet: str = Field(description="human-readable, e.g. 'thickness / um'")
    label: Literal["agreement", "addition", "possible_conflict", "unresolved"] = Field(
        description="possible_conflict, never conflict: documents carry no "
        "revision or approval status, so which supersedes cannot be known")
    rows: list[dict]
    note: str | None


class BaselineSelectionOut(BaseModel):
    kind: Literal["document", "document_section", "stated_requirement"]
    document_id: str | None
    section: str | None
    text: str | None


class GapItemOut(BaseModel):
    facet: str
    #: `beyond_requirement` (#1055): the documents state something no clause
    #: of the baseline asks for; not checked, never counted as met.
    status: Literal["met", "possible_gap", "conflict",
                    "insufficient_evidence", "beyond_requirement", "not_applicable"]
    baseline_citation_id: str | None
    baseline_span: str
    project_citation_ids: list[str]
    note: str | None


class GapAnalysisOut(BaseModel):
    applicability: Literal["applicable", "not_applicable",
                           "insufficient_baseline"] = Field(
        description="not_applicable when the caller named no baseline. The "
        "baseline is never chosen by the system: picking one would be an "
        "engineering judgement it has no basis for")
    baseline: BaselineSelectionOut | None
    items: list[GapItemOut]


class AnalysisGaps(BaseModel):
    question: str
    evidence_ledger: list[EvidenceItem]
    #: #633: documents the question NAMED that could not be read; the
    #: comparison did not examine them.
    named_documents_not_read: list[str] = []
    claim_clusters: list[ClaimClusterOut]
    gaps: GapAnalysisOut
    not_implemented_sections: list[str]
    #: THE FILTER THAT WAS APPLIED. Echoed so a reader can judge an
    #: absence and a report can print the same line: "no gap" and "no
    #: gap among the documents you filtered to" are different findings.
    applied_scope: AppliedScope | None = None
    #: THE RUN STOPPED AT ITS WORK BUDGET (#606). True means the evidence,
    #: claims or clusters are a PARTIAL result, and `truncation_reason` says
    #: which limit was reached. A partial result is never presented as whole.
    truncated: bool = False
    truncation_reason: str | None = None
    #: How complete the acronym expansion was. `documents_not_ready` > 0 means
    #: some documents' acronym maps were still being built in the background
    #: and their expansions were not used in this run.
    acronym_map: dict | None = None
    #: True when an identical run was already in progress and this response
    #: shares its result instead of repeating the work.
    coalesced: bool = False


class ConfidenceCheckOut(BaseModel):
    label: str
    fired: bool | None = Field(
        description="true = this check lowered confidence, false = it was checked "
        "and did not, null = it was not checked in this run")


class RecommendationOut(BaseModel):
    text: str
    citation_ids: list[str]
    basis: str
    confidence: Literal["low", "medium"] | None = Field(
        None, description='"high" is structurally unreachable, by the same '
        "rule that forbids coverage.complete == true")
    checks: list[ConfidenceCheckOut]


class AnalysisRecommendation(BaseModel):
    question: str
    evidence_ledger: list[EvidenceItem]
    #: As on the summary: papers Claude was not given, by name.
    papers_not_given: list[str] = []
    recommendation: RecommendationOut | None = Field(
        None, description="null is not an empty recommendation")
    recommendation_refusal: str | None = Field(
        None, description="reason the advisory recommendation was not produced")
    removed: list[RemovedSentence] = Field(
        default_factory=list,
        description="sentences removed from the advice, with why. Present even "
        "when no recommendation survived")
    public_market_findings: list[MarketFinding]
    not_implemented_sections: list[str]
    #: THE FILTER THAT WAS APPLIED. Echoed so a reader can judge an
    #: absence and a report can print the same line: "no gap" and "no
    #: gap among the documents you filtered to" are different findings.
    applied_scope: AppliedScope | None = None


class AnalysisRequest(BaseModel):
    question: str
    limit: int = 8
    comparison_type: Literal[
        "baseline_vs_submittal", "requirements_vs_submittal",
        "revision_delta", "discipline_coordination"
    ] | None = Field(None, description="named engineering comparison workflow")
    document_id: str | None = Field(
        None, description="engineering submittal document used for automatic baseline selection")
    baseline_document_id: str | None = Field(
        None, description="optional manual authoritative-document override; takes precedence")
    #: OPTIONAL. Absent means today's behaviour, byte for byte. Present, it is
    #: intersected with the caller's own grants BEFORE retrieval, so it can
    #: only ever narrow. An object here rather than repeated query params
    #: because these are POST bodies and an object is the natural shape;
    #: `/api/search` is a GET and uses repeated params instead.
    scope: ClassificationScope | None = None


class MarketFinding(BaseModel):
    """An ILLUSTRATIVE row. There is no provider and this machine is offline."""

    claim: str
    url: str = Field(description="always sample:// - a scheme that resolves nowhere")
    publisher: str
    published_at: str | None
    retrieved_at: str
    verification: Literal["source_not_verified"] = Field(
        description="the only value a sample may carry: nothing here was read"
    )
    is_sample: Literal[True] = Field(
        description="ALWAYS true. Not optional and not defaulted - a row that "
        "could omit it could be mistaken for a real finding"
    )


class EgressState(BaseModel):
    web_search_enabled: bool
    allow_public_egress: bool


class MarketFindings(BaseModel):
    notice: str = Field(description="SAMPLE DATA - NOT LIVE, in full")
    egress: EgressState
    findings: list[MarketFinding]
    is_sample: Literal[True]


class MarketQueryRequest(BaseModel):
    query: str
    country: str | None = None
    freshness_days: int | None = None


class MarketQueryPreview(BaseModel):
    """What WOULD be sent. Nothing is sent."""

    query: str
    country: str | None
    freshness_days: int | None
    would_be_sent_to: None = None
    sent: Literal[False]
    reason: str


# ------------------------------------------- live public-market intelligence
#
# These describe the two routes the market panel is built against. They are
# declared for the reason tests/test_no_internal_leaks.py exists: an untyped
# 200 documents itself as `string`, so every frontend type written against it
# is a guess. Wiring these routes without response models left that test red,
# which is the codebase correctly refusing an undeclared body.
#
# A response_model also FILTERS. `market_providers.search_all` returns an
# `audit` list for the persistence call site, and `to_api` strips it - but a
# declared model means that even if `to_api` were bypassed, the audit rows
# could not reach a browser. Two independent guards on the same leak, which is
# the right number for the one field here that must never be served.


class MarketOutboundPayload(BaseModel):
    """THE OBJECT THAT WOULD LEAVE, for one tier.

    A CLOSED shape, and the closure is the point: everything here is sent, so a
    field added to this model is a field added to what leaves this machine.
    There is deliberately nothing that could carry a passage - no `context`,
    no `evidence`, no `surrounding_text`. See
    tests/test_market_no_document_leak.py, which asserts the field NAMES as
    well as the values.
    """

    phrase: str = Field(description="the scrubbed phrase, and the ONLY free "
                                    "text that leaves this machine")
    tier: str
    provider_label: str
    country: str | None
    freshness_days: int | None


class MarketPreviewPayload(BaseModel):
    """One tier's payload, named so the reader knows which tier it belongs to."""

    tier: str
    provider_label: str
    payload: MarketOutboundPayload


class MarketPreview(BaseModel):
    """What WOULD be sent, per tier. This route performs NO egress.

    `payloads` IS A LIST, one entry per CONFIGURED tier, in attempt order. A
    single payload could not be honest: a search builds one per tier, so
    showing one meant the user approved an object that was never sent while up
    to three others were - the defect this shape was rewritten to close.

    `phrase` null means nothing safe survived and NO SEARCH IS POSSIBLE. Not
    "send the raw text instead": a caller that falls back to the typed string
    has broken the only guarantee that matters.
    """

    phrase: str | None
    payloads: list[MarketPreviewPayload]
    tiers_configured: list[str] = Field(
        description="tiers this build could attempt, in order. Empty is real")
    tiers_unconfigured: list[str] = Field(
        description="tiers that cannot run here. Reported SEPARATELY from "
                    "attempted, because nothing is ever sent to them")
    tier_labels: dict[str, str] = Field(
        description="tier id -> label. Sent so a caller never needs its own "
                    "copy of this mapping, which would drift")


class MarketRow(BaseModel):
    """One public finding, or one labelled sample.

    `published` is nullable and a null must render as NOTHING - not a dash, not
    "N/A", and never today's date, which would date an undated page.
    `retrieved` is when this machine fetched it and is always present.
    """

    text: str
    provider_label: str = Field(
        description="which tier produced this row, in its own words - or "
                    "'sample - illustrative only' for a fixture, which no "
                    "tier produced")
    publisher: str
    published: str | None
    retrieved: str = Field(description="ISO-8601 UTC")
    url: str
    verification: str
    is_sample: bool


class MarketSearchRequest(BaseModel):
    phrase: str
    country: str | None = None
    freshness_days: int | None = None


class MarketSearchResult(BaseModel):
    """The outcome of a search. FOUR states, and they mean different things.

      * `enabled` false with a `phrase`: the feature is off and `rows` are the
        labelled samples.
      * `enabled` true with `phrase` null: nothing safe survived the scrub, so
        no search was attempted. NOT a failure - the same state the preview
        reports, so both screens can use one form of words.
      * `failure` non-null: tiers were attempted and EVERY ONE failed. `rows`
        is empty and samples are never substituted - a fixture served after a
        failed live search is the one behaviour that turns this feature into a
        liability.
      * otherwise `rows` are real, and an empty `rows` is a real answer.

    `tiers_attempted` against `tiers_answered` is what makes a dropped tier
    visible. Unconfigured tiers are in neither: nothing was sent to them.
    """

    enabled: bool
    phrase: str | None
    rows: list[MarketRow]
    tiers_attempted: list[str] = Field(
        description="tiers actually CONTACTED. Never includes an unconfigured "
                    "tier, so 'tried and did not answer' stays true")
    tiers_answered: list[str]
    tiers_unconfigured: list[str]
    tier_labels: dict[str, str]
    failure: str | None = Field(
        None, description="set ONLY when every attempted tier failed")


class ReportDocumentRow(BaseModel):
    document_id: str
    filename: str = Field(description="as it was named when the report was generated")
    sha256_prefix: str
    revision: str | None = Field(
        None, description="always null: no such column exists on documents. "
        "Rendered as 'not recorded', never invented")
    approval_status: str | None = None
    passages_cited: int
    text_source: Literal["extracted", "recognised", "mixed"] | None


class ReportRecord(BaseModel):
    """A report as a client may see it. `stored_path` is never here."""

    id: str
    question: str | None
    resolved_question: str | None
    created_at: str
    page_count: int
    size_bytes: int
    report_sha256: str = Field(
        description="hash of the PDF bytes. Proves the stored file is the one "
        "issued; NOT a reproducibility hash - a re-render on another build "
        "differs in producer string and ID array with identical content")
    owner_username: str | None = Field(
        None, description="null under auth_mode=disabled: there is no user, "
        "and a placeholder name would be a false attribution")
    documents: list[ReportDocumentRow]
    not_implemented_sections: list[str] = Field(
        description="named on page 1 of the PDF as not included")
    file_available: bool = Field(
        True, description="false when the PDF is not on this machine (the record is listed, the file cannot be downloaded)")
    recreation_available: bool = False


class ReportList(BaseModel):
    reports: list[ReportRecord]
    suppressed_count: int = Field(
        description="reports hidden because a cited document left the caller's "
        "scope. THAT something is hidden, never WHAT")
    total_matching: int = 0
    limit: int = 20
    offset: int = 0


# ------------------------------------------------------- engineering reviews

class ReviewTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=40)
    description: str = Field(default="", max_length=4000)
    discipline: str | None = Field(default=None, max_length=100)
    deliverable_type: str | None = Field(default=None, max_length=100)
    governing_sources: list[str] = Field(default_factory=list, max_length=100)
    categories: list[str] = Field(default_factory=list, max_length=30)
    severity_levels: list[str] = Field(default_factory=list, max_length=10)
    approval_terms: list[str] = Field(default_factory=list, max_length=30)
    required_sections: list[str] = Field(default_factory=list, max_length=50)
    active: bool = True


class ReviewTemplate(BaseModel):
    id: str
    name: str
    version: str
    description: str
    discipline: str | None
    deliverable_type: str | None
    governing_sources: list[str]
    categories: list[str]
    severity_levels: list[str]
    approval_terms: list[str]
    required_sections: list[str]
    active: bool
    created_by: str | None
    created_at: str
    updated_at: str


class ReviewTemplateList(ListPage):
    templates: list[ReviewTemplate]


class ReviewBaselineRuleCreate(BaseModel):
    submittal_doc_type: str | None = None
    submittal_discipline: str | None = None
    baseline_doc_type: str
    baseline_discipline: str | None = None
    priority: int = 0
    active: bool = True


class ReviewBaselineRule(BaseModel):
    id: str
    submittal_doc_type: str | None
    submittal_discipline: str | None
    baseline_doc_type: str
    baseline_discipline: str | None
    priority: int
    active: bool
    created_at: str


class ReviewBaselineRuleList(ListPage):
    rules: list[ReviewBaselineRule]


class ReviewBaselineSelection(BaseModel):
    document_id: str
    rule_id: str | None
    automatic: bool


class ExpectedDeliverable(BaseModel):
    id: str
    wbs_code: str
    deliverable_type: str
    title: str
    required: bool
    deliverable_id: str | None
    status: str | None
    state: Literal["registered", "missing"]
    origin: Literal["manual", "inferred"]
    #: Where an inferred expectation came from, so a row is named by its source and not only "Inferred ... requirement".
    #: null when there is none (a manual row) or it was not recorded (a row made before the page was stored).
    source_document_id: str | None = None
    source_name: str | None = None
    source_page: int | None = None
    #: the paper's title, where one is recorded
    source_title: str | None = None
    #: the sentence of the paper that asks for it; null when it is not known
    asks: str | None = None


class ExpectedDeliverableList(ListPage):
    deliverables: list[ExpectedDeliverable]


RiskType = Literal["schedule", "review", "dependency", "compliance"]


class RiskCreate(BaseModel):
    # BOUNDED (audit 2026-09-30): this was an unauthenticated writer that
    # accepted a 100 kB description into SQLite. Same limits as a deliverable.
    risk_type: RiskType
    title: str = Field(min_length=1, max_length=500)
    description: str = Field(max_length=5000)
    severity: str = Field(default="medium", max_length=50)
    status: str = Field(default="open", max_length=50)
    deliverable_id: str | None = Field(default=None, max_length=200)
    document_id: str | None = Field(default=None, max_length=200)
    owner_user_id: str | None = Field(default=None, max_length=200)
    due_date: str | None = Field(default=None, max_length=50)
    source_finding_id: str | None = Field(default=None, max_length=200)


class RiskDetectionResult(BaseModel):
    status: Literal["ok", "already_running"]
    created: int
    by_type: dict[str, int]
    digest: Literal["sent", "disabled", "rate_limited", "none", "failed"]
    reminders_created: int = 0


class StructuredSearchResult(BaseModel):
    id: str
    kind: Literal["deliverable", "finding", "risk", "stakeholder"]
    label: str
    wbs_code: str | None
    document_id: str | None


class StructuredSearchList(ListPage):
    results: list[StructuredSearchResult]


class ReviewTraceability(BaseModel):
    finding: ReviewFinding
    document: dict
    baseline: dict | None
    citations: list[str]
    events: list[ReviewFindingEvent]
    deliverables: list[Deliverable]
    owner: dict | None
    action: str


class ReviewReportRequest(BaseModel):
    document_id: str

ReviewCategory = Literal[
    "missing_information", "inconsistency", "requirement_deviation",
    "document_control", "technical_query", "positive_observation",
]
ReviewSeverity = Literal["critical", "major", "minor", "observation"]
ReviewStatus = Literal["open", "in_progress", "awaiting_response", "resolved", "deferred"]
ApprovalStatus = Literal["pending", "accepted", "rejected", "not_required"]
ReviewDisposition = Literal["accepted", "partially_accepted", "rejected", "not_applicable"]


class ReviewFindingCreate(BaseModel):
    document_id: str
    baseline_document_id: str | None = None
    template_id: str | None = None
    discipline: str | None = Field(default=None, max_length=100)
    confidence: Literal["low", "medium"] | None = None
    category: ReviewCategory
    severity: ReviewSeverity
    requirement: str = Field(min_length=1, max_length=4000)
    finding: str = Field(min_length=1, max_length=8000)
    required_action: str = Field(min_length=1, max_length=8000)
    governing_sources: list[str] = Field(default_factory=list, max_length=100)
    unresolved_evidence: list[str] = Field(default_factory=list, max_length=50)
    response_text: str | None = Field(default=None, max_length=8000)
    #: B10: a finding is CREATED unreviewed. Disposition and approval are an
    #: engineer's later act on the stored finding, recorded against their name
    #: by the update route - never a value the creator can pre-fill.
    disposition: None = None
    citation_ids: list[str] = Field(default_factory=list, max_length=50)
    owner_user_id: str | None = None
    due_date: str | None = None
    status: ReviewStatus = "open"
    approval_status: Literal["pending"] = "pending"
    escalation_level: int = Field(default=0, ge=0, le=5)


class ReviewTraceStep(BaseModel):
    """#791: one step of a review run, as stored when the run finished."""

    step: str
    summary: str
    status: str = "ok"
    warning: str | None = None
    counts: dict = {}
    items: list[str] = []
    timing: dict | None = None


class ReviewTrace(BaseModel):
    """#791 parts 1-3: a review run step by step - the ten steps, the run's AI
    use, and whether this is the stored trace or one built now under the
    caller's access."""

    review_run_id: str
    document: str | None
    steps: list[ReviewTraceStep]
    ai: dict = {}
    source: str
    stored_at: str | None = None


class FeedbackRow(BaseModel):
    """R26 step 10: engineers' decisions on one standard's or one rule's
    findings. `precision` is "kept of decided" in words - never a percentage."""

    name: str
    accepted: int
    edited: int
    rejected: int
    pending: int
    kept: int
    decided: int
    precision: str
    note: str | None = None


class EngineerFeedback(BaseModel):
    """R26 step 10 (#763, R4 #768): what engineers' accept / edit / reject
    decisions say about the review's comments, within the caller's grants."""

    boundary: str
    totals: FeedbackRow
    by_standard: list[FeedbackRow]
    by_rule: list[FeedbackRow]
    candidates: list[FeedbackRow]


class ReviewFindingUpdate(BaseModel):
    #: Owner order section 3: the engineer's own wording of the comment.
    #: Saving it also confirms the comment under the caller's name.
    engineer_comment: str | None = Field(default=None, min_length=1, max_length=4000)
    owner_user_id: str | None = None
    due_date: str | None = None
    severity: ReviewSeverity | None = None
    required_action: str | None = Field(default=None, min_length=1, max_length=8000)
    status: ReviewStatus | None = None
    approval_status: ApprovalStatus | None = None
    escalation_level: int | None = Field(default=None, ge=0, le=5)
    response_text: str | None = Field(default=None, max_length=8000)
    disposition: ReviewDisposition | None = None
    # B10: no `approved_by` / `approved_at` here. Who approved is the
    # authenticated caller, set by the route - the same rule as `confirmed_by`.
    #: CONFIRM THE PAIRING. A flag, not a name: `confirmed_by` is the CALLER, never this body.
    #: No un-confirm here - a wrong pairing is REJECTED, a different act and record.
    confirmed: bool | None = None
    reason: str | None = Field(default=None, max_length=2000)  # #962
    reason_code: str | None = None


class ReviewScopeDecision(BaseModel):
    """R21: one requirement's scope decision from the run's ledger - whether
    it applies to this submittal and why, in plain words, and who decided."""
    state: str
    reason_code: str
    reason: str
    decided_by: str


class ReviewFinding(BaseModel):
    stated_only: bool = False  # #1638, `presence_check`
    id: str
    document_id: str
    baseline_document_id: str | None
    template_id: str | None
    discipline: str | None
    confidence: Literal["low", "medium"] | None
    category: ReviewCategory
    severity: ReviewSeverity
    requirement: str
    finding: str
    required_action: str
    governing_sources: list[str]
    unresolved_evidence: list[str]
    response_text: str | None
    disposition: ReviewDisposition | None
    citation_ids: list[str]
    owner_user_id: str | None
    due_date: str | None
    status: ReviewStatus
    approval_status: ApprovalStatus
    approved_by: str | None
    approved_at: str | None
    escalation_level: int
    created_by: str | None
    created_at: str
    updated_at: str
    # ------------------------------------- AI submittal review, phases 5A/5B
    # THE COMPLIANCE SHAPE, ADDED AND NOTHING REMOVED. This model was the
    # phase-1 approval-workflow view of a finding, and the columns phase 5B
    # writes were invisible through it: a run produced 1,580 findings, the API
    # returned them, and a caller could not tell which run they belonged to,
    # what the engine decided, or which submitted value was matched.
    #
    # Every one is OPTIONAL and defaults to None, because a finding raised by
    # hand through `POST /api/reviews/findings` has none of them and is still
    # a finding.
    review_run_id: str | None = None
    compliance_status: ComplianceStatus | None = None
    #: WHICH REQUIREMENT AND WHICH SUBMITTED VALUE. A finding says a
    #: contractor's number does or does not meet a clause; if the pairing was
    #: wrong the finding is wrong, so the reader gets the pairing.
    requirement_id: str | None = None
    fact_id: str | None = None
    #: The field name found inside the requirement's subject, and the rule that
    #: found it. `containment` is the only method today; it is recorded so a
    #: second one cannot be added without the finding saying which ran.
    matched_phrase: str | None = None
    match_method: str | None = None
    #: Why the engine decided what it did, kept SEPARATE from `finding` so a
    #: reader can see the reasoning without it being presented as the
    #: contractor-facing text.
    ai_rationale: str | None = None
    #: WHICH EQUIPMENT THE FINDING IS ABOUT, verbatim from the datasheet's
    #: own tag row. None where the sheet does not say - a datasheet covering
    #: four valves has pages that name none, and a null is the true answer.
    equipment_tag: str | None = None
    #: THE CITATIONS, WHICH ARE THE FINDING'S EVIDENCE. §12 refuses a finding
    #: unless both resolve, so a response that withheld them left the screen
    #: showing a verdict with no way to check it - the Review page rendered an
    #: empty Standard / clause column until these were added.
    standard_document_id: str | None = None
    standard_clause: str | None = None
    standard_page: int | None = None
    requirement_source_text: str | None = None
    #: True when the standard this finding was decided against is one the
    #: caller may not read: the fields above and `requirement` are withheld.
    standard_withheld: bool = False
    #: R21: the requirement's scope decision (None when the run recorded none,
    #: or when the standard is withheld from this caller).
    scope_decision: ReviewScopeDecision | None = None
    #: rule_trust (#947, switch `rule_auto_use_enabled`): who stands behind the
    #: rule this finding was decided with - ENGINEER_CONFIRMED, OWNER_APPROVED
    #: (#1584), AUTO_PROVEN or UNPROVEN - its tier (SAFETY / STANDARD), whether a COMPLIANT safety-tier
    #: result is shown for an engineer's tick, and what the rule said before an
    #: UNPROVEN verdict was held for the engineer. None on every finding
    #: decided with the switch off: nothing was labelled.
    trust_label: str | None = None
    tier: str | None = None
    show_for_engineer_tick: bool | None = None
    rule_said: str | None = None
    contractor_page: int | None = None
    contractor_section: str | None = None
    contractor_evidence_text: str | None = None
    #: WHO STOOD BEHIND THE PAIRING. A model-paired finding is a guess until an engineer
    #: says otherwise, and a confirmed finding is never deleted by a re-run. Both are
    #: visible here so a reader can tell a confirmed pairing from an unexamined one.
    confirmed_by: str | None = None
    confirmed_at: str | None = None
    #: Where the finding came from when not the comparison: "chat" (an
    #: engineer's comment filed from Chat) or "ai_engineering_check" (a kind C
    #: draft - never a verdict, never counted in the review code). NULL for
    #: every comparison finding.
    origin: str | None = None
    #: Owner order section 3: the engineer's own wording, when edited. The CRS
    #: prints it in place of the review's text. Null renders as nothing.
    engineer_comment: str | None = None


class PairRejectionCreate(BaseModel):
    """An engineer says a finding's requirement is not about that field."""

    model_config = ConfigDict(extra="forbid")
    finding_id: str
    reason: str = Field(default="", max_length=500)


class PairRejection(BaseModel):
    """What was recorded. The KEYS, not the row ids, decide whether it applies."""

    requirement_key: str
    fact_key: str
    requirement_id: str | None = None
    fact_id: str | None = None
    rejected_by: str | None = None
    rejected_at: str
    reason: str | None = None


class CrsHeaderField(BaseModel):
    """One labelled line of the CRS header block, rows 3-7 of the sheet.

    THE LABEL TRAVELS WITH THE VALUE. The template's wording is the client's,
    down to the double space in "CONTRACTOR  Transmittal No.:", and a screen
    that re-typed it would be showing its own words over their document."""

    label: str
    value: str


class CrsUnreadPage(BaseModel):
    page: int
    reason: str | None = None


class CrsOpenFinding(BaseModel):
    finding_id: str
    row_kind: str | None = None
    item: int
    standard: str | None = None  #: the row's standard, as the sheet prints it


class CrsIssueGate(BaseModel):
    """PF5 (#885): what still stands between a run and its contractor copy.
    `issuable` only when nothing does. Ids, counts, reasons; names: screen only."""
    review_run_id: str
    issuable: bool
    final_code_recorded: bool
    blockers: list[str]
    unread_pages: list[CrsUnreadPage]  #: order 127: the pages left to tick
    open_findings: list[CrsOpenFinding]
    checked_pages: list[int] = []  #: order 127: ticked; + unread_pages = the run's list
    pages_total: int | None = None  #: order 127: null = not known, never 0


class CrsIssueDecisionRequest(BaseModel):
    """The engineer's decision on one open item, with their reason (who and when
    are the caller's). A listed `reason_code` may leave `reason` empty."""
    reason: str = Field(default="", max_length=2000)
    #: findings only: accept (the comment goes to the contractor) or reject
    decision: Literal["accept", "reject"] | None = None
    #: 6a/fix 10: a crs_issue REMOVAL_REASONS key (reject) or KEEP_REASONS key
    reason_code: str | None = None
    click_id: str | None = Field(default=None, max_length=64)


class CrsIssueDecision(BaseModel):
    id: str
    review_run_id: str
    kind: str
    subject: str
    decision: str
    reason: str
    decided_by: str
    decided_at: str
    #: order 95 piece 6a: the removal reason code; null when none was given
    reason_code: str | None = None
    click_id: str | None = None


class CrsIssueDecisionList(ListPage):
    """Order 95 piece 6a: every decision on a run, newest first."""

    decisions: list[CrsIssueDecision]


class PageFact(BaseModel):
    """One value the program read on a page, as the engineer sees it before
    confirming: the field, the value with its unit, and the quote it came from.
    `conflict` is a value two readers read differently (confirmed one at a
    time, never in bulk); `needs_check` is a value the review does not yet
    trust (a confirmed one is trusted whatever read it)."""

    fact_id: str
    field: str
    value: str | None = None
    unit: str | None = None
    quote: str | None = None
    confirmed: bool
    conflict: bool
    needs_check: bool


class PageFactList(BaseModel):
    """The values read on one page of a review's datasheet; the boundary says
    whose values these are (rule 4: every count states its boundary)."""

    review_run_id: str
    page: int
    facts: list[PageFact]
    boundary: str


class FactBatchConfirmRequest(BaseModel):
    """Order 161 A: the values of one page an engineer ticked, by id."""

    model_config = ConfigDict(extra="forbid")
    fact_ids: list[str] = Field(min_length=1, max_length=200)


class FactBatchConfirmation(BaseModel):
    """What a batch confirmation did, every count saying its boundary: the
    values of this batch, and the findings of this review run before and after
    it was judged again (`held_before`/`held_after`: findings held as "the value
    is not trusted yet")."""

    review_run_id: str
    confirmed: int
    already_confirmed: int
    held_before: int
    held_after: int
    status_before: dict[str, int]
    status_after: dict[str, int]
    boundary: str


class FactConfirmation(BaseModel):
    """#473: one datasheet value an engineer has confirmed. `confirmed_by`
    is never null here - an unsigned confirmation is refused (401)."""
    fact_id: str
    submittal_document_id: str
    field_name: str
    confirmed_by: str
    confirmed_at: str


class CrsIssuedCopy(BaseModel):
    """One contractor copy exactly as issued (#885): its sha256, size, run,
    who issued it and when."""
    id: str
    review_run_id: str
    filename: str
    sha256: str
    size_bytes: int
    issued_by: str
    issued_at: str
    #: U2: the run's AI review at that moment: how many lines were open, and whether the signer said they had read them. Null for a run with no AI review (and for a copy issued before this was kept).
    ai_open_points: int | None = None
    ai_review_acknowledged: bool | None = None


class CrsIssuedCopyList(ListPage):
    copies: list[CrsIssuedCopy]


class CoverageRow(BaseModel):
    requirement_id: str
    state: str
    reason_code: str
    reason: str
    note: str | None = None
    standard_document_id: str | None = None
    clause: str | None = None


class ClauseCoverage(BaseModel):
    """PF4 (#884): every applicable rule of a run in exactly one state -
    checked, sent to the engineer, not checked - with checklist-covered rules
    apart and the denominator stated. `recorded` False: no ledger, never 0."""
    review_run_id: str
    recorded: bool
    note: str | None = None
    applicable: int | None = None
    counts: dict[str, int] | None = None
    checked_share: float | None = None
    adds_up: bool | None = None
    line: str
    rows: list[CoverageRow]


class CrsPreviewRow(BaseModel):
    """One comment row of the CRS, exactly as the workbook writes it.

    `contractor_response` is empty until the contractor answers.
    `final_resolution` is the COMPANY's column (only the reviewer closes a
    comment): "Open" or "Closed" on a row with a permanent number, empty on an
    unnumbered draft. Both are carried rather than omitted because the sheet
    has seven columns whether or not anyone has answered yet.
    """

    #: The permanent comment number "CRS-<submittal no>-001" once an engineer
    #: has made the comment theirs (`crs_numbers`), else the row's position.
    item_no: int | str
    #: The permanent number alone, "" on an unnumbered row.
    crs_ref: str = ""
    #: The digest reference, e.g. "RF-4A2C1B", stable across re-exports of one
    #: review. Printed as the comment's first line ONLY on an unnumbered row;
    #: a numbered row's Item No is the one ID a contractor quotes back.
    row_ref: str = ""
    document_name: str
    page_section: str
    comment: str
    comment_by: str
    contractor_response: str = ""
    final_resolution: str = ""
    #: ISSUE #165, CRITERION 4. "non_compliant", "needs_engineer_review",
    #: "missing_information", "requires_other_document" or "missing_reference"
    #: - never printed in the workbook either, read by both renderers so a
    #: caller (this JSON preview, or the .xlsx's own fill colour) can tell the
    #: four kinds of row apart without parsing the comment text.
    row_kind: str = ""
    #: CRS quick wins (2026-09-27): the standard and clause the comment rests
    #: on ("SAES-D-901 cl. 4.3 (p.1)", "API 520-I 3.20 (p.12)"), printed in
    #: its own "Standard Reference" column after the client's seven. Empty
    #: for an engineer's own chat comment.
    standard_reference: str = ""
    #: #725 F7: the worst severity of the findings the row groups (critical, major, minor, observation); empty when none is
    #: recorded. Order 139 part 2: the "Priority" column replaced it in the printed sheet; it stays on the row, not printed.
    severity: str = ""
    #: Order 139 part 2: the row's rank (1 out of limit, 2 missing value, 3
    #: engineer to check, 4 engineer's comment, 5 carried forward), which the
    #: sheet is sorted by. Null on a row from a caller with no rank.
    priority: int | None = None
    #: The Priority word THIS copy prints; "" when no rank is sent.
    priority_label: str = ""
    status: str = ""  # order 13: the file's Status cell (internal copy; "" on a contractor-facing copy)
    rank_word: str = ""  # the old rank word, on the file's Evidence sheet
    #: Order 139 part 2 (spec e): the caller sent this row with NO comment text;
    #: the internal copy prints `crs_export.EMPTY_COMMENT_TEXT` in COMPANY
    #: Comments instead of an empty cell. Never true on the issue copy, which
    #: leaves such a row out (`CrsPreview.rows_withheld_no_text`).
    comment_missing: bool = False
    #: Owner decision 2026-09-27 (order 2f): an UNCONFIRMED AI engineering
    #: check item's text, printed in the last column "AI Review Comments" of
    #: the internal review copy, with `comment` left empty. Empty on every
    #: other row, and the column is absent from the "Issue to contractor" copy.
    ai_review_comment: str = ""
    #: R30: the chain behind the row (value and page read, clause, result,
    #: why), printed in the internal copy's last column "Reasoning (internal)".
    #: Always empty in the "Issue to contractor" copy.
    reasoning: str = ""
    #: rule_trust (#947): who stands behind the rule the comment rests on, in
    #: words ("automatic (proven rule)", ...); "" on an unlabelled row and in
    #: the issue copy.
    rule_trust: str = ""


class CrsStandardRow(BaseModel):
    standard: str
    status: str
    method: str = ""
    reason: str = ""
    evidence: str = ""


class ReviewReadiness(BaseModel):
    """Owner order section 3: what a review of this submittal can use, BEFORE
    it is run - so the engineer uploads a missing standard or re-reads a page
    first, instead of re-running and expecting a different result."""

    submittal_document_id: str
    pages_total: int | None = None
    #: #1017: null when the page ledger is not one a reader may count on
    #: (`ledger_state` says why) - never 0 for "nobody looked".
    pages_read: int | None = None
    pages_read_no_field: list[int] = []  # order 165
    unread_pages: list[int] = []
    #: #1017: current / missing / stale / not_as_submittal. A GET never rebuilds
    #: the ledger; the writers do (ingest, reading the sheet into fields, a
    #: review). `ledger_note` says, in words, what builds it when it is not
    #: current.
    ledger_state: str = "current"
    ledger_note: str | None = None
    #: HONESTY GROUP (2026-09-27): keyed by page number (as a string, since
    #: that is what a JSON object key is), the reason `page_ledger.refresh`
    #: recorded for why the page did not read into fields - "no text on this
    #: page", "read but only by the page reader", a vision-routing decision,
    #: etc. (`coverage()`'s `not_read_reasons`).
    unread_page_reasons: dict[str, str] = {}
    standards_cited: int = 0
    standards_held: list[str] = []
    standards_missing: list[str] = []
    last_run_id: str | None = None
    #: True only when a previous run exists and nothing it depended on changed
    #: since: no datasheet value was read or re-read after it, and no standard
    #: was added to the library after it.
    nothing_changed: bool = False
    changes: list[str] = []


class VisionReaderStatus(BaseModel):
    """Whether the vision reader (Claude, page images) can be used right now,
    and if not, what to change - shown beside "Read unread pages".

    No document, no key, no exception message: a closed state, fixed plain
    words, and at most an HTTP status or an error class name in `detail`."""

    model_config = ConfigDict(extra="forbid")

    state: Literal["READY", "GEOMETRY_OFF", "PROVIDER_OFF", "EGRESS_OFF",
                   "KEY_MISSING", "BUDGET_REACHED", "KEY_INVALID",
                   "RATE_LIMITED", "NETWORK_BLOCKED", "HOST_REFUSED",
                   "UNEXPECTED"]
    ready: bool
    reason: str
    fix: str
    detail: str | None = None
    checked_at: str


class CrsReviewNote(BaseModel):
    """Owner order 2f: one of the engineer's internal notes (the "Review notes" sheet) - never a contractor comment."""

    note: str
    standard: str = ""
    count: int | None = None
    detail: str = ""


class CrsPreview(BaseModel):
    """The Comment Resolution Sheet as a browser can render it.

    THE SAME CONTENT AS THE .xlsx, FROM THE SAME BUILDER. Both this and the
    download come from `crs_export.build_crs_view` over the rows
    `crs_mapping.build_crs_rows` returns; the export then draws that view into
    the client's template. A preview that could disagree with the file the
    client receives would be worse than no preview at all: there is no second path.
    """

    title: str
    subtitle: str
    header: list[CrsHeaderField]
    columns: list[str]
    rows: list[CrsPreviewRow]
    #: "internal" (default: includes "AI Review Comments") or "issue" (to the
    #: contractor: that column and every unconfirmed row removed).
    crs_copy: str = "internal"
    #: 2f: the engineer's internal notes; empty in the contractor's copy.
    review_notes: list[CrsReviewNote] = []
    #: Empty when the run has no recommendation: rendered as nothing, not a placeholder code.
    recommended_code: str = ""
    recommended_code_reason: str = ""
    recommended_code_status: str = ""
    recommended_code_label: str
    #: #633: "REVIEW INCOMPLETE: N part(s) could not be checked" when the run failed, stopped
    #: or left parts unchecked; "" when nothing is known to be unchecked. Both copies;
    #: `unchecked_parts` lists each part (internal copy only). Item 7: `run_status_note` is row 1
    #: of a sheet whose run did not complete: "REVIEW INCOMPLETE: run <status> - <reason>.
    #: Unread pages: N (...). Missing standards: M (...)."; "" when it did.
    incomplete_notice: str = ""
    rulebook_v2_note: str = ""
    unchecked_parts: list[str] = []
    run_status_note: str = ""
    #: B5: the standards the review applied and why, the ones considered and not applied,
    #: and cited ones not held (MISSING_LOCALLY): the "Applicable standards" sheet.
    applicable_standards: list[CrsStandardRow] = []
    #: Order 139 part 2 (spec e): rows left off THIS copy because they had no
    #: comment text - the issue copy only (0 when none; always 0 on the
    #: internal copy, which prints them with a sentence saying so).
    rows_withheld_no_text: int = 0
    internal_preview: dict = {}  #: #1503 (strict switch, internal copy): the Internal sheet.


class ReviewRunStandard(BaseModel):
    """One standard on a run's list, with the reason it is there.

    THE REASON IS VERBATIM. `applicability.select` writes a sentence saying
    what put the standard on the list - a citation in the submittal, or dense
    retrieval that "is NOT a citation and not evidence of applicability on its
    own" - and the screen shows that sentence rather than a word of its own.
    """

    standard_document_id: str
    filename: str | None = None
    selection_method: str | None = None
    selection_reason: str | None = None
    confidence: float | None = None
    included: bool = True
    exclusion_reason: str | None = None
    #: B5: the evidence behind the selection - where the submittal cites the
    #: standard, or the scope clause that decided it. None when there is none.
    evidence_page: int | None = None
    evidence_quote: str | None = None
    #: applicability_v2's decision on a stored scope record, or None.
    scope_decision: str | None = None


class ReviewRunMissingReference(BaseModel):
    identifier: str
    status: str


class StandardOverrideRequest(BaseModel):
    """P2: an engineer adds or removes one standard on a review run.

    The REASON is required and kept: an override with no reason is
    indistinguishable from a mistake six months later."""

    model_config = ConfigDict(extra="forbid")
    standard_document_id: str
    include: bool
    reason: str = Field(min_length=3, max_length=2000)


class HeldForConfirmation(BaseModel):
    """#620: the run's own words for the held Company standards it skipped."""

    count: int
    standard_document_ids: list[str] = Field(default_factory=list)
    confirm_from: str | None = None
    sentence: str


class ReviewRunStandardList(ListPage):
    standards: list[ReviewRunStandard]
    #: B5: standards the submittal CITES that the library does not hold, each
    #: `MISSING_LOCALLY`, as stored on the run. Empty when none, or when the
    #: run predates this field. Never paged: all of them on every page.
    missing_references: list[ReviewRunMissingReference] = Field(default_factory=list)
    #: #620: Company standards left out, waiting for an administrator; null when none.
    held_for_confirmation: HeldForConfirmation | None = None
    held_for_engineer: HeldForConfirmation | None = None


class HeldCompanyStandard(BaseModel):
    """#620: one Company standard waiting for an administrator's confirmation."""

    id: str
    filename: str | None = None
    #: when its uploader's grant was written (the first upload)
    uploaded_at: str | None = None


class HeldCompanyStandardList(ListPage):
    standards: list[HeldCompanyStandard]
    #: the boundary (owner's option a): uploads before this count as confirmed
    confirm_from: str | None = None


class CompanyStandardConfirmed(BaseModel):
    document_id: str
    #: true when this call confirmed it; false when it already was
    confirmed: bool


class ReviewJobState(BaseModel):
    progress_detail: ReviewProgressDetail | None = None
    #: A running local review: its model and the minutes the last measured run of that model and kind took on this Mac (or "not yet measured").
    local_note: str | None = None
    id: str
    state: str
    progress_done: int | None = None
    progress_total: int | None = None
    progress_label: str | None = None
    cancel_requested: bool = False


class EvidenceSide(BaseModel):
    """#785: one side of a finding in the side-by-side view."""
    document_id: str | None = None
    filename: str | None = None
    page: int | None = None
    #: quote / value_position / source_line / value_once / label /
    #: clause_text / clause_heading, or null when no box can be placed.
    box: str | None = None
    #: why the side cannot be shown, when it cannot; null otherwise.
    reason: str | None = None


class FindingEvidence(BaseModel):
    """#785: `GET /api/reviews/findings/{id}/evidence`."""
    finding_id: str
    submittal: EvidenceSide
    standard: EvidenceSide


class AiStepNumbers(BaseModel):
    """#845: one AI step of a run, as the run stored it. Every count in
    `lines` is printed with what it is out of (CLAUDE.md rule 4)."""
    step: str
    #: off / ran / incomplete / not run
    state: str
    #: "local model" / "cloud model", or null when the record names neither.
    where: str | None = None
    model: str | None = None
    #: #842: why the local model stood in for the cloud model, or null.
    local_instead: str | None = None
    lines: list[str] = []
    #: #791: the numbers the lines print, for the pipeline panel's lights. A
    #: count the record does not hold is absent, never 0.
    counts: dict[str, int] = {}


class AiNumbers(BaseModel):
    """#845: the four AI steps of a run. A step with no record is null."""
    reader: AiStepNumbers | None = None
    matcher: AiStepNumbers | None = None
    engineering_check: AiStepNumbers | None = None
    wording: AiStepNumbers | None = None
    #: #645: proposed checks for the clause sentences the run could not decide.
    clause_checks: AiStepNumbers | None = None


class ReviewRunSummary(BaseModel):
    """A review run as the runs list shows it.

    EVERY COUNT CARRIES ITS DENOMINATOR (CLAUDE.md rule 4). `by_status` is a
    map of status to count and `findings_total` is what they are out of, so no
    screen has to invent the total by summing and no reader sees a bare number.
    """

    review_run_id: str
    submittal_document_id: str
    submittal_filename: str | None = None
    #: Order 14: "general" for a run of the general review (the one Review button's method); null for an earlier review.
    method: str | None = None
    #: A general review's own numbers {points, comments, confirmations, stopped}; null for an earlier review and for a general run
    #: that has not ended. Never the earlier method's findings tiers.
    general_counts: dict | None = None
    #: A general review's sign-off: "signed", "changed" (a decision came after the sign-off) or "not_signed"; null for an earlier review and
    #: for a general run that has not ended.
    general_signoff: str | None = None
    #: A general review's engine: "claude" or "local" (a rough draft, `aim_review_gate.LOCAL_ROUGH_DRAFT`); null for an earlier
    #: review.
    engine: str | None = None
    #: The row's engine words: "Claude", or the local model's rough-draft label (`aim_review_gate.LOCAL_TEAM_NOTE` words). Null for an
    #: earlier review.
    engine_words: str | None = None
    #: True for the run the paper's row shows and opens (`aim_review_face`: the newest finished Claude review, else the newest finished).
    face: bool | None = None
    #: On the face row: when the paper's newest still-signed OLDER review started (ISO), for the card's "last signed" line; else null.
    last_signed_at: str | None = None
    #: The face row's note when a newer review of the paper exists, not signed ("A newer review exists, not signed (Claude)").
    newer_note: str | None = None
    #: Every distinct equipment tag the run's findings name, in order; empty
    #: (shown as nothing, never a guess) when the datasheet states none.
    equipment_tags: list[str] = []
    status: str
    created_at: str | None = None
    completed_at: str | None = None
    #: null on a gated row (`readable_refs.gated_row`): renders as nothing, never 0
    standards_in_scope: int | None = 0
    findings_total: int = 0
    by_status: dict[str, int] = {}
    recommended_code: str | None = None
    #: Order 14: one run cannot read the paper's list, so an approving code is not shown in `recommended_code`; this sentence
    #: ("No review code proposed: see the review page.") stands in its place. Null otherwise.
    recommended_code_note: str | None = None
    #: The recommendation's own words. Never re-worded by a screen.
    recommended_reason: str | None = None
    #: 2g: the technical sentence behind `recommended_reason` (the nominal
    #: field estimate, identifiers), shown under "Details". Null when none.
    recommended_details: str | None = None
    #: The four review-code labels the client configured
    #: (`reference/review_codes.json`), in policy order: approved, approved
    #: with comments, revise and resubmit, manual review. Empty on a caller
    #: that predates it; the screen then falls back to the default labels.
    review_codes: list[str] = []
    #: 2e: {previous_run_id, added: [names], removed: [names]} against the
    #: previous completed run of the same submittal; null when there is none.
    standards_change: dict | None = None
    #: Why a failed run failed, verbatim. None on a run that did not fail.
    failure_reason: str | None = None
    #: Why a QUEUED run is not running yet ("waiting: its paper is still being read"); null when it is not parked behind anything.
    waiting_reason: str | None = None
    #: THE ENGINEER'S DECISION, BESIDE THE MACHINE'S AND NEVER INSTEAD OF IT.
    #: Section 15: the AI recommends and the engineer decides; both are stored
    #: so a reader can see what was recommended and what was signed.
    engineer_final_code: str | None = None
    override_reason: str | None = None
    #: The user id, because that is what the foreign key holds.
    decided_by: str | None = None
    #: And that id's name, from the run's own join (null when the user row is
    #: gone): a screen shows it, keeping the id for the tooltip.
    decided_by_name: str | None = None
    decided_at: str | None = None
    completeness: dict | None = None
    # B3: the page ledger's summary AS OF THE RUN (pages read into fields, not, why);
    # null before the ledger existed, rendered as nothing, never "every page read".
    page_coverage: dict | None = None
    unread_pages: list[int] | None = None  # order 127: page_ledger.run_unread_pages
    #: #598: standards-table values this run did NOT compare because the
    #: submittal has no field that answers them, one grouped line per
    #: standard with the tables behind it. Empty for a run that predates it.
    table_values_not_compared: list[dict] = []
    #: #453: requirements about a different kind of equipment than this
    #: submittal, one grouped line per subject ("N requirements not applied:
    #: they are about X, this submittal is Y") with the standards and clauses
    #: behind it. Empty for a run that predates it.
    requirements_not_applied: list[dict] = []
    #: #678: every requirement in the run's scope in ONE of three groups (checked / applies but not checked / does not apply), each repeat
    #: counted once, with the reasons behind the last two. A run that predates it: only the counts, every reason "no reason recorded".
    requirement_split: dict | None = None
    clause_coverage: dict | None = None  # PF4 (#884): as the run stored it at its end; null before the record
    coverage_pair: dict | None = None  # plan change 6 B; null: switch off
    #: #453: how the requirements that stayed were decided (general, matching,
    #: kept because the equipment is unknown). Null for a run that predates it.
    applicability: dict | None = None
    #: rule 5 (`readable_refs`, the run gate): how many documents this run used that the caller may not open. Set only on a
    #: GATED row, which then carries nothing but its id, paper, status, dates and counts; null on every other row.
    rule_books_not_readable: int | None = None
    #: The gated row's one sentence ("This review used N rule book(s) you cannot open, ..."); null on every other row.
    not_shown: str | None = None
    #: P3: the job running this review: its state, named progress (step N of
    #: 3) and whether cancellation was requested. Null for a run made before
    #: reviews were queued.
    job: ReviewJobState | None = None
    #: 2026-09-27: the AI engineering check's own outcome for this run - null
    #: when it never ran (off, or the Claude lane is off). NEVER silent when
    #: it did: `complete` is false and `plain` states the boundary (how many
    #: of how many, cut off by what) whenever a reply was truncated, only
    #: partially recovered after the one capped retry, or refused outright.
    ai_check_status: dict | None = None
    #: #633: the web standards check's own outcome (same shape): when it was
    #: asked for and could not run, `complete` is false and `plain` says why.
    web_check_status: dict | None = None
    #: #633: findings written before a failed run stopped. They are partial and
    #: the run recommends no code.
    partial_findings: int = 0
    #: Order 95 piece 3: when the newest contractor copy of this run's CRS was
    #: issued (the inbox's "Signed"). Null when none was.
    crs_issued_at: str | None = None
    #: #845: the run's AI numbers (reader, matcher, AI check, wording), each
    #: with its denominator and where it ran. Null when the run holds no
    #: record of any AI step; a step with no record is null inside it.
    ai_numbers: AiNumbers | None = None


class ReviewAiNumbers(AiNumbers):
    """#845: `GET /api/reviews/runs/{id}/ai-numbers`."""
    review_run_id: str


class PageLedgerRow(BaseModel):
    """One page of one document, accounted for (master order B3)."""
    page_no: int
    native_status: str
    native_chars: int | None = None
    ocr_status: str
    #: why the page was / was not routed to recognition, or why it failed
    ocr_reason: str | None = None
    ocr_engine: str | None = None
    ocr_mean_conf: float | None = None
    #: Individual word boxes on this page scored below
    #: `settings.ocr_low_conf_threshold`. mean/min are one number for the
    #: whole page; this is the count neither can give - a page with one bad
    #: word among 200 and a page with fifty bad words can share the same min.
    ocr_low_conf_boxes: int | None = None
    index_status: str
    index_reason: str | None = None
    layout_status: str
    vision_status: str
    vision_reason: str | None = None
    facts_status: str
    facts_count: int | None = None
    facts_reason: str | None = None
    facts_recorded_by: str | None = None
    updated_at: str


class PageLedger(BaseModel):
    """Every page of a document with its per-stage outcome, and the summary."""
    document_id: str
    pages: list[PageLedgerRow]
    coverage: dict


class CrsCommentStatusUpdate(BaseModel):
    """Open or close one numbered CRS comment. Only the reviewer closes a
    comment (industry practice); the name recorded is always the signed-in
    caller's and is never read from the body. `note` is the reviewer's
    closing remark ("verified on Rev 1, p.4"), printed after the status."""

    model_config = ConfigDict(extra="forbid")
    status: Literal["Open", "Closed"]
    note: str | None = Field(default=None, max_length=2000)


class CrsTransmittals(BaseModel):
    """#725 F7: the two transmittal numbers the CRS header names, as an
    engineer entered them. "" = none entered; the sheet then prints nothing."""

    model_config = ConfigDict(extra="forbid")
    company_transmittal: str = Field(default="", max_length=80)
    contractor_transmittal: str = Field(default="", max_length=80)


class CrsCommentResponseUpdate(BaseModel):
    """The contractor's reply to one comment, recorded by an engineer when it
    arrived some other way than the returned sheet (an email, a letter).
    `code` is null when the contractor's reply stated none - it is never
    guessed. The engineer who recorded it is taken from the session."""

    model_config = ConfigDict(extra="forbid")
    code: Literal["Accepted", "Accepted with comment", "Rejected",
                  "Clarification needed"] | None = None
    text: str = Field(default="", max_length=4000)


class CrsComment(BaseModel):
    """One numbered CRS comment: its number, the reviewer's status, and the
    contractor's reply as recorded - who and when for both."""

    ref: str
    seq: int
    status: str
    status_by: str | None = None
    status_at: str | None = None
    status_note: str | None = None
    response_code: str | None = None
    response_text: str | None = None
    response_by: str | None = None
    response_at: str | None = None
    response_source: str | None = None


#: Kept as the name the status route answered with before replies existed.
CrsCommentStatus = CrsComment


class CrsCommentEvent(BaseModel):
    at: str
    by: str | None = None
    #: "numbered", "response", "open" or "closed".
    event: str
    detail: str | None = None


class CrsCommentHistory(BaseModel):
    """Everything that happened to one numbered comment, oldest first."""

    ref: str
    events: list[CrsCommentEvent]


class CrsReplyRow(BaseModel):
    #: The row number in the returned workbook, so an engineer can find it.
    row: int
    #: The Item No as the contractor's copy has it.
    item: str
    #: "updated", "updated, no response code stated", "no response",
    #: "not a CRS number", "another submittal's number" or "no such number".
    outcome: str


class CrsReplyImport(BaseModel):
    """What importing a returned CRS did, row by row, WITH ITS DENOMINATOR:
    every row that carried an Item No is accounted for in exactly one count."""

    rows_read: int
    updated: int
    updated_without_code: int
    no_response: int
    not_a_crs_number: int
    other_submittal: int
    unknown_number: int
    rows: list[CrsReplyRow]


class ReviewCodeDecision(BaseModel):
    """The engineer's final code for a run.

    `override_reason` is REQUIRED when the code differs from the AI's
    recommendation and optional when it agrees - section 15's "the engineer's
    final action is governance". The rule is enforced server-side in
    `comparison.record_engineer_code`, not here, because a client that
    omitted the field would otherwise decide whether the rule applied.
    """

    model_config = ConfigDict(extra="forbid")
    code: str
    override_reason: str | None = Field(default=None, max_length=2000)


class ReviewDashboard(BaseModel):
    """The four cards of master plan section 20, and the recent runs.

    EVERY FIGURE CARRIES ITS POPULATION. `submittals_awaiting_review` is out
    of `submittals_total`; `standards_referenced_missing` is out of
    `standards_referenced_total`. A card showing one number without the other
    is the bare-count defect CLAUDE.md rule 4 forbids.
    """

    submittals_total: int = 0
    submittals_awaiting_review: int = 0
    standards_available: int = 0
    standards_referenced_total: int = 0
    standards_referenced_missing: int = 0
    reviews_running: int = 0
    reviews_awaiting_decision: int = 0
    #: The papers counted there, newest review first: ids of papers the caller may read, so the page lists exactly what the card counts.
    awaiting_document_ids: list[str] = []
    #: Papers whose newest review is a general review that an engineer has signed off (done, not awaiting anything).
    reviews_signed: int = 0
    #: Latest review of each paper (earlier runs of the same paper are not counted here; see `earlier_runs_not_counted`).
    reviews_total: int = 0
    papers_with_a_review: int = 0
    earlier_runs_not_counted: int = 0
    needs_attention: int = 0
    #: Why each run counts as needing attention, so the tile is auditable
    #: rather than a number a reader has to trust.
    needs_attention_reasons: dict[str, int] = {}
    recent: list[ReviewRunSummary] = []


class ReviewRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    submittal_document_id: str


class ReviewFindingList(ListPage):
    findings: list[ReviewFinding]
    #: rule 5 + rule 4: findings of reviews that used a rule book the caller cannot open, left out of `findings` and `total`
    #: (`readable_refs`, the run gate); null when none were left out.
    not_shown: int | None = None
    not_shown_line: str | None = None


class ReviewFindingEvent(BaseModel):
    id: str
    finding_id: str
    event_type: str
    changes: dict
    actor_user_id: str | None
    created_at: str


class ReviewFindingEventList(ListPage):
    events: list[ReviewFindingEvent]


DeliverableStatus = Literal["planned", "in_progress", "submitted", "under_review", "approved", "rejected", "superseded"]


class DeliverableCreate(BaseModel):
    wbs_code: str = Field(min_length=1, max_length=100)
    parent_id: str | None = None
    title: str = Field(min_length=1, max_length=500)
    deliverable_type: str = Field(min_length=1, max_length=100)
    revision: str = Field(default="0", max_length=50)
    status: DeliverableStatus = "planned"
    document_id: str | None = None
    owner_user_id: str | None = None
    planned_date: str | None = None
    due_date: str | None = None
    submitted_at: str | None = None
    approved_at: str | None = None


class DeliverableUpdate(BaseModel):
    wbs_code: str | None = Field(default=None, min_length=1, max_length=100)
    parent_id: str | None = None
    title: str | None = Field(default=None, min_length=1, max_length=500)
    deliverable_type: str | None = Field(default=None, min_length=1, max_length=100)
    revision: str | None = Field(default=None, max_length=50)
    status: DeliverableStatus | None = None
    document_id: str | None = None
    owner_user_id: str | None = None
    planned_date: str | None = None
    due_date: str | None = None
    submitted_at: str | None = None
    approved_at: str | None = None


class Deliverable(BaseModel):
    id: str
    wbs_code: str
    parent_id: str | None
    title: str
    deliverable_type: str
    revision: str
    status: DeliverableStatus
    document_id: str | None
    owner_user_id: str | None
    planned_date: str | None
    due_date: str | None
    submitted_at: str | None
    approved_at: str | None
    created_by: str | None
    created_at: str
    updated_at: str
    #: The last accept / reject decision while the status still says so: "accepted" or "rejected", when, by whom (a name), and why.
    decision: Literal["accepted", "rejected"] | None = None
    decided_at: str | None = None
    decided_by_name: str | None = None
    decision_reason: str | None = None


class DeliverableDecision(BaseModel):
    decision: Literal["accepted", "rejected"]
    #: Required for a rejection (a few words); optional for an acceptance.
    reason: str | None = Field(default=None, max_length=1000)


class DeliverableList(ListPage):
    deliverables: list[Deliverable]


class DeliverableEvent(BaseModel):
    id: str
    deliverable_id: str
    event_type: str
    changes: dict
    actor_user_id: str | None
    created_at: str


class DeliverableEventList(ListPage):
    events: list[DeliverableEvent]


StakeholderRole = Literal["owner", "reviewer", "approver", "informed"]


class DeliverableStakeholder(BaseModel):
    deliverable_id: str
    user_id: str
    role: StakeholderRole
    email: str
    display_name: str | None


class DeliverableStakeholderAssignment(BaseModel):
    user_id: str
    role: StakeholderRole


class DeliverableStakeholderUpdate(BaseModel):
    assignments: list[DeliverableStakeholderAssignment] = Field(max_length=100)


class DeliverableStakeholderList(ListPage):
    stakeholders: list[DeliverableStakeholder]


class DeliverableAlert(BaseModel):
    deliverable_id: str
    wbs_code: str
    title: str
    due_date: str
    days_overdue: int
    escalation_level: int
    severity: Literal["minor", "major", "critical"]


class DeliverableAlertList(ListPage):
    alerts: list[DeliverableAlert]


class WbsWorkspace(BaseModel):
    node: Deliverable
    children: list[Deliverable]
    documents: list[dict]
    reviews: list[ReviewFinding]
    escalations: list[DeliverableAlert]


class ReminderEvent(BaseModel):
    id: str
    deliverable_id: str
    level: int
    due_date: str
    recipient_role: str
    status: Literal["pending", "acknowledged"]
    acknowledged_at: str | None
    created_at: str


class ReminderEventList(ListPage):
    reminders: list[ReminderEvent]


class NotificationSendResponse(BaseModel):
    sent: bool


class ManagementSummary(BaseModel):
    deliverables_total: int
    deliverables_by_status: dict[str, int]
    review_findings_total: int
    #: Whose findings `review_findings_total` and the two breakdowns count (a count states its boundary, rule 4).
    findings_boundary: str = ""
    findings_by_severity: dict[str, int]
    findings_by_status: dict[str, int]
    escalated_findings: int
    overdue_alerts: int
    alerts: list[DeliverableAlert]


class SummarySchedule(BaseModel):
    schedule: Literal["disabled", "daily", "weekly"]
    weekday_utc: int = Field(default=0, ge=0, le=6)
    hour_utc: int = Field(default=8, ge=0, le=23)


class EscalationRule(BaseModel):
    level: int = Field(ge=1, le=5)
    trigger_days: int = Field(ge=0, le=3650)
    recipient_role: str = Field(min_length=1, max_length=100)
    action: str = Field(min_length=1, max_length=300)
    enabled: bool = True


class EscalationRuleList(ListPage):
    rules: list[EscalationRule]


class ReportViewOut(BaseModel):
    """`GET /api/reports/{id}/view`: the HTML the report's PDF is drawn from, with the PDF's CSS (shown in a sandboxed frame)."""
    report_id: str
    html: str
    css: str
    recreated: bool


class ReportVerification(BaseModel):
    report_id: str
    snapshot_intact: bool
    file_intact: bool
    evidence_drift: list[str] = Field(
        description="how the cited documents differ NOW from when the report "
        "was generated. Reported, never silently resolved")


class GenerateReport(BaseModel):
    message_id: str


class EvidenceRemoved(BaseModel):
    """A source that did not fit the model's context window.

    Reported rather than discarded quietly. `done_reason == "length"` already
    tells the reader when the OUTPUT ran out of budget; before this field,
    input truncation happened inside llama.cpp with no signal at all - the
    response reported FEWER tokens evaluated than the window holds, so it was
    indistinguishable from a small prompt.
    """

    index: int = Field(description="1-based position in the sources as retrieved")
    filename: str | None = None
    page_start: int | None = None
    action: Literal["trimmed", "dropped"]
    characters_kept: int
    characters_dropped: int


class CorpusFactBreakdownEntry(BaseModel):
    """One named role's own count, within a multi-role `CorpusFact`."""

    role: str | None
    loaded: int
    not_loaded: int = 0
    families: dict[str, int] | None = Field(
        None, description="a COMPANY_STANDARD count, further split by standard "
        "family (SAES, ASME, API, ...), when more than one family is present")


class CorpusFact(BaseModel):
    """A count of the library, from the database, under the caller's grants.

    `text` carries its own boundary - "272 company standards are loaded and
    readable by you" - so it cannot be quoted without it. `role`/`loaded`/
    `not_loaded` are the combined total (role is null when more than one
    role was named together, or every role); `breakdown` names each role's
    own count when the question named more than one in the same breath.
    """

    text: str
    role: str | None = Field(None, description="document_role counted; null means every role")
    loaded: int
    not_loaded: int = Field(0, description="in scope but still processing, or failed")
    kind: Literal["count", "list"]
    source: Literal["database"] = "database"
    qualified: bool = Field(
        False, description="the question also asked about content, so retrieval "
        "answered that part separately")
    breakdown: list[CorpusFactBreakdownEntry] | None = Field(
        None, description="one entry per role, when the question named more than one")


class ComparisonSide(BaseModel):
    """One named side of a comparison and what its OWN, separately retrieved
    search found - never what another side's search found."""

    name: str = Field(description="the designation named in the question")
    document_ids: list[str]
    answer_type: str | None = Field(
        None, description="this side's own answer_type - insufficient_evidence "
        "means its targeted search found nothing; not_in_library means the "
        "designation typed in the question matches no document the caller can read")
    text: str | None = Field(
        None, description="this side's own text, kept apart from the other sides'")
    source_start: int = Field(
        0, description="index into `passages` of this side's first source")
    source_count: int = Field(0, description="how many `passages` belong to this side")
    searched: bool = Field(
        True, description="whether a search was really run for this side; false for a "
        "named document the caller cannot read (never reported as a search that found nothing)")


class ComparisonFamily(BaseModel):
    """Issue #373: present when the sides were not NAMED by the reader but
    found by the app from a family phrase ("the welding standards"). Which
    standards belong to the family is the app's guess until a person confirms
    it."""

    label: str = Field(description="the reader's own descriptor words")
    searched: list[str] = Field(description="the standards searched, one side each")
    judged: int = Field(
        description="how many readable standards matched; more than len(searched) "
        "means the rest were not searched")
    membership_is_a_guess: bool = Field(True, description="always true")
    note: str = Field(description="the sentence written in code saying what was searched")


class Comparison(BaseModel):
    """Plan C3: a comparison's side breakdown, alongside the combined `answer`
    text. Present only on `answer_type == \"comparison\"`."""

    sides: list[ComparisonSide]
    family: ComparisonFamily | None = Field(
        None, description="issue #373: set when the app resolved a family phrase to the sides")


class EvidenceRef(BaseModel):
    document_id: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    section: str | None = None


class Answerability(BaseModel):
    """B8: does the evidence answer the question - decided by structure the
    code can check, never by the reranker score; never "high" confidence."""
    verdict: Literal["supported", "insufficient_evidence", "conflicting_evidence",
                     "ambiguous_evidence", "requires_another_document",
                     "requires_engineer_review", "depends_on_condition"]
    reason: str
    evidence: list[EvidenceRef] = []


class Understanding(BaseModel):
    """B6C: what the question was understood to be about - retrieval input."""
    retrieval_query: str
    document_id: str | None = None
    scope_reason: str | None = None
    scope_ids: list[str] | None = None
    clause: str | None = None
    clause_reason: str | None = None
    ambiguous_documents: list[str] = []
    notes: list[str] = []
    soft_identifiers: list[str] = Field(
        [], description="identifiers a follow-up carried from an earlier question. "
        "They steer retrieval but are not required; typing one again makes it required")


class ScopeDocument(BaseModel):
    document_id: str
    filename: str | None = None


class ScopeAmbiguity(BaseModel):
    """B6C: the answer's text is in more than one document."""
    reason: str
    documents: list[ScopeDocument]


class ConditionOption(BaseModel):
    """One clause competing to answer, and the condition it is written for."""
    chunk_id: str
    document_id: str
    filename: str | None = None
    section: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    conditions: list[str] = Field(
        [], description="the conditions as the clause writes them, e.g. 'larger than 2 inch'")
    line: str | None = Field(
        None, description="within_passage only: the line of the passage written for this "
        "condition, exactly as the passage writes it")
    highlight: list[int] | None = Field(
        None, description="within_passage only: [start, end] of that line in the passage text")


class ConditionChoice(BaseModel):
    """Plan step 4: clauses near the top set different values for different
    conditions. `options`: the question named none of them, so every clause is
    shown with its condition and the reader is asked which applies - none is
    picked for them. `matched`: the question named one, and the one clause
    that holds under it answers instead of a higher-ranked clause.
    `within_passage`: the cases are lines (or table rows) of ONE passage -
    every option points at the same chunk, each with its own line."""
    mode: Literal["options", "matched"]
    reason: str
    within_passage: bool = False
    kinds: list[str] = Field([], description="size, class, temperature, pressure, service, material, location")
    question_names: list[str] = Field([], description="conditions the question itself named")
    options: list[ConditionOption] = []


AnswerKind = Literal["general", "document", "web", "mixed", "rewrite", "action", "records"]


class ChatSource(BaseModel):
    """One numbered source chip under a chat answer (chat redesign, 2f)."""
    n: int
    kind: Literal["document", "web"]
    document_id: str | None = None
    display_name: str
    document_number: str | None = None
    page: int | None = None
    page_end: int | None = None
    clause: str | None = None
    locator: str | None = Field(
        None, description="Word documents: '4.2 > para 3', shown instead of a page number")
    text_source: str | None = None
    ocr_min_conf: float | None = None
    url: str | None = None
    cited: bool = True
    quotes: list[str] = Field([], description="the exact words each verified point stood on")
    rows: list[dict] = Field([], description="extracted rows for the preview; the cited one flagged")
    authority: str | None = Field(
        None, description="what the source is (`evidence_authority.CLASSES`): contract requirement, standard, approved COMPANY "
                          "position, contractor proposal, unapproved correspondence, AI reading or unknown")
    authority_words: str | None = Field(None, description="the same in plain words, shown beside the source")


class ChatEvidenceSection(BaseModel):
    """W19 P9-3: the evidence label of one section of a chat answer, decided by code (`answer_sections`). The screen draws a label
    ONLY from here, never from the answer's text."""
    label: str
    claimed: str | None = None
    why: str | None = None
    line: int = Field(description="the line of the answer the label is drawn above")
    anchor: str = Field(description="SHA-256 of that line, normalised as the screen reads it")
    until: int | None = Field(default=None, description="the last line of the section; not kept by answers written before 25 Dec 2026")


class ChatEvidenceLabels(BaseModel):
    sections: list[ChatEvidenceSection] = []
    relabelled: int = 0
    unconfirmed: int = 0
    not_checked: int = 0


class ChatVerification(BaseModel):
    verified: int
    total: int
    method: str | None = None
    evidence_labels: ChatEvidenceLabels | None = Field(
        None, description="W19 P9-3: the answer's section labels, stored apart from its text (`answer_sections`)")

    @model_serializer(mode="wrap")
    def _no_empty_labels(self, handler):
        # absent when there are none, so an answer checked without labels (the switch off) is serialised exactly as before
        out = handler(self)
        if isinstance(out, dict) and out.get("evidence_labels") is None:
            out.pop("evidence_labels", None)
        return out


class ChatStep(BaseModel):
    label: str
    count: int | None = None
    done: bool = True


class ChatPresentation(BaseModel):
    """What an answer says about itself on the Chat screen. ADDITIVE: every
    field optional, so a turn stored before these existed still loads."""
    answer_kind: AnswerKind | None = None
    used_line: str | None = Field(None, description="the grey line: what was used, how long it took")
    sources: list[ChatSource] = []
    verification: ChatVerification | None = Field(
        None, description="points found on the page - present only where literally true")
    steps: list[ChatStep] = []
    suggestions: list[str] = []
    draft: dict | None = None
    notices: list[str] = Field([], description="plain notices above the answer, e.g. the engineer notice")
    visual_checks: list[dict] = Field(
        [], description="the server's number check of each chart/diagram block in the answer, keyed by the SHA-256 of the "
        "block's body (`chat_visual_blocks`); the screen shows a check only from here, never from the block text")
    engine: dict | None = Field(
        None, description="which engine wrote the answer, from the server's record of the call (`chat_presentation.engine`): "
        "{kind: code | local | claude_app | claude_api, model, words}; absent on a turn stored before it")
    unverified_more: int = Field(0, description="how many unverified statements are not listed (past the first 20)")
    unverified_points: list[dict] = Field(
        [], description="statements the evidence check did not show, {text, reason}: kept so the person can open them, labelled "
        "'not verified' (`chat_presentation.unverified_points`); never part of the answer text")
    page_pictures: list[dict] = Field(
        [], description="the ORIGINAL page pictures an answer to 'show me the drawing' shows, {document_id, page, name, why}, each "
        "through the access-checked page-image route (`chat_original_pages`); never an AI sketch")
    contract_job: dict | None = Field(
        None, description="a whole-contract investigation running in the background (`chat_contract_jobs`): {job_id, state}; the "
        "screen follows its progress and shows the finished answer in this turn's place")
    contract_coverage: dict | None = Field(
        None, description="a question over the whole contract collection (`chat_contracts`): counts by code of the contract documents "
        "the person may read, investigated, not investigated and why (counts only; the boundary is the documents they may read)")
    paper_coverage: dict | None = Field(
        None, description="several selected papers (note A, 25 Nov 2026): how many the answer's tools read, how many are "
        "still processing, which were not opened, and the sentence, by code (`chat_coverage`)")
    query_records: dict | None = Field(
        None, description="a question about the technical queries themselves (`chat_queries`): {summary, rows (id, number, title, status, "
        "deadline of each query named), more, view (the page's own filter), view_count (how many queries that filter holds)}")
    analysis: dict | None = Field(
        None, description="the side panel's analyst (`chat_analyst`): {headline, cards, why, decide, against, limits, chart, evidence, unchecked, ...}; "
        "quotes, counts and numbers checked by code, the rest an AI reading to be checked")
    quick: dict | None = Field(
        None, description="a known question answered at once by code (`chat_quick`): {parts: [{head, points: [{text, to}]}], next: {label, ask, note}, how}")
    review_offer: list[dict] = Field(
        [], description="'review / check these': the selected papers to start the real Review on (the comment sheet)")
    picked: list[dict] = Field(
        [], description="the papers this turn was asked with ('@ a document'), {document_id, name}: a reopened chat picks them "
        "again, shown, so a follow-up keeps that scope unless the person removes them")
    document_comparison: dict | None = Field(
        None, description="two to twenty picked papers compared (package 009, `chat_documents_compare`): what was read of each, "
        "the values printed in two or more of them compared by code, revisions, and the counts of checked and removed points")
    model: str | None = None
    provider: str | None = None
    requested_provider: str | None = Field(
        None, description="'claude' when the reader chose Claude; kept only when the local model answered")
    provider_note: str | None = Field(
        None, description="plain words: Claude was not used, and why (audit 101)")
    seconds: float | None = None
    cost_usd: float | None = None


class AnswerResult(ChatPresentation):
    question: str
    answer_type: AnswerType = Field(
        description="extract is a verbatim quotation; generated is model prose. "
        "The UI must never present one as the other."
    )
    answer: str | None
    reason: str | None = Field(None, description="why there is no answer")
    passage: AnswerPassage | None = None
    answer_passages: list[AnswerPassage] = Field(
        [],
        description="one or two passages that together answer the question; a "
        "second appears only when the first cannot cover the question alone",
    )
    supporting: list[AnswerPassage] = []
    lexical: dict | None = Field(
        None,
        description="which distinctive terms the question carried, which the "
        "passage covered, and which appear nowhere in the corpus",
    )
    passages: list[AnswerPassage] = []
    cited: list[int] = []
    rejected_citations: list[int] = Field(
        [], description="citations the model invented; removed from the answer"
    )
    truncated: bool = Field(
        False, description="the generation stopped because it hit the output-token cap, not because the model finished. The UI MUST say so: an answer that simply stops reads as broken, and the reader cannot otherwise tell whether the model finished, ran out of budget, or crashed. Any half-written citation marker at the end has already been removed."
    )
    input_kind: str | None = Field(
        None, description="why this was answered as guidance rather than searched"
    )
    evidence_removed: list[EvidenceRemoved] = Field(
        [],
        description="sources trimmed or dropped to fit the context window. A "
        "numeric table costs about one token per character against a 1,536 "
        "token window, so three table passages do not fit and the runtime "
        "used to discard them silently",
    )
    coverage: Coverage | None = Field(
        None,
        description="which documents the question was about and which the "
        "answer used. Null for a refusal, deliberately: an incidence table "
        "under a refusal invites the reader to read it as evidence the corpus "
        "could have answered after all",
    )
    summary_coverage: dict | None = Field(
        None, description="collection-summary boundary: selected documents, readable chunks, and cited documents")
    examples: list[str] = Field(
        [], description="real questions drawn from the loaded documents"
    )
    corpus: CorpusFact | None = Field(
        None,
        description="the LIBRARY's answer, counted from the database - present "
        "for a question about the collection itself. On a metadata answer it IS "
        "the answer; on any other answer_type the question also asked about "
        "content, and this is the separate, database half of a two-part reply",
    )
    comparison: Comparison | None = Field(
        None,
        description="plan C3: present on answer_type=='comparison' - each named "
        "side's own document ids and its own answer_type, so a side reported as "
        "'not found in the pages read' is shown as its own targeted search, "
        "never bundled into the other side's evidence",
    )
    counts_bounded: int = Field(
        0,
        description="sentences in a generated answer whose count of documents "
        "was re-bounded to the passages retrieved. The model sees a few "
        "passages, never the library, so any such count is a count of them",
    )
    retrieval_mode: str
    reranked: bool
    candidates_considered: int
    model: str | None = None
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    seconds: float
    timings: dict[str, float]
    understanding: Understanding | None = Field(
        None, description="B6C: document scope, clause and notes the question was understood with")
    scope_ambiguity: ScopeAmbiguity | None = Field(
        None, description="B6C: the answer's own text is in more than one document")
    condition_choice: ConditionChoice | None = Field(
        None, description="which clause applies when near-equal clauses differ by condition")
    answerability: Answerability | None = Field(
        None, description="B8: whether the evidence answers the question, and why")


MessageRole = Literal["user", "assistant"]

class Message(ChatPresentation):
    id: str
    conversation_id: str
    ordinal: int
    role: MessageRole
    text: str | None
    resolved_question: str | None = Field(
        None, description="user rows: what retrieval actually ran after follow-up resolution"
    )
    carried_terms: list[str] = Field(
        [], description="terms carried in from earlier questions; shown, never silent"
    )
    answer_type: AnswerType | None = None
    reason: str | None = None
    input_kind: str | None = None
    examples: list[str] = []
    explains_id: str | None = Field(
        None, description="assistant rows: the extract answer this Tier 2 answer explains"
    )
    payload: dict | None = Field(None, description="passages and citations, for replay")
    created_at: str
    #: Chat redesign PR 5. The CALLER'S OWN "Was this right?" on this answer
    #: (null: not answered), and the live comment filed from it, if any.
    feedback: bool | None = None
    filed_comment: dict | None = None


class Conversation(BaseModel):
    id: str
    title: str
    document_id: str | None
    message_count: int
    created_at: str
    updated_at: str


class ConversationSummary(Conversation):
    first_question: str | None = None


class ConversationList(BaseModel):
    total: int
    limit: int
    offset: int
    conversations: list[ConversationSummary]


class ConversationDetail(BaseModel):
    conversation: Conversation
    messages: list[Message]


class NewConversation(BaseModel):
    model_config = {"extra": "forbid"}
    title: str | None = None
    document_id: str | None = None


class AskRequest(BaseModel):
    model_config = {"extra": "forbid"}
    question: str = Field("", max_length=500)
    tier: Literal["extract", "generated"] = "extract"
    document_id: str | None = None
    limit: int | None = Field(
        None, ge=1, le=5,
        description="how many ranked passages to consider; default is the "
        "configured answer top-k (ANSWER_TOP_K, 5), the same k the retrieval "
        "benchmark reports recall at")
    explain_of: str | None = Field(
        None,
        description="upgrade this assistant message to Tier 2 instead of asking anew; "
        "question is ignored and the already-resolved question is reused",
    )
    progress_id: str | None = Field(
        None, max_length=64,
        description="a client-chosen id for polling /api/progress/{id} while "
        "this runs. Optional: without one the work reports nothing and "
        "behaves exactly as before",
    )
    model: Literal["auto", "claude", "local"] | None = Field(
        None, description="the engine to answer with. 'local' narrows to the "
        "local engine; 'claude' is honoured only when Claude is configured")
    web: bool = Field(
        False, description="the composer's Web switch for this question. It can only "
        "offer a web search, never send one: a web question gets a consent turn first")
    document_ids: list[str] | None = Field(
        None, max_length=20,
        description="'@ a document': answer from these documents only. Narrows "
        "what the caller may read - never widens it - and each must be readable")
    query_id: str | None = Field(
        None, max_length=64,
        description="the technical query open beside the assistant: what \"it\" and \"this\" mean in the question "
        "(`chat_queries.points_here`). A query the caller may not see changes nothing")
    analyst: bool = Field(
        False, description="asked in the side panel: what code cannot count is answered by one Claude session that reads every contractor question "
        "the caller may see and opens the papers itself (`chat_analyst`); it widens nothing the caller may read")


class ChatFeedbackRequest(BaseModel):
    model_config = {"extra": "forbid"}
    helpful: bool
    note: str | None = Field(None, max_length=500)


class ChatFeedback(BaseModel):
    message_id: str
    helpful: bool
    note: str | None = None


class FileCommentRequest(BaseModel):
    model_config = {"extra": "forbid"}
    #: the text the engineer had in front of them, edited or not
    text: str = Field(min_length=1, max_length=8000)


class FiledComment(BaseModel):
    finding_id: str
    message_id: str
    document_id: str
    document_name: str
    review_run_id: str | None = Field(
        None, description="the run whose comment sheet carries it; null when the "
        "document has no review run yet, and then it is on no sheet")
    chat_comments_on_sheet: int
    undo_until: str


class WithdrawnComment(BaseModel):
    finding_id: str
    withdrawn: bool


class ContractJob(BaseModel):
    """A whole-contract investigation running in the background (`chat_contract_jobs`): counts and a progress label, never a document's text."""

    job_id: str
    state: str = Field(description="queued, running, done, failed or cancelled")
    batch: int = 0
    batches: int = 0
    documents_investigated: int = 0
    documents_total: int = 0
    label: str | None = None
    error: str | None = None


class CancelledTurn(BaseModel):
    turn_id: str
    cancelled: bool


class ChatModelOption(BaseModel):
    id: Literal["claude", "local"]
    label: str
    model: str
    available: bool
    reason: str | None = Field(None, description="why it is unavailable; never a key")
    via: Literal["app", "api"] | None = Field(None, description="Claude only: the connected Claude app (no paid API) or the Claude API")


class ChatModels(BaseModel):
    default: Literal["claude", "local"]
    models: list[ChatModelOption]
    #: Chat redesign PR 6: whether the composer may offer "Web", and why not.
    web_available: bool = False
    web_reason: str | None = None


class AskResult(AnswerResult):
    conversation: Conversation
    user_message: Message
    assistant_message: Message
    resolved_question: str
    carried_terms: list[str] = []


class CorpusMetrics(BaseModel):
    documents: int
    #: WP008: merged PDFs split into their documents, kept as the original and never read in themselves; not in
    #: `documents` nor in `pages_declared` (their parts are).
    merged_files_kept: int = 0
    #: A paper held twice counts once: its copies, kept and set aside (`document_copies`); not in any number here.
    copies_set_aside: int = 0
    by_status: dict[str, int]
    pages_declared: int = Field(description="from the PDF manifest")
    pages_extracted: int = Field(description="actually extracted; differs while processing")
    chunks_total: int
    chunks_retrievable: int = Field(description="what search can see")
    chunks_searchable_labelled: int = Field(
        0, description="not body text (contents pages, headers, short fragments): searchable, shown apart with a label")
    chunks_excluded: int = Field(description="what no search can find: genuine duplicates and the like")
    chunks_indexed_keyword: int
    chunks_embedded: int
    #: Update 12: technical-query attachments nobody filed into the library, counted APART from every number above (corpus-wide views
    #: only; null for a scoped view, which never holds them).
    technical_query_attachments: int | None = None
    technical_query_attachment_passages: int | None = None


class StageThroughput(BaseModel):
    unit: str
    samples: int
    median: float
    best: float
    items_total: int
    seconds_total: float


class RetrievalLatency(BaseModel):
    unit: str
    samples: int
    p50: float | None
    p95: float | None
    worst: float


class SystemMetrics(BaseModel):
    cpu_percent_since_last_call: float | None = Field(
        None,
        description="null on the very first reading, which has no prior call "
        "to measure against, and null whenever the window since the previous "
        "call was too short to be an average of anything",
    )
    cpu_window_seconds: float | None = Field(
        None,
        description="the span the percentage actually covers. NOT the refresh "
        "interval: every caller of this endpoint resets the window, so two "
        "open tabs halve it. null whenever the percentage is null.",
    )
    cpu_logical_cores: int | None
    cpu_physical_cores: int | None
    ram_total_bytes: int
    ram_used_bytes: int
    ram_free_bytes: int = Field(
        0,
        description="stated rather than derived. used/total made the reader "
        "subtract, and rounding broke it: 15.4 of 16 renders as 15/16, which "
        "implies 1 GB free while the low-memory alert correctly said 0.6.",
    )
    ram_percent: float
    process_rss_bytes: int
    disk_total_bytes: int
    disk_used_bytes: int
    disk_free_bytes: int
    disk_percent: float | None
    data_dir_bytes: int


class ModelStatus(BaseModel):
    embed_model: str
    embed_model_present: bool
    reranker_model: str
    reranker_present: bool
    answer_model: str
    answer_model_reachable: bool = Field(description="is Ollama running")
    answer_model_installed: bool = False
    answer_model_loaded: bool = Field(False, description="resident, so no cold load")
    ollama_error: str | None = None


class VectorStoreStatus(BaseModel):
    """The dense-search backend (`vector_store.py`). Both backends are exact;
    which one runs changes latency, never which chunks rank."""

    requested: str = Field(description="VECTOR_BACKEND as configured")
    active: Literal["sqlite_vec", "numpy"]
    fallback_reason: str | None = Field(
        None, description="why the exact numpy fallback is active; null when "
                          "sqlite-vec is")
    sqlite_vec_version: str | None = None
    exact: bool = True
    embedding_tag: str = Field(
        description="model file + passage input format a vector must carry "
                    "to be searched")
    last_error: str | None = Field(
        None, description="the last run-time failure of the sqlite-vec index, "
                          "answered from the numpy path instead")
    filling: bool = Field(False, description="the start's fill of the index is still running beside the open app")
    current_vectors: int | None = Field(
        None, description="corpus-wide; null (absent) without the admin capability")
    stale_vectors: int | None = Field(
        None, description="vectors made by another model or input format: not "
                          "searched until re-embedded. Corpus-wide; null "
                          "without the admin capability")


class DocumentFailure(BaseModel):
    id: str
    filename: str
    error_code: str | None
    error_message: str | None
    uploaded_at: str


class JobMetrics(BaseModel):
    by_state: dict[str, int]
    running: int
    failed_documents: int
    failures: list[DocumentFailure]


class QueueMetrics(BaseModel):
    """Work on the one worker's queues, counted over the WHOLE corpus (#177).

    Documents and background stage jobs together. A document counts as
    `running` only while a live worker holds its claim - its ingestion job row
    says 'running' from upload to completion whether or not anything is
    working on it, so that row is not used as the signal.
    """
    queued: int = Field(description="waiting for a worker")
    running: int = Field(description="held by a live worker right now")
    retrying: int = Field(description="failed; another attempt is scheduled")
    poisoned: int = Field(
        description="failed on every allowed attempt; kept with its last "
                    "error, never retried automatically")


class MetricWarning(BaseModel):
    severity: Literal["info", "warning", "error"]
    code: str
    document_id: str | None
    message: str


class Metrics(BaseModel):
    """Every field is measured. A value that has not been measured is null,
    and the screen says so - never a zero standing in for unknown."""

    at: str
    refresh_seconds: int
    corpus_wide: bool = Field(
        description="True when `corpus` and `exclusions` count the WHOLE "
                    "corpus rather than only documents this caller may read. "
                    "Required, not optional: a count with no stated boundary "
                    "reads as total, and the screen must be able to say which "
                    "kind of number it is showing."
    )
    corpus: CorpusMetrics
    exclusions: list[ExclusionSummary]
    jobs: JobMetrics
    throughput: dict[str, StageThroughput | None] = Field(
        description="null for a stage that has never run measurably"
    )
    retrieval: RetrievalLatency | None = Field(
        None, description="null until a question has actually been asked"
    )
    system: SystemMetrics | None = Field(
        None,
        description="The machine's own CPU, memory and disk. ABSENT, not "
                    "zeroed, for any caller without the admin capability "
                    "(#77) - host specifications are not a document, so "
                    "document scoping could never have removed them. A "
                    "blanked block would state measurements that are false; "
                    "an absent one states nothing.",
    )
    queue: QueueMetrics | None = Field(
        None,
        description="#177. Corpus-wide work counts. ABSENT, not zeroed, for "
                    "any caller without the admin capability, like `system`.",
    )
    models: ModelStatus
    vector_store: VectorStoreStatus | None = None
    worker: WorkerStatus
    warnings: list[MetricWarning]


class KeywordIndexResult(BaseModel):
    document_id: str
    indexed: int
    seconds: float
    chunks_per_sec: float | None


class DeletedDocument(BaseModel):
    """What was removed when a DOCUMENT was deleted."""

    deleted: str
    filename: str
    rows_removed: dict[str, int]
    files_removed: int


class DeletedConversation(BaseModel):
    """What was removed when a CONVERSATION was deleted.

    A SEPARATE MODEL, and that is the fix. Both routes shared one
    `DeleteResult` whose `filename` field was REQUIRED, so the conversation
    route satisfied it by putting the conversation's TITLE under that key - and
    a client reading the response built a wrong model of what it had deleted.
    The mistake was invisible because a title looks exactly as plausible under
    `filename` as a filename does, and the response_model VALIDATED it, which
    made the wrong shape look deliberate.

    A conversation deletes no files, so the count is not carried at all rather
    than reported as a truthful-looking zero.
    """

    deleted: str
    title: str
    rows_removed: dict[str, int]


#: Reusable error documentation for the OpenAPI schema.
ERRORS_404 = {404: {"model": ErrorEnvelope, "description": "Unknown document id"}}
ERRORS_422 = {
    422: {
        "model": ErrorEnvelope,
        "description": "Invalid or unknown query parameter",
    }
}
ERRORS_400 = {400: {"model": ApiError, "description": "Rejected request"}}
ERRORS_401 = {401: {"model": ErrorEnvelope, "description": "Not signed in"}}
ERRORS_429 = {429: {"model": ErrorEnvelope, "description": "Too many attempts"}}


# ------------------------------------------------------------------ admin
#
# The admin screen's response shapes, matching `docs/design-admin-screen.md`.
# Every warning is a Literal ENUM and never a sentence: the UI switches on the
# value and owns the wording. A message built here would be a string the
# frontend had to parse for meaning, and `facet` being a string on one side of
# this boundary and a list on the other is what the contract was written after.


class AdminUser(BaseModel):
    """One row of the users table on the admin screen.

    `last_login_at` is None for a user who has never signed in, and the UI
    renders that as NOTHING - not a dash, not a zero, not "never". The null
    reaches the client intact so the decision stays on the screen where the
    reader is.
    """

    user_id: str = Field(examples=["usr_a1b2c3d4"])
    email: str
    disciplines: list[str]
    is_admin: bool = Field(description="the admin capability, orthogonal to discipline")
    is_system_owner: bool = Field(False, description="named as system owner: chooses the engine and who is an administrator")
    active: bool
    created_at: str | None = Field(None, examples=["2026-09-05T18:12:04Z"])
    last_login_at: str | None = Field(None, description="null when never signed in")
    warning: Literal["no_discipline"] | None = None
    is_test: bool = Field(False, description="a test account (reserved test e-mail domain or a name marked test); normal views hide it")


class AdminUserList(ListPage):
    """Note what is NOT here: there is no `setup_token` field on this model,
    so the token cannot be returned by this route even by accident."""

    users: list[AdminUser]
    you_are_system_owner: bool = Field(False, description="the one who asks may see the engine and say who is an administrator")


class AdminUserCreated(BaseModel):
    """The ONLY response that ever carries a setup token.

    `shown_once` is part of the contract rather than documentation of it: the
    client is told, in the payload, that this value is not retrievable again -
    the storage keeps only its SHA-256 - so a UI cannot decide to fetch it
    later instead of showing it now.
    """

    user_id: str
    email: str
    setup_token: str = Field(description="shown once; never returned again")
    setup_token_expires_at: str
    shown_once: Literal[True] = True


class AdminUserDeactivated(BaseModel):
    """Deactivated, never deleted - conversations and reports reference a user
    and a hard delete would orphan the evidence a report depends on."""

    user_id: str
    active: Literal[False] = False


class AdminDiscipline(BaseModel):
    name: str
    user_count: int
    document_count: int
    warning: Literal["no_documents"] | None = Field(
        None, description="everyone in this discipline sees an empty corpus")


class AdminDisciplineList(ListPage):
    disciplines: list[AdminDiscipline]


class AdminGrantDocument(BaseModel):
    document_id: str
    filename: str
    disciplines: list[str]
    people: list[str] = Field(default=[], description="user ids this paper was opened for by name")
    kind: str | None = Field(None, description="the kind the Documents page shows, e.g. Contract")
    warning: Literal["no_discipline_can_see_this", "query_attachment_unfiled"] | None = Field(
        None, description="no_discipline_can_see_this: invisible in every search, looks like a broken upload; query_attachment_unfiled: "
                          "a technical-query attachment kept out of the library on purpose (seen on its query, filed from there)")


class AdminGrantList(ListPage):
    documents: list[AdminGrantDocument]


class AdminStillShownIn(BaseModel):
    """A merged file that stays open and still shows the pages of papers just closed."""

    document_id: str
    filename: str
    papers: int
    #: the papers in it that are open and were not asked for: they would close with it
    others: int = 0


class AdminContractPaper(BaseModel):
    document_id: str
    filename: str
    why: Literal["contract", "letter", "unknown", "file"]
    suggested: bool
    disciplines: list[str]
    people: int
    #: for a merged file: the papers in it that stay open when it closes
    stay_open: int


class AdminContractPapersClosed(BaseModel):
    """The last closing that can be taken back."""

    closing: str
    at: str
    documents: int


class AdminContractPapers(BaseModel):
    items: list[AdminContractPaper]
    last: AdminContractPapersClosed | None = None


class AdminContractPapersDone(BaseModel):
    documents: int
    #: merged files that somebody can still open and that show a paper just closed
    still_shown_in: list[str] = []
    last: AdminContractPapersClosed | None = None


class AdminAccessChanged(BaseModel):
    """What one change of access did. `changed` can be more than `documents`: the parts of a merged file follow their file."""

    documents: int
    changed: int
    open: bool
    discipline: str | None = None
    user_id: str | None = None
    still_shown_in: list[AdminStillShownIn] = []


class AdminUserRights(BaseModel):
    user_id: str
    is_admin: bool
    is_system_owner: bool


class AdminUserTeams(BaseModel):
    user_id: str
    disciplines: list[str]


class AdminModelsFreed(BaseModel):
    """What "Free model memory" did (#666). `still_loaded` is read back from
    Ollama afterwards, so it is what Ollama reports, not what was asked."""

    reachable: bool = Field(description="false: Ollama could not be read, nothing was asked")
    freed: list[str] = []
    still_loaded: list[str] = []


class AdminGrantResult(BaseModel):
    """`granted` states the RESULTING state, not what this call changed.

    That is what makes PUT and DELETE idempotent from the client's side too: a
    revoke of something already revoked returns exactly what a revoke of a live
    grant returns, so a retried click has nothing to reconcile.
    """

    document_id: str
    discipline: str
    granted: bool


# ------------------------------------------- the read-only database explorer
#
# A WINDOW, NOT A WORKBENCH. There is no write model anywhere in this block,
# and that is the design rather than an omission: nothing here accepts a value
# to store, so no client - and no future screen built against these types -
# can discover an edit path that does not exist.


class AdminDbTable(BaseModel):
    name: str
    row_count: int


class AuditEvent(BaseModel):
    """One row of the audit log. `detail` holds ids and role names only (the writer's own rule); never a document text."""

    id: int
    at: str
    actor_user_id: str | None = None
    actor_username: str | None = None
    action: str
    resource_type: str | None = None
    resource_id: str | None = None
    outcome: str | None = None
    detail: str | None = None


class AuditLogPage(ListPage):
    events: list[AuditEvent]


class AdminDbTableList(ListPage):
    tables: list[AdminDbTable]


class AdminDbColumn(BaseModel):
    name: str
    type: str | None = None
    notnull: bool = False
    pk: bool = False
    #: True when this column's NAME says it holds credential material. The
    #: column is still listed - hiding it would misreport the table's shape -
    #: and its values arrive masked.
    sensitive: bool = False


class AdminDbTableInfo(BaseModel):
    name: str
    columns: list[AdminDbColumn]
    row_count: int


class AdminDbRows(BaseModel):
    """A page of rows, with the denominator that makes the page honest.

    `total` is the whole table; `limit`/`offset` say which slice this is. A
    screen showing rows with no total would imply completeness it does not
    have (CLAUDE.md rule 4).
    """

    name: str
    columns: list[str]
    #: Values as stored, EXCEPT credential-shaped columns, which arrive as the
    #: mask string. The masking happens in `admin_explorer.read_rows`, before
    #: the value reaches this model or the wire.
    rows: list[list]
    offset: int
    limit: int
    total: int
    masked_columns: list[str] = []


ERRORS_409 = {409: {"model": ErrorEnvelope, "description": "Conflicts with existing state"}}


class PlaybookReviewRequest(BaseModel):
    """Which playbook to review a document against (#679)."""
    playbook_id: str
    #: Let the local model propose a quote for elements the cue words left open.
    use_ai: bool = False


class PlaybookSummary(BaseModel):
    id: str
    title: str
    version: str
    document_kind: str
    signed_off: bool
    sign_off: dict
    clauses_verified: bool
    #: Said while the playbook is a draft; null once a discipline engineer signed it off.
    notice: str | None = None
    elements: int


class PlaybookUnusable(BaseModel):
    file: str
    reason: str


class PlaybookList(ListPage):
    playbooks: list[PlaybookSummary]
    #: Files that could not be loaded, with the reason. Never dropped or paged.
    unusable: list[PlaybookUnusable]


class PlaybookEvidenceItem(BaseModel):
    locator: str
    #: A verbatim slice of the passage's own text; null when only a heading matched.
    quote: str | None = None
    method: str
    groups: list[str] = []
    in_text: bool | None = None


class PlaybookElementResult(BaseModel):
    id: str
    title: str
    expects: str
    source: dict
    standard_held: bool
    #: present | unclear | missing | could_not_be_checked | standard_not_held | condition_not_stated.
    #: "standard_not_held" is never "met"; "condition_not_stated" (order 14 lane P) is never "met" or "missing".
    state: str
    reason: str | None = None
    evidence: list[PlaybookEvidenceItem]
    missing_cues: list[str]
    found_at: list[str]


class PlaybookReport(BaseModel):
    playbook: dict
    document: dict
    elements: list[PlaybookElementResult]
    #: Each state's count and the total, so no count lacks its denominator.
    counts: dict[str, int]
    ai: dict


class DocumentNameUpdate(BaseModel):
    name: str = Field(description="the name to show, 1 to 150 characters", examples=["Hot oil pump datasheet"])


class DocumentName(BaseModel):
    document_id: str
    name: str
    changed: bool


class DocumentNameChange(BaseModel):
    old_name: str
    new_name: str
    renamed_by: str | None = None
    renamed_by_name: str | None = None
    renamed_at: str


class DocumentNameHistory(BaseModel):
    document_id: str
    shown_name: str
    history: list[DocumentNameChange]
