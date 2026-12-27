"""What a Word file holds that the document reader does NOT read, from the file alone.

The reader (`docx_reader`) gives the body's paragraphs and tables. It does not give: a picture (an image stored in the file, an
image linked from outside it, a drawn shape, chart or embedded object), the words inside a text box, an equation, or the body of
a footnote or endnote. A review must name each of these as not read (owner rule: a part not read is never treated as the
author's omission), so this list does not depend on any switch: it is counted from `word/document.xml` every time.

Pictures are numbered as `docx_pages.PageWalk` numbers them (every drawing, picture or object outside a text box, in document
order; a thing the file stores twice counts once), so a stored picture reading is matched by the same number.

WHAT CODE CAN READ BY ITSELF IS READ HERE (`Part.text`): an equation as one line (`omml_text`), the words of a text box, the
body of a note. A picture holds no words for code: `Part.target` names its image inside the file, for a picture reading
(`part_reading`). The review's not-read list keeps only the parts that are still without a reading.

Standard library only. No model, no network. `Part.before` holds a few words of the paper (to find the part's page): it stays in
memory and is never logged or stored.
"""

from __future__ import annotations

import os
import zipfile
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from . import docx_signs, omml_text
from .datasheet_inputs import (
    _parse_bounded,
    _run_text,
    check_zip_bounds,
    refuse_doctype,
)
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
_DELETED = (_W + "del", _W + "moveFrom")
_NOTE_MARKS = {_W + "footnoteReference": FOOTNOTE, _W + "endnoteReference": ENDNOTE}


@dataclass
class Part:
    kind: str  # PICTURE, EQUATION, FOOTNOTE or ENDNOTE
    no: int  # its number among its kind, in document order
    why: str
    before: str = ""  # the words of the paper just before it (for a note: before its reference mark)
    text: str = ""  # what code read from the file itself: an equation's line, a text box's words, a note's body
    target: str = (
        ""  # a picture's image inside the file (a zip entry), "" when it holds none
    )


def parts(path: str | os.PathLike) -> list[Part]:
    """Every part of the file the reader does not read, in document order (the notes last). Raises what the reader raises for a
    file it refuses."""
    check_zip_bounds(path)
    with zipfile.ZipFile(path) as zf:
        refuse_doctype(zf)
        root = _parse_bounded(zf, "word/document.xml")
        rels = _rels(zf)
        notes = _notes(zf, "word/footnotes.xml", FOOTNOTE) + _notes(zf, "word/endnotes.xml", ENDNOTE)  # fmt: skip
    out: list[Part] = []
    count: dict[str, int] = {}
    last = [""]  # the last paragraph that had words
    here: list[str] = []  # the words of the paragraph being walked
    marks: dict[
        tuple[str, str], str
    ] = {}  # (note kind, its id) -> the words before its reference mark

    def before() -> str:
        said = " ".join("".join(here).split())
        return said if docx_signs.squash(said) else last[0]  # a paragraph of signs alone tells no place

    def add(kind: str, why: str, text: str = "", target: str = "") -> None:
        count[kind] = count.get(kind, 0) + 1
        out.append(Part(kind, count[kind], why, before(), text, target))

    def walk(el: ET.Element, run: ET.Element) -> None:
        for child in el:
            tag = child.tag
            if tag in _DELETED:
                continue  # tracked as deleted: not part of the paper as it stands
            if tag in _FIGURES:  # never entered: a text box's content is its own
                add(PICTURE, *_figure(child, rels))
            elif tag == _M + "oMath":
                add(EQUATION, WHY_EQUATION, omml_text.line(child))
            elif tag == _MC + "AlternateContent":
                first = _first_choice(child)
                if first is not None:
                    walk(first, run)
            elif tag == _W + "p":
                here.clear()
                walk(child, child)
                last[0] = before()
                here.clear()
            else:
                if tag in _NOTE_MARKS:
                    marks[(_NOTE_MARKS[tag], child.get(_W + "id", ""))] = before()
                elif said := docx_signs.piece(run, child, "".join(here[-3:])):
                    here.append(said)
                walk(child, child if tag == _W + "r" else run)

    walk(root, root)
    for note_id, note in notes:
        note.before = marks.get((note.kind, note_id), "")
    return out + [note for _id, note in notes]


def _figure(el: ET.Element, rels: dict) -> tuple[str, str, str]:
    """(why, the words code read, the image's zip entry) of one drawing, picture or object."""
    boxes = list(el.iter(_W + "txbxContent"))
    if boxes:  # a drawing may hold several boxes (a flow chart): every one is read; a box the file stores twice counts once
        said = list(dict.fromkeys(w for w in (_words(b) for b in boxes) if w))
        return WHY_TEXT_BOX, "\n".join(said), ""
    picture = _picture(el, 0, 0, "", rels)
    if picture.kind == PICTURE_IMAGE:
        return WHY_IMAGE, "", picture.targets[0]
    return (WHY_LINKED if picture.kind == PICTURE_LINKED else WHY_NO_IMAGE), "", ""


def _words(el: ET.Element) -> str:
    """The words under an element, a paragraph a line."""
    lines = (" ".join(_run_text(p).split()) for p in el.iter(_W + "p"))
    return "\n".join(x for x in lines if x)


def _notes(zf: zipfile.ZipFile, name: str, kind: str) -> list[tuple[str, Part]]:
    """(its id, the note) for the real notes of a notes part (one with words, not a separator)."""
    try:
        root = _parse_bounded(zf, name)
    except KeyError:
        return []
    except ET.ParseError:  # a notes part that cannot be read is a note not read, and the pictures are still listed
        return [("", Part(kind, 1, WHY_NOTE))]
    out: list[tuple[str, Part]] = []
    for note in root:
        if note.get(_W + "type") in _NOT_A_NOTE:
            continue
        said = _words(note)
        if said:
            out.append(
                (note.get(_W + "id", ""), Part(kind, len(out) + 1, WHY_NOTE, text=said))
            )
    return out
