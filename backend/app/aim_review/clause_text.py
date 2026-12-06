"""THE CLAUSE TEXT THE JUDGE IS GIVEN with each held item (moved out of `steps.py`, which may not grow past its size limit).

On the Claude API and the local model: a window of the item's book page around its rule quote (`CLAUSE_WINDOW`, about 1,350
characters), exactly as before. On the MCP lane (`mcp_sizes`, USD 0; restrictions inventory row 5): the WHOLE clause, from its
numbered heading to the next heading that is not one of its own sub-clauses, read over the item's page and the pages beside it
(a clause that starts on the page before or runs over a page break), up to `mcp_sizes.CLAUSE_CHARS`; a longer one is cut at a
line and says so in the text the judge reads ("[CUT: ...]"). When the clause's heading is not found, or the rule quote is not
inside it, a window of the same size around the quote is given instead. Nothing here is logged.
"""

from __future__ import annotations

import re

from . import library as L
from .mcp_sizes import CLAUSE_CHARS, on
from .verify import norm

CLAUSE_WINDOW = 900
_CLAUSE_NUMBER = re.compile(r"\d{1,4}(?:\.\d{1,4}){0,7}")


def clause_context(text: L.BookText, it: dict) -> str:
    """The clause text of a held item for the judge ("" for a knowledge item or an item with no book)."""
    from .steps import HELD

    if it["source"] != HELD or not it.get("book_id"):
        return ""
    if on():
        return whole_clause(text, it)
    page_text = text.page(it["book_id"], int(it.get("page") or 0)) or ""
    flat = re.sub(r"\s+", " ", page_text)
    q = norm(it["rule_quote"])[:40]
    i = norm(flat).find(q) if q else -1
    if i < 0:
        return flat[: 2 * CLAUSE_WINDOW]
    return flat[max(0, i - CLAUSE_WINDOW // 2) : i + CLAUSE_WINDOW]


def _line_of(lines: list[str], q: str) -> int:
    """The index of the line where the (folded) rule quote `q` begins; 0 when it is not found."""
    pos = norm(" ".join(lines)).find(q) if q else -1
    if pos < 0:
        return 0
    seen = 0
    for k, line in enumerate(lines):
        seen += len(norm(line)) + 1
        if seen > pos:
            return k
    return 0


def _cut(body: str, most: int, what: str, q: str = "") -> str:
    """`body` whole when within `most`; else whole lines around the rule quote `q` (from a quarter of the room before its line),
    at most `most` characters, every cut said: the text in front of it and the text after it."""
    if len(body) <= most:
        return body
    lines = body.split("\n")
    first = _line_of(lines, q)
    room = len(lines[first]) + 1
    while first > 0 and room + len(lines[first - 1]) + 1 <= most // 4:
        first -= 1
        room += len(lines[first]) + 1
    end, size = first, 0
    while end < len(lines) and size + len(lines[end]) + 1 <= most:
        size += len(lines[end]) + 1
        end += 1
    kept = "\n".join(lines[first:end])
    if (
        end == first
    ):  # the rule's own line is longer than the room: a window of it around the quote
        at = max(0, norm(lines[first]).find(q) - most // 4) if q else 0
        kept, first = lines[first][at : at + most], first or at
    front = f"[CUT: the start of {what} is not shown]\n" if first > 0 else ""
    return f"{front}{kept}\n[CUT: {what} shown {len(kept):,} of {len(body):,} characters, the part that holds the rule]"


def _span(lines: list[str], number: str) -> tuple[str, bool] | None:
    """(the clause `number` in these lines, whether it runs to their last line): from its heading to the next heading that is
    not one of its sub-clauses (a contents line, or a heading with nothing under it, is not the clause); of several, the
    longest. None when not there."""
    from app.technical_query_cited import _CONTENTS, _number_of
    from app.technical_query_match import _headings

    heads = _headings(lines)
    best = None
    for n, (i, heading) in enumerate(heads):
        if _number_of(heading) != number or _CONTENTS.search(lines[i].rstrip()):
            continue
        end = next(
            (
                j
                for j, h in heads[n + 1 :]
                if not str(_number_of(h) or "").startswith(number + ".")
            ),
            len(lines),
        )
        body = [line for line in lines[i:end] if line.strip()]
        if len(body) >= 2 and (best is None or len("\n".join(body)) > len(best[0])):
            best = ("\n".join(body), end == len(lines))
    return best


def whole_clause(text: L.BookText, it: dict) -> str:
    """The MCP lane's clause text: the whole clause holding the rule quote, else a window of CLAUSE_CHARS around it."""
    pages = text.pages(it["book_id"])
    page = int(it.get("page") or 0)
    joined = "\n".join(pages[n] for n in (page - 1, page, page + 1) if pages.get(n))
    q = norm(it.get("rule_quote") or "")[:40]
    number = str(it.get("clause") or "").strip().rstrip(".")
    found = (
        _span(joined.splitlines(), number) if _CLAUSE_NUMBER.fullmatch(number) else None
    )
    if found and (not q or q in norm(found[0])):
        out = _cut(found[0], CLAUSE_CHARS, f"clause {number}", q)
        # it runs to the end of the last page read, and the book goes on: it may go on too
        last = max(n for n in (page - 1, page, page + 1) if pages.get(n))
        if found[1] and any(n > last and t for n, t in pages.items()):
            out += f"\n[CUT: clause {number} may go on after page {last}: the pages after it are not shown]"
        return out
    flat = re.sub(r"\s+", " ", joined)
    i = norm(flat).find(q) if q else -1
    where = "of these pages around the rule"
    if (
        i < 0
    ):  # the quote is not found on these pages: the item's own page, from its start
        flat, where = (
            re.sub(r"\s+", " ", pages.get(page) or ""),
            f"of page {page}, from its start",
        )
    start = max(0, i - CLAUSE_CHARS // 4) if i >= 0 else 0
    window = flat[start : start + CLAUSE_CHARS]
    if len(window) < len(flat):
        window += f" [CUT: shown {len(window):,} of {len(flat):,} characters {where}]"
    return window
