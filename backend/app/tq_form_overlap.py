"""Words over words on the pages of a filled form (owner, 27 Dec 2026: a label of the contractor's file lay over the reply on 20 forms and no check
saw it). The drawn pages are measured, so it holds for any label, box or layout. It names the pages and blocks nothing: the person who opens the form
reads one sentence. The contractor's own form may print words over words; for a PDF its own count is taken off first."""

from __future__ import annotations

from collections import defaultdict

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


def _letters(page) -> list[Letter]:
    found = []
    for block in page.get_text("rawdict", flags=0)["blocks"]:
        for line in block.get("lines", ()):
            for span in line["spans"]:
                for c in span["chars"]:
                    x0, y0, x1, y1 = c["bbox"]
                    if c["c"].strip() and x1 > x0 and y1 > y0:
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


def covered(letters: list[Letter]) -> int:
    """How many letters lie over another one."""
    if len(letters) > _MOST:
        return 0
    near: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, c in enumerate(letters):
        for column in range(int(c[1] // _CELL), int(c[3] // _CELL) + 1):
            for row in range(int(c[2] // _CELL), int(c[4] // _CELL) + 1):
                near[column, row].append(i)
    hit: set[int] = set()
    for cell in near.values():
        for at, i in enumerate(cell):
            for j in cell[at + 1:]:
                if (i not in hit or j not in hit) and _over(letters[i], letters[j]):
                    hit |= {i, j}
    return len(hit)


@pdf_guard.guarded
def of_document(doc, most_pages: int) -> dict[int, int]:
    """Page number (from 1) to the letters that lie over others, only the pages where some do."""
    counts = {n + 1: covered(_letters(doc[n])) for n in range(min(doc.page_count, most_pages))}
    return {page: n for page, n in counts.items() if n}


def pages(filled: dict[int, int], own: dict[int, int] | None = None) -> list[int]:
    """The pages to name. `own`: the same measure of the contractor's empty form. A grown form moves its pages, so whole counts are compared:
    no more than the form's own words over words names no page."""
    if own and sum(filled.values()) < sum(own.values()) + LEAST:
        return []
    return sorted(page for page, n in filled.items() if n >= LEAST and n > (own or {}).get(page, 0))


def words(found: list[int]) -> str | None:
    if not found:
        return None
    where = f"page {found[0]}" if len(found) == 1 else f"pages {', '.join(map(str, found[:-1]))} and {found[-1]}"
    return f"Words lie over other words on {where}. Check the form there before you use it."
