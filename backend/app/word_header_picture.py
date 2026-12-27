"""A form's logo stays off the number beside it when LibreOffice draws the Word file (25 Dec 2026).

A floating picture in an otherwise empty, middle-aligned cell of a Word header, taller than half its row: Word keeps it inside the cell, LibreOffice counts
its place from the middle of the cell and draws it over the row below (the contractor's own forms: the logo over the query's number). For the
converter's copy ONLY, such a cell is aligned to its top and a picture taller than the row is made to fit it.

A floating label (a sensitivity mark) that is placed on the PAGE but hangs in a cell of the header's table: LibreOffice draws it below that table, over
whatever stands there, on 20 of the contractor's forms over the reply (27 Dec 2026). In the converter's copy it hangs in the header's own paragraph, so
it stands at the place on the page it names. The file a person downloads, mails or
sends is never touched; a header this cannot read is drawn as it is."""

from __future__ import annotations

import io
import logging
import re
import zipfile

log = logging.getLogger(__name__)

_HEADER = re.compile(r"word/header\d{0,3}\.xml")
_MAX_HEADER = 200_000
#: Tables inside tables deeper than this are no form's header.
_DEEPEST = 6
_EMU_PER_TWIP = 635
#: A picture that would have to become smaller than this part of itself stands in a cell that is higher than its row says: left as it is.
_LEAST = 0.7
#: A picture that ends this little below the middle of its row is not drawn over the next one (EMU: 6 points).
_SLACK = 76_200


def for_converter(data: bytes) -> bytes:
    """The Word file with the pictures of its headers where Word shows them; the same bytes when there is nothing to put right."""
    from .technical_query_return import open_word

    try:
        with open_word(data) as src:
            changed = {i.filename: new for i in src.infolist() if _HEADER.fullmatch(i.filename) and i.file_size <= _MAX_HEADER and (new := _header(src.read(i))) is not None}
            if not changed:
                return data
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as made:
                for info in src.infolist():
                    made.writestr(info.filename, changed.get(info.filename) or src.read(info))
            return out.getvalue()
    except Exception as exc:  # noqa: BLE001 - only the picture of the page is at stake: drawn as the file is
        log.info("word header picture: the header was left as it is (%s)", type(exc).__name__)
        return data


def _kids(node, name: str) -> list:
    return [k for k in node.childNodes if getattr(k, "localName", None) == name]


def _first(node, name: str):
    return next(iter(node.getElementsByTagNameNS("*", name)), None)


def _number(text: str | None) -> int | None:
    return int(text) if text and re.fullmatch(r"-?\d{1,10}", text.strip()) else None


def _own_text(node) -> str:
    """The cell's own words; those of a text box or a picture in it do not count."""
    out, todo = [], [node]
    while todo:
        here = todo.pop()
        if getattr(here, "localName", None) in ("drawing", "pict", "AlternateContent"):
            continue
        if getattr(here, "localName", None) == "t":
            out += [k.data for k in here.childNodes if k.nodeType == k.TEXT_NODE]
        todo += here.childNodes
    return "".join(out).strip()


def _deep(page) -> bool:
    todo = [(page, 0)]
    while todo:
        node, tables = todo.pop()
        tables += getattr(node, "localName", None) == "tbl"
        if tables > _DEEPEST:
            return True
        todo += [(k, tables) for k in node.childNodes]
    return False


def _header(xml: bytes) -> bytes | None:
    """The header part put right, or None when nothing in it needs it."""
    from defusedxml.minidom import parseString

    if b"anchor" not in xml:
        return None
    page = parseString(xml, forbid_dtd=True)
    if _deep(page):
        return None
    hit = _labels_out(page)
    for row in page.getElementsByTagNameNS("*", "tr"):
        height = next((_number(h.getAttribute("w:val")) for p in _kids(row, "trPr") for h in _kids(p, "trHeight")), None)
        for cell in _kids(row, "tc") if height and height > 0 else ():
            aligned = [(p, v) for p in _kids(cell, "tcPr") for v in _kids(p, "vAlign") if v.getAttribute("w:val") in ("center", "bottom")]
            merged = any(_kids(p, "vMerge") for p in _kids(cell, "tcPr"))  # such a cell is as high as all its rows
            if aligned and not merged and not _own_text(cell) and _fit(cell, height * _EMU_PER_TWIP):
                hit = True
                for parent, align in aligned:
                    parent.removeChild(align)
    return page.toxml("utf-8") if hit else None


def _labels_out(page) -> bool:
    """Whether a floating box placed on the page was taken out of a table of this header, into the header's own last paragraph."""
    own = [p for p in _kids(page.documentElement, "p") if not p.getElementsByTagNameNS("*", "vanish")]  # in a hidden one the label would be gone
    if not own:
        return False
    hit = False
    for run in [r for t in _kids(page.documentElement, "tbl") for r in t.getElementsByTagNameNS("*", "r")]:
        if getattr(run.parentNode, "localName", None) != "p" or _own_text(run):
            continue
        anchors = list(run.getElementsByTagNameNS("*", "anchor"))
        inside = any(getattr(a, "localName", None) in ("txbxContent", "drawing", "pict") for a in _above(run))
        on_page = all((v := _first(a, way)) is not None and v.getAttribute("relativeFrom") == "page" for a in anchors for way in ("positionH", "positionV"))
        if inside or not anchors or _first(run, "txbxContent") is None or not on_page:
            continue
        own[-1].appendChild(run)  # taken out of its cell by this; the last one, so that nothing of the header moves down
        hit = True
    return hit


def _above(node) -> list:
    out = []
    while (node := node.parentNode) is not None:
        out.append(node)
    return out


def _fit(cell, row: int) -> bool:
    """Whether a picture of this cell would be drawn over the next row; one taller than the row is made to fit."""
    found = False
    for anchor in cell.getElementsByTagNameNS("*", "anchor"):
        place, size = _first(anchor, "positionV"), _first(anchor, "extent")
        shift = _first(place, "posOffset") if place is not None and place.getAttribute("relativeFrom") == "paragraph" else None
        top = _number(shift.firstChild.data) if shift is not None and shift.firstChild is not None else None
        tall = _number(size.getAttribute("cy")) if size is not None else None
        if top is None or not tall or tall < 0 or anchor.getAttribute("layoutInCell") not in ("1", "true") or top + tall <= row // 2 + _SLACK:
            continue
        if max(top, 0) + tall * _LEAST > row:
            continue
        found = True
        if top < row < top + tall:  # also one that begins a little above its cell
            for box in [size, *(e for e in anchor.getElementsByTagNameNS("*", "ext") if e.hasAttribute("cx"))]:
                for side in ("cx", "cy"):
                    if (length := _number(box.getAttribute(side))) is not None:
                        box.setAttribute(side, str(length * (row - top) // tall))
    return found
