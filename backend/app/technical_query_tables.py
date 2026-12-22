"""A TABLE ROW IS KEPT AS A SOURCE WITH ALL ITS CELLS (measured on the owner's library, 22 Dec 2026: of the table passages of a contract's
clarification record none was kept whole; the longest cell alone stood for the row, so COMPANY's short answer beside a bidder's long
question was lost and the reply said it was not held).

The library stores a table row as "| cell | cell |", with the lines of one cell joined by " - ". The page's own text has neither mark, and
often gives the cells in another order, so a row is never one run of words on its page. Here each cell is checked ALONE on the page: a cell
that stands there word for word is kept, a cell that does not is shown as "…" (never guessed), and the borders stay, so the reader sees
where the question ends and the answer begins. A joined line keeps a line break in place of the hyphen the page does not print. A short
cell ("N/A", "10") stands on almost any page: it rides along only with a longer cell of its row that is found.

Code only; text handling on this computer; nothing is stored, sent or logged here.
"""

from __future__ import annotations

import re
from collections.abc import Callable

#: Shown in place of a cell, a line of a cell or a row that is not on the page word for word.
LEFT_OUT = "…"
#: A piece this long says something of its own; a shorter one proves nothing alone.
LONG = 12
_ROW = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
_RULE = re.compile(r"^[ \t|:-]*$")
_JOIN = " - "


def _squash(text: str) -> str:
    return " ".join((text or "").split())


def is_row(line: str) -> bool:
    return bool(_ROW.match(line)) and line.count("|") >= 2


def has_rows(text: str) -> bool:
    return any(is_row(line) for line in (text or "").splitlines())


def stands(piece: str, on: str) -> bool:
    """`piece` is on the page text `on` (both squashed) as whole words: "5" is not in "15", nor "10 bar" in "110 bar"."""
    at = on.find(piece) if piece else -1
    while at >= 0:
        end = at + len(piece)
        left = at == 0 or not (piece[0].isalnum() and on[at - 1].isalnum())
        right = end == len(on) or not (piece[-1].isalnum() and on[end].isalnum())
        if left and right:
            return True
        at = on.find(piece, at + 1)
    return False


def _cell(cell: str, on: str) -> tuple[str, list[str], int]:
    """(the cell as kept, its found pieces, the characters not found)."""
    cell = _squash(cell)
    if not cell or stands(cell, on):
        return cell, [cell] if cell else [], 0
    kept, found, lost = [], [], 0
    for piece in filter(None, (p.strip() for p in cell.split(_JOIN))):
        if stands(piece, on):
            kept.append(piece)
            found.append(piece)
        else:
            lost += len(piece)
            if not kept or kept[-1] != LEFT_OUT:
                kept.append(LEFT_OUT)
    return "\n".join(kept), found, lost


def _row(line: str, on: str) -> str | None:
    """The row with each cell as it stands on the page; None when too little of it does."""
    cells = [_cell(c, on) for c in line.strip()[1:-1].split("|")]
    found = [p for _k, pieces, _l in cells for p in pieces]
    lost = sum(n for _k, _p, n in cells)
    if not found or (lost and (max(map(len, found)) < LONG or lost > sum(map(len, found)))):
        return None
    return "| " + " | ".join(k for k, _p, _l in cells) + " |"


def on_page(text: str, on: str, run: Callable[[str], str | None]) -> str | None:
    """The passage `text` with its table rows kept cell by cell and its other lines verbatim (`run`: the longest verbatim run of other
    text, or None); None when no table row of it stands on the page. `on`: the squashed text of the passage's pages."""
    out: list[str] = []
    rows = 0
    prose: list[str] = []

    def flush() -> None:
        words = _squash(" ".join(prose))
        prose.clear()
        kept = words if words and stands(words, on) else run(words) if words else None
        if kept:
            out.append(kept)

    for line in text.splitlines():
        if not is_row(line):
            prose.append(line)
            continue
        flush()
        if _RULE.match(line):
            continue
        row = _row(line, on)
        rows += row is not None
        row = row or f"| {LEFT_OUT} |"
        if not (out and out[-1] == row == f"| {LEFT_OUT} |"):
            out.append(row)
    flush()
    kept = "\n".join(out)
    return kept if rows and max(map(len, pieces(kept)), default=0) >= LONG else None


def pieces(quote: str) -> list[str]:
    """Every piece of a kept passage that must stand on its pages: each cell whole or line by line, and the text between the rows."""
    return [_squash(p) for p in re.split(r"\||" + LEFT_OUT, quote) if _squash(p)]


def still_on_page(quote: str, on: str) -> bool:
    """A kept passage with table rows is still on its pages: every cell of it, whole or line by line."""
    if not re.search(r"^[ \t]*\|", quote, re.MULTILINE):
        return False
    parts = pieces(quote)
    return bool(parts) and all(stands(p, on) or all(stands(_squash(x), on) for x in quote_lines(quote, p)) for p in parts)


def quote_lines(quote: str, part: str) -> list[str]:
    """The lines of the piece `part` (squashed) as the kept passage breaks them."""
    for raw in re.split(r"\||" + LEFT_OUT, quote):
        if _squash(raw) == part:
            return [line for line in raw.splitlines() if line.strip()]
    return [part]


def whole_only(rows: list[dict]) -> list[dict]:
    """The sources without one whose words all stand in another of the same document and page (a row kept before as its longest cell
    alone): the whole one takes its place. A source an engineer has verified always stays."""

    def words(e: dict) -> str:
        return _squash((e.get("exact_quote") or "").replace("|", " "))

    out: list[dict] = []
    for e in rows:
        mine = words(e)
        whole = next(
            (o for o in rows if o is not e and o.get("document_id") == e.get("document_id") and has_rows(o.get("exact_quote") or "")
             and (o.get("page_start") or 0) <= (e.get("page_start") or 0) and (o.get("page_end") or 0) >= (e.get("page_end") or 0)
             and len(words(o)) > len(mine) and mine and stands(mine, words(o))),
            None,
        )  # fmt: skip
        pick = whole if whole is not None and e.get("evidence_state") != "verified" else e
        if pick is not e:
            pick["covers"] = [*(pick.get("covers") or []), e.get("id")]  # what a point or the route named is still among the sources
        if not any(pick is o for o in out):
            out.append(pick)
    return out


_SAYS_WHO = re.compile(
    r"\b(?:response|reply|answer|query|question|request|clarification|comment)s?\b", re.IGNORECASE
)


def columns(conn, document_id: str, page: int | None, quote: str) -> str:
    """The column headings of a clarification table for a row kept without them (they stand on an earlier page): "| No. | Bidder's query |
    COMPANY response |", from the nearest earlier table row of the same width in which every cell is a short heading and two of them say who
    asks and who answers. "" when there is none."""
    first = next((line for line in (quote or "").splitlines() if re.match(r"^[ \t]*\|", line)), None)
    if first is None or page is None:
        return ""
    widths = {len(m.split("|")) for m in re.findall(r"(?ms)^\|(.*?)\|[ \t]*$", quote)}
    for (text,) in conn.execute(
        "SELECT text FROM chunks WHERE document_id=? AND page_start<=? AND text LIKE '%|%' ORDER BY page_start DESC, ordinal DESC LIMIT 400",
        (document_id, page),
    ):
        for line in str(text).splitlines():
            if not is_row(line):
                continue
            cells = [_squash(c) for c in line.strip()[1:-1].split("|")]
            named = [c for c in cells if c]
            if (len(cells) in widths and len(named) >= 2 and all(re.search(r"[A-Za-z]", c) and len(c.split()) <= 8 for c in named)
                    and sum(bool(_SAYS_WHO.search(c)) for c in named) >= 2):  # fmt: skip
                return "| " + " | ".join(cells) + " |"
    return ""
