"""THE one input of the general review: a paper's page texts, for the paper as the app stored it (its row in `documents`, its
`pages` and `page_ocr`), never from a folder. Nothing about the paper's kind is learnt here.

READING ORDER. Ingestion stores `get_text("text")`, which follows the PDF's content stream. A PDF whose fields were filled in or
edited after it was made has the added text at the END of the stream: the label "Set pressure psig" sits mid-page with its value
missing and the value stands alone at the bottom, so the judge reads the value as blank or left open. A person reads the page in
visual order. So each page is read again from the app's own stored upload in visual order (`get_text("text", sort=True)`, under
`pdf_guard`), for any PDF. A page falls back to the stored `pages.text`, then the page's recognised text (`page_ocr`), when the
file is not a PDF, is a Word document (no printed pages), cannot be found or opened, or the sorted page has no text (a scanned
page). The judge AND the quote check read the same `Paper.pages`; `Paper.sources` says where each page came from (no text).

A long paper is judged by page windows: the deterministic split of `kind_review_table.windows` (the one walk,
`agent_general_review.window_pages`), with the kind's `window_tokens` and `overlap_pages`; a kind with no window size uses
DEFAULT_WINDOW_TOKENS. A paper that fits is ONE window, the whole paper, exactly as the measured experiment judged it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from .budget import cap

log = logging.getLogger(__name__)

DEFAULT_WINDOW_TOKENS = 60_000
DEFAULT_OVERLAP_PAGES = 1

#: Where a page's text came from (`Paper.sources`): the stored PDF in visual order, the stored text, the recognised text.
FROM_PDF, FROM_STORED, FROM_OCR = "pdf_visual_order", "stored_text", "recognised_text"
#: A page Claude transcribed from its picture (`picture_stage`, the upload's picture reading; such a page is stored as recognised text): the page held no text and local recognition found none.
FROM_PICTURE = "claude_picture_reading"


@dataclass
class Paper:
    paper_id: str  # the library document the text comes from (it is what the gate is told the prompts carry)
    pages: dict[int, str]
    sources: dict[int, str] = field(
        default_factory=dict
    )  # page -> FROM_PDF | FROM_STORED | FROM_OCR
    file_note: str = (
        ""  # why the stored file was not read (a code word), "" when it was
    )
    unread: list = field(
        default_factory=list
    )  # [{"where": "page 7", "why": code}]: pages with no text and no picture reading (`unread`)
    #: {page: labelled readings shown to the AI reader with that page and to nobody else}: what an AI read from a picture, and an
    #: equation as code wrote it on one line (`parts`). NEVER part of `pages`: the quote check, the number reading and every
    #: code-made line read `pages`, the author's own words, alone.
    readings: dict = field(default_factory=dict)
    unread_checked: bool = False  # True only when the unread pages were really worked out (a check that failed or a missing file is not "none")
    #: Pages the upload judged scans (`pages.needs_ocr`, or text that is the recogniser's): their text is machine-read (`misread`).
    scanned: set = field(default_factory=set)
    #: {page: what an AI read from that WHOLE page's picture} (`parts._merge`, kind page_picture): the reading a machine-read page
    #: is shown after (`misread.machine_read`) and a quote is checked against (`parts.misread_note`). Also in `readings`.
    page_readings: dict = field(default_factory=dict)

    def source_note(self) -> str:
        """Counts only, never text: "pages: 4 pdf_visual_order, 1 recognised_text" (+ why the file was not read)."""
        counts: dict[str, int] = {}
        for src in self.sources.values():
            counts[src] = counts.get(src, 0) + 1
        note = "pages: " + ", ".join(
            f"{counts[k]} {k}"
            for k in (FROM_PDF, FROM_STORED, FROM_OCR, FROM_PICTURE)
            if k in counts
        )
        return note + (f"; file not read: {self.file_note}" if self.file_note else "")

    def text_with_markers(self, only: list[int] | None = None) -> str:
        """The pages as the model reads them: a page printed in two halves side by side (`layout.halves`) as its left half,
        then its right half, under the same page number; any other page as it is. The quote check reads `pages` as stored."""
        keep = set(only) if only is not None else None
        extra = self.readings  # a page that is only a scan has no text of its own: its reading is all the reader gets
        flip = self.machine_read_pages()
        return "\n".join(
            (
                _reading_first(n, self.pages.get(n, ""), extra[n])
                if n in flip
                else _marked(n, self.pages.get(n, ""))
                + (f"\n{extra[n]}" if n in extra else "")
            )
            for n in sorted(set(self.pages) | set(extra))
            if keep is None or n in keep
        )

    def machine_read_pages(self) -> set[int]:
        """The pages whose picture reading is shown FIRST and whose text is marked machine-read (`misread.machine_read`): a page
        with a whole-page picture reading whose text is a scan's, or so short its reading is a full copy. Empty with the switch off
        or no reading. Set lookups only: cheap enough to ask per line."""
        if not self.page_readings or not _picture_first_on():
            return set()
        from .misread import machine_read

        return {
            n
            for n, said in self.page_readings.items()
            if n in self.readings
            and machine_read(self.pages.get(n, ""), said, self.is_scan(n))
        }

    def is_scan(self, n) -> bool:
        """Is page n's text a scan's (the upload's own mark, or the recogniser's text)?"""
        return n in self.scanned or self.sources.get(n) == FROM_OCR

    @property
    def chars(self) -> int:
        return sum(len(t) for t in self.pages.values())


#: The line in front of a machine-read page's own text, shown AFTER its picture reading (`Paper.machine_read_pages`).
MACHINE_HEAD = (
    "MACHINE-READ TEXT OF PAGE %d (the text layer or the recogniser's reading of a scanned page; it may be garbled: letters and "
    "digits swapped, words misspelt). Where it differs from the picture reading above, the picture reading is the better guide. "
    "Never report a garbled word, tag or number from here as the contractor's error unless the picture reading shows the same:"
)


def _picture_first_on() -> bool:
    from app.config import settings

    return bool(getattr(settings, "aim_picture_reading_first_enabled", True))


def _reading_first(n: int, text: str, reading: str) -> str:
    """A machine-read page as the model reads it: its picture reading first, then its own text under `MACHINE_HEAD`."""
    from .layout import halves, with_pairs

    two = halves(text)
    body = (
        with_pairs(text)
        if two is None
        else "\n".join(
            f"(page {n} {side} half)\n{with_pairs(x)}"
            for side, x in zip(("left", "right"), two, strict=True)
        )
    )
    return f"=== PAGE {n} ===\n{reading}\n{MACHINE_HEAD % n}\n{body}"


def _marked(n: int, text: str) -> str:
    from .layout import halves, with_pairs

    two = halves(text)
    if two is None:
        return f"=== PAGE {n} ===\n{with_pairs(text)}"
    left, right = (with_pairs(x) for x in two)
    return (
        f"=== PAGE {n} (left half) ===\n{left}\n=== PAGE {n} (right half) ===\n{right}"
    )


def load_paper(conn, paper_id: str, data_dir=None) -> Paper:
    """The paper's pages: each page of the stored PDF in visual reading order, else the stored text
    (`agent_review_standards.read_book`: `pages.text`, else the page's recognised text). An empty dict when nothing is stored
    or readable: the caller stops with a code, never a guess. `data_dir` is where relative stored paths live (default: the
    app's `settings.data_dir`)."""
    from app import agent_review_standards

    book = agent_review_standards.read_book(conn, str(paper_id))
    scanned = set(book.ocr)
    pages = {
        n: bounded(t) for n, t in book.pages.items()
    }  # the same bound as the visual reading (`_tidy`)
    sources = {n: (FROM_OCR if n in scanned else FROM_STORED) for n in pages}
    needs_ocr = _needs_ocr(conn, str(paper_id)) if _picture_first_on() else set()
    visual, note = _visual_pages(conn, str(paper_id), data_dir)
    for n, text in visual.items():
        # A scanned page keeps its recognised text: the few characters a scan's text layer may hold (a stamp) are not the page.
        if text.strip() and n not in scanned:
            pages[n], sources[n] = text, FROM_PDF
    return Paper(
        paper_id=str(paper_id),
        pages=pages,
        sources=sources,
        file_note=note,
        scanned=scanned | needs_ocr,
    )


def _needs_ocr(conn, paper_id: str) -> set[int]:
    """The pages the upload judged scans (`pages.needs_ocr`): their stored text is a scan's text layer. Empty on an old database."""
    import sqlite3

    try:
        return {int(r[0]) for r in conn.execute(
            "SELECT page_no FROM pages WHERE document_id = ? AND COALESCE(needs_ocr, 0) = 1", (paper_id,))}  # fmt: skip
    except sqlite3.Error:
        return set()


#: The visual reading of the last few files, by the file's own identity (path, size, modified time): opening the pre-start plan
#: reads every page of the paper, and the plan is asked again at each change of the choice and again by the run itself. A changed
#: file has another identity, so a stale reading is never served. Only a successful reading is kept; callers never change it.
_VISUAL_KEEP = 4
_VISUAL: dict[tuple, tuple[dict[int, str], str]] = {}


def _visual_pages(conn, paper_id: str, data_dir) -> tuple[dict[int, str], str]:
    """({page: text in visual order}, "") from the stored PDF; ({}, code word) when there is no PDF to read. Never raises."""
    from app import agent_review_pages

    try:
        ref = agent_review_pages.document_ref(conn, paper_id)
        if (ref.get("pagination") or "") == "flow":
            return {}, "no_printed_pages"
        from app.config import settings

        pdf = Path(str(agent_review_pages.pdf_path(ref, data_dir or settings.data_dir)))
        st = pdf.stat()
        key = (
            str(pdf),
            st.st_size,
            st.st_mtime_ns,
        )
    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
        agent_review_pages.PageImageUnavailable,
    ):  # no file identity: no cache, the full path below answers as before
        return _visual_pages_read(conn, paper_id, data_dir)
    kept = _VISUAL.get(key)
    if kept is not None:
        return dict(kept[0]), kept[1]
    got = _visual_pages_read(conn, paper_id, data_dir)
    if not got[1]:
        while len(_VISUAL) >= _VISUAL_KEEP:
            _VISUAL.pop(next(iter(_VISUAL)), None)
        _VISUAL[key] = (dict(got[0]), got[1])
    return got


def _visual_pages_read(conn, paper_id: str, data_dir) -> tuple[dict[int, str], str]:
    from app import agent_review_pages, pdf_guard

    try:
        ref = agent_review_pages.document_ref(conn, paper_id)
        if (ref.get("pagination") or "") == "flow":
            return {}, "no_printed_pages"
        if data_dir is None:
            from app.config import settings

            data_dir = settings.data_dir
        path = agent_review_pages.pdf_path(ref, data_dir)
        with path.open("rb") as fh:
            if not fh.read(1024).lstrip().startswith(b"%PDF"):
                return {}, "not_a_pdf"
        out: dict[int, str] = {}
        with pdf_guard.opened(str(path)) as pdf:
            for i in range(pdf.page_count):
                with (
                    pdf_guard.held()
                ):  # one short read per page: page images are not frozen meanwhile
                    out[i + 1] = _tidy(
                        pdf.load_page(i).get_text("text", sort=True) or ""
                    )
        return out, ""
    except agent_review_pages.PageImageUnavailable as exc:
        return {}, str(exc)
    except Exception as exc:  # noqa: BLE001 - a file that cannot be read falls back to the stored text; logged by class only
        log.info(
            "general review: stored file of %s not read (%s)",
            paper_id,
            type(exc).__name__,
        )
        return {}, f"unreadable:{type(exc).__name__}"


def _tidy(text: str) -> str:
    """Trailing spaces off each line and runs of blank lines down to one (the sorted reading leaves gaps); words untouched; an
    abnormal page then `bounded`."""
    lines = [ln.rstrip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if ln or (out and out[-1]):
            out.append(ln)
    return bounded("\n".join(out).strip("\n"))


#: AN ABNORMAL PAGE (7 Dec 2026: a page read in visual order as tens of MB of blanks, its widest line millions of characters, hung
#: the review while the prompt was built) is a page whose text is longer than `ABNORMAL_CHARS` or whose widest line is wider than
#: `layout.MAX_WIDTH`. On such a page, and ONLY there, every run of more than `HARD_RUN` spaces is shortened to `HARD_RUN`: its
#: layout is not searched anyway (`layout.split_at`), and the quote check reads a blank run as one space. Every other page is left
#: exactly as read, byte for byte.
ABNORMAL_CHARS = 200_000
HARD_RUN = 8
_HARD = re.compile(f" {{{HARD_RUN + 1},}}")


def abnormal(text: str) -> bool:
    """True for a page longer than `ABNORMAL_CHARS` or with a line wider than `layout.MAX_WIDTH`."""
    from .layout import MAX_WIDTH

    if len(text) > ABNORMAL_CHARS:
        return True
    return len(text) > MAX_WIDTH and max(map(len, text.split("\n"))) > MAX_WIDTH


def bounded(text):
    """The page as read, except an `abnormal` page, whose runs of more than `HARD_RUN` spaces are shortened to `HARD_RUN`."""
    if not isinstance(text, str) or not abnormal(text):
        return text
    return _HARD.sub(" " * HARD_RUN, text)


def windows(paper: Paper, kind: str | None) -> list[list[int]]:
    """The page windows the judge reads: one window (every page) when the paper fits."""
    from app import agent_general_review, kind_review_table

    try:
        limit, overlap = kind_review_table.window_settings(_table_kind(kind))
    except (KeyError, ValueError, TypeError):
        limit, overlap = 0, 0
    if limit <= 0:
        limit, overlap = DEFAULT_WINDOW_TOKENS, DEFAULT_OVERLAP_PAGES
    limit = cap(int(limit), "window_tokens")  # smaller on the local model (`budget`)
    # a page's readings are part of what the judge is given: they count for the window's size, and a page that is only a
    # reading (a scan read as a picture) is in a window like any other page
    shown = {
        n: f"{paper.pages.get(n, '')}\n{paper.readings.get(n, '')}"
        for n in set(paper.pages) | set(paper.readings)
    }
    return agent_general_review.window_pages(
        shown if paper.readings else paper.pages, int(limit), int(overlap)
    )


def _table_kind(kind: str | None) -> str:
    """The method's kind in the kind table's spelling ("test record" -> "test_record"); unknown for none."""
    return str(kind or "unknown").strip().lower().replace(" ", "_")
