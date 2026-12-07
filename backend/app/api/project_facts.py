"""Project facts routes (owner order W19 section 9). Reads: any identified caller, only for a collection whose anchor document they may
read (anyone else gets an empty list, no count). Writes: the admin capability only (a non-admin gets 404, like every admin route)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import access, project_facts
from .. import admin as admin_mod
from ..db import connect

router = APIRouter()


class FactBody(BaseModel):
    scope_id: str = Field(
        min_length=1,
        max_length=200,
        description="the id of the contract document that anchors the collection",
    )
    kind: str
    value: str = Field(min_length=1, max_length=500)
    basis: str
    basis_document_id: str | None = Field(default=None, max_length=200)
    basis_page: int | None = Field(default=None, ge=1)
    note: str | None = Field(default=None, max_length=1000)


class SupersedeBody(FactBody):
    pass


class FactOut(BaseModel):
    id: int
    scope_id: str
    kind: str
    kind_words: str
    value: str
    basis: str
    basis_label: str
    basis_document_id: str | None = None
    basis_page: int | None = None
    note: str | None = None
    entered_by: str
    entered_at: str
    superseded_by: int | None = None
    current: bool


class KindWords(BaseModel):
    kind: str
    words: str


class FactList(BaseModel):
    scope_id: str
    items: list[FactOut]
    kinds: list[KindWords]
    bases: list[str]


def _writer(
    request: Request, admin: dict | None, scope_id: str, basis_document_id: str | None
):
    """Admin already checked by the dependency; the writer must also be able to read the scope and any document they cite."""
    scope = access.current_scope(request)
    if not project_facts.may_read_scope(scope, scope_id):
        raise HTTPException(status_code=404, detail="not_found")
    if basis_document_id and not project_facts.may_read_scope(scope, basis_document_id):
        raise HTTPException(status_code=404, detail="not_found")
    return (
        (admin or {}).get("email")
        or (admin or {}).get("id")
        or "unidentified (auth off)"
    )


@router.get("/api/project-facts", response_model=FactList)
def list_facts(request: Request, scope_id: str, history: bool = False) -> dict:
    scope = access.current_scope(request)
    facts = project_facts.facts_for(connect(), scope, scope_id, include_history=history)
    return {
        "scope_id": scope_id,
        "items": [f.as_dict(scope) for f in facts],
        "kinds": [
            {"kind": k, "words": project_facts.KIND_WORDS[k]}
            for k in project_facts.KINDS
        ],
        "bases": list(project_facts.BASES),
    }


@router.post("/api/project-facts", status_code=201)
def add_fact(
    body: FactBody,
    request: Request,
    admin: dict | None = Depends(admin_mod.current_admin),
) -> FactOut:
    who = _writer(request, admin, body.scope_id, body.basis_document_id)
    try:
        fact = project_facts.add_fact(connect(), entered_by=who, **body.model_dump())
    except project_facts.FactRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return fact.as_dict(access.current_scope(request))


@router.post(
    "/api/project-facts/{fact_id}/supersede", status_code=201, response_model=FactOut
)
def supersede_fact(
    fact_id: int,
    body: SupersedeBody,
    request: Request,
    admin: dict | None = Depends(admin_mod.current_admin),
) -> FactOut:
    who = _writer(request, admin, body.scope_id, body.basis_document_id)
    try:
        fact = project_facts.add_fact(
            connect(), entered_by=who, supersedes=fact_id, **body.model_dump()
        )
    except project_facts.FactRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return fact.as_dict(access.current_scope(request))
