"""THE REPLY INSIDE THE CONTRACTOR'S OWN DOCUMENT (owner, 22 Dec 2026: after an engineer approves a query's reply, the app gives
back THE SAME Word or PDF form the contractor sent, with the answer written into it, shown in the app and downloadable).

WHICH FILE: the query's own Word (.docx) or PDF attachments that the caller may open and that the static safety check did not flag;
Word first (it can be written into cleanly), then PDF, in the order the mail brought them. The engineer may pick another.

WHERE THE ANSWER GOES is found by CODE from the form's own labels, never by an AI and never by a guess (`is_reply_label`):
  * Word: the empty cell to the right of a reply label; else blank lines under the label inside its own cell; else the one empty
    cell below it in the same column (a merged-down continuation cell is never used); or a label paragraph followed by blank
    paragraphs. A header over two or more answer rows (one row per item) is not guessed.
  * PDF: an empty fillable text field named as a reply label; else the empty area under (or beside) the one label line, cut at
    the next text or ruled line, when the text fits at a readable size.
  * EXACTLY ONE place -> the answer is written there. None, or more than one -> a clearly headed "COMPANY reply" section is added
    at the end of the same Word file, or as a new last page of the PDF. Nothing the contractor wrote is ever changed.
WORD: only `word/document.xml` changes, and only by inserting paragraphs at that place (the empty paragraphs there are replaced);
every other byte of the part and every other entry of the package is kept. No tracked changes. The cell's own paragraph and run
properties are reused, so the answer looks like the form.
PDF: pymupdf, every call under `pdf_guard`.
TICK BOXES (accepted / not accepted) are never ticked: code never states COMPANY's position (REVIEW.md); the screen says they were
left for the engineer.
NO USABLE FORM (no attachment, an old .doc, a damaged or locked file, a missing file): the generated letter
(`technical_query_docx.render`) and one sentence on screen saying why.

THE WORDS are the clean letter (`technical_query_letter.split`, #2303): no source numbers, no check labels, no AI opening. Before an
engineer approves, the file says "AI draft, to be checked by an engineer" at the top and at the answer, and the sentences the checks
held are highlighted (Word); after approval it carries the letter only, as the contractor's copy of #2303.
LOCAL ONLY: the attachment is read on this computer; nothing is sent; no AI is asked. Nothing is logged but kinds and counts.
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import logging
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import pdf_guard, stored_paths
from .config import settings

log = logging.getLogger(__name__)

#: The label every produced file carries until an engineer approves (owner, 22 Dec 2026).
DRAFT_LABEL = "AI draft, to be checked by an engineer"
DRAFT_TOP = f"{DRAFT_LABEL}. Not for sending until an engineer approves it."
#: The heading of the section added when no answer place is found with certainty.
APPENDED_HEADING = "COMPANY reply"
WORD_MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MEDIA = "application/pdf"
#: The most pages shown as pictures in the app (the download always holds all of them).
MAX_VIEW_PAGES = 20

# ------------------------------------------------------------------------------------------------------------------ reply labels

_REPLY_WORDS = frozenset({"reply", "replies", "response", "responses", "answer", "answers"})
#: The asking side: such a word BEFORE the reply word makes it the contractor's own field ("Contractor's reply").
_ASKING_SIDE = frozenset({"contractor", "contractors", "vendor", "vendors", "supplier", "suppliers", "subcontractor", "bidder",
                          "tenderer", "manufacturer", "seller", "originator", "sender"})
#: Owner-side and joining words a reply label may hold around its reply word.
_ALLOWED = frozenset({"company", "client", "owner", "employer", "purchaser", "engineer", "consultant", "pmc", "by", "from", "of",
                      "to", "the", "and", "or", "comments", "comment", "remarks", "technical", "query", "queries", "tq", "cfc",
                      "clarification", "final", "for", "with", "s", "txt", "text", "field", "fld"}) | _REPLY_WORDS | _ASKING_SIDE
_TOKEN = re.compile(r"[A-Za-z0-9]{1,40}")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
_TRAILER = re.compile(r"[\s:.\-\u2013\u2014_*]{0,20}$")


def is_reply_label(text: str) -> bool:
    """A short line that names the place for COMPANY's reply: at most 8 words, a reply word, only owner-side or joining words around
    it (or ONE all-capital name of 2 to 8 letters before the reply word, an organisation's short name), and no asking-side word
    before the reply word. A date, number, status, name or signature field never matches (its word is not allowed)."""
    raw = str(text or "")[:200]
    if not raw.strip() or len(raw) > 120:
        return False
    raw = _TRAILER.sub("", raw.replace("\u2019", "'").replace("'s", " s"))
    tokens = _TOKEN.findall(_CAMEL.sub(" ", raw))
    if not 1 <= len(tokens) <= 8:
        return False
    low = [t.lower() for t in tokens]
    at = next((i for i, t in enumerate(low) if t in _REPLY_WORDS), None)
    if at is None or any(t in _ASKING_SIDE for t in low[:at]):
        return False
    unknown = [i for i, t in enumerate(low) if t not in _ALLOWED]
    if not unknown:
        return True
    if len(unknown) == 1 and unknown[0] < at:
        word = tokens[unknown[0]]
        return word.isalpha() and word.isupper() and 2 <= len(word) <= 8
    return False


def _short(text: str, n: int = 40) -> str:
    one = " ".join(str(text or "").split()).rstrip(":").strip()
    return one if len(one) <= n else one[: n - 1].rstrip() + "…"


# ------------------------------------------------------------------------------------------------------------------ the words

_BULLET = re.compile(r"^\s{0,8}[-*+•]\s+(.*\S)\s*$")
_NUMBERED = re.compile(r"^\s{0,8}(\d{1,3})[.)]\s+(.*\S)\s*$")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")


@dataclass
class Para:
    """One paragraph of the reply: runs of (text, bold, held)."""

    runs: list[tuple[str, bool, bool]] = field(default_factory=list)
    prefix: str = ""

    def text(self) -> str:
        return self.prefix + "".join(r[0] for r in self.runs)


def _inline(text: str, held: bool, bold: bool = False) -> list[tuple[str, bool, bool]]:
    """Markdown emphasis taken off (the marks never reach the form); **bold** kept as bold."""
    from .technical_query_docx import _INLINE

    out: list[tuple[str, bool, bool]] = []
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append((text[pos : m.start()], bold, held))
        tok = m.group(0)
        inner = tok[2:-2] if tok.startswith(("**", "__")) else tok[1:-1]
        out.append((inner, bold or tok.startswith(("**", "__")), held))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], bold, held))
    return out


def reply_paragraphs(query: dict[str, Any], draft: dict[str, Any]) -> list[Para]:
    """The clean letter (#2303) as paragraphs: the AI's own words without source numbers or check labels. `held` marks a sentence
    the checks held (shown highlighted in a draft only)."""
    from . import technical_query_letter

    letter = draft.get("letter") or technical_query_letter.split(draft, query.get("evidence") or [])
    if not letter:
        lines = [[{"t": line}] for line in str(draft.get("answer") or "").splitlines()]
    else:
        lines = letter.get("lines") or []
    out: list[Para] = []
    for pieces in lines:
        lead = str((pieces[0].get("t") if pieces else "") or "")
        if not pieces or _RULE.match(lead) or not "".join(str(p.get("t") or "") for p in pieces).strip():
            continue
        para = Para()
        bold = bool(len(pieces) == 1 and pieces[0].get("head"))
        if m := _HEADING.match(lead):
            lead, bold = m.group(1), True
        elif m := _BULLET.match(lead):
            lead, para.prefix = m.group(1), "• "
        elif m := _NUMBERED.match(lead):
            lead, para.prefix = m.group(2), f"{m.group(1)}. "
        for j, piece in enumerate(pieces):
            words = lead.strip() if j == 0 else " " + str(piece.get("t") or "").strip()
            if bold and j == 0:
                words = words.strip("*").strip()
            para.runs += _inline(words, bool(piece.get("flag")), bold)
        out.append(para)
    return out


# ------------------------------------------------------------------------------------------------------------------ Word

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
# One tag of the kinds the locator follows. Bounded attribute run; linear on any text (timed on 50,000 spaces).
_TAG = re.compile(r"<(/?)w:(tbl|tr|tc|p|t|sdt|txbxContent)(?=[\s>/])([^<>]{0,4000})>")
_PPR = re.compile(r"<w:pPr(?:\s[^<>]{0,400})?>(?:(?!</w:pPr>).){0,20000}?</w:pPr>|<w:pPr\s{0,5}/>", re.DOTALL)
_RPR_IN_PPR = re.compile(r"<w:rPr(?:\s[^<>]{0,400})?>(?:(?!</w:rPr>).){0,20000}?</w:rPr>", re.DOTALL)
_GRID_SPAN = re.compile(r"<w:gridSpan\s[^<>]{0,100}w:val=\"(\d{1,3})\"")
_VMERGE = re.compile(r"<w:vMerge(?P<a>[^<>]{0,100})/?>")
_NOT_EMPTY_MARKS = ("<w:drawing", "<w:pict", "<w:object", "<w:fldChar", "<w:fldSimple", "<w:sdt", "<w:sym", "<w:tbl>", "<w:tbl ")
_CHECKBOX = re.compile(r"w14:checkbox|FORMCHECKBOX|[☐☑☒]")
_BODY_OPEN = re.compile(r"<w:body(?:\s[^<>]{0,400})?>")
_BODY_SECT = re.compile(r"<w:sectPr(?:\s[^<>]{0,400})?>(?:(?!<w:sectPr).){0,40000}?</w:sectPr>\s{0,20}</w:body>", re.DOTALL)


@dataclass
class Node:
    kind: str
    start: int
    open_end: int
    end: int = -1
    children: list[Node] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    parent: Node | None = None

    def text(self) -> str:
        return "".join(self.texts)


def _tree(xml: str) -> list[Node]:
    """The paragraphs, tables, rows, cells and text runs of document.xml with their exact offsets (top-level nodes returned)."""
    roots: list[Node] = []
    stack: list[Node] = []
    for m in _TAG.finditer(xml):
        closing, kind, attrs = m.group(1) == "/", m.group(2), m.group(3)
        if closing:
            while stack and stack[-1].kind != kind:
                stack.pop().end = m.start()  # an unbalanced tag: close it where its parent closes
            if stack:
                node = stack.pop()
                node.end = m.end()
                if kind == "t":
                    t = html.unescape(xml[node.open_end : m.start()])
                    p = node.parent
                    while p is not None:
                        p.texts.append(t)
                        p = p.parent
            continue
        node = Node(kind, m.start(), m.end(), parent=stack[-1] if stack else None)
        (stack[-1].children if stack else roots).append(node)
        if attrs.rstrip().endswith("/"):
            node.end = m.end()
        else:
            stack.append(node)
    return roots


def _kids(node: Node, kind: str) -> list[Node]:
    return [c for c in node.children if c.kind == kind]


def _props(xml: str, cell: Node) -> str:
    first = cell.children[0].start if cell.children else cell.end
    return xml[cell.open_end : first]


def _span(xml: str, cell: Node) -> int:
    m = _GRID_SPAN.search(_props(xml, cell))
    return int(m.group(1)) if m else 1


def _continues_merge(xml: str, cell: Node) -> bool:
    m = _VMERGE.search(_props(xml, cell))
    return bool(m) and "restart" not in (m.group("a") or "")


def _empty_cell(xml: str, cell: Node) -> bool:
    raw = xml[cell.start : cell.end]
    return (not cell.text().strip() and bool(_kids(cell, "p")) and not _continues_merge(xml, cell)
            and not any(mark in raw for mark in _NOT_EMPTY_MARKS) and not _CHECKBOX.search(raw))


def _empty_para(xml: str, p: Node) -> bool:
    raw = xml[p.start : p.end]
    return not p.text().strip() and not any(mark in raw for mark in _NOT_EMPTY_MARKS) and not _CHECKBOX.search(raw)


@dataclass
class Place:
    """Where the answer goes: the span of empty paragraphs it replaces (or an insert point), the paragraph to copy the look from."""

    start: int
    end: int
    model: str | None
    where: str


def _grid_cells(xml: str, row: Node) -> list[tuple[int, Node]]:
    out, col = [], 0
    for cell in _kids(row, "tc"):
        out.append((col, cell))
        col += _span(xml, cell)
    return out


def _places_in_table(xml: str, table: Node, number: int) -> tuple[list[Place], int]:
    """The answer places a table offers, and how many headers stand over several answer rows (never guessed)."""
    found: list[Place] = []
    several = 0
    rows = _kids(table, "tr")
    grid = [_grid_cells(xml, r) for r in rows]
    for i, cells in enumerate(grid):
        for k, (col, cell) in enumerate(cells):
            paras = _kids(cell, "p")
            if not paras or not is_reply_label(paras[0].text()) or len(_kids(cell, "tbl")):
                continue
            label = _short(paras[0].text())
            right = cells[k + 1][1] if k + 1 < len(cells) else None
            where = f"table {number}, row {i + 1}"
            if right is not None and _empty_cell(xml, right):
                ps = _kids(right, "p")
                found.append(Place(ps[0].start, ps[-1].end, xml[ps[0].start : ps[0].end], f"{where}, the box beside '{label}'"))
                continue
            blanks = paras[1:]
            if blanks and all(_empty_para(xml, p) for p in blanks) and right is None:
                found.append(Place(blanks[0].start, blanks[-1].end, xml[blanks[0].start : blanks[0].end],
                                   f"{where}, under '{label}' in the same box"))
                continue
            below = [(j, c) for j in range(i + 1, len(grid)) for (cc, c) in grid[j] if cc == col and _empty_cell(xml, c)]
            if len(below) == 1:
                j, c = below[0]
                ps = _kids(c, "p")
                found.append(Place(ps[0].start, ps[-1].end, xml[ps[0].start : ps[0].end],
                                   f"table {number}, row {j + 1}, the box under '{label}'"))
            elif len(below) > 1:
                several += 1
    return found, several


def locate_word(xml: str) -> tuple[list[Place], int, bool]:
    """(places, headers over several answer rows, the form has tick boxes)."""
    roots = _tree(xml)
    places: list[Place] = []
    several = 0
    tables = 0

    def walk(nodes: list[Node], body: bool) -> None:
        nonlocal several, tables
        for idx, node in enumerate(nodes):
            if node.kind == "tbl":
                tables += 1
                got, more = _places_in_table(xml, node, tables)
                places.extend(got)
                several += more
                for row in _kids(node, "tr"):
                    for cell in _kids(row, "tc"):
                        walk(_kids(cell, "tbl"), False)
            elif node.kind == "p" and body and is_reply_label(node.text()):
                after = []
                for nxt in nodes[idx + 1 :]:
                    if nxt.kind == "p" and _empty_para(xml, nxt):
                        after.append(nxt)
                        continue
                    break
                label = _short(node.text())
                if after:
                    places.append(Place(after[0].start, after[-1].end, xml[after[0].start : after[0].end],
                                        f"under the heading '{label}'"))
                elif idx == len(nodes) - 1:
                    places.append(Place(node.end, node.end, None, f"under the heading '{label}'"))
            elif node.kind == "sdt":
                walk(node.children, body)

    walk(roots, True)
    return places, several, bool(_CHECKBOX.search(xml))


def _xml_text(text: str) -> str:
    return html.escape(text, quote=False)


def _run_xml(text: str, rpr: str, bold: bool, highlight: bool) -> str:
    extra = ("<w:b/><w:bCs/>" if bold else "") + ('<w:highlight w:val="yellow"/>' if highlight else "")
    if extra:
        rpr = (rpr[: rpr.rindex("</w:rPr>")] + extra + "</w:rPr>") if rpr.endswith("</w:rPr>") else f"<w:rPr>{extra}</w:rPr>"
    return f'<w:r>{rpr}<w:t xml:space="preserve">{_xml_text(text)}</w:t></w:r>'


def _paras_xml(paras: list[Para], model: str | None, draft: bool, heading: str | None) -> str:
    ppr = rpr = ""
    if model and (m := _PPR.search(model)):
        ppr = m.group(0)
        if r := _RPR_IN_PPR.search(ppr):
            rpr = r.group(0)
    out: list[str] = []
    if heading:
        out.append(f"<w:p>{ppr}{_run_xml(heading, rpr, True, False)}</w:p>")
    if draft:
        out.append(f"<w:p>{ppr}{_run_xml(DRAFT_LABEL, rpr, True, True)}</w:p>")
    for para in paras:
        runs = (_run_xml(para.prefix, rpr, False, False) if para.prefix else "") + "".join(
            _run_xml(t, rpr, b, draft and held) for t, b, held in para.runs if t
        )
        out.append(f"<w:p>{ppr}{runs}</w:p>")
    return "".join(out)


class FormError(Exception):
    """The form cannot be written into; the message is the plain reason shown on screen."""


def fill_word(data: bytes, paras: list[Para], draft: bool) -> tuple[bytes, dict[str, Any]]:
    """The contractor's .docx with the reply written in; (new bytes, what was done). Only word/document.xml changes."""
    try:
        src = zipfile.ZipFile(io.BytesIO(data))
        xml = src.read("word/document.xml").decode("utf-8")
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError, OSError) as exc:
        raise FormError("the Word file could not be opened (it may be damaged or locked)") from exc
    if f'"{_W_NS}"' not in xml[:4000] or not _BODY_OPEN.search(xml):
        raise FormError("the Word file is in a form this app cannot write into")
    places, several, ticks = locate_word(xml)
    if len(places) == 1:
        place = places[0]
        new = xml[: place.start] + _paras_xml(paras, place.model, draft, None) + xml[place.end :]
        done = {"placed": "in_form", "where": f"the contractor's Word form, {place.where}"}
    else:
        tail = _BODY_SECT.search(xml)
        at = tail.start() if tail else xml.rindex("</w:body>")
        new = xml[:at] + _paras_xml(paras, None, draft, APPENDED_HEADING) + xml[at:]
        done = {"placed": "appended", "where": f"the end of the contractor's Word form, under a new heading '{APPENDED_HEADING}'",
                "why": _why_appended(len(places), several)}
    if draft:
        body = _BODY_OPEN.search(new)
        top = f'<w:p><w:r><w:rPr><w:b/><w:color w:val="B91C1C"/></w:rPr><w:t xml:space="preserve">{_xml_text(DRAFT_TOP)}</w:t></w:r></w:p>'
        new = new[: body.end()] + top + new[body.end() :]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            body_bytes = new.encode("utf-8") if info.filename == "word/document.xml" else src.read(info.filename)
            dst.writestr(info, body_bytes)
    done["ticks"] = ticks
    return out.getvalue(), done


def _why_appended(found: int, several: int) -> str:
    if found > 1:
        return f"the form has {found} places that could hold the answer, so none was guessed"
    if several:
        return "the form has one answer row per item, so no row was guessed"
    return "no answer box was found on the form with certainty"


# ------------------------------------------------------------------------------------------------------------------ PDF

#: The smallest type the answer is written in on the form itself; smaller than this goes to a new page.
MIN_PT = 7.5
_MARGIN = 40


def _html_paras(paras: list[Para], draft: bool, heading: str | None, size: float) -> str:
    parts = [f"<p style='font-weight:bold;font-size:{size + 3}pt;margin:0 0 6pt 0'>{_xml_text(heading)}</p>"] if heading else []
    if draft:
        parts.append(f"<p style='font-weight:bold;color:#B91C1C;margin:0 0 4pt 0'>{_xml_text(DRAFT_LABEL)}</p>")
    for para in paras:
        runs = _xml_text(para.prefix) + "".join(
            (f"<b>{_xml_text(t)}</b>" if b else _xml_text(t)) for t, b, _held in para.runs if t
        )
        parts.append(f"<p style='margin:0 0 4pt 0'>{runs}</p>")
    return f"<div style='font-family:sans-serif;font-size:{size}pt;line-height:1.25'>{''.join(parts)}</div>"


def _pdf_field(doc, paras: list[Para], draft: bool):
    """The one empty text field named as a reply label, filled; None when there is not exactly one."""
    import pymupdf

    hits = []
    for page in doc:
        for w in page.widgets() or []:
            if w.field_type == pymupdf.PDF_WIDGET_TYPE_TEXT and is_reply_label(w.field_label or w.field_name or "") \
                    and not str(w.field_value or "").strip():
                hits.append((page.number, w))
    if len(hits) != 1:
        return None, len(hits)
    number, w = hits[0]
    text = "\n".join(([DRAFT_LABEL] if draft else []) + [p.text() for p in paras])
    w.field_flags |= pymupdf.PDF_TX_FIELD_IS_MULTILINE
    w.text_fontsize = 0
    w.field_value = text
    w.update()
    return {"placed": "in_form", "where": f"the form field '{_short(w.field_label or w.field_name)}' on page {number + 1} of the "
            "contractor's PDF"}, 1


def _label_lines(doc) -> list[tuple[int, Any, str]]:
    import pymupdf

    out = []
    for page in doc:
        for block in page.get_text("dict").get("blocks", []):
            for line in block.get("lines", []):
                text = "".join(s.get("text", "") for s in line.get("spans", []))
                if is_reply_label(text):
                    out.append((page.number, pymupdf.Rect(line["bbox"]), text))
    return out


def _free_area(page, label) -> Any:
    """The empty area under the label (cut at the next text, picture or ruled line), else beside it; None when neither is usable."""
    import pymupdf

    right_edge = page.rect.x1 - _MARGIN
    blocks = [pymupdf.Rect(b[:4]) for b in page.get_text("blocks")]
    pictures = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    rules: list[Any] = []
    for d in page.get_drawings():
        for item in d.get("items", []):
            if item[0] == "l":
                a, b = item[1], item[2]
                rules.append(pymupdf.Rect(min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y)))
            elif item[0] == "re":
                r = pymupdf.Rect(item[1])
                rules += [pymupdf.Rect(r.x0, r.y0, r.x1, r.y0), pymupdf.Rect(r.x0, r.y1, r.x1, r.y1),
                          pymupdf.Rect(r.x0, r.y0, r.x0, r.y1), pymupdf.Rect(r.x1, r.y0, r.x1, r.y1)]

    def clear(area) -> bool:
        return not any(area.intersects(r) for r in blocks + pictures if not label.contains(r) and not r.contains(label))

    # below: from the label down to the first text, picture or horizontal rule across the band
    below = pymupdf.Rect(label.x0, label.y1 + 2, right_edge, page.rect.y1 - _MARGIN)
    stops = [r.y0 for r in blocks + pictures if r.y0 > label.y1 + 1 and r.x1 > below.x0 and r.x0 < below.x1 and not r.contains(label)]
    stops += [r.y0 for r in rules if r.height < 2 and r.y0 > label.y1 + 3 and r.x0 <= label.x0 + 4 and r.x1 >= label.x1]
    if stops:
        below.y1 = min(stops) - 2
    for r in rules:  # a vertical rule to the right of the label closes the band
        if r.width < 2 and r.x0 > label.x1 + 4 and r.y0 < below.y1 and r.y1 > below.y0:
            below.x1 = min(below.x1, r.x0 - 3)
    if below.height >= 40 and below.width >= 150 and clear(below):
        return below
    # beside: from the label to the right, down to the next text below
    beside = pymupdf.Rect(label.x1 + 6, label.y0 - 1, right_edge, below.y1 if below.y1 > label.y1 + 20 else label.y1 + 40)
    verticals = [r.x0 for r in rules if r.width < 2 and r.x0 > label.x1 + 1 and r.y0 <= label.y0 + 2 and r.y1 >= label.y1 - 2]
    if verticals:
        beside.x0 = min(verticals) + 3
    if beside.width >= 200 and beside.height >= 30 and clear(beside):
        return beside
    return None


def fill_pdf(data: bytes, paras: list[Para], draft: bool) -> tuple[bytes, dict[str, Any]]:
    """The contractor's PDF with the reply written in; (new bytes, what was done)."""
    import pymupdf

    with pdf_guard.held():
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception as exc:
            raise FormError("the PDF could not be opened (it may be damaged)") from exc
        try:
            if doc.needs_pass or doc.is_encrypted:
                raise FormError("the PDF is locked with a password")
            if doc.page_count == 0:
                raise FormError("the PDF has no pages")
            done, fields = _pdf_field(doc, paras, draft)
            why = "the form has more than one fillable answer field, so none was guessed" if fields > 1 else None
            if done is None and not why:
                labels = _label_lines(doc)
                if len(labels) == 1:
                    number, rect, text = labels[0]
                    page = doc[number]
                    area = _free_area(page, rect)
                    if area is not None:
                        for size in (10, 9, 8, MIN_PT):
                            spare, _scale = page.insert_htmlbox(area, _html_paras(paras, draft, None, size), scale_low=1)
                            if spare >= 0:
                                done = {"placed": "in_form", "where": f"the contractor's PDF, page {number + 1}, in the empty space "
                                        f"{'under' if area.y0 > rect.y1 else 'beside'} '{_short(text)}'"}
                                break
                        if done is None:
                            why = "the answer is longer than the space on the form"
                    else:
                        why = "no empty answer space was found on the form with certainty"
                elif len(labels) > 1:
                    why = f"the form has {len(labels)} places that could hold the answer, so none was guessed"
            if done is None:
                first_new = doc.page_count + 1
                _append_pages(doc, paras, draft)
                done = {"placed": "appended", "where": f"a new last page (page {first_new}) of the contractor's PDF",
                        "why": why or "no answer box was found on the form with certainty"}
            if draft:
                top = doc[0]
                top.insert_htmlbox(pymupdf.Rect(_MARGIN, 6, top.rect.x1 - _MARGIN, 30),
                                   f"<p style='font-family:sans-serif;font-size:9pt;font-weight:bold;color:#B91C1C'>{_xml_text(DRAFT_TOP)}</p>")
            done["ticks"] = any(w.field_type in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON)
                                for page in doc for w in (page.widgets() or []))
            return doc.tobytes(garbage=0, deflate=True), done
        finally:
            doc.close()


@pdf_guard.guarded
def _append_pages(doc, paras: list[Para], draft: bool) -> None:
    import pymupdf

    last = doc[-1].rect
    story = pymupdf.Story(html=_html_paras(paras, draft, APPENDED_HEADING, 10))
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    where = pymupdf.Rect(56, 56, last.width - 56, last.height - 56)
    more = True
    while more:
        device = writer.begin_page(pymupdf.Rect(0, 0, last.width, last.height))
        more, _ = story.place(where)
        story.draw(device)
        writer.end_page()
    writer.close()
    added = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    doc.insert_pdf(added)
    added.close()


# ------------------------------------------------------------------------------------------------------------------ the query

def _kind_of(attachment: dict[str, Any]) -> str | None:
    name = str(attachment.get("filename") or "").lower()
    media = str(attachment.get("media_type") or "").lower()
    if name.endswith(".docx") or media == WORD_MEDIA:
        return "word"
    if name.endswith(".pdf") or media == PDF_MEDIA:
        return "pdf"
    if name.endswith(".doc") or media == "application/msword":
        return "old_word"
    return None


def choices(query: dict[str, Any], may_read) -> list[dict[str, Any]]:
    """The query's own Word and PDF attachments the caller may open, Word first, in the order the mail brought them."""
    out = []
    for message in query.get("messages") or []:
        for a in message.get("attachments") or []:
            kind = _kind_of(a)
            if kind is None or not a.get("document_id") or not may_read(a["document_id"]):
                continue
            if str(a.get("scan_status") or "") in {"flagged", "unchecked"}:
                continue
            out.append({"attachment_id": a["id"], "document_id": a["document_id"], "filename": a.get("filename"), "kind": kind})
    order = {"word": 0, "pdf": 1, "old_word": 2}
    return sorted(out, key=lambda c: order[c["kind"]])


def _stored_bytes(document_id: str) -> bytes | None:
    from .db import connect

    with connect() as conn:
        row = conn.execute("SELECT stored_path FROM documents WHERE id = ?", (document_id,)).fetchone()
    if row is None or not row["stored_path"]:
        return None
    path = Path(stored_paths.local(row["stored_path"]))
    return path.read_bytes() if path.is_file() else None


def _folder() -> Path:
    folder = settings.data_dir / "query_returns"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _safe_stem(name: str) -> str:
    stem = Path(str(name or "form")).stem
    return re.sub(r"[^A-Za-z0-9._ -]{1,50}", "_", stem)[:80].strip() or "form"


def build(query: dict[str, Any], may_read, attachment_id: str | None = None) -> dict[str, Any]:
    """Make (or reuse) the returned document for the query's latest draft. The caller has already passed the query's access checks
    and may read every attachment offered (`may_read`). Returns what the screen shows and the file's path."""
    from .technical_query_docx import APPROVED_STATES

    draft = (query.get("drafts") or [None])[-1]
    if draft is None:
        raise ValueError("a reply is needed before the contractor's document can be made")
    approved = query.get("status") in APPROVED_STATES
    offered = choices(query, may_read)
    picked = next((c for c in offered if c["attachment_id"] == attachment_id), None) if attachment_id else None
    if attachment_id and picked is None:
        raise LookupError("that attachment is not one of this query's forms you may open")
    picked = picked or next((c for c in offered if c["kind"] in {"word", "pdf"}), None) or (offered[0] if offered else None)
    paras = reply_paragraphs(query, draft)
    base = {
        "approved": approved,
        "label": None if approved else DRAFT_LABEL,
        "choices": [{k: c[k] for k in ("attachment_id", "filename", "kind")} for c in offered],
        "draft_id": draft["id"],
    }
    why = None
    if picked is None:
        why = "the query has no Word or PDF attachment you may open"
    elif picked["kind"] == "old_word":
        why = "the form is an old Word file (.doc); the app can write only into .docx Word files and PDFs"
    else:
        data = _stored_bytes(picked["document_id"])
        if data is None:
            why = "the form's file is no longer on this computer"
        else:
            digest = hashlib.sha256(data + json.dumps([p.text() for p in paras]).encode() + bytes([approved])).hexdigest()[:16]
            ext = "docx" if picked["kind"] == "word" else "pdf"
            target = _folder() / f"{query['id']}-{draft['id']}-{digest}.{ext}"
            meta = target.with_suffix(".json")
            try:
                if target.is_file() and meta.is_file():
                    done = json.loads(meta.read_text())
                else:
                    filled, done = (fill_word if ext == "docx" else fill_pdf)(data, paras, not approved)
                    target.write_bytes(filled)
                    meta.write_text(json.dumps(done))
                log.info("technical query: returned document made (%s, %s)", ext, done.get("placed"))
                name = f"{_safe_stem(picked['filename'])}{'' if approved else '-DRAFT'}.{ext}"
                return {**base, "kind": picked["kind"], "attachment_id": picked["attachment_id"], "filename": name,
                        "path": str(target), "where": done["where"], "placed": done["placed"], "why_appended": done.get("why"),
                        "ticks": bool(done.get("ticks")), "fallback": None}
            except FormError as exc:
                why = str(exc)
    from . import technical_query_docx

    path = technical_query_docx.render(query)
    log.info("technical query: returned document is the generated letter (no usable form)")
    return {**base, "kind": "letter", "attachment_id": picked["attachment_id"] if picked else None,
            "filename": f"technical-query-{query['id']}{'' if approved else '-DRAFT'}.docx", "path": str(path),
            "where": None, "placed": "letter", "why_appended": None, "ticks": False, "fallback": why}


def sentence(result: dict[str, Any]) -> str:
    """The one plain line the screen shows about where the answer is."""
    if result["kind"] == "letter":
        return f"The contractor's form could not be used: {result['fallback']}. This is the app's own reply letter instead."
    if result["placed"] == "in_form":
        line = f"Written into: {result['where']}."
    else:
        line = f"Added at {result['where']}: {result['why_appended']}. Nothing on the form was changed."
    if result.get("ticks"):
        line += " The form has tick boxes; they were left for the engineer to mark."
    return line


# ------------------------------------------------------------------------------------------------------------------ the view

def _pdf_pages(data: bytes) -> tuple[list[str], int]:
    import base64


    pages: list[str] = []
    with pdf_guard.open_pdf(stream=data, filetype="pdf") as doc:
        total = doc.page_count
        for page in doc.pages(0, min(total, MAX_VIEW_PAGES)):
            png = page.get_pixmap(dpi=110).tobytes("png")
            pages.append("data:image/png;base64," + base64.b64encode(png).decode("ascii"))
    return pages, total


def _word_to_pdf(data: bytes) -> bytes | None:
    """The Word file as a PDF through LibreOffice on this computer, sandboxed and one at a time (`vector_convert`); None without it."""
    import os
    import tempfile

    from . import vector_convert

    exe = vector_convert.converter_path()
    if exe is None:
        return None
    with vector_convert._ONE_AT_A_TIME, tempfile.TemporaryDirectory(prefix="tq-return-") as folder:
        root = Path(folder)
        source, out = root / "form.docx", root / "out"
        out.mkdir()
        source.write_bytes(data)
        env = {**os.environ, "HOME": str(root)}
        if vector_convert._run(vector_convert._argv(exe, root, out, source, "pdf"), env):
            return None
        made = out / "form.pdf"
        return made.read_bytes() if made.is_file() else None


def _word_text_html(data: bytes) -> str:
    """A plain view of the Word file's words (paragraphs and table rows), for a computer without the converter."""
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8")
    parts: list[str] = []

    def walk(nodes: list[Node]) -> None:
        for node in nodes:
            if node.kind == "p":
                parts.append(f"<p>{_xml_text(node.text()) or '&nbsp;'}</p>")
            elif node.kind == "tbl":
                rows = "".join("<tr>" + "".join(f"<td>{_xml_text(c.text())}</td>" for c in _kids(r, "tc")) + "</tr>"
                               for r in _kids(node, "tr"))
                parts.append(f"<table>{rows}</table>")
            elif node.kind == "sdt":
                walk(node.children)

    walk(_tree(xml))
    return "".join(parts)


def view(result: dict[str, Any]) -> dict[str, Any]:
    """Pictures of the produced file's pages (cached beside it), or for a Word file on a computer with no converter its words."""
    path = Path(result["path"])
    data = path.read_bytes()
    cache = path.with_suffix(path.suffix + ".view.json")
    if cache.is_file():
        try:
            return json.loads(cache.read_text())
        except ValueError:  # a damaged cache is drawn again below and written over
            log.info("technical query: returned document view cache unreadable; drawn again")
    shown: dict[str, Any] = {"pages": [], "total_pages": 0, "html": None, "note": None}
    pdf = data if path.suffix == ".pdf" else _word_to_pdf(data)
    if pdf is not None:
        shown["pages"], shown["total_pages"] = _pdf_pages(pdf)
        if shown["total_pages"] > len(shown["pages"]):
            shown["note"] = f"The first {len(shown['pages'])} of {shown['total_pages']} pages are shown. The download holds them all."
    else:
        shown["html"] = _word_text_html(data)
        shown["note"] = "This computer cannot draw the Word pages, so only the words are shown. Download the file to see the layout."
    cache.write_text(json.dumps(shown))
    return shown


# ------------------------------------------------------------------------------------------------------------------ the reply email

#: Characters never allowed in a header value (CR, LF and the other control characters): a header can never be split or added.
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029\u0085]")
_MESSAGE_ID = re.compile(r"<[^<>\s]{1,250}>")
_RE_PREFIX = re.compile(r"^(?:[ \t]{0,5}(?:re|aw|fw|fwd)[ \t]{0,3}:[ \t]{0,5}){1,10}", re.IGNORECASE)
#: How to use the reply email, in one plain line for the screen.
EMAIL_HOW = ("Open the file in your mail program (Outlook, Apple Mail or Thunderbird), check it and press Send there. "
             "Using Gmail in the browser: copy the reply text and attach the downloaded document.")
_PLAIN_ADDRESS = re.compile(r"[^@\s<>,;\"()\[\]]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}")


def _header(value: Any, cap: int = 300) -> str:
    return " ".join(_CONTROL.sub(" ", str(value or "")).split())[:cap]


def _address(raw: Any) -> str | None:
    """The one plain address of a stored From line, or None (never a name part, never a second address)."""
    from email.utils import getaddresses

    found = [a for _n, a in getaddresses([_header(raw, 500)]) if a]
    if len(found) != 1 or not _PLAIN_ADDRESS.fullmatch(found[0]):
        return None
    return found[0]


def reply_text(paras: list[Para], attached: str) -> str:
    """The plain body: a greeting, the approved answer's paragraphs, and a line about the attachment."""
    body = "\n\n".join(p.text().strip() for p in paras if p.text().strip())
    return f"Dear Sir or Madam,\n\n{body}\n\nPlease see the attached {attached}.\n"


def reply_email(query: dict[str, Any], result: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
    """A ready reply email (.eml) for THIS query: To the stored sender of its latest received mail, 'Re:' its subject, threaded on the
    stored message ids, the approved answer in plain words and the returned document attached. NOTHING IS SENT: the engineer opens it
    in their own mail program. Only after approval; every header value has its line breaks and control characters taken out; the
    address comes from the stored received mail only. Cc: none (the engineer adds one in the mail program)."""
    from email.message import EmailMessage
    from email.utils import formatdate

    from .technical_query_docx import APPROVED_STATES

    if query.get("status") not in APPROVED_STATES or not result.get("approved"):
        raise ValueError("the reply email is made only after an engineer approves the reply")
    inbound = [m for m in query.get("messages") or [] if m.get("is_inbound", 1)]
    last = inbound[-1] if inbound else {}
    to = _address(last.get("from_address"))
    subject = _RE_PREFIX.sub("", _header((inbound[0] if inbound else {}).get("subject") or query.get("subject"), 250))
    ids = [_header(m.get("internet_message_id"), 260) for m in inbound]
    ids = [i for i in ids if _MESSAGE_ID.fullmatch(i)]
    draft = (query.get("drafts") or [None])[-1] or {}
    message = EmailMessage()
    if to:
        message["To"] = to
    message["Subject"] = f"Re: {subject}" if subject else "Re: your technical query"
    message["Date"] = formatdate(localtime=True)
    message["X-Unsent"] = "1"  # Outlook opens it as a message to send, not as one received
    if ids:
        message["In-Reply-To"] = ids[-1]
        message["References"] = " ".join(ids[-20:])
    message.set_content(reply_text(reply_paragraphs(query, draft), "letter" if result["kind"] == "letter" else "form"))
    subtype = "pdf" if result["kind"] == "pdf" else WORD_MEDIA.split("/", 1)[1]
    message.add_attachment(Path(result["path"]).read_bytes(), maintype="application", subtype=subtype,
                           filename=_header(result["filename"], 120))
    return message.as_bytes(), {"to": to, "had_cc": bool(last.get("cc_addresses"))}
