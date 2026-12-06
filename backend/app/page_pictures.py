"""THE PICTURE OF A PAGE, OR OF A PART OF IT, FOR A CHAT ANSWER (owner's live test of 7 Dec 2026: a P&ID page asked about "in
detail, not the stored visual summary" could not be looked at, and a whole sheet drawn as one small picture is not legible).

One home for both chat paths: the one-paper answer (`chat_tools.run_look_at_page`) and the investigation over the documents
(`agentic_rag.Loop.tool_look`). A page is drawn whole (`grid` 1) or cut into a grid of 2 x 2 or 3 x 3 overlapping parts, each drawn
on its own at a readable size (long edge `EDGE_PX`, at most `MAX_DPI`), so the small tags and line numbers of a dense drawing can be
read. Parts are numbered row by row from the top left; each says where it sits on the sheet.

Drawing is local (PyMuPDF under the PDF guard); nothing here sends, writes a file or logs a page's content. WHO may see a picture is
decided by the caller, before anything is drawn: the person's read access, the send gate (`claude_approved.refusal`), the lane.
"""

from __future__ import annotations

import base64
import math
from dataclasses import dataclass

#: The grids a page may be cut into (1: the whole page).
GRIDS = (1, 2, 3)
#: The long edge of one drawn picture (the size the reader is given), the highest resolution, and the overlap of neighbouring parts.
EDGE_PX = 1568
MAX_DPI = 200
OVERLAP = 0.08
#: The most pictures one request may carry (`aim_review.host_queue.MAX_IMAGES`).
PER_CALL = 4
#: Said beside every picture a model looked at, and beside every point an answer takes from one (rule 4: never the document's words).
VISUAL_WORDS = "AI visual reading, not verified against text"


class NotDrawn(Exception):
    """The picture could not be drawn; the message is plain words for the model and the person (never a path, never content)."""


@dataclass(frozen=True)
class Picture:
    png: bytes
    page: int
    part: int  # 0: the whole page
    parts: int  # how many parts the page was cut into (1: whole)
    place: tuple[float, float, float, float]  # x0, x1, y0, y1 in % of the sheet

    def words(self) -> str:
        if not self.part:
            return f"the whole of page {self.page}"
        x0, x1, y0, y1 = self.place
        return (f"part {self.part} of {self.parts} of page {self.page} (x {x0:.0f}-{x1:.0f}% and y {y0:.0f}-{y1:.0f}% of the "
                "sheet; neighbouring parts overlap a little)")  # fmt: skip

    def data(self) -> str:
        return base64.b64encode(self.png).decode("ascii")

    def block(self) -> dict:
        """The picture as a Messages-API image block (what a tool result carries)."""
        return {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/png",
                "data": self.data(),
            },
        }

    def page_image(self):
        from .reasoning_provider import PageImage

        return PageImage(media_type="image/png", data=self.data(), width=0, height=0)


def boxes(rect, grid: int) -> list[tuple[float, float, float, float]]:
    """The `grid` x `grid` overlapping parts of a sheet (x0, y0, x1, y1 in points), row by row from the top left."""
    w, h = rect.width / grid, rect.height / grid
    pad_w, pad_h = (w * OVERLAP, h * OVERLAP) if grid > 1 else (0.0, 0.0)
    return [(max(rect.x0, rect.x0 + c * w - pad_w), max(rect.y0, rect.y0 + r * h - pad_h),
             min(rect.x1, rect.x0 + (c + 1) * w + pad_w), min(rect.y1, rect.y0 + (r + 1) * h + pad_h))
            for r in range(grid) for c in range(grid)]  # fmt: skip


def asked(grid, parts) -> tuple[int, list[int], list[int]]:
    """(grid, the parts drawn now, the parts asked for but left for another call). A grid outside 1-3 is NotDrawn; no parts asked:
    every part; a part outside the grid is NotDrawn; at most PER_CALL are drawn in one call."""
    try:
        grid = int(grid if grid is not None else 1)
    except (TypeError, ValueError):
        raise NotDrawn("grid is 1 (the whole page), 2 or 3") from None
    if grid not in GRIDS:
        raise NotDrawn("grid is 1 (the whole page), 2 or 3")
    total = grid * grid
    if grid == 1:
        return 1, [0], []
    if parts is None or parts == []:
        wanted = list(range(1, total + 1))
    else:
        raw = parts if isinstance(parts, list) else [parts]
        try:
            wanted = list(dict.fromkeys(int(p) for p in raw))
        except (TypeError, ValueError):
            raise NotDrawn(f"parts are numbers from 1 to {total}") from None
        if any(not 1 <= p <= total for p in wanted):
            raise NotDrawn(f"parts are numbers from 1 to {total}")
    return grid, wanted[:PER_CALL], wanted[PER_CALL:]


def is_word_file(filename: str | None) -> bool:
    return str(filename or "").lower().endswith((".docx", ".dotx", ".doc"))


def draw(
    path, page_no: int, *, grid: int = 1, parts: list[int] | None = None
) -> list[Picture]:
    """The pictures asked for of one page of a PDF file. `parts` as `asked` returned them ([0]: the whole page)."""
    import pymupdf

    from . import part_reading
    from .pdf_guard import open_pdf

    try:
        page_no = int(page_no)
    except (TypeError, ValueError):
        raise NotDrawn("a page is asked by its number, such as 3") from None
    drawn: list[tuple[int, bytes, tuple]] = []
    try:
        with open_pdf(str(path)) as pdf:
            if not 1 <= page_no <= pdf.page_count:
                raise NotDrawn(f"this document has no page {page_no}")
            page = pdf.load_page(page_no - 1)
            rect = page.rect
            if rect.width <= 0 or rect.height <= 0:
                raise NotDrawn("this page has no size to draw")
            cut = boxes(rect, grid)
            for k in parts or [0]:
                box = (rect.x0, rect.y0, rect.x1, rect.y1) if k == 0 else cut[k - 1]
                side = max(box[2] - box[0], box[3] - box[1])
                dpi = max(36, min(MAX_DPI, math.floor(EDGE_PX * 72 / side)))
                pix = page.get_pixmap(clip=pymupdf.Rect(*box), dpi=dpi, alpha=False)
                place = (100 * (box[0] - rect.x0) / rect.width, 100 * (box[2] - rect.x0) / rect.width,
                         100 * (box[1] - rect.y0) / rect.height, 100 * (box[3] - rect.y0) / rect.height)  # fmt: skip
                drawn.append((k, pix.tobytes("png"), place))
    except NotDrawn:
        raise
    except Exception as exc:  # noqa: BLE001 - a file that cannot be opened or drawn is said, never raised as a fault
        raise NotDrawn(f"the page could not be drawn ({type(exc).__name__})") from None
    out = []
    for k, raw, place in drawn:
        png, why = part_reading.to_png(raw)  # no larger than a request may carry
        if png is None:
            raise NotDrawn(f"the picture could not be prepared: {why}")
        out.append(
            Picture(
                png=png,
                page=page_no,
                part=k,
                parts=1 if k == 0 else grid * grid,
                place=place,
            )
        )
    return out
