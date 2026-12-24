"""The project's letters on the TQ and CFC page (`letters`): the list, the loading of files and of the person's log, and what a person
decides. Nothing here writes, approves or sends a reply."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from .. import (
    access,
    attachment_safety,
    letter_log,
    letter_reader,
    letters,
    schemas,
    technical_queries,
    technical_query_inbox,
)
from .. import upload as upload_mod
from ..api_utils import _require_identity_to_write, reject_unknown_params

router = APIRouter()
MAX_BYTES = 100_000_000


class LetterReplyOut(BaseModel):
    letter: str
    reference: str
    link: str  # proposed / confirmed
    step: str | None = None
    document_id: str | None = None


class LetterOut(BaseModel):
    letter: str
    reference: str
    #: in: to the company; out: from it; null: the numbers do not say.
    side: str | None = None
    subject: str | None = None
    dated: str | None = None
    date_doubt: bool
    kind: str
    kind_by_person: bool
    signs: list[str]
    person: str | None = None
    #: null for the company's own letter that is on its way or needs nothing.
    state: str | None = None
    soon: bool
    due: str | None = None
    due_from: str | None = None
    #: The date asked for lies before the letter's own date: never counted as late.
    due_doubt: bool
    days_late: int
    replies: list[LetterReplyOut]
    document_id: str | None = None
    attachments: int
    in_log: bool
    log_status: str | None = None


class LettersOut(BaseModel):
    rows: list[LetterOut]
    counts: dict[str, int]
    late: int
    #: Letters the caller may not open: counted, never named.
    hidden: int
    problems: dict[str, list[str]]
    log_loaded_at: str | None = None
    may_change: bool


class LetterFileOut(BaseModel):
    filename: str
    state: str  # loaded / known / log / refused
    words: str
    letter: str | None = None


class ChoiceIn(BaseModel):
    model_config = {"extra": "forbid"}
    #: Left out: unchanged. Empty: back to what the app reads.
    kind: str | None = Field(None, max_length=20)
    #: Left out: unchanged. Empty takes the name away.
    person: str | None = Field(None, max_length=200)


class LinkIn(BaseModel):
    model_config = {"extra": "forbid"}
    reply: str = Field(min_length=3, max_length=120)
    agreed: bool


def _administrator(scope: access.AccessScope) -> None:
    _on()
    _require_identity_to_write(scope)
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail="an administrator is required")


def _on() -> None:
    if not technical_queries.enabled():
        raise HTTPException(
            status_code=404,
            detail="technical queries are switched off on this computer",
        )


def _list(scope: access.AccessScope) -> dict:
    return {
        **letters.overview(scope, technical_query_inbox.today()),
        "may_change": bool(scope.is_admin),
    }


@router.get("/api/letters", response_model=LettersOut, responses=schemas.ERRORS_422)
def get_letters(
    request: Request, scope: access.AccessScope = Depends(access.current_scope)
) -> dict:
    """Every letter the caller may see and where it stands."""
    reject_unknown_params(request, set())
    _on()
    return _list(scope)


@router.post(
    "/api/letters/read", response_model=LettersOut, responses=schemas.ERRORS_422
)
def read_letters(scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """Read the letter files that became ready since the last time, then the list."""
    _administrator(scope)
    letters.read_files()
    return _list(scope)


@router.post(
    "/api/letters/files", response_model=LetterFileOut, responses=schemas.ERRORS_422
)
def load_letter_file(
    file: UploadFile = File(...),
    scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    """One letter (PDF or Word) into the library, or the person's Excel log. A loaded letter is visible to administrators only."""
    _administrator(scope)
    name = Path(file.filename or "").name[:200]
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        return _refused(name, "the file is too large")
    if name.lower().endswith(".xlsx"):
        return _load_log(name, data, scope)
    if not name.lower().endswith((".pdf", ".docx")):
        return _refused(
            name,
            "only PDF, Word (.docx) and the Excel log (.xlsx) can be loaded here; open a ZIP first and choose its folder",
        )
    numbers = letter_reader.numbers(name.replace("_", " "))
    if not numbers:
        return _refused(
            name,
            "its name has no letter number; load it on the Documents page if it is needed",
        )
    if (
        attachment_safety.check_before_library(BytesIO(data))["status"]
        != attachment_safety.CLEAN
    ):
        return _refused(name, "the safety check did not pass this file")
    grants = None
    if scope.user_id is not None:
        role, _ = access.upload_admin_role(scope.user_id)
        grants = upload_mod.UploadGrants(role, [], scope.user_id)
    try:
        _, _, known = upload_mod.ingest(
            BytesIO(data), name, split_merged=False, grants=grants
        )
    except upload_mod.UploadError as exc:
        return _refused(name, exc.message)
    words = (
        "the app already holds this file" if known else "loaded; the app reads it now"
    )
    return {
        "filename": name,
        "state": "known" if known else "loaded",
        "words": words,
        "letter": numbers[0],
    }


def _refused(name: str, words: str) -> dict:
    return {"filename": name, "state": "refused", "words": words}


def _load_log(name: str, data: bytes, scope: access.AccessScope) -> dict:
    try:
        rows, left_out = letter_log.read(data)
    except ValueError as exc:
        return _refused(name, str(exc))
    kept = letters.load_log(rows, scope.user_id)
    more = (
        f"; {left_out} other lines are not project letters and were left out"
        if left_out
        else ""
    )
    return {
        "filename": name,
        "state": "log",
        "words": f"log read: {kept} letter{'' if kept == 1 else 's'}{more}",
    }


@router.put(
    "/api/letters/{letter}", response_model=LettersOut, responses=schemas.ERRORS_422
)
def put_letter(
    letter: str,
    body: ChoiceIn,
    scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    """A person corrects the kind or names who has the letter."""
    _administrator(scope)
    try:
        if body.kind is not None:
            letters.choose(letter, scope.user_id, kind=body.kind)
        if body.person is not None:
            letters.choose(letter, scope.user_id, person=body.person)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="this letter is not known") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _list(scope)


@router.put(
    "/api/letters/{letter}/reply",
    response_model=LettersOut,
    responses=schemas.ERRORS_422,
)
def put_letter_reply(
    letter: str, body: LinkIn, scope: access.AccessScope = Depends(access.current_scope)
) -> dict:
    """A person confirms or refuses that a reply answers this letter."""
    _administrator(scope)
    try:
        letters.link(
            letter, letters.key(body.reply.strip()), body.agreed, scope.user_id
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=404, detail="this letter or reply is not known"
        ) from exc
    return _list(scope)
