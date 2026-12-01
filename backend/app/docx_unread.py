"""What a Word file holds that the document reader does NOT read, from the file alone.

The reader (`docx_reader`) gives the body's paragraphs and tables. It does not give: a picture (an image stored in the file, an
image linked from outside it, a drawn shape, chart or embedded object), the words inside a text box, an equation, or the body of
a footnote or endnote. A review must name each of these as not read (owner rule: a part not read is never treated as the
author's omission), so this list does not depend on any switch: it is counted from `word/document.xml` every time.

Pictures are numbered as `docx_pages.PageWalk` numbers them (every drawing, picture or object outside a text box, in document
order; a thing the file stores twice counts once), so a stored picture reading is matched by the same number.

Standard library only. No model, no network. `Part.before` holds a few words of the paper (to find the part's page): it stays in
memory and is never logged or stored.
"""

from __future__ import annotations

import os
import zipfile
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from .datasheet_inputs import _parse_bounded, check_zip_bounds, refuse_doctype
from .docx_pages import (
    _MC,
    _W,
    PICTURE_IMAGE,
    PICTURE_LINKED,
    _first_choice,
    _picture,
    _rels,
)

_M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
_FIGURES = (_W + "drawing", _W + "pict", _W + "object")
PICTURE, EQUATION, FOOTNOTE, ENDNOTE = "picture", "equation", "footnote", "endnote"
#: Why a part is not read (codes; their plain words: `aim_review.unread.WHY_WORDS`).
WHY_IMAGE, WHY_LINKED, WHY_NO_IMAGE = (
    "picture_not_read",
    "picture_linked",
    "picture_no_image",
)
WHY_TEXT_BOX, WHY_EQUATION, WHY_NOTE = (
    "text_box_not_read",
    "equation_not_read",
    "note_not_read",
)
#: The separators Word keeps in a notes part: not notes.
_NOT_A_NOTE = ("separator", "continuationSeparator", "continuationNotice")


@dataclass
class Part:
    kind: str  # PICTURE, EQUATION, FOOTNOTE or ENDNOTE
    no: int  # its number among its kind, in document order
    why: str
    before: str = ""  # the words of the paper just before it ("" for a note)


def parts(path: str | os.PathLike) -> list[Part]:
    """Every part of the file the reader does not read, in document order (the notes last). Raises what the reader raises for a
    file it refuses."""
    check_zip_bounds(path)
    with zipfile.ZipFile(path) as zf:
        refuse_doctype(zf)
        root = _parse_bounded(zf, "word/document.xml")
        rels = _rels(zf)
        notes = _notes(zf, "word/footnotes.xml", FOOTNOTE) + _notes(
            zf, "word/endnotes.xml", ENDNOTE
        )
    out: list[Part] = []
    count: dict[str, int] = {}
    last = [""]  # the last paragraph that had words
    here: list[str] = []  # the words of the paragraph being walked

    def add(kind: str, why: str) -> None:
        count[kind] = count.get(kind, 0) + 1
        before = " ".join("".join(here).split()) or last[0]
        out.append(Part(kind, count[kind], why, before))

    def walk(el: ET.Element) -> None:
        for child in el:
            tag = child.tag
            if tag in _FIGURES:
                add(
                    PICTURE, _why_picture(child, rels)
                )  # never entered: a text box's content is its own
            elif tag == _M + "oMath":
                add(EQUATION, WHY_EQUATION)
            elif tag == _MC + "AlternateContent":
                first = _first_choice(child)
                if first is not None:
                    walk(first)
            elif tag == _W + "p":
                here.clear()
                walk(child)
                said = " ".join("".join(here).split())
                last[0] = said or last[0]
                here.clear()
            else:
                if tag == _W + "t":
                    here.append(child.text or "")
                walk(child)

    walk(root)
    return out + notes


def _why_picture(el: ET.Element, rels: dict) -> str:
    if next(el.iter(_W + "txbxContent"), None) is not None:
        return WHY_TEXT_BOX
    kind = _picture(el, 0, 0, "", rels).kind
    return (
        WHY_IMAGE
        if kind == PICTURE_IMAGE
        else WHY_LINKED
        if kind == PICTURE_LINKED
        else WHY_NO_IMAGE
    )


def _notes(zf: zipfile.ZipFile, name: str, kind: str) -> list[Part]:
    """The real notes of a notes part (one with words, not a separator)."""
    try:
        root = _parse_bounded(zf, name)
    except KeyError:
        return []
    except ET.ParseError:  # a notes part that cannot be read is a note not read, and the pictures are still listed
        return [Part(kind, 1, WHY_NOTE)]
    out: list[Part] = []
    for note in root:
        if note.get(_W + "type") in _NOT_A_NOTE:
            continue
        if any((t.text or "").strip() for t in note.iter(_W + "t")):
            out.append(Part(kind, len(out) + 1, WHY_NOTE))
    return out
