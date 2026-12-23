"""A document's pages, page images, original file, workbook, chunks and ledger.

Moved out of main.py with no logic change (planner order 73, #692; system map target structure).
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .. import (
    access,
    chunker,
    errors,
    schemas,
    source_page,
    stored_paths,
    word_pages,
    word_render,
)
from .. import applicability as applicability_mod
from .. import evidence_boxes as evidence_boxes_mod
from .. import highlight as highlight_mod
from .. import page_ledger as page_ledger_mod
from .. import pageimage as pageimage_mod
from .. import upload as upload_mod
from .. import workbook as workbook_mod
from ..api_utils import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    reject_unknown_params,
    require_document,
    retrievable_clause,
    validate_retrievable,
)
from ..db import connect
from ..paging import limit_param, offset_param, page_of

router = APIRouter()


#: Media types for the preview surfaces. A CLOSED MAP with an
#: `application/octet-stream` default, never `mimetypes.guess_type`: the
#: filename is user-supplied, and letting it choose the Content-Type is how a
#: document becomes `text/html` and runs in the reader's origin. Only the types
#: this product previews are named, and everything else downloads.
_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    ".xls": "application/vnd.ms-excel",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".tif": "image/tiff",
}


def _media_type_for(filename: str) -> str:
    return _MEDIA_TYPES.get(Path(filename).suffix.lower(), "application/octet-stream")


@router.get("/api/documents/{document_id}/pages", response_model=schemas.PagesResponse,
            responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def document_pages(
    request: Request,
    document_id: str,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    offset: int = Query(0, ge=0),
    scope: access.AccessScope = Depends(access.current_scope),
):
    reject_unknown_params(request, {"limit", "offset"})
    require_document(document_id, scope)
    rows = connect().execute(
        """SELECT page_no, char_count, needs_ocr, equation_heavy, batch_no,
                  substr(text, 1, 300) AS preview
           FROM pages WHERE document_id = ? ORDER BY page_no LIMIT ? OFFSET ?""",
        (document_id, limit, offset),
    ).fetchall()
    total = connect().execute(
        "SELECT COUNT(*) FROM pages WHERE document_id = ?", (document_id,)
    ).fetchone()[0]
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "pages": [
            dict(r) | {
                "needs_ocr": bool(r["needs_ocr"]),
                "equation_heavy": bool(r["equation_heavy"]),
            }
            for r in rows
        ],
    }


@router.get("/api/documents/{document_id}/page-ledger", response_model=schemas.PageLedger,
            responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def document_page_ledger(
    request: Request,
    document_id: str,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Every page of one document with its per-stage outcome (master order B3).

    SCOPED LIKE THE DOCUMENT: out of scope reads as not found. READ-ONLY: the
    ledger is refreshed by ingestion, fact extraction and review runs, never
    by a GET. A document with no ledger rows yet returns an empty list and a
    `pages_total` of null - "not accounted for", never "zero pages".
    Ids, statuses, counts and rule names only; never page text.
    """
    reject_unknown_params(request, set())
    require_document(document_id, scope)
    return {"document_id": document_id,
            "pages": page_ledger_mod.rows(document_id),
            "coverage": page_ledger_mod.coverage(document_id)}


@router.get("/api/documents/{document_id}/applicability",
            response_model=list[schemas.ApplicabilityStatus],
            responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def document_applicability(
    request: Request,
    response: Response,
    document_id: str,
    limit: int | None = limit_param(),
    offset: int = offset_param(),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Every standard in the library, classified for THIS submittal into
    applicable-and-assessable, applicable-but-needs-another-document,
    not-applicable-with-a-reason, or unknown (B5, per the master order).

    READ-ONLY and RECOMPUTED, never a stored verdict - the same reason
    `select()`'s own selection is never persisted as a claim about the
    present without being asked to re-run.
    """
    reject_unknown_params(request, {"limit", "offset"})
    require_document(document_id, scope)
    # optional page; the total is in `X-Total-Count` (order 117 item 5)
    return page_of(
        applicability_mod.applicability_with_reasons(
            document_id, allowed_document_ids=scope.allowed_document_ids
        ),
        limit,
        offset,
        response,
    )


@router.get("/api/documents/{document_id}/original",
            response_class=FileResponse,
            responses={200: {"content": {"application/octet-stream": {}},
                             "description": "The original uploaded bytes"},
                       **schemas.ERRORS_404})
def document_original(
    document_id: str,
    request: Request,
    download: bool = Query(False),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The ORIGINAL uploaded file, byte for byte.

    Serves the preview surfaces (embedded PDF viewer, workbook preview) and the
    "download original" action, which are the same bytes and must not be two
    different answers.

    SCOPED LIKE EVERY OTHER DOCUMENT READ. `require_document` answers 404 for a
    document outside the caller's scope, so this route cannot become the one
    place a caller reaches content they hold no grant for - which is exactly
    what an unauthenticated preview URL would be. Deleting this check is
    mutation M13.

    `Content-Disposition` is `inline` for preview and `attachment` for
    download, and the filename is quoted rather than interpolated raw: a
    filename is user-supplied text and a bare newline in a header is a header
    injection.
    """
    reject_unknown_params(request, {"download"})
    doc = require_document(document_id, scope)
    return original_response(doc, document_id, download)


def original_response(doc, document_id: str, download: bool):
    """The original bytes of a document row the caller has ALREADY been cleared to read (this route's scope check, or the technical-query
    route's check for a mailbox attachment that is not filed into the library yet)."""
    stored = Path(stored_paths.local(doc["stored_path"]))
    # An image upload (#525 slice 2): the bytes uploaded, not the pages read from them.
    stored = upload_mod.image_original(stored) or stored
    if not stored.exists():
        # The row outlived its bytes. Said plainly rather than served as an
        # empty file, which would read as a blank document.
        return JSONResponse(
            status_code=404,
            content={"detail": errors.safe_error(
                errors.NOT_FOUND, source_page.FILE_GONE,
                document_id=document_id)},
        )
    disposition = "attachment" if download else "inline"
    return FileResponse(
        stored,
        media_type=_media_type_for(str(doc["filename"])),
        headers={
            "Content-Disposition": source_page.disposition(disposition, doc["filename"]),
            # Private: this is document content, and a shared cache holding it
            # would outlive the grant that allowed the read.
            "Cache-Control": "private, max-age=0, no-store",
        },
    )


@router.get("/api/documents/{document_id}/workbook",
            response_model=schemas.WorkbookPreview,
            responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def document_workbook(
    document_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """A read-only view of a stored workbook: sheets, and populated cells.

    Scoped like every other document read - `require_document` answers 404
    outside the caller's scope.

    THE ORIGINAL IS NOT TOUCHED. This reads the stored bytes and returns a
    projection of them; `GET .../original` still serves the file itself,
    unchanged. A preview is never the authority for what the workbook says.
    """
    reject_unknown_params(request, set())
    doc = require_document(document_id, scope)
    stored = Path(stored_paths.local(doc["stored_path"]))
    if not str(doc["filename"]).lower().endswith(".xlsx") or not stored.exists():
        # Not a workbook, or the bytes are gone. Both are "there is nothing to
        # preview here", and neither is an error the reader can act on.
        return JSONResponse(
            status_code=404,
            content={"detail": errors.safe_error(
                errors.NOT_FOUND, "no workbook to preview for that document",
                document_id=document_id)},
        )
    try:
        return workbook_mod.read_sheets(stored)
    except workbook_mod.WorkbookError as exc:
        # The file passed upload validation and still cannot be read now.
        # Reported as a 422 about THIS file rather than a 500: nothing is
        # broken on the server.
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, "that workbook could not be read",
            document_id=document_id)) from exc


def _no_page(document_id: str, why: str) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": errors.safe_error(errors.NOT_FOUND, why, document_id=document_id)})


@router.get("/api/documents/{document_id}/pages/{page_no}/image",
            response_class=FileResponse,
            responses={200: {"content": {"image/png": {}}, "description": "Rendered page"},
                       **schemas.ERRORS_404, **schemas.ERRORS_422})
def page_image(
    document_id: str,
    page_no: int,
    request: Request,
    dpi: int = Query(150, ge=50, le=300),
    chunk_id: str | None = Query(None),
    q: str | None = Query(None, max_length=500),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Render one page to PNG on demand, cached by content hash.

    The durable answer to degraded equations and flattened tables: whatever
    the extracted text lost, the reader can see the real page.

    Pass `chunk_id` and `q` together to have the answering span BOXED on the
    image. An engineer who sees the answer outlined on the specification page
    they already know stops having to trust the extraction at all.

    When the span cannot be located the page is returned WITHOUT a box and
    `X-Answer-Located: 0` says so. Never a box in a plausible-looking wrong
    place: one wrong box and no box is ever trusted again.
    """
    reject_unknown_params(request, {"dpi", "chunk_id", "q"})
    doc = require_document(document_id, scope)
    word_note = None
    if source_page.is_word(dict(doc)):
        # A Word document: drawn from its PDF conversion; the answering chunk's own words decide the page (the stored page
        # may differ from the printed layout), else why not
        quote = None
        if chunk_id:
            row = connect().execute(
                "SELECT text FROM chunks WHERE id = ? AND document_id = ?", (chunk_id, document_id)).fetchone()
            quote = (row["text"] or "")[:300] if row else None
        drawn = word_render.draw(dict(doc), page_no, quote)
        if drawn.doc is None:
            return JSONResponse(
                status_code=404,
                content={"detail": errors.safe_error(
                    errors.NOT_FOUND,
                    word_pages.no_image_words(
                        "a Word document has no printed pages; it is cited by heading path and paragraph")
                    if drawn.disabled else drawn.refusal,
                    document_id=document_id)},
            )
        doc, page_no, word_note = drawn.doc, drawn.page, drawn.note
        chunk_id = None  # the boxes below are measured on the original file, never on the conversion

    if source_page.cannot_draw(doc["stored_path"]) == source_page.NO_PAGES:
        return _no_page(document_id, source_page.NO_PAGES)
    rects: list[tuple[float, float, float, float]] = []
    if chunk_id and q:
        # The answering span depends on the QUESTION, so it is recomputed here
        # rather than stored: the same passage highlights differently for two
        # different questions, and passing the text itself would not fit in a
        # URL. Given the chunk and the question, the span is derived by exactly
        # the same code the answer used.
        located = highlight_mod.for_chunk(document_id, chunk_id, q)
        rects = located.get("rects", [])

    try:
        if rects:
            path = pageimage_mod.render_page_with_highlight(doc, page_no, rects, dpi=dpi)
        else:
            path = pageimage_mod.render_page(doc, page_no, dpi=dpi)
    except pageimage_mod.PageOutOfRange as e:
        return _no_page(document_id, str(e))
    except (RuntimeError, OSError):  # the file is gone, damaged or not a PDF: said in words, never a bare 500
        return _no_page(document_id, source_page.cannot_draw(doc["stored_path"]) or source_page.DAMAGED)
    headers = {"Cache-Control": "max-age=86400"}
    if word_note:
        headers["X-Word-Page-Note"] = word_note
    if chunk_id and q:
        # Stated in a header so the caller can say "location could not be
        # confirmed" instead of the reader assuming an unboxed page means the
        # answer is not on it.
        headers["X-Answer-Located"] = "1" if rects else "0"
    return FileResponse(path, media_type="image/png", headers=headers)


class PidReadingOut(BaseModel):
    """A drawing page's structured reading (`app/pid_reading.py`): items with page and box, labelled, and the answer to one question."""

    document_id: str
    page: int
    state: str
    label: str
    method: str | None = None
    picture: str | None = None
    counts: dict = Field(default_factory=dict)
    reading: dict | None = None
    answer: dict | None = None


@router.get("/api/documents/{document_id}/pages/{page_no}/pid", response_model=PidReadingOut,
            responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def page_pid_reading(
    document_id: str,
    page_no: int,
    request: Request,
    line: str | None = Query(None, max_length=80),
    upstream: str | None = Query(None, max_length=80),
    loop: str | None = Query(None, max_length=40),
    tag: str | None = Query(None, max_length=80),
    scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    """The stored structured reading of one drawing page: equipment, valves, instruments, line numbers and connections, each with its
    page and a box in page points (x0, y0, x1, y1 from the top left, as the page image is drawn) so a screen can outline it, and the
    label "AI reading of the drawing, to be checked". One question may be asked of it: `line` (the items on a line), `upstream` (what
    lies upstream of a tag, only along flow arrows that were read), `loop` (the instruments of a loop) or `tag` (one item). Read-only:
    nothing is read or sent here. A document the caller may not read is the same 404 as a missing one."""
    from .. import pid_reading

    reject_unknown_params(request, {"line", "upstream", "loop", "tag"})
    require_document(document_id, scope)
    if not pid_reading.on():
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "the structured drawing reading is switched off on this server", document_id=document_id))
    got = pid_reading.stored(connect(), document_id, page_no)
    if got is None or not got["reading"]:
        return {"document_id": document_id, "page": page_no, "state": "not read yet", "label": pid_reading.LABEL}
    reading = got["reading"]
    answer = None
    if line:
        answer = pid_reading.on_line(reading, line)
    elif upstream:
        answer = pid_reading.upstream_of(reading, upstream)
    elif loop:
        answer = pid_reading.in_loop(reading, loop)
    elif tag:
        answer = {"tag": tag, "item": pid_reading.item(reading, tag)}
    return {"document_id": document_id, "page": page_no, "state": got["state"], "label": pid_reading.label_of(reading),
            "method": got["method"], "picture": got["reason"], "counts": pid_reading.counts(reading), "reading": reading,
            "answer": answer}


class PidLinePageOut(BaseModel):
    page: int
    valves: list[dict] = Field(default_factory=list)
    instruments: list[dict] = Field(default_factory=list)
    equipment: list[dict] = Field(default_factory=list)
    lines: list[dict] = Field(default_factory=list)
    connections: list[dict] = Field(default_factory=list)
    line_item: dict | None = None


class PidTextOnlyOut(BaseModel):
    pages: list[int]
    words: str


class PidLineOut(BaseModel):
    document_id: str
    line: str
    label: str
    pages_with_a_structured_reading: list[int]
    pages: list[PidLinePageOut]
    valves: int
    instruments: int
    text_layer_only_pages: PidTextOnlyOut | None = None
    p_and_id_pages_not_read: list[int] | None = None  # None = unknown (no file checksum), never "none unread"
    words: str


class PidSummaryOut(BaseModel):
    document_id: str
    label: str
    pages: dict[str, dict]
    totals: dict[str, int]
    p_and_id_pages_not_read: list[int] | None = None  # None = unknown (no file checksum), never "none unread"
    words: str


@router.get("/api/documents/{document_id}/pid/line", response_model=PidLineOut, responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def document_pid_line(
    document_id: str,
    request: Request,
    line: str = Query(..., min_length=1, max_length=80),
    scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    """Which valves, instruments and equipment stand on line `line` anywhere in one document (its stored structured P&ID readings,
    page by page), with the P&ID pages that are not read yet said apart. Read-only; a document the caller may not read is a 404."""
    from .. import pid_index, pid_reading

    reject_unknown_params(request, {"line"})
    require_document(document_id, scope)
    if not pid_reading.on():
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "the structured drawing reading is switched off on this server", document_id=document_id))
    with connect() as conn:
        return {"document_id": document_id, **pid_index.document_line(conn, document_id, line)}


@router.get("/api/documents/{document_id}/pid/summary", response_model=PidSummaryOut, responses={**schemas.ERRORS_404})
def document_pid_summary(document_id: str, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """What instruments and valves the stored structured P&ID readings of one document hold, by page and in all (instruments grouped
    by function). Read-only; pages not read yet are listed, never counted as empty."""
    from .. import pid_index, pid_reading

    require_document(document_id, scope)
    if not pid_reading.on():
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "the structured drawing reading is switched off on this server", document_id=document_id))
    with connect() as conn:
        return {"document_id": document_id, **pid_index.document_summary(conn, document_id)}


class PidCompareOut(BaseModel):
    label: str
    only_in_first: list[dict]
    only_in_second: list[dict]
    in_both: list[dict]
    changed: list[dict]
    first: dict
    second: dict
    words: str


@router.get("/api/documents/pid/compare", response_model=PidCompareOut, responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def document_pid_compare(
    request: Request,
    a: str = Query(..., min_length=1, max_length=80),
    b: str = Query(..., min_length=1, max_length=80),
    scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    """Two P&IDs compared by code over their stored structured readings: items in one only, in both, and changed attributes. Pages with no
    reading are listed, never "no difference". Read-only. A document the caller may not read (either one) is the same 404."""
    from .. import pid_index, pid_reading

    reject_unknown_params(request, {"a", "b"})
    require_document(a, scope)  # both are checked before anything is read or said
    require_document(b, scope)
    if not pid_reading.on():
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "the structured drawing reading is switched off on this server"))
    with connect() as conn:
        return pid_index.compare(conn, a, b)


class PidReadNowOut(BaseModel):
    document_id: str
    page: int
    started: bool
    words: str


@router.post("/api/documents/{document_id}/pages/{page_no}/pid/read", response_model=PidReadNowOut,
             responses={**schemas.ERRORS_404})
def page_pid_read_now(
    document_id: str,
    page_no: int,
    scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    """An administrator's "read this drawing page now": its structured reading is made on a background thread (code's part always;
    the picture through the connected Claude app only, behind the library picture lane's own gate and consent record). Nothing is
    read on this request; one page at a time."""
    from .. import pid_reading

    require_document(document_id, scope)
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail="administrators only")
    if not pid_reading.on():
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "the structured drawing reading is switched off on this server", document_id=document_id))
    started = pid_reading.read_later(document_id, page_no, user_id=scope.user_id)
    return {"document_id": document_id, "page": page_no, "started": started,
            "words": "started: the page is being read" if started else "not started: another drawing page is being read"}


class EvidencePageAsk(BaseModel):
    """What to show: a page (or, for a rule book, a clause whose page is looked up) and the words to box on it."""

    model_config = ConfigDict(extra="forbid")
    page: int | None = Field(None, ge=1)
    quote: str | None = Field(None, max_length=4000)
    clause: str | None = Field(None, max_length=80)
    #: A link in a reply: when the whole quote stands on another page than the one stated (or none is stated), open that page and say so.
    find_quote: bool = False


@router.post(
    "/api/documents/{document_id}/evidence-page",
    response_class=FileResponse,
    responses={
        200: {
            "content": {"image/png": {}},
            "description": "The page, with the quote boxed when it was found",
        },
        **schemas.ERRORS_404,
        **schemas.ERRORS_422,
    },
)
def evidence_page(
    document_id: str,
    ask: EvidencePageAsk,
    request: Request,
    dpi: int = Query(150, ge=50, le=300),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """R21 side by side, for a page reference that is not an old-engine finding (a general review's comment or point, a page of
    the page-by-page list, a chat source): one page of one document, with the given quote boxed on it by the SAME code the
    finding's evidence image uses (`highlight.locate` via `evidence_boxes.standard_box`: only shorter pieces of the same text,
    never a looser match). With no page but a clause, the clause's page in this book is found as for a checklist row
    (`evidence_boxes.clause_place`) and the clause's own sentence is boxed.

    THE QUOTE IS IN THE BODY, NEVER IN THE URL (a URL reaches the access log). Read only: nothing is written, no model and no
    network. When nothing can be placed the page comes back WITHOUT a box and `X-Answer-Located: 0` says so; `X-Evidence-Box`
    names the kind of box, `X-Evidence-Page` the page shown, `X-Evidence-Scanned: 1` a page with no text layer.

    Access: the same grant check as the page image (`require_document`): a document the caller may not read is the same 404 as
    one that does not exist.
    """
    reject_unknown_params(request, {"dpi"})
    doc = dict(require_document(document_id, scope))
    word_note = None
    if word := source_page.is_word(doc):
        # A Word file: its pages are drawn from its PDF conversion (the quote decides which page); else why not, in words
        drawn = source_page.word_page(doc, ask.page, ask.quote, ask.find_quote)
        if drawn.doc is None:
            return JSONResponse(
                status_code=404,
                content={"detail": errors.safe_error(
                    errors.NOT_FOUND, word_pages.no_image_words(drawn.refusal or "") if drawn.disabled else drawn.refusal,
                    document_id=document_id)},
            )
        doc, ask, word_note = drawn.doc, ask.model_copy(update={"page": drawn.page}), drawn.note
    doc["stored_path"] = stored_paths.local(doc.get("stored_path"))
    if source_page.cannot_draw(doc["stored_path"]) == source_page.NO_PAGES:
        return _no_page(document_id, source_page.NO_PAGES)
    page_no, text, how = ask.page, ask.quote or "", evidence_boxes_mod.QUOTE
    if ask.find_quote and not word and not (ask.clause or "").strip():
        found = source_page.quoted_page(document_id, page_no, text)
        word_note = source_page.moved_note(page_no, found)
        page_no = found or page_no or 1
    if page_no is None:
        if not (ask.clause or "").strip():
            raise HTTPException(
                status_code=422,
                detail=errors.safe_error(
                    errors.INVALID_PARAMETER,
                    "a page or a clause is needed",
                    document_id=document_id,
                ),
            )
        place = evidence_boxes_mod.clause_place(document_id, ask.clause or "")
        if place is None:
            return JSONResponse(
                status_code=404,
                content={
                    "detail": errors.safe_error(
                        errors.NOT_FOUND,
                        "the clause was not found in this document",
                        document_id=document_id,
                    )
                },
            )
        page_no = place["page"]
        if not text.strip():
            text, how = place["text"] or "", place["how"]
    try:
        rects, box = (
            evidence_boxes_mod.standard_box(text, doc["stored_path"], int(page_no), how)
            if text.strip()
            else ([], None)
        )
        scanned = (
            not rects
            and bool(text.strip())
            and not evidence_boxes_mod.has_text_layer(doc["stored_path"], int(page_no))
        )
        path = (
            pageimage_mod.render_page_with_highlight(doc, int(page_no), rects, dpi=dpi)
            if rects
            else pageimage_mod.render_page(doc, int(page_no), dpi=dpi)
        )
    except pageimage_mod.PageOutOfRange as e:
        return _no_page(document_id, str(e))
    except (RuntimeError, OSError):  # the file is gone, damaged or not a PDF: said in words, never a bare 500
        return _no_page(document_id, source_page.cannot_draw(doc["stored_path"]) or source_page.DAMAGED)
    headers = {
        "Cache-Control": "private, max-age=3600",
        "X-Answer-Located": "1" if rects else "0",
        "X-Evidence-Box": box or "none",
        "X-Evidence-Page": str(page_no),
        "X-Evidence-Scanned": "1" if scanned else "0",
    }
    if word_note:
        headers["X-Word-Page-Note"] = word_note
    return FileResponse(path, media_type="image/png", headers=headers)


@router.get("/api/documents/{document_id}/chunks", response_model=schemas.ChunkPage,
            responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def document_chunks(
    request: Request,
    document_id: str,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    offset: int = Query(0, ge=0),
    retrievable: str = Query("true"),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Chunks for a document.

    retrievable = "true"  (default) only chunks search can see
                  "false"           only the excluded ones, for inspection
                  "all"             everything
    """
    reject_unknown_params(request, {"limit", "offset", "retrievable"})
    require_document(document_id, scope)
    retrievable = validate_retrievable(retrievable)
    clause = retrievable_clause(retrievable)
    conn = connect()
    rows = conn.execute(
        f"""SELECT id, ordinal, page_start, page_end, section, kind, token_count,
                   content_hash, retrievable, quality_flags, locator, text
            FROM chunks WHERE document_id = ?{clause}
            ORDER BY ordinal LIMIT ? OFFSET ?""",
        (document_id, limit, offset),
    ).fetchall()
    total = conn.execute(
        f"SELECT COUNT(*) FROM chunks WHERE document_id = ?{clause}", (document_id,)
    ).fetchone()[0]
    return {
        "total_matching": total,
        "limit": limit,
        "offset": offset,
        "chunks": [dict(r) | {"retrievable": bool(r["retrievable"]),
                              "search_label": (chunker.search_label(r["kind"], r["quality_flags"])
                                               if r["retrievable"] == chunker.LABELLED else None)}
                   for r in rows],
    }


@router.get("/api/documents/{document_id}/excluded", response_model=schemas.ExclusionsResponse,
            responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def document_excluded(
    request: Request,
    document_id: str,
    limit: int = Query(50, ge=1, le=MAX_LIMIT),
    offset: int = Query(0, ge=0),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Everything excluded from search, with the rule that excluded it.

    Nothing is dropped silently: every excluded page and chunk is recorded
    here with its reason and the text that was dropped.
    """
    reject_unknown_params(request, {"limit", "offset"})
    require_document(document_id, scope)
    conn = connect()
    summary = [
        dict(r)
        for r in conn.execute(
            """SELECT scope, rule, COUNT(*) AS count,
                      SUM(text_length) AS characters_dropped,
                      COALESCE(SUM(clause_headings), 0) AS clause_heading_pages
               FROM exclusions WHERE document_id = ?
               GROUP BY scope, rule ORDER BY clause_heading_pages DESC, count DESC""",
            (document_id,),
        )
    ]
    rows = conn.execute(
        """SELECT scope, page_start, page_end, chunk_id, rule, reason,
                  text_length, text_sample, clause_headings
           FROM exclusions WHERE document_id = ?
           ORDER BY clause_headings DESC, page_start, id LIMIT ? OFFSET ?""",
        (document_id, limit, offset),
    ).fetchall()
    total = conn.execute(
        "SELECT COUNT(*) FROM exclusions WHERE document_id = ?", (document_id,)
    ).fetchone()[0]
    return {
        "total": total,
        "summary": summary,
        "limit": limit,
        "offset": offset,
        "excluded": [dict(r) for r in rows],
    }
