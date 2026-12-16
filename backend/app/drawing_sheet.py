"""IS THIS PAGE A DRAWING SHEET? DECIDED PER PAGE FROM THE PAGE'S OWN FEATURES (goal 11 step 1, 16 Dec 2026).

Measured before (16 Dec 2026, read-only on the live library): the drawing decision was made per DOCUMENT from the native text
layer only (`drawing_tags.looks_like_drawing`: a drawing name, or sparse text pages holding three or more tags). Of 179 probable
P&ID pages, 168 were never examined by the line reader, 103 of them in documents judged "not a drawing": their text is drawn as
lines (no text layer) or the drawing sits deep inside a long contract or report. So each PAGE is now judged by what it is:

  * SHEET      a large (A3 or bigger) or landscape page that is drawn (DRAWN_ITEMS or more vector items), a picture
               (PICTURE_SHARE of the page or more), or carries no text layer while holding lines, a picture or recognised text;
  * P&ID WORDS a page whose text layer or recognised (OCR) text names a P&ID or process flow diagram, and that is drawn, a
               picture or has no text layer (a specification page that only MENTIONS a P&ID is no drawing);
  * TAGS       three or more different tags (`drawing_tags.kind_of`) in the text layer OR the recognised text, on a drawn page, or
               on a sparse large or landscape page;
  * TITLE BLOCK three or more title-block fields, one of them a drawing number, on a sparse page with a picture or drawn lines
               (a page whose only picture is a small logo or stamp and that holds almost no lines is a form, not a sheet).
A plain text page (portrait, A4 or Letter, words and few lines) passes none of these. The reason is kept with the page (codes only,
never text). Pure decision (`decide`) on plain values; `measure` reads one page (the caller holds the PDF lock). Local only: no
model, nothing sent. `line_words` turns recognised LINES with their boxes (`ocr.page_lines`) into word boxes for the line reader.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: A3's long side is 1191 pt: a page with a side this long or longer is a sheet size.
SHEET_SIDE = 1150.0
#: A landscape page: wider than high by this factor (as shown).
LANDSCAPE = 1.05
#: Drawn: this many vector items or more (a text page with a ruled table holds a few hundred to a few thousand).
DRAWN_ITEMS = 5000
#: Lines enough to be a drawing at all (a page with no text layer and fewer items is blank, or a picture only).
SOME_ITEMS = 100
TITLE_ITEMS = 1000
PICTURE_SHARE, SOME_PICTURE = 0.3, 0.1
MIN_TEXT_CHARS = 20
#: The drawn items are counted only on a page whose drawing instructions (its content stream and its drawn forms) are at most this
#: many bytes (about 20 bytes an item: some 200,000 items), so the PDF lock is held well under a second; a larger page is not parsed
#: and recorded "too many drawn items to count" with the estimate (bytes / ITEM_BYTES), and counts as drawn.
MAX_MEASURE_BYTES, ITEM_BYTES = 4_000_000, 20
SPARSE_WORDS = 400
MIN_TAGS = 3

SHEET, PID_WORDS, TAGS, TITLE_BLOCK = "sheet", "pid_words", "tags", "title_block"
#: Every reason code, in the order they are tried.
REASONS = (SHEET, PID_WORDS, TAGS, TITLE_BLOCK)

_PID_WORDS = re.compile(
    r"p\s?&\s?[il1]\s?d|piping\s+(?:and|&)\s+instrument|process\s+(?:and|&)\s+instrument|process\s+flow\s+diagram|\bpfd\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Features:
    """What decides a page, as plain values (no text is kept): `items` -1 when not counted (a dense text page, never a sheet)."""

    width: float
    height: float
    items: int
    picture_share: float
    text_chars: int
    text_words: int
    ocr_chars: int = 0
    tags: int = 0
    pid_words: bool = False
    title_fields: int = 0
    drawing_number: bool = False
    #: "" when the items were counted; else "too many drawn items: N" (an estimate, not parsed: `MAX_MEASURE_BYTES`)
    note: str = ""


def _sheet_size(f: Features) -> bool:
    return max(f.width, f.height) >= SHEET_SIDE or f.width >= LANDSCAPE * f.height


def decide(f: Features) -> str | None:
    """The reason the page is a drawing sheet (`REASONS`), or None for a page that is no drawing."""
    drawn = f.items >= DRAWN_ITEMS or bool(f.note)  # a page too large to count is drawn
    picture = f.picture_share >= PICTURE_SHARE
    no_text = f.text_chars < MIN_TEXT_CHARS and (f.items >= SOME_ITEMS or picture or f.ocr_chars >= MIN_TEXT_CHARS)
    sparse = f.text_words <= SPARSE_WORDS
    if _sheet_size(f) and (drawn or picture or no_text):
        return SHEET
    if f.pid_words and (drawn or picture or no_text):
        return PID_WORDS
    if f.tags >= MIN_TAGS and (drawn or (_sheet_size(f) and sparse and f.items >= SOME_ITEMS)):
        return TAGS
    if (f.title_fields >= 3 and f.drawing_number and sparse
            and (picture or f.items >= TITLE_ITEMS or (f.picture_share >= SOME_PICTURE and f.items >= SOME_ITEMS))):  # fmt: skip
        return TITLE_BLOCK
    return None


def _tags(text: str) -> int:
    from .drawing_tags import _PG, _TRIM, kind_of

    return len({w.strip(_TRIM) for w in str(text or "").split() if kind_of(w.strip(_TRIM)) and not _PG.match(w.strip(_TRIM))})


def _shown(page) -> tuple[float, float]:
    r = page.rect  # pymupdf's page.rect is the page as shown (rotation applied)
    return abs(r.width), abs(r.height)


def _picture_share(page) -> float:
    area = abs(page.rect.width * page.rect.height) or 1.0
    covered = 0.0
    for img in page.get_images(full=True):
        for r in page.get_image_rects(img[0]):
            r = r & page.rect
            if not r.is_empty:
                covered += r.width * r.height
    return min(1.0, covered / area)


def measure(page, words: list | None = None, ocr_text: str = "") -> Features:
    """One page's features. `words`: the page's `get_text("words")` when the caller has them. The caller holds the PDF lock. The
    vector items are counted only on a page that could be a sheet (a dense text page of A4 or Letter is never one)."""
    from .aim_review.drawing_pages import DRAWING_NUMBER, title_fields

    words = page.get_text("words") if words is None else words
    text = " ".join(str(w[4]) for w in words)
    width, height = _shown(page)
    both = f"{text}\n{ocr_text or ''}"
    candidate = max(width, height) >= SHEET_SIDE or width >= LANDSCAPE * height or len(words) <= SPARSE_WORDS
    items, note = -1, ""
    if candidate:
        size = _drawing_bytes(page)
        if size > MAX_MEASURE_BYTES:
            items = size // ITEM_BYTES
            note = f"too many drawn items: {items}"
        else:
            items = sum(len(p.get("items") or ()) for p in page.get_cdrawings())
    return Features(
        width=width, height=height, items=items, picture_share=_picture_share(page), text_chars=len(text.strip()),
        text_words=len(words), ocr_chars=len(str(ocr_text or "").strip()), tags=max(_tags(text), _tags(ocr_text)),
        pid_words=bool(_PID_WORDS.search(both)), title_fields=title_fields(both),
        drawing_number=bool(re.search(DRAWING_NUMBER, both.lower())), note=note,
    )  # fmt: skip


def _drawing_bytes(page) -> int:
    """The size of the page's drawing instructions: its content stream and the forms it draws (read as raw bytes, not parsed)."""
    size = len(page.read_contents() or b"")
    for xref, *_rest in page.get_xobjects():
        try:
            size += len(page.parent.xref_stream_raw(xref) or b"")
        except Exception:  # noqa: BLE001 - a form that cannot be read adds nothing; the count is an estimate either way
            continue
    return size


def line_words(lines: list) -> list[tuple]:
    """Recognised lines [(text, (x0, y0, x1, y1))] in page points as words [(x0, y0, x1, y1, word)], the shape `get_text("words")`
    gives: a line of several words is cut along its long side in proportion to the characters (a line drawn upright is cut
    top to bottom). A word's box is therefore an estimate within its line's box."""
    out: list[tuple] = []
    for text, box in lines:
        parts = str(text or "").split()
        if not parts:
            continue
        x0, y0, x1, y1 = (float(v) for v in box)
        if len(parts) == 1:
            out.append((x0, y0, x1, y1, parts[0]))
            continue
        upright = (y1 - y0) > 1.5 * (x1 - x0)
        span = (y1 - y0) if upright else (x1 - x0)
        total = sum(len(p) for p in parts) + len(parts) - 1
        at = 0
        for p in parts:
            a, b = at / total, (at + len(p)) / total
            at += len(p) + 1
            if upright:
                out.append((x0, y0 + a * span, x1, y0 + b * span, p))
            else:
                out.append((x0 + a * span, y0, x0 + b * span, y1, p))
    return out
