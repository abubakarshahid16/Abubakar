"""THE FOLDED NAME OF A LABEL OR A RULE'S SUBJECT (review of #2176). No code verdict rests on this module.

Twelfth review round, LEAD DECISION: reading a page's TEXT cannot prove which value belongs to which field (labels wrapped over two
lines, abbreviations no table holds, a second mention on another page or in a picture reading; eleven review rounds found a new
escape each time, and on a copy of 21 reviews the strictest row reading still decided 0 of 1,684 rows). So no page-text line gives
a Pass or a Fail by code, on any path (`rule_form.decide_plain`, `relative_limits.attempt`, `round2._code_compare`): each such
comparison is "calculation by code, pairing by AI, to be checked". The row reading of the earlier rounds is gone; proven verdicts
will come from stored table cells, in a later change.

What is left: `fold`, a name's folded words (case and spacing; dots, hyphens and slashes are spaces; one trailing ":", "=" or "."
dropped; a trailing bracketed unit dropped; the standard engineering abbreviations expanded word by word, `_WORD`, `_ACRONYM`), used
to read a rule's subject and the name of a relative limit's reference (`rule_form.read`, `relative_limits.parse`) and to tell that
the AI quoted the reference itself as the value (`relative_limits.names`); and `NOTE_REF`. Pure: no model, no database, no
network."""

from __future__ import annotations

import re

#: A note reference inside a cell ("(Note 3)", "Note - 2, 4") is not a figure of the value.
NOTE_REF = re.compile(
    r"\(?\s*\bnotes?\b\s*[-.:"
    + chr(0x2013)
    + r"]?\s*\d+(?:\s*(?:,|&|and)\s*\d+)*\s*\)?",
    re.IGNORECASE,
)
#: Standard engineering abbreviations, word by word (after folding: dots and hyphens are spaces) and as whole acronyms. Two names
#: of one quantity fold to EQUAL words; nothing is ever matched by containment.
_WORD = {
    "max": "maximum", "maxm": "maximum", "min": "minimum", "allow": "allowable", "allw": "allowable", "oper": "operating", "operat": "operating", "press": "pressure", "pr": "pressure", "temp": "temperature", "wkg": "working",
    "des": "design", "dsgn": "design",
}  # fmt: skip
_ACRONYM = {
    "mawp": "maximum allowable working pressure",
    "maop": "maximum allowable operating pressure",
    "mop": "maximum operating pressure",
    "mdmt": "minimum design metal temperature",
}
_UNIT_BRACKET = re.compile(r"\(\s*([^()\d]{1,12}?)\s*\)\s*$")
#: Brackets that are never a unit, whatever the unit code says ("(min)" is minutes to it): a limit word qualifies the quantity.
_NOT_A_UNIT = frozenset(
    {"min", "max", "mini", "maxi", "minimum", "maximum", "mn", "mx"}
)


def bracket_unit(text: str) -> str:
    """The unit a label's trailing bracket prints, when it may be dropped as the value's unit: "%" or a unit of two letters or more
    the app's unit code knows, never a limit word ("(min)" is a minimum here, not minutes) and never one letter ("(g)", "(a)")."""
    from app import claims

    bracket = _UNIT_BRACKET.search(str(text or ""))
    u = bracket.group(1).strip() if bracket else ""
    if u == "%":
        return u
    if len(u) < 2 or u.lower().strip(".") in _NOT_A_UNIT or not claims.is_unit(u):
        return ""
    return u


def printed_words(text: str) -> list[str]:
    """A name's printed words, lower case, before any expansion: a trailing ":", "=" or "." and a trailing bracketed unit dropped."""
    t = re.sub(r"\s*[:=.]\s*$", "", str(text or "").strip(), count=1)
    if bracket_unit(t):
        t = t[: _UNIT_BRACKET.search(t).start()]
    return [w for w in re.split(r"[\s.\-/]+", t.lower()) if w]


def fold(text: str) -> str:
    """A name's folded words (module docstring): two printed names of one quantity fold to the same words."""
    words = printed_words(text)
    out: list[str] = []
    for w in words:
        out.extend((_ACRONYM.get(w) or _WORD.get(w) or w).split())
    return " ".join(out)
