"""Drawing and sketch pages read as pictures by the connected Claude app (`app/drawing_pictures.py`): an administrator's "read drawing
pages now" for one document, and how far the reading has got (counts only, never a name). Read access narrows (rule 5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import access, drawing_pictures, schemas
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
