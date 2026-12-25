"""WHAT THE PUBLISHER'S OWN LIST SAYS OF A STANDARD (owner, 25 Dec 2026: titles, not bare file names).

A set of standards comes with its publisher's list: number, title, type, committee and issue date of each paper. Most of its drawings and
forms print none of that where code can read it surely, so the register shows what the list says, and says that the list says it. Shown
only, like all of `document_register_shown`: no column is written, no review reads it, nothing is guessed. A paper is matched by the number
its file name carries, letters and digits only; a paper the list does not have stays as it was.

The list is client material: `scripts/issuer_list.py` writes it into the data folder (`FILE`), never into the repository. No file: nothing
is added.
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

log = logging.getLogger(__name__)

FILE = "issuer_list.local.json"
#: How the register names this source; the list's own name follows. `from_list` goes by it.
SOURCE = "publisher's list"
#: The columns of the publisher's sheet, and the name each has here.
COLUMNS = {
    "Document No": "number",
    "Document Name": "title",
    "Document Type": "type",
    "Committee Name": "committee",
    "Issue Date": "date",
}
#: The publisher's word for a type -> ours. Any other type is not shown: the register's own word stays.
TYPES = {
    "standard drawings": "Standard drawing",
    "library drawings": "Library drawing",
    "industry practices": "Industry practice",
    "inspection requirements": "Inspection requirement form",
    "nonmaterial requirements": "Documents-to-submit form",
    "data sheets": "Data sheet form",
    "precommissioning": "Pre-commissioning form",
    "life cycle cost": "Life cycle cost form",
    "material specifications": "Material specification",
    "best practices": "Best practice (guidance)",
}
#: "_1_", "(2)" at the end of a file name: a downloaded copy.
_COPY_MARK = re.compile(r"[ _]*[_(]\d{1,2}[_)]$")
#: A drawing number written without its dashes and with one letter less, then a letter and digits of its own: "A999999001X00".
_SHORT = re.compile(r"^([A-Z])(\d{9})(?:[A-Z]\d{2})?$")
#: The form number of an inspection requirement: "175-999999", "999999-0516 review", "IR999999 updated".
_FORM = re.compile(r"^(?:175-(?:Form _175-)?|IR)?(\d{6})(?!\d)", re.I)
#: A drawing number with its sheet.
_DRAWING = re.compile(r"^[A-Z]{2}-\d{6}-\d{3}(?!\d)", re.I)


class Entry(NamedTuple):
    number: str
    title: str
    type: str
    committee: str
    date: str


def key(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def _short(filename: str) -> re.Match | None:
    return _SHORT.match(key(re.sub(r"\.\w{1,5}$", "", filename)))


def _names(filename: str) -> list[str]:
    """The keys this file name may stand under, the surest first."""
    stem = re.sub(r"\.\w{1,5}$", "", filename).strip()
    plain = _COPY_MARK.sub("", stem)
    keys = [key(stem), key(plain), key("PIP" + plain)]
    if m := _FORM.match(plain):
        keys.append(f"IR{m[1]}")
    if m := _DRAWING.match(plain):
        keys.append(key(m[0]))
    return list(dict.fromkeys(keys))


@lru_cache(maxsize=2)
def _read(path: str, _stamp: int) -> tuple[str, dict[str, Entry]]:
    try:
        got = json.loads(Path(path).read_text(encoding="utf-8"))
        return str(got["name"]), {
            key(p[0]): Entry(*(str(v or "") for v in p)) for p in got["papers"]
        }
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        log.warning(
            "register: the publisher's list cannot be read (%s)", type(exc).__name__
        )
        return "", {}


def held() -> tuple[str, dict[str, Entry]]:
    """(the list's name, {key: entry}); empty without the file."""
    from .config import settings

    path = Path(settings.data_dir) / FILE
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return "", {}
    return _read(str(path), stamp)


def of(
    filename: str, papers: dict[str, Entry], printed: str | None = None
) -> Entry | None:
    """The list's entry of a paper: by the number it prints, then by its file name. A short drawing name lacks one letter: the entry is
    taken when only one has all the rest."""
    for k in ([key(printed)] if printed else []) + _names(filename):
        if k in papers:
            return papers[k]
    m = _short(filename)
    if not m:
        return None
    fits = [
        e
        for k, e in papers.items()
        if k[:1] == m[1] and k[1:2].isalpha() and k[2:] == m[2]
    ]
    return fits[0] if len(fits) == 1 else None


def from_list(where: str | None) -> bool:
    """Was this value taken from the list, and not from the paper?"""
    return bool(where and where.startswith(SOURCE))


def kind_of(filename: str) -> str | None:
    """What a paper of a set is, in our words, when it is no standard to read from start to end: a drawing, or a form for one kind of
    equipment. The publisher's list first, then the number in the file name; None for every other paper."""
    entry = of(filename, held()[1]) if held()[1] else None
    words = entry and next((ours for theirs, ours in TYPES.items() if theirs in entry.type.lower()), None)
    if words:
        return words if words.endswith(("drawing", "form")) else None
    return "Standard drawing" if is_drawing(filename) else "Inspection requirement form" if _FORM.match(filename.strip()) else None


def is_drawing(filename: str) -> bool:
    return bool(_DRAWING.match(filename) or _short(filename))


def _says_more(listed: str, title: str, where: str, same_edition: bool) -> bool:
    """The list's title goes before one made of the file name's words or of a form's scope, and before a printed one that it repeats and
    goes on from ("FOOTING DETAILS", "Footing Details - Perimeter Fencing"), in the same edition only."""
    from .document_register_shown import WHERE_FORM, WHERE_NAME

    if where == WHERE_NAME:
        return True
    longer = key(title) in key(listed) and len(key(listed)) > len(key(title))
    return same_edition and (where == WHERE_FORM.format(n=1) or longer)


def add(shown: dict[str, tuple[str, str]], filename: str) -> dict[str, tuple[str, str]]:
    """`shown` (`document_register_shown.read`: {field: (value, where)}) with what the list adds. What the paper itself prints stays; the
    list comes before a title made of the file name's words."""
    from .document_register_shown import WHERE_NAME

    name, papers = held()
    entry = of(filename, papers, shown.get("number", (None,))[0]) if papers else None
    if entry is None:
        drawing = _DRAWING.match(filename)
        if not papers or not drawing or "number" in shown:
            return shown
        return shown | {
            "number": (drawing[0].upper(), WHERE_NAME)
        }  # not in the list: its file name still carries its number
    where, out = f"{SOURCE} {name} (shown only, not stored)", dict(shown)
    printed_date = shown.get("date", (None,))[0]
    # the paper prints another date than the list: it may be another edition, and the list's title is not taken over its own
    same_edition = not printed_date or entry.date.startswith(printed_date)
    for field, value in (
        ("number", entry.number),
        ("title", entry.title),
        ("date", entry.date),
        ("discipline", entry.committee),
    ):
        over = (
            field == "title"
            and field in out
            and _says_more(value, *out[field], same_edition)
        )
        if value and (field not in out or over):
            out[field] = (value, where)
    if words := next(
        (ours for theirs, ours in TYPES.items() if theirs in entry.type.lower()), None
    ):
        out["issuer_type"] = (words, where)
    return out
