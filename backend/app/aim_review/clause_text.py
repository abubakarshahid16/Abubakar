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


def _cut(body: str, most: int, what: str) -> str:
    """`body` whole when within `most`; else cut at the last line break before it, with the cut said."""
    if len(body) <= most:
        return body
    at = body.rfind("\n", 0, most)
    kept = body[: at if at > most // 2 else most]
    return f"{kept}\n[CUT: {what} shown {len(kept):,} of {len(body):,} characters]"


def _span(lines: list[str], number: str) -> str | None:
    """The clause `number` in these lines: from its heading to the next heading that is not one of its sub-clauses (a contents
    line, or a heading with nothing under it, is not the clause); of several, the longest. None when not there."""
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
        if len(body) >= 2 and (best is None or len("\n".join(body)) > len(best)):
            best = "\n".join(body)
    return best


def whole_clause(text: L.BookText, it: dict) -> str:
    """The MCP lane's clause text: the whole clause holding the rule quote, else a window of CLAUSE_CHARS around it."""
    pages = text.pages(it["book_id"])
    page = int(it.get("page") or 0)
    joined = "\n".join(pages[n] for n in (page - 1, page, page + 1) if pages.get(n))
    q = norm(it.get("rule_quote") or "")[:40]
    number = str(it.get("clause") or "").strip().rstrip(".")
    if number and _CLAUSE_NUMBER.fullmatch(number):
        body = _span(joined.splitlines(), number)
        if body and (not q or q in norm(body)):
            return _cut(body, CLAUSE_CHARS, f"clause {number}")
    flat = re.sub(r"\s+", " ", joined)
    i = norm(flat).find(q) if q else -1
    if (
        i < 0
    ):  # the quote is not found on these pages: the item's own page, from its start
        flat = re.sub(r"\s+", " ", pages.get(page) or "")
    start = max(0, i - CLAUSE_CHARS // 4) if i >= 0 else 0
    window = flat[start : start + CLAUSE_CHARS]
    if len(window) < len(flat):
        window += f" [CUT: shown {len(window):,} of {len(flat):,} characters of these pages around the rule]"
    return window
