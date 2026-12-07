"""Drawing and sketch pages read as pictures by the connected Claude app (`app/drawing_pictures.py`): an administrator's "read drawing
pages now" for one document, and how far the reading has got (counts only, never a name). Read access narrows (rule 5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import access, claude_host, drawing_backfill, drawing_pictures, schemas
from ..api_utils import require_document
from ..db import connect

router = APIRouter()


class DrawingPicturesReadNowIn(BaseModel):
    #: The pages to read as pictures (each read even when the page finder would not choose it); none: the document's drawing pages.
    pages: list[int] | None = None


class DrawingPicturesReadNowOut(BaseModel):
    document_id: str
    queued: bool
    pages: list[int] | None
    words: str


class DrawingPicturesProgressOut(BaseModel):
    passes: dict[str, int]
    parts_read_by_the_app: int
    waiting_in_queue: int
    pending: int


def _admin(scope: access.AccessScope) -> None:
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail="administrators only")
    if not drawing_pictures.on():
        raise HTTPException(
            status_code=404,
            detail="reading drawing pages as pictures is switched off on this server",
        )


@router.post(
    "/api/library/drawing-pictures/{document_id}/read",
    response_model=DrawingPicturesReadNowOut,
    responses={**schemas.ERRORS_404},
)
def read_now(
    document_id: str,
    body: DrawingPicturesReadNowIn | None = None,
    scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    """Queue one document the administrator may open: its drawing and sketch pages (or only `pages`) are read as pictures by the
    connected Claude app on the background line, next in turn (the next pages past the automatic limit too; a large or dense sheet
    in parts). This works with the automatic lines off. Nothing is read on this request."""
    require_document(document_id, scope)
    _admin(scope)
    with connect() as conn:
        apart = drawing_pictures.not_eligible(conn, document_id)
    if apart:
        return {
            "document_id": document_id,
            "queued": False,
            "pages": None,
            "words": f"not queued: {apart}",
        }
    pages = (
        sorted({int(n) for n in body.pages if int(n) >= 1})
        if body and body.pages
        else None
    )
    queued = drawing_pictures.enqueue(
        document_id, why=drawing_pictures.WHY_ASKED, user_id=scope.user_id, pages=pages
    )
    words = (
        "queued: its drawing pages are read as pictures next, through the Claude app"
        if queued
        else "not queued"
    )
    return {
        "document_id": document_id,
        "queued": queued,
        "pages": pages,
        "words": words,
    }


class DrawingPicturesStopOut(BaseModel):
    stopped: bool
    words: str


@router.post(
    "/api/library/drawing-pictures/stop",
    response_model=DrawingPicturesStopOut,
    responses={**schemas.ERRORS_404},
)
def stop_now(scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """Stop reading drawing pages as pictures: the request in hand is the last, and what is queued is dropped (a page not reached
    stays "not read yet"). A later read-now starts again. Disconnecting the Claude app stops it too."""
    _admin(scope)
    drawing_pictures.stop()
    return {
        "stopped": True,
        "words": "stopped: nothing more is handed to the Claude app; what was queued is dropped",
    }


@router.get(
    "/api/library/drawing-pictures/progress",
    response_model=DrawingPicturesProgressOut,
    responses={**schemas.ERRORS_404},
)
def progress(scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """How far reading drawing pages as pictures has got over the whole library, for an administrator (counts only)."""
    _admin(scope)
    with connect() as conn:
        return drawing_pictures.progress(conn)


class DrawingReasonOut(BaseModel):
    reason: str
    pages: int


class DrawingStatusOut(BaseModel):
    document_id: str
    #: False: the pages could not be counted (a Word file, or a file that does not open); the counts below are then empty.
    counted: bool
    drawing_pages_found: int | None
    read: int
    not_read: int
    not_read_reasons: list[DrawingReasonOut]
    pid_pages: int
    pid_read: int
    running: bool
    app_connected: bool
    can_start: bool
    words: str


@router.get(
    "/api/library/drawing-pictures/{document_id}/status",
    response_model=DrawingStatusOut,
    responses={**schemas.ERRORS_404},
)
def status_of(
    document_id: str, scope: access.AccessScope = Depends(access.current_scope)
) -> dict:
    """Honest counts for one document the caller may read: drawing pages found, read as pictures, not read (each with its reason),
    and the P&ID pages with their structured readings. Counts and fixed sentences only, never a page's words."""
    require_document(document_id, scope)
    with connect() as conn:
        apart = drawing_pictures.not_eligible(conn, document_id)
        got = drawing_backfill.status(conn, document_id) if not apart else None
    connected = claude_host.ready(claude_host.LIBRARY)[0]
    can = bool(scope.is_admin and drawing_pictures.on() and not apart)
    if apart:
        words = f"not read as pictures: {apart}"
    elif not drawing_pictures.on():
        words = "reading drawing pages as pictures is switched off on this server"
    elif got is None or got["found"] is None:
        words = "the drawing pages of this file could not be counted"
    elif got["found"] == 0:
        words = "no drawing page was found in this document"
    else:
        words = f"{got['read']} of {got['found']} drawing pages are read as pictures"
    got = got or {}
    return {
        "document_id": document_id,
        "counted": got.get("found") is not None,
        "drawing_pages_found": got.get("found"),
        "read": got.get("read", 0),
        "not_read": got.get("not_read", 0),
        "not_read_reasons": got.get("reasons", []),
        "pid_pages": got.get("pid_pages", 0),
        "pid_read": got.get("pid_read", 0),
        "running": drawing_backfill.running(document_id),
        "app_connected": connected,
        "can_start": can,
        "words": words,
    }


@router.post(
    "/api/library/drawing-pictures/{document_id}/start",
    response_model=DrawingPicturesReadNowOut,
    responses={**schemas.ERRORS_404},
)
def start_reading(
    document_id: str, scope: access.AccessScope = Depends(access.current_scope)
) -> dict:
    """ "Read drawings as pictures": every drawing page of one document the administrator may open, then its P&ID pages, are read
    one page at a time on the background line through the connected Claude app (also with the automatic lines off). Pages
    already read are never read again; a blocked file is never handed over. Nothing is read on this request."""
    require_document(document_id, scope)
    _admin(scope)
    with connect() as conn:
        apart = drawing_pictures.not_eligible(conn, document_id)
    if apart:
        return {
            "document_id": document_id,
            "queued": False,
            "pages": None,
            "words": f"not started: {apart}",
        }
    fresh = drawing_backfill.ask(document_id, scope.user_id)
    if not fresh:
        return {
            "document_id": document_id,
            "queued": True,
            "pages": None,
            "words": "already started: its drawing pages are being read one by one",
        }
    return {
        "document_id": document_id,
        "queued": True,
        "pages": None,
        "words": "started: its drawing pages are read one by one through the Claude app, then its P&ID pages",
    }
