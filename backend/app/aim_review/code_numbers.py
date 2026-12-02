"""Code reads the numbers a judge did not hand over (26 Nov 2026, the local model's first valve run: 58 of 61 points were
"Question", numbers were given on 5 and none was compared, so no stated value that breaks a rule was found).

ONLY WHEN IT IS UNAMBIGUOUS: the item's rule quote states exactly ONE limit with a comparator ("not less than 3 mm" -> >= 3 mm),
and the judge's own quote (verified on its page by code) holds exactly ONE value of the same quantity. Then code builds the
numbers and the method's one comparison (`steps._numbers`) decides, as it does for numbers a judge gives; a quote with two
values of that quantity, or a rule with two limits, is left to the judge (code never chooses a pairing). Read with the app's
one reader (`claims`, `numparse`); no number parser here. Used on every engine since 2 Dec 2026 (owner fault: "datasheet
reviews: 0 compared by code"; it was the local model only), behind its way-back switch (`reads_more`). `several_limits` is the
same "one limit" question asked of every compare of the general review (`verify`).

Also here (2 Dec 2026): a rule figure completing a requirement headed by a limit word takes that operator (`requirement_op`: "The
minimum orifice diameter shall be 3.2 mm"), and a field's value printed right after its quoted label on the page line is read as
its table cell (`beside_label`). Both read only the verified quotes and the page's own text; nothing comes from the model."""

from __future__ import annotations

import re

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


def reads_more() -> bool:
    """The way-back switch of the datasheet comparisons (owner, 2 Dec 2026: "numbers in datasheet tables must be compared by
    code where the rule has a limit"): code reads the numbers a judge did not hand over on EVERY engine, not only the local
    model, and a rule figure takes the operator of the requirement it completes (`requirement_op`). Off: as before.
    Env: AIM_CODE_READS_NUMBERS_ENABLED."""
    from app.config import settings

    return bool(getattr(settings, "aim_code_reads_numbers_enabled", True))


#: The code note of a value code read right after the quoted label (`beside_label`).
BESIDE = "the value printed right after the quoted label on the page, read by code"


def limit_at_stake(it: dict, nums) -> bool:
    """Is a held rule's number at stake, so code may read a field's value beside its quoted label (`reads_more`): the judge
    gave numbers, or the rule's verified words state a limit (`limits`)."""
    if not reads_more() or it.get("source") != "held standard":
        return False
    return bool(nums) or bool(limits(str(it.get("rule_quote") or "")))


def cell_quote(
    it: dict, nums, quote: str, page_text: str | None, deferred: bool, notes: list[str]
) -> str:
    """The verified quote, or, when a held rule's number is at stake (`limit_at_stake`) and the judge quoted a field's label only,
    the label with the value printed right after it on its page line (`beside_label`; the note `BESIDE` says so). A quote on
    no page (`page_text` None) or a value left open: the quote unchanged."""
    if page_text is None or deferred or not limit_at_stake(it, nums):
        return quote
    beside = beside_label(quote, {0: page_text}, (nums or {}).get("paper_value"))
    if not beside:
        return quote
    notes.append(BESIDE)
    return beside


def limits(rule_quote: str) -> list:
    """Every limit the rule quote states with a comparator before its number ("not less than 3 mm"), read by `claims`; with
    `reads_more`, also a figure that completes a requirement headed by a limit word ("The minimum X shall be 3 mm")."""
    from dataclasses import replace

    from app import claims

    from .verify import _span

    out = []
    for m in claims.extract_measurements(rule_quote or ""):
        if _OPS.get(m.comparator or ""):
            out.append(m)
            continue
        span = (
            _span(rule_quote, m.raw_value, m.raw_unit or "") if reads_more() else None
        )
        op = requirement_op(rule_quote, span[0]) if span else None
        if op:
            out.append(replace(m, comparator=op))
    return out


def several_limits(rule_quote: str, rule: dict) -> bool:
    """Does the rule quote state more than one limit of the quantity of `rule` (the limit code read, `verify.quoted_value`)?
    "maximum 20 bar and minimum 10 bar", "20 bar or less and 10 bar or more", or two maxima: then a comparison with one of them
    proves nothing (code never chooses which). Every number of the quote is read as `verify.quoted_value` reads it (its operator
    before or after it). A limit of the same quantity counts, and so does a BARE number with its own operator ("minimum 10 and
    maximum 20 bar": the 10 shares the unit written once); a number in a unit of another quantity does not ("at a temperature of
    minimum 10 degC"). The same limit written twice in two units of one quantity counts once."""
    from app import claims, numparse

    from .verify import CONVERTED_WITHIN, quoted_value

    unit, seen = str(rule.get("unit") or ""), []
    for n in numparse.find_numbers(rule_quote or ""):
        got = quoted_value(n.value, rule_quote)
        if not got or not got["op"]:
            continue
        if got["unit"] and not (unit and claims.same_quantity(got["unit"], unit)):
            continue
        norm = (
            claims.normalise(got["value"], got["unit"]).normalized_value
            if got["unit"]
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
        (m.raw_value, m.raw_unit)
        for m in claims.extract_measurements(quote or "")
        if m.raw_unit and claims.same_quantity(m.raw_unit, limit.raw_unit)
    ]
    if not values and reads_more():
        values = _label_valued(quote, limit.raw_unit)
    if len(values) != 1:
        return None
    value, unit = values[0]
    return {
        "paper_value": value,
        "paper_unit": unit,
        "operator": _OPS[limit.comparator],
        "rule_value": limit.raw_value,
        "rule_unit": limit.raw_unit,
    }


def _label_valued(quote: str, unit: str) -> list[tuple[str, str]]:
    """The quote's ONE number when it holds exactly one and the field's label gives it a unit of the limit's quantity ("Set
    pressure (barg) : 12", read by `verify.quoted_value`); else []."""
    from app import claims, numparse

    from .verify import quoted_value

    nums = [n for n in numparse.find_numbers(quote or "") if n.value is not None]
    if len(nums) != 1:
        return []
    got = quoted_value(nums[0].value, quote)
    if not got or not got["unit"] or not claims.same_quantity(got["unit"], unit):
        return []
    return [(got["value"], got["unit"])]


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
    reached Pass or Fail on them; None otherwise (the AI's label stands, as before). The local model, or every engine with
    `reads_more`; a held rule, a quote."""
    from .budget import is_local

    if (
        nums
        or not (is_local() or reads_more())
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


# ------------------------------------------------------------------ the one sound comparison of two quoted figures

APPROXIMATE = "the figure is written as approximate (approx., about, nominal, typical, ~); code does not compare a value the quote does not state"
UNIT_WORDS = "the figures are written in unit words code does not know, not the same on both sides; no conversion is guessed"
RULE_NOT_EXACT = "the limit is written as approximate or as one end of a range; code does not compare against it"
NEGATION = "the paper's words negate the figure in a way code does not fully read; code does not compare it"
RANGE_UNITS = "the figure is one end of a range whose ends are written in different units; code does not compare it"
BOUND_AND_RANGE = (
    "the paper states a range together with a bound; code does not compare it"
)
_UPPER, _LOWER = ("<=", "<"), (">=", ">")


#: Why two bare numbers of the paper are not compared (`steps._paper_numbers`).
PLAIN_PAIR = "both paper values are plain numbers with no unit: code cannot tell that they measure the same thing"


def plain_pair(paper: dict, limit: dict) -> dict | None:
    """PAPER vs PAPER only: two figures with no unit and no unit word on either side. The AI paired them and code cannot tell
    that they measure the same thing (1 Dec 2026: a count set against a different figure "passed" and a real finding was held
    back): "cannot" (the line stays a Question with the AI's words). None: compare as usual."""
    from .verify import _cannot

    bare = not any(
        str(x.get(k) or "").strip() for x in (paper, limit) for k in ("unit", "word")
    )
    return _cannot(PLAIN_PAIR) if bare else None


def compare_quoted(paper: dict, rule: dict, rule_quote: str = "") -> dict:
    """Code's comparison of the figure read from a verified paper quote with a limit (the held rule's, or a paper value the AI
    chose as the limit), both read by `verify.quoted_value`: Pass or Fail ONLY when it is sound whatever the true value is, else
    "cannot" (a Question). "cannot": either figure written as approximate (approx., about, nominal, typical, ~, +/-); the limit
    one end of a range; two figures in unit words code does not know and not the same on both sides, after OR before the number
    ("30 HRB", "HRB: 30" against "22 HRC", "HRC max 22"; the same word on both sides is compared as written); a rule quote with
    more than one limit of that quantity (`several_limits`). A paper RANGE ("10-30 bar") is decided only when both ends give
    the same answer (`_range`); a paper BOUND ("> 20 bar", "above 15 bar", "up to 25 bar", "15 bar+", "max 30 bar") only when
    every value it allows gives the same answer (`_bounded`); a negated bound word is read flipped ("not below 15" is >= 15),
    and a negation code does not fully read is "cannot" (`verify._bound`). A field NAME holding "max" ("Max working pressure 30 bar") is a
    stated value, compared as written: the comparator words must stand right before (or right after) the number."""
    from .verify import UNREAD_NEGATION, _cannot, compare

    if paper.get("approx"):
        return _cannot(APPROXIMATE)
    if rule.get("approx") or rule.get("range"):
        return _cannot(RULE_NOT_EXACT)
    words = {str(x.get("word") or "").casefold() for x in (paper, rule)}
    if not paper["unit"] and not rule["unit"] and len(words) > 1:
        return _cannot(UNIT_WORDS)
    if rule_quote and several_limits(rule_quote, rule):
        return _cannot(SEVERAL_LIMITS)
    if paper.get("bound") == UNREAD_NEGATION:
        return _cannot(NEGATION)
    if UNREAD_NEGATION in (paper.get("range"), rule.get("range")):
        return _cannot(RANGE_UNITS)
    pop = paper.get("op") or paper.get("bound")
    if paper.get("range"):
        return _range(paper, rule) if pop is None else _cannot(BOUND_AND_RANGE)
    if pop in _UPPER + _LOWER:
        return _bounded({**paper, "op": pop}, rule)
    return compare(
        paper["value"], paper["unit"], rule["op"], rule["value"], rule["unit"]
    )


def _range(paper: dict, rule: dict) -> dict:
    """A paper figure that is one end of a range in its quote ("10-30 bar", "10 to 30 bar"): Pass when BOTH ends are within the
    limit, Fail when both break it, else "cannot" (the true value may be on either side)."""
    from app import numparse

    from .verify import _cannot, compare

    ends = sorted(
        [paper["value"], paper["range"]], key=lambda v: numparse.parse_value(v) or 0.0
    )
    got = [
        compare(v, paper["unit"], rule["op"], rule["value"], rule["unit"]) for v in ends
    ]
    results = {g["result"] for g in got}
    shown = f"{ends[0]} to {ends[1]} {paper['unit']}".strip()
    if len(results) != 1 or "cannot" in results:
        return _cannot(
            f"the paper states a range ({shown}); its ends do not give one answer against the limit"
        )
    said = "within" if got[0]["result"] == "pass" else "outside"
    return {
        **got[0],
        "why": f"the paper states a range ({shown}): both ends are {said} the limit ({got[0]['why']}; {got[1]['why']})",
        "paper_range": ends,
    }


def decide_quoted(
    nums: dict, paper: dict, rule: dict, rule_quote: str, notes: list[str]
) -> tuple[str, dict]:
    """The label of a held item's numbers once code read the paper figure and the rule's limit from the verified quotes
    (`steps._numbers`): code compares (`compare_quoted`) and its result decides; "cannot" is a Question, its reason in the
    code note. (label, comparison)."""
    told = tuple(
        str(nums.get(k) or "") for k in ("paper_unit", "operator", "rule_unit")
    )
    if told != (paper["unit"], rule["op"], rule["unit"]):
        notes.append(
            "units and operator read from the quotes, not from the AI's answer"
        )
    code_cmp = compare_quoted(paper, rule, rule_quote)
    code_cmp.update(read_from="verified quotes", op=rule["op"])
    done = code_cmp["result"] != "cannot"
    notes.append(
        f"code {'compared' if done else 'could not compare'}: {code_cmp['why']}"
    )
    label = {"pass": "Met", "fail": "Not met"}.get(code_cmp["result"], "Question")
    return label, code_cmp


def _bounded(paper: dict, rule: dict) -> dict:
    """A paper figure stated as a bound ("< 10 bar", "above 15 bar", "max 30 bar"): the paper allows a whole range of values.
    Pass when EVERY value it allows is within the rule's limit (bound and limit the same way: "< 10" within "at most 20"); Fail
    when NONE is (opposite ways: "> 20" against "at most 20"); else "cannot". Code's one comparison (`verify.compare`) decides
    each, at the bound, with the operator that makes the boundary exact."""
    from .verify import _cannot, compare

    pop, rop = paper["op"], rule["op"]
    if rop not in _UPPER + _LOWER:
        return _cannot(
            f"the paper states a bound ({pop}) and the rule an exact value; code does not compare them"
        )
    up = pop in _UPPER
    if up == (
        rop in _UPPER
    ):  # pass only when the paper's whole range is inside the rule's
        strict = pop in ("<=", ">=") and rop in ("<", ">")
        op = ("<" if up else ">") if strict else ("<=" if up else ">=")
        proves = "pass"
    else:  # fail only when the paper's range and the rule's do not meet at all
        closed = pop in ("<=", ">=") and rop in ("<=", ">=")
        op = ("<" if up else ">") if closed else ("<=" if up else ">=")
        proves = "fail"
    got = compare(paper["value"], paper["unit"], op, rule["value"], rule["unit"])
    if got["result"] == "cannot":
        return got
    stated = f"{pop} {paper['value']} {paper['unit']}".strip()
    limit = f"{rop} {rule['value']} {rule['unit']}".strip()
    if got["result"] != "pass":
        return _cannot(
            f"the paper states only a bound ({stated}): it allows values on both sides of the rule's {limit}"
        )
    said = "within" if proves == "pass" else "outside"
    return {
        **got,
        "result": proves,
        "why": f"the paper states a bound ({stated}): every value it allows is {said} the rule's {limit} "
        f"(at the bound, {got['why']})",
        "paper_op": pop,
    }


# ------------------------------------------------------------------ a rule's requirement words and a table cell

#: A REQUIREMENT whose subject is headed by a limit word, the figure being what the subject "shall be": "The minimum orifice
#: diameter shall be 3.2 mm", "7.1.2.3 The maximum C.A. shall be 3.2 mm" (the clause number may lead). The limit word must open
#: the sentence's subject and at most three words without a figure stand between "shall be" and the number, so a condition ("for
#: set pressures below 50 psig, ...") or a second figure is never read this way. "shall be limited to [a] <few words> [of]" is a
#: maximum ("shall be limited to a rating of 225 kW").
_HEAD_LIMIT = re.compile(
    r"^\W*(?:\d+(?:\.\d+)*\s+)?(?:the\s+)?(?P<w>minimum|maximum|min\.|max\.)\s+(?:[^\s;:]+\s+){1,6}?"
    r"(?:shall|must)\s+be\s+(?:[^\s\d;:]+\s+){0,3}$",
    re.IGNORECASE,
)
_LIMITED_TO = re.compile(
    r"(?:shall|must)\s+be\s+limited\s+to\s+(?:[^\s\d;:]+\s+){0,4}$", re.IGNORECASE
)
_SENTENCE_END = re.compile(r"(?<=[.;!?])\s+(?=[A-Z0-9])")


def requirement_op(quote: str, start: int) -> str | None:
    """The operator of a figure at `start` that is the complement of a requirement whose subject a limit word heads, or of
    "shall be limited to" (`_HEAD_LIMIT`, `_LIMITED_TO`), read in the figure's own sentence; None otherwise."""
    sentence = _SENTENCE_END.split(str(quote or "")[:start])[-1]
    head = _HEAD_LIMIT.search(sentence)
    if head:
        return ">=" if head.group("w").lower().startswith("min") else "<="
    return "<=" if _LIMITED_TO.search(sentence) else None


#: A table cell in reading order: after a field's label, only separators (spaces, ":", "=", underscores) then ONE figure and its
#: unit ("External design temperature :      149      °C"). Anything else between them (a word, another figure) reads nothing.
_BESIDE = re.compile(
    r"^[ \t:=_]*(?P<fig>[-+]?\d+(?:[.,]\d+)?)[ \t_]*(?P<unit>[A-Za-z"
    + chr(0xB0)
    + chr(0xB5)
    + r"%][\w/"
    + chr(0xB0)
    + r"%]*)"
)


def beside_label(quote: str, pages: dict[int, str], value=None) -> str:
    """A field's VALUE printed right after its verified label on the same line of the page (a form or table read in visual
    order), when the judge quoted the label only: the label and the value as one quote, spacing collapsed ("External design
    temperature : 149 °C"), else "". Only when the quote itself holds no figure with a unit, the quote stands word for word on a
    page, the first thing after it on that line is one figure with a unit the app's unit code reads, and (when the judge named
    one) that figure is the judge's value. The quote and the value are both the page's own text: nothing is taken from the model."""
    from app import claims, numparse

    if not quote or any(m.raw_unit for m in claims.extract_measurements(quote)):
        return ""
    for text in pages.values():
        at = (text or "").find(quote)
        if at < 0:
            continue
        line = text[at + len(quote) :].split("\n", 1)[0]
        m = _BESIDE.match(line)
        if not m:
            return ""
        figure = f"{m.group('fig')} {m.group('unit')}"
        if not claims.extract_measurements(figure):
            return ""
        wanted = numparse.parse_value(str(value)) if value is not None else None
        if value is not None and wanted != numparse.parse_value(m.group("fig")):
            return ""
        return " ".join(f"{quote} {figure}".split())
    return ""


def with_requirement_op(rule_quote: str, rule: dict | None) -> dict | None:
    """A RULE figure (`quoted_value`) that has no operator of its own, with the operator of the requirement it completes
    (`requirement_op`); only a figure with a unit the app's unit code reads, never a bare number. Anything else unchanged."""
    if not rule or rule.get("op") or not rule.get("unit"):
        return rule
    from .verify import _span

    span = _span(rule_quote, rule["value"], rule["unit"])
    op = requirement_op(rule_quote, span[0]) if span else None
    return {**rule, "op": op, "op_from": "the requirement's own words"} if op else rule
