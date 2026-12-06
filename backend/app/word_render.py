"""A Word file's pages drawn like a PDF's (owner rule: a Word file shows real page pictures, never an empty viewer).

The .docx is turned into a PDF ONCE per file checksum by local LibreOffice (`vector_convert.docx_to_pdf`: boxed, time-limited, one
at a time, no network, no model) and kept in `<data folder>/word_pdf/<sha256>.pdf`. Pages are then drawn, and the quote boxed, by
the same PDF code as any PDF (`pageimage`, `highlight`, through `pdf_guard`).

PAGE NUMBERS. The page number stored for a Word paper is Word's own (its saved page marks) or a reading part when the file saved
none; LibreOffice lays the file out again, so its page N need not be that page. The quote decides: it is searched on the converted
pages (the stored page first, then the nearest) and THAT page is drawn. When the quote is not found, or none was given, the stored
page is drawn and a note says so plainly ("the page as printed may differ from the Word file's page N"); a wrong page is never
shown silently. No converter, a failure or a time-out is said, never a blank viewer.

Way back: `WORD_PAGE_PICTURES_ENABLED=false` restores "a Word document has no printed pages".
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import highlight, stored_paths, vector_convert
from .config import settings
from .datasheet_inputs import KIND_DOCX, office_kind
from .pdf_guard import open_pdf

log = logging.getLogger(__name__)

#: A failed conversion is not tried again for this long (a time-out costs a minute of CPU each time).
RETRY_AFTER_S = 600
_FAILED: dict[str, tuple[float, str]] = {}
_LOCK = threading.Lock()


@dataclass
class Drawn:
    """What to draw for a Word page: a document row pointing at the converted PDF, the page in it, a note (or None), or why not."""

    doc: dict | None = None
    page: int | None = None
    note: str | None = None
    refusal: str | None = None
    #: The way-back switch is off: callers say what they said before ("no printed pages").
    disabled: bool = False


def note_for(page: int | None) -> str:
    return (
        f"the page as printed may differ from the Word file's page {page}: "
        "the text was not found on it, so the page with the same number is shown"
    )


def folder() -> Path:
    d = settings.data_dir / "word_pdf"
    d.mkdir(parents=True, exist_ok=True)
    return d


def pdf_for(doc: dict) -> tuple[Path | None, str]:
    """(the converted PDF of this Word file, "") or (None, why). Cached by the file's checksum."""
    sha = str(doc.get("sha256") or "")
    source = stored_paths.local(doc.get("stored_path"))
    if not sha or not source or office_kind(source) != KIND_DOCX:
        return None, "this file is not a Word document that can be converted"
    out = folder() / f"{sha}.pdf"
    if out.is_file() and out.stat().st_size > 0:
        return out, ""
    with _LOCK:
        failed = _FAILED.get(sha)
        if failed and time.monotonic() - failed[0] < RETRY_AFTER_S:
            return None, failed[1]
    data, why = vector_convert.docx_to_pdf(Path(source))
    if data is None:
        with _LOCK:
            _FAILED[sha] = (time.monotonic(), why)
        return None, why
    tmp = out.with_name(f".{out.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    return out, ""


def _page_count(pdf: Path) -> int:
    with open_pdf(str(pdf)) as d:
        return int(d.page_count)


def _pages_by_distance(count: int, near: int | None) -> list[int]:
    start = near if near and 1 <= near <= count else 1
    return sorted(range(1, count + 1), key=lambda p: (abs(p - start), p))


def draw(doc: dict, page: int | None, quote: str | None) -> Drawn:
    """The page of a Word file to draw: where its quote is found on the converted pages, else the stored page with a note."""
    if not settings.word_page_pictures_enabled:
        return Drawn(refusal="a Word document has no printed pages", disabled=True)
    pdf, why = pdf_for(doc)
    if pdf is None:
        return Drawn(refusal=f"this Word file's page cannot be drawn: {why}")
    try:
        count = _page_count(pdf)
    except Exception as exc:  # noqa: BLE001 - an unreadable conversion is said, never a blank viewer
        log.info("word render: the converted file could not be opened (%s)", type(exc).__name__)
        return Drawn(refusal="this Word file's page cannot be drawn: the converted file could not be opened")
    row = {**doc, "stored_path": str(pdf), "sha256": f"{doc['sha256']}-word", "pagination": None}
    text = (quote or "").strip()
    if text:
        for candidate in _pages_by_distance(count, page):
            rects, _ = highlight.locate(str(pdf), candidate, text)
            if rects:
                note = None if candidate == page else (
                    f"Word page {page} is page {candidate} in the printed layout" if page else None
                )
                return Drawn(doc=row, page=candidate, note=note)
    if page is None or not 1 <= page <= count:
        return Drawn(refusal=(
            f"page {page} is out of range for this Word file (the printed layout has {count} pages)"
            if page else "no page was given for this Word file"
        ))
    return Drawn(doc=row, page=page, note=note_for(page))
