"""THE FOCUSED REVIEW'S REQUESTS IN GROUPS OF CHECKLIST ITEMS (16 Dec 2026, connected Claude app lane only).

On the app's lane a checklist may hold hundreds of items (`mcp_sizes.all_subjects`: every subject of a chosen rule book). The
writer, the checking engineer and the item sweep (`focused`, `focused_items`) give the AI the rules of the items with the paper
part; with every item in one request, a long checklist and a long paper part would pass the app's context, and the checking
engineer's status row for every item would pass its answer room. So on the lane the items are asked in GROUPS, in checklist
order: each request carries the same paper part and at most `ITEMS_MOST` items, and its whole text stays near `REQUEST_CHARS`.
No item is dropped or asked twice: the groups are a partition of the items (`groups`), checked by `asked`.

Off the lane there is ONE group holding every item, and `view` returns the material itself: every request is byte for byte as
before (the Claude API and the local model).

A failed group is never silent: its items stay unaccounted for, so the item sweep asks them again; an item the sweep cannot
judge either is a "not judged" line on All points (`focused_items.not_judged_lines`), as before.
"""

from __future__ import annotations

from .mcp_sizes import on

#: The most characters of one request (the paper part, the rules of the group, the books, the comments and the task).
REQUEST_CHARS = 200_000
#: The most checklist items in one request: the checking engineer writes a status row for each (about 25 tokens a row) inside
#: its 16,000-token answer, with its comments.
ITEMS_MOST = 150
#: Room kept for the task's own words and the books.
TASK_ROOM = 20_000
#: The least room for the rules of one group, even beside a paper part that leaves less (the request then runs longer).
RULES_FLOOR = 30_000
#: Said in a request of a group after the first: the generic checks and the writer's observations are asked in the first only.
GENERIC_ELSEWHERE = (
    "(asked in another request of this check: report only the items below)"
)
GROUP_LINE = (
    " THE RULES of this request are group %(g)d of %(n)d of this review's checklist items (each group is asked with the same "
    "pages); judge only these items."
)


def item_chars(m: dict, i: str) -> int:
    """One item's characters in a request: its rule row and its coverage row (the checking engineer is shown both)."""
    from .focused import _coverage_text, _rules_text

    one = {**m, "items": {i: m["items"][i]}}
    return len(_rules_text(one)) + len(_coverage_text(one)) + 2


def groups(m: dict, fixed_chars: int) -> list[dict]:
    """The items in groups, in checklist order: on the lane each group's rules fit beside `fixed_chars` (the paper part and the
    comments) within `REQUEST_CHARS`, at most `ITEMS_MOST` items; off the lane one group, the material's own item dict."""
    if not on():
        return [m["items"]]
    room = max(REQUEST_CHARS - fixed_chars - TASK_ROOM, RULES_FLOOR)
    out: list[dict] = []
    cur: dict = {}
    size = 0
    for i, it in m["items"].items():
        n = item_chars(m, i)
        if cur and (size + n > room or len(cur) >= ITEMS_MOST):
            out.append(cur)
            cur, size = {}, 0
        cur[i] = it
        size += n
    out.append(cur)
    asked(m["items"], out)
    return out


def asked(items: dict, parts: list[dict]) -> None:
    """Every item in exactly one group, in order (raises otherwise: a grouping fault must never drop or repeat an item)."""
    flat = [i for g in parts for i in g]
    if flat != list(items):
        raise ValueError(
            f"item groups do not cover the items: {len(flat)} asked of {len(items)}"
        )


def view(m: dict, items: dict) -> dict:
    """The material of one group (off the lane: the material itself, unchanged)."""
    return m if items is m["items"] else {**m, "items": items}


def line(g: int, n: int) -> str:
    """The group's line after the part's line ("" for a single group: the request as before)."""
    return GROUP_LINE % {"g": g + 1, "n": n} if n > 1 else ""


def fixed_chars(paper, parts, k: int, m: dict, extra: str = "") -> int:
    """The characters of a request that do not depend on the group: the paper part, the listed papers' block, `extra` (comments)."""
    from .focused import _cached
    from .listed_papers import block

    return (
        len(_cached(paper, parts, k)) + len(block(m.get("listed")) or "") + len(extra)
    )


def failed(g: int, n: int, items: dict, code: str, step: str = "aim_check") -> None:
    """A failed request of one group of several: a failed step in the run record (counts and ids only); its items stay unaccounted
    for, so the item sweep asks them again (and an item it cannot judge is a "not judged" line)."""
    from . import faults

    faults.record(
        step,
        f"checklist items, group {g + 1} of {n}",
        f"{len(items)} items not judged by this request: {code}",
    )
