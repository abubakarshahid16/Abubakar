"""Routes: an administrator's list of the duplicate documents found (with the evidence), a read-only count, and the two
decisions, confirm and undo, each audited (`duplicate_links`; owner's corrective action 3, 2 Dec 2026). The check itself
runs on the ingestion worker's idle line; it can be paused here and asked to compare everything again.

EVERY ROUTE DEPENDS ON `admin.current_admin`: a non-admin gets the admin surface's silent 404. Nothing here deletes or
merges a document; a decision changes one link's state and writes one event and one audit row.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import admin as admin_mod
from .. import duplicate_links as D
from .. import errors, schemas
from ..api_utils import reject_unknown_params
from ..db import connect
from ..paging import limit_param, offset_param, page_body

router = APIRouter()

Relation = Literal["same_content", "near_same_content", "part_of", "revision_of"]
State = Literal["linked", "suggested", "confirmed", "undone", "withdrawn"]


class LinkSide(BaseModel):
    id: str
    #: the shown name; null when the document is no longer held (the link's record outlives it)
    name: str | None = None
    held: bool
    pages: int | None = None
    number: str | None = None
    revision: str | None = None


class DuplicateLink(BaseModel):
    """One link with its evidence. `document` is the copy, the part or the earlier revision; `other` the document kept,
    the package or the later revision."""

    id: int
    relation: Relation
    state: State
    method: str
    document: LinkSide
    other: LinkSide
    pages_matched: int
    pages_close: int = Field(
        description="pages matched as two readings of one page (a different scan)"
    )
    numbers_differ: bool
    words: str
    found_at: str
    found_by: str
    decided_at: str | None = None
    decided_by: str | None = None


class DuplicateLinkList(BaseModel):
    links: list[DuplicateLink]
    total: int
    limit: int | None = None
    offset: int = 0


class DuplicateProgress(BaseModel):
    """Counts over the whole library, never a name."""

    documents: int
    to_fingerprint: int
    to_check: int
    paused: bool
    switched_on: bool


class DuplicateCounts(BaseModel):
    #: relation -> state -> how many links
    links: dict[str, dict[str, int]]
    progress: DuplicateProgress


class DuplicateDecision(BaseModel):
    id: int
    state: State
    changed: bool


class ScanRequest(BaseModel):
    paused: bool | None = None
    #: compare every document with the library again over idle time (decisions a person made stand)
    check_again: bool = False


class ScanState(BaseModel):
    progress: DuplicateProgress
    to_check_again: int = 0


@router.get(
    "/api/admin/duplicates",
    response_model=DuplicateLinkList,
    responses={**schemas.ERRORS_404, **schemas.ERRORS_422},
)
def admin_duplicates(
    request: Request,
    relation: Relation | None = Query(None),
    state: State | None = Query(None),
    limit: int | None = limit_param(),
    offset: int = offset_param(),
    _actor: dict | None = Depends(admin_mod.current_admin),
):
    """Every link found, newest first, with its evidence: pages matched, number and revision of each document."""
    reject_unknown_params(request, {"relation", "state", "limit", "offset"})
    return page_body("links", D.listing(connect(), relation, state), limit, offset)


@router.get(
    "/api/admin/duplicates/count",
    response_model=DuplicateCounts,
    responses={**schemas.ERRORS_404},
)
def admin_duplicates_count(_actor: dict | None = Depends(admin_mod.current_admin)):
    """Read only: how many links by kind and state, and how far the check of the library is."""
    conn = connect()
    return {"links": D.counts(conn), "progress": D.progress(conn)}


@router.post(
    "/api/admin/duplicates/{link_id}/{action}",
    response_model=DuplicateDecision,
    responses={**schemas.ERRORS_404, **schemas.ERRORS_422},
)
def admin_duplicate_decide(
    link_id: int,
    action: Literal["confirm", "undo"],
    actor: dict | None = Depends(admin_mod.current_admin),
):
    """Confirm a link (it counts, and the automatic check never changes it) or undo it (it no longer counts, and the
    automatic check never makes it again). Audited; nothing else is touched."""
    try:
        out = D.decide(connect(), link_id, action, (actor or {}).get("id"))
    except D.UnknownLink:
        raise HTTPException(
            status_code=404,
            detail=errors.safe_error(errors.NOT_FOUND, "no link with that id"),
        ) from None
    if out["changed"]:
        admin_mod._audit("duplicate_link_confirmed" if action == "confirm" else "duplicate_link_undone", actor,
                         "document_link", str(link_id))  # fmt: skip
    return out


@router.post(
    "/api/admin/duplicates/scan",
    response_model=ScanState,
    responses={**schemas.ERRORS_404, **schemas.ERRORS_422},
)
def admin_duplicate_scan(
    body: ScanRequest, actor: dict | None = Depends(admin_mod.current_admin)
):
    """Pause or resume the check of the library, or ask it to compare everything again (over idle time)."""
    conn = connect()
    D.ensure(conn)
    again = 0
    if body.paused is not None and body.paused != D.paused(conn):
        D.set_paused(conn, body.paused, (actor or {}).get("id"))
        admin_mod._audit(
            "duplicate_scan_paused" if body.paused else "duplicate_scan_resumed",
            actor,
            "duplicate_scan",
            None,
        )
    if body.check_again:
        again = D.recheck_all(conn)
        admin_mod._audit(
            "duplicate_scan_check_again",
            actor,
            "duplicate_scan",
            None,
            detail=f"{again} documents",
        )
    return {"progress": D.progress(conn), "to_check_again": again}
