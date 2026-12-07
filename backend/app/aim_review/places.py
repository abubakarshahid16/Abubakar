"""One line per PLACE where a checklist item fails or is left open (moved out of `steps.py`, which may not grow past its size
limit). A line held for the engineer because it sets two different items against each other (`DIFFERENT_ITEMS_HELD`) never
takes a real finding's place nor a slot under the cap: it is added after them (package 007, review of 1 Dec 2026). On the MCP lane
the places past the cap are listed by page in the first line's note (`_more`), never only counted."""

from __future__ import annotations

from .verify import norm

#: At most this many places of one item are listed; the rest are counted in the first line's code note (`steps.MAX_FINDINGS`).
MAX_FINDINGS = 6
#: The label order when no place is found: the label that asks the most of the vendor first (`steps._KEEP_ORDER`).
_KEEP_ORDER = ("Not met", "Met", "AI opinion", "Question", "Does not apply")


def one_per_place(decided: list[dict]) -> list[dict]:
    """One line per PLACE where the item fails or is left open (a sent line with a verified quote), by page, the same place once,
    at most MAX_FINDINGS (the rest counted in the first line's code note). None such: the one best line, as before (a verified
    quote first, then the label that asks the most of the vendor)."""
    from . import check_flags as CF
    from . import sendable, two_items_held

    if CF.on():
        return _all_places(decided)
    seen, places, held = set(), [], []
    for d in decided:
        key = (d.get("page"), norm(d.get("quote") or ""))
        if (
            d.get("quote")
            and key not in seen
            and sendable({"label": d["label"], "code_note": d.get("code")})
        ):
            if two_items_held(
                d
            ):  # never takes a real finding's place nor a slot under the cap
                held.append((key, d))
                continue
            seen.add(key)
            places.append(d)
    extra_held = [d for key, d in held if key not in seen and not seen.add(key)]
    if not places and not extra_held:
        decided.sort(
            key=lambda d: (
                not d.get("quote"),
                _KEEP_ORDER.index(d["label"]) if d["label"] in _KEEP_ORDER else 9,
            )
        )
        return [dict(decided[0], finding_no=1)]
    places.sort(key=lambda d: d.get("page") or 0)
    kept, extra = places[:MAX_FINDINGS], len(places) - MAX_FINDINGS
    if extra > 0:
        more = _more(places[MAX_FINDINGS:], extra)
        kept[0]["code"] = "; ".join(x for x in (kept[0].get("code"), more) if x)
    kept += sorted(extra_held, key=lambda d: d.get("page") or 0)[:MAX_FINDINGS]
    return [dict(d, finding_no=n) for n, d in enumerate(kept, 1)]


def _all_places(decided: list[dict]) -> list[dict]:
    """STORE-TIME FLAGS (`check_flags`): every line the judge gave for the item is kept, none dropped for the cap or for being the
    same place. The sent places come first, by page, then the held ones, then the other answers; the first MAX_FINDINGS places are as
    before, the rest carry the flag "more than N places of this item", and a line that is no place of its own (not sent, no quote, or
    the same place again) the flag "another answer to this item, kept". With one answer nothing is flagged: the same line as before."""
    from . import check_flags as CF
    from . import sendable, two_items_held

    seen, places, held, rest = set(), [], [], []
    for d in decided:
        key = (d.get("page"), norm(d.get("quote") or ""))
        if (
            d.get("quote")
            and key not in seen
            and sendable({"label": d["label"], "code_note": d.get("code")})
        ):
            seen.add(key)
            (held if two_items_held(d) else places).append(d)
        else:
            rest.append(d)
    if not places and not held:
        rest.sort(
            key=lambda d: (
                not d.get("quote"),
                _KEEP_ORDER.index(d["label"]) if d["label"] in _KEEP_ORDER else 9,
            )
        )
        first, rest = rest[:1], rest[1:]
        ordered = [*first, *rest]
        return [
            dict(d if n == 1 else CF.with_flag(d, CF.OTHER_ANSWER), finding_no=n)
            for n, d in enumerate(ordered, 1)
        ]
    places.sort(key=lambda d: d.get("page") or 0)
    held.sort(key=lambda d: d.get("page") or 0)
    out = [
        d
        if n <= MAX_FINDINGS
        else CF.with_flag(d, CF.MORE_PLACES.format(n=MAX_FINDINGS))
        for n, d in enumerate(places, 1)
    ]
    out += held
    out += [CF.with_flag(d, CF.OTHER_ANSWER) for d in rest]
    return [dict(d, finding_no=n) for n, d in enumerate(out, 1)]


def _more(rest: list[dict], extra: int) -> str:
    """The code note of an item's places past MAX_FINDINGS. On the MCP lane (`mcp_sizes`, the judge is asked for every place)
    every one is LISTED in this one comment, by page with its verified quote; elsewhere they are counted, as before."""
    from .mcp_sizes import on

    if not on():
        return f"{extra} more place(s) of this item not listed (at most {MAX_FINDINGS} per item)"
    # " | " between places, never ";" (a code note is read as marks split on ";", and a quote cannot add one)
    said = " | ".join(
        f'page {_page(d)} ("{_short(d.get("quote"))}")' for d in rest[:MAX_LISTED]
    )
    over = len(rest) - MAX_LISTED
    tail = (
        f" | {over} more place(s) not listed: the note would pass a spreadsheet cell's size"
        if over > 0
        else ""
    )
    return f"{extra} more place(s) of this item, listed in this comment: {said}{tail}"


#: At most this many places listed in one note (each at most about 100 characters: the note stays inside one Excel cell).
MAX_LISTED = 250


def _page(d: dict) -> str:
    return "not known" if d.get("page") is None else str(d.get("page"))


#: Code-note marks some readers find anywhere in the note (`aim_review_card`, `aim_review_view`): a quote never carries one.
_SUBSTRING_MARKS = (
    "no paper quote",  # `editor`
    "not_on_any_page",  # `steps.NOT_ON_ANY_PAGE`, read by `editor`
    "two readers agree",  # `aim_review.TWO_READERS_AGREE`, read by `roles`
    "readers differ",
    "reference_checked",
    "the AI chose which paper value is the limit",
)


def _short(quote, most: int = 80) -> str:
    q = " ".join(str(quote or "").replace(";", ",").split())
    for mark in _SUBSTRING_MARKS:  # the readers match these words exactly: in capitals they are the paper's words only
        q = q.replace(mark, mark.upper())
    return q if len(q) <= most else q[: most - 3].rstrip() + "..."
