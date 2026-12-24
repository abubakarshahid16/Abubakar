"""The Dashboard's brief (`dashboard_brief.brief`): one read-only answer over what the caller may open."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .. import access, dashboard_brief, schemas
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


class BriefDocumentsOut(BaseModel):
    total: int
    ready: int
    reading: int
    not_searchable: int
    kinds: list[BriefKindOut]
    added: list[AddedDayOut]
    needs: list[NeedOut]
    same_number: list[SharedNumberOut]
    boundary: str


class ChangeOut(BaseModel):
    at: str
    what: str
    count: int | None = None
    ref: str | None = None
    query_id: str | None = None


class DashboardBriefOut(BaseModel):
    as_of: str
    today: str
    #: null: technical queries are switched off on this computer.
    queries: BriefQueriesOut | None = None
    documents: BriefDocumentsOut
    changes: list[ChangeOut]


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
