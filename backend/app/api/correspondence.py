"""The library's project correspondence, for an administrator: what the automatic check recognised (counts only, by kind, reply state and
work-queue action) and the numbers held out of search (`correspondence_store`). No document text and no title is returned here."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import access, correspondence_store
from ..api_utils import _require_identity_to_write
from ..db import connect

router = APIRouter()


class CountRow(BaseModel):
    kind: str
    state: str
    queue_action: str | None = None
    documents: int


class CorrespondenceOut(BaseModel):
    rows: list[CountRow]
    references: dict[str, int]  # distinct numbers per kind


class HoldoutRow(BaseModel):
    reference: str
    reason: str
    added_at: str
    documents: int
    policy: str  # "normal" (live: nothing is held out of search), "operational" or "strict" (a benchmark run)


class HoldoutOut(BaseModel):
    rows: list[HoldoutRow]


class HoldoutIn(BaseModel):
    references: list[str] = Field(..., min_length=1, max_length=200)
    reason: str = Field(..., min_length=3, max_length=300)


class HoldoutAdded(BaseModel):
    added: list[str]
    refused: int


def _admin(scope: access.AccessScope) -> None:
    if not scope.is_admin:
        raise HTTPException(
            status_code=403, detail="only an administrator can see or change this"
        )


@router.get("/api/library/correspondence", response_model=CorrespondenceOut)
def correspondence_counts(scope: access.AccessScope = Depends(access.current_scope)):
    _admin(scope)
    with connect() as conn:
        correspondence_store.ensure(conn)
        rows = conn.execute(
            "SELECT kind, state, queue_action, COUNT(*) AS documents FROM correspondence_items GROUP BY kind, state, queue_action"
            " ORDER BY kind, state"
        ).fetchall()
        refs = conn.execute(
            "SELECT kind, COUNT(DISTINCT reference) AS n FROM correspondence_items WHERE reference IS NOT NULL GROUP BY kind"
        ).fetchall()
    return {
        "rows": [dict(r) for r in rows],
        "references": {r["kind"]: r["n"] for r in refs},
    }


@router.get("/api/library/holdout", response_model=HoldoutOut)
def holdout_list(scope: access.AccessScope = Depends(access.current_scope)):
    _admin(scope)
    return {"rows": correspondence_store.holdout_summary()}


@router.post("/api/library/holdout", response_model=HoldoutAdded)
def holdout_add(
    body: HoldoutIn, scope: access.AccessScope = Depends(access.current_scope)
):
    _require_identity_to_write(scope)
    _admin(scope)
    return correspondence_store.hold_out(body.references, body.reason, scope.user_id)


class RecheckOut(BaseModel):
    running: bool
    done: int
    of: int


@router.post("/api/library/correspondence/recheck", response_model=RecheckOut)
def correspondence_recheck(scope: access.AccessScope = Depends(access.current_scope)):
    """Check every document already in the library (uploaded before this check existed); runs in the background."""
    _require_identity_to_write(scope)
    _admin(scope)
    return correspondence_store.recheck_all()


@router.get("/api/library/correspondence/recheck", response_model=RecheckOut)
def correspondence_recheck_progress(
    scope: access.AccessScope = Depends(access.current_scope),
):
    _admin(scope)
    return correspondence_store.recheck_progress()
