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
engineer approves, the file says "Draft, to be checked by an engineer" at the top and at the answer, and the sentences the checks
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
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Only pdf_guard at import time: the PDF worker process (`tq_pdf_worker`) imports this module and must load no settings, database or
# secrets; `config` and `stored_paths` are imported where they are used.
from . import pdf_guard, tq_form_boxes
from . import technical_query_clean as C

log = logging.getLogger(__name__)

#: The label every produced file carries until an engineer approves (owner, 22 Dec 2026).
DRAFT_LABEL = "Draft, to be checked by an engineer"
DRAFT_TOP = f"{DRAFT_LABEL}. Not for sending until an engineer approves it."


def draft_label() -> str:
    """THE ONE HOME of the words every produced file carries until an engineer approves (the approval-modes work may swap them)."""
    return DRAFT_LABEL


def draft_top() -> str:
    """The first line of a draft file."""
    return f"{draft_label()}. Not for sending until an engineer approves it."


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
#: The owner's side: who writes the answer.
_OWNER_SIDE = frozenset({"company", "client", "owner", "employer", "purchaser", "engineer", "consultant", "pmc"})
#: Owner-side and joining words a reply label may hold around its reply word.
_ALLOWED = frozenset({"company", "client", "owner", "employer", "purchaser", "engineer", "consultant", "pmc", "by", "from", "of",
                      "to", "the", "and", "or", "comments", "comment", "remarks", "technical", "query", "queries", "tq", "cfc",
                      "clarification", "final", "for", "with", "s", "txt", "text", "field", "fld"}) | _REPLY_WORDS | _ASKING_SIDE
_TOKEN = re.compile(r"[A-Za-z0-9]{1,40}")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
_TRAILER = re.compile(r"[\s:.\-\u2013\u2014_*]{0,20}$")
#: A leading item number a form puts before its label: "2.", "2.0", "3)", "Section 3 -" (reviewer B of #2325: "2. Company Response").
_LEAD_NUMBER = re.compile(r"^[ \t]{0,5}(?:section[ \t]{1,3})?\d{1,3}(?:\.\d{1,3}){0,3}[.)]?[ \t]{0,5}[-\u2013\u2014:]?[ \t]{0,5}",
                          re.IGNORECASE)
#: A trailing bracket after the label: "(Rev 1)", "(to be completed by Company)".
_TRAIL_BRACKET = re.compile(r"[ \t]{0,5}\([^()]{0,60}\)[ \t:.]{0,5}$")
#: A word right after the reply word that makes the line a name or date box, not the answer box ("Response by", "Reply date").
_NAME_BOX = frozenset({"by", "from", "date", "dated", "no", "number", "ref", "reference", "name", "sign", "signature", "signed",
                       "required", "due", "status", "time"})


def is_reply_label(text: str) -> bool:
    """A short line that names the place for COMPANY's reply: at most 8 words, a reply word, only owner-side or joining words around
    it (or ONE all-capital name of 2 to 8 letters before the reply word, an organisation's short name), and no asking-side word
    before the reply word. A leading item number ("2.", "2.0") and a trailing bracket ("(Rev 1)") are read past. A date, number,
    status, name or signature field never matches, nor a name box such as "Response by" / "Reply date" (`_NAME_BOX`)."""
    raw = str(text or "")[:200]
    if not raw.strip() or len(raw) > 120:
        return False
    raw = raw.replace("\u2019", "'")
    raw = _TRAIL_BRACKET.sub("", _TRAILER.sub("", raw))
    raw = _TRAILER.sub("", _LEAD_NUMBER.sub("", raw)).replace("'s", " s")
    tokens = _TOKEN.findall(_CAMEL.sub(" ", raw))
    if not 1 <= len(tokens) <= 8:
        return False
    low = [t.lower() for t in tokens]
    at = next((i for i, t in enumerate(low) if t in _REPLY_WORDS), None)
    if at is None or any(t in _ASKING_SIDE for t in low[:at]):
        return False
    after = low[at + 1] if at + 1 < len(low) else None
    if after in _NAME_BOX and not (after in {"by", "from"} and at + 2 < len(low) and low[at + 2] in _OWNER_SIDE):
        return False  # "Response by" is a name box; "Response by COMPANY" still names the answer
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
# The heading's opening marks only; its words are cut with str.strip/rstrip, never by a pattern with two open-ended runs (reviewer A
# of #2325: the old `(.*?)\s*#*\s*$` took 45 s on '# ' + 50,000 '#' + 'x').
_HEADING = C.HEADING
#: The longest reply line the line patterns look at; a longer line is kept as plain words.
_LINE_CAP = 4000
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")


class FormError(Exception):
    """The form cannot be written into; the message is the plain reason shown on screen."""


@dataclass
class Para:
    """One paragraph of the reply: runs of (text, bold, held)."""

    runs: list[tuple[str, bool, bool]] = field(default_factory=list)
    prefix: str = ""

    def text(self) -> str:
        return self.prefix + "".join(r[0] for r in self.runs)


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
        if not pieces or (len(lead) <= _LINE_CAP and _RULE.match(lead)) or not "".join(str(p.get("t") or "") for p in pieces).strip():
            continue
        para = Para()
        bold = bool(len(pieces) == 1 and pieces[0].get("head"))
        if len(lead) > _LINE_CAP:
            pass  # too long to be a heading, bullet or numbered line: kept as plain words
        elif m := _HEADING.match(lead):
            lead, bold = lead[m.end() :].strip().rstrip("#").strip(), True
        elif m := _BULLET.match(lead):
            lead, para.prefix = m.group(1), "• "
        elif m := _NUMBERED.match(lead):
            lead, para.prefix = m.group(2), f"{m.group(1)}. "
        line: list[tuple[str, bool]] = []
        for j, piece in enumerate(pieces):
            words = lead.strip() if j == 0 else str(piece.get("t") or "").strip()
            if bold and j == 0:
                words = words.strip("*").strip()
            line += [(" ", False)] * bool(j) + [(words, bool(piece.get("flag")) and not piece.get("wide"))]  # the space between two sentences is never held
        # the whole line at once: bold may open in one sentence and close in the next
        para.runs = [(r.text, r.bold, bool(r.tag)) for r in C.inline(line, bold=bold)]
        if para.runs:
            out.append(para)
    return out


# ------------------------------------------------------------------------------------------------------------------ Word

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
# One tag of the kinds the locator follows. Bounded attribute run; linear on any text (timed on 50,000 spaces).
_TAG = re.compile(r"<(/?)w:(tbl|tr|tc|p|t|sdt|txbxContent)(?=[\s>/])([^<>]{0,4000})>")
#: An element's body runs only to its own closing tag and never past the next opening of the same element, and is at most a few
#: thousand characters: each pattern looks at every character a bounded number of times (reviewer A of #2325, round 2: 100,000
#: unclosed openings took 24 s with an unbounded look).
_PPR = re.compile(r"<w:pPr\s{0,5}/>|<w:pPr(?:\s[^<>]{0,400})?>(?:[^<]|<(?!/?w:pPr[\s>/])){0,8000}?</w:pPr>")
_RPR_IN_PPR = re.compile(r"<w:rPr(?:\s[^<>]{0,400})?>(?:[^<]|<(?!/?w:rPr[\s>/])){0,4000}?</w:rPr>")
_GRID_SPAN = re.compile(r"<w:gridSpan\s[^<>]{0,100}w:val=\"(\d{1,3})\"")
_VMERGE = re.compile(r"<w:vMerge(?P<a>[^<>]{0,100})/?>")
_NOT_EMPTY_MARKS = ("<w:drawing", "<w:pict", "<w:object", "<w:fldChar", "<w:fldSimple", "<w:sdt", "<w:sym", "<w:tbl>", "<w:tbl ",
                    "<m:oMath")  # an equation alone in a box is the contractor's content, never empty space
#: Contractor markup an otherwise empty paragraph may hold (a tracked deletion or insertion, a comment, a bookmark, a permission
#: range, a move): such a paragraph still counts as space for the answer, but it is KEPT, after the answer (reviewer A of #2325).
_KEEP_MARKS = ("<w:del ", "<w:del>", "<w:ins ", "<w:ins>", "<w:commentRange", "<w:commentReference", "<w:bookmarkStart",
               "<w:bookmarkEnd", "<w:permStart", "<w:permEnd", "<w:moveFrom", "<w:moveTo")
#: A box that holds only a placeholder ("Pending", "TBA", "N/A", "-") is NOT empty: the contractor's words are never replaced, so
#: such a form gets the headed section instead, and the screen says why (reviewer B of #2325).
_PLACEHOLDER = re.compile(r"(?:pending|tba|tbc|tbd|n/?a|nil|none|open|later|awaited|to follow|to be advised|[-\u2013\u2014.?_x]{1,40})",
                          re.IGNORECASE)
_NUMPR = re.compile(r"<w:numPr\s{0,5}/>|<w:numPr(?:\s[^<>]{0,200})?>(?:[^<]|<(?!/?w:numPr[\s>/])){0,2000}?</w:numPr>")
_PSTYLE = re.compile(r"<w:pStyle\s[^<>]{0,200}w:val=\"([^\"<>]{1,200})\"[^<>]{0,100}/>")
_STYLE_DEF = re.compile(r"<w:style\s[^<>]{0,300}w:styleId=\"([^\"<>]{1,200})\"[^<>]{0,300}>((?:[^<]|<(?!/?w:style[\s>/])){0,20000}?)"
                        r"</w:style>")
_RUN_TEXT = re.compile(r"<w:t(?:\s[^<>]{0,200})?>[^<]{0,200}</w:t>")
_HIGHLIGHT = re.compile(r"<w:highlight\s[^<>]{0,200}/>|<w:shd\s[^<>]{0,300}/>")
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


#: The most elements read from a Word form, and the deepest nesting (a table in a cell in a table...): a real form has a few thousand
#: elements and tables two or three deep; past these the form is refused and the reply letter is used (reviewer A of #2325, round 2:
#: 3,000 nested tables crashed the routes).
MAX_WORD_ELEMENTS = 200_000
#: An opening tag of a part the reader tracks that is longer than `_TAG` reads: the reader would not see it, so the form is refused
#: (reviewer A of #2325, round 3). Each match starts at a '<' and runs over no '<', so the look is linear.
_LONG_TAG = re.compile(r"<w:(?:tbl|tr|tc|p|t|sdt|txbxContent)(?=[\s>/])[^<>]{4001}")
MAX_WORD_DEPTH = 80
TOO_COMPLEX = "the form is too complex to fill safely"


def _tree(xml: str) -> list[Node]:
    """The paragraphs, tables, rows, cells and text runs of document.xml with their exact offsets (top-level nodes returned).
    FormError past MAX_WORD_ELEMENTS elements or MAX_WORD_DEPTH levels."""
    if _LONG_TAG.search(xml):
        raise FormError(TOO_COMPLEX)
    roots: list[Node] = []
    stack: list[Node] = []
    count = 0
    for m in _TAG.finditer(xml):
        count += 1
        if count > MAX_WORD_ELEMENTS or len(stack) > MAX_WORD_DEPTH:
            raise FormError(TOO_COMPLEX)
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
    """Where the answer goes: the span of empty paragraphs it replaces (or an insert point), the paragraph to copy the look from, and
    the paragraphs in that span that hold contractor markup (kept, after the answer)."""

    start: int
    end: int
    model: str | None
    where: str
    keep: list[str] = field(default_factory=list)
    kind: str = tq_form_boxes.REPLY
    box: Node | None = None


@dataclass
class Found:
    """What the locator found: the places, how many headers stand over several answer rows, the answer boxes that already hold a
    placeholder ("Pending"), and whether the form has tick boxes."""

    places: list[Place] = field(default_factory=list)
    labels: Counter = field(default_factory=Counter)
    several: int = 0
    placeholders: list[tuple[str, str]] = field(default_factory=list)
    ticks: bool = False


def _place(xml: str, paras: list[Node], where: str, kind: str) -> Place:
    marked = [p for p in paras if any(m in xml[p.start : p.end] for m in _KEEP_MARKS)]
    keep = [_RUN_TEXT.sub("", xml[p.start : p.end]) if tq_form_boxes.is_prompt(p.text()) else xml[p.start : p.end] for p in marked]
    plain = [p for p in paras if p not in marked]
    model = xml[plain[0].start : plain[0].end] if plain else None
    return Place(paras[0].start, paras[-1].end, model, where, keep, kind, paras[0])


def _open_lead(xml: str, cell: Node) -> list[Node]:
    """The empty paragraphs (or the form's own "Write here") that open a box; [] when the box opens with words, holds anything but
    the form's own foot ("Query Closed: Yes / No") under them, continues a merged cell, or holds a table, a picture or a field. One blank line stays before a foot."""
    if any(k.kind != "p" for k in cell.children) or _continues_merge(xml, cell):
        return []
    paras = _kids(cell, "p")
    lead = 0
    while lead < len(paras) and (_empty_para(xml, paras[lead]) or (
            tq_form_boxes.is_prompt(paras[lead].text()) and not any(m in xml[paras[lead].start : paras[lead].end] for m in _NOT_EMPTY_MARKS))):
        lead += 1
    foot = [p for p in paras[lead:] if not _empty_para(xml, p)]
    if not all(tq_form_boxes.is_foot(p.text()) for p in foot):
        return []
    if foot and lead > 1 and _empty_para(xml, paras[lead - 1]):
        lead -= 1
    return paras[:lead]


def _grid_cells(xml: str, row: Node) -> list[tuple[int, Node]]:
    out, col = [], 0
    for cell in _kids(row, "tc"):
        out.append((col, cell))
        col += _span(xml, cell)
    return out


def _placeholder(cell: Node) -> str | None:
    text = " ".join(cell.text().split())
    return text if text and _PLACEHOLDER.fullmatch(text[:60]) else None


def _wrapped_between(parent: Node, first: Node, last: Node) -> bool:
    """A row or a cell in a content control stands between the two (or inside either, for rows): it is not in the grid, so the box
    after it is not the next one."""
    return any(k.kind == "sdt" and first.start < k.start < last.start for k in parent.children) or (
        first.kind == "tr" and bool(_kids(first, "sdt") or _kids(last, "sdt")))


def _header_row(grid: list[list[tuple[int, Node]]], i: int) -> bool:
    """A row of column headings: the table's first row (or the first after a row of another layout), every cell holding a short
    heading and none a placeholder. Only under such a heading is the box BELOW ever the answer box (reviewer B of #2325)."""
    layout = [c for c, _n in grid[i]]
    if i > 0 and [c for c, _n in grid[i - 1]] == layout:
        return False
    cells = [n for _c, n in grid[i]]
    return len(cells) >= 2 and all(n.text().strip() and len(n.text().strip()) <= 80 and not _placeholder(n) for n in cells)


def _places_in_table(xml: str, table: Node, number: int, found: Found) -> None:
    """The answer places a table offers. Beside a row label: the empty box to its right. A label alone in its box: the blank lines
    under it in the same box. A column heading: the box DIRECTLY below, only when exactly one row of the same layout stands under the
    heading row (one row per item, filled or not, is never guessed). A box holding only a placeholder is never used."""
    rows = _kids(table, "tr")
    grid = [_grid_cells(xml, r) for r in rows]
    for i, cells in enumerate(grid):
        for k, (col, cell) in enumerate(cells):
            paras = _kids(cell, "p")
            kind = tq_form_boxes.label_kind(paras[0].text()) if paras and not _kids(cell, "tbl") else None
            if kind is None:
                continue
            found.labels[kind] += 1
            lower = [tq_form_boxes.label_kind(q.text()) for q in paras[1:]]
            found.labels.update(t for t in lower if t in {tq_form_boxes.EVALUATION, tq_form_boxes.RESOLUTION})
            label = _short(paras[0].text())
            right = cells[k + 1][1] if k + 1 < len(cells) else None
            where = f"table {number}, row {i + 1}"
            if right is not None and _wrapped_between(rows[i], cell, right):
                continue
            if right is not None and not _header_row(grid, i):
                if _empty_cell(xml, right):
                    found.places.append(_place(xml, _kids(right, "p"), f"{where}, the box beside '{label}'", kind))
                elif held := _placeholder(right):
                    found.placeholders.append((label, held))
                continue
            blanks = paras[1:]
            if right is None and blanks and all(_empty_para(xml, p) for p in blanks):
                found.places.append(_place(xml, blanks, f"{where}, under '{label}' in the same box", kind))
                continue
            if len(cells) == 1 and not blanks and i + 1 < len(grid) and len(grid[i + 1]) == 1:
                # a title across the whole table: its box is the row directly below, also across the whole table
                below = grid[i + 1][0][1]
                if _wrapped_between(table, rows[i], rows[i + 1]):
                    continue
                if i + 2 < len(grid) and len(grid[i + 2]) == 1 and _empty_cell(xml, below) and _empty_cell(xml, grid[i + 2][0][1]):
                    found.several += 1
                elif lead := _open_lead(xml, below):
                    found.places.append(_place(xml, lead, f"table {number}, row {i + 2}, the box under '{label}'", kind))
                elif held := _placeholder(below):
                    found.placeholders.append((label, held))
                continue
            if not _header_row(grid, i):
                continue
            if any(k.kind == "sdt" and k.start > rows[i].start for k in table.children):
                continue  # rows in a content control are not in the grid: which row is the answer's is not certain
            layout = [c for c, _n in cells]
            under = []
            for j in range(i + 1, len(grid)):
                if [c for c, _n in grid[j]] != layout:
                    break
                under.append(j)
            if len(under) > 1:
                found.several += 1
            elif len(under) == 1:
                below = next(n for c, n in grid[under[0]] if c == col)
                if _empty_cell(xml, below):
                    found.places.append(_place(xml, _kids(below, "p"), f"table {number}, row {under[0] + 1}, the box under '{label}'", kind))
                elif held := _placeholder(below):
                    found.placeholders.append((label, held))


def locate_word(xml: str) -> Found:
    """Every answer place the form offers, the headers over several answer rows, the placeholder-filled answer boxes, tick boxes."""
    roots = _tree(xml)
    found = Found(ticks=bool(_CHECKBOX.search(xml)))
    tables = 0

    def walk(nodes: list[Node], body: bool) -> None:
        nonlocal tables
        for idx, node in enumerate(nodes):
            if node.kind == "tbl":
                tables += 1
                _places_in_table(xml, node, tables, found)
                for row in _kids(node, "tr"):
                    for cell in _kids(row, "tc"):
                        walk(_kids(cell, "tbl"), False)
            elif node.kind == "p" and body and (kind := tq_form_boxes.label_kind(node.text())):
                found.labels[kind] += 1
                after = []
                for nxt in nodes[idx + 1 :]:
                    if nxt.kind == "p" and _empty_para(xml, nxt):
                        after.append(nxt)
                        continue
                    break
                label = _short(node.text())
                if after:
                    found.places.append(_place(xml, after, f"under the heading '{label}'", kind))
                elif idx == len(nodes) - 1:
                    found.places.append(Place(node.end, node.end, None, f"under the heading '{label}'", kind=kind))
            elif node.kind == "sdt":
                walk(node.children, body)

    walk(roots, True)
    return found


def _xml_text(text: str) -> str:
    return html.escape(text, quote=False)


#: What of the form's own look the answer never takes: the colour, weight and marks of a title or a heading row. A box whose empty line
#: carried the white bold letters of the blue title above it gave an answer nobody could read (the owner's picture, 23 Dec 2026).
_LOOK = re.compile(r"<w:(?:color|b|bCs|i|iCs|u|caps|smallCaps|strike|dstrike|vanish|webHidden|outline|shadow|emboss|imprint|effect|em)(?=[\s/>])[^<>]{0,300}/>")
_RED = '<w:color w:val="B91C1C"/>'  # the draft line at the top of a file: never yellow, which marks a sentence to check
#: Said outright, because the paragraph's style may carry that look too; Word's own automatic colour is dark on light and light on dark.
_PLAIN = '<w:b w:val="0"/><w:bCs w:val="0"/><w:i w:val="0"/><w:iCs w:val="0"/><w:vanish w:val="0"/><w:color w:val="auto"/>'
_FONT = re.compile(r"<w:rStyle\s[^<>]{0,300}/>|<w:rFonts(?:\s[^<>]{0,600})?/>")


def _plain_look(rpr: str) -> str:
    """The run properties of the form's paragraph with its font and size only, in the order Word asks for."""
    inner = re.sub(r"^<w:rPr[^<>]{0,400}>|</w:rPr>$", "", rpr) if rpr else ""
    if "<w:rPrChange" in inner:  # a tracked change of the look holds a second set of properties: only its font is taken
        inner = inner[: inner.index("<w:rPrChange")]
    tracked = "".join(re.findall(r"<w:(?:ins|del|moveFrom|moveTo)\s[^<>]{0,300}/>", inner))  # Word asks for these first
    inner = re.sub(r"<w:(?:ins|del|moveFrom|moveTo)\s[^<>]{0,300}/>", "", inner)
    font = _FONT.search(inner.replace("<w:rStyle", "<w:rStyleGone"))
    rest = _LOOK.sub("", _FONT.sub("", inner))
    return f"<w:rPr>{tracked}{font.group(0) if font else ''}{_PLAIN}{rest}</w:rPr>"


def _run_xml(text: str, rpr: str, bold: bool, highlight: bool) -> str:
    rpr = rpr or _plain_look("")  # never the look of the form's own standard style: it can be white
    if bold and '<w:b w:val="0"/>' in rpr:
        rpr = rpr.replace('<w:b w:val="0"/><w:bCs w:val="0"/>', "<w:b/><w:bCs/>")
        bold = False
    extra = ("<w:b/><w:bCs/>" if bold else "") + ('<w:highlight w:val="yellow"/>' if highlight else "")
    if extra:
        rpr = (rpr[: rpr.rindex("</w:rPr>")] + extra + "</w:rPr>") if rpr.endswith("</w:rPr>") else f"<w:rPr>{extra}</w:rPr>"
    return f'<w:r>{rpr}<w:t xml:space="preserve">{_xml_text(text)}</w:t></w:r>'


def _numbered_styles(src: zipfile.ZipFile) -> set[str]:
    """The paragraph styles the answer never takes: one that numbers its paragraphs (reviewer B of #2325, form i), and one that hides its
    words or puts a colour behind them."""
    try:
        if src.getinfo("word/styles.xml").file_size > MAX_WORD_XML:
            raise FormError(TOO_COMPLEX)
        styles = src.read("word/styles.xml").decode("utf-8", "replace")
    except KeyError:
        return set()
    if styles.count("<w:style") > MAX_WORD_ELEMENTS:
        raise FormError(TOO_COMPLEX)
    found = {m.group(1): m.group(2) for m in _STYLE_DEF.finditer(styles)}
    unfit = {s for s, body in found.items() if "<w:numPr" in body or _HIDES.search(body) or any(map(_shaded, _SHD.findall(body)))}
    for _level in range(20):  # a style takes what the style it is based on says
        more = {s for s, body in found.items() if s not in unfit and (b := _BASED.search(body)) and b.group(1) in unfit}
        if not more:
            break
        unfit |= more
    return unfit


_BASED = re.compile(r"<w:basedOn\s[^<>]{0,100}w:val=\"([^\"<>]{1,200})\"")
_HIDES = re.compile(r"<w:highlight\s|<w:(?:vanish|webHidden)(?:\s{0,3}/>|\s{1,3}w:val=\"(?:1|true|on)\")")
_SHD = re.compile(r"<w:shd\s[^<>]{0,300}/>")
_FILL = re.compile(r"w:fill=\"([0-9A-Fa-f]{6})\"")
_AFTER_SHD = re.compile(r"<w:(?:tabs|suppressAutoHyphens|kinsoku|wordWrap|overflowPunct|topLinePunct|autoSpaceDE|autoSpaceDN|bidi|adjustRightInd|snapToGrid|spacing|"
                        r"ind|contextualSpacing|mirrorIndents|suppressOverlap|jc|textDirection|textAlignment|textboxTightWrap|outlineLvl|divId|cnfStyle|rPr|sectPr|"
                        r"pPrChange)(?=[\s/>])|</w:pPr>")
_WHITE = '<w:shd w:val="clear" w:color="auto" w:fill="FFFFFF"/>'


def _shaded(shd: str) -> bool:
    """The shading puts a colour other than white behind the words."""
    fill = _FILL.search(shd)
    return "w:themeFill=" in shd or bool(fill and fill.group(1).upper() != "FFFFFF") or not re.search(r"w:val=\"(?:clear|nil)\"", shd)


def _dark(shd: str) -> bool:
    fill = _FILL.search(shd)
    if not fill:
        return "w:themeFill=" in shd or 'w:val="solid"' in shd
    r, g, b = (int(fill.group(1)[i : i + 2], 16) for i in (0, 2, 4))
    return 0.299 * r + 0.587 * g + 0.114 * b < 150 or 'w:val="solid"' in shd


def _on_dark(xml: str, first: Node, src: zipfile.ZipFile) -> bool:
    """The box the answer goes in is dark (its own shading, its table's, or a dark part of its table's style): Word then writes automatic
    letters white, and another reader writes them black on the dark. The answer's paragraphs get white behind them instead."""
    cell = first.parent
    while cell is not None and cell.kind != "tc":
        cell = cell.parent
    if cell is None:
        return False
    own = _SHD.findall(_props(xml, cell))
    if own:
        return _dark(own[-1])
    table = cell
    while table is not None and table.kind != "tbl":
        table = table.parent
    if table is None:
        return False
    head = xml[table.open_end : table.children[0].start if table.children else table.end]
    style = re.search(r"<w:tblStyle\s[^<>]{0,100}w:val=\"([^\"<>]{1,200})\"", head)
    if any(map(_dark, _SHD.findall(head))):
        return True
    if style is None or "word/styles.xml" not in src.namelist():
        return False
    body = next((m.group(2) for m in _STYLE_DEF.finditer(src.read("word/styles.xml").decode("utf-8", "replace")) if m.group(1) == style.group(1)), "")
    return any(map(_dark, _SHD.findall(body)))


def _behind(ppr: str, white: bool) -> str:
    """The paragraph's properties without the form's own shading (a yellow or dark band meant for its own words), white when asked."""
    ppr = _SHD.sub("", ppr)
    if not white:
        return ppr
    if not ppr.endswith("</w:pPr>"):
        return f"<w:pPr>{_WHITE}</w:pPr>"
    at = _AFTER_SHD.search(ppr).start()
    return ppr[:at] + _WHITE + ppr[at:]


def _paras_xml(paras: list[Para], model: str | None, draft: bool, heading: str | None, numbered: set[str] | frozenset = frozenset(),
               white: bool = False) -> str:
    """The reply's paragraphs in the model paragraph's look, without its list numbering (the reply carries its own numbers)."""
    ppr = rpr = ""
    if model and (m := _PPR.search(model)):
        ppr = _NUMPR.sub("", m.group(0))
        style = _PSTYLE.search(ppr)
        if style and style.group(1) in numbered:
            ppr = ppr.replace(style.group(0), "")
        if r := _RPR_IN_PPR.search(ppr):  # never the shading of the form's own "Write here"
            rpr = _HIGHLIGHT.sub("", r.group(0))
            ppr = ppr.replace(r.group(0), _plain_look(rpr))
    rpr = _plain_look(rpr)
    ppr = _behind(ppr, white)
    out: list[str] = []
    if heading:
        out.append(f"<w:p>{ppr}{_run_xml(heading, rpr, True, False)}</w:p>")
    if draft:
        out.append(f"<w:p>{ppr}{_run_xml(draft_label(), rpr, True, False)}</w:p>")
    for para in paras:
        runs = (_run_xml(para.prefix, rpr, False, False) if para.prefix else "") + "".join(
            _run_xml(t, rpr, b, draft and held) for t, b, held in para.runs if t
        )
        out.append(f"<w:p>{ppr}{runs}</w:p>")
    return "".join(out)


#: Bounds on a Word package, checked from its directory BEFORE anything is unpacked (reviewer A of #2325: a 306 KB file that
#: unpacks to 300 MB). A Word form is a few MB; anything past these is refused and the reply letter is used instead.
MAX_WORD_ENTRIES = 2000
MAX_WORD_UNPACKED = 80 * 1024 * 1024
MAX_WORD_XML = 16 * 1024 * 1024
MAX_WORD_RATIO = 200


def open_word(data: bytes) -> zipfile.ZipFile:
    """The Word package, opened only when its directory is within bounds (entries, total unpacked size, document size, packing
    ratio); FormError with a plain reason otherwise. Nothing is unpacked before the check."""
    try:
        src = zipfile.ZipFile(io.BytesIO(data))
        infos = src.infolist()
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise FormError("the Word file could not be opened (it may be damaged or locked)") from exc
    too_big = FormError("the Word file is too large, or packed in an unusual way, to be opened safely")
    if len(infos) > MAX_WORD_ENTRIES or sum(i.file_size for i in infos) > MAX_WORD_UNPACKED:
        raise too_big
    for info in infos:
        if info.file_size > 1024 * 1024 and info.file_size > MAX_WORD_RATIO * max(info.compress_size, 1):
            raise too_big
        if info.filename == "word/document.xml" and info.file_size > MAX_WORD_XML:
            raise too_big
    return src


def _well_formed(xml: bytes) -> None:
    """The written document must read as XML, through a reader that refuses a DTD and entities and opens nothing (reviewer A of
    #2325, round 3); FormError otherwise, so the reply letter is used and no broken file is ever handed out."""
    from defusedxml import DefusedXmlException
    from defusedxml.ElementTree import ParseError, fromstring

    try:
        fromstring(xml, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (ParseError, DefusedXmlException, ValueError) as exc:
        raise FormError("the form could not be written as a valid Word file") from exc


_ROW_HEIGHT = re.compile(r"<w:trHeight\s[^<>]{0,200}/>")


def _rows_that_grow(xml: str, first: Node | None) -> dict[tuple[int, int], str]:
    """The rows around the answer whose height the form fixes ("exact"), as rows that are at least so high: Word cuts what is longer than a
    fixed row (audit of 28 Dec 2026: 1 of 12 items was to be seen). {(start, end): the height as it is written now}."""
    out = {}
    node = first.parent if first else None
    while node is not None:
        if node.kind == "tr":
            head = min((k.start for k in node.children), default=node.end)
            for m in _ROW_HEIGHT.finditer(xml, node.open_end, head):
                if 'w:hRule="exact"' in m.group(0):
                    out[m.span()] = m.group(0).replace('w:hRule="exact"', 'w:hRule="atLeast"')
        node = node.parent
    return out


def fill_word(data: bytes, paras: list[Para], draft: bool) -> tuple[bytes, dict[str, Any]]:
    """The contractor's .docx with the reply written in; (new bytes, what was done). Only word/document.xml changes."""
    src = open_word(data)
    try:
        xml = src.read("word/document.xml").decode("utf-8")
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError, OSError, RuntimeError) as exc:
        raise FormError("the Word file could not be opened (it may be damaged or locked)") from exc
    if f'"{_W_NS}"' not in xml[:4000] or not _BODY_OPEN.search(xml):
        raise FormError("the Word file is in a form this app cannot write into")
    found = locate_word(xml)
    numbered = _numbered_styles(src)
    chosen = None if found.placeholders else tq_form_boxes.targets(found.labels, found.places)
    if chosen:
        new = xml
        empty = [p for p in chosen if not tq_form_boxes.paras_for(p.kind, paras)]
        written = [p for p in chosen if p not in empty]
        changes = {(p.start, p.end): _paras_xml(tq_form_boxes.paras_for(p.kind, paras), p.model, draft, None, numbered, bool(p.box) and _on_dark(xml, p.box, src))
                   + "".join(p.keep) for p in written}  # fmt: skip
        for p in written:
            changes |= _rows_that_grow(xml, p.box)
        for start, end in sorted(changes, reverse=True):
            new = new[:start] + changes[start, end] + new[end:]
        done = {"placed": "in_form", "where": "the contractor's Word form, " + " and ".join(p.where for p in chosen if p not in empty),
                "left_empty": [_part_name(p.kind) for p in empty]}
    else:
        tail = _BODY_SECT.search(xml)
        at = tail.start() if tail else xml.rindex("</w:body>")
        new = xml[:at] + _paras_xml(paras, None, draft, APPENDED_HEADING) + xml[at:]
        done = {"placed": "appended", "where": f"the end of the contractor's Word form, under a new heading '{APPENDED_HEADING}'",
                "why": _why_appended(len(found.places), found.several, found.placeholders)}
    if draft:
        body = _BODY_OPEN.search(new)
        top = f'<w:p><w:r><w:rPr><w:b/><w:color w:val="B91C1C"/></w:rPr><w:t xml:space="preserve">{_xml_text(draft_top())}</w:t></w:r></w:p>'
        new = new[: body.end()] + top + new[body.end() :]
    written = new.encode("utf-8")
    _well_formed(written)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            body_bytes = written if info.filename == "word/document.xml" else src.read(info.filename)
            dst.writestr(info, body_bytes)
    done["ticks"] = found.ticks
    return out.getvalue(), done


def _part_name(kind: str) -> str:
    return {"evaluation": "COMPANY evaluation", "resolution": "COMPANY resolution"}.get(kind, "COMPANY reply")


def _why_appended(found: int, several: int, placeholders: list[tuple[str, str]] | None = None) -> str:
    if placeholders:
        label, held = placeholders[0]
        return f"the answer box for '{label}' already holds '{_short(held, 20)}', and the contractor's words are never replaced"
    if found > 1:
        return f"the form has {found} places that could hold the answer, so none was guessed"
    if several:
        return "the form has one answer row per item, so no row was guessed"
    return "no empty answer box was found on the form with certainty, and words that stand in a box are never replaced"


# ------------------------------------------------------------------------------------------------------------------ PDF

#: The smallest type the answer is written in on the form itself; smaller than this goes to a new page.
MIN_PT = 7.5
_MARGIN = 40


def _html_paras(paras: list[Para], draft: bool, heading: str | None, size: float) -> str:
    parts = [f"<p style='font-weight:bold;font-size:{size + 3}pt;margin:0 0 6pt 0'>{_xml_text(heading)}</p>"] if heading else []
    if draft:
        parts.append(f"<p style='font-weight:bold;color:#B91C1C;margin:0 0 4pt 0'>{_xml_text(draft_label())}</p>")
    for para in paras:
        runs = _xml_text(para.prefix) + "".join(
            (f"<b>{_xml_text(t)}</b>" if b else _xml_text(t)) for t, b, _held in para.runs if t
        )
        parts.append(f"<p style='margin:0 0 4pt 0'>{runs}</p>")
    return f"<div style='font-family:sans-serif;font-size:{size}pt;line-height:1.25;color:#000000'>{''.join(parts)}</div>"


#: The type sizes the answer is tried in on the form itself, the largest first.
_SIZES = (10, 9, 8, MIN_PT)
#: Why the reply stands on added pages although the form has a field for it.
FIELD_TOO_SMALL = "the form's own field cannot show the whole reply"


def _seen_in(page, rect) -> str:
    """The letters and signs that stand wholly inside this part of the drawn page, in reading order."""
    return "".join(w[4] for w in page.get_text("words", sort=False) if rect.y0 - 1 <= w[1] and w[3] <= rect.y1 + 0.5 and rect.x0 - 1 <= w[0] and w[2] <= rect.x1 + 1)


@pdf_guard.guarded
def _field_size(doc, number: int, xref: int, paras: list[Para]) -> float | None:
    """The type size in which the field shows every word of the reply; None when it shows only a part (audit of 28 Dec 2026: 3 of 12 items
    stood in a field, the rest was in the file and on no page). Tried on a copy and looked at as drawn, with a little room to spare: another
    program sets its lines a little wider."""
    import pymupdf

    words = "".join("".join(p.text() for p in paras).split())
    probe = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
    try:
        page = probe[number]
        w = next((x for x in page.widgets() or [] if x.xref == xref), None)
        if w is None or 0 < (w.text_maxlen or 0) < len("\n".join(p.text() for p in paras)):
            return None
        for size in _SIZES:
            _fill_widget(w, paras, size)
            inside = [x for x in page.get_text("words") if pymupdf.Rect(x[:4]).intersects(w.rect)]
            low = max((x[3] for x in inside), default=w.rect.y1)
            lines = len({round(x[1]) for x in inside})
            room = w.rect.y1 - low
            if words in _seen_in(page, w.rect) and (lines < 4 or room >= 0.05 * (low - w.rect.y0)):
                return size
        return None
    finally:
        probe.close()


def _fill_widget(w, paras: list[Para], size: float) -> None:
    """The reply into a fillable text field: the same words before and after approval (the draft mark is on the page, not in the
    field), so the engineer approves the layout that is sent. `size`: from `_field_size`, never left to the program that opens the form."""
    import pymupdf

    w.field_flags |= pymupdf.PDF_TX_FIELD_IS_MULTILINE
    w.text_fontsize = size
    w.text_color = (0, 0, 0)  # the form's field may be set to white letters
    if w.fill_color and len(w.fill_color) in (1, 3) and sum(w.fill_color) / len(w.fill_color) < 0.6:
        w.fill_color = (1, 1, 1)
    w.field_value = "\n".join(p.text() for p in paras)
    w.update()


def _reply_fields(doc) -> list[tuple[Any, Any]]:
    """The empty text fields NAMED as a reply label, each with its page (a field works only while its page is held)."""
    import pymupdf

    hits = []
    for page in doc:
        for w in page.widgets() or []:
            if w.field_type == pymupdf.PDF_WIDGET_TYPE_TEXT and is_reply_label(w.field_label or w.field_name or "") \
                    and not str(w.field_value or "").strip():
                hits.append((page, w))
    return hits


def _pdf_field(doc, paras: list[Para]):
    """The one empty text field NAMED as a reply label, filled; None when there is not exactly one, or when it cannot show the whole
    reply: (what was done, how many such fields, why not)."""
    hits = _reply_fields(doc)
    if len(hits) != 1:
        return None, len(hits), "the form has more than one fillable answer field, so none was guessed" if hits else None
    page, w = hits[0]
    number = page.number
    size = _field_size(doc, number, w.xref, paras)
    if size is None:
        return None, 1, FIELD_TOO_SMALL
    _fill_widget(w, paras, size)
    return {"placed": "in_form", "where": f"the form field '{_short(w.field_label or w.field_name)}' on page {number + 1} of the "
            "contractor's PDF", "page": number + 1}, 1, None


def _field_at_label(page, label):
    """The fillable text fields that start just under the printed label (overlapping it sideways) or right beside it on its line: a
    field with a machine name ("field_1") under a printed "COMPANY RESPONSE" (reviewer B of #2325, form j2)."""
    import pymupdf

    out = []
    for w in page.widgets() or []:
        if w.field_type != pymupdf.PDF_WIDGET_TYPE_TEXT:
            continue
        r = w.rect
        under = label.y1 - 2 <= r.y0 <= label.y1 + 40 and r.x0 < label.x1 and r.x1 > label.x0
        beside = r.x0 >= label.x1 - 2 and r.y0 < label.y1 and r.y1 > label.y0
        if under or beside:
            out.append(w)
    return out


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
    pictures += [pymupdf.Rect(w.rect) for w in page.widgets() or []]  # a form field is never free space (reviewer B of #2325, j2)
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


#: Bounds on a contractor PDF (reviewer A of #2325): pages read for labels, and the largest page side drawn as a picture.
MAX_PDF_PAGES = 200
#: The longest side of a page picture in pixels: a huge page is drawn smaller, never as a picture of gigabytes.
MAX_PICTURE_PX = 2000


#: Cheap first filters on a contractor PDF, run inside the worker before any page is read (reviewer A of #2325, rounds 2 to 4): objects,
#: notes and fields; the UNPACKED size of EVERY stream (measured from its raw bytes with a bounded decompressor, whatever the stream
#: says about itself); the declared pixels of a picture; and the drawn-form graph (a form drawing another form twice, thirty deep, is
#: a billion draws in a few KB). The real bound is the worker itself: its own process, a wall-clock limit, a memory limit.
MAX_PDF_BYTES = 60 * 1024 * 1024
MAX_PDF_OBJECTS = 50_000  # a form has a few thousand; each is looked at once before any page is read
MAX_PDF_ANNOTS = 3_000
MAX_PAGE_CONTENT = 8 * 1024 * 1024  # one stream, unpacked
MAX_PDF_UNPACKED = 64 * 1024 * 1024  # all streams together, unpacked
MAX_IMAGE_PIXELS = 40_000_000
MAX_PDF_DRAWS = 10_000  # drawn forms reached from all pages, counted through the graph
MAX_FORM_DEPTH = 10
_FILTER_NAME = re.compile(r"/([A-Za-z0-9]{1,40})")
#: Picture codecs: their size is the declared pixels (checked) and the worker's limits; nothing else is unpacked by this check.
_PICTURE_CODECS = {"DCTDecode", "DCT", "JPXDecode", "CCITTFaxDecode", "CCF", "JBIG2Decode"}
_REF = re.compile(r"/([^\s/<>\[\]()%{}]{1,127})\s{0,10}(\d{1,9})\s{1,10}\d{1,5}\s{1,10}R")
_DO = re.compile(rb"/([^\s/<>\[\]()%{}]{1,127})\s{0,10}Do(?![A-Za-z])")


def _unpacked(doc, xref: int, cap: int) -> bytes | None:
    """The stream's bytes unpacked, at most cap + 1 of them, from its raw bytes with a bounded decompressor (nothing larger is ever
    made); a picture codec's raw bytes as they are; None for a packing this check cannot measure, or damaged."""
    kind, value = doc.xref_get_key(xref, "Filter")
    raw = doc.xref_stream_raw(xref)
    if kind == "null":
        return raw
    names = _FILTER_NAME.findall(value)
    if len(names) == 1 and names[0] in _PICTURE_CODECS:
        return raw
    if names not in (["FlateDecode"], ["Fl"]):
        return None
    try:
        return zlib.decompressobj().decompress(raw, cap + 1)
    except zlib.error:
        return None


def _unpacked_size(doc, xref: int, cap: int) -> int | None:
    got = _unpacked(doc, xref, cap)
    return None if got is None else len(got)


def _xobjects(doc, xref: int) -> dict[str, int]:
    """The named drawn objects (XObjects) in an object's own resources: name -> object number."""
    kind, value = doc.xref_get_key(xref, "Resources")
    for _level in range(20):  # a page without resources of its own takes those of the page tree above it
        if kind != "null" or doc.xref_get_key(xref, "Parent")[0] != "xref":
            break
        xref = int(doc.xref_get_key(xref, "Parent")[1].split()[0])
        kind, value = doc.xref_get_key(xref, "Resources")
    if kind == "xref":
        value = doc.xref_object(int(value.split()[0]), compressed=True)
    elif kind != "dict":
        return {}
    at = value.find("/XObject")
    if at < 0:
        return {}
    rest = value[at + len("/XObject"):].lstrip()
    if rest[:2] != "<<":
        ref = re.match(r"(\d{1,9})\s{1,10}\d{1,5}\s{1,10}R", rest)
        rest = doc.xref_object(int(ref.group(1)), compressed=True) if ref else ""
    end = rest.find(">>")
    return {name: int(num) for name, num in _REF.findall(rest[: end if end >= 0 else len(rest)])}


#: The same count before a page is only READ (a package of drawings is no form): draws and unpacked bytes of ONE page.
MAX_READ_DRAWS = 100_000
MAX_READ_CONTENT = 16 * 1024 * 1024


def readable(page) -> None:
    """FormError when reading this page's text could take for ever: a drawn form that draws another twice, thirty deep, is a billion
    draws, and the page's text is then never handed over (found 23 Dec 2026: a request stood still inside the PDF lock)."""
    try:
        _draw_count(page.parent, [page], MAX_READ_DRAWS, MAX_READ_CONTENT, reading=True)
    except (ValueError, RuntimeError, IndexError) as exc:  # a file cut short names objects it does not have
        raise FormError("a page of the PDF could not be measured") from exc


def _draw_count(doc, pages=None, most: int = MAX_PDF_DRAWS, largest: int = MAX_PAGE_CONTENT, *, reading: bool = False) -> int:
    """How many drawn forms the pages reach, counted through the graph with each form's own count kept (so a form drawn by many is
    worked out once); FormError past `most` draws, MAX_FORM_DEPTH levels, or a form that draws itself. `reading`: a stream packed in a
    way `_unpacked` does not measure is unpacked by the PDF reader itself (it is only read, never filled)."""
    complex_ = FormError("the PDF is too complex to fill safely")
    memo: dict[tuple[int, int], int] = {}
    on_path: set[int] = set()

    def content_of(xref: int) -> bytes:
        content = _unpacked(doc, xref, largest)
        if content is None and reading:
            content = doc.xref_stream(xref) or b""
        if content is None or len(content) > largest:
            raise complex_
        return content

    def draws_in(content: bytes, names: dict[str, int], depth: int, owner: int) -> int:
        total = 0
        for name in _DO.findall(content):
            target = names.get(name.decode("latin-1"))
            if target is None:
                continue
            total += 1 + (form(target, depth + 1, names, owner) if doc.xref_get_key(target, "Subtype")[1] == "/Form" else 0)
            if total > most:
                raise complex_
        return total

    def form(xref: int, depth: int, names: dict[str, int], owner: int) -> int:
        # a form without resources of its own takes the names of what draws it (`owner`: the page or form whose names they are)
        own = doc.xref_get_key(xref, "Resources")[0] != "null"
        owner = xref if own else owner
        key = (xref, owner)
        if key in memo:
            return memo[key]
        names = _xobjects(doc, xref) if own else names
        if depth > MAX_FORM_DEPTH or xref in on_path:
            raise complex_
        content = content_of(xref)
        on_path.add(xref)
        memo[key] = draws_in(content, names, depth, owner)
        on_path.discard(xref)
        return memo[key]

    total = 0
    for page in doc if pages is None else pages:
        names = _xobjects(doc, page.xref)
        if not names and not reading:  # `_pdf_bounded` has measured every stream; a page that is only read is measured here
            continue
        for xref in page.get_contents():
            total += draws_in(content_of(xref), names, 0, page.xref)
            if total > most:
                raise complex_
    return total


def _pdf_bounded(doc) -> None:
    """FormError when the PDF is larger or more complex than a form: too many objects, notes or fields; a stream (a page's drawing
    instructions, a drawn form, a font) that unpacks past MAX_PAGE_CONTENT, or all of them past MAX_PDF_UNPACKED; a stream packed in
    a way this check cannot measure; a picture of more than MAX_IMAGE_PIXELS. Runs before any page is read."""
    complex_ = FormError("the PDF is too complex to fill safely")
    if doc.xref_length() > MAX_PDF_OBJECTS:
        raise complex_
    annots = 0
    for page in doc:
        annots += len(page.annot_xrefs())
        if annots > MAX_PDF_ANNOTS:
            raise complex_
    total = 0
    for xref in range(1, doc.xref_length()):
        if not doc.xref_is_stream(xref):
            continue
        sizes = [doc.xref_get_key(xref, k) for k in ("Width", "Height")]
        # a declared picture size is checked; it never excuses the stream from measuring
        if any(k == "int" for k, _v in sizes) and (
                not all(k == "int" and v.isdigit() for k, v in sizes) or int(sizes[0][1]) * int(sizes[1][1]) > MAX_IMAGE_PIXELS):
            raise complex_
        size = _unpacked_size(doc, xref, MAX_PAGE_CONTENT)
        if size is None:
            raise FormError("the PDF is packed in a way the app cannot check safely")
        total += size
        if size > MAX_PAGE_CONTENT or total > MAX_PDF_UNPACKED:
            raise FormError("a page of the PDF is too complex to fill safely")
    _draw_count(doc)


def _content_rects(page) -> list[Any]:
    """Everything printed on the page: text blocks, pictures, drawings and form fields."""
    import pymupdf

    rects = [pymupdf.Rect(b[:4]) for b in page.get_text("blocks")]
    rects += [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    rects += [pymupdf.Rect(d["rect"]) for d in page.get_drawings() if d.get("rect") is not None]
    rects += [pymupdf.Rect(w.rect) for w in page.widgets() or []]
    return [r for r in rects if not r.is_empty or r.width or r.height]


def _draft_band(page) -> Any:
    """A free band at the top or the bottom of the page for the draft line, never over the contractor's own print (reviewer B of
    #2325: 8 of 9 forms print a header in the top band); None when neither band is free."""
    import pymupdf

    rects = _content_rects(page)
    top = min((r.y0 for r in rects), default=page.rect.y1)
    bottom = max((r.y1 for r in rects), default=page.rect.y0)
    if top - page.rect.y0 >= 16:
        return pymupdf.Rect(_MARGIN, page.rect.y0 + 2, page.rect.x1 - _MARGIN, min(top - 2, page.rect.y0 + 30))
    if page.rect.y1 - bottom >= 16:
        return pymupdf.Rect(_MARGIN, max(bottom + 2, page.rect.y1 - 30), page.rect.x1 - _MARGIN, page.rect.y1 - 2)
    return None


def _draft_mark(doc, first_added: int | None) -> str:
    """The red draft line in a free band of page 1 or of the next page that has one; else in the top margin of the first added page (outside its text area); else on
    a short added last page. Says where, for the screen."""
    import pymupdf

    line = f"<p style='font-family:sans-serif;font-size:8pt;font-weight:bold;color:#B91C1C'>{_xml_text(draft_top())}</p>"
    # 78 filled forms had an empty page more, for this line alone, though a later page had room for it (27 Dec 2026)
    for page in doc if first_added is None else (doc[0],):
        if page.number and (page.rotation or next(page.annots() or iter(()), None) is not None):
            continue  # a turned page counts its places otherwise, and a stamp on it is no print the band knows of
        band = _draft_band(page)
        if band is not None and page.insert_htmlbox(band, line)[0] >= 0:
            return f"page {page.number + 1}"
    if first_added is not None:
        page = doc[first_added]
        page.insert_htmlbox(pymupdf.Rect(56, 20, page.rect.width - 56, 50), line)
        return f"page {first_added + 1}"
    last = doc[-1].rect
    page = doc.new_page(width=last.width, height=last.height)
    page.insert_htmlbox(pymupdf.Rect(56, 56, last.width - 56, 120), line)
    return f"an added last page (page {doc.page_count})"


def fill_pdf(data: bytes, paras: list[Para], draft: bool) -> tuple[bytes, dict[str, Any]]:
    """The contractor's PDF with the reply written in; (new bytes, what was done). Run in the PDF worker process (`_in_worker`): a
    PDF that takes too long or too much memory is stopped there, and this process holds no PDF lock meanwhile."""
    if len(data) > MAX_PDF_BYTES:
        raise FormError("the PDF is too large to fill safely")
    job = {"op": "fill", "draft": bool(draft), "paras": [{"prefix": p.prefix, "runs": [list(r) for r in p.runs]} for p in paras]}
    reply, body = _in_worker(job, data)
    done = reply.get("done")
    if not isinstance(done, dict) or done.get("placed") not in {"in_form", "appended"} or not body.startswith(b"%PDF"):
        raise FormError(PDF_NOT_SAFE)
    return body, done


@pdf_guard.guarded
def _into_boxes(data: bytes, paras: list[Para]) -> tuple[Any, dict[str, Any] | None, str | None]:
    """The answer in the form's own ruled boxes (`tq_form_boxes`), on a copy of the form: (the filled copy, what was done, None); or
    (None, None, why not); or (None, None, None) when the form has no such box and the older look for free space goes on. The copy is
    used only when no printed word and no word of the reply is missing from it."""
    import pymupdf

    form, filled = pymupdf.open(stream=data, filetype="pdf"), pymupdf.open(stream=data, filetype="pdf")
    good = False
    try:
        labels, boxes = tq_form_boxes.pdf_boxes(filled)
        titled = labels[tq_form_boxes.EVALUATION] + labels[tq_form_boxes.RESOLUTION]
        chosen = tq_form_boxes.targets(labels, boxes)
        if not chosen:
            many = titled > 2 or (titled and labels[tq_form_boxes.REPLY])
            return None, None, _why_appended(titled + labels[tq_form_boxes.REPLY] if many else 0, 0) if titled else None
        parts = {b.kind: tq_form_boxes.paras_for(b.kind, paras) for b in chosen}
        written = [b for b in chosen if parts[b.kind]]
        if not written:
            return None, None, None
        try:
            pages = tq_form_boxes.write(filled, chosen, parts)
        except tq_form_boxes.FieldTooSmall:
            return None, None, FIELD_TOO_SMALL
        except ValueError:
            pages = None
        if pages is None or not tq_form_boxes.nothing_lost(form, filled, written, [p for b in written for p in parts[b.kind]]):
            return None, None, "the answer could not be laid out inside the form's own box without touching the contractor's print"
        good = True
        where = " and ".join(f"page {pages[b.kind]}, in the box '{_short(b.title)}'" for b in written)
        return filled, {"placed": "in_form", "where": f"the contractor's PDF, {where}", "page": pages[written[0].kind],
                        "left_empty": [_part_name(b.kind) for b in chosen if not parts[b.kind]]}, None
    finally:
        form.close()
        if not good:
            filled.close()


@pdf_guard.guarded
def _open_form(data: bytes) -> Any:
    """The PDF opened and checked before any page is read; FormError with the plain reason. The caller holds `pdf_guard` and closes it."""
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise FormError("the PDF could not be opened (it may be damaged)") from exc
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise FormError("the PDF is locked with a password")
        if doc.page_count == 0:
            raise FormError("the PDF has no pages")
        if doc.page_count > MAX_PDF_PAGES:
            raise FormError(f"the PDF has more than {MAX_PDF_PAGES} pages")
        _pdf_bounded(doc)
    except BaseException:
        doc.close()
        raise
    return doc


def _fill_pdf_here(data: bytes, paras: list[Para], draft: bool) -> tuple[bytes, dict[str, Any]]:
    """`fill_pdf`'s work, in THIS process: only the PDF worker calls it. The place and the type size are chosen from the reply alone,
    so the draft and the approved file put the answer in the same place; the draft line goes on a free band."""
    import pymupdf

    if len(data) > MAX_PDF_BYTES:
        raise FormError("the PDF is too large to fill safely")
    with pdf_guard.held():
        doc = _open_form(data)
        try:
            before = Counter() if draft else _pdf_names(doc)
            first_new = 0
            done, _fields, why = _pdf_field(doc, paras)
            if done is None and not why:
                filled, done, why = _into_boxes(data, paras)
                if filled is not None:
                    doc.close()
                    doc = filled
            if done is None and not why:
                labels = _label_lines(doc)
                if len(labels) == 1:
                    number, rect, text = labels[0]
                    page = doc[number]
                    near = _field_at_label(page, rect)
                    if len(near) == 1 and not str(near[0].field_value or "").strip():
                        size = _field_size(doc, number, near[0].xref, paras)
                        if size is None:
                            why = FIELD_TOO_SMALL
                        else:
                            _fill_widget(near[0], paras, size)
                            done = {"placed": "in_form", "where": f"the contractor's PDF, page {number + 1}, the form field under "
                                    f"'{_short(text)}'", "page": number + 1}
                    elif near:
                        why = "the answer place on the form is a form field that is already filled or not alone"
                    else:
                        area = _free_area(page, rect)
                        if area is not None and _dark_page(page, area):
                            why = "the answer space on the form is dark, so the words could not be read there"
                        elif area is not None:
                            for size in _SIZES:
                                probe = pymupdf.open()
                                trial = probe.new_page(width=page.rect.width, height=page.rect.height)
                                spare, _scale = trial.insert_htmlbox(area, _html_paras(paras, False, None, size), scale_low=1)
                                probe.close()
                                if spare >= 0:
                                    page.insert_htmlbox(area, _html_paras(paras, False, None, size), scale_low=1)
                                    done = {"placed": "in_form", "where": f"the contractor's PDF, page {number + 1}, in the empty space "
                                            f"{'under' if area.y0 > rect.y1 else 'beside'} '{_short(text)}'", "page": number + 1}
                                    break
                            if done is None:
                                why = "the answer is longer than the space on the form"
                        else:
                            why = "no empty answer space was found on the form with certainty"
                elif len(labels) > 1:
                    why = f"the form has {len(labels)} places that could hold the answer, so none was guessed"
            if done is None:
                first_new = doc.page_count + 1
                _append_pages(doc, paras)
                done = {"placed": "appended", "where": f"a new last page (page {first_new}) of the contractor's PDF", "page": first_new,
                        "why": why or "no empty answer box was found on the form with certainty, and words that stand in a box are never replaced"}
            if draft:
                done["draft_mark"] = _draft_mark(doc, first_new - 1 if done["placed"] == "appended" else None)
            done["ticks"] = any(w.field_type in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON)
                                for page in doc for w in (page.widgets() or []))
            if not draft:
                done["names"] = dict(_pdf_names(doc) - before)
            return doc.tobytes(garbage=0, deflate=True), done
        finally:
            doc.close()


@pdf_guard.guarded
def _dark_page(page, rect) -> bool:
    """The place on the page is dark: black words could not be read on it."""
    import pymupdf

    pix = page.get_pixmap(dpi=20, clip=rect, colorspace=pymupdf.csGRAY, alpha=False)
    return bool(pix.samples) and sum(pix.samples) / len(pix.samples) < 150


@pdf_guard.guarded
def _pdf_names(doc) -> Counter:
    """The names of AI programs in the PDF's words, fields and file properties, counted."""
    fields = [str(w.field_value or "") for page in doc for w in page.widgets() or []]
    return C._bare("\n".join([*(page.get_text() for page in doc), *fields, *(str(v or "") for v in (doc.metadata or {}).values())]))


@pdf_guard.guarded
def _append_pages(doc, paras: list[Para]) -> None:
    """The headed reply section on new last pages, laid out the same for the draft and the approved file (the draft line goes in
    the top margin of the first added page, outside the text area)."""
    import pymupdf

    last = doc[-1].rect
    story = pymupdf.Story(html=_html_paras(paras, False, APPENDED_HEADING, 10))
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


def _blocked(document_ids: set[str]) -> frozenset[str]:
    """The documents the owner's block list (or the register's name block) holds back; all of them when the list cannot be read."""
    from . import claude_approved

    ids = frozenset(d for d in document_ids if d)
    if not ids:
        return frozenset()
    try:
        return claude_approved._blocked_ids(claude_approved._hashes_of(ids))
    except claude_approved.BlockListUnreadable:
        return ids


def choices(query: dict[str, Any], may_read) -> list[dict[str, Any]]:
    """The query's own Word and PDF attachments the caller may open, that the static safety check passed as CLEAN (any other state:
    flagged, unreadable, not scanned, pending, is never opened here; reviewer A of #2325) and that no block list holds back; Word
    first, in the order the mail brought them."""
    from .attachment_safety import CLEAN

    found = []
    for message in query.get("messages") or []:
        for a in message.get("attachments") or []:
            kind = _kind_of(a)
            if kind is None or not a.get("document_id") or not may_read(a["document_id"]):
                continue
            if a.get("scan_status") != CLEAN:
                continue
            found.append({"attachment_id": a["id"], "document_id": a["document_id"], "filename": a.get("filename"), "kind": kind})
    held = _blocked({c["document_id"] for c in found})
    order = {"word": 0, "pdf": 1, "old_word": 2}
    return sorted((c for c in found if c["document_id"] not in held), key=lambda c: order[c["kind"]])


def _stored_bytes(document_id: str) -> bytes | None:
    from .db import connect

    with connect() as conn:
        row = conn.execute("SELECT stored_path FROM documents WHERE id = ?", (document_id,)).fetchone()
    if row is None or not row["stored_path"]:
        return None
    from . import stored_paths

    path = Path(stored_paths.local(row["stored_path"]))
    return path.read_bytes() if path.is_file() else None


def _folder() -> Path:
    from .config import settings

    folder = settings.data_dir / "query_returns"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _safe_stem(name: str) -> str:
    stem = Path(str(name or "form")).stem
    return re.sub(r"[^A-Za-z0-9._ -]{1,50}", "_", stem)[:80].strip() or "form"


#: Part of a made file's name: raised when the writing changes, so a file made by an older version is never handed out again.
_WRITER = "clean-2"

#: The decisions that settle a reply version: the latest of them says whether the latest reply is approved.
_SETTLING = {"approve", "request_changes", "reject"}


def is_approved_version(query: dict[str, Any]) -> bool:
    """THE ONE CHECK that the reply on the page is the approved one (reviewer A of #2325): the query's status is an approved one
    AND the latest settling decision is an 'approve' naming the LATEST reply version. A query closed without a decision (an answered
    mail closing it), a reply typed or written after the approval, or an approval taken back is NOT approved: its file stays a
    labelled draft and no reply email is made. The approval-modes work extends this one function (approvals per reply version)."""
    from .technical_query_docx import APPROVED_STATES

    drafts = query.get("drafts") or []
    if not drafts or query.get("status") not in APPROVED_STATES:
        return False
    settling = [d for d in query.get("decisions") or [] if d.get("decision") in _SETTLING]
    return bool(settling) and settling[-1].get("decision") == "approve" and settling[-1].get("draft_id") == drafts[-1].get("id")


def _letter(query: dict[str, Any], draft: dict[str, Any], approved: bool) -> Path:
    """The app's own reply letter, in its OWN file (never the shared response.docx path), approved only when this version is."""
    from . import technical_query_docx

    shown = dict(query)
    if not approved:
        shown["status"] = "awaiting_review"  # the letter's own draft title and marks, whatever the stored status says
    viewer = hashlib.sha256(json.dumps(query.get("off_subject_mark"), sort_keys=True, default=str).encode()).hexdigest()[:12]
    target = _folder() / f"{query['id']}-{draft['id']}-letter-{viewer}{'-approved' if approved else '-draft'}.docx"
    return technical_query_docx.render(shown, target)


def build(query: dict[str, Any], may_read, attachment_id: str | None = None) -> dict[str, Any]:
    """Make (or reuse) the returned document for the query's latest draft. The caller has already passed the query's access checks
    and may read every attachment offered (`may_read`). Returns what the screen shows, the file's path and the reply's paragraphs
    (`paras`, made once per request)."""
    draft = (query.get("drafts") or [None])[-1]
    if draft is None:
        raise ValueError("a reply is needed before the contractor's document can be made")
    from . import technical_query_files, technical_query_word_import

    approved = is_approved_version(query)
    offered = choices(query, may_read)
    picked = next((c for c in offered if c["attachment_id"] == attachment_id), None) if attachment_id else None
    if attachment_id and picked is None:
        raise LookupError("that attachment is not one of this query's forms you may open")
    others = technical_query_files.other_forms(query, offered)
    mine = [c for c in offered if c["attachment_id"] not in others]  # a reply is never written into another query's form
    mine.sort(key=lambda c: c["kind"] == "pdf" and technical_query_files.several_forms(query, c["filename"], c["document_id"]))  # its own form first
    picked = picked or next((c for c in mine if c["kind"] in {"word", "pdf"}), None) or next(iter(mine or offered), None)
    paras = reply_paragraphs(query, draft)
    ours, known = "\n".join(p.text() for p in paras), C.known_words(query)
    if approved:
        C.refuse_words(ours, known)
    base = {
        "known": known,
        "approved": approved,
        "label": None if approved else draft_label(),
        "choices": [{k: c[k] for k in ("attachment_id", "filename", "kind")} for c in offered],
        "draft_id": draft["id"],
        "paras": paras,
    }
    why = None
    # a reply corrected in Word IS its file: the very file is given back, never written into the form a second time
    word = technical_query_word_import.stored(draft)
    if word and attachment_id in (None, word["attachment_id"]):
        own = next((c for c in offered if c["attachment_id"] == word["attachment_id"]), None)
        if own is None:
            raise LookupError("the contractor's form this reply was written in is not one you may open")
        data = bytes(word["data"])
        if approved:
            data = technical_query_word_import.without_draft_line(data)
            form = _stored_bytes(own["document_id"])
            if form is None:
                raise ValueError("the contractor's form is no longer on this computer, so the approved file cannot be checked against it")
            technical_query_word_import.refuse_unfinished(data, form)
            C.refuse_docx(data, form=form, ours=ours)
        target = _folder() / f"{query['id']}-{draft['id']}-{hashlib.sha256(data).hexdigest()[:16]}.docx"
        if not target.is_file() or target.read_bytes() != data:
            target.write_bytes(data)
        return {**base, "kind": "word", "attachment_id": own["attachment_id"], "document_id": own["document_id"],
                "filename": f"{_safe_stem(own['filename'])}{'' if approved else '-DRAFT'}.docx", "path": str(target), "from_word": True,
                "where": "both COMPANY boxes of the contractor's Word form", "placed": "in_form", "page": None, "why_appended": None,
                "ticks": False, "left_empty": [], "fallback": None}
    if picked is None:
        why = "the query has no Word or PDF attachment you may open"
    elif picked["attachment_id"] in others:
        why = f"the attached form is number {others[picked['attachment_id']]}, not this query's own form"
    elif picked["kind"] == "old_word":
        why = "the form is in the older Word format (.doc); the app can write only into newer Word files (.docx) and PDFs"
    else:
        data = _stored_bytes(picked["document_id"])
        if data is None:
            why = "the form's file is no longer on this computer"
        else:
            digest = hashlib.sha256(data + json.dumps([_WRITER, *([p.prefix, p.runs] for p in paras)]).encode() + bytes([approved])).hexdigest()[:16]
            ext = "docx" if picked["kind"] == "word" else "pdf"
            target = _folder() / f"{query['id']}-{draft['id']}-{digest}.{ext}"
            meta = target.with_suffix(".json")
            try:
                if target.is_file() and meta.is_file():
                    done = json.loads(meta.read_text())
                else:
                    filled, done = (fill_word if ext == "docx" else fill_pdf)(data, paras, not approved)
                    if approved and ext == "docx":
                        C.refuse_docx(filled, form=data, ours=ours)
                    elif approved and (more := Counter(done.pop("names", {})) - C._bare(ours)):
                        C.refuse_words(next(iter(more)))
                    target.write_bytes(filled)
                    meta.write_text(json.dumps(done))
                log.info("technical query: returned document made (%s, %s)", ext, done.get("placed"))
                name = f"{_safe_stem(picked['filename'])}{'' if approved else '-DRAFT'}.{ext}"
                return {**base, "kind": picked["kind"], "attachment_id": picked["attachment_id"], "document_id": picked["document_id"], "filename": name,
                        "path": str(target), "where": done["where"], "placed": done["placed"], "page": done.get("page"), "why_appended": done.get("why"),
                        "ticks": bool(done.get("ticks")), "left_empty": done.get("left_empty") or [], "fallback": None}
            except FormError as exc:
                why = str(exc)
    path = _letter(query, draft, approved)
    log.info("technical query: returned document is the generated letter (no usable form)")
    return {**base, "kind": "letter", "attachment_id": picked["attachment_id"] if picked else None,
            "filename": f"technical-query-{query['id']}{'' if approved else '-DRAFT'}.docx", "path": str(path),
            "where": None, "placed": "letter", "page": None, "why_appended": None, "ticks": False, "fallback": why}


def sentence(result: dict[str, Any]) -> str:
    """The one plain line the screen shows about where the answer is."""
    if result["kind"] == "letter":
        return f"The contractor's form could not be used: {result['fallback']}. This is the app's own reply letter instead."
    if result["placed"] == "in_form":
        from .tq_form_overlap import CUT_OFF

        line = f"{f'{CUT_OFF} ' if result.get('path') and cut_off(result) else ''}Written into: {result['where']}."
    else:
        line = f"Added at {result['where']}: {result['why_appended']}. Nothing on the form was changed."
    if result.get("left_empty"):
        line += f" The reply has no part for the {' and '.join(result['left_empty'])} box; it was left empty."
    if result.get("ticks"):
        line += " The form has tick boxes; they were left for the engineer to mark."
    return line


# ------------------------------------------------------------------------------------------------------------------ the view

def _pdf_pages(data: bytes) -> tuple[list[str], int]:
    """Pictures of the PDF's first pages (data URLs) and its page count, drawn in the PDF worker process."""
    reply, _body = _in_worker({"op": "pages"}, data)
    pages, total = reply.get("pages"), reply.get("total")
    if not isinstance(pages, list) or not all(isinstance(x, str) and x.startswith("data:image/png;base64,") for x in pages) \
            or not isinstance(total, int):
        raise FormError(PDF_NOT_SAFE)
    return pages, total


#: The PDF worker (reviewer A of #2325, round 4: stop enumerating bombs, bound the reader): every operation that opens a contractor
#: PDF runs in a short-lived process of its own, with no settings, database or secrets. It is killed when it passes its processor
#: time (what a hostile file burns), its time on the clock (waiting for a free worker counts) or its memory: the system's own limit where it enforces one (Linux), and in every case this
#: process watching the worker's memory several times a second (macOS does not enforce a memory limit). This process holds no PDF
#: lock while it waits. Two at a time at most. The clock allows more than the processor time: on a computer busy with other work a
#: good form was refused as unsafe after 5 s of waiting, and opened at the next try. That stop now says what it is.
PDF_WORKER_SECONDS = 5.0
PDF_WORKER_WALL_SECONDS = 20.0
PDF_WORKER_MEMORY = 1024 * 1024 * 1024
PDF_NOT_SAFE = "the PDF could not be read safely"
PDF_BUSY = "this computer was too busy to open the PDF in time (open this query again in a minute)"
_WORKERS = __import__("threading").BoundedSemaphore(2)
#: The last worker's process id (tests check it is gone after a stop).
last_worker_pid: int | None = None


#: How long one look at the PDF worker waits for its answer before its memory and time are looked at.
FIRST_LOOK_SECONDS = 0.05


def _in_worker(job: dict[str, Any], data: bytes) -> tuple[dict[str, Any], bytes]:
    """Run one job in the PDF worker: (its JSON answer, its bytes). FormError with the worker's own plain reason, PDF_BUSY
    when the clock ran out first (no free worker counts), or PDF_NOT_SAFE on a stop at the processor-time or memory limit, a crash,
    or an answer that does not read."""
    import subprocess
    import sys
    import tempfile
    import time

    import psutil

    from . import (
        tq_pdf_worker,  # its own module name starts it (imports nothing of the app at the top)
    )

    global last_worker_pid
    deadline = time.monotonic() + PDF_WORKER_WALL_SECONDS
    if not _WORKERS.acquire(timeout=PDF_WORKER_WALL_SECONDS):
        raise FormError(PDF_BUSY)
    stopped = None
    try:
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TQ_PDF_WORKER_MEMORY": str(PDF_WORKER_MEMORY),
               "TQ_PDF_WORKER_SECONDS": str(int(PDF_WORKER_SECONDS) + 2)}
        # handed over in a file, not through a pipe: a worker that starts slowly had taken only a part of a large PDF at the first look, and the rest was
        # never sent (23 Dec 2026: "too busy to open the PDF", now and then)
        with tempfile.TemporaryFile() as given:
            given.write(json.dumps(job).encode() + b"\n" + data)
            given.seek(0)
            proc = subprocess.Popen([sys.executable, "-E", "-s", "-m", tq_pdf_worker.__name__], cwd=str(Path(__file__).resolve().parent.parent),
                                    stdin=given, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                                    start_new_session=True)
        last_worker_pid = proc.pid
        watched = psutil.Process(proc.pid)
        while True:
            try:
                out, _err = proc.communicate(timeout=max(0.0, min(FIRST_LOOK_SECONDS, deadline - time.monotonic())))
                break
            except subprocess.TimeoutExpired:  # still at work: its limits are looked at
                try:
                    used = watched.cpu_times()
                    over = "memory" if watched.memory_info().rss > PDF_WORKER_MEMORY else \
                        "processor time" if used.user + used.system > PDF_WORKER_SECONDS else None
                except psutil.Error:  # ended between two looks: the next call collects it
                    over = None
                if over or time.monotonic() >= deadline:
                    stopped = over or "clock"
                    proc.kill()
                    proc.communicate()
                    break
    finally:
        _WORKERS.release()
    if stopped:
        log.info("technical query: PDF worker stopped at the %s limit", stopped)
        raise FormError(PDF_BUSY if stopped == "clock" else PDF_NOT_SAFE)
    head, _sep, body = out.partition(b"\n")
    try:
        reply = json.loads(head)
    except ValueError:
        reply = None
    if proc.returncode != 0 or not isinstance(reply, dict):
        log.info("technical query: PDF worker ended without an answer (exit %s)", proc.returncode)
        raise FormError(PDF_NOT_SAFE)
    if not reply.get("ok"):
        why = reply.get("form_error")
        raise FormError(why if isinstance(why, str) and len(why) < 200 else PDF_NOT_SAFE)
    return reply, body


def _pdf_pages_here(data: bytes) -> tuple[list[str], int]:
    """`_pdf_pages`'s work, in THIS process: only the PDF worker calls it."""
    import base64

    pages: list[str] = []
    with pdf_guard.open_pdf(stream=data, filetype="pdf") as doc:
        total = doc.page_count
        for page in doc.pages(0, min(total, MAX_VIEW_PAGES)):
            side = max(page.rect.width, page.rect.height, 1)
            png = page.get_pixmap(dpi=max(10, min(110, int(MAX_PICTURE_PX * 72 / side)))).tobytes("png")
            pages.append("data:image/png;base64," + base64.b64encode(png).decode("ascii"))
    return pages, total


def _overlap(filled: bytes, own: bytes = b"", reply_words: list[str] | None = None) -> tuple[list[int], bool]:
    """(the pages on which words lie over words, whether words of the reply stand on no page) (`tq_form_overlap`), measured in the PDF worker;
    `own`: the contractor's PDF as it came."""
    reply, _body = _in_worker({"op": "overlap", "own": len(own), "reply": reply_words or []}, own + filled)
    found = reply.get("overlap")
    if not isinstance(found, list) or not all(isinstance(n, int) for n in found):
        raise FormError(PDF_NOT_SAFE)
    return found, bool(reply.get("cut"))


def _word_to_pdf(data: bytes) -> bytes | None:
    """The Word file as a PDF through LibreOffice on this computer, sandboxed and one at a time (`vector_convert`); None without it."""
    import os
    import tempfile

    from . import vector_convert, word_header_picture

    exe = vector_convert.converter_path()
    if exe is None:
        return None
    data = word_header_picture.for_converter(data)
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
    try:
        xml = open_word(data).read("word/document.xml").decode("utf-8", "replace")
    except (FormError, KeyError, zipfile.BadZipFile, OSError, RuntimeError):
        return "<p>The Word file's words cannot be shown here. Download it to read it.</p>"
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

    try:
        walk(_tree(xml))
    except FormError:
        return "<p>The Word file is too complex to show here. Download it to read it.</p>"
    return "".join(parts)


#: Counted up when the pages of the same file are drawn another way (2: the header's logo stays off the number; 4: a label
#: of the header stays off the reply; 5: words over words are named; 6: a reply cut off by the form is named).
DRAWN_AS = 6


def _view_cache(result: dict[str, Any], data: bytes) -> Path:
    path = Path(result["path"])
    stamp = hashlib.sha256(data + bytes([bool(result.get("approved")), DRAWN_AS])).hexdigest()[:16]
    return path.with_suffix(f"{path.suffix}.{stamp}.view.json")


def _kept_view(cache: Path) -> dict[str, Any] | None:
    if cache.is_file():
        try:
            return json.loads(cache.read_text())
        except ValueError:  # a damaged cache is drawn again and written over
            log.info("technical query: returned document view cache unreadable; drawn again")
    return None


def cut_off(result: dict[str, Any], *, draw: bool = False) -> bool:
    """The form's own layout hides a part of the reply, as its drawn pages showed. `draw`: draw them now when nobody looked yet (a Word form
    takes seconds); else only what is known already."""
    try:
        seen = _view(result) if draw else _kept_view(_view_cache(result, Path(result["path"]).read_bytes()))
    except Exception as exc:  # noqa: BLE001 - it only adds a sentence: the form is shown and sent for checking all the same
        log.info("technical query: whether the form hides words was not measured (%s)", type(exc).__name__)
        return False
    return bool((seen or {}).get("cut"))


def view(result: dict[str, Any]) -> dict[str, Any]:
    """The viewer's pictures (`_view`) and the page the reply was written on (stored by the code that placed it, never read back from a sentence), so the viewer opens there (None: unknown, page 1)."""
    return {**_view(result), "reply_page": result.get("page")}


def _view(result: dict[str, Any]) -> dict[str, Any]:
    """Pictures of the produced file's pages (cached beside it), or for a Word file on a computer with no converter its words."""
    from . import tq_form_overlap

    path = Path(result["path"])
    data = path.read_bytes()
    cache = _view_cache(result, data)
    if (kept := _kept_view(cache)) is not None:
        return kept
    shown: dict[str, Any] = {"pages": [], "total_pages": 0, "html": None, "note": None}
    pdf = data if path.suffix == ".pdf" else _word_to_pdf(data)
    if pdf is not None:
        try:
            try:
                shown["pages"], shown["total_pages"] = _pdf_pages(pdf)
            except FormError as exc:  # one more try, with the same limits; not after the long wait of a busy computer
                if str(exc) == PDF_BUSY:
                    raise
                shown["pages"], shown["total_pages"] = _pdf_pages(pdf)
        except FormError as exc:
            shown["note"] = f"The pages cannot be shown here: {exc}. Download the file to read it."
            return shown  # not kept: the next look tries again
        if shown["total_pages"] > len(shown["pages"]):
            shown["note"] = f"The first {len(shown['pages'])} of {shown['total_pages']} pages are shown. The download holds them all."
        try:
            own = _stored_bytes(result["document_id"]) if path.suffix == ".pdf" and result.get("document_id") else None
            # without the reply's own two headings: a form with a box for each part prints its own
            parts = tq_form_boxes.split_parts(result.get("paras") or []) if result.get("placed") == "in_form" else {}
            words = [p.text() for part in parts.values() for p in part]
            shown["overlap"], shown["cut"] = _overlap(pdf, own or b"", words)
        except Exception as exc:  # noqa: BLE001 - it only adds a sentence: the pages are shown all the same
            log.info("technical query: words over words not measured (%s)", type(exc).__name__)
            return shown  # not kept: the next look measures again
        shown["note"] = " ".join(x for x in (tq_form_overlap.CUT_OFF if shown["cut"] else None, tq_form_overlap.words(shown["overlap"]), shown["note"]) if x) or None
    else:
        shown["html"] = _word_text_html(data)
        shown["note"] = "This computer cannot draw the Word pages, so only the words are shown. Download the file to see the layout."
        return shown  # not kept: drawn at the next look, when the converter answers again
    cache.write_text(json.dumps(shown))
    return shown


# ------------------------------------------------------------------------------------------------------------------ the reply email

#: Characters never allowed in a header value (CR, LF and the other control characters): a header can never be split or added.
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029\u0085]")
_MESSAGE_ID = re.compile(r"<[^<>\s]{1,250}>")
_RE_PREFIX = re.compile(r"^(?:[ \t]{0,5}(?:re|aw|fw|fwd)[ \t]{0,3}:[ \t]{0,5}){1,10}", re.IGNORECASE)
#: How to use the reply email, in one plain line for the screen.
EMAIL_HOW = ("Open the file in your mail program (Outlook, Apple Mail or Thunderbird), and check it. "
             "Using Gmail in the browser: copy the reply text and attach the downloaded document.")
#: Where the reply email's address comes from, in the screen's words (reviewer A of #2325: say what the code does).
EMAIL_TO_FROM = "the original sender of this query"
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


def source_mail(query: dict[str, Any], attachment_id: str | None = None) -> dict[str, Any]:
    """The received e-mail a reply answers: the one that brought the form the reply is written in (a query opened from an e-mail of many
    forms can get its own form in a later one, with its own subject), else the first e-mail received."""
    inbound = [m for m in query.get("messages") or [] if m.get("is_inbound", 1)]
    brought = [m for m in inbound if attachment_id and any(a.get("id") == attachment_id for a in m.get("attachments") or [])]
    return (brought or inbound or [{}])[0]


def email_people(query: dict[str, Any], attachment_id: str | None = None) -> dict[str, Any]:
    """Who the reply email is for, from the stored received mail only: To = the ORIGINAL sender of this query (`source_mail`; the screen says so and shows the address); `cc` = the plain addresses that email was copied to, shown on screen and NEVER put on
    the reply (the engineer adds them in the mail program if needed)."""
    inbound = [m for m in query.get("messages") or [] if m.get("is_inbound", 1)]
    last = inbound[-1] if inbound else {}  # the Cc names shown are the latest email's (never put on the reply)
    raw = last.get("cc_addresses") or []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = [raw]
    cc = [a for a in (_address(x) for x in list(raw)[:20]) if a]
    return {"to": _address(source_mail(query, attachment_id).get("from_address")), "cc": cc}


def reply_text(paras: list[Para], attached: str) -> str:
    """The plain body: a greeting, the approved answer's paragraphs, and a line about the attachment."""
    body = "\n\n".join(p.text().strip() for p in paras if p.text().strip())
    return f"Dear Sir or Madam,\n\n{body}\n\nPlease see the attached {attached}.\n"


def reply_email(query: dict[str, Any], result: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
    """A ready reply email (.eml) for THIS query, made by `technical_query_eml.build` (the one home): To = the ORIGINAL sender only, no
    Cc or Bcc, 'Re:' the original subject, the clean letter as the body and the returned document attached. NOTHING IS SENT."""
    from . import technical_query_eml

    raw, info = technical_query_eml.build(query, result)
    return raw, {"to": info["to"], "had_cc": bool(email_people(query)["cc"])}
