"""THE PAGES OF A PDF PAPER THAT HOLD MORE THAN THEIR TEXT, read as pictures by the connected Claude app (owner, 1 Dec 2026).

A page's text layer does not hold a drawing, a diagram, a graph, a picture, or an equation set as a picture; a scanned page
holds no text at all. Code finds those pages LOCALLY, from the file (`candidates`: no model):
    no_text     fewer than 20 characters of text (a scan, or a page that is one picture);
    image       a picture stored on the page that covers a real share of it (a small logo does not count, nor a picture
                printed on most pages of the file: a letterhead or a background);
    drawn       many curved or slanted strokes of some length (a diagram, a graph, a drawing; the straight rules of a table
                and small bullets or rounded corners do not count);
    equations   the upload marked the page as mostly equations.
In a run the connected Claude app answers, each such page is rendered and handed over as an image with the step
`part_reading.STEP`, after the paper's own send gate, and the reading is kept in `document_parts` (kind "page_picture", number =
the page) and added to the page under its label. At most `review_pages()` pages a review (every one on the MCP lane, up to a
guard; `MAX_PAGES` elsewhere); a page past the limit, and every such
page in a run that reads no pictures (Local only, the Claude API), is named in the not-read list ("figure_part_not_read").

All PDF work goes through `pdf_guard`. Nothing here logs document text.
"""

from __future__ import annotations

import base64
import logging
import sqlite3

from app import document_parts as DP
from app import part_reading as PR

log = logging.getLogger(__name__)

KIND = "page_picture"
MAX_PAGES = 20
MIN_PAGE_CHARS = 20
#: A stored picture counts when it covers at least this share of the page; smaller ones are logos and stamps.
MIN_IMAGE_SHARE = 0.06
#: Curved or slanted strokes on a page before it counts as drawn (a table's rules are straight and level).
MIN_DRAWN_STROKES = 24
#: A stroke shorter than this (points) is a bullet, a corner or a dot, not part of a drawing.
MIN_STROKE_PT = 8.0
NO_TEXT, IMAGE, DRAWN, EQUATIONS = "no_text", "image", "drawn", "equations"
ASKED = "asked"  # a page a person chose to have read as a picture
PAGE_NOTE = (
    " This picture is ONE WHOLE PAGE of the paper. {text} Give the reading for every drawing, diagram, graph, picture and "
    "equation on the page, each under its own short heading; for a table, give it only when its rows and columns matter and "
    'plain text would lose them. A page that holds only running text: kind "other" and an empty reading.'
)
HAS_TEXT = "Its plain text was already read by code, so do not repeat running text."
NO_TEXT_NOTE = "It has no text layer (a scan or a picture): first transcribe ALL its text exactly, line by line."


def review_pages() -> int:
    """The pages ONE review reads as pictures: every candidate on the MCP lane (`mcp_sizes`, USD 0; at most its guard of
    `PICTURE_PAGES`), else `MAX_PAGES` (also the idle-time library pass's own limit, `drawing_pictures`, unchanged)."""
    from .mcp_sizes import PICTURE_PAGES, on

    return PICTURE_PAGES if on() else MAX_PAGES


def _why(
    page, text: str, equation_heavy: bool, common: frozenset = frozenset()
) -> str | None:
    if len(text.strip()) < MIN_PAGE_CHARS:
        return NO_TEXT
    area = abs(page.rect.width * page.rect.height) or 1.0
    for img in page.get_images(full=True):
        if img[0] in common:
            continue  # the same picture on most pages: a letterhead or a background, not this page's content
        for r in page.get_image_rects(img[0]):
            r = r & page.rect
            if not r.is_empty and r.width * r.height / area >= MIN_IMAGE_SHARE:
                return IMAGE
    strokes = 0
    # raw tuples: a dense CAD sheet is not turned into PyMuPDF objects item by item
    for path in page.get_cdrawings():
        for it in path.get("items", ()):
            if it[0] == "c":
                a, b = it[1], it[4]
            elif (
                it[0] == "l"
                and abs(it[1][0] - it[2][0]) > 1
                and abs(it[1][1] - it[2][1]) > 1
            ):
                a, b = it[1], it[2]
            else:
                continue
            if abs(a[0] - b[0]) + abs(a[1] - b[1]) >= MIN_STROKE_PT:
                strokes += 1
                if strokes >= MIN_DRAWN_STROKES:
                    return DRAWN
    return EQUATIONS if equation_heavy else None


#: The last few answers of `candidates`, by what the answer depends on: the file's identity (path, size, modified time), the pages the
#: upload marked as equations, which pages hold `MIN_PAGE_CHARS` or more of text, and the caller's `extra`, `only` and `skip`. A large
#: drawing set takes tens of seconds to measure page by page, and the pre-start plan, the run and the idle pass ask it again. A
#: changed file or changed text has another key, so a stale answer is never served.
_KEEP = 6
_ANSWERS: dict[tuple, list[tuple[int, str]]] = {}


def candidates(
    conn, paper_id: str, path, pages: dict[int, str], extra=None, only=None, skip=()
) -> list[tuple[int, str]]:
    """[(page, why)] of the pages that hold more than their text (see `_candidates_read`), the answer kept by what it depends on."""
    from pathlib import Path

    try:
        st = Path(str(path)).stat()
        heavy = frozenset(int(r[0]) for r in conn.execute(
            "SELECT page_no FROM pages WHERE document_id = ? AND COALESCE(equation_heavy, 0) = 1", (paper_id,)))  # fmt: skip
        key = (
            str(path), st.st_size, st.st_mtime_ns, heavy,
            frozenset(n for n, t in pages.items() if len(str(t or "").strip()) >= MIN_PAGE_CHARS),
            tuple(sorted((extra or {}).items())),
            None if only is None else frozenset(only),
            frozenset(skip),
        )  # fmt: skip
        hash(key)
    except (
        OSError,
        sqlite3.Error,
        TypeError,
        ValueError,
    ):  # nothing to key on: measure as before
        return _candidates_read(conn, paper_id, path, pages, extra, only, skip)
    kept = _ANSWERS.get(key)
    if kept is not None:
        return list(kept)
    got = _candidates_read(conn, paper_id, path, pages, extra, only, skip)
    while len(_ANSWERS) >= _KEEP:
        _ANSWERS.pop(next(iter(_ANSWERS)), None)
    _ANSWERS[key] = list(got)
    return list(got)


def _candidates_read(
    conn, paper_id: str, path, pages: dict[int, str], extra=None, only=None, skip=()
) -> list[tuple[int, str]]:
    """[(page, why)] of the pages that hold more than their text, in page order. `extra`: {page: why} the caller already knows are
    drawings (a page too dense for the code's line reader, a page of a document classed as a drawing): candidates as they are,
    never measured again. `only`: the pages a person chose (each a candidate, measured or not); `skip`: pages the caller reads
    itself. Local; every PDF call under the PDF guard."""
    extra = extra or {}
    from app import pdf_guard

    heavy = {int(r[0]) for r in conn.execute(
        "SELECT page_no FROM pages WHERE document_id = ? AND COALESCE(equation_heavy, 0) = 1", (paper_id,))}  # fmt: skip
    out = []
    with pdf_guard.opened(str(path)) as pdf:
        with pdf_guard.held():
            count = pdf.page_count
            seen: dict[int, int] = {}
            for n in range(count):
                for xref in {img[0] for img in pdf.load_page(n).get_images(full=True)}:
                    seen[xref] = seen.get(xref, 0) + 1
        common = frozenset(x for x, k in seen.items() if count >= 4 and 2 * k > count)
        for n in range(1, count + 1):
            if n in skip or (only is not None and n not in only):
                continue
            if n in extra:
                out.append((n, extra[n]))
                continue
            with pdf_guard.held():
                why = _why(
                    pdf.load_page(n - 1), str(pages.get(n) or ""), n in heavy, common
                )
            if why or only is not None:
                out.append((n, why or ASKED))
    return out


def _png(path, page_no: int) -> bytes | None:
    """The page as a PNG that fits a review step (`part_reading.to_png`), or None when it cannot be made to fit."""
    from app import pdf_guard, vision_reader

    with pdf_guard.opened(str(path)) as pdf, pdf_guard.held():
        raw = base64.b64decode(vision_reader.render(pdf.load_page(page_no - 1)).data)
    return PR.to_png(raw)[0]


#: A reading made with the enlarged parts beside the whole page says so in its `model` (`CLOSE_TAG`); an older one is read again once
#: by a reader that gives them (`close_ups`).
CLOSE_TAG = "with close-ups"
CLOSE_NOTE = (
    " The FIRST picture is the whole page. The other {n} picture(s) are parts of the SAME page drawn larger; parts may overlap. Read the "
    "small tags, sizes, materials and marks from the larger parts, and where each one sits from the whole page. Give ONE reading."
)
#: The most enlarged parts beside the whole page (a request carries at most `host_queue.MAX_IMAGES` pictures).
MAX_CLOSE = 3
CLOSE_EDGE_PX, CLOSE_DPI = 1568, 300


def close_ups(path, page_no: int) -> list[bytes]:
    """The page's diagrams drawn larger (22 Dec 2026: on a live query page a diagram reached the reader 460 px wide, and a crossed-out
    material and a small label were missed): each large picture on the page on its own, up to its own detail; a page with none (a
    drawn sheet), its long side in three overlapping parts. [] when the whole page already shows as much. Local, under the PDF guard."""
    import pymupdf

    from app import pdf_guard, vision_reader

    out: list[bytes] = []
    with pdf_guard.opened(str(path)) as pdf, pdf_guard.held():
        page = pdf.load_page(page_no - 1)
        sheet = page.rect
        whole = min(
            vision_reader.MAX_DPI,
            vision_reader.MAX_EDGE_PX * 72 / max(sheet.width, sheet.height, 1),
        )
        found = []
        for img in page.get_images(full=True):
            for r in page.get_image_rects(img[0]):
                # placed on the unturned page; the sheet and the crop are the page as shown
                r = (r * page.rotation_matrix).normalize() & sheet
                if (
                    not r.is_empty
                    and r.width * r.height / (abs(sheet.width * sheet.height) or 1)
                    >= MIN_IMAGE_SHARE
                ):
                    found.append(
                        (
                            r,
                            72 * max(img[2], img[3]) / max(r.width, r.height, 1),
                        )
                    )
        found.sort(key=lambda f: -f[0].width * f[0].height)
        cover = (
            bool(found)
            and found[0][0].width * found[0][0].height
            >= 0.8 * sheet.width * sheet.height
        )
        if found and not cover:
            boxes = found[:MAX_CLOSE]
        else:  # one drawn sheet, or a scan of one: three parts along its long side, a tenth more on each side
            detail = found[0][1] if cover else CLOSE_DPI
            wide = sheet.width >= sheet.height
            step = (sheet.width if wide else sheet.height) / MAX_CLOSE
            boxes = []
            for k in range(MAX_CLOSE):
                a, b = (k - 0.1) * step, (k + 1.1) * step
                box = pymupdf.Rect(sheet.x0 + a, sheet.y0, sheet.x0 + b, sheet.y1) if wide else pymupdf.Rect(
                    sheet.x0, sheet.y0 + a, sheet.x1, sheet.y0 + b)  # fmt: skip
                boxes.append((box & sheet, detail))
        for box, detail in boxes:
            dpi = int(
                min(
                    CLOSE_DPI,
                    detail,
                    CLOSE_EDGE_PX * 72 / max(box.width, box.height, 1),
                )
            )
            if dpi < 1.15 * whole:
                continue  # the whole page shows it as well
            out.append(page.get_pixmap(clip=box, dpi=dpi, alpha=False).tobytes("png"))
    return [png for raw in out if (png := PR.to_png(raw)[0]) is not None]


def _older(row: dict | None, why: str) -> bool:
    """A diagram page's reading made before close-ups were given."""
    return (
        bool(row)
        and row["state"] == DP.READ
        and why in (IMAGE, DRAWN, NO_TEXT)
        and CLOSE_TAG not in str(row.get("model") or "")
    )


def read(
    conn,
    paper_id: str,
    path,
    paper,
    model,
    sha: str,
    by_host: bool,
    cancelled=None,
    extra=None,
    only=None,
    skip=(),
) -> list[dict]:
    """The not-read entries for the pages whose picture part has no reading after this pass ([] when every one was read).
    With `by_host`: each candidate page without a final reading is handed to the connected Claude app and stored. `cancelled`:
    the run's Stop, asked before each page."""
    found = candidates(conn, paper_id, path, paper.pages, extra, only, skip)
    if extra:
        # the pages a caller knows are drawings are read first, so the page limit never leaves them behind ordinary picture pages
        found.sort(key=lambda c: (c[0] not in extra, c[0]))
    have = DP.state_of(DP.of(conn, paper_id, sha))
    stopped, asked = "", 0
    for n, why in found:
        row = have.get((KIND, n))
        again = bool(getattr(model, "close_ups", False)) and _older(row, why)
        if not by_host or (
            row and row["state"] in (DP.READ, DP.NO_TEXT, DP.NOT_READABLE) and not again
        ):
            continue
        if not stopped and cancelled is not None and cancelled():
            stopped = "not read: the review was stopped"
        if stopped or asked >= review_pages():
            reason = (
                stopped
                or f"past the limit of {review_pages()} pages read as pictures in one review"
            )
            if not again:  # an older reading stands until a better one is there
                _keep(conn, paper_id, n, DP.REFUSED, sha, reason=reason)
            continue
        png = _png(path, n)
        if png is None:
            if not again:
                _keep(conn, paper_id, n, DP.NOT_READABLE, sha, reason=PR.WHY_HUGE)
            continue
        asked += 1
        # no text layer (measured so, or a drawing page the caller found with none): the app transcribes its text too
        # a scanned page (`paper.scanned`) is transcribed too: its text layer or recognised text may be garbled (`misread`)
        blank = (
            why == NO_TEXT
            or len(str(paper.pages.get(n) or "").strip()) < MIN_PAGE_CHARS
            or (_scan_copy_on() and n in (getattr(paper, "scanned", None) or set()))
        )
        note = PAGE_NOTE.format(text=NO_TEXT_NOTE if blank else HAS_TEXT)
        parts = (
            _parts(path, n)
            if getattr(model, "close_ups", False) and why != EQUATIONS
            else []
        )
        note += CLOSE_NOTE.format(n=len(parts)) if parts else ""
        try:
            answer = model.ask(step=PR.STEP, model="", system=PR.SYSTEM + note, cached=None, prompt=f"This is page {n} of the paper. Read it.",
                               carries={paper_id}, max_tokens=PR.MAX_OUTPUT_TOKENS, images=(png, *parts))  # fmt: skip
        except Exception as exc:  # noqa: BLE001 - a refusal or a break of the lane: this page and the rest say so
            log.info("figure pages: stopped (%s)", type(exc).__name__)
            stopped = f"not read: the picture reader stopped ({type(exc).__name__})"
            if not again:
                _keep(conn, paper_id, n, DP.REFUSED, sha, reason=stopped)
            continue
        text, _kind = PR.said(answer)
        if again and not text:
            text = str(
                row["text"]
            )  # nothing new came back: the older reading stands, and is not asked again
        used = model.meter.calls[-1].model if model.meter.calls else ""
        if getattr(model, "close_ups", False):
            used = f"{used[:60]}; {CLOSE_TAG}"
        _keep(conn, paper_id, n, DP.READ if text else DP.NO_TEXT, sha, text=text, model=used,
              reason="" if text else "the page's picture holds nothing more than its text")  # fmt: skip
    have = DP.state_of(DP.of(conn, paper_id, sha))
    return [{"where": f"page {n}", "why": "figure_part_not_read"} for n, why in found
            if why != NO_TEXT and have.get((KIND, n), {}).get("state") not in (DP.READ, DP.NO_TEXT)]  # fmt: skip


def _parts(path, page_no: int) -> list[bytes]:
    try:
        return close_ups(path, page_no)
    except Exception as exc:  # noqa: BLE001 - the whole page is still read
        log.info("figure pages: no close-ups (%s)", type(exc).__name__)
        return []


def _scan_copy_on() -> bool:
    from .paper import _picture_first_on

    return _picture_first_on()


def _keep(
    conn,
    paper_id: str,
    page: int,
    state: str,
    sha: str,
    text: str = "",
    model: str = "",
    reason: str = "",
) -> None:
    with conn:
        DP.put(conn, paper_id, KIND, page, method=DP.CLAUDE_MCP, state=state, text=text, page_no=page, model=model,
               reason=reason, file_sha256=sha)  # fmt: skip
