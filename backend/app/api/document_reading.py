"""HOW A DOCUMENT WAS READ, page by page: the evidence of the reading (owner, 1 Dec 2026; the review page's evidence viewer).

GET /api/documents/{id}/reading: for each page, the text as read with the METHOD that read it (the file's own text, the local
picture recogniser, a picture reading by Claude), the tables found on it, whether it is mostly equations, and the parts on it
that are not plain text (pictures, equations, text boxes, notes) with what was read from each, how, and what was not
understood. The original page is the existing page-image route.

SCOPED LIKE EVERY OTHER DOCUMENT READ (`require_document`: a document the caller may not read is not found). READ-ONLY: nothing
is read, recognised or sent by this route; it shows what is stored. A count states its boundary (this document).
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from .. import access, schemas
from .. import document_parts as DP
from ..api_utils import reject_unknown_params, require_document
from ..db import connect

router = APIRouter()

#: How a page's text came to be, said plainly.
FROM_FILE, FROM_LOCAL, FROM_CLAUDE, NOT_READ = (
    "text in the file",
    "read by the local picture recogniser",
    "read from the page's picture by Claude (AI, to be checked)",
    "not read: no text and no picture reading",
)
MIN_PAGE_CHARS = 20
MAX_PAGES = 10


class PartRead(BaseModel):
    kind: str
    number: int
    page: int | None
    state: str
    method: str
    model: str
    reason: str
    text: str


class PageRead(BaseModel):
    page: int
    method: str
    characters: int
    text: str
    tables: int
    mostly_equations: bool
    parts: list[PartRead]


class Reading(BaseModel):
    document_id: str
    boundary: str
    total_pages: int
    limit: int
    offset: int
    pages: list[PageRead]
    parts_with_no_page: list[PartRead]
    part_counts: dict[str, dict[str, int]]


def _part(p: dict) -> dict:
    return {"kind": p["kind"], "number": int(p["part_no"]), "page": p["page_no"], "state": p["state"],
            "method": DP.METHOD_WORDS.get(p["method"], p["method"]), "model": p["model"] or "", "reason": p["reason"] or "",
            "text": p["text"] or ""}  # fmt: skip


def _tables(raw) -> int:
    try:
        got = json.loads(raw) if raw else []
    except ValueError:
        return 0
    return len(got) if isinstance(got, list) else 0


def _method(chars: int, engine: str | None, has_ocr: bool) -> str:
    if has_ocr:
        return FROM_CLAUDE if str(engine or "").startswith("claude") else FROM_LOCAL
    return FROM_FILE if chars >= MIN_PAGE_CHARS else NOT_READ


@router.get("/api/documents/{document_id}/reading", response_model=Reading,
            responses={**schemas.ERRORS_404, **schemas.ERRORS_422})  # fmt: skip
def document_reading(
    request: Request,
    document_id: str,
    limit: int = Query(MAX_PAGES, ge=1, le=MAX_PAGES),
    offset: int = Query(0, ge=0),
    scope: access.AccessScope = Depends(access.current_scope),
):
    reject_unknown_params(request, {"limit", "offset"})
    require_document(document_id, scope)
    conn = connect()
    rows = conn.execute(
        """SELECT p.page_no, p.text, p.char_count, p.equation_heavy, p.tables_json,
                  o.text AS ocr_text, o.engine AS ocr_engine, o.tables_json AS ocr_tables
           FROM pages p LEFT JOIN page_ocr o ON o.document_id = p.document_id AND o.page_no = p.page_no AND o.error IS NULL
           WHERE p.document_id = ? ORDER BY p.page_no LIMIT ? OFFSET ?""",
        (document_id, limit, offset),
    ).fetchall()
    total = conn.execute(
        "SELECT COUNT(*) FROM pages WHERE document_id = ?", (document_id,)
    ).fetchone()[0]
    parts = [p for p in DP.current(conn, document_id) if p["kind"] not in DP.TABLE_KINDS]  # the file as it is now, no table rows
    by_page: dict[int | None, list[dict]] = {}
    for p in parts:
        by_page.setdefault(p["page_no"], []).append(_part(p))
    pages = []
    for r in rows:
        ocr = str(r["ocr_text"] or "").strip()
        text = ocr or str(r["text"] or "")
        pages.append({
            "page": int(r["page_no"]), "method": _method(len(text.strip()), r["ocr_engine"], bool(ocr)),
            "characters": len(text.strip()), "text": text, "tables": _tables(r["ocr_tables"] if ocr else r["tables_json"]),
            "mostly_equations": bool(r["equation_heavy"]), "parts": by_page.get(int(r["page_no"]), []),
        })  # fmt: skip
    return {"document_id": document_id, "boundary": "this document", "total_pages": int(total), "limit": limit,
            "offset": offset, "pages": pages, "parts_with_no_page": by_page.get(None, []), "part_counts": DP.counts(parts)}  # fmt: skip


class PartHit(BaseModel):
    document_id: str
    file_sha256: str
    page_no: int | None
    part: str
    kind: str
    says: str | None = None
    part_no: int
    method: str
    how: str
    model: str
    origin: str
    status: str
    label: str
    text: str
    score: float


class PartSearch(BaseModel):
    boundary: str
    hits: list[PartHit]


@router.get("/api/document-parts/search", response_model=PartSearch, responses={**schemas.ERRORS_422})
def document_parts_search(
    request: Request,
    q: str = Query(..., min_length=2, max_length=500),
    limit: int = Query(8, ge=1, le=50),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """What was read from pictures, equations, text boxes and notes that holds the words (package 007): each hit says whether it
    is the author's content read by code or an AI's interpretation (with the app's AI mark), how it was read, the page and the file.
    Only documents the caller may read (rule 5: an intersection, never a widening)."""
    from .. import part_search, states

    reject_unknown_params(request, {"q", "limit"})
    allowed = states.searchable_scope(scope.allowed_document_ids)  # the caller's own scope, only narrowed
    conn = connect()
    hits = part_search.search(conn, q, allowed, limit=limit)
    return {"boundary": "documents you may read; readings of each document's current file only", "hits": hits}
