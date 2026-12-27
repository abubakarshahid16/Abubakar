"""What corrected replies to TQs, CFCs and letters teach the writer (`company_lessons`; owner, 27 Dec 2026). Administrators only.

    GET /api/company-lessons    approved replies a person changed, with the app's text, the approved text, the reason and the clause behind it.
    PUT /api/company-lessons    "use": check it against the papers and use it when they carry it; "settle": a person read the clause, it teaches;
                                "leave": it does not. Nothing is deleted, no approval changes, nothing is sent to anybody outside.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import access, company_lessons, schemas
from ..api_utils import _require_identity_to_write, reject_unknown_params

router = APIRouter()


class ClauseOut(BaseModel):
    document_id: str
    page: int
    #: The paper with its number, clause and page, written by code.
    paper: str
    #: The page's own words.
    quote: str


class CompanyLesson(BaseModel):
    source: Literal["query", "letter"]
    source_id: str
    version: int
    name: str
    asks: str
    #: The app's text before a person changed it; null: it was not kept.
    ours: str | None = None
    theirs: str
    #: What the person wrote about it; null: nothing.
    reason: str | None = None
    at: str
    state: Literal["waits", "checking", "in use", "to check", "not used"]
    why: str | None = None
    #: In use, but not given now: a paper behind it was replaced, blocked or is gone.
    idle: str | None = None
    #: A warning: the papers behind it are not all recorded.
    not_all: str | None = None
    #: An administrator read the clause and decided.
    settled: bool
    clauses: list[ClauseOut]
    #: A warning: such an answer often fits only its own case.
    own_case: str | None = None


class CompanyLessonsOut(BaseModel):
    on: bool
    #: Why nothing is listed.
    missing: str | None = None
    #: Replies approved as the app wrote them: counted, never an example.
    #: Questions on the list for a fair test: none of them is ever an example.
    kept_out: int
    unchanged: int
    #: Replies that rest on a paper this administrator may not open, or whose papers are not known: counted, never named.
    hidden: int
    lessons: list[CompanyLesson]


class LessonWish(BaseModel):
    source: Literal["query", "letter"]
    source_id: str = Field(max_length=200)
    version: int = Field(ge=1, le=100_000)
    wish: Literal["use", "settle", "leave"]


def _administrator(scope: access.AccessScope) -> None:
    _require_identity_to_write(scope)
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail="Only an administrator decides what the app learns from.")


@router.get("/api/company-lessons", response_model=CompanyLessonsOut, responses={**schemas.ERRORS_401})
def get_company_lessons(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _administrator(scope)
    reject_unknown_params(request, set())
    return company_lessons.shown(scope)


@router.put("/api/company-lessons", response_model=CompanyLessonsOut, responses={**schemas.ERRORS_401, **schemas.ERRORS_409, **schemas.ERRORS_422})
def put_company_lesson(body: LessonWish, request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _administrator(scope)
    reject_unknown_params(request, set())
    try:
        company_lessons.change(body.source, body.source_id, body.version, body.wish, scope)
    except company_lessons.Refused as exc:
        raise HTTPException(status_code=409, detail={"code": "conflict", "message": str(exc)}) from exc
    return company_lessons.shown(scope)
