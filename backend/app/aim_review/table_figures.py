"""A NUMBER IN A TABLE OF FIGURES IS NO CLAUSE (independent reader's marks of a live datasheet CRS, 7 Dec 2026: a comment cited a
dotted "clause" of a rule book whose only match is a cell of a table of sizes and thicknesses, printed on a line of its own).

`clause_in_book` (`verify.py`) finds a dotted clause number at the start of a line. A clause heading may stand alone on its line
(the text reader often puts the heading words on the next line), so a lone number is not refused by itself. It is refused when the
line holds the number alone AND the nearest non-empty line before or after it is itself a bare figure: the number is then a cell of
a list of figures, never a clause heading. Measured on the 21-review copy: 1 of 211 cited clauses found before is refused by this,
the table cell; every other one stays found. Pure code, no model.
"""

from __future__ import annotations

import re

#: A line that holds one bare figure and nothing else (a sign or comparator before it, a "%" after it allowed).
BARE_FIGURE = re.compile(r"^[ \t]*[-+±<>≤≥~]?\d+(?:[.,]\d+)*[ \t]*%?[ \t]*$")


def _line_at(text: str, start: int, end: int) -> tuple[int, int]:
    """[start, end) of the whole line holding text[start:end]."""
    ls = text.rfind("\n", 0, start) + 1
    le = text.find("\n", end)
    return ls, len(text) if le < 0 else le


def _nearest(text: str, ls: int, le: int, step: int) -> str:
    """The nearest non-empty line before (`step` -1) or after (`step` 1) the line [ls, le); "" when there is none."""
    while True:
        if step < 0:
            if ls == 0:
                return ""
            le = ls - 1
            ls = text.rfind("\n", 0, le) + 1
        else:
            if le >= len(text):
                return ""
            ls = le + 1
            le = text.find("\n", ls)
            le = len(text) if le < 0 else le
        if text[ls:le].strip():
            return text[ls:le]


def table_value(text: str, match: re.Match) -> bool:
    """Is this match of a clause number a cell of a table of figures: its line holds the bare number alone, and the nearest
    non-empty line before or after it is a bare figure too?"""
    ls, le = _line_at(text, match.start(), match.end())
    if not BARE_FIGURE.match(text[ls:le]):
        return False
    return any(BARE_FIGURE.match(_nearest(text, ls, le, s)) for s in (-1, 1))
