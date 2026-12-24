"""GET /api/reviews/paper-picker: every paper the caller may read, in six groups, with no cap (owner correction C.10, 6 Dec 2026).

Read only. The caller's access scope decides which papers exist here (intersection, never union); rule books are listed in their own last group (Standards); only the CRS template is left out. Ids, names, numbers and titles
only: no document text.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from .. import access, paper_picker
from ..api_utils import reject_unknown_params

router = APIRouter()


class PickerItemOut(BaseModel):
    id: str
    name: str
    #: the automatic file name, which a person's rename never changes
    file_name: str | None = None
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
    return paper_picker.picker(scope, ("CRS_TEMPLATE",))


class PaperFindOut(BaseModel):
    #: the papers found, best first
    ids: list[str]
    #: no paper has every word that was typed: these miss one of them
    partial: bool


@router.get("/api/reviews/paper-picker/find", response_model=PaperFindOut)
def find_review_paper(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    """The words typed into "Find a document", looked for as the Documents page looks for them."""
    reject_unknown_params(request, {"q"})
    return paper_picker.found(scope, q)
