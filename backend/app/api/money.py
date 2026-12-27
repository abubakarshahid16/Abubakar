"""Money and risk on the Dashboard (owner, 25 Dec 2026).

    GET  /api/money   what the contract gives COMPANY, each term proven on its page (`money_terms`), and Claude's newest reading of the
                      questions and letters for money. No AI runs; it only reads.
    POST /api/money   one press asks Claude for a new reading; while one is being written a second press starts nothing.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import access, assistant_today, money_terms, schemas
from ..api_utils import _require_identity_to_write, reject_unknown_params
from ..technical_query_inbox import today
from .assistant import AssistantTodayOut, _tables

router = APIRouter()


class MoneyPage(BaseModel):
    document_id: str
    name: str
    page: int
    #: empty when its number does not stand near the words
    clause: str
    #: the contract's own words, which the page is opened at
    quote: str


class MoneyMeans(BaseModel):
    """What a term means for a manager, one plain sentence or two each; every passage it rests on was found on its page."""

    happens: str | None = None
    for_us: str | None = None
    do: str | None = None
    who: str | None = None


class MoneyHeld(BaseModel):
    #: delay | bond | retention
    id: str
    percent: float
    usd: float
    at: MoneyPage
    means: MoneyMeans | None = None


class MoneyPoint(BaseModel):
    weeks: int
    usd: float


class MoneyStep(BaseModel):
    """One step of the contract's rate, up to the week in which the limit is reached: `sum_*` is what all steps so far come to."""

    from_week: int
    to_week: int
    percent: float
    week_usd: float
    sum_percent: float
    sum_usd: float
    at: MoneyPage


class MoneyLate(BaseModel):
    from_day: str | None
    cap_usd: float
    cap_percent: float
    #: the week of delay in which the most is reached
    cap_week: int
    points: list[MoneyPoint]
    steps: list[MoneyStep]
    at: MoneyPage
    means: MoneyMeans | None = None


class MoneyDay(BaseModel):
    #: conflicts | damages | completion
    id: str
    day: str
    left: int
    at: MoneyPage
    means: MoneyMeans | None = None


class MoneyLimit(BaseModel):
    #: claim_notice | claim_details
    id: str
    days: int
    at: MoneyPage
    means: MoneyMeans | None = None


class MoneyStart(BaseModel):
    day: str
    at: MoneyPage


class MoneyTerms(BaseModel):
    read_on: str
    price_usd: float
    price_at: MoneyPage
    held: list[MoneyHeld]
    late: MoneyLate | None
    #: the day the work started, from which every day here is counted
    start: MoneyStart | None
    days: list[MoneyDay]
    limits: list[MoneyLimit]
    #: terms left out because code could not find them on their page, or their paper has a newer revision
    unproven: int


class MoneyOut(BaseModel):
    terms: MoneyTerms | None
    missing: list[str]
    reading: AssistantTodayOut


def _out(scope: access.AccessScope) -> dict:
    terms = money_terms.terms(scope, today())
    return {"terms": terms, "missing": money_terms.missing(scope) if terms else [], "reading": assistant_today.shown(scope, money_terms.READING)}


@router.get("/api/money", response_model=MoneyOut, responses={**schemas.ERRORS_401})
def money_shown(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    _tables()
    return _out(scope)


@router.post("/api/money", response_model=MoneyOut, responses={**schemas.ERRORS_401})
def money_asked(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    _tables()
    if not assistant_today.allowed(scope):
        raise HTTPException(status_code=403, detail="only a person who may see every contractor question can ask this")
    assistant_today.start(scope, money_terms.READING)
    return _out(scope)
