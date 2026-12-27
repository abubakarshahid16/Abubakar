"""What a run of a Word file says beside its plain letters: a sign from a symbol font, an old tick box, words crossed out, a raised number.

The readers took only `w:t`. A greater-or-equal sign vanished ("lid  50 mm"), "10 to the 6th" became "106", crossed-out words stood as if
they counted ("50 40 mm"), and nobody saw which boxes of a form are ticked (28 Dec 2026: 63 of 63 query forms in Word hold 35 to 44 of them).
One home for all readers of a Word file; standard library only, nothing here knows a document.
"""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_OFF = ("0", "false", "off", "none")
TICKED, NOT_TICKED = "\u2612", "\u2610"
#: A sign of a font whose table is not held here: said, never dropped.
UNKNOWN = "[a sign the app cannot read]"
STRUCK = "[crossed out: "
#: The Symbol font by its own codes (0x20 to 0xFE), as far as an engineering paper uses them.
_SYMBOL = {
    0x20: " ", 0x22: "\u2200", 0x24: "\u2203", 0x27: "\u220b", 0x2D: "-", 0x40: "\u2245", 0x5C: "\u2234", 0x5E: "\u22a5", 0x7E: "~",
    0xA0: "\u20ac", 0xA2: "\u2032", 0xA3: "\u2264", 0xA4: "/", 0xA5: "\u221e", 0xAB: "\u2194", 0xAC: "\u2190", 0xAD: "\u2191",
    0xAE: "\u2192", 0xAF: "\u2193", 0xB0: "\u00b0", 0xB1: "\u00b1", 0xB2: "\u2033", 0xB3: "\u2265", 0xB4: "\u00d7", 0xB5: "\u221d",
    0xB6: "\u2202", 0xB7: "\u2022", 0xB8: "\u00f7", 0xB9: "\u2260", 0xBA: "\u2261", 0xBB: "\u2248", 0xBC: "\u2026", 0xC4: "\u2297",
    0xC5: "\u2295", 0xC6: "\u2205", 0xC7: "\u2229", 0xC8: "\u222a", 0xCE: "\u2208", 0xCF: "\u2209", 0xD0: "\u2220", 0xD1: "\u2207",
    0xD2: "\u00ae", 0xD3: "\u00a9", 0xD4: "\u2122", 0xD5: "\u220f", 0xD6: "\u221a", 0xD7: "\u22c5", 0xD8: "\u00ac", 0xD9: "\u2227",
    0xDA: "\u2228", 0xDB: "\u21d4", 0xDC: "\u21d0", 0xDE: "\u21d2", 0xE2: "\u00ae", 0xE3: "\u00a9", 0xE4: "\u2122", 0xE5: "\u2211",
    0xF2: "\u222b",
    **{0x41 + i: s for i, s in enumerate("\u0391\u0392\u03a7\u0394\u0395\u03a6\u0393\u0397\u0399\u03d1\u039a\u039b\u039c\u039d\u039f\u03a0\u0398\u03a1\u03a3\u03a4\u03a5\u03c2\u03a9\u039e\u03a8\u0396")},
    **{0x61 + i: s for i, s in enumerate("\u03b1\u03b2\u03c7\u03b4\u03b5\u03c6\u03b3\u03b7\u03b9\u03d5\u03ba\u03bb\u03bc\u03bd\u03bf\u03c0\u03b8\u03c1\u03c3\u03c4\u03c5\u03d6\u03c9\u03be\u03c8\u03b6")},
    **{c: chr(c) for c in [*range(0x30, 0x40), 0x21, 0x23, 0x25, 0x26, 0x28, 0x29, 0x2A, 0x2B, 0x2C, 0x2E, 0x2F, 0x5B, 0x5D, 0x5F, 0x7B, 0x7C, 0x7D]},
}  # fmt: skip
_WINGDINGS = {
    0x20: " ", 0x6C: "\u25cf", 0x6E: "\u25a0", 0x6F: NOT_TICKED, 0x71: NOT_TICKED, 0x72: NOT_TICKED, 0x75: "\u25c6", 0x76: "\u2756",
    0x78: TICKED, 0x9F: "\u2022", 0xA7: "\u25aa", 0xA8: NOT_TICKED, 0xD8: "\u27a2", 0xDF: "\u2190", 0xE0: "\u2192", 0xE1: "\u2191",
    0xE2: "\u2193", 0xE8: "\u2794", 0xF0: "\u21e8", 0xFB: "\u2717", 0xFC: "\u2713", 0xFD: TICKED, 0xFE: "\u2611",
}  # fmt: skip
_TABLES = {"symbol": _SYMBOL, "wingdings": _WINGDINGS}
_POWER = re.compile(r"[-+\u2212\u2013]?\d*(?:[.,]\d+)?")
#: A power Word keeps in several runs goes on.
_IN_POWER = re.compile(r"\^[-+\u2212\u2013]?[\d.,]*$")


def _on(props: ET.Element | None, name: str) -> bool:
    el = props.find(_W + name) if props is not None else None
    return el is not None and (el.get(_W + "val") or "true").lower() not in _OFF


def _of_font(code: int, font: str) -> str:
    table = _TABLES.get(font.strip().lower())
    low = code - 0xF000 if 0xF000 <= code <= 0xF0FF else code
    if table is not None:
        return table.get(low, UNKNOWN)
    return UNKNOWN if 0xE000 <= code <= 0xF8FF else chr(code)  # any other font: the code is the letter itself, unless it is a private one


def sign(node: ET.Element) -> str:
    """The sign of a `w:sym`."""
    try:
        return _of_font(int(node.get(_W + "char") or "", 16), node.get(_W + "font") or "")
    except ValueError:
        return UNKNOWN


def letters(run: ET.Element, text: str) -> str:
    """A run's typed letters; one from the private range is a sign of the run's symbol font."""
    if not any("\uf020" <= c <= "\uf0ff" for c in text):
        return text
    fonts = run.find(f"{_W}rPr/{_W}rFonts")
    font = next((f for k in ("ascii", "hAnsi", "cs") if (f := (fonts.get(_W + k) if fonts is not None else None))), "Symbol")
    return "".join(_of_font(ord(c), font) if "\uf020" <= c <= "\uf0ff" else c for c in text)


def tick_box(node: ET.Element) -> str:
    """The old tick box a `w:fldChar` begins, ticked or not, with a space after it; "" when it begins something else."""
    box = node.find(f"{_W}ffData/{_W}checkBox")
    if box is None:
        return ""
    state = box.find(_W + "checked")
    state = state if state is not None else box.find(_W + "default")
    ticked = state is not None and (state.get(_W + "val") or "true").lower() not in _OFF
    return f" {TICKED if ticked else NOT_TICKED} "


def struck(run: ET.Element) -> bool:
    props = run.find(_W + "rPr")
    return _on(props, "strike") or _on(props, "dstrike")


def raised(run: ET.Element, text: str, before: str) -> str:
    """A raised number right after a digit or a bracket is a power (or a note's mark), never one more digit: "10^6", not "106". After a
    letter it stays as it always was ("m2")."""
    props = run.find(_W + "rPr")
    up = props.find(_W + "vertAlign") if props is not None else None
    return power(text, before) if up is not None and up.get(_W + "val") == "superscript" else text


def power(text: str, before: str) -> str:
    """The raised `text` as it stands after `before`."""
    said = text.strip()
    if not said or not _POWER.fullmatch(said) or _IN_POWER.search(before[-12:]) or not (before[-1:].isdigit() or before[-1:] in (")", "]")):
        return text
    return "^" + text.strip() + (" " if text[-1:].isspace() else "")


def crossed_out(text: str) -> str:
    """Crossed-out words, said to be so: they no longer count, and an engineer may still want to know them."""
    inner = " ".join(text.split())
    return f" {STRUCK}{inner}] " if inner else text


def piece(run: ET.Element, node: ET.Element, before: str) -> str:
    """What one node of a run says, as it stands after `before`; "" for a node that holds no letters or signs."""
    if node.tag == _W + "t":
        said = letters(run, node.text or "")
        return crossed_out(said) if said and struck(run) else raised(run, said, before)
    if node.tag == _W + "sym":
        return sign(node)
    return tick_box(node) if node.tag == _W + "fldChar" else ""


#: What can mark a choice: a ticked or filled box, a sign nobody knows, words crossed out.
MARK = re.compile(r"[\u2611-\u2613\u2713-\u2718\u25a0\u25aa\u25c6\u25cf\u221a\u2756]|[\u00d7\u2022\u2190-\u2194\u2794\u27a2\u21e8](?=\s*[^\W\d_]{3})|" + re.escape(UNKNOWN) + "|" + re.escape(STRUCK))


def unmarked(text: str) -> str:
    """The words alone, no choice marked: as the readers gave them before 28 Dec 2026."""
    text = re.sub(re.escape(STRUCK) + r"([^\]]*)\]", r"\1", text)
    return " ".join(MARK.sub(" ", text).replace(NOT_TICKED, " ").split())


def squash(text: str) -> str:
    """The letters and numbers alone, without the notes above: the same place of a file, whichever reader read it. Greek letters are left out
    too: a page stored before 28 Dec 2026 lacks those of the Symbol font."""
    return "".join(c for c in text.replace(STRUCK, "").replace(UNKNOWN, "").casefold() if c.isalnum() and not "\u0370" <= c <= "\u03ff")


def page_of(before: str, pages: dict[int, str], start: int = 1) -> int | None:
    """The first page, from `start` on, that holds these words of the file (the words before a part): as they stand, else by their letters and
    numbers alone, for a page read by another reader. A few letters prove nothing."""
    key, short = " ".join(str(before or "").split())[:80], squash(str(before or ""))[:80]
    if len(key) < 12:
        return None
    after = [n for n in sorted(pages or {}) if n >= start]
    exact = (n for n in after if key in " ".join(str(pages[n] or "").split()))
    alike = (n for n in after if len(short) >= 12 and short in squash(str(pages[n] or "")))
    return next(exact, None) or next(alike, None)


def in_wrappers(parent: ET.Element, tag: str):
    """The children of this tag, also those inside a content control or a custom tag around them (a form's fill-in rows and cells)."""
    for child in parent:
        if child.tag == tag:
            yield child
        elif child.tag in (_W + "sdt", _W + "sdtContent", _W + "customXml"):
            yield from in_wrappers(child, tag)


def rows(table: ET.Element) -> list[ET.Element]:
    return list(in_wrappers(table, _W + "tr"))


def cells(row: ET.Element) -> list[ET.Element]:
    return list(in_wrappers(row, _W + "tc"))
