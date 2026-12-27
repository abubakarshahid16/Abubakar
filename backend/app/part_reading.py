"""READING THE PARTS OF A DOCUMENT THAT ARE NOT PLAIN TEXT, once, for every feature (the common reading service).

What code can read from the file itself is read HERE, locally, with no model (`read_file_parts`): an equation as one line, the
words of a text box, the body of a footnote or endnote. A picture holds no words for code: `read_pictures` gives its image to
a picture reader the CALLER supplies (`ask`), and the caller owns the lane: this module opens no socket, calls no model, and
never decides whether a picture may leave this computer. Every reading goes to the one store (`document_parts`) with the part's
place and the method that read it, and a part read once is not read again for the same file.

A picture's reading says WHAT the picture is (a table, a flow chart or diagram, a drawing, a piping and instrument diagram, a
graph, a form, an equation, a photo or logo) and what it shows, and keeps apart what the reader was not sure of. It is an AI's
words about the picture, labelled so wherever it is shown; the review still verifies quotes, numbers and units by code.

Nothing here logs document text.
"""

from __future__ import annotations

import io
import logging
import os
import zipfile
from collections.abc import Callable

from . import docx_signs
from . import document_parts as DP

log = logging.getLogger(__name__)

STEP = "aim_part_reading"
PROMPT_VERSION = "part-reading-v1"
MAX_OUTPUT_TOKENS = 6000
#: A picture is given to the reader at most this large (long edge, pixels) and never smaller than a readable size.
MAX_EDGE_PX, MIN_EDGE_PX = 1568, 40
#: Pictures read for one document in one pass; the rest stay "not read" and say so (no silent cut).
MAX_PICTURES = 40
KINDS = (
    "table",
    "flow chart or diagram",
    "drawing",
    "piping and instrument diagram",
    "graph or curve",
    "form",
    "equation",
    "photo",
    "logo or decoration",
    "other",
)
SYSTEM = (
    "You read ONE picture taken from an engineering document and write down what it shows, for an engineer who cannot see it. "
    "Report only what is visible. Never guess a value, a tag or a connection you cannot read: write [illegible] there.\n"
    'First name what it is ("kind"), one of: ' + "; ".join(KINDS) + ".\n"
    'Then the "reading":\n'
    '- a table: every row as one line, cells split by " | ", the header row first;\n'
    '- a flow chart or diagram: each box with its words, then each arrow as "A -> B" with its label; a decision with its branches;\n'
    "- a matrix (rows against columns): the row and column headings, then every cell with its row and column;\n"
    "- a drawing: the title block fields, then every tag, dimension and note with its value and unit;\n"
    "- a piping and instrument diagram: every equipment, line and instrument tag as written; a connection ONLY where the line "
    'between two tagged items is plainly drawn, as "A -> B"; everything you are unsure of goes under "not_understood";\n'
    "- a graph or curve: each axis with its unit and range, each curve's name, and values only at points that are marked or labelled;\n"
    "- an equation: on one line, each variable, number and unit as written;\n"
    '- a form: each field name with its entry, an empty field as "(blank)";\n'
    "- a photo, a logo or a decoration without words: one short line saying so.\n"
    "MARKS THAT CHANGE THE MEANING: look for words or lines that are crossed out, a revision cloud, a highlight, a hand-written note, "
    "an arrow added on top and a change of colour. For each, write one line: what it is, on which words or line, and that crossed-out "
    "words no longer apply (\"CROSSED OUT: <the words>\"). Never list crossed-out words as if they applied.\n"
    "Copy words, numbers, units and tags exactly as written. Do not judge the content, and do not add advice or anything that "
    "is not in the picture.\n"
    'Reply with ONE JSON object: {"kind": "...", "reading": "...", "not_understood": "what you could not read or are not sure '
    'of, or an empty string"}.'
)
WHY_FORMAT = "the picture's format cannot be opened here (a vector or old-format image)"
WHY_SMALL = "the picture is too small to hold content"
WHY_HUGE = "the picture is too large to open or to hand over safely"
#: A picture is opened only up to this many pixels, and handed over only up to this many bytes (under the step's own limit).
MAX_PIXELS, MAX_PNG_BYTES = 100_000_000, 3_500_000
WHY_NO_ANSWER = "the picture reading came back empty"


def to_png(data: bytes) -> tuple[bytes | None, str]:
    """(PNG bytes no larger than `MAX_EDGE_PX` on its long edge and `MAX_PNG_BYTES`, "") or (None, why): a format that cannot
    be opened, a picture with too many pixels to open safely, or one too small to hold anything."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > MAX_PIXELS:
                return None, WHY_HUGE
            im.load()
            if max(im.size) < MIN_EDGE_PX:
                return None, WHY_SMALL
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            edge = MAX_EDGE_PX
            while (
                True
            ):  # smaller until it fits a review step (a busy picture is large as a PNG)
                scale = edge / max(im.size)
                shown = (
                    im.resize(
                        (
                            max(1, round(im.width * scale)),
                            max(1, round(im.height * scale)),
                        )
                    )
                    if scale < 1
                    else im
                )
                out = io.BytesIO()
                shown.save(out, format="PNG", optimize=True)
                if out.tell() <= MAX_PNG_BYTES or edge <= 400:
                    break
                edge = int(edge * 0.75)
            return (
                (out.getvalue(), "")
                if out.tell() <= MAX_PNG_BYTES
                else (None, WHY_HUGE)
            )
    except Exception as exc:  # noqa: BLE001 - any picture the library cannot open is "not readable", by class only
        log.info("part reading: a picture could not be opened (%s)", type(exc).__name__)
        return None, WHY_FORMAT


def said(answer: dict | None) -> tuple[str, str]:
    """(the labelled reading, its kind) from a reader's answer; ("", "") when it gave none."""
    if not isinstance(answer, dict):
        return "", ""
    kind = str(answer.get("kind") or "").strip().lower()
    kind = kind if kind in KINDS else "other"
    reading = str(answer.get("reading") or "").strip()
    unsure = str(answer.get("not_understood") or "").strip()
    if not reading:
        return "", kind
    return f"what it is: {kind}\n{reading}" + (
        f"\nnot understood by the reader: {unsure}" if unsure else ""
    ), kind


def read_file_parts(
    conn,
    document_id: str,
    path: str | os.PathLike,
    pages: dict[int, str],
    sha: str = "",
) -> list[dict]:
    """A Word file's parts, each {kind, no, why, page, text, target}; the parts code read itself are STORED as read (method
    FILE). `pages`: the document's page texts, to find each part's page. Raises what the Word reader raises for a refused file."""
    from . import docx_unread

    out, at = [], 1
    for p in docx_unread.parts(path):
        note = p.kind in (docx_unread.FOOTNOTE, docx_unread.ENDNOTE)
        page = page_of(
            p.before, pages, 1 if note else at
        )  # a note's mark may stand before the last picture: from page 1
        at = at if note else (page or at)
        if p.text:
            with conn:
                DP.put(conn, document_id, p.kind, p.no, method=DP.FILE, state=DP.READ, text=p.text, page_no=page, file_sha256=sha)  # fmt: skip
        out.append(
            {
                "kind": p.kind,
                "no": p.no,
                "why": p.why,
                "page": page,
                "text": p.text,
                "target": p.target,
            }
        )
    return out


def page_of(before: str, pages: dict[int, str], start: int = 1) -> int | None:
    """The first page, from `start` on (parts come in document order), whose text holds the words just before the part."""
    if len(" ".join(str(before or "").split())) < 12 or not (key := docx_signs.squash(str(before))[:80]):
        return None
    for n in sorted(pages or {}):
        if n >= start and key in docx_signs.squash(str(pages[n] or "")):
            return n
    return None


def _format_reason(reason) -> bool:
    """The picture was "not readable" because of its FORMAT (old vector or old-format image), which a converter may change."""
    from . import vector_convert

    why = str(reason or "")
    return why == WHY_FORMAT or why.startswith(vector_convert.WHY_PREFIX)


def read_pictures(conn, document_id: str, path: str | os.PathLike, parts: list[dict], ask: Callable[[bytes, str], tuple[dict | None, str]],
                  *, method: str, sha: str = "", cancelled: Callable[[], bool] | None = None) -> dict[str, int]:  # fmt: skip
    """Give each stored image of the file that has no final reading yet to `ask(png, part name) -> (answer, model)` and store
    what came back. `ask` raising stops the pass: that picture and the rest are stored as REFUSED (a cap, the lane, the
    approval or the connection said no). Counts by state come back."""
    from . import vector_convert
    from .word_pictures import _image_bytes, is_vector

    have = DP.state_of(DP.of(conn, document_id, sha))
    tag = vector_convert.version_tag()

    def final(row: dict) -> bool:
        """A stored reading is final, except a picture said "not readable" for its FORMAT (an old vector or old-format image) under
        another converter state than now: it is tried again once (a converter installed later, e.g. LibreOffice for EMF/WMF;
        2 Dec 2026, the live HAZOP/SIL procedure's picture 5 kept its 1 Dec "cannot be opened" after the converter came)."""
        state = row.get("state")
        if state == DP.NOT_READABLE and _format_reason(row.get("reason")) and str(row.get("model") or "") != tag:
            return False
        return state in (DP.READ, DP.NO_TEXT, DP.NOT_READABLE)

    todo = [p for p in parts if p["kind"] == "picture" and p.get("target") and not final(have.get(("picture", p["no"]), {}))]  # fmt: skip
    counts: dict[str, int] = {}
    stopped = ""
    tried = 0  # EMF/WMF pictures converted in this pass (at most `vector_convert.MAX_PER_FILE`)

    def keep(p: dict, state: str, text: str = "", reason: str = "", model: str = "", by: str = method) -> None:  # fmt: skip
        with conn:
            DP.put(conn, document_id, "picture", p["no"], method=by, state=state, text=text, page_no=p.get("page"),
                   model=model, reason=reason, file_sha256=sha)  # fmt: skip
        counts[state] = counts.get(state, 0) + 1

    with zipfile.ZipFile(path) as zf:
        for i, p in enumerate(todo):
            if not stopped and cancelled is not None and cancelled():
                stopped = "not read: the review was stopped"  # Stop is honoured before each picture, never after the whole pass
            if stopped or i >= MAX_PICTURES:
                keep(
                    p,
                    DP.REFUSED,
                    reason=stopped
                    or f"past the limit of {MAX_PICTURES} pictures read in one pass",
                )
                continue
            data, why = _image_bytes(zf, p["target"])
            converted = False
            if data is not None and is_vector(data, p["target"]) and tried >= vector_convert.MAX_PER_FILE:
                keep(p, DP.NOT_READABLE, reason=vector_convert.WHY_OVER_LIMIT, by=DP.FILE)  # counted, never sent
                continue
            if data is not None and is_vector(data, p["target"]):
                tried += 1
                # an old vector picture: LibreOffice makes a PNG of it when it can, read like any picture and said to be converted
                data, why = vector_convert.to_png(data, "wmf" if str(p["target"]).lower().endswith(".wmf") else "emf")
                if data is None:
                    keep(p, DP.NOT_READABLE, reason=why, by=DP.FILE, model=tag)  # said and counted, never sent; tried again on a new converter
                    continue
                converted = True
            png, why = to_png(data) if data is not None else (None, why or WHY_FORMAT)
            if png is None:
                keep(
                    p, DP.NOT_READABLE, reason=why, by=DP.FILE, model=tag if _format_reason(why) else ""
                )  # never sent: the file could not give it
                continue
            try:
                answer, model = ask(png, f"picture {p['no']}")
            except Exception as exc:  # noqa: BLE001 - a refusal or a break of the lane: this picture and the rest say so
                log.info("part reading: stopped (%s)", type(exc).__name__)
                stopped = f"not read: the picture reader stopped ({type(exc).__name__})"
                keep(p, DP.REFUSED, reason=stopped)
                continue
            text, _kind = said(answer)
            keep(
                p,
                DP.READ if text else DP.NO_TEXT,
                text=text,
                reason="" if text else WHY_NO_ANSWER,
                model=f"{model}; {vector_convert.CONVERTED_NOTE}" if converted else model,
            )
    return counts
