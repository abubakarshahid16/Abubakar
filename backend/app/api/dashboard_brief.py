"""The Dashboard's brief (`dashboard_brief.brief`): one read-only answer over what the caller may open."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import access, dashboard_brief, dashboard_insight, schemas
from ..api_utils import reject_unknown_params
from .register import NeedOut

router = APIRouter()


class BriefQueryOut(BaseModel):
    id: str
    ref: str | None = None
    kind: str | None = None
    #: The three the TQ and CFC page words a row's subject from.
    subject: str
    title_short: str | None = None
    about: str | None = None
    deadline: str | None = None
    #: Below 0: that many days past its deadline.
    days_left: int | None = None
    #: Where the reply stands, in the inbox's own words.
    status: str
    next_action: str


class LateQueriesOut(BaseModel):
    count: int
    rows: list[BriefQueryOut]


class WaitingRepliesOut(BaseModel):
    count: int
    by_kind: dict[str, int]
    #: The few to read first; `count` says how many there are.
    rows: list[BriefQueryOut]


class DueDayOut(BaseModel):
    day: str
    queries: list[BriefQueryOut]


class BriefWeekOut(BaseModel):
    #: A Sunday: the week runs to the Saturday after it.
    model_config = {"populate_by_name": True}
    first_day: str = Field(alias="from")
    received: int
    approved: int
    #: Approved here, or answered by a reply on record with its day; the first of the two.
    answered: int = 0


class RecordedOut(BaseModel):
    count: int = 0
    not_held: int = 0


class BriefQueriesOut(BaseModel):
    #: Queries an answer is still owed on.
    open: int
    #: Of `open`: how many have a deadline nobody doubts. "Late" can only be said of these.
    dated: int
    undated: int
    late: LateQueriesOut
    waiting: WaitingRepliesOut
    #: Approved by an engineer, not sent yet.
    approved: LateQueriesOut
    #: A reply is recorded outside the app: a person looks at it and closes the question. Not in any other figure here.
    recorded: RecordedOut = Field(default_factory=RecordedOut)
    #: Records made to try the app, left out of every figure.
    tests: int = 0
    due: list[DueDayOut]
    due_later: int
    weeks: list[BriefWeekOut]


class BriefKindOut(BaseModel):
    id: str
    label: str
    total: int
    ready: int
    reading: int
    not_searchable: int


class AddedDayOut(BaseModel):
    day: str
    count: int


class SharedNumberOut(BaseModel):
    document_id: str
    number: str
    title: str
    files: int


class UnsearchableOut(BaseModel):
    document_id: str
    name: str
    number: str | None = None
    why: str


class BriefDocumentsOut(BaseModel):
    total: int
    ready: int
    reading: int
    not_searchable: int
    kinds: list[BriefKindOut]
    added: list[AddedDayOut]
    needs: list[NeedOut]
    same_number: list[SharedNumberOut]
    unsearchable: list[UnsearchableOut]
    boundary: str


class ChangeOut(BaseModel):
    at: str
    what: str
    count: int | None = None
    ref: str | None = None
    query_id: str | None = None


class WorkStagesOut(BaseModel):
    app: int
    engineer: int
    send: int
    #: A reply is recorded outside the app; a person has to look at it and close the question.
    record: int = 0
    done: int


class WorkItemOut(BaseModel):
    id: str
    name: str
    text: str | None = None
    stage: str
    days_left: int | None = None
    #: A question: the day its mail came; null when it was opened from a paper loaded into the app.
    came: str | None = None
    #: A question: the same line the lists of queries carry, so its subject reads the same everywhere.
    query: BriefQueryOut | None = None
    #: A reviewed paper: the day of each step it has passed (null: not yet).
    document_id: str | None = None
    reviewed_run: bool = False
    added: str | None = None
    reviewed: str | None = None
    signed: str | None = None
    comments: int | None = None
    apart: str | None = None


class WorkSoonOut(BaseModel):
    app: int
    engineer: int
    send: int
    first: str


class WorkKindOut(BaseModel):
    id: str
    label: str
    one: str
    many: str
    sign: str
    total: int
    #: null: the app records no steps for this kind (a letter), so it cannot say that one waits.
    stages: WorkStagesOut | None = None
    late: int
    late_to_send: int
    dated: int
    stopped: int
    #: Of the late ones: COMPANY's text stands in the form, unsigned; of those with a reply on record: the app does not hold it.
    late_with_text: int = 0
    record_not_held: int = 0
    #: Of those that wait for an engineer: the same paper already waits as a submittal or a review.
    twice: int = 0
    #: Due in the next seven days (null: nothing).
    soon: WorkSoonOut | None = None
    #: The day the longest waiting one came or was reviewed; `not_timed`: open ones whose day the app does not know.
    since: str | None = None
    not_timed: int = 0
    #: Letters, as their own page counts them (null: it holds none yet): how many still need a reply, and how many of the open ones are late.
    answer_wanted: int | None = None
    answer_late: int = 0
    #: Letters whose reply is written and not sent (the contractor still waits), and how many of them are past their date.
    answer_written: int = 0
    answer_written_late: int = 0
    #: Days left of every open one with a date, the longest late first (below 0: that many days late).
    days: list[int] = []
    page: str
    search: str | None = None
    items: list[WorkItemOut]


class WorkWeekOut(BaseModel):
    model_config = {"populate_by_name": True}
    first_day: str = Field(alias="from")
    counts: dict[str, int]


class WorkOut(BaseModel):
    kinds: list[WorkKindOut]
    weeks: list[WorkWeekOut]


class DashboardBriefOut(BaseModel):
    as_of: str
    today: str
    #: null: technical queries are switched off on this computer.
    queries: BriefQueriesOut | None = None
    documents: BriefDocumentsOut
    changes: list[ChangeOut]
    work: WorkOut


@router.get(
    "/api/dashboard/brief",
    response_model=DashboardBriefOut,
    responses=schemas.ERRORS_422,
)
def get_dashboard_brief(
    request: Request, scope: access.AccessScope = Depends(access.current_scope)
) -> dict:
    """What needs a person, by when, how far the reading is and what changed: each count is the number of rows its own page lists."""
    reject_unknown_params(request, set())
    return dashboard_brief.brief(scope)


class NamingQueryOut(BaseModel):
    id: str
    ref: str | None = None
    kind: str | None = None


class NamedStandardOut(BaseModel):
    standard: str
    queries: list[NamingQueryOut]
    #: Whether the app holds a copy of it. null: this person may not open every paper, so the page does not say.
    held: bool | None = None


class NamedStandardsOut(BaseModel):
    rows: list[NamedStandardOut]
    #: How many open questions name a standard at all, of how many with a form the app could read; `unread`: those with none.
    naming: int
    of: int
    unread: int = 0
    #: Questions with a paper this person may not open: not read.
    closed: int = 0


class DashboardInsightOut(BaseModel):
    #: {kind of work, as the brief's `work.kinds` names it: the person named for it}
    people: dict[str, str]
    #: null: technical queries are switched off.
    standards: NamedStandardsOut | None = None
    #: Whether this person may name somebody.
    may_name: bool
    #: For who may name somebody: the people with an active account, to choose from.
    accounts: list[str] = []


class PersonIn(BaseModel):
    model_config = {"extra": "forbid"}
    kind: str = Field(min_length=1, max_length=80)
    #: Empty takes the name away.
    name: str = Field(max_length=200)


@router.get("/api/dashboard/insight", response_model=DashboardInsightOut, responses=schemas.ERRORS_422)
def get_dashboard_insight(request: Request, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """Who is named for each kind of work, and the standards the open questions name most often."""
    reject_unknown_params(request, set())
    return dashboard_insight.insight(scope)


@router.put("/api/dashboard/people", response_model=DashboardInsightOut, responses=schemas.ERRORS_422)
def put_dashboard_person(body: PersonIn, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """An administrator names the person for one kind of work. A label only: it changes nobody's access."""
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail="an administrator is required")
    try:
        dashboard_insight.set_name(body.kind, body.name, scope.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return dashboard_insight.insight(scope)
