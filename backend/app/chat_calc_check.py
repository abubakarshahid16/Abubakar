"""Arithmetic in a CHAT answer checked by code (goal 6): a fenced ```calc block of JSON the AI writes beside the sentence that uses it.

THE AI WRITES ITS CALCULATION AS DATA, CODE WORKS IT OUT AGAIN. A block holds items, each one calculation: its inputs (name, value,
unit), the operation, the result the AI states and which inputs it assumed (not taken from a source). Code recomputes every item
EXACTLY (rational numbers from the decimal digits written; no floating point in the sum) and records, per item:
  * "agree": code gets the AI's result, exactly or "rounded" (`ROUNDING_RULE`: the AI's result is code's value rounded to the
    decimals or the significant figures the AI wrote, with at least 2 significant figures);
  * "differ": "calculation does not match: code gets X" - the AI's value is kept and shown beside code's, never replaced;
  * "not_checked", with the reason: a unit code holds no exact conversion for, quantities of different kinds, gauge against
    absolute pressure, temperatures in different units added together, a temperature conversion that does not say whether it is
    a reading or a difference, a division by zero, an input with no number.
Units are converted only through the small table of EXACT definitions below (pressure, length, temperature, volume and mass flow,
power, mass, time). CASE IS PART OF A SYMBOL (mPa is not MPa, mm is not Mm, s is not S): a spelling that matches only when its case
is ignored is used only when that has one meaning. A unit with more than one meaning (hp, ton, gpm, "mw", "MPA") is never guessed:
not_checked. Units spelled the same way need no conversion, whatever they are. A temperature is converted only when the item says
"temperature": "reading" (scale and offset: 10 C is 50 F) or "difference" (scale only: a rise of 10 C is 18 F).

THE AI'S TEXT IS NEVER CHANGED. The block is rebuilt from its validated fields (any "check" the AI wrote is dropped) and the
server's result goes to the message's `visual_checks` record keyed by the SHA-256 of the rebuilt body
(`chat_visual_blocks.checked_block`), under `calc`. THE SCREEN SHOWS "Checked by code" ONLY FROM THAT RECORD. The inputs the AI did
not mark as assumed are also looked for in the passages the block names (`sources`), by the chart blocks' number check.

Honest limit: arithmetic the AI writes only in sentences, outside a ```calc block, is not checked; each block states how many of its
calculations code checked and how many it did not.

ONE INSTRUCTION FOR EVERY CHAT LANE (`PROMPT`, the same words for the connected Claude app, the Claude API and the local model), so
all engines are measured the same way. It carries no document content.

The way back: CHAT_CALC_CHECK_ENABLED=false (no lane is told about the block, and a ```calc fence stays the characters it was).
"""

from __future__ import annotations

import json
import re
from decimal import (
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    Decimal,
    InvalidOperation,
    localcontext,
)
from fractions import Fraction

from .chat_visual_blocks import _label, _sources, block_hash, check_numbers


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "chat_calc_check_enabled", True))


#: The instruction, word for word the same for every chat lane (`prompt`).
PROMPT = """

CALCULATIONS: when your answer states the result of arithmetic (a sum, a difference, a factor times a value, a ratio, a
percentage, a percent change or a unit conversion), also write a fenced block ```calc of JSON after the sentence that uses it:
{"items": [{"label": "short name", "op": "sum" | "difference" | "product" | "ratio" | "percent_of" | "percent_change" | "convert",
  "inputs": [{"name": "short name", "value": 23.5, "unit": "bar"}], "result": {"value": 35.25, "unit": "bar"},
  "assumed": ["names of the inputs you assumed, not taken from a source"]}], "sources": [1]}
- One item per calculation. A value is a plain number; a factor's unit is "". difference: the first input minus the second;
  ratio: the first over the second; percent_of: the first as a percentage of the second; percent_change: from the first to the
  second; convert: one input and the unit wanted in "result". A temperature conversion adds "temperature": "reading" (a
  temperature, such as 10 C) or "difference" (a rise or a span, such as a rise of 10 C). Write unit symbols with their exact
  capitals (kW, mm, kN). "sources": the source numbers the inputs come from ([] if none).
- Code works every item out again and marks it as matching or not; it never changes your words. Labels and names are short
  names (no sentence, no verdict). No other keys."""


def prompt() -> str:
    """The calculation instruction while CHAT_CALC_CHECK_ENABLED is on; nothing when it is off (every prompt exactly as before)."""
    return PROMPT if enabled() else ""


OPS = (
    "sum",
    "difference",
    "product",
    "ratio",
    "percent_of",
    "percent_change",
    "convert",
)
MAX_ITEMS = 20
MAX_INPUTS = 12
MAX_BODY = 20_000
UNIT_MAX = 20
_ITEM_KEYS = {"label", "op", "inputs", "result", "assumed", "temperature", "check"}
_BLOCK_KEYS = {"items", "sources", "check"}
#: A plain decimal written as a string ("23.5"); anything else is not a number here.
_DECIMAL = re.compile(r"[+-]?\d{1,30}(?:\.\d{1,30})?")
#: The fewest significant figures a result written by the AI must carry to count as a rounding of code's value.
MIN_SIGNIFICANT = 2
#: The rule, in the words the screen shows beside the count (stored with every record, so screen and server state one rule).
ROUNDING_RULE = (
    "A result matches (rounded) when it equals code's value rounded to the decimals or the significant figures the AI "
    "wrote, and has at least 2 significant figures (the trailing zeros of a whole number such as 100 do not count)."
)

# ------------------------------------------------------------------------------------------------------------------ units

_F = Fraction
_LBF = _F("0.45359237") * _F("9.80665")  # newtons, exact by definition
_INCH = _F("0.0254")
_PSI = _LBF / (_INCH * _INCH)
_US_GAL = _F("0.003785411784")  # cubic metres, exact by definition
_HOUR = _F(3600)
_DAY = _F(86400)

#: unit symbol, EXACT CASE (after `_norm`) -> (kind, factor to the kind's base unit or None when code converts nothing, pressure
#: reference or None). Exact definitions only. CASE IS PART OF A SYMBOL (mPa is not MPa, mm is not Mm, s is not S, t is not T): a
#: spelling is looked up exactly first; one that matches only when its case is ignored is used only when that has ONE meaning
#: (`_find`: "MPA", "MM" or "mw" are not checked). The symbols with no conversion are here so that clash is seen.
_UNITS: dict[str, tuple[str, Fraction | None, str | None]] = {}


def _add(
    kind: str, factor: Fraction | None, *names: str, ref: str | None = None
) -> None:
    for n in names:
        _UNITS[n] = (kind, factor, ref)


for _suffix, _ref in (("", None), ("g", "gauge"), ("a", "absolute")):
    _add("pressure", _F(1), "Pa" + _suffix, ref=_ref)
    _add("pressure", _F(1, 1000), "mPa" + _suffix, ref=_ref)
    _add("pressure", _F(1000), "kPa" + _suffix, ref=_ref)
    _add("pressure", _F(10**6), "MPa" + _suffix, ref=_ref)
    _add("pressure", _F(10**9), "GPa" + _suffix, ref=_ref)
    _add("pressure", _F(100_000), "bar" + _suffix, ref=_ref)
    _add("pressure", _F(100), "mbar" + _suffix, ref=_ref)
    _add("pressure", _PSI, "psi" + _suffix, ref=_ref)
    _add("pressure", _PSI * 1000, "ksi" + _suffix, ref=_ref)
    _add("pressure", _F("98066.5"), "kg/cm2" + _suffix, "kgf/cm2" + _suffix, ref=_ref)
_add("pressure", _F(101_325), "atm")
_add("length", _F(1, 10**6), "um", "micron", "microns")
_add("length", _F(1, 1000), "mm")
_add("length", _F(1, 100), "cm")
_add("length", _F(1), "m", "metre", "metres", "meter", "meters")
_add("length", _F(1000), "km")
_add("length", _F(10**6), "Mm")
_add("length", _INCH, "in", "inch", "inches", '"')
_add("length", _INCH * 12, "ft", "foot", "feet", "'")
_add("mass", _F(1, 10**6), "mg")
_add("mass", _F(1, 1000), "g")
_add("mass", _F(1), "kg")
_add("mass", _F(1000), "t", "tonne", "tonnes", "Mg")
_add("mass", _F("0.45359237"), "lb", "lbs", "lbm")
_add("volume flow", _F(1), "m3/s")
_add("volume flow", 1 / _HOUR, "m3/h", "m3/hr")
_add("volume flow", 1 / _DAY, "m3/d", "m3/day")
_add("volume flow", _F(1, 1000), "l/s", "L/s")
_add("volume flow", _F(1, 60_000), "l/min", "L/min")
_add("volume flow", _F(1, 3_600_000), "l/h", "L/h", "l/hr", "L/hr")
_add("volume flow", _US_GAL / 60, "usgpm")
_add("volume flow", _US_GAL * 42 / _DAY, "bbl/d", "bpd")
_add("mass flow", _F(1), "kg/s")
_add("mass flow", 1 / _HOUR, "kg/h", "kg/hr")
_add("mass flow", 1000 / _HOUR, "t/h", "t/hr")
_add("mass flow", _F("0.45359237") / _HOUR, "lb/h", "lb/hr")
_add("power", _F(1, 1000), "mW")
_add("power", _F(1), "W", "watt", "watts")
_add("power", _F(1000), "kW")
_add("power", _F(10**6), "MW")
_add("power", _F(10**9), "GW")
_add("time", _F(1), "s", "sec", "second", "seconds")
_add("time", _F(60), "min", "minute", "minutes")
_add("time", _HOUR, "h", "hr", "hrs", "hour", "hours")
_add("time", _DAY, "d", "day", "days")
_add("time", _DAY * 7, "week", "weeks")
_add("ratio", _F(1), "", "-", "x", "\u00d7", "times")
_add("ratio", _F(1, 100), "%", "percent")
# symbols code converts nothing for, held so that a spelling differing from one above only by case is seen as two meanings
_add("other", None, "S", "T", "M", "H", "D", "G", "mS", "MS")
_add("time", _F(1, 1000), "ms")  # millisecond (MS, megasiemens, is the clash)
#: The spellings of each case-folded form.
_BY_FOLD: dict[str, list[str]] = {}
for _k in _UNITS:
    _BY_FOLD.setdefault(_k.casefold(), []).append(_k)
#: Spellings with more than one meaning whatever their case: never converted.
_AMBIGUOUS = frozenset(
    {
        "hp",
        "bhp",
        "ton",
        "tons",
        "gpm",
        "gal",
        "gallon",
        "gallons",
        "cal",
        "kcal",
        "btu",
        "btu/h",
        "mil",
        "mils",
        "bbl",
        "month",
        "months",
        "year",
        "years",
        "psid",
        "bard",
    }
)
#: Temperature: (scale, offset) with kelvin = scale x (value + offset). Converted only by "convert", and only when the item says
#: whether the value is a reading (scale and offset) or a difference (scale only).
_TEMPS = {
    "K": (_F(1), _F(0)),
    "kelvin": (_F(1), _F(0)),
    "degC": (_F(1), _F("273.15")),
    "C": (_F(1), _F("273.15")),
    "celsius": (_F(1), _F("273.15")),
    "degF": (_F(5, 9), _F("459.67")),
    "F": (_F(5, 9), _F("459.67")),
    "fahrenheit": (_F(5, 9), _F("459.67")),
    "degR": (_F(5, 9), _F(0)),
    "R": (_F(5, 9), _F(0)),
    "rankine": (_F(5, 9), _F(0)),
}
TEMPERATURE_KINDS = ("reading", "difference")


def _norm(unit: str) -> str:
    """A unit's spelling with its case KEPT: no spaces or brackets; superscripts as digits; a degree sign as "deg"."""
    u = str(unit or "").strip()
    for a, b in (
        ("²", "2"),
        ("³", "3"),
        ("µ", "u"),
        ("μ", "u"),
        ("°", "deg"),
        ("º", "deg"),
        ("(", ""),
        (")", ""),
        (" ", ""),
        ("deg.", "deg"),
        ("degrees", "deg"),
        ("degree", "deg"),
    ):
        u = u.replace(a, b)
    return u


def fold(unit: str) -> str:
    """A unit's spelling with its case ignored (only to find a spelling that has one meaning; never to convert by itself)."""
    return _norm(unit).casefold()


def _find(unit: str) -> tuple[tuple[str, Fraction, str | None] | None, str]:
    """(the unit's definition, "") or (None, why code does not convert it)."""
    n = _norm(unit)
    if n in _UNITS:
        hit = _UNITS[n]
    else:
        if n.casefold() in _AMBIGUOUS:
            return (
                None,
                f"the unit {unit} has more than one meaning, so code does not convert it",
            )
        meanings = {_UNITS[k] for k in _BY_FOLD.get(n.casefold(), ())}
        if len(meanings) > 1:
            spelled = ", ".join(sorted(_BY_FOLD[n.casefold()]))
            return (
                None,
                f"the unit spelling {unit} has more than one meaning ({spelled}: case matters), so code does not convert it",
            )
        if not meanings:
            return None, f"code holds no exact conversion for the unit {unit}"
        hit = meanings.pop()
    if hit[1] is None:
        return None, f"code holds no exact conversion for the unit {unit}"
    return hit, ""


def _linear(unit: str) -> tuple[str, Fraction, str | None] | None:
    return _find(unit)[0]


def _is_ratio(unit: str) -> bool:
    got = _linear(unit)
    return got is not None and got[0] == "ratio"


class NotChecked(Exception):
    """An item code cannot work out exactly; its message is the reason, in plain words."""


def _convert(value: Fraction, unit: str, to: str) -> Fraction:
    """`value` in `unit` expressed in `to` (a linear unit: no temperature). The same spelling needs no conversion."""
    if str(unit or "").strip() == str(to or "").strip():
        return value
    (a, why_a), (b, why_b) = _find(unit), _find(to)
    if a is None or b is None:
        raise NotChecked(why_a or why_b)
    if a[0] != b[0]:
        raise NotChecked(f"{unit} and {to} measure different things")
    if a[2] != b[2]:
        raise NotChecked(
            f"{unit} and {to} differ in whether the pressure is gauge or absolute (by the atmosphere)"
        )
    return value * a[1] / b[1]


def _temperature(unit: str) -> tuple[Fraction, Fraction] | None:
    n = _norm(unit)
    if n in _TEMPS:
        return _TEMPS[n]
    meanings = {_TEMPS[k] for k in _TEMPS if k.casefold() == n.casefold()}
    return meanings.pop() if len(meanings) == 1 else None


# ------------------------------------------------------------------------------------------------------------- numbers


def _number(v) -> Fraction | None:
    """The exact value of a JSON number or a plain decimal string, from the digits written; None when it is not one."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return Fraction(v)
    if isinstance(v, float):
        try:
            return Fraction(Decimal(repr(v)))
        except (InvalidOperation, ValueError, OverflowError):
            return None
    if isinstance(v, str) and _DECIMAL.fullmatch(v.strip()):
        return Fraction(Decimal(v.strip()))
    return None


def _written(v) -> Decimal:
    """The value exactly as the AI wrote its digits (23.50 written as a string keeps its 2 decimals)."""
    return Decimal(v.strip() if isinstance(v, str) else repr(v))


def _significant(d: Decimal) -> int:
    digits = list(d.as_tuple().digits)
    while len(digits) > 1 and digits[0] == 0:
        digits.pop(0)
    return 0 if digits == [0] else len(digits)


def show(x: Fraction) -> tuple[str, bool]:
    """(text, exact): code's value as a plain decimal. Exact when it ends within 6 decimals; else rounded (to 4 decimals at or above
    1, else to 6 significant digits) and said to be rounded."""
    with localcontext() as ctx:
        ctx.prec = 60
        d = Decimal(x.numerator) / Decimal(x.denominator)
        exact = Fraction(d) == x and -d.as_tuple().exponent <= 6 if d != 0 else True
        if not exact:
            d = (
                d.quantize(Decimal("0.0001"), ROUND_HALF_UP)
                if abs(d) >= 1
                else Decimal(format(d, ".6g"))
                if d
                else d
            )
    text = (
        format(d.normalize(), "f")
        if d != d.to_integral_value()
        else format(d.to_integral_value(), "f")
    )
    return ("0" if text in ("-0", "") else text), exact


def agrees(code: Fraction, stated) -> tuple[bool, bool]:
    """(agree, rounded) by `ROUNDING_RULE`: the AI's result equals code's, or it is code's value rounded to the decimals or the
    significant figures it wrote (0.33 for 1/3, 145.04 for 145.0377...), with at least `MIN_SIGNIFICANT` significant figures
    (35.0 for 35.25 is not a rounding; 0 for 0.4 never counts)."""
    s = _number(stated)
    if s is None:
        return False, False
    if s == code:
        return True, False
    written = _written(stated)
    exponent = written.as_tuple().exponent
    # The figures that count: a whole number written without a decimal point has only its leading figures as significant
    # ("100" has 1, "3300" has 2; its trailing zeros are placeholders); otherwise every written figure counts ("100.0" has 4).
    shown = _significant(written)
    if isinstance(exponent, int) and exponent >= 0:
        shown = len(str(written.to_integral_value()).lstrip("-").rstrip("0"))
    if shown < MIN_SIGNIFICANT or code == 0:
        return False, False
    places = Decimal(1).scaleb(min(0, exponent) if isinstance(exponent, int) else 0)
    with localcontext() as ctx:
        ctx.prec = 60
        exact = Decimal(code.numerator) / Decimal(code.denominator)
        figures = Decimal(1).scaleb(exact.adjusted() - (shown - 1))
        rounded = {
            exact.quantize(q, mode)
            for q in (places, figures)
            for mode in (ROUND_HALF_UP, ROUND_HALF_EVEN)
        }
    return any(Fraction(r) == s for r in rounded), True


# ------------------------------------------------------------------------------------------------------------- one item


def _same_units(units: list[str]) -> bool:
    return len({str(u or "").strip() for u in units}) == 1


def _linear_sum(values: list[Fraction], units: list[str], to: str, op: str) -> Fraction:
    if any(_temperature(u) for u in [*units, to]):
        if not _same_units([*units, to]):
            raise NotChecked(
                "temperatures in different units are not added or subtracted by code (a temperature difference "
                "converts differently from a temperature)"
            )
        conv = values
    else:
        conv = [_convert(v, u, to) for v, u in zip(values, units, strict=True)]
    return sum(conv, Fraction(0)) if op == "sum" else conv[0] - conv[1]


def work_out(
    op: str,
    inputs: list[tuple[Fraction | None, str]],
    to: str,
    temperature: str | None = None,
) -> Fraction:
    """Code's exact result of one item in the unit `to`; NotChecked with the reason when code cannot work it out. `temperature`:
    what the AI said a temperature conversion is ("reading" or "difference"); without it a temperature is not converted."""
    if any(v is None for v, _ in inputs):
        raise NotChecked("an input has no number")
    values = [v for v, _ in inputs]
    units = [u for _, u in inputs]
    need = {
        "difference": 2,
        "ratio": 2,
        "percent_of": 2,
        "percent_change": 2,
        "convert": 1,
    }.get(op)
    if need is not None and len(inputs) != need:
        raise NotChecked(
            f"{op.replace('_', ' ')} takes {need} input{'s' if need > 1 else ''}, the AI gave {len(inputs)}"
        )
    if op in ("sum", "product") and len(inputs) < 1:
        raise NotChecked("no inputs")
    if op in ("sum", "difference"):
        return _linear_sum(values, units, to, op)
    if op == "convert":
        t_from, t_to = _temperature(units[0]), _temperature(to)
        if t_from or t_to:
            if not (t_from and t_to):
                raise NotChecked(f"{units[0]} and {to} measure different things")
            if _norm(units[0]) == _norm(to):
                return values[0]
            if temperature == "difference":  # a rise or a span: the scale only
                return values[0] * t_from[0] / t_to[0]
            if temperature == "reading":  # a temperature: the scale and the zero point
                kelvin = t_from[0] * (values[0] + t_from[1])
                return kelvin / t_to[0] - t_to[1]
            raise NotChecked(
                "a temperature conversion is checked only when the calculation says whether it is a temperature "
                "reading or a temperature difference"
            )
        return _convert(values[0], units[0], to)
    if any(_temperature(u) for u in units) or _temperature(to):
        raise NotChecked(
            "a temperature is only converted by code, never multiplied or divided (its zero point differs by unit)"
        )
    if op == "product":
        quantities = [i for i, u in enumerate(units) if not _is_ratio(u)]
        if len(quantities) > 1:
            raise NotChecked(
                "a product of two quantities with units is not checked by code"
            )
        factor = Fraction(1)
        for i, (v, u) in enumerate(inputs):
            factor *= v if i in quantities else v * _linear(u)[1]
        if quantities:
            return _convert(factor, units[quantities[0]], to)
        if not _is_ratio(to):
            raise NotChecked(f"a product of plain factors has no unit {to}")
        return factor / _linear(to)[1]
    a, b = values
    if op == "ratio" and _is_ratio(
        units[1]
    ):  # a quantity over a plain number keeps its unit
        b_plain = b * _linear(units[1])[1]
        if b_plain == 0:
            raise NotChecked("division by zero")
        return _convert(a / b_plain, units[0], to)
    b_same = _convert(
        b, units[1], units[0]
    )  # both in the first input's unit (raises when they cannot be compared)
    if op == "ratio" or op == "percent_of":
        if b_same == 0:
            raise NotChecked("division by zero")
        share = a / b_same
    else:  # percent_change: from the first to the second
        if a == 0:
            raise NotChecked("division by zero (a change from zero has no percentage)")
        share = (b_same - a) / a
    result_unit = to if str(to or "").strip() else ("%" if op != "ratio" else "")
    if not _is_ratio(result_unit):
        raise NotChecked(f"a {op.replace('_', ' ')} has no unit {to}")
    return share / _linear(result_unit)[1]


def check_item(item: dict) -> dict:
    """The server's record of one item: its state, code's value and unit, the AI's value and the reason it was not checked."""
    op = item["op"]
    result = item["result"]
    to = result["unit"]
    if not str(to or "").strip() and op in ("sum", "difference", "product", "convert"):
        units = [i["unit"] for i in item["inputs"] if not _is_ratio(i["unit"])]
        to = units[0] if units and _same_units(units) and op != "convert" else to
    if op in ("percent_of", "percent_change") and not str(to or "").strip():
        to = "%"
    stated = None if _number(result["value"]) is None else result["value"]
    out = {
        "label": item["label"],
        "op": op,
        "stated": stated,
        "stated_text": None
        if stated is None
        else (stated.strip() if isinstance(stated, str) else repr(stated)),
        "stated_unit": result["unit"],
        "code_unit": to,
        "code_value": None,
        "code_exact": None,
        "rounded": False,
        "assumed": list(item["assumed"]),
        "reason": None,
    }
    try:
        code = work_out(
            op,
            [(_number(i["value"]), i["unit"]) for i in item["inputs"]],
            to,
            item.get("temperature"),
        )
        text, exact = show(code)
    except NotChecked as why:
        return {**out, "state": "not_checked", "reason": str(why)}
    except (
        ArithmeticError
    ):  # a division by zero or a value too large to write: said, never guessed
        return {
            **out,
            "state": "not_checked",
            "reason": "code could not work this out exactly",
        }
    out.update(code_value=text, code_exact=exact)
    if out["stated"] is None:
        return {
            **out,
            "state": "not_checked",
            "reason": "the AI gave no result as a number",
        }
    try:
        same, rounded = agrees(code, result["value"])
    except ArithmeticError:
        return {
            **out,
            "state": "not_checked",
            "reason": "code could not compare the AI's result with its own",
        }
    if same:
        return {**out, "state": "agree", "rounded": rounded}
    return {
        **out,
        "state": "differ",
        "reason": f"calculation does not match: code gets {'' if exact else 'about '}{text}{' ' + to if to else ''}, the AI wrote "
        f"{result['value']}",
    }


# ------------------------------------------------------------------------------------------------------------- the block


def _short(v) -> str | None:
    return _label(v)


def _unit(v) -> str | None:
    if v is None:
        return ""
    if not isinstance(v, str) or len(v.strip()) > UNIT_MAX or "\n" in v:
        return None
    return v.strip()


def _value(v):
    """A value as written (a number, a plain decimal string, or null); anything else is kept out of the block (None marker)."""
    if v is None or (
        isinstance(v, (int, float))
        and not isinstance(v, bool)
        and _number(v) is not None
    ):
        return v
    if isinstance(v, str) and _DECIMAL.fullmatch(v.strip()):
        return v.strip()
    return _BAD


_BAD = object()


def parse_calc(raw: str) -> dict | None:
    """The block rebuilt from its validated fields (an AI-written "check" dropped); None when it is not a calc block of short names.
    A bare list is read as the items with no sources. A value that is not a number makes its item "not checked", never the block."""
    if not isinstance(raw, str) or len(raw) > MAX_BODY:
        return None
    try:
        o = json.loads(raw)
    except ValueError:
        return None
    if isinstance(o, list):
        o = {"items": o}
    if (
        not isinstance(o, dict)
        or set(o) - _BLOCK_KEYS
        or not isinstance(o.get("items"), list)
    ):
        return None
    items_raw = o["items"]
    if not 1 <= len(items_raw) <= MAX_ITEMS:
        return None
    items = []
    for it in items_raw:
        if not isinstance(it, dict) or set(it) - _ITEM_KEYS or it.get("op") not in OPS:
            return None
        label = _short(it.get("label"))
        inputs_raw, result = it.get("inputs"), it.get("result")
        if (
            label is None
            or not isinstance(inputs_raw, list)
            or not 1 <= len(inputs_raw) <= MAX_INPUTS
            or not isinstance(result, dict)
        ):
            return None
        if set(result) - {"value", "unit"}:
            return None
        inputs = []
        for i in inputs_raw:
            if not isinstance(i, dict) or set(i) - {"name", "value", "unit"}:
                return None
            name, unit, value = (
                _short(i.get("name")),
                _unit(i.get("unit")),
                _value(i.get("value")),
            )
            if name is None or unit is None:
                return None
            inputs.append(
                {"name": name, "value": None if value is _BAD else value, "unit": unit}
            )
        r_unit, r_value = _unit(result.get("unit")), _value(result.get("value"))
        if r_unit is None:
            return None
        assumed_raw = it.get("assumed") or []
        if not isinstance(assumed_raw, list) or any(
            _short(a) is None for a in assumed_raw
        ):
            return None
        names = {i["name"] for i in inputs}
        assumed = [
            a for a in dict.fromkeys(_short(a) for a in assumed_raw) if a in names
        ]
        built = {
            "label": label,
            "op": it["op"],
            "inputs": inputs,
            "result": {"value": None if r_value is _BAD else r_value, "unit": r_unit},
            "assumed": assumed,
        }
        if (
            it.get("temperature") in TEMPERATURE_KINDS
        ):  # any other value is not a declaration: the conversion is then not checked
            built["temperature"] = it["temperature"]
        items.append(built)
    srcs = _sources(o.get("sources"))
    if srcs is None:
        return None
    return {"items": items, "sources": srcs}


def counts(records: list[dict]) -> dict:
    """How many calculations, how many checked by code (agree + differ) and how many not."""
    states = [i["state"] for r in records for i in r.get("items", [])]
    return {
        "total": len(states),
        "agree": states.count("agree"),
        "differ": states.count("differ"),
        "not_checked": states.count("not_checked"),
    }


def checked_block(body: str, passages: list[dict]) -> tuple[str, dict] | None:
    """(the rebuilt ```calc block, the server's record keyed by its hash) or None when it is not a valid calc block. The record
    holds the number check of the inputs the AI did not assume (against the named passages) and `calc`: every item's state."""
    spec = parse_calc(body)
    if spec is None:
        return None
    items = [check_item(it) for it in spec["items"]]
    looked = [
        float(_number(i["value"]))
        for it in spec["items"]
        for i in it["inputs"]
        if i["name"] not in it["assumed"] and _number(i["value"]) is not None
    ]
    numbers = check_numbers(looked, spec["sources"], passages)
    canonical = json.dumps(spec, ensure_ascii=False)
    record = {
        "hash": block_hash(canonical),
        "kind": "calc",
        **numbers,
        "checked": [_clean(x) for x in numbers["checked"]],
        "missing": [_clean(x) for x in numbers["missing"]],
        "calc": {
            "items": items,
            "counts": counts([{"items": items}]),
            "rule": ROUNDING_RULE,
        },
    }
    return f"```calc\n{canonical}\n```", record


def _clean(n: float):
    return int(n) if float(n).is_integer() else n


#: What stands in for a ```calc block code could not read (its raw JSON is never shown as prose).
LEFT_OUT = "(A calculation the AI wrote could not be read, so it was left out and not checked by code. AI-made, to be checked.)"
