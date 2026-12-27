"""The document register (owner, 2 Dec 2026): the list with its type buttons, one document's register record with its history,
and an engineer's correction of one field. Read access narrows everything (rule 5): a document the caller may not open answers 404
and is never named; the counts are over the documents the caller may open. Local only; nothing is sent; no model.

Way back: DOCUMENT_REGISTER_ENABLED=false: every route here answers 404 and the Documents page shows its earlier list.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from .. import access, errors, schemas
from .. import admin as admin_mod
from .. import document_register as R
from .. import document_register_list as L
from .. import document_register_store as S
from ..api_utils import reject_unknown_params, require_document
from ..db import connect

router = APIRouter()
OFF_WORDS = "the document register is switched off on this server"


class FieldCorrection(BaseModel):
    field: str
    value: str | None = None


class RegisterFlagOut(BaseModel):
    state: str
    words: str
    why: str
    seen: str | None = None


class SameNumberOut(BaseModel):
    document_id: str
    name: str
    revision: str | None = None
    date: str | None = None
    uploaded_at: str | None = None


class RegisterCopy(BaseModel):
    id: str
    filename: str
    difference: str
    set_at: str


class RoleSuggestionOut(BaseModel):
    role: str
    label: str
    reason: str


class OlderThanOut(BaseModel):
    document_id: str
    revision: str | None = None


class RegisterRowOut(BaseModel):
    document_id: str
    name: str
    uploaded_at: str | None = None
    role: str | None = None
    number: str | None = None
    title: str | None = None
    revision: str | None = None
    type: str | None = None
    type_words: str
    discipline: str | None = None
    originator: str | None = None
    status: str | None = None
    date: str | None = None
    state: str | None = None
    state_words: str | None = None
    superseded_by: str | None = None
    duplicate_of: list[str]
    #: Which part of the contract it is ("Schedule C, Attachment III C"), and the higher revision held of the same part.
    part: str | None = None
    older_than: OlderThanOut | None = None
    #: Other files of the same part in the same revision.
    also_held: list[str] = []
    same_number: list[SameNumberOut]
    #: The page's lists this paper stands on (`document_register_list.NEEDS`).
    needs: list[str]
    same_number_why: str | None = None
    #: the copies of this paper set aside for it (`document_copies`), each with the words that differ; only those the reader may open
    copies: list[RegisterCopy] = []
    role_suggestion: RoleSuggestionOut | None = None
    teams: list[str]
    button: str
    flags: dict[str, RegisterFlagOut]
    where: dict[str, str]


class RegisterButtonOut(BaseModel):
    id: str
    label: str
    count: int
    hidden_by_team: int


class RegisterTypeOut(BaseModel):
    id: str
    label: str
    button: str


class NeedOut(BaseModel):
    id: str
    count: int
    of: int
    numbers: int | None = None
    suggested: int | None = None


class MissingWordOut(BaseModel):
    word: str
    papers: int


class ReadAsOut(BaseModel):
    """A mistyped word of a search and the printed word it was read as."""

    typed: str
    read: str


class RegisterPageOut(BaseModel):
    enabled: bool
    buttons: list[RegisterButtonOut]
    button: str
    #: No paper has every word typed in the find box: these miss one of them.
    partial_match: bool = False
    #: Then: each word that is missing, and from how many of the papers listed.
    missing_words: list[MissingWordOut] = []
    #: Words that stand in no paper, and what they were read as.
    read_as: list[ReadAsOut] = []
    total: int
    offset: int
    limit: int
    rows: list[RegisterRowOut]
    teams: list[str]
    teams_on: list[str]
    types: list[RegisterTypeOut]
    boundary: str
    needs: list[NeedOut]
    not_read: dict[str, int]
    not_read_yet: int


class RegisterHistoryOut(BaseModel):
    field: str
    field_words: str
    old_value: str | None = None
    new_value: str | None = None
    by: str
    by_person: bool
    changed_by: str | None = None
    changed_at: str


class RegisterRecordOut(BaseModel):
    row: RegisterRowOut
    history: list[RegisterHistoryOut]
    types: list[RegisterTypeOut]
    may_edit: bool


class CorrectionOut(BaseModel):
    document_id: str
    field: str
    value: str | None = None
    changed: bool


def _on() -> None:
    if not S.enabled():
        raise HTTPException(status_code=404, detail=errors.safe_error(errors.NOT_FOUND, OFF_WORDS))


@router.get("/api/register", response_model=RegisterPageOut, responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def register_list(
    request: Request,
    button: str | None = Query(None, max_length=40),
    needs: str | None = Query(None, max_length=40),
    sort: str = Query("number"),
    direction: str = Query("asc"),
    limit: int = Query(100, ge=1, le=L.MAX_LIMIT),
    offset: int = Query(0, ge=0),
    q: str | None = Query(None, max_length=200),
    team: list[str] | None = Query(None),
    number: str | None = Query(None, max_length=200),
    title: str | None = Query(None, max_length=200),
    revision: str | None = Query(None, max_length=200),
    type: str | None = Query(None, max_length=200),
    discipline: str | None = Query(None, max_length=200),
    originator: str | None = Query(None, max_length=200),
    status: str | None = Query(None, max_length=200),
    date: str | None = Query(None, max_length=200),
    state: str | None = Query(None, max_length=200),
    name: str | None = Query(None, max_length=200),
    scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    """The register: the type buttons with their counts and one page of rows, sorted, filtered and paged here, the counts and the
    list from the same rows (a button's number is the number of rows its list holds). Read only."""
    _on()
    reject_unknown_params(request, {"button", "needs", "sort", "direction", "limit", "offset", "q", "team", *L.FILTERS})
    if sort not in L.SORTS:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, f"sort must be one of: {', '.join(L.SORTS)}"))
    if direction not in ("asc", "desc"):
        raise HTTPException(status_code=422, detail=errors.safe_error(errors.INVALID_PARAMETER, "direction must be asc or desc"))
    if button is not None and button not in ("all", *R.BUTTON_IDS):
        raise HTTPException(status_code=422, detail=errors.safe_error(errors.INVALID_PARAMETER, "unknown type button"))
    if needs is not None and needs not in L.NEEDS:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, f"needs must be one of: {', '.join(L.NEEDS)}"))
    filters = {"number": number, "title": title, "revision": revision, "type": type, "discipline": discipline,
               "originator": originator, "status": status, "date": date, "state": state, "name": name}
    return L.listing(scope, filters={k: v for k, v in filters.items() if v}, teams=team, button=button, needs=needs, q=q, sort=sort,
                     direction=direction, limit=limit, offset=offset)


@router.get("/api/register/{document_id}", response_model=RegisterRecordOut, responses={**schemas.ERRORS_404})
def register_record(document_id: str, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """One document's register row (where each value was read, or why not) and every change of its fields, oldest first."""
    _on()
    require_document(document_id, scope)
    row = next((r for r in L.all_rows(scope, with_kept_apart=True) if r["document_id"] == document_id), None)
    if row is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(errors.NOT_FOUND, "no document with that id"))
    return {"row": row, "history": S.history(document_id, scope.allowed_document_ids), "types": R.types(),
            "may_edit": scope.is_admin}


@router.patch("/api/register/{document_id}", response_model=CorrectionOut,
              responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def register_correct(document_id: str, body: FieldCorrection, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """An engineer corrects one field. The old value, who and when are kept; the register reader never writes that field again.
    Needs the library editor permission (as renaming a document does). Nothing else about the document changes."""
    _on()
    require_document(document_id, scope)
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail=errors.safe_error(
            errors.EDITOR_ONLY, "correcting the register needs the library editor permission"))
    actor = None
    if scope.user_id:
        row = connect().execute("SELECT id, email FROM users WHERE id = ?", (scope.user_id,)).fetchone()
        actor = dict(row) if row else {"id": scope.user_id}
    try:
        result = S.set_field(document_id, body.field, body.value, (actor or {}).get("id"))
    except S.InvalidValue as exc:
        raise HTTPException(status_code=422, detail=errors.safe_error(errors.INVALID_PARAMETER, str(exc))) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=errors.safe_error(errors.NOT_FOUND, "no document with that id")) from exc
    if result["changed"]:
        # ids and the field's name only: the value is the document's own text and stays in the field history
        admin_mod._audit("register.correct", actor, "document", document_id, detail=f"field={body.field}")
    return result
