"""Routes of the general review's results page and file (order 14, piece C).

    GET /api/reviews/papers/{document_id}/general[?run_id=]                the stored general review, as the page draws it
    GET /api/reviews/papers/{document_id}/general/sheet/view[?same]   the SAME file as rows for the screen ("Open"; `sheet_view`)
    GET /api/reviews/papers/{document_id}/general/sheet[?run_id=][&copy=team|contractor|crs]   the Excel file; the contractor copy only after the
        engineer's sign-off (409 with the reason otherwise), and then the copy KEPT at the sign-off, byte for byte; `copy=crs` the client's
        seven-column comment sheet (`aim_review_client_crs`: a draft under the AI mark until the sign-off, then built from the signed
        decisions; 409 when its counts differ, and for a paper the COMPANY issued, which has the team file only)
    POST .../general/decision   accept / edit / reject one comment (append-only)
    POST .../general/accept-rest   accept every comment that has no decision yet
    POST .../general/signoff   the engineer signs the review off with their own choice of the review code; builds and keeps the contractor copy

The caller's scope is checked ONCE, by `require_document` (404, never 403: a paper the caller may not read is indistinguishable from
one that does not exist). A paper with no general review, or a `run_id` that is not a general run of THIS paper, is also 404. The
file is refused with 409 whenever the page, the database and the rows of the file differ (`aim_review_completeness`). `copy=contractor`
answers 409 with the reason (`aim_review_signoff`) until the review is signed off and again once a decision changed after it. The reads
serve earlier general runs whichever way the old-engine switch stands; the writes need a signed-in user who may read the paper.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import (
    access,
    aim_review_client_crs,
    aim_review_completeness,
    aim_review_decisions,
    aim_review_live,
    aim_review_one_finding,
    aim_review_pages,
    aim_review_signoff,
    aim_review_store,
    aim_review_view,
    crs_one,
    errors,
    schemas,
    sheet_view,
)
from ..api_utils import reject_unknown_params, require_document, require_named_user
from ..db import connect

router = APIRouter()

_SUPER_USER_ONLY = {
    403: {
        "model": schemas.ErrorEnvelope,
        "description": "Only a super user can sign this review for now",
    }
}

_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
NO_GENERAL_WORDS = "this paper has no general review"


class GeneralReviewOut(BaseModel):
    """The general review's page (`aim_review_view.served`): the contract keys typed, the additive keys passed through."""

    model_config = {"extra": "allow"}
    paper_document_id: str
    run_id: str
    method: str
    mark: str
    status: str
    comments: list[dict]
    points: list[dict]


class PageUnderstoodOut(BaseModel):
    """One page of `GET /api/reviews/runs/{run_id}/pages`."""

    page: int
    how: str
    why: str | None = None
    why_code: str | None = None
    part_not_read: str | None = None
    comments: int
    tags: int
    not_recorded_by_run: bool
    sentence: str


class PartNotReadOut(BaseModel):
    where: str
    why: str
    sentence: str


class PagesTotalsOut(BaseModel):
    pages: int
    read: int
    not_read: int
    read_by: dict[str, int]
    picture_part_not_read: int
    comments_on_pages: int
    comments_sent: int
    comments_without_page: int


class RunLiveOut(BaseModel):
    """The live centre's answer (`aim_review_live.build`): the contract keys typed, the rest passed through."""

    model_config = {"extra": "allow"}
    run_id: str
    status: str
    finished: bool
    paper: dict
    steps: list[dict]
    pages: list[dict]
    counts: dict


class RunPagesOut(BaseModel):
    """What the review understood of each page of its paper, and why not (`aim_review_pages.build`)."""

    run_id: str
    paper_document_id: str
    record: str
    record_words: str | None = None
    totals_are: str
    pages: list[PageUnderstoodOut]
    other_parts_not_read: list[PartNotReadOut]
    totals: PagesTotalsOut
    engine_local: bool


class AuditCheckOut(BaseModel):
    """One check of the review audit (`aim_review_audit`): PASS, FAIL, WARN, CANNOT CHECK or INFO, its plain words and evidence ids."""

    id: str
    group: str
    name: str
    status: Literal["PASS", "FAIL", "WARN", "CANNOT CHECK", "INFO"]
    words: str
    evidence: dict


class AuditFailOut(BaseModel):
    id: str
    name: str
    words: str


class RunAuditOut(BaseModel):
    """The standing review audit of one finished general review (`aim_review_audit.audit`)."""

    run_id: str
    paper_document_id: str
    status: str | None = None
    kind: str | None = None
    counts: dict[str, int]
    checks: list[AuditCheckOut]
    failing: list[AuditFailOut]
    withheld: int
    summary: str
    reader_part: str


def _not_found(document_id: str) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail=errors.safe_error(
            errors.NOT_FOUND, NO_GENERAL_WORDS, document_id=document_id
        ),
    )


def _paper_access(document_id: str, scope, run_id: str | None = None) -> str | None:
    """The read routes' access check: the paper's own (`require_document`), or, for a paper that was DELETED, its sealed run from
    the run's own record, served only when this request was granted it in full (`main.unreadable_book_gate`, `sealed_access`:
    an administrator or the signing engineer). Returns the run to show (the asked one, or the deleted paper's newest sealed run)."""
    from .. import sealed_access

    conn = connect()
    gone = sealed_access.deleted_paper_runs(conn, document_id)
    if not gone:
        require_document(document_id, scope)
        return run_id
    chosen = run_id if run_id in gone else (None if run_id else gone[0])
    if chosen is None or sealed_access.closed(conn, chosen):
        raise _not_found(document_id)
    return chosen


def _not_finished(exc: aim_review_view.NotFinished) -> HTTPException:
    return HTTPException(
        status_code=409, detail=errors.safe_error(errors.CRS_NOT_FINISHED, str(exc))
    )


@router.get(
    "/api/reviews/papers/{document_id}/general",
    response_model=GeneralReviewOut,
    responses={**schemas.ERRORS_404},
)
def general_review(
    document_id: str,
    request: Request,
    run_id: str | None = None,
    scope: access.AccessScope = Depends(access.current_scope),
):
    reject_unknown_params(request, {"run_id"})
    run_id = _paper_access(document_id, scope, run_id)
    try:
        view = aim_review_view.served(connect(), document_id, scope, run_id)
    except aim_review_view.NotFinished as exc:
        raise _not_finished(exc) from exc
    if view is None:
        raise _not_found(document_id)
    if not scope.is_admin:  # quality scores are for administrators (owner, 7 Dec 2026): decided here, whatever the screen draws
        view["measured"] = None
    from .. import readable_refs

    if line := readable_refs.other_reviews_line(scope, document_id, [view.get("run_id")]):
        view["other_reviews_not_shown"] = line  # rule 5: the paper's other reviews the gate keeps from this reader
    return view


@router.get(
    "/api/reviews/runs/{run_id}/live",
    response_model=RunLiveOut,
    responses={**schemas.ERRORS_404},
)
def review_live(
    run_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The live review centre: what a general review has stored so far, in ANY state (read-only; the run's own access: a run whose
    paper the caller may not read is 404, the same as a run that does not exist). Nothing is simulated (`aim_review_live`)."""
    reject_unknown_params(request, set())
    conn = connect()
    run = aim_review_store.run(conn, run_id)
    if run is None or not aim_review_store.is_general(conn, run_id):
        raise _not_found(run_id)
    _paper_access(run["paper_document_id"], scope, run_id)
    return aim_review_live.build(conn, run, scope)


@router.get(
    "/api/reviews/runs/{run_id}/pages",
    response_model=RunPagesOut,
    responses={**schemas.ERRORS_404, **schemas.ERRORS_409},
)
def review_pages(
    run_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Page by page: what this general review understood of its paper, what it did not, and why (read-only; the run's own access:
    a run whose paper the caller may not read is 404, the same as a run that does not exist)."""
    reject_unknown_params(request, set())
    conn = connect()
    run = aim_review_store.run(conn, run_id)
    if run is None or not aim_review_store.is_general(conn, run_id):
        raise _not_found(run_id)
    _paper_access(run["paper_document_id"], scope, run_id)
    try:
        return aim_review_pages.build(conn, run, scope)
    except aim_review_view.NotFinished as exc:
        raise _not_finished(exc) from exc


@router.get(
    "/api/reviews/runs/{run_id}/audit",
    response_model=RunAuditOut,
    responses={**schemas.ERRORS_404, **schemas.ERRORS_409},
)
def review_audit_route(
    run_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The standing review audit of one finished general review (`aim_review_audit`, read-only): each check PASS / FAIL / WARN / CANNOT
    CHECK / INFO with its evidence ids. The run's own access (a run whose paper the caller may not read is 404, like one that does
    not exist; a run resting on a rule book the caller may not open is gated by its path, `main.unreadable_book_gate`); a held
    document the caller may not open is counted, never named."""
    from .. import aim_review_audit

    reject_unknown_params(request, set())
    conn = connect()
    run = aim_review_store.run(conn, run_id)
    if run is None or not aim_review_store.is_general(conn, run_id):
        raise _not_found(run_id)
    _paper_access(run["paper_document_id"], scope, run_id)
    try:
        return aim_review_audit.audit(conn, run, scope)
    except aim_review_view.NotFinished as exc:
        raise _not_finished(exc) from exc


@router.get(
    "/api/reviews/papers/{document_id}/general/sheet",
    response_class=Response,
    responses={
        200: {"content": {_XLSX: {}}, "description": "The general review's file"},
        **_SUPER_USER_ONLY,
        **schemas.ERRORS_404,
    },
)
def general_sheet(
    document_id: str,
    request: Request,
    run_id: str | None = None,
    copy: Literal["team", "contractor", "crs"] = "team",
    rough_draft_ok: bool = False,
    scope: access.AccessScope = Depends(access.current_scope),
):
    reject_unknown_params(request, {"run_id", "copy", "rough_draft_ok"})
    data, name = sheet_file(document_id, run_id, copy, rough_draft_ok, scope)
    return Response(
        content=data,
        media_type=_XLSX,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


class SheetViewOut(BaseModel):
    """The SAME file as `general/sheet`, as rows for the screen (`sheet_view.view_of`)."""

    filename: str
    # "copy" on the wire, as the download's parameter
    which_copy: str = Field(alias="copy")
    statement: str | None = None
    sheets: list[dict]


@router.get(
    "/api/reviews/papers/{document_id}/general/sheet/view",
    response_model=SheetViewOut,
    responses={**_SUPER_USER_ONLY, **schemas.ERRORS_404},
)
def general_sheet_view(
    document_id: str,
    request: Request,
    response: Response,
    run_id: str | None = None,
    copy: Literal["team", "contractor", "crs"] = "team",
    rough_draft_ok: bool = False,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The "Open" beside each download (owner, 17 Dec 2026): the bytes come from `sheet_file`, the download's own function (same access
    check, same completeness 409, same contractor and rough-draft rules); the rows are read back from them. No cell is logged."""
    reject_unknown_params(request, {"run_id", "copy", "rough_draft_ok"})
    data, name = sheet_file(document_id, run_id, copy, rough_draft_ok, scope)
    response.headers["Cache-Control"] = "private, no-store"  # the sheet quotes the paper, like the file itself
    return sheet_view.view_of(data, name, copy)


def sheet_file(
    document_id: str,
    run_id: str | None,
    copy: str,
    rough_draft_ok: bool,
    scope: access.AccessScope,
) -> tuple[bytes, str]:
    """THE one way to a general review's file: (its bytes, its download name), or the refusal the download gives. The download and
    the in-app view both call this, so the screen can never show a copy the download would refuse."""
    run_id = _paper_access(document_id, scope, run_id)
    run = aim_review_view.resolve(connect(), document_id, run_id)
    if run is None:
        raise _not_found(document_id)
    if copy == "contractor":
        _require_super_user(scope)
    if (
        copy == "contractor"
    ):  # only after the engineer's sign-off, and only the copy kept at it (byte for byte)
        conn = connect()
        try:
            data = aim_review_signoff.issued_copy(
                conn, run, aim_review_view.build(conn, run, scope)
            )
        except (aim_review_signoff.Refused, aim_review_view.NotFinished) as exc:
            raise HTTPException(
                status_code=409,
                detail=errors.safe_error(errors.CRS_NOT_FINISHED, str(exc)),
            ) from exc
        stem = crs_one.paper_file_stem(_stem(document_id))
        return data, f"contractor-copy-{stem}.xlsx" if stem else "contractor-copy.xlsx"
    if not rough_draft_ok:  # a local rough draft's file needs the engineer's explicit OK first (lead-5, 27 Nov 2026)
        _refuse_unconfirmed_rough_draft(run, scope)
    if copy == "crs":
        return _client_crs(document_id, run, scope)
    try:  # THE HARD RULE: page, database and file rows agree, or the file is refused with the sentence
        data = aim_review_completeness.file_or_refuse(run["run_id"], scope)
    except LookupError as exc:  # never a 500: a run this scope may not read is not found
        raise _not_found(document_id) from exc
    except aim_review_view.NotFinished as exc:
        raise _not_finished(exc) from exc
    except aim_review_completeness.Incomplete as exc:
        # the sentence is made of counts, numbers and pages (no document text): given whole, not cut at the error helper's limit
        detail = {**errors.safe_error(errors.CRS_NOT_FINISHED, ""), "message": str(exc)}
        raise HTTPException(status_code=409, detail=detail) from exc
    stem = crs_one.paper_file_stem(_stem(document_id))
    return data, f"general-review-{stem}.xlsx" if stem else "general-review.xlsx"


def _client_crs(document_id: str, run: dict, scope) -> tuple[bytes, str]:
    """The client's seven-column comment sheet (`aim_review_client_crs`): 409 with the sentence when its counts or the team file's
    differ, and for a paper the COMPANY issued (the team file only)."""
    conn = connect()
    try:
        data = aim_review_client_crs.file_or_refuse(
            conn, run, aim_review_view.build(conn, run, scope)
        )
    except aim_review_view.NotFinished as exc:
        raise _not_finished(exc) from exc
    except (
        aim_review_client_crs.InternalOnly,
        aim_review_completeness.Incomplete,
    ) as exc:
        # the sentence is made of counts and numbers, or the company's name (no document text): given whole
        detail = {**errors.safe_error(errors.CRS_NOT_FINISHED, ""), "message": str(exc)}
        raise HTTPException(status_code=409, detail=detail) from exc
    stem = crs_one.paper_file_stem(_stem(document_id))
    return data, f"client-crs-{stem}.xlsx" if stem else "client-crs.xlsx"


ROUGH_DRAFT_CONFIRM = (
    "This review is a rough draft by the AI on this computer (earlier version), not scored as reliable. Confirm that you will check every "
    "comment, then download it."
)


def _refuse_unconfirmed_rough_draft(run: dict, scope) -> None:
    """A review made on the local model (`aim_review_signoff.rough_draft`) that no engineer has signed: its team file is given
    only with `rough_draft_ok` (the page asks first), so a rough draft never leaves as if it were a finished review. A signed
    review is the engineer's: no question. 409 `confirm_required` with the sentence; nothing is written."""
    conn = connect()
    try:
        view = aim_review_view.build(conn, run, scope)
    except aim_review_view.NotFinished:
        return  # the completeness step answers a run that has not finished, in its own words
    if (
        not aim_review_signoff.rough_draft(view)
        or aim_review_signoff.latest(conn, run["run_id"]) is not None
    ):
        return
    raise HTTPException(
        status_code=409,
        detail={
            **errors.safe_error(errors.CONFIRM_REQUIRED, ""),
            "message": ROUGH_DRAFT_CONFIRM,
        },
    )


def _stem(document_id: str) -> str:
    """The paper's file stem for the download's name, from the database."""
    from pathlib import Path

    row = (
        connect()
        .execute("SELECT filename FROM documents WHERE id = ?", (document_id,))
        .fetchone()
    )
    return Path(str(row["filename"] or "")).stem if row else ""


class CommentDecisionIn(BaseModel):
    """One decision on one comment. The caller's identity and the time are the server's, never the body's."""

    run_id: str | None = None
    comment: int = Field(
        ..., ge=1, description="the comment's number on the page (`n`)"
    )
    part: Literal["comment", "confirmation"] = "comment"
    state: Literal["accept", "edit", "reject"]
    text: str | None = Field(None, max_length=aim_review_decisions.MAX_TEXT)
    reason: str | None = Field(None, max_length=300)


class CommentDecisionOut(BaseModel):
    """The comment's latest decision, as the page draws it (`aim_review_decisions.attach`)."""

    run_id: str
    comment: int
    part: Literal["comment", "confirmation"]
    decision: dict


@router.post(
    "/api/reviews/papers/{document_id}/general/decision",
    response_model=CommentDecisionOut,
    responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422},
)
def decide_comment(
    document_id: str,
    body: CommentDecisionIn,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Accept, edit or reject one comment of a general review. Only a signed-in user who may read the paper (404 otherwise, like every
    route here); append-only: the answer is the comment's latest decision. No sign-off or contractor copy comes from this."""
    reject_unknown_params(request, set())
    actor = require_named_user(scope, "a decision must name the engineer who made it")
    require_document(document_id, scope)
    conn = connect()
    run = aim_review_view.resolve(conn, document_id, body.run_id)
    if run is None:
        raise _not_found(document_id)
    try:
        view = aim_review_view.build(conn, run, scope)
    except aim_review_view.NotFinished as exc:
        raise _not_finished(exc) from exc
    group = (
        view["comments"] if body.part == "comment" else view.get("confirmations") or []
    )
    comment = next((c for c in group if c["n"] == body.comment), None)
    if comment is None:
        raise HTTPException(
            status_code=404,
            detail=errors.safe_error(
                errors.NOT_FOUND,
                "no such comment in this review",
                document_id=document_id,
            ),
        )
    try:
        with conn:
            aim_review_decisions.record(
                conn, run["run_id"], document_id, comment, body.part, body.state,
                actor=actor, text=body.text, reason=body.reason,
            )  # fmt: skip
    except aim_review_decisions.Refused as exc:
        raise HTTPException(
            status_code=422,
            detail=errors.safe_error(errors.INVALID_PARAMETER, str(exc)),
        ) from exc
    aim_review_decisions.attach(
        conn,
        run["run_id"],
        [comment] if body.part == "comment" else [],
        [comment] if body.part == "confirmation" else [],
    )
    # a card of blanks: its edit label in the answer, as soon as the edit is saved
    if body.part == "comment":
        aim_review_one_finding.edit_marks([comment])
    return {
        "run_id": run["run_id"],
        "comment": comment["n"],
        "part": body.part,
        "decision": comment["decision"],
    }


class SignoffIn(BaseModel):
    run_id: str | None = None
    review_code: str = Field(
        ...,
        min_length=1,
        max_length=80,
        description="the engineer's own choice of one of the configured codes",
    )
    statement: str | None = Field(None, max_length=300)


class RunIn(BaseModel):
    run_id: str | None = None


def _require_super_user(scope: access.AccessScope) -> None:
    """The sign-off and the contractor copy: the admin capability AND may-read (checked before this), until the owner names engineer
    accounts. A plain 403 with a sentence: the route is the same for every reader, so it reveals nothing."""
    if not scope.is_admin:
        raise HTTPException(
            status_code=403,
            detail=errors.safe_error(
                errors.SUPER_USER_ONLY, aim_review_signoff.SUPER_USER_WORDS
            ),
        )


def _signing_context(
    document_id: str,
    run_id: str | None,
    request: Request,
    scope: access.AccessScope,
    *,
    sign: bool = False,
):
    """The caller's user id (a signed-in user who may read the paper), the connection, the run and its view; 404/409 as the other routes."""
    reject_unknown_params(request, set())
    actor = require_named_user(scope, "a sign-off must name the engineer who signs")
    require_document(document_id, scope)
    if sign:
        _require_super_user(scope)
    conn = connect()
    run = aim_review_view.resolve(conn, document_id, run_id)
    if run is None:
        raise _not_found(document_id)
    try:
        return actor, conn, run, aim_review_view.build(conn, run, scope)
    except aim_review_view.NotFinished as exc:
        raise _not_finished(exc) from exc


class AcceptRestOut(BaseModel):
    run_id: str
    accepted: int
    signoff: str


class SignoffOut(BaseModel):
    run_id: str
    signoff: dict


@router.post(
    "/api/reviews/papers/{document_id}/general/accept-rest",
    response_model=AcceptRestOut,
    responses={
        **schemas.ERRORS_401,
        **_SUPER_USER_ONLY,
        **schemas.ERRORS_404,
        **schemas.ERRORS_409,
    },
)
def accept_rest(
    document_id: str,
    body: RunIn,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Accept every comment and confirmation that has no decision yet, each as its own (append-only) decision. It decides every open
    comment at once, so it is the sign-off's right (a super user and may-read), not a single decision's."""
    actor, conn, run, view = _signing_context(
        document_id, body.run_id, request, scope, sign=True
    )
    try:
        n = aim_review_signoff.accept_rest(conn, run, view, actor)
    except (
        aim_review_signoff.Refused
    ) as exc:  # a rough draft from the local model: decided one by one
        detail = {
            **errors.safe_error(errors.CRS_NOT_FINISHED, str(exc)),
            "message": str(exc),
            "blockers": exc.blockers,
        }
        raise HTTPException(status_code=409, detail=detail) from exc
    return {
        "run_id": run["run_id"],
        "accepted": n,
        "signoff": aim_review_signoff.status(
            conn, run, aim_review_view.build(conn, run, scope)
        )["state"],
    }


@router.post(
    "/api/reviews/papers/{document_id}/general/signoff",
    response_model=SignoffOut,
    responses={
        **schemas.ERRORS_401,
        **_SUPER_USER_ONLY,
        **schemas.ERRORS_404,
        **schemas.ERRORS_409,
    },
)
def sign_off(
    document_id: str,
    body: SignoffIn,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The engineer signs the review off (their own choice of the review code); the contractor copy is built and kept with it. 409 names
    each comment that stands in the way; nothing is written then."""
    actor, conn, run, view = _signing_context(
        document_id, body.run_id, request, scope, sign=True
    )
    try:
        status = aim_review_signoff.sign(
            conn, run, view, actor, body.review_code, body.statement
        )
    except aim_review_signoff.Refused as exc:
        detail = {
            **errors.safe_error(errors.CRS_NOT_FINISHED, str(exc)),
            "message": str(exc),
            "blockers": exc.blockers,
        }
        raise HTTPException(status_code=409, detail=detail) from exc
    return {"run_id": run["run_id"], "signoff": status}
