"""Public news of the project on the Dashboard (owner, 25 Dec 2026; `project_news`).

    GET  /api/news         the newest public reports, each with its page and date, and when they were looked for. It only reads.
    POST /api/news         an administrator has them looked for now; while that runs a second press starts nothing.
    PUT  /api/news/words   an administrator sets the public names to search for: the only words that leave the computer.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import access, project_news, schemas
from ..api_utils import _require_identity_to_write, reject_unknown_params

router = APIRouter()


class NewsItem(BaseModel):
    url: str
    #: as the page or the search printed it
    title: str
    site: str
    #: YYYY-MM-DD or YYYY-MM, only when it was read there
    day: str | None = None
    #: the AI's summary of what it read on the page
    what: str | None = None
    #: what it could mean for the project: the AI's opinion
    means: str | None = None
    first_seen: str


class NewsOut(BaseModel):
    #: False: switched off, or no AI is connected
    on: bool
    #: may this person set the names and have news looked for now
    may_set: bool
    words: list[str] = []
    items: list[NewsItem] = []
    #: the last time it worked, and how many reports were new then
    looked_at: str | None = None
    fresh: int | None = None
    trouble: str | None = None
    running: bool = False


class NewsWords(BaseModel):
    words: str = Field(max_length=400)


def _shown(scope: access.AccessScope) -> dict:
    return project_news.shown() | {"may_set": scope.is_admin}


def _administrator(scope: access.AccessScope) -> None:
    _require_identity_to_write(scope)
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail="only an administrator can do this")


@router.get("/api/news", response_model=NewsOut, responses={**schemas.ERRORS_401})
def news(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)  # signed in: the same 401 as everywhere
    reject_unknown_params(request, set())
    return _shown(scope)


@router.post("/api/news", response_model=NewsOut, responses={**schemas.ERRORS_401})
def news_now(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _administrator(scope)
    reject_unknown_params(request, set())
    project_news.start()
    return _shown(scope)


@router.put("/api/news/words", response_model=NewsOut, responses={**schemas.ERRORS_401})
def news_words(body: NewsWords, request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _administrator(scope)
    reject_unknown_params(request, set())
    try:
        project_news.set_words(body.words, scope.user_id)
    except project_news.Refused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    project_news.start()
    return _shown(scope)
