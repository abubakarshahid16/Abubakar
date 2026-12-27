"""Words over words on the pages of a filled form (owner, 27 Dec 2026: a label of the contractor's file lay over the reply on 20 forms and no check
saw it). The drawn pages are measured, so it holds for any label, box or layout. It names the pages and blocks nothing: the person who opens the form
reads one sentence. The contractor's own PDF may print words over words; the same letters over each other, on whatever page the longer form has them,
are left out. Slanted text (a stamp) is not measured, nor signs such as the line that a word is written on."""

from __future__ import annotations

import unicodedata
from collections import Counter, defaultdict

from . import pdf_guard

#: Letters that must lie over others before a page is named: tight print makes one or two touch by themselves.
LEAST = 5
#: A letter's box is higher than its ink: this much is left out at the top and at the bottom.
_ABOVE, _BELOW = 0.2, 0.22
#: The part of the smaller letter's width and of its ink height that must be covered. Neighbours in a line share a little width, never this much;
#: lines of one text share no ink height, a label that lies between two lines does.
_WIDE, _HIGH = 0.3, 0.1
#: The same letter twice at (nearly) the same place is bold print, not two texts.
_BOLD = 1.5
#: A page with more letters than this is not measured.
_MOST = 20_000
_CELL = 20

Letter = tuple[str, float, float, float, float]
#: Two letters and how far the second stands from the first: the same on every page and in every copy of a form.
Pair = tuple[str, str, int, int]


def _letters(page) -> list[Letter]:
    found = []
    for block in page.get_text("rawdict", flags=0)["blocks"]:
        for line in block.get("lines", ()):
            if min(abs(line["dir"][0]), abs(line["dir"][1])) > 0.01:
                continue
            for span in line["spans"]:
                for c in span["chars"]:
                    x0, y0, x1, y1 = c["bbox"]
                    if c["c"].isalnum() and x1 > x0 and y1 > y0:
                        high = y1 - y0
                        found.append((c["c"], x0, y0 + high * _ABOVE, x1, y1 - high * _BELOW))
    return found


def _over(a: Letter, b: Letter) -> bool:
    wide, high = min(a[3], b[3]) - max(a[1], b[1]), min(a[4], b[4]) - max(a[2], b[2])
    if wide <= 0 or high <= 0:
        return False
    if a[0] == b[0] and abs(a[1] - b[1]) < _BOLD and abs(a[2] - b[2]) < _BOLD:
        return False
    return wide > _WIDE * min(a[3] - a[1], b[3] - b[1]) and high > _HIGH * min(a[4] - a[2], b[4] - b[2])


def _pair(a: Letter, b: Letter) -> Pair:
    a, b = sorted((a, b))
    return a[0], b[0], round(b[1] - a[1]), round(b[2] - a[2])


def _known(pair: Pair, own: set[Pair]) -> bool:
    """The contractor's form has the same two letters over each other (a point more or less: the places are rounded)."""
    a, b, x, y = pair
    return any((a, b, x + i, y + j) in own for i in (0, -1, 1) for j in (0, -1, 1)) or (
        a == b and any((a, b, i - x, j - y) in own for i in (0, -1, 1) for j in (0, -1, 1)))


def _pairs(letters: list[Letter]) -> list[tuple[int, int]]:
    if len(letters) > _MOST:
        return []
    near: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, c in enumerate(letters):
        for column in range(int(c[1] // _CELL), int(c[3] // _CELL) + 1):
            for row in range(int(c[2] // _CELL), int(c[4] // _CELL) + 1):
                near[column, row].append(i)
    return [(i, j) for cell in near.values() for at, i in enumerate(cell) for j in cell[at + 1:] if _over(letters[i], letters[j])]


@pdf_guard.guarded
def known(own, most_pages: int) -> set[Pair]:
    """The letters that lie over each other in the contractor's PDF as it came."""
    theirs: set[Pair] = set()
    for n in range(min(own.page_count, most_pages)):
        letters = _letters(own[n])
        theirs |= {_pair(letters[i], letters[j]) for i, j in _pairs(letters)}
    return theirs


@pdf_guard.guarded
def pages(filled, theirs: set[Pair], most_pages: int) -> list[int]:
    """The pages (from 1) of the filled form on which letters lie over others, those of the contractor's own form (`known`) left out."""
    found = []
    for n in range(min(filled.page_count, most_pages)):
        letters = _letters(filled[n])
        hit = {k for i, j in _pairs(letters) if not _known(_pair(letters[i], letters[j]), theirs) for k in (i, j)}
        if len(hit) >= LEAST:
            found.append(n + 1)
    return found


#: Said first, above everything else about the form.
CUT_OFF = ("NOT READY: part of the reply cannot be seen on this form, because a box or row of the form has a fixed size. Make it larger in Word, or send "
           "the reply as a letter.")
#: Words of the reply that must be missing before that is said: one alone may be a sign the drawing writes in another way.
_MISSING = 2


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


@pdf_guard.guarded
def cut_off(filled, reply: list[str], most_pages: int) -> bool:
    """Words of the reply stand on no drawn page: the form's own layout cut them off (audit of 28 Dec 2026: a Word row of a fixed height
    showed 1 of 12 items, and the file still held all of them). Counted, so a word that the form prints too hides nothing."""
    drawn = _plain("".join(filled[n].get_text() for n in range(min(filled.page_count, most_pages))))
    owed = Counter(w for text in reply for part in text.split() if len(w := _plain(part)) > 2)
    return sum(drawn.count(w) < n for w, n in owed.items()) >= _MISSING


def words(found: list[int]) -> str | None:
    if not found:
        return None
    where = f"page {found[0]}" if len(found) == 1 else f"pages {', '.join(map(str, found[:-1]))} and {found[-1]}"
    return f"Words lie over other words on {where}. Check the form there before you use it."
