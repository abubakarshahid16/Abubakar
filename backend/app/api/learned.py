"""What the assistant learned from people (owner, 25 Dec 2026; `learned`).

    GET  /api/assistant/lessons        the corrections: an administrator sees all, anyone else their own; and how this person likes answers.
    POST /api/assistant/lessons        what is right about one answer of the person's own conversation. An administrator's is in use at once.
    PUT  /api/assistant/lessons/{id}   an administrator puts one in use; an administrator or its writer takes it back. Nothing is deleted.
    PUT  /api/assistant/way            how this person likes answers: theirs alone.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field

from .. import access, chat, learned, schemas
from ..api_utils import _require_identity_to_write, reject_unknown_params

router = APIRouter()


class Lesson(BaseModel):
    id: int
    question: str
    said: str
    state: Literal["in use", "waits", "taken back"]
    #: who wrote it
    by: str | None = None
    mine: bool
    at: str
    changed_at: str | None = None


class LessonsOut(BaseModel):
    on: bool
    may_approve: bool
    #: how this person likes answers
    way: str = ""
    lessons: list[Lesson] = []


class LessonIn(BaseModel):
    message_id: str = Field(max_length=80)
    said: str = Field(max_length=2000)


class LessonState(BaseModel):
    state: Literal["in use", "taken back"]


class WayIn(BaseModel):
    said: str = Field(max_length=2000)


def _on() -> None:
    if not learned.enabled():
        raise HTTPException(status_code=404, detail="learning is switched off")


@router.get("/api/assistant/lessons", response_model=LessonsOut, responses={**schemas.ERRORS_401})
def lessons(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    return learned.shown(scope)


@router.post("/api/assistant/lessons", response_model=LessonsOut, responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def correct(body: LessonIn, request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    _on()
    conversation = learned.conversation_of(body.message_id.encode("utf-8", "ignore").decode())
    try:
        theirs = conversation is not None and scope.owns_conversation(chat.get_conversation(conversation).get("owner_user_id"))
    except chat.ConversationNotFound:
        theirs = False
    if not theirs or conversation is None:
        raise HTTPException(status_code=404, detail="no such answer")
    try:
        learned.correct(conversation, body.message_id, body.said, user_id=scope.user_id, is_admin=scope.is_admin)
    except learned.Refused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return learned.shown(scope)


@router.put("/api/assistant/lessons/{lesson_id}", response_model=LessonsOut, responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def change(lesson_id: Annotated[int, Path(ge=1, le=2**31)], body: LessonState, request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    if not learned.change(lesson_id, body.state, user_id=scope.user_id, is_admin=scope.is_admin):
        raise HTTPException(status_code=404, detail="no such correction")
    return learned.shown(scope)


@router.put("/api/assistant/way", response_model=LessonsOut, responses={**schemas.ERRORS_401, **schemas.ERRORS_422})
def way(body: WayIn, request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    try:
        learned.set_way(body.said, scope.user_id)
    except learned.Refused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return learned.shown(scope)
