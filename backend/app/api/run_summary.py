"""Order 95 piece 1: `GET /api/reviews/runs/{id}/summary` for the CRS-first screen.

The tiers (`review_tiers`), the headline counts and the "How this was reviewed"
data, read from what the run stored. No model is called, nothing is written,
no new counting: the same stored fields the run detail already returns.
`GET /api/reviews/runs/counts` (order 117 item 5) gives only the tier counts
of many runs, from the same helper as the summary's.
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import (
    access,
    dashboard_pool,
    errors,
    page_not_read,
    review_jobs,
    review_tiers,
    review_trace,
    schemas,
)
from .. import ai_engineering_check as ai_engineering_check_mod
from .. import ai_numbers as ai_numbers_mod
from .. import aim_review_runs as aim_review_runs_mod
from .. import clause_coverage as clause_coverage_mod
from .. import clause_review as clause_review_mod
from .. import comparison as comparison_mod
from .. import coverage_pair as coverage_pair_mod
from .. import crs_mapping as crs_mapping_mod
from .. import crs_wording as crs_wording_mod
from .. import held_reasons as held_reasons_mod
from .. import page_ledger as page_ledger_mod
from .. import requirement_split as requirement_split_mod
from .. import review_counts as review_counts_mod
from .. import submittal_review as submittal_review_mod
from ..api_utils import (
    _require_identity_to_write,
    reject_unknown_params,
    require_document,
)
from ..db import connect
from ..paging import ListPage
from . import agent_review as agent_review_api

router = APIRouter()
# the AI reviewer's routes: 404 while its one switch is off
router.include_router(agent_review_api.router)

#: Every count below is over these findings, and no others.
BOUNDARY = "findings of this run, on the submittal you may read"

#: the largest page `GET /api/reviews/runs` returns (order 117 item 5)
RUNS_MAX_PAGE_SIZE = 200

#: the page `GET /api/reviews/runs` returns when no limit is asked for (V1b: it used to be every run, 753 KB and 1.1 s on one copy)
RUNS_DEFAULT_PAGE_SIZE = 100

#: the most runs one `GET /api/reviews/runs/counts` asks for (order 117 item 5)
RUN_COUNTS_MAX_IDS = 200


def _ts(name: str) -> dict:
    """The TypeScript type a `dict` field is written as (order 119.1)."""
    return {"tsType": name}


class ReviewRunList(ListPage):
    runs: list[schemas.ReviewRunSummary]


class TierCounts(BaseModel):
    """Counts over every finding of the run; `removed` = rejected by an
    engineer (in no tier); `total` includes the removed ones."""

    met: int
    stated: int = 0
    not_applicable: int
    another_document: int
    comment: int
    needs_you: int
    removed: int
    total: int


class SheetCounts(BaseModel):
    """The sheet's counts (order 152.2, `review_counts.sheet_counts`), each in
    the unit its field names: `comments`, `needs_you`, `met`,
    `not_applicable` and `another_document` are ROWS of the CRS sheet;
    `findings_in_comments` is the findings those comment rows hold;
    `review_notes` the findings the file puts in its Review notes; `removed`
    the findings an engineer removed; `findings` every finding of the run.
    The inbox's `/counts` are findings (TierCounts), not rows."""

    comments: int
    needs_you: int
    met: int
    stated: int = 0
    not_applicable: int
    another_document: int
    findings_in_comments: int
    review_notes: int
    removed: int
    findings: int


class TierRow(BaseModel):
    """One finding still in a tier, in the server's order (Comment, Needs you,
    Met; then page, no page last; then clause). The sheet keys rows by id and
    lays out its own order."""

    finding_id: str
    #: A met / not applicable, B comment, C needs you (tiers.ts `Tier`)
    tier: Literal["A", "B", "C"]
    label: Literal[
        "Met",
        "Stated, not checked",
        "Not applicable",
        "Another document",
        "Comment",
        "Needs you",
    ]
    #: only a Tier C row carries a reason (tiers.ts `TierReason`)
    reason: (
        Literal[
            "page not read",
            "standard not in library",
            "AI guess",
            "rule not proven",
            "safety field",
            "condition unsettled",
            "value conflict",
            "unit unknown",
            "no standard linked",
            "standard outside this review",
            "no field taken",
        ]
        | None
    ) = None
    compliance_status: str | None = None
    standard_clause: str | None = None
    contractor_page: int | None = None
    equipment_tag: str | None = None
    #: order 96: the cited standard not held that this finding rests on
    missing_standard_id: str | None = None
    #: order 139 part 2: the CRS row this finding lands on
    #: (`crs_mapping.crs_groups`); findings sharing it are ONE row on screen
    #: and in the file. Null: not a row of the CRS, or not computed (/counts)
    crs_group: str | None = None
    #: order 139 part 2: the rank of the CRS row this finding lands on, 1 first
    #: (`crs_mapping.PRIORITY_WORDS`), from the rows the file is built from;
    #: null for a finding on no row, and from `/counts`
    crs_priority: int | None = None
    #: order 139 part 2: the rank's word, as the internal copy prints it;
    #: null when there is no rank
    crs_priority_label: (
        Literal[
            "Out of limit", "Missing value", "Engineer to check", "Engineer's comment"
        ]
        | None
    ) = None
    #: order 139 part 2: the row's place in the sheet's order (0 first) among
    #: this run's finding rows - the file's order
    crs_order: int | None = None
    #: order 139 part 2: the row's first line as the file prints it ("Contractor
    #: to provide Corrosion allowance."), on a field row asking two or more
    #: things (clauses, or requirements of one clause); null on a row whose
    #: one sentence is the finding's own
    crs_action: str | None = None
    #: order 139 part 2: true on a finding that would be a comment but that
    #: the CRS file put on NO row - a standard's engineer-to-check finding
    #: counted in the file's Review notes (an unread page, a value only the
    #: page reader looked for, a requirement with no datasheet field), or a
    #: datasheet check about a value a breach or blank row already raises.
    #: The screen shows it as a note, never as a comment to decide. Null
    #: otherwise
    crs_note: bool | None = None


class StandardClauses(BaseModel):
    #: null: requirements of a standard the caller may not read, counted together
    standard_document_id: str | None = None
    counts: dict[str, int]


class HowReviewed(BaseModel):
    """The stored fields, as the run detail returns them; null when not stored."""

    requirement_split: dict | None = Field(
        None, json_schema_extra=_ts("RequirementSplit")
    )
    #: Plan change 6 B: risk and coverage from the one function; null with the switch off.
    coverage_pair: dict | None = Field(None, json_schema_extra=_ts("RunCoveragePair"))
    page_coverage: dict | None = Field(None, json_schema_extra=_ts("PageCoverage"))
    completeness: dict | None = Field(
        None, json_schema_extra=_ts('ReviewRunSummary["completeness"]')
    )
    reader: dict | None = Field(None, json_schema_extra=_ts("AiStepNumbers"))
    #: order 96: pages the AI reader timed out on; null when no reader record
    timed_out_pages: list[int] | None = None
    #: order 127: THE run's unread pages, one definition
    #: (`page_ledger.run_unread_pages`, the same the issue gate asks ticks
    #: for), before any engineer's tick; null when the run stored no page
    #: coverage or no page total (not known, never "none")
    unread_pages: list[int] | None = None
    #: order 96: stamped on the run's job; null when the run has no job row
    code_version: str | None = None
    config_version: str | None = None
    #: order 96: seconds per stage from the stored trace; null when none stored
    stage_seconds: dict[str, float] | None = None
    #: order 96: clause states per standard from the run's coverage ledger;
    #: null when the run recorded none
    clauses_by_standard: list[StandardClauses] | None = None


class RunSummary(BaseModel):
    """`GET /api/reviews/runs/{id}/summary`, the run as the CRS-first Sheet
    shows it. The tiers are `review_tiers`'s, whose rules are the data in
    `reference/review_tiers.json` that the screen's `crs/tiers.ts` reads too.
    Display only."""

    review_run_id: str
    status: str
    boundary: str
    counts: TierCounts
    rows: list[TierRow]
    how_reviewed: HowReviewed
    #: order 161 C: why each finding held for the engineer was held
    #: (`held_reasons.counts`): {reason: findings}, most common first; every
    #: held finding has one, so the counts add up to the held findings
    held_reasons: dict[str, int] = {}
    #: order 139 part 2: set true by a server that sends each row's
    #: `crs_group` (the sheet's grouping); absent or false otherwise
    crs_grouping: bool = False
    #: order 152.2: the sheet's counts in rows, from the same grouping; null
    #: when the grouping could not be computed (never zeros)
    sheet: SheetCounts | None = None


class GeneralRunCounts(BaseModel):
    """A general review's own numbers (order 14): the points it reviewed and the comments it sent, and the confirmations held back
    (absent on a run that has none counted). Never the earlier method's tiers."""

    points: int
    comments: int
    confirmations: int | None = None
    stopped: bool = False
    #: What the files hold (`aim_review_contractor.counts_of`, the one count every file states): the Review page and the Dashboard
    #: both read it, so both say the same numbers. It was dropped here (7 Dec 2026), so this page fell back to `confirmations`
    #: (all of them, 39) while the Dashboard showed the file's (35).
    issued: dict | None = None


class RunCountsBatch(BaseModel):
    """`GET /api/reviews/runs/counts`: the tier counts of many runs in one
    call, each the same as that run's `/summary` `counts`. A run that is not
    there, or that the caller may not read, is absent, never zeros. A GENERAL
    review has no tiers: its own numbers are in `general`, never in `counts`."""

    boundary: str
    counts: dict[str, TierCounts]
    general: dict[str, GeneralRunCounts] = {}
    #: Order 14: the earlier AI reviewer's stored lines per run (they are not findings, so `counts` says 0 for them); a run with
    #: none is absent.
    ai_lines: dict[str, int] = {}


def reader_timed_out_pages(split: dict | None) -> list[int] | None:
    """The pages the AI reader timed out on, from the reader record of the
    run's requirement split, sorted; None when there is no reader record
    (unknown, not none). tiers.ts `runFactsOf` reads the same field."""
    reader_record = (split or {}).get("reader")
    if not isinstance(reader_record, dict):
        return None
    return sorted(reader_record.get("timed_out") or [])


def _tiers(review_run_id: str, allowed) -> tuple[dict, dict, dict | None, list | None]:
    """The run's tiers (`counts` and `rows`), the one home of the counting
    for `/summary` and `/counts` (CLAUDE.md rule 8). Also returns the stored
    outcome, requirement split and timed-out pages it was built from."""
    outcome = (
        comparison_mod.run_outcome(review_run_id, allowed_document_ids=allowed) or {}
    )
    split = outcome.get("requirement_split") or requirement_split_mod.from_counts(
        outcome.get("unchecked_counts")
    )
    timed_out = reader_timed_out_pages(split)
    # #1477: clause review rows are suggestions, never in a headline count.
    findings = clause_review_mod.without_rows(
        comparison_mod.list_findings(review_run_id, allowed_document_ids=allowed)
    )
    tiers = review_tiers.summarise(findings, _facts(review_run_id, outcome, timed_out))
    tiers["held_reasons"] = held_reasons_mod.counts(findings)
    return tiers, outcome, split, timed_out


@router.get(
    "/api/reviews/runs/counts",
    response_model=RunCountsBatch,
    responses=schemas.ERRORS_422,
)
@dashboard_pool.heavy_route
def review_run_counts(
    request: Request,
    ids: list[str] = Query(
        ...,
        min_length=1,
        max_length=RUN_COUNTS_MAX_IDS,
        description="review run ids, repeated: ?ids=a&ids=b",
    ),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Order 117 item 5: the review inbox's tier counts in one call instead
    of one `/summary` per row. Only the counts: no trace, coverage or AI
    numbers are read. A run the caller may not read, or that is not there, is
    left out (rule 5: intersection with what the caller may read). Read only.
    Declared before `/api/reviews/runs/{review_run_id}` so "counts" is not
    read as a run id."""
    reject_unknown_params(request, {"ids"})
    allowed = scope.allowed_document_ids
    counts: dict[str, dict] = {}
    wanted = list(dict.fromkeys(ids))
    general = aim_review_runs_mod.counts_for(connect(), wanted, allowed)
    for review_run_id in wanted:
        if review_run_id in general or aim_review_runs_mod.is_general(connect(), review_run_id):
            continue  # a general review has no tiers: its numbers are `general`, a run not yet ended has none
        if (
            submittal_review_mod.get_review_run(
                review_run_id, allowed_document_ids=allowed
            )
            is None
        ):
            continue
        counts[review_run_id] = _tiers(review_run_id, allowed)[0]["counts"]
    return {
        "boundary": BOUNDARY,
        "counts": counts,
        "general": general,
        "ai_lines": aim_review_runs_mod.ai_line_counts(connect(), list(counts)),
    }


@router.get(
    "/api/reviews/runs/{review_run_id}/summary",
    response_model=RunSummary,
    responses={**schemas.ERRORS_404, **schemas.ERRORS_422},
)
def review_run_summary(
    review_run_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The run as the CRS-first screen shows it. A run the caller may not
    read is 404, indistinguishable from one that is not there. Read only."""
    reject_unknown_params(request, set())
    allowed = scope.allowed_document_ids
    run = submittal_review_mod.get_review_run(
        review_run_id, allowed_document_ids=allowed
    )
    if run is None:
        raise HTTPException(
            status_code=404,
            detail=errors.safe_error(errors.NOT_FOUND, "no review run with that id"),
        )
    tiers, outcome, split, timed_out = _tiers(review_run_id, allowed)
    # Order 139 part 2: the CRS row each finding lands on, its place in the
    # sheet's order and its action line - computed HERE only, never in
    # `_tiers` (`/counts` asks for up to 200 runs and needs none of it).
    grouping = crs_fields(review_run_id, allowed)
    if grouping is not None:
        tiers = {
            **tiers,
            "rows": [
                {**row, **grouping.get(row["finding_id"], {})} for row in tiers["rows"]
            ],
        }
    sheet = (
        review_counts_mod.sheet_counts(
            clause_review_mod.without_rows(
                comparison_mod.list_findings(
                    review_run_id, allowed_document_ids=allowed
                )
            ),
            _facts(review_run_id, outcome, timed_out),
            grouping,
        )
        if grouping is not None
        else None
    )
    steps = (
        ai_numbers_mod.for_run(
            outcome,
            ai_engineering_check_mod.ai_check_status(
                review_run_id, allowed_document_ids=allowed
            ),
            crs_wording_mod.summary_of(review_run_id),
        )
        or {}
    )
    versions = review_jobs.last_run_versions(review_run_id) or {}
    return {
        "review_run_id": review_run_id,
        "status": run.get("status") or "pending",
        "boundary": BOUNDARY,
        **tiers,
        "crs_grouping": grouping is not None,
        "sheet": sheet,
        "how_reviewed": {
            "requirement_split": split,
            "coverage_pair": coverage_pair_mod.for_screen(connect(), review_run_id),
            "page_coverage": outcome.get("page_coverage"),
            "completeness": outcome.get("completeness"),
            "reader": steps.get("reader"),
            "timed_out_pages": timed_out,
            # order 127: one definition, the same the issue gate asks ticks for
            "unread_pages": page_ledger_mod.run_unread_pages_of(outcome),
            "code_version": versions.get("code_version"),
            "config_version": versions.get("config_version"),
            "stage_seconds": _stage_seconds(review_trace.stored(review_run_id, scope)),
            "clauses_by_standard": _clauses_by_standard(
                clause_coverage_mod.for_run(review_run_id, allowed_document_ids=allowed)
            ),
        },
    }


@router.get(
    "/api/reviews/runs",
    response_model=ReviewRunList,
    responses=schemas.ERRORS_422,
)
@dashboard_pool.heavy_route
def list_review_runs(
    request: Request,
    document_id: str | None = Query(None, description="only this submittal's runs"),
    limit: int = Query(
        RUNS_DEFAULT_PAGE_SIZE, ge=1, le=RUNS_MAX_PAGE_SIZE,
        description="page size (default 100); `total` says how many runs there are, so a caller that needs every run pages",
    ),
    offset: int = Query(0, ge=0),
    q: str | None = Query(None, max_length=200, description="only runs of documents whose name, file name or number holds these words"),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Every review run over a submittal the caller may read, newest first, or
    one page of them (order 117 item 5). `total` counts every run under the
    same filter, so a page always states its population.

    The counts are computed here rather than on the screen so that one
    definition of "how many findings, of what" exists. `findings_total` is the
    denominator for `by_status`; a screen showing a status count without it
    would be printing a percentage with no population (CLAUDE.md rule 4).
    The run rows themselves are one cheap query; the cost is the per-run
    summary, so only the asked-for page is summarised.
    """
    reject_unknown_params(request, {"document_id", "limit", "offset", "q"})
    if document_id is not None:
        require_document(document_id, scope)
    runs = submittal_review_mod.list_review_runs(
        allowed_document_ids=scope.allowed_document_ids,
        submittal_document_id=document_id,
    )
    # order 14: the general reviews of the papers the caller may read, merged in, newest first (their own numbers, not tiers)
    general = aim_review_runs_mod.entries(connect(), scope.allowed_document_ids, document_id, scope=scope, defer_counts=True)
    merged = sorted(
        [(str(r.get("created_at") or ""), str(r["id"]), r) for r in runs]
        + [(str(g.get("created_at") or ""), g["review_run_id"], g) for g in general],
        key=lambda x: (x[0], x[1]),
        reverse=True,
    )
    if q is not None and q.strip():
        # a search only NARROWS what the caller may already read (intersection with the access scope)
        from .. import paper_picker as paper_picker_mod

        found = paper_picker_mod.matching_ids(q, scope.allowed_document_ids)
        merged = [m for m in merged if m[2].get("submittal_document_id") in found]
    page = merged[offset : offset + limit]
    # a general run's counts cost a build of its whole page: only the rows of THIS page are counted (`total` needs none)
    aim_review_runs_mod.fill_counts(connect(), [m[2] for m in page])
    from .. import main as main_mod  # main imports this module
    from .. import readable_refs

    # rule 5, the run gate: a run that used a document this caller cannot open keeps its frame and counts only
    gated = readable_refs.run_hidden(scope, [rid for _a, rid, _row in page])

    def _row(rid: str, row: dict) -> dict:
        shown = row if "method" in row else main_mod._run_summary(row, scope)
        # a sealed record keeps its own plain line (`sealed_access`), not the rule-5 count line
        return readable_refs.gated_row(shown, gated[rid]) if rid in gated and not row.get("sealed") else shown

    return {
        "runs": [_row(rid, row) for _a, rid, row in page],
        "total": len(merged),
        "limit": limit,
        "offset": offset,
    }


@router.get(
    "/api/reviews/runs/{review_run_id}",
    response_model=schemas.ReviewRunSummary,
    responses={**schemas.ERRORS_404, **schemas.ERRORS_422},
)
def review_run_detail(
    review_run_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Order 109: one run, in the same shape as one row of `GET /api/reviews/runs`
    (`main._run_summary`, one definition). A screen showing one run asks for
    that run, not for every run. A run the caller may not read is 404."""
    reject_unknown_params(request, set())
    run = submittal_review_mod.get_review_run(
        review_run_id, allowed_document_ids=scope.allowed_document_ids
    )
    if run is None:
        raise HTTPException(
            status_code=404,
            detail=errors.safe_error(errors.NOT_FOUND, "no review run with that id"),
        )
    from .. import main as main_mod  # main imports this module

    # Plan change 6 B: the pair for the one run a screen asked for; null with the switch off.
    pair = coverage_pair_mod.for_screen(connect(), review_run_id)
    # a general run carries its row's own fields too (method, engine, face, newer note), so the page draws the review it opened
    general = aim_review_runs_mod.face_fields(connect(), scope.allowed_document_ids, review_run_id) or {}
    from .. import readable_refs

    n = readable_refs.run_gate(scope, review_run_id)
    if n:  # rule 5, the run gate: the frame and counts only
        return readable_refs.gated_row({**main_mod._run_summary(run, scope), **general}, n)
    return {**main_mod._run_summary(run, scope), **general, "coverage_pair": pair}


def crs_row_fields(rows: list[dict], findings: list[dict]) -> dict[str, dict]:
    """{finding id: {crs_group, crs_order, crs_action, crs_priority,
    crs_priority_label}} from the CRS rows
    `crs_mapping.build_crs_rows` built: the group key of the row the finding
    lands on, the row's place (0 first) among the sheet's FINDING rows in
    the sheet's own order, and its action line. The rows are the file's, so
    the screen groups and orders exactly as the file does (spec b).

    A finding on NO row that would otherwise be a comment is {crs_note: True}:
    a standard's NEEDS_ENGINEER_REVIEW finding (the file counts it in its
    Review notes: unread page, page reader only, no datasheet field), or a
    finding `crs_mapping.crs_bucket` gives a row kind that the list-level
    rule left off (a datasheet check about a value a breach or blank row
    already raises). Read from the rows the file actually built, never from
    a second copy of the rules that decide it, so it stays true whichever
    rule moves a finding off the rows. Any other finding on no row (met, not
    applicable, rejected) is absent."""
    out: dict[str, dict] = {}
    order = 0
    for row in rows:
        group = row.get("crs_group")
        if not group:
            continue  # a row with no finding (standards check, carried forward)
        ids = row.get("finding_ids") or [row.get("finding_id")]
        for finding_id in ids:
            if finding_id:
                fields = {
                    "crs_group": group,
                    "crs_order": order,
                    "crs_action": row.get("crs_action"),
                }
                # Spec f: the row's rank, from the SAME build, so the screen's
                # rank word is the Priority column's. A row with no rank (a
                # server that sent none) leaves the fields out: never a guess.
                rank = row.get("priority")
                if rank is not None:
                    fields["crs_priority"] = rank
                    fields["crs_priority_label"] = (
                        crs_mapping_mod.priority_word(rank) or None
                    )
                out.setdefault(finding_id, fields)
        order += 1
    for f in findings:
        if (
            f.get("id")
            and f["id"] not in out
            and f.get("approval_status") != "rejected"
            and (
                (
                    not f.get("origin")
                    and f.get("compliance_status") == "NEEDS_ENGINEER_REVIEW"
                )
                or crs_mapping_mod.crs_bucket(f) is not None
                or f.get("crs_skip")
            )
        ):
            out[f["id"]] = {"crs_note": True}
    return out


def crs_fields(review_run_id: str, allowed) -> dict[str, dict] | None:
    """The run's findings through the ONE grouping the CRS file uses, over
    the same findings and context `main._crs_content` reads. None when it
    could not be computed (logged with the run id only): the summary then
    says `crs_grouping: false` and the screen shows one row per finding and
    says so - never a grouping of its own."""
    try:
        findings = comparison_mod.list_findings(
            review_run_id, allowed_document_ids=allowed
        )
        comparison_mod.attach_crs_context(findings)
        return crs_row_fields(
            crs_mapping_mod.build_crs_rows(findings, [], ""), findings
        )
    except Exception:  # the tiers still answer; the screen says grouping is missing
        logging.getLogger(__name__).warning(
            "run summary: CRS grouping for run %s not computed",
            review_run_id,
            exc_info=True,
        )
        return None


def _facts(
    review_run_id: str, outcome: dict, timed_out: list[int] | None
) -> review_tiers.RunFacts:
    """The run facts the screen's `runFactsOf` gathers from the same stored
    run (order 135: both read the reader record for time-outs)."""
    coverage = outcome.get("page_coverage") or {}
    library = (
        connect()
        .execute(
            "SELECT standard_document_id FROM review_applicable_standards"
            " WHERE review_run_id = ? AND included = 1",
            (review_run_id,),
        )
        .fetchall()
    )
    return review_tiers.RunFacts(
        # #1550: one meaning of "not read" (the reading's) with the page-read switch.
        **page_not_read.tier_pages(coverage),
        reader_timed_out_pages=frozenset(timed_out or []),
        missing_standards=tuple(
            m["identifier"]
            for m in outcome.get("missing_references") or []
            if m.get("identifier") and m.get("status") in (None, "MISSING_LOCALLY")
        ),
        library_standard_ids=frozenset(r["standard_document_id"] for r in library),
    )


def _stage_seconds(trace: dict | None) -> dict[str, float] | None:
    """Seconds per step of the stored trace; None when no trace was stored."""
    if trace is None:
        return None
    return {
        s["step"]: s["timing"]["seconds"]
        for s in trace.get("steps") or []
        if isinstance(s.get("timing"), dict) and s["timing"].get("seconds") is not None
    }


def _clauses_by_standard(coverage: dict) -> list[dict] | None:
    """The coverage ledger's states counted per standard, in first-seen order."""
    if not coverage.get("recorded"):
        return None
    out: dict[str | None, dict[str, int]] = {}
    for row in coverage["rows"]:
        counts = out.setdefault(row["standard_document_id"], {})
        counts[row["state"]] = counts.get(row["state"], 0) + 1
    return [{"standard_document_id": k, "counts": v} for k, v in out.items()]


class AiReviewRestoreRequest(BaseModel):
    undo: bool = Field(
        False,
        description="true takes an earlier restore back (the row is removed again)",
    )


class AiReviewRestoreResult(BaseModel):
    review_run_id: str
    proposal_id: str
    action: Literal["restore", "unrestore"]


@router.post(
    "/api/reviews/runs/{review_run_id}/ai-review/{proposal_id}/restore",
    response_model=AiReviewRestoreResult,
    responses={**schemas.ERRORS_401, **schemas.ERRORS_404},
)
def restore_ai_review_removal(
    review_run_id: str,
    proposal_id: str,
    body: AiReviewRestoreRequest,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """An engineer puts a row the AI review removed from the internal CRS back (or undoes that). Append-only and logged
    (who, when) in `crs_ai_review_override`; the removal record stays. 404 for a run the caller may not read or a proposal
    that is not an accepted removal of it; 401 without a named engineer."""
    from .. import ai_review_pass

    _require_identity_to_write(scope)
    if scope.user_id is None:
        raise HTTPException(
            status_code=401,
            detail=errors.safe_error(
                errors.UNAUTHENTICATED, "a restore must name the engineer who made it"
            ),
        )
    if submittal_review_mod.get_review_run(
        review_run_id, allowed_document_ids=scope.allowed_document_ids
    ) is None or not ai_review_pass.restore(
        review_run_id, proposal_id, scope.user_id, undo=body.undo
    ):
        raise HTTPException(
            status_code=404,
            detail=errors.safe_error(errors.NOT_FOUND, "no such removal in this run"),
        )
    logging.getLogger(__name__).info(
        "ai review: removal %s of run %s %s",
        proposal_id,
        review_run_id,
        "undone" if body.undo else "restored",
    )
    return {
        "review_run_id": review_run_id,
        "proposal_id": proposal_id,
        "action": "unrestore" if body.undo else "restore",
    }
