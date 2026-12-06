"""Tags on drawings, by tag (`app/drawing_tags.py`): where a tag stands on the drawings the caller may read, with its page and
rectangle, and every tag read on one document. Local only; read access narrows everything (rule 5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from .. import access, drawing_tags, schemas
from ..db import connect
from ..api_utils import require_document

router = APIRouter()


class TagHit(BaseModel):
    document_id: str
    filename: str | None = None
    page_no: int
    tag: str
    kind: str
    kind_words: str
    drawing: bool
    rect: list[float]
    how: str
    where: str


class TagSearchOut(BaseModel):
    tag: str
    hits: list[TagHit]
    not_read_yet: int
    not_read_words: str | None


class DocumentTagsOut(BaseModel):
    document_id: str
    state: str | None
    pages_read: int | None
    pages_no_text: int | None
    tags: list[TagHit]


class BackfillOut(BaseModel):
    looked_at: int
    #: documents whose pages were read for drawing tags (a page property: a contract or a standard may hold a drawing page) -
    #: NOT how many documents ARE drawings; that is `drawing_documents` / `pid_documents`, the one count by kind (owner C.6)
    drawings_read: int
    not_a_drawing_by_first_20_pages: int
    failed: int
    tags: int
    pending: int
    drawing_documents: int | None = None
    pid_documents: int | None = None
    kind_boundary: str | None = None


@router.get("/api/library/drawing-tags/backfill", response_model=BackfillOut, responses={**schemas.ERRORS_404})
def backfill_progress(scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """How far the idle-time backfill of drawing tags has got, for an administrator: counts over the whole library, never a name."""
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail="administrators only")
    if not drawing_tags.enabled():
        raise HTTPException(status_code=404, detail="tags on drawings are switched off on this server")
    from .. import document_register_list

    counted = document_register_list.kind_counts(scope.allowed_document_ids)
    by = {row["kind"]: row["count"] for row in counted["by_kind"]}
    with connect() as conn:
        return {**drawing_tags.backfill_progress(conn), "drawing_documents": by["drawing"], "pid_documents": by["pid"],
                "kind_boundary": counted["boundary"]}


def _named(conn, hits: list[dict]) -> list[dict]:
    names = {}
    for h in hits:
        if h["document_id"] not in names:
            row = conn.execute("SELECT filename FROM documents WHERE id = ?", (h["document_id"],)).fetchone()
            names[h["document_id"]] = row[0] if row else None
    return [{**h, "filename": names[h["document_id"]], "where": drawing_tags.where_words(h), "kind_words": drawing_tags.kind_words(h["kind"])}
            for h in hits]  # fmt: skip


@router.get("/api/library/drawing-tags", response_model=TagSearchOut, responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def search_tags(tag: str = Query(..., min_length=3, max_length=60), scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """Where a tag ("FIC-101", "P-101", '6"-P-1001-A1A') stands, among the tags already read from the documents the caller may read:
    document, page, rectangle and how it was read. Reads nothing (tags are read at ingestion, or by POST .../{id}/read); the drawings
    not read yet are counted."""
    if not drawing_tags.enabled():
        raise HTTPException(status_code=404, detail="tags on drawings are switched off on this server")
    with connect() as conn:
        found = drawing_tags.find(conn, tag, scope.allowed_document_ids)
        n = found["not_read_yet"]
        return {"tag": tag, "hits": _named(conn, found["hits"]), "not_read_yet": n,
                "not_read_words": drawing_tags.unread_words(n)}  # fmt: skip


def _listing(conn, document_id: str) -> dict:
    state = (drawing_tags.read_state(conn, document_id) or {}) if drawing_tags._current(conn, document_id) else {}
    return {"document_id": document_id, "state": state.get("state") or "not read yet", "pages_read": state.get("pages_read"),
            "pages_no_text": state.get("pages_no_text"), "tags": _named(conn, drawing_tags.tags_of(conn, document_id))}  # fmt: skip


@router.get("/api/library/drawing-tags/{document_id}", response_model=DocumentTagsOut, responses={**schemas.ERRORS_404})
def document_tags(document_id: str, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """Every tag read on one drawing the caller may read, as kept for its current file (a GET reads nothing new: "not read yet")."""
    require_document(document_id, scope)
    if not drawing_tags.enabled():
        raise HTTPException(status_code=404, detail="tags on drawings are switched off on this server")
    with connect() as conn:
        return _listing(conn, document_id)


@router.post("/api/library/drawing-tags/{document_id}/read", response_model=DocumentTagsOut, responses={**schemas.ERRORS_404})
def read_document_tags(document_id: str, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """Read one drawing's tags now (its current file) and list them."""
    require_document(document_id, scope)
    if not drawing_tags.enabled():
        raise HTTPException(status_code=404, detail="tags on drawings are switched off on this server")
    with connect() as conn:
        drawing_tags.read_document(conn, document_id)
        state = drawing_tags.read_state(conn, document_id) or {}
        return {"document_id": document_id, "state": state.get("state"), "pages_read": state.get("pages_read"),
                "pages_no_text": state.get("pages_no_text"), "tags": _named(conn, drawing_tags.tags_of(conn, document_id))}  # fmt: skip
