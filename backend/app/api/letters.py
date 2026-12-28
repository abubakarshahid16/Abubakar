"""The project's letters on the TQ and CFC page (`letters`): the list, the loading of files and of the person's log, and what a person
decides; the replies the app writes to them and its checks of our own letters (`letter_reply`). Nothing here sends anything."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import (
    access,
    claude_host,
    letter_asks,
    letter_check_mail,
    letter_log,
    letter_mail,
    letter_reader,
    letter_register,
    letter_reply,
    letter_reply_docx,
    letter_stages,
    letters,
    schemas,
    technical_queries,
    technical_query_inbox,
)
from ..api_utils import _require_identity_to_write, reject_unknown_params
from ..db import connect

router = APIRouter()
MAX_BYTES = 100_000_000


class LetterReplyOut(BaseModel):
    letter: str
    reference: str
    link: str  # proposed / confirmed
    step: str | None = None
    document_id: str | None = None


class LetterMailOut(BaseModel):
    at: str | None = None
    subject: str | None = None
    body: str | None = None
    #: Files of the e-mail that are not in the app.
    left_out: list[str]


class LetterLineOut(BaseModel):
    #: The AI's sentence, never with a figure; null when it had one: the letter's words then stand alone.
    text: str | None = None
    #: The letter's own words it rests on, as printed, and their page.
    words: str
    page: int


class LetterAsksOut(BaseModel):
    """The AI's reading, to be checked by a person. A line that code could not find in the letter is null."""

    asks: LetterLineOut | None = None
    stake: LetterLineOut | None = None
    #: The letter names no cost, delay or claimed right.
    stake_none: bool
    #: Pages read, of how many.
    read: int
    of: int


class LetterNameOut(BaseModel):
    letter: str
    reference: str


class LetterOut(BaseModel):
    letter: str
    reference: str
    #: in: to the company; out: from it; null: the numbers do not say.
    side: str | None = None
    subject: str | None = None
    dated: str | None = None
    date_doubt: bool
    #: Dates written in the letter that the app could not read, each with its label.
    unread_dates: list[str] = []
    #: A file with this number is held, but no letter could be read in it (yet).
    unread: bool
    kind: str
    kind_by_person: bool
    signs: list[str]
    person: str | None = None
    #: The name stands in the person's log; nobody set it here.
    person_from_log: bool = False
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
    #: The office's own log: its stage, the contractor's side, the departments it went to and what came back. `on_hold`: never counted late.
    log_stage: str | None = None
    their_status: str | None = None
    sent_to: str | None = None
    came_back: str | None = None
    on_hold: bool = False
    #: Where it stands in the office, 1 (received) to 7 (reply issued), for a contractor's letter. `aside`: hold, cancelled or duplicate, set here.
    step: int | None = None
    step_name: str | None = None
    aside: str | None = None
    reply_needed: bool | None = None
    next_date: str | None = None
    note: str | None = None
    #: Its reply is written and not sent, and these later letters of the contractor on the matter came after it.
    newer: list[LetterNameOut] = []
    #: The e-mails kept with it, the newest first.
    mails: list[LetterMailOut]
    #: What it asks and what it can cost, for administrators; null: not read by the AI yet.
    asks: LetterAsksOut | None = None
    #: The app's own reply or check, for administrators: waiting, writing, failed, written, approved; for a letter of ours right, incomplete, wrong or unclear.
    draft: str | None = None


class LettersOut(BaseModel):
    rows: list[LetterOut]
    counts: dict[str, int]
    late: int
    #: Letters the caller may not open: counted, never named.
    hidden: int
    problems: dict[str, list[str]]
    #: Loaded letters the app has still to read: counted, not in the list yet.
    waiting: int
    log_loaded_at: str | None = None
    may_change: bool
    #: Open letters the AI has still to read, whether it is reading now, and why it stopped.
    asks_left: int
    asks_busy: bool
    asks_failed: str | None = None


class LetterSourceOut(BaseModel):
    n: int
    #: null: not a paper the AI opened.
    document_id: str | None = None
    name: str
    page: int
    clause: str
    quote: str
    found: str  # yes / table / picture / no
    clause_seen: bool


class LetterChoiceOut(BaseModel):
    """One point of `decide`, cut for a quick reader (`letter_choices`): every word of it is in one of these."""

    question: str
    yes: str | None = None
    no: str | None = None
    #: [label, words]: the reasons, the papers to read, the exact words.
    more: list[list[str]]
    #: The letter already gives this answer: a person only has to agree.
    agree: bool = False


class LetterTextOut(BaseModel):
    """The AI's letter, to be checked: `letter` with its source marks, and what a person settles before it goes."""

    version: int
    subject: str
    references: list[str]
    letter: str
    #: Of our own letter: right, incomplete, wrong or unclear, and the AI's sentence; null for a reply.
    result: str | None = None
    verdict: str | None = None
    findings: list[str]
    decide: list[str]
    choices: list[LetterChoiceOut]
    notes: list[str]
    sources: list[LetterSourceOut]
    faults: list[str]
    first_letter: str | None = None
    sent_back: list[str] = []
    points_key: str | None = None
    #: Places COMPANY has to fill in: they hold approval.
    blanks: list[str]
    by_person: bool
    made_at: str
    made_by: str | None = None
    seconds: float | None = None
    pages: int
    papers: int
    approved_at: str | None = None
    approved_by: str | None = None


class LetterCheckAnswerOut(BaseModel):
    words: str
    at: str


class LetterCheckMailOut(BaseModel):
    """The reply mailed to COMPANY's own reviewer for a check (`letter_check_mail`), where it went, and what came back. Only administrators read this."""

    at: str
    state: str  # sending / sent / failed / uncertain
    kind: str  # ready / decide
    version: int
    to: str | None = None
    answers: list[LetterCheckAnswerOut]


class LetterCheckSendOut(BaseModel):
    """May the person send the text for a check now, and if not, why."""

    can: bool
    why: str | None = None
    to: str | None = None  # the one review address


class LetterDraftOut(BaseModel):
    letter: str
    kind: str  # reply: to the contractor's letter; check: of our own
    step: str | None = None  # waiting / writing
    pages_read: int | None = None
    failed: str | None = None
    text: LetterTextOut | None = None
    #: The newest first.
    check_mails: list[LetterCheckMailOut]
    #: null: nothing to send (no text yet, a letter of our own, approved words).
    check_send: LetterCheckSendOut | None = None


class RemarkIn(BaseModel):
    model_config = {"extra": "forbid"}
    #: What the person wants changed in the text that stands now.
    remark: str | None = Field(None, max_length=letter_reply.REMARK_MAX)


class TextIn(BaseModel):
    model_config = {"extra": "forbid"}
    version: int
    subject: str = Field(max_length=300)
    references: list[str] = Field(max_length=40)
    letter: str = Field(max_length=letter_reply.TEXT_MAX)


class ApproveIn(BaseModel):
    model_config = {"extra": "forbid"}
    version: int
    #: The person says that every point to decide or to check is settled.
    settled: bool = False
    #: The points the page showed (`points_key` of the text): a tick stands for these only.
    points_key: str | None = None


class CheckSendIn(BaseModel):
    model_config = {"extra": "forbid"}
    #: The text the person sees.
    version: int
    #: They saw that it was sent before.
    again: bool = False


class WriteIn(BaseModel):
    model_config = {"extra": "forbid"}
    #: open: a reply to every open letter that has none; ours: a check of every letter of ours not checked yet.
    which: Literal["open", "ours"]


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


class LetterStageIn(BaseModel):
    """Only the fields sent are changed."""
    model_config = {"extra": "forbid"}
    step: int | None = Field(None, ge=1, le=7)
    aside: str | None = Field(None, max_length=20)
    reply_needed: bool | None = None
    next_date: str | None = Field(None, max_length=10)
    note: str | None = Field(None, max_length=letter_stages.NOTE_MAX)


class LetterHistoryLineOut(BaseModel):
    what: str
    at: str
    by: str | None = None


class LetterHistoryOut(BaseModel):
    lines: list[LetterHistoryLineOut]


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
    found = letter_asks.add(letters.overview(scope, technical_query_inbox.today()), scope)
    drafts = letter_reply.states(found["rows"]) if scope.is_admin else {}
    return {
        **found,
        "rows": [{**r, "draft": drafts.get(r["letter"])} for r in found["rows"]],
        "may_change": bool(scope.is_admin),
    }


def _rows(scope: access.AccessScope) -> list[dict]:
    return letters.overview(scope, technical_query_inbox.today())["rows"]


def _one(rows: list[dict], letter: str) -> dict:
    row = next((r for r in rows if r["letter"] == letter and r["document_id"]), None)
    if row is None:
        raise HTTPException(status_code=404, detail="the file of this letter is not in the app or not open to you")
    return row


def _line(scope: access.AccessScope, letter: str) -> dict:
    """The row of a letter the caller may see, with or without a file."""
    row = next((r for r in _rows(scope) if r["letter"] == letter), None)
    if row is None:
        raise HTTPException(status_code=404, detail="this letter is not known")
    return row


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
    "/api/letters/asks", response_model=LettersOut, responses=schemas.ERRORS_422
)
def read_asks(scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """The AI reads each open letter once: what it asks and what it can cost. It goes on in the background."""
    _administrator(scope)
    letter_asks.start(_list(scope)["rows"], scope)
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
    role = access.upload_admin_role(scope.user_id)[0] if scope.user_id else None
    ok, words = letter_mail.store(name, data, role, scope.user_id)
    if not ok:
        return _refused(name, words)
    return {
        "filename": name,
        "state": "known" if words.startswith("the app already") else "loaded",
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
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _list(scope)


@router.put("/api/letters/{letter}/stage", response_model=LettersOut, responses=schemas.ERRORS_422)
def put_stage(letter: str, body: LetterStageIn, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """A person marks where a letter stands. "Reply needed: yes" starts the AI's reply when the letter's file is here and no text is."""
    _administrator(scope)
    _line(scope, letter)
    change = body.model_dump(exclude_unset=True)
    try:
        letters.stage(letter, scope.user_id, change)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="this letter is not known") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if change.get("reply_needed") and claude_host.lane_on(claude_host.TECHNICAL_QUERY):
        row = _line(scope, letter)
        if row["side"] == letters.IN and row["state"] == letters.OPEN and row["document_id"] and not row["unread"] and not letter_reply.states([row]):
            _said(letter_reply.start, [row], scope.user_id)
    return _list(scope)


@router.get("/api/letters/{letter}/history", response_model=LetterHistoryOut, responses=schemas.ERRORS_422)
def get_history(letter: str, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """What happened to this letter and who did it, the newest first."""
    _administrator(scope)
    _line(scope, letter)
    with connect() as conn:
        return {"lines": letter_stages.history(conn, letter)}


# ---------------------------------------------------------------- the reply the app writes, and its check of a letter of ours


_WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_WORD_OUT = {200: {"content": {_WORD: {"schema": {"type": "string", "format": "binary"}}}}}


def _word(data: bytes, name: str) -> Response:
    return Response(data, media_type=_WORD, headers={"Content-Disposition": f'attachment; filename="{name}.docx"'})


@router.get("/api/letters/checks.docx", response_class=Response, responses=_WORD_OUT)
def get_checks_file(scope: access.AccessScope = Depends(access.current_scope)) -> Response:
    """Every check of our own letters in one Word file: what is wrong, and the corrected letters."""
    _administrator(scope)
    ours = [r for r in _rows(scope) if r["document_id"] and r["side"] == letters.OUT]
    found = letter_reply.all_checks(ours)
    if not found:
        raise HTTPException(status_code=404, detail="no letter of ours was checked yet")
    return _word(letter_reply_docx.checks(found, len(ours) - len(found), technical_query_inbox.today()), "our-letters-checked")


_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/api/letters/register.xlsx", response_class=Response, responses={200: {"content": {_XLSX: {"schema": {"type": "string", "format": "binary"}}}}})
def get_register(scope: access.AccessScope = Depends(access.current_scope)) -> Response:
    """The letter register as an Excel file, with the column names of an office's own log."""
    _administrator(scope)
    name = f"letter-register-{technical_query_inbox.today().isoformat()}.xlsx"
    hidden: list[str] = []
    rows = letters.overview(scope, technical_query_inbox.today(), hidden)["rows"]
    return Response(letter_register.workbook(rows, hidden), media_type=_XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/api/letters/write", response_model=LettersOut, responses=schemas.ERRORS_422)
def write_letters(body: WriteIn, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """The app writes a reply to each open letter, or checks each of our letters, one after another in the background."""
    _administrator(scope)
    ours = body.which == "ours"
    todo = [
        r for r in _list(scope)["rows"]
        if r["document_id"] and not r["unread"] and r["draft"] in (None, "failed") and ((r["side"] == letters.OUT) if ours else (r["side"] != letters.OUT and r["state"] == letters.OPEN))
    ]  # fmt: skip
    if todo:
        _said(letter_reply.start, letters.first_order(todo), scope.user_id)
    return _list(scope)


def _said(call, *args) -> None:
    try:
        call(*args)
    except letter_reply.NotNow as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _shown(row: dict, scope: access.AccessScope) -> dict:
    out = letter_reply.shown(row)
    text = out["text"]
    sends = out["kind"] == letter_reply.REPLY and text and not text["approved_at"]
    return {**out, "check_send": letter_check_mail.by_hand(row, scope.user_id) if sends else None}


@router.get("/api/letters/{letter}/draft", response_model=LetterDraftOut, responses=schemas.ERRORS_422)
def get_draft(letter: str, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """The app's reply to this letter, or its check of our own letter, and how far it is."""
    _administrator(scope)
    return _shown(_one(_rows(scope), letter), scope)


@router.post("/api/letters/{letter}/draft", response_model=LetterDraftOut, responses=schemas.ERRORS_422)
def write_draft(letter: str, body: RemarkIn, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """The app writes the reply (or checks our letter), again when a remark says what to change."""
    _administrator(scope)
    row = _one(_rows(scope), letter)
    _said(letter_reply.start, [row], scope.user_id, body.remark)
    return _shown(row, scope)


@router.post("/api/letters/{letter}/draft/stop", response_model=LetterDraftOut, responses=schemas.ERRORS_422)
def stop_draft(letter: str, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    _administrator(scope)
    row = _one(_rows(scope), letter)
    letter_reply.stop(letter)
    return _shown(row, scope)


@router.put("/api/letters/{letter}/draft", response_model=LetterDraftOut, responses=schemas.ERRORS_422)
def edit_draft(letter: str, body: TextIn, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """A person's own words, kept as a new version."""
    _administrator(scope)
    rows = _rows(scope)
    row = _one(rows, letter)
    _said(letter_reply.edit, row, body.version, body.subject, body.references, body.letter, scope.user_id, rows)
    return _shown(row, scope)


@router.post("/api/letters/{letter}/draft/approve", response_model=LetterDraftOut, responses=schemas.ERRORS_422)
def approve_draft(letter: str, body: ApproveIn, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """A person approves the words. Nothing is sent: COMPANY's Representative signs the letter outside the app."""
    _administrator(scope)
    row = _one(_rows(scope), letter)
    _said(letter_reply.approve, row, body.version, body.settled, scope.user_id, body.points_key)
    return _shown(row, scope)


@router.post("/api/letters/{letter}/draft/check-mail", response_model=LetterDraftOut, responses=schemas.ERRORS_422)
def send_draft_for_check(letter: str, body: CheckSendIn, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """A person sends the text they see to the ONE stored address of COMPANY's own engineer. No address is taken from the request."""
    _administrator(scope)
    row = letter_asks.add({"rows": [_one(_rows(scope), letter)]}, scope)["rows"][0]
    _said(letter_check_mail.press, row, body.version, body.again, scope.user_id)
    return _shown(row, scope)


@router.get("/api/letters/{letter}/draft.docx", response_class=Response, responses=_WORD_OUT)
def get_draft_file(letter: str, part: Literal["letter", "notes"] = "letter", scope: access.AccessScope = Depends(access.current_scope)) -> Response:
    """The letter alone, or the notes for COMPANY alone: never both in one file."""
    _administrator(scope)
    row = _one(_rows(scope), letter)
    kept = letter_reply.kept(row)
    if kept is None:
        raise HTTPException(status_code=404, detail="the app has not written this letter yet")
    make = letter_reply_docx.letter if part == "letter" else letter_reply_docx.notes
    return _word(make(row, kept, technical_query_inbox.today()), f"{'reply-to' if row['side'] != letters.OUT else 'corrected'}-{letter}{'-notes' if part == 'notes' else '' if kept['approved_at'] else letter_reply_docx.NOT_APPROVED}")
