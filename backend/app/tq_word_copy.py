"""AN EDITABLE WORD COPY OF A FILLED PDF FORM (owner, 23 Dec 2026: "convert it into Word, it is better for us rather than PDFs").

When the reply went into a contractor's PDF form, the engineer can also download the same form as Word: rebuilt from the PDF's own
text and ruled lines, the reply under the same printed titles. The filled PDF (`technical_query_return`) stays the default and is not
touched. A contractor's own Word form is filled as Word there, so it never comes here.

ONE GATE, ONE CHOICE: `make` takes the result of `technical_query_return.build`, so the approval check, the access checks, the choice of
form and the refusal of another query's form are that function's; nothing is decided again here.
NOTHING IS DROPPED SILENTLY: every printed line goes into its ruled cell or, outside any cell, in as a plain paragraph in reading order;
notes put on the PDF follow at the end. What is not copied is said at the top of the file: pictures and drawings, pages that are only a
picture, marks in tick boxes, and a header repeated word for word on every page (kept once).
The PDF is read only in the PDF worker (`read_form_here`, started by `_in_worker`), under its limits. No AI, no network, no log of text."""

from __future__ import annotations

import io
import re
import zipfile
from itertools import pairwise
from typing import Any

from . import pdf_guard, tq_form_boxes
from . import technical_query_return as R

LAYOUT_LINE = "Word copy made from the contractor's PDF form. The layout can differ from the PDF."
NOTES = {
    "pictures": "The PDF has pictures or drawings. They are not copied here: see the PDF.",
    "ticks": "The PDF has tick boxes. They are not copied here, marked or not: see the PDF.",
    "running": "The header repeated on the PDF's pages is shown once.",
}
#: More printed lines than this is not a form.
MAX_LINES = 20_000
MAX_COLUMNS = 60
#: Characters XML does not allow: one of them makes a Word file that does not open.
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")
_WIDTH = 9400  # the text width of the page, in twentieths of a point
_NEAR = 3.0


# ------------------------------------------------------------------------------------------------------- in the PDF worker

def _spots(doc) -> tuple[list[tuple[int, float, float, str]], list[tuple[int, Any]]]:
    """(where the reply goes: page, x, y, kind; the "Write here" prompts it replaces), by the same rules as the filled PDF; no spot when
    the place is not certain (the reply then goes in its own section at the end)."""
    fields = R._reply_fields(doc)
    if fields:
        return [(p.number, w.rect.x0 + 1, w.rect.y0 + 1, tq_form_boxes.REPLY) for p, w in fields] if len(fields) == 1 else [], []
    labels, boxes = tq_form_boxes.pdf_boxes(doc)
    if chosen := tq_form_boxes.targets(labels, boxes):
        return [(b.page, b.x0 + 3, b.top + 2, b.kind) for b in chosen], [(b.page, r) for b in chosen for r in b.prompts]
    lines = R._label_lines(doc)
    if labels[tq_form_boxes.EVALUATION] + labels[tq_form_boxes.RESOLUTION] or len(lines) != 1:
        return [], []
    number, rect, _text = lines[0]
    near = R._field_at_label(doc[number], rect)
    if near:
        free = near[0].rect if len(near) == 1 and not str(near[0].field_value or "").strip() else None
    else:
        free = R._free_area(doc[number], rect)
    return ([(number, free.x0 + 1, free.y0 + 1, tq_form_boxes.REPLY)] if free is not None else []), []


def _has_drawing(page) -> bool:
    """Something drawn that is neither a straight ruled line nor a box."""
    if page.get_image_info():
        return True
    return any(i[0] not in ("l", "re") or (i[0] == "l" and min(abs(i[1].x - i[2].x), abs(i[1].y - i[2].y)) > 3)
               for d in page.get_drawings() for i in d.get("items", []))


def _columns(lines, down) -> list[tuple[float, float, float]]:
    """The upright ruled lines, the pieces of one line joined, without the sides of small tick boxes."""
    out: list[tuple[float, float, float]] = []
    for x, a, b in sorted(down, key=lambda d: (round(d[0]), d[1])):
        if out and abs(out[-1][0] - x) <= 1.5 and a <= out[-1][2] + 2:
            out[-1] = (out[-1][0], out[-1][1], max(b, out[-1][2]))
        else:
            out.append((x, a, b))
    return [c for c in out if not tq_form_boxes._by_text(c[1], c[2], lines)]


def _cell(x: float, y: float, across, down, tall: float) -> tuple[float, float, float, float, list[float]] | None:
    """The ruled cell a point stands in: (left, right, top, bottom, the upright lines of its row); None when it is not closed on four sides,
    or is the frame round the page."""
    walls = [v for v, a, b in down if a - 2 <= y <= b + 2]
    left = max((v for v in walls if v <= x + 1), default=None)
    right = min((v for v in walls if v > x + 1), default=None)
    if left is None or right is None:
        return None
    spans = [r for r in across if r[1] <= left + 5 and r[2] >= right - 5]
    top = max((r for r in spans if r[0] <= y), default=None)
    bottom = min((r[3] for r in spans if r[0] > y), default=None)
    if top is None or bottom is None or bottom - top[0] > tall:
        return None
    return left, right, top[0], bottom, [v for v in walls if top[1] - 4 <= v <= top[2] + 4]


def _paras(items: list[tuple[Any, str, str | None]], right: float) -> list[list[Any]]:
    """[["t", words, bold] or ["a", kind]]: pieces on one printed line joined by a tab, a line that ran to the edge joined to the next."""
    rows: list[list[tuple[Any, str, str | None]]] = []
    for item in sorted(items, key=lambda i: (i[0].y0, i[0].x0)):
        last = rows[-1][0] if rows else None
        if last and not item[2] and not last[2] and min(last[0].y1, item[0].y1) - max(last[0].y0, item[0].y0) > item[0].height / 2:
            rows[-1].append(item)
        else:
            rows.append([item])
    out: list[list[Any]] = []
    before = None  # the last printed line, when the next may continue it
    for row in rows:
        row.sort(key=lambda i: i[0].x0)
        rect = row[0][0]
        if row[0][2]:
            out.append(["a", row[0][2]])
            before = None
            continue
        words = "\t".join(i[1] for i in row)
        titled = len(row) == 1 and tq_form_boxes.label_kind(words) is not None
        if before is not None and len(row) == 1 and not titled and abs(before.x0 - rect.x0) <= _NEAR \
                and rect.y0 - before.y1 < 0.6 * rect.height and before.x1 > right - 0.12 * (right - before.x0):
            out[-1][1] += " " + words
        else:
            out.append(["t", words, titled])
        before = rect if len(row) == 1 and not titled else None
    return out


def _table(rows: list[dict[str, Any]]) -> list[Any]:
    """["table", column widths, rows of [columns taken, paragraphs]]; an empty cell of the form stays an empty cell."""
    edges: list[float] = []
    for v in sorted(v for r in rows for v in r["cuts"]):
        if not edges or v - edges[-1] > _NEAR:
            edges.append(v)

    def at(v: float) -> int:
        return min(range(len(edges)), key=lambda i: abs(edges[i] - v))

    out = []
    for r in rows:
        cells: dict[int, tuple[int, list[Any], float]] = {}
        for (left, right), items in r["cells"].items():
            end, more, edge = cells.get(at(left), (0, [], 0.0))  # two edges closer than a line is wide are one cell: its words are joined
            cells[at(left)] = (max(end, at(right), at(left) + 1), [*more, *items], max(edge, right))
        cuts = sorted({at(v) for v in r["cuts"]} | {0, len(edges) - 1})
        line, col = [], 0
        while col < len(edges) - 1:
            end, items, right = cells.get(col) or (next(c for c in cuts if c > col), [], 0.0)
            end = min([end, *(c for c in cells if col < c < end)])
            line.append([end - col, _paras(items, right)])
            col = end
        out.append(line)
    return ["table", [b - a for a, b in pairwise(edges)], out]


def _page_blocks(items: list[tuple[Any, str, str | None]], rules, lines, tall: float, wide: float) -> list[Any]:
    """One page in reading order: tables of ruled cells, and the lines outside them as paragraphs (["p", paragraphs])."""
    across, down = rules[0], _columns(lines, rules[1])
    rows: list[dict[str, Any]] = []
    loose: list[tuple[Any, str, str | None]] = []
    for item in items:
        cell = _cell(item[0].x0, (item[0].y0 + item[0].y1) / 2, across, down, tall)
        if cell is None:
            loose.append(item)
            continue
        left, right, top, bottom, cuts = cell
        row = next((r for r in rows if abs(r["top"] - top) <= _NEAR and all(
            (left, right) == k or right <= k[0] + _NEAR or left >= k[1] - _NEAR for k in r["cells"])), None)
        if row is None:
            row = {"top": top, "bottom": bottom, "cuts": set(), "cells": {}}
            rows.append(row)
        row["bottom"] = max(row["bottom"], bottom)
        row["cuts"].update([left, right, *cuts])
        row["cells"].setdefault((left, right), []).append(item)
    right = max((i[0].x1 for i in items), default=0.0)
    right = max(right, 0.8 * wide)  # a page of short lines: none of them ran to the edge
    if len({round(v / _NEAR) for r in rows for v in r["cuts"]}) > MAX_COLUMNS:  # Word opens no wider table: its words go in line by line
        return [["p", _paras(items, right)]]
    out: list[Any] = []
    run: list[Any] = []
    flow = [(r["top"], 0, r) for r in rows] + [(i[0].y0, 1, i) for i in loose]
    flow.sort(key=lambda f: (f[0], f[1]))
    for n, (_y, kind, thing) in enumerate(flow):
        run.append(thing)
        apart = n + 1 == len(flow) or flow[n + 1][1] != kind  # the next is of the other sort, or a table after a gap
        if apart or (not kind and flow[n + 1][0] - max(r["bottom"] for r in run) > 2 * _NEAR):
            out.append(["p", _paras(run, right)] if kind else _table(run))
            run = []
    return out


def read_form_here(data: bytes) -> dict[str, Any]:
    """The form's blocks in reading order with the places of the reply, and what is not copied. Only the PDF worker calls it."""
    import pymupdf

    with pdf_guard.held():
        doc = R._open_form(data)
        try:
            spots, prompts = _spots(doc)
            pages = [tq_form_boxes._lines(page) for page in doc]
            if sum(map(len, pages)) > MAX_LINES:
                raise R.FormError("the PDF has too much text to be made into a Word form")
            blocks: list[Any] = []
            notes: set[str] = set()
            scans: list[int] = []
            for n, page in enumerate(doc):
                lines, height = pages[n], page.rect.height
                head = tq_form_boxes._running(page, lines, pages[n - 1])[0] if n and not page.rotation else 0.0
                kept = [ln for ln in lines if ln.rect.y1 > head]  # a footer is kept on every page: rows of a long table can look like one
                if len(kept) < len(lines):
                    notes.add("running")
                items = [(ln.rect, ln.text, None) for ln in kept
                         if not (tq_form_boxes.is_prompt(ln.text) and any(p == n and ln.rect.intersects(r) for p, r in prompts))]
                items += [(pymupdf.Rect(x, y, x + 1, y + 1), "", kind) for p, x, y, kind in spots if p == n]
                if page.rotation:  # turned on its side: its words in the order they are seen, without cells
                    items = [((rect * page.rotation_matrix).normalize(), text, kind) for rect, text, kind in items]
                    blocks += _page_blocks(items, ([], []), [], 0.8 * height, page.rect.width)
                else:
                    blocks += _page_blocks(items, tq_form_boxes._rules(page), lines, 0.8 * height, page.rect.width)
                printed = page.get_text()
                said = [str(a.info.get("content") or "").strip() for a in page.annots() or []]
                blocks += [["p", [["t", f"Note on page {n + 1} of the PDF: {s}", False]]] for s in said if s and s not in printed]
                if _has_drawing(page):
                    notes.add("pictures")
                    if not lines:
                        scans.append(n + 1)
                if any(w.field_type in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON) for w in page.widgets() or []):
                    notes.add("ticks")
            return {"blocks": blocks, "notes": sorted(notes), "scans": scans, "placed": bool(spots)}
        finally:
            doc.close()


# --------------------------------------------------------------------------------------------------------------- in the app

def _line(text: str, bold: bool = False, mark: bool = False) -> str:
    """One paragraph; a tab between two pieces of a printed line is a tab in Word."""
    runs = R._run_xml(text, "", bold, mark).replace("\t", '</w:t><w:tab/><w:t xml:space="preserve">')
    return f"<w:p>{runs}</w:p>"


def _document(form: dict[str, Any], paras: list[R.Para], draft: bool) -> str:
    def inner(parts: list[list[Any]]) -> str:
        return "".join(R._paras_xml(tq_form_boxes.paras_for(p[1], paras), None, draft, None) if p[0] == "a" else _line(p[1], p[2])
                       for p in parts)

    body = [_line(R.draft_top(), True, True)] if draft else []
    body.append(_line(" ".join([LAYOUT_LINE, *(NOTES[n] for n in form["notes"])])))
    if form["scans"]:
        pages = ", ".join(map(str, form["scans"]))
        body.append(_line(f"No words could be copied from page {pages} of the PDF: the page is only a picture. See the PDF.", True))
    for block in form["blocks"]:
        if block[0] == "p":
            body.append(inner(block[1]))
            continue
        scale = _WIDTH / max(sum(block[1]), 1)
        widths = [max(int(w * scale), 1) for w in block[1]]
        rows = []
        for row in block[2]:
            cells, col = [], 0
            for span, parts in row:
                cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{sum(widths[col : col + span])}" w:type="dxa"/><w:gridSpan w:val="{span}"/></w:tcPr>'
                             f"{inner(parts) or '<w:p/>'}</w:tc>")
                col += span
            rows.append(f"<w:tr>{''.join(cells)}</w:tr>")
        sides = "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="808080"/>' for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
        body.append(f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblBorders>{sides}</w:tblBorders><w:tblLayout w:type="fixed"/>'
                    f'</w:tblPr><w:tblGrid>{"".join(f"""<w:gridCol w:w="{w}"/>""" for w in widths)}</w:tblGrid>{"".join(rows)}</w:tbl><w:p/>')
    if not form["placed"]:
        body.append(R._paras_xml(paras, None, draft, R.APPENDED_HEADING))
    return "".join(body)


def make(made: dict[str, Any]) -> tuple[bytes, str]:
    """(the Word copy, its file name) of what `technical_query_return.build` made for this viewer. LookupError when that is not a filled
    PDF; FormError with the plain reason when the PDF cannot be read."""
    if made["kind"] != "pdf":
        raise LookupError("the reply is already in a Word file; download that one")
    data = R._stored_bytes(made["document_id"])
    if data is None:
        raise R.FormError("the form's file is no longer on this computer")
    if len(data) > R.MAX_PDF_BYTES:
        raise R.FormError("the PDF is too large to be made into a Word form")
    reply, _body = R._in_worker({"op": "word"}, data)
    from . import technical_query_docx as D

    draft = not made["approved"]
    sect = ('<w:sectPr><w:footerReference w:type="default" r:id="rId3"/><w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1100" w:right="1250" w:bottom="1100" w:left="1250" w:header="560" w:footer="560" w:gutter="0"/></w:sectPr>')
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {D._NS} '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                f'<w:body>{_document(reply["form"], made["paras"], draft)}{sect}</w:body></w:document>')
    xml = _NOT_XML.sub("", document).encode()
    R._well_formed(xml)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        for name, part in (("[Content_Types].xml", D._CONTENT), ("_rels/.rels", D._RELS), ("word/_rels/document.xml.rels", D._DOC_RELS),
                           ("word/styles.xml", D._STYLES), ("word/header1.xml", D._header_xml("")),
                           ("word/footer1.xml", D._footer_xml(R.draft_label() if draft else "Word copy")), ("word/document.xml", xml)):
            package.writestr(name, part)
    return out.getvalue(), f"{R._safe_stem(made['filename'])}-Word.docx"
