"""A5, WHAT CODE CAN DECIDE ABOUT A POINT'S OWN QUOTE WITHOUT A MODEL (6 Dec 2026: an audit of a live review found a comment saying a
field is blank whose own quote shows a value for it, and a quote taken from a neighbouring line that does not hold the field asked
about).

ONE LABEL, never a hold and never a change of the point's label or words (the owner's goals-first rule: a rule labels a result, it
does not hide it), written as a code-note part the files print:
  `CONTRADICTS`  the point's own comment says ITS field is not stated, blank or missing (`says_blank`: a missing-word in one clause
                 with every word of the field), and its own verified quote holds the field's whole label followed by a value
                 (`states_value`): the evidence contradicts the request.
Only a Question, an AI opinion or a Not met with a verified quote on its page; never a point code decided, a value left open, or
a calculation by code. A second label, "the quote does not show the field", was tried and is NOT given: on the stored reviews
it was right in only 4 of 10 sampled points (a field naming a section heading or a category whose member is quoted, a field
naming a note whose text is quoted); deciding that needs a reader of meaning, not words. Also left to a model: a quote that
spans two fields of one row, a quote that holds the field but supports another requirement. Pure: no model, no database, no
network. General: no kind of paper or field is named.
"""

from __future__ import annotations

import re

CONTRADICTS = "evidence contradicts the request, to be checked"
_OFFERED = ("Question", "AI opinion", "Not met")
#: Words that never make a field: grammar and the generic words of a field name.
_GENERIC = frozenset(
    re.findall(
        r"[a-z]+",
        "value values data item items field fields detail details information info type types number numbers required requirement "
        "requirements stated state confirm check general note notes table tables row rows reference references name names code codes "
        "criteria definition definitions wording status basis list section clause page",
    )
)
#: A field that names a PLACE (a clause number, a table, a note, an attachment, an appendix, a page), not a field label: the quote
#: comes from that place and need not repeat its title, so code cannot tell.
_PLACE = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*\b|(?:table|note|notes|att\w*|attachment|appendix|annex|schedule|page|section|clause)\b)",
    re.IGNORECASE,
)
#: The comment's clauses: a missing-word must stand in the SAME clause as every word of the field ("X is given, but Y is blank"
#: says nothing about X).
_CLAUSE = re.compile(
    r"[.;:!?,]|\b(?:while|but|although|whereas|though|and|or)\b", re.IGNORECASE
)


def _note_key(d: dict) -> str:
    return "code" if "code" in d or "code_note" not in d else "code_note"


def _content(text: str) -> set[str]:
    """A text's own words of 3 letters or more, grammar and generic words out."""
    from .retry import _GRAMMAR
    from .verify import norm

    grammar = set(_GRAMMAR.split()) | _GENERIC
    return {
        w
        for w in re.findall(r"[a-z0-9]*[a-z][a-z0-9]*", norm(text))
        if len(w) >= 3 and w not in grammar
    }


def _same_word(a: str, b: str, strict: bool = False) -> bool:
    """One word, written with another ending: they share their first letters but one ("law" "laws", "bolt" "bolting", "face"
    "facing"), at least 3; "pressure" and "prepared" do not. `strict`: the shorter is the start of the longer ("law" "laws", not
    "face" "facing")."""
    n, common = min(len(a), len(b)), 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        common += 1
    return common >= (n if strict else max(3, n - 1))


def _shares_word(want: set[str], have: set[str], strict: bool = False) -> bool:
    return any(_same_word(a, b, strict) for a in want for b in have)


def says_blank(d: dict) -> bool:
    """The point's own comment says THIS field is not stated, blank or missing: a missing-word (`editor._SAYS_MISSING`) in one clause
    with every word of the field, and the comment does not repeat a figure its quote prints (then it knows the value is there and
    asks about something else). Only a Question or an AI opinion; never a field that names a place (`_PLACE`)."""
    from app import numparse

    from .editor import _SAYS_MISSING

    field, comment = str(d.get("field") or ""), str(d.get("comment") or "")
    want = _content(field)
    if (
        d.get("label") not in ("Question", "AI opinion")
        or not want
        or _PLACE.match(field)
    ):
        return False
    printed = {
        n.value
        for n in numparse.find_numbers(str(d.get("quote") or ""))
        if n.value is not None
    }
    if printed & {
        n.value for n in numparse.find_numbers(comment) if n.value is not None
    }:
        return False
    return any(
        _SAYS_MISSING.search(c)
        and all(_shares_word({w}, _content(c), strict=True) for w in want)
        for c in _CLAUSE.split(comment)
    )


def states_value(quote: str, field: str) -> bool:
    """The quote holds the field's whole label (folded, as a whole phrase: "npsh test" is not read inside "npsh testing") followed by
    a value that is not blank and not a deferral form."""
    from app import blank_markers

    from .verify import norm

    label, q = norm(field), norm(quote)
    m = (
        re.search(r"(?<![a-z0-9])" + re.escape(label) + r"(?![a-z0-9])", q)
        if label
        else None
    )
    if m is None:
        return False
    value = q[m.end() :].lstrip(" :=-")
    if not re.search(r"[a-z0-9]", value):
        return False
    blank, _marker = blank_markers.classify(value)
    return not (blank or blank_markers.is_whole_deferral(value, value_field=True))


def contradicts(d: dict) -> bool:
    """The point says its field is not stated (`says_blank`), and its own verified quote gives the field's label and a value."""
    return says_blank(d) and states_value(
        str(d.get("quote") or ""), str(d.get("field") or "")
    )


def _offered(d: dict) -> bool:
    cmp_ = d.get("code_compare")
    decided = isinstance(cmp_, dict) and str(cmp_.get("result") or "") in (
        "pass",
        "fail",
        "calculated",
    )
    return (
        d.get("label") in _OFFERED
        and not decided
        and not d.get("deferred")
        and isinstance(d.get("page"), int)
        and bool(str(d.get("quote") or "").strip())
        and not str(d.get("quote_unverified") or "").strip()
    )


def mark(decided: list[dict]) -> dict[str, int]:
    """Add `CONTRADICTS` to each point code finds so (once). Returns the count."""
    counts = {"contradicts": 0}
    for d in decided:
        if not _offered(d) or not contradicts(d):
            continue
        k = _note_key(d)
        note = str(d.get(k) or "")
        if CONTRADICTS in note:
            continue
        part = f"{CONTRADICTS}: the comment says the value is not stated, and its own quote on page {d['page']} gives a value for the field"
        counts["contradicts"] += 1
        d[k] = "; ".join(x for x in (note, part) if x)
    return counts
