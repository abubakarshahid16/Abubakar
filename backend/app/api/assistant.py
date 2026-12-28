"""What the in-app assistant shows before anyone asks (owner, 24 Dec 2026).

    GET /api/assistant/brief?page=    {on, figures, first, first_why, first_ask, also, changes, asks, note, boundary, here}
    GET /api/assistant/findings       {findings, boundary}: what the questions tell the business (`assistant_findings`)
    GET /api/assistant/queries/{id}   the open query: what it asks, where it stands, what is missing (`chat_queries.explain`)
All three are worked out by code, use no AI and only read.
    GET, POST /api/assistant/today    Claude's newest answer to "what should I decide today", and one press to ask it again (`assistant_today`)
    GET /api/assistant/first          which matter comes first, for the Dashboard and the assistant alike (`first_matter`)

The figures are Chat's own answers to the questions they open (`chat_queries.brief`), over the queries the caller may see.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import (
    access,
    assistant_findings,
    assistant_opening,
    assistant_today,
    chat_queries,
    chat_quick,
    first_matter,
    schemas,
    technical_queries,
)
from ..api_utils import _require_identity_to_write, reject_unknown_params

log = logging.getLogger(__name__)
router = APIRouter()


def _tables() -> None:
    """With the queries switched on, their tables are there also on a database the start-up step never saw; off, nothing is shown."""
    if technical_queries.enabled():
        technical_queries.ensure_ready()


def _part(read: Callable[[], dict | None]) -> dict | None:
    """One part of the opening; a fault in it never takes the greeting and what is overdue away with it."""
    try:
        return read()
    except Exception as exc:  # noqa: BLE001 - the panel then opens without this part
        log.warning("assistant: a part of the opening was not read (%s)", type(exc).__name__)
        return None


class AssistantFigure(BaseModel):
    key: str
    name: str
    count: int
    #: "5 TQs, 2 CFCs"
    detail: str
    #: the question that lists what is counted
    ask: str


class AssistantPoint(BaseModel):
    text: str
    #: the page that shows it
    to: str | None = None


class AssistantHere(BaseModel):
    title: str
    head: str
    points: list[AssistantPoint] = []


class AssistantStep(BaseModel):
    text: str
    ask: str
    #: past its date
    late: bool = False


class AssistantBriefOut(BaseModel):
    #: False: the app keeps no technical queries, so there is nothing to show
    on: bool
    figures: list[AssistantFigure] = []
    first: str | None = None
    first_ask: str | None = None
    note: str | None = None
    boundary: str | None = None
    #: why this comes first (`assistant_opening`)
    first_why: str | None = None
    first_late: bool = True
    #: the first step is one matter (`first_matter`), not a count: its button says so
    first_one: bool = False
    #: what waits next, in one line each
    also: list[AssistantStep] = []
    #: what is new since `since`; []: nothing; None: the time of the last visit is not known
    changes: list[str] | None = None
    #: questions that fit the page and the records of now
    asks: list[str] = []
    #: what stands on the page the person is on, or in the paper they have open (`chat_quick.beside`, `assistant_opening.paper`)
    here: AssistantHere | None = None


@router.get("/api/assistant/brief", response_model=AssistantBriefOut, responses={**schemas.ERRORS_401})
def assistant_brief(request: Request, page: str | None = None, paper: str | None = None, since: str | None = None, scope: access.AccessScope = Depends(access.current_scope)):
    """`since`: when this person last looked, as their browser remembers it."""
    _require_identity_to_write(scope)  # signed in: the same 401 as everywhere
    reject_unknown_params(request, {"page", "paper", "since"})
    if not technical_queries.enabled():
        return {"on": False}
    _tables()
    readable = None if scope.unrestricted else scope.readable_with_attachments
    rows = chat_queries._rows(scope.user_id, scope.is_admin, readable)
    found = chat_queries.brief(user_id=scope.user_id, is_admin=scope.is_admin, readable=readable, every=rows)
    first = _part(lambda: assistant_opening.opening(rows, scope, page, since, found["figures"])) or {}
    here = _part(lambda: assistant_opening.paper(paper, scope) if paper else chat_quick.beside(page, scope))
    return {"on": True, **found, **first, "here": here}


class AssistantQueryLink(BaseModel):
    id: str
    ref: str
    title: str


class AssistantFinding(BaseModel):
    key: str
    title: str
    means: str
    decide: str
    #: the question that lists all of them; None: only the queries named here
    ask: str | None = None
    queries: list[AssistantQueryLink] = []
    more: int = 0


class AssistantFindingsOut(BaseModel):
    findings: list[AssistantFinding] = []
    boundary: str | None = None


@router.get("/api/assistant/findings", response_model=AssistantFindingsOut, responses={**schemas.ERRORS_401})
def assistant_findings_route(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    """What the contractors' questions tell the business: counted by code, over the queries the caller may see."""
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    _tables()
    return assistant_findings.findings(user_id=scope.user_id, is_admin=scope.is_admin, readable=None if scope.unrestricted else scope.readable_with_attachments) or {}


class AssistantQueryOut(BaseModel):
    """One query as the person beside it needs it: what it asks, where it stands, what is missing."""

    id: str
    ref: str
    title: str
    status: str
    deadline: str | None = None
    late: bool = False
    asks: str | None = None
    reply: str | None = None
    #: the reply shown is longer than what is given here
    reply_cut: bool = False
    asks_cut: bool = False
    missing: list[str] = []
    next: str


@router.get("/api/assistant/queries/{query_id}", response_model=AssistantQueryOut, responses={**schemas.ERRORS_401})
def assistant_query(query_id: str, request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    """The open query explained from its own record, hidden parts left out exactly as its page leaves them out (`_safe_item`)."""
    from .technical_queries import _safe_item, _visible

    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    technical_queries.ensure_ready()  # switched off: 404, as on the query's own page
    item = technical_queries.get(query_id, *_visible(scope))
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    found = chat_queries.explain(_safe_item(item, scope), user_id=scope.user_id, is_admin=scope.is_admin,
                                 readable=None if scope.unrestricted else scope.readable_with_attachments)  # fmt: skip
    if found is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return found


class AssistantQueryRef(BaseModel):
    id: str
    ref: str
    status: str | None = None
    #: what it is about, in words
    about: str | None = None
    #: the card is about a letter, and nothing but a draft of ours connects this question with it
    beside: bool = False


class AssistantTodayPaper(BaseModel):
    document_id: str
    name: str
    page: int | None = None
    #: the words found on that page, which it is opened at
    quote: str | None = None


class AssistantTodayLetter(BaseModel):
    letter: str
    #: its short number as it is written: "L-00012", ours "L-0009-31"
    ref: str
    ours: bool = False
    #: False: its words name it nowhere, it is only quoted
    named: bool = True
    #: the card quotes it: only then does the card rest on it
    quoted: bool = True


class AssistantTodayCard(BaseModel):
    title: str
    text: str | None = None
    tone: str
    questions: list[AssistantQueryRef] = []
    #: False: no contract, standard or contractor text is quoted for it
    proven: bool = False
    #: a date or a mark in a few words; for the money question, who acts
    tag: str | None = None
    #: what is at stake and the next step, one line each, where the question asked for them; the text is then the reason behind them
    short: str | None = None
    do: str | None = None
    #: what it is about for KJO: lose | save | delay | right; None in a reading made before 25 Dec 2026, 21:00
    side: str | None = None
    #: what KJO can save or claim in the same matter
    save: str | None = None
    #: the amount it is about, as a paper prints it; None: none is proven
    sum: str | None = None
    #: the pages its quoted words were found on
    papers: list[AssistantTodayPaper] = []
    #: the letters it is about, the contractor's first (`card_letters`)
    letters: list[AssistantTodayLetter] = []
    #: the questions it speaks of that KJO has answered already
    answered: list[str] = []


class AssistantTodayDecision(BaseModel):
    what: str | None = None
    who: str | None = None
    #: the day it is needed by, why this step first, and what follows it (a reading made before 25 Dec 2026 has none)
    by: str | None = None
    why: str | None = None
    then: str | None = None


class AssistantTodayOut(BaseModel):
    #: only who may see every contractor question may start or see it
    allowed: bool
    #: none | running | ready | failed
    state: str
    made_at: str | None = None
    headline: str | None = None
    cards: list[AssistantTodayCard] = []
    against: str | None = None
    decide: AssistantTodayDecision | None = None
    limits: str | None = None
    #: cards left out because a question in them changed since
    dropped: int = 0
    note: str | None = None
    #: the app looked again by itself at this time and found nothing new
    looked_at: str | None = None
    #: what went wrong since the reading that is shown: that one stands with its own time
    trouble: str | None = None


@router.get("/api/assistant/today", response_model=AssistantTodayOut, responses={**schemas.ERRORS_401})
def assistant_today_shown(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    _tables()
    return assistant_today.shown(scope)


class AssistantFirstOut(BaseModel):
    """The matter that comes first (`first_matter`): the card of one of the two readings, by its place and title. All None: nothing is proven."""

    of: Literal["day", "money"] | None = None
    index: int | None = None
    title: str | None = None


@router.get("/api/assistant/first", response_model=AssistantFirstOut, responses={**schemas.ERRORS_401})
def assistant_first(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    _tables()
    return first_matter.now(scope) or {}


@router.post("/api/assistant/today", response_model=AssistantTodayOut, responses={**schemas.ERRORS_401})
def assistant_today_asked(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    """One press: asks it once for the whole app; while it is being answered a second press starts nothing."""
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    _tables()
    if not assistant_today.allowed(scope):
        raise HTTPException(status_code=403, detail="only a person who may see every contractor question can ask this")
    assistant_today.start(scope)
    return assistant_today.shown(scope)
