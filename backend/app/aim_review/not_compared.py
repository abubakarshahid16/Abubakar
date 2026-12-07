"""WHY CODE DID NOT COMPARE A POINT (A10, 6 Dec 2026: an audit of a live datasheet review found 0 of 139 points decided by code and
asked why, point by point).

After every other step, code records on each point it did not decide (no Pass or Fail by code, no calculation by code) ONE reason, in
the point's own code note: "not compared by code (<group>): <reason>". The groups are fixed (`GROUPS`), so the files can count and
print them per group; the reasons are code's own fixed words, never the paper's or the rule's text. Read back with `of_note`.

The reason is decided from what the point holds, in this order: code's own earlier notes (the compare path already says why it
stopped: `steps._numbers`, `code_numbers`), then the point itself (its rule source, its label, its quote, the value left open), then
the item's rule words (`code_numbers.limits`: none, one, several) against the quote's figures (`claims`). Pure: no model, no
database, no network. General: nothing here names a kind of paper, an equipment type, a standard or a field.
"""

from __future__ import annotations

import json

#: The prefix of the note (`of_note` reads it back; the files print what follows it).
PREFIX = "not compared by code"

#: The six groups a reason belongs to (key -> the words a person reads).
NO_LIMIT, VALUE, UNIT, PAIRING, NOT_TRIED, OTHER = (
    "no_limit",
    "value",
    "unit",
    "pairing",
    "not_tried",
    "other",
)
GROUPS = {
    NO_LIMIT: "no numeric limit held",
    VALUE: "the paper's value not read or blank",
    UNIT: "unit not understood or not convertible",
    PAIRING: "value and limit not matched",
    NOT_TRIED: "comparison not tried",
    OTHER: "other",
}

#: The reasons (key -> (group, words)). Code's own fixed words only.
REASONS = {
    "no_rule_book": (
        NO_LIMIT,
        "no rule book is held for this point, so there is no limit to compare with",
    ),
    "rule_no_number": (NO_LIMIT, "the held rule's words state no number"),
    "rule_figure_not_limit": (
        NO_LIMIT,
        "the held rule's figures are not a limit code can read (no minimum or maximum words, or a condition)",
    ),
    "rule_not_stored": (NO_LIMIT, "the rule's words are not stored with this point"),
    "limit_not_in_rule": (
        NO_LIMIT,
        "the limit the AI named is not in the rule's verified words",
    ),
    "no_comparison_words": (
        NO_LIMIT,
        "the rule's words give no comparison code can read",
    ),
    "left_open": (
        VALUE,
        "the paper leaves the value blank or open (by vendor, to be advised)",
    ),
    "no_quote": (VALUE, "no paper value was quoted for this point"),
    "quote_not_found": (VALUE, "the paper quote was not found on any page"),
    "quote_no_figure": (VALUE, "the quote holds no figure"),
    "value_not_in_quote": (VALUE, "the value the AI named is not printed in its quote"),
    "no_numbers": (VALUE, "a limit, but no value was read for code to compare"),
    "figure_no_unit": (UNIT, "the paper's figure has no unit code can read"),
    "units": (
        UNIT,
        "the units cannot be put on one scale (unknown unit, or gauge against absolute)",
    ),
    "several_limits": (
        PAIRING,
        "the rule states more than one limit of this quantity, so code does not choose one",
    ),
    "share_of_other": (
        PAIRING,
        "the rule's limit is a percentage of another value, which code does not pair",
    ),
    "other_quantity": (
        PAIRING,
        "the paper's figure is another quantity than the rule's limit",
    ),
    "several_values": (
        PAIRING,
        "the quote holds more than one value of the rule's quantity, so code does not choose one",
    ),
    "other_field": (PAIRING, "the paper's field does not name what the rule limits"),
    "row_unread": (
        PAIRING,
        "the paper's field label is not read whole from its own row on the page, or is printed on more than one row",
    ),
    "paper_pair": (
        PAIRING,
        "the limit is another value of the paper, chosen by the AI: an AI opinion, never a code verdict",
    ),
    "direction": (PAIRING, "the direction of the comparison is not settled"),
    "relative_no_reference": (
        PAIRING,
        "the rule's limit is relative to another value of the paper, and code read no value of it on the paper value's page",
    ),
    "relative_several": (
        PAIRING,
        "the rule's limit is relative to another value the page states on more than one row",
    ),
    "relative_same_value": (
        PAIRING,
        "the paper value is the rule's reference value itself",
    ),
    "relative_condition": (
        NO_LIMIT,
        "the rule's relative limit holds a condition or another figure code does not decide",
    ),
    "relative_unnamed": (
        NO_LIMIT,
        "the rule's relative limit does not name the value it is relative to",
    ),
    "relative_below": (
        NO_LIMIT,
        "the rule's relative limit is a margin below another value, whose words code does not read one way",
    ),
    "relative_ambiguous": (
        NO_LIMIT,
        "the rule's relative limit gives a percentage and an amount without saying which one counts",
    ),
    "rule_condition": (
        NO_LIMIT,
        "the held rule's words hold a condition, so code does not decide whether the limit applies",
    ),
    "rule_not_plain": (
        OTHER,
        "the held rule's words are not in the plain form code decides on (the subject, shall or must, one comparison, the "
        "limit, the sentence's end)",
    ),
    "rule_head_word": (
        NO_LIMIT,
        "the held rule only says what the quantity shall be, and a limit word in its name (minimum, maximum) is not a direction",
    ),
    "does_not_apply": (NOT_TRIED, "the point was judged not to apply"),
    "not_judged": (NOT_TRIED, "the point was not judged"),
    "approximate": (
        OTHER,
        "a figure is approximate, a range or a bound code does not decide",
    ),
    "undecided": (
        OTHER,
        "code read one value and one limit but reached no Pass or Fail",
    ),
}

#: Code's earlier notes (a part of the code note starting with these words) -> the reason. The first that matches wins.
_FROM_NOTES = (
    ("not_judged", "not_judged"),
    (
        "the rule's limit is relative to another value of the paper, and code read no value",
        "relative_no_reference",
    ),
    (
        "the rule's limit is relative to another value of the paper, and the page states",
        "relative_several",
    ),
    ("the paper value is the rule's reference value itself", "relative_same_value"),
    ("the rule's relative limit holds a condition", "relative_condition"),
    ("the rule's relative limit does not name", "relative_unnamed"),
    ("the rule's relative limit is a margin below", "relative_below"),
    (
        "the rule's relative limit gives a percentage and an amount",
        "relative_ambiguous",
    ),
    ("the rule's words hold a condition word", "rule_condition"),
    ("the rule's words are not in the plain form", "rule_not_plain"),
    ("the rule only says what the quantity shall be", "rule_head_word"),
    ("the paper value is not in the verified quote", "value_not_in_quote"),
    ("the rule value is not in the rule's verified words", "limit_not_in_rule"),
    ("the rule's verified words give no comparison", "no_comparison_words"),
    ("the direction of this comparison is not settled", "direction"),
    ("the AI chose which paper value is the limit", "paper_pair"),
    ("code read a value of the rule's quantity, but its row on the page", "row_unread"),
    (
        "code read a value of the rule's quantity, but the paper's field label",
        "other_field",
    ),
    ("a limit with no numbers for code to compare", "no_numbers"),
    ("paper quote not found by code", "quote_not_found"),
    ("no paper quote for a verdict", "no_quote"),
)
#: Words of a "code could not compare: <why>" note -> the reason (`code_numbers` and `verify.compare` say why).
_CANNOT = (
    ("more than one limit", "several_limits"),
    ("plain numbers with no unit", "figure_no_unit"),
    ("unit words", "units"),
    ("gauge or absolute", "units"),
    ("gauge", "units"),
    ("unit", "units"),
    ("approximate", "approximate"),
    ("range", "approximate"),
    ("bound", "approximate"),
    ("negate", "approximate"),
)
_HELD = "held standard"
#: Group words -> group key (`of_note` gives the words).
GROUP_KEY = {words: key for key, words in GROUPS.items()}


def _note(line: dict) -> str:
    value = line.get("code") if "code" in line else line.get("code_note")
    return str(value or "")


def _compare(line: dict):
    cmp_ = line.get("code_compare", line.get("code_compare_json"))
    if isinstance(cmp_, str):
        try:
            cmp_ = json.loads(cmp_)
        except ValueError:
            return None
    return cmp_ if isinstance(cmp_, dict) else None


def _numbers(line: dict):
    nums = line.get("numbers", line.get("numbers_json"))
    if isinstance(nums, str):
        try:
            nums = json.loads(nums)
        except ValueError:
            return None
    return nums if isinstance(nums, dict) else None


def decided_by_code(line: dict) -> bool:
    """Did code decide this point: a Pass or Fail by code as a person sees it (`aim_review_store.shown_label`: code compared a value
    with a held rule's limit and the label agrees), or a calculation it stated (`relations`)?"""
    from app import aim_review_store as ST

    cmp_ = _compare(line)
    if cmp_ and str(cmp_.get("result") or "").casefold() == "calculated":
        return True
    shown = ST.shown_label(
        str(line.get("label") or ""), cmp_, bool(line.get("deferred")), _note(line)
    )
    return shown in (ST.PASS_BY_CODE, ST.FAIL_BY_CODE)


def reason(line: dict, item: dict | None) -> str | None:
    """The key of `REASONS` why code did not decide this point, or None when it did (`decided_by_code`). `item` is the checklist item
    the point was judged against (its `rule_quote`), or None when it is not known."""
    if decided_by_code(line):
        return None
    note = _note(line)
    parts = [p.strip() for p in note.split(";") if p.strip()]
    for start, key in _FROM_NOTES:
        if any(p.startswith(start) for p in parts):
            return key
    for p in parts:
        if p.startswith("code could not compare"):
            why = p.split(":", 1)[-1].casefold()
            return next((k for words, k in _CANNOT if words in why), "undecided")
    if line.get("label") == "Does not apply":
        return "does_not_apply"
    if str(line.get("source") or "") not in (_HELD, "contract requirement"):
        return "no_rule_book"
    if line.get("deferred") or (_numbers(line) or {}).get("deferred"):
        return "left_open"
    quote = str(line.get("quote") or "")
    if not quote:
        return "quote_not_found" if line.get("quote_unverified") else "no_quote"
    if item is None:
        return "rule_not_stored"
    return _from_rule(str(item.get("rule_quote") or ""), quote)


def _from_rule(rule_quote: str, quote: str) -> str:
    """The reason read from the rule's words and the quote's figures (`code_numbers.limits`, `claims`)."""
    from app import claims, numparse

    from . import code_numbers as CN

    found = CN.limits(rule_quote)
    if not found:
        if not [n for n in numparse.find_numbers(rule_quote) if n.value is not None]:
            return "rule_no_number"
        return "rule_figure_not_limit"
    if len(found) > 1:
        return "several_limits"
    limit = found[0]
    figures = claims.extract_measurements(quote)
    same = [
        m
        for m in figures
        if m.raw_unit and claims.same_quantity(m.raw_unit, limit.raw_unit)
    ]
    if len(same) > 1:
        return "several_values"
    if len(same) == 1:
        return "undecided"
    if claims.unit_dimension(limit.raw_unit or "") == "percent" and figures:
        return _relative(rule_quote) or "share_of_other"
    if any(m.raw_unit for m in figures):
        return "other_quantity"
    if [n for n in numparse.find_numbers(quote) if n.value is not None]:
        return "figure_no_unit"
    return "quote_no_figure"


#: `relative_limits.parse`'s reason -> the reason key (a relative limit code does not read as one).
_RELATIVE = {
    "CONDITION": "relative_condition",
    "UNNAMED": "relative_unnamed",
    "AMBIGUOUS": "relative_ambiguous",
    "BELOW": "relative_below",
}


def _relative(rule_quote: str) -> str | None:
    """The reason key when the rule's percentage is a relative limit code does not read as one (a condition, no reference named, an
    amount not chosen: `relative_limits.parse`); None otherwise. Behind A10's switch."""
    from . import relative_limits as RLIM
    from .updates import numeric_checks

    if not numeric_checks():
        return None
    from . import rule_form as RF

    got = RLIM.parse(rule_quote)
    if got == RF.CONDITION:
        return "rule_condition"
    if got == RF.NOT_PLAIN:
        return "rule_not_plain"
    return next(
        (k for name, k in _RELATIVE.items() if got == getattr(RLIM, name)), None
    )


def note_of(key: str) -> str:
    """The code-note part for a reason: "not compared by code (<group>): <reason>"."""
    group, words = REASONS[key]
    return f"{PREFIX} ({GROUPS[group]}): {words}"


def of_note(code_note) -> tuple[str, str] | None:
    """(group words, reason words) of a point's code note, or None when it has no such part (code decided it, or an older review)."""
    for part in str(code_note or "").split(";"):
        part = part.strip()
        if part.startswith(PREFIX + " (") and "): " in part:
            head, words = part[len(PREFIX) + 2 :].split("): ", 1)
            return head, words
    return None


def mark(decided: list[dict], items: dict[str, dict]) -> dict[str, int]:
    """Add the reason note to every point code did not decide (once: a point that already carries one is left). `items` is the
    run's checklist items by id. Returns the count per group (for the run's record). Pure on the lines given. A line whose note is
    its whole content (not judged, not on any page, rule book not cited: `verify._whole_notes`) is counted but never extended: its
    one note already says why, and other steps read it whole (the second chance for items not judged)."""
    from .verify import _whole_notes

    whole = _whole_notes()
    counts: dict[str, int] = {}
    for d in decided:
        if of_note(_note(d)) is not None:
            continue
        key = reason(d, items.get(str(d.get("item_id") or "")))
        if key is None:
            continue
        group = REASONS[key][0]
        counts[group] = counts.get(group, 0) + 1
        field = "code" if "code" in d or "code_note" not in d else "code_note"
        if str(d.get(field) or "") in whole:
            continue
        d[field] = "; ".join(x for x in (str(d.get(field) or ""), note_of(key)) if x)
    return counts
