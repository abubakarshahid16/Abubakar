"""A value belongs to the equipment item its section, block, table heading or sheet names (owner, 18 Nov 2026 after live: 5 of 7 WRONG
comments on one paper set a driver's value against the main item's). The judge names the item of each value and the second value
a comparison rests on; code checks them on the paper. When the two items are both found on their pages and differ, the line is
HELD FOR THE ENGINEER with the note `DIFFERENT_ITEMS_HELD` (package 007: never sent by itself, never lost; an earlier review's
`DIFFERENT_ITEMS` line stays in "All points"). When the value's own line names both
things, the paper speaks of the two together there, and a finding about how they relate stays a finding (1 Dec 2026: a planted
mistake about two parts of one study was found and dropped). Anything code cannot verify changes
nothing. The item names come from the paper; no equipment word is written here."""

from __future__ import annotations

import re

from . import DIFFERENT_ITEMS_HELD
from .verify import _squeeze, norm, quote_in

#: The code-note part when the judge named two items but code did not accept them (why, in fixed words; the line stays sent).
ITEMS_NOT_ACCEPTED = "items not accepted"
#: An item name shorter than this (folded) names nothing reliable.
ITEM_MIN = 3


#: Text runs on a line are apart when this many spaces or more stand between them (a form printed in two halves side by side).
_RUN = re.compile(r"\S+(?: {1,2}\S+)*")
#: A run that is only a line number or a clause reference: no part of a heading or a label.
_BARE = re.compile(r"^[\d.()/\s-]+$")
#: A clause reference inside a heading, such as "(7.1.5)": not part of the item's name.
_REF = re.compile(r"\(\s*[\d.\s]+\)")


def _runs(line: str) -> list[tuple[int, int, str]]:
    return [
        (m.start(), m.end(), m.group())
        for m in _RUN.finditer(line)
        if not _BARE.match(m.group())
    ]


def _heading_like(text: str) -> bool:
    """Capital words, mostly letters (a figure, a tag list or a unit is no heading), no fill, colon or star."""
    letters = [c for c in text if c.isalpha()]
    solid = [
        c for c in _REF.sub(" ", text) if not c.isspace()
    ]  # a clause reference is part of a heading
    return (
        len(letters) >= 4
        and all(c.isupper() for c in letters)
        and len(letters) >= 0.7 * len(solid)
        and not any(c in text for c in "_:*")
    )


def _headings(line: str) -> list[tuple[float, float, str]]:
    """(from position, to position, words) of each heading on a line: capital words with no fill, colon or star, not followed in
    the line by a fill-in (that is a field's label). A heading owns the line's positions half-way to its neighbours on the line."""
    runs = _runs(line)
    out = []
    for i, (start, end, text) in enumerate(runs):
        nxt = runs[i + 1][2] if i + 1 < len(runs) else ""
        if _heading_like(text) and not nxt.startswith(("_", "*")):
            left = (runs[i - 1][1] + start) / 2 if i else 0
            right = (end + runs[i + 1][0]) / 2 if i + 1 < len(runs) else float("inf")
            out.append((left, right, text))
    return out


def _place(page_text: str, quote: str) -> tuple[int, int] | None:
    """(line index, position on the line) where the quote starts on the page: the first line that holds the whole quote (folded)."""
    q = norm(quote)
    first = str(quote or "").split()[:1]
    if len(q) < ITEM_MIN or not first:
        return None
    for i, line in enumerate(page_text.split("\n")):
        if q in norm(line):
            col = line.lower().find(first[0].lower())
            return (i, col) if col >= 0 else None
    return None


def heading_of(page_text: str, quote: str) -> str:
    """The heading a value stands under: the nearest heading ABOVE the quote's line whose positions hold the quote's start (on a
    form printed in two halves side by side, the heading of the value's own half). Folded, clause references left out; ""
    when the quote's place or no heading is found."""
    lines = str(page_text or "").split("\n")
    where = _place(str(page_text or ""), quote)
    if where is None:
        return ""
    row, col = where
    for line in reversed(lines[:row]):
        for left, right, text in _headings(line):
            if left <= col < right:
                return norm(_REF.sub(" ", text))
    return ""


def _stems(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[^\W\d_]{4,}", text)}


def _item(words, page_text: str, heading: str = "") -> str:
    """The item name folded, when it is long enough and stands on the page (spaces and hyphen breaks ignored, as for quotes),
    or shares a word with the heading code found above the value (a word's first six letters: "bearings" and "bearing");
    else ""."""
    folded = norm(str(words or ""))
    if len(folded) < ITEM_MIN:
        return ""
    page = norm(page_text or "")
    if folded in page or _squeeze(folded) in _squeeze(page):
        return folded
    return folded if _stems(heading) & _stems(folded) else ""


def check(d: dict, j: dict | None, paper) -> dict:
    """The decided line `d` of judgment `j`, with the note `DIFFERENT_ITEMS_HELD` added when the judgment rests on a second value
    ("other": page and quote) whose item differs from the first value's ("items": two names as the paper writes them), all of it
    verified on the pages. Never for a Met, nor a line code compared with a held rule (that comparison is code's own)."""
    from . import parts

    d = parts.qualify(
        d, paper
    )  # a quote from a picture read by AI is marked first, and is never a verdict
    if parts.from_reading(d):
        return d  # its words are not in the page's text: the two-items check reads that text alone
    if (
        not isinstance(j, dict)
        or d.get("label") == "Met"
        or d.get("page") is None
        or not d.get("quote")
    ):
        return d
    cmp_ = d.get("code_compare")
    if isinstance(cmp_, dict) and cmp_.get("read_from") != "verified paper quotes":
        return d
    other, items = j.get("other"), j.get("items")
    if not isinstance(other, dict) or not isinstance(items, list) or len(items) != 2:
        return d
    page2, quote2 = other.get("page"), str(other.get("quote") or "")
    if (
        not isinstance(page2, int)
        or isinstance(page2, bool)
        or not quote_in(quote2, paper.pages.get(page2, ""))
    ):
        return _unverified(d, "the second quote is not on its page")
    text1, text2 = paper.pages.get(d["page"], ""), paper.pages.get(page2, "")
    head1, head2 = heading_of(text1, d["quote"]), heading_of(text2, quote2)
    if (
        head1 and head1 == head2
    ):  # both values stand under one heading: one item, whatever the names
        return _unverified(d, "the same item: one heading above both values")
    first, second = _item(items[0], text1, head1), _item(items[1], text2, head2)
    if not first or not second:
        return _unverified(d, "an item name is not on its page")
    tagged = any(_TAG.match(str(x or "").strip()) for x in items)
    if not tagged and not _two_items(items, head1, head2) and _one_line(first, second, text1, d["quote"]):  # fmt: skip
        # the value's own line names both, and neither is a tag or equipment by the app's own words: a statement about how
        # two things relate, not a mix-up of two items. Two tags, or two named machines, on one line are still two items.
        return _unverified(d, "the value's own line names both")
    labels = _row_label(first, text1, d["quote"]) and _row_label(second, text2, quote2)
    if labels and not _two_items(items, head1, head2):
        return _unverified(d, "both names are the labels of the two value rows")
    if first in second or second in first:
        return _unverified(d, "the same item")
    return _different(d, items, page2)


def _one_line(first: str, second: str, page_text: str, quote: str) -> bool:
    """Does the line the quote stands on hold BOTH names? Then the paper itself speaks of the two together there (two layers of
    one study credited together, two steps of one procedure): a finding on that line is about their relation."""
    where = _place(str(page_text or ""), quote)
    if where is None:
        return False
    line = norm(str(page_text or "").split("\n")[where[0]])
    return first in line and second in line


def _row_label(folded: str, page_text: str, quote: str) -> bool:
    """Is this name only the label of the value's own row (one whole run of words on the line the quote stands on)? Two fields of
    ONE item ("type" against "back pressure" on a single sheet) are not two equipment items: a finding that rests on both is a
    real finding. A name that stands in a heading above its value is not a row label."""
    where = _place(str(page_text or ""), quote)
    if where is None:
        return False
    line = str(page_text or "").split("\n")[where[0]]
    return any(norm(text) == folded for _, _, text in _runs(line))


#: A name that reads as an equipment tag ("GX-1001", "P 2301A"): a row whose label is its tag IS that item's row.
_TAG = re.compile(
    r"^(?:\d{1,3}[\s-])?[A-Za-z]{1,5}[\s-]?\d+[A-Za-z]?(?:\s*/\s*[A-Za-z0-9]+)?$"
)


def _two_items(items: list, head1: str, head2: str) -> bool:
    """Two row labels still stand for two equipment items when a label is the row's own tag, when the two rows stand under
    different headings of which one names equipment by the app's own vocabulary, or when the two labels themselves name
    different equipment. Section titles of one item's sheet that name no equipment are not two items."""
    from app import subject_scope

    if any(_TAG.match(str(x or "").strip()) for x in items):
        return True
    named = subject_scope.vocabulary().equipment_in
    if head1 != head2 and (named(head1) or named(head2)):
        return True
    one, two = named(str(items[0] or "")), named(str(items[1] or ""))
    return bool(one and two and not one & two)


def _unverified(d: dict, why: str) -> dict:
    """The judge named the items, code did not accept them: the reason stays on the line (a record of the check; still sent)."""
    return {
        **d,
        "code": "; ".join(
            x for x in (d.get("code"), f"{ITEMS_NOT_ACCEPTED}: {why}") if x
        ),
    }


def _different(d: dict, items: list, page2: int) -> dict:
    from . import check_flags as CF

    if CF.on():  # store-time flags: the line stays sent as the AI wrote it; the two items are a flag for the engineer
        words = (
            f'{CF.TWO_ITEMS}: page {d["page"]} "{items[0]}" / page {page2} "{items[1]}"'
        )
        return CF.with_flag(d, words)
    note = f'{DIFFERENT_ITEMS_HELD}: page {d["page"]} "{items[0]}" / page {page2} "{items[1]}"'
    return {**d, "code": "; ".join(x for x in (d.get("code"), note) if x)}
