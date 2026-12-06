"""GET /api/reviews/paper-picker: every paper the caller may read, in five groups, with no cap (owner correction C.10, 6 Dec 2026).

Read only. The caller's access scope decides which papers exist here (intersection, never union); a rule book and the CRS template are
never a paper under review, so they are left out (the same roles the review page has always left out). Ids, names, numbers and titles
only: no document text.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from .. import access, paper_picker
from ..api_utils import reject_unknown_params
from .upload_role_suggestion import NOT_A_PAPER_ROLES

router = APIRouter()


class PickerItemOut(BaseModel):
    id: str
    name: str
    number: str | None = None
    title: str | None = None
    role: str | None = None


class PickerGroupOut(BaseModel):
    name: str
    #: always the length of `items`
    count: int
    items: list[PickerItemOut]


class PaperPickerOut(BaseModel):
    groups: list[PickerGroupOut]
    total: int
    #: whose documents the total counts, in words
    boundary: str


@router.get("/api/reviews/paper-picker", response_model=PaperPickerOut)
def review_paper_picker(
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    reject_unknown_params(request, set())
    return paper_picker.picker(scope, tuple(NOT_A_PAPER_ROLES))
