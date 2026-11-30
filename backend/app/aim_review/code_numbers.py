"""Code reads the numbers a judge did not hand over (26 Nov 2026, the local model's first valve run: 58 of 61 points were
"Question", numbers were given on 5 and none was compared, so no stated value that breaks a rule was found).

ONLY WHEN IT IS UNAMBIGUOUS: the item's rule quote states exactly ONE limit with a comparator ("not less than 3 mm" -> >= 3 mm),
and the judge's own quote (verified on its page by code) holds exactly ONE value of the same quantity. Then code builds the
numbers and the method's one comparison (`steps._numbers`) decides, as it does for numbers a judge gives; a quote with two
values of that quantity, or a rule with two limits, is left to the judge (code never chooses a pairing). Read with the app's
one reader (`claims`, `numparse`); no number parser here. Used on the local model only (`steps._compare`), until it is scored
on Claude. `several_limits` is the same "one limit" question asked of every compare of the general review (`verify`)."""

from __future__ import annotations

NOTE = "numbers read by code from the paper quote and the rule (one value each, the same quantity)"
_OPS = {
    "min": ">=",
    "max": "<=",
    ">=": ">=",
    "<=": "<=",
    "<": "<",
    ">": ">",
    "==": "==",
    "!=": "!=",
}


SEVERAL_LIMITS = "the rule's verified words hold more than one limit of this quantity; code does not pass or fail from one of them"


def limits(rule_quote: str) -> list:
    """Every limit the rule quote states with a comparator before its number ("not less than 3 mm"), read by `claims`."""
    from app import claims

    return [
        m
        for m in claims.extract_measurements(rule_quote or "")
        if _OPS.get(m.comparator or "")
    ]


def several_limits(rule_quote: str, rule: dict) -> bool:
    """Does the rule quote state more than one limit of the quantity of `rule` (the limit code read, `verify.quoted_value`)?
    "maximum 20 bar and minimum 10 bar", "20 bar or less and 10 bar or more", or two maxima: then a comparison with one of them
    proves nothing (code never chooses which). Every number of the quote is read as `verify.quoted_value` reads it (its operator
    before or after it); a limit of the same quantity counts (a bare number when the limit has no unit); the same limit written
    twice in two units of one quantity counts once."""
    from app import claims, numparse

    from .verify import CONVERTED_WITHIN, quoted_value

    unit, seen = str(rule.get("unit") or ""), []
    for n in numparse.find_numbers(rule_quote or ""):
        got = quoted_value(n.value, rule_quote)
        if not got or not got["op"]:
            continue
        if unit and not claims.same_quantity(got["unit"], unit):
            continue
        if not unit and got["unit"]:
            continue
        norm = (
            claims.normalise(got["value"], got["unit"]).normalized_value
            if unit
            else None
        )
        size = norm if norm is not None else numparse.parse_value(got["value"])
        if size is None:
            continue
        same = any(
            op == got["op"]
            and abs(v - size) <= CONVERTED_WITHIN * max(abs(size), 1e-12)
            for op, v in seen
        )
        if not same:
            seen.append((got["op"], size))
    return len(seen) > 1


def numbers(rule_quote: str, quote: str) -> dict | None:
    """The judge's "numbers" object built by code, or None when the rule's limit or the paper's value is not single."""
    from app import claims

    found = limits(rule_quote)
    if len(found) != 1 or not found[0].raw_unit:
        return None
    limit = found[0]
    values = [
        m
        for m in claims.extract_measurements(quote or "")
        if m.raw_unit and claims.same_quantity(m.raw_unit, limit.raw_unit)
    ]
    if len(values) != 1:
        return None
    v = values[0]
    return {
        "paper_value": v.raw_value,
        "paper_unit": v.raw_unit,
        "operator": _OPS[limit.comparator],
        "rule_value": limit.raw_value,
        "rule_unit": limit.raw_unit,
    }


def decided(
    it: dict,
    label: str,
    quote: str,
    notes: list[str],
    paper,
    deferred: bool,
    compare,
    nums=None,
) -> tuple | None:
    """(label, code's comparison) when code read the numbers itself and the method's comparison (`compare`, `steps._compare`)
    reached Pass or Fail on them; None otherwise (the AI's label stands, as before). Local model only, a held rule, a quote."""
    from .budget import is_local

    if (
        nums
        or not is_local()
        or it.get("source") != "held standard"
        or not quote
        or deferred
    ):
        return None
    found = numbers(str(it.get("rule_quote") or ""), quote)
    if not found:
        return None
    tried: list[str] = []
    new, cmp_ = compare(it, label, found, quote, tried, paper, deferred)
    if not (isinstance(cmp_, dict) and cmp_.get("result") in ("pass", "fail")):
        return None
    notes.extend([*tried, NOTE])
    return new, cmp_
