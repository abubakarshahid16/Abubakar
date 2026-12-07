"""THE CALCULATOR OF THE FIGURES A PAPER DERIVES (`derived`): a small fixed expression form, computed by code with units, never eval.

The AI pairs (which stated figures a derived figure is made from, and how); code calculates. This module is the calculation only:

  * `parse(expression, names)`: the fixed form, read by a hand-written tokenizer and recursive-descent parser (no `eval`, no
    `exec`, no `compile`, no attribute or call of anything but the two names below). Allowed: the input ids, plain decimal numbers,
    `pi`, `+ - * / ^ ( ) ,`, `sqrt(x)` and `days(end, start)`; a power is a whole number 1 to 4. At most `MAX_CHARS` characters,
    `MAX_TOKENS` tokens and `MAX_DEPTH` nesting. Anything else raises `Refused` with a plain reason.
  * `unit_of(raw)`: a unit as the app's unit code reads it (`claims.normalise`: its table and its conversions), given dimensions;
    a unit the table does not hold is read as a product of units it does ("m2" = m x m), else as an opaque unit that only meets
    the very same unit (a currency, "pcs"): never a guessed conversion.
  * `evaluate(tree, values)`: interval arithmetic in SI with dimensions. Each input carries the rounding of its printed figure
    (half a unit of its last printed digit; a whole number with no unit is a count, exact). `days(end, start)` gives the calendar
    days between two dates, counted both ways (end - start, and one more counting both days).
  * `agrees(a, b)`: two intervals meet. The caller (`derived.check`) says "agrees" only when the value computed from the PRINTED
    inputs falls inside the stated figure's own rounding; a match that needs the inputs' rounding is not an agreement.
  * `hundredfold(tree)`: the expression multiplies by a literal 100 (a percentage written as share / base * 100), decided from
    the expression's structure, never from which reading agrees.
  * Unit letter case is read case-sensitively (`case_unsure`): "Mm3", "Nm3" or "Ms" are never read as mm3, nm3 or ms.

Numbers are read only by `numparse` (CLAUDE.md: no second number reader); units only through `claims`. No model, no network, no
write, no document text logged.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

MAX_CHARS, MAX_TOKENS, MAX_DEPTH = 200, 80, 12
#: The powers code takes (a whole number): an area from a diameter, a volume from a length.
POWERS = (1, 2, 3, 4)
#: A tiny relative margin for floating point only (never a tolerance on the paper's figures).
FLOAT_MARGIN = 1e-9
#: The SI factor and the dimensions of each CANONICAL unit of the app's unit table (`claims._UNIT_TABLE`), so that two figures of
#: different quantities can be multiplied (L length, M mass, T time, K temperature, I current). A canonical unit not named here is
#: read as an opaque unit (it only meets itself).
CANONICAL = {
    "um": ({"L": 1}, 1e-6),
    "mm/s": ({"L": 1, "T": -1}, 1e-3),
    "kph": ({"L": 1, "T": -1}, 1 / 3.6),
    "m3/h": ({"L": 3, "T": -1}, 1 / 3600),
    "MPa": ({"M": 1, "L": -1, "T": -2}, 1e6),
    "h": ({"T": 1}, 3600.0),
    "kg/m3": ({"M": 1, "L": -3}, 1.0),
    "g/L": ({"M": 1, "L": -3}, 1.0),
    "g/m2": ({"M": 1, "L": -2}, 1e-3),
    "kg/h": ({"M": 1, "T": -1}, 1 / 3600),
    "%": ({}, 0.01),
    "C": ({"K": 1}, 1.0),
    "A": ({"I": 1}, 1.0),
    "V": ({"M": 1, "L": 2, "T": -3, "I": -1}, 1.0),
}
DAY_SECONDS = 86400.0
DATE = "date"
_SUPERSCRIPT = {"²": "2", "³": "3"}
#: Unit symbols with a capital letter that code reads as printed; any other capital, or a lower-case spelling whose capital is a
#: different unit (mega against milli), is not read: the step's units are case-sensitive.
UPPER_OK = frozenset(
    {
        "W",
        "kW",
        "MW",
        "GW",
        "Wh",
        "kWh",
        "MWh",
        "Pa",
        "kPa",
        "MPa",
        "GPa",
        "N",
        "kN",
        "Hz",
        "kHz",
        "V",
        "kV",
        "A",
        "kA",
        "mA",
        "C",
        "F",
        "K",
        "L",
        "J",
        "kJ",
        "MJ",
        "BTU",
        "Btu",
    }
)
LOWER_UNSURE = frozenset(
    {"mw", "gw", "mwh", "gwh", "mpa", "gpa", "mj", "mhz", "mn", "mv"}
)
_ATOM = re.compile(r"^([A-Za-zµμ]+)\^?([1-4])?$")
_TOKEN = re.compile(
    r"\s*(?:(?P<num>\d+(?:\.\d+)?)|(?P<name>[A-Za-z_][A-Za-z0-9_]{0,19})|(?P<op>[-+*/^(),]))"
)


class Refused(ValueError):
    """The expression, a unit or a figure is not one code computes: the plain reason is the message."""


# ------------------------------------------------------------------ units


@dataclass(frozen=True)
class Unit:
    dims: tuple  # sorted ((base, exponent), ...): () is a plain number
    factor: float  # SI value of 1 of this unit
    reference: str | None = None  # gauge / absolute (a pressure), as `claims` reads it
    offset: bool = False  # a temperature scale: added and subtracted only


def _dims(d: dict) -> tuple:
    return tuple(sorted((k, v) for k, v in d.items() if v))


def _from_table(raw: str) -> Unit | None:
    from app import claims

    m = claims.normalise("1", raw)
    if m.normalized_value is None or not m.normalized_unit:
        return None
    dims, si = CANONICAL.get(m.normalized_unit, ({f"u:{m.normalized_unit}": 1}, 1.0))
    return Unit(
        _dims(dims),
        float(m.normalized_value) * si,
        m.reference,
        m.normalized_unit == "C",
    )


def case_unsure(raw: str) -> bool:
    """A run of letters in the unit is not one code reads safely by its case (`UPPER_OK`, `LOWER_UNSURE`)."""
    for run in re.findall(r"[A-Za-zµμ]+", str(raw or "")):
        if run in UPPER_OK:
            continue
        if run != run.lower() or run in LOWER_UNSURE:
            return True
    return False


def unit_of(raw: str) -> Unit:
    """The unit as printed: "" a plain number; else the app's unit table, a product of its units, or an opaque unit (see module)."""
    s = str(raw or "").strip()
    for a, b in _SUPERSCRIPT.items():
        s = s.replace(a, b)
    if not s:
        return Unit((), 1.0)
    if s.casefold() == DATE:
        raise Refused("a date is used only inside days(end, start)")
    found = _from_table(s)
    if found is None:
        found = _composed(s)
    if found is not None:
        if case_unsure(s):
            raise Refused(
                "a unit's letter case may change its meaning (for example Mm3, Nm3 or Ms): not read"
            )
        return found
    return Unit(
        ((f"u:{''.join(s.split())}", 1),), 1.0
    )  # letter case kept: "MW" never meets "mw"


def _composed(s: str) -> Unit | None:
    """ "m2", "mm2", "m3/s", "kg/m2" as products of units the app's table holds; None when any part is not held."""
    halves = s.split("/")
    if len(halves) > 2:
        return None
    dims: dict = {}
    factor = 1.0
    for sign, half in zip((1, -1), halves, strict=False):
        atoms = [a for a in re.split(r"[.·*\s]+", half.strip()) if a]
        if not atoms:
            return None
        for atom in atoms:
            m = _ATOM.match(atom)
            if not m:
                return None
            base = _from_table(m.group(1))
            if base is None or base.reference or base.offset:
                return None
            power = int(m.group(2) or 1) * sign
            for k, v in base.dims:
                dims[k] = dims.get(k, 0) + v * power
            factor *= base.factor**power
    return Unit(_dims(dims), factor)


# ------------------------------------------------------------------ quantities (intervals in SI)


@dataclass(frozen=True)
class Q:
    lo: float
    hi: float
    unit: Unit
    date: bool = False

    def point(self) -> bool:
        return self.lo == self.hi


def _same_kind(a: Q, b: Q, what: str) -> Unit:
    if a.date or b.date:
        raise Refused("a date is used only inside days(end, start)")
    if a.unit.dims != b.unit.dims:
        raise Refused(
            f"the figures {what} are of different quantities or units code cannot convert"
        )
    if a.unit.reference != b.unit.reference:
        raise Refused(
            "a gauge and an absolute (or unmarked) pressure are not combined by code"
        )
    return Unit(a.unit.dims, 1.0, a.unit.reference, a.unit.offset or b.unit.offset)


def _plain(a: Q, what: str) -> None:
    if a.date:
        raise Refused("a date is used only inside days(end, start)")
    if a.unit.offset or a.unit.reference:
        raise Refused(
            f"a temperature or a gauge/absolute pressure is not {what} by code (offset scale)"
        )


def _mul_dims(a: Unit, b: Unit, sign: int) -> tuple:
    d = dict(a.dims)
    for k, v in b.dims:
        d[k] = d.get(k, 0) + sign * v
    return _dims(d)


def _span(values) -> tuple[float, float]:
    vals = list(values)
    if any(math.isnan(v) or math.isinf(v) for v in vals):
        raise Refused("the calculation does not give a finite figure")
    return min(vals), max(vals)


def add(a: Q, b: Q, sign: int) -> Q:
    u = _same_kind(a, b, "added or subtracted")
    lo, hi = (a.lo + b.lo, a.hi + b.hi) if sign > 0 else (a.lo - b.hi, a.hi - b.lo)
    return Q(lo, hi, u)


def mul(a: Q, b: Q) -> Q:
    _plain(a, "multiplied")
    _plain(b, "multiplied")
    lo, hi = _span(x * y for x in (a.lo, a.hi) for y in (b.lo, b.hi))
    return Q(lo, hi, Unit(_mul_dims(a.unit, b.unit, 1), 1.0))


def div(a: Q, b: Q) -> Q:
    _plain(a, "divided")
    _plain(b, "divided")
    if b.lo <= 0 <= b.hi:
        raise Refused("a division by a figure that is, or may round to, zero")
    lo, hi = _span(x / y for x in (a.lo, a.hi) for y in (b.lo, b.hi))
    return Q(lo, hi, Unit(_mul_dims(a.unit, b.unit, -1), 1.0))


def power(a: Q, n: int) -> Q:
    _plain(a, "raised to a power")
    if n not in POWERS:
        raise Refused("a power that is not a whole number from 1 to 4")
    cands = [a.lo**n, a.hi**n]
    lo, hi = _span(cands)
    if n % 2 == 0 and a.lo < 0 < a.hi:
        lo = 0.0
    return Q(lo, hi, Unit(_dims({k: v * n for k, v in a.unit.dims}), 1.0))


def sqrt(a: Q) -> Q:
    _plain(a, "square-rooted")
    if a.lo < 0:
        raise Refused("the square root of a figure that may be negative")
    if any(v % 2 for _k, v in a.unit.dims):
        raise Refused("the square root of a unit that has no square root")
    return Q(
        math.sqrt(a.lo),
        math.sqrt(a.hi),
        Unit(_dims({k: v // 2 for k, v in a.unit.dims}), 1.0),
    )


def days(end: Q, start: Q) -> Q:
    """The calendar days from `start` to `end`: [end - start, end - start + 1] (without, and counting, both days)."""
    if not (end.date and start.date):
        raise Refused("days(end, start) takes two dates")
    d = end.lo - start.lo
    if d < 0:
        raise Refused("the end date is before the start date")
    return Q(d * DAY_SECONDS, (d + 1) * DAY_SECONDS, Unit((("T", 1),), 1.0))


def negate(a: Q) -> Q:
    if a.date:
        raise Refused("a date is used only inside days(end, start)")
    return Q(-a.hi, -a.lo, a.unit)


# ------------------------------------------------------------------ the fixed expression form


def _tokens(expression: str) -> list[tuple[str, str]]:
    s = str(expression or "")
    if not s.strip():
        raise Refused("no expression")
    if len(s) > MAX_CHARS:
        raise Refused(f"the expression is longer than {MAX_CHARS} characters")
    out, i = [], 0
    while i < len(s):
        if s[i:].strip() == "":
            break
        m = _TOKEN.match(s, i)
        if not m or m.end() == i:
            raise Refused(
                "the expression is not in the fixed form (it holds a character outside the form)"
            )
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
        i = m.end()
        if len(out) > MAX_TOKENS:
            raise Refused(f"the expression has more than {MAX_TOKENS} parts")
    return out


FUNCTIONS = {"sqrt": 1, "days": 2}
CONSTANTS = {"pi": math.pi}


def parse(expression: str, names) -> tuple:
    """The expression as a tree of tuples: ("num", float), ("in", id), ("neg", t), (op, t, t), ("pow", t, n), ("sqrt", t),
    ("days", t, t). `names`: the input ids the AI gave. Raises `Refused`."""
    parser = _Parser(_tokens(expression), frozenset(str(n) for n in names))
    tree = parser.expr(0)
    if parser.pos != len(parser.toks):
        raise Refused(
            "the expression is not in the fixed form (something follows its end)"
        )
    return tree


def _literal(raw: str) -> float:
    from app import numparse

    value = numparse.parse_value(raw, decimal_comma_document=False)
    if value is None:
        raise Refused("a number in the expression is not read")
    return float(value)


class _Parser:
    """Recursive descent over the tokens: expr = term (+|- term)*; term = factor (*|/ factor)*; factor = [+|-] factor | atom [^ n];
    atom = number | pi | input id | sqrt(expr) | days(expr, expr) | (expr)."""

    def __init__(self, toks: list[tuple[str, str]], names: frozenset[str]) -> None:
        self.toks, self.names, self.pos = toks, names, 0

    def peek(self) -> tuple[str | None, str | None]:
        return self.toks[self.pos] if self.pos < len(self.toks) else (None, None)

    def take(self, want: str | None = None) -> tuple[str, str]:
        tok = self.peek()
        if tok[0] is None or (want is not None and tok[1] != want):
            raise Refused("the expression is not in the fixed form")
        self.pos += 1
        return tok  # type: ignore[return-value]

    def expr(self, depth: int) -> tuple:
        if depth > MAX_DEPTH:
            raise Refused(f"the expression is nested more than {MAX_DEPTH} deep")
        node = self.term(depth)
        while self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            node = (op, node, self.term(depth))
        return node

    def term(self, depth: int) -> tuple:
        node = self.factor(depth)
        while self.peek()[1] in ("*", "/"):
            op = self.take()[1]
            node = (op, node, self.factor(depth))
        return node

    def factor(self, depth: int) -> tuple:
        if depth > MAX_DEPTH:
            raise Refused(f"the expression is nested more than {MAX_DEPTH} deep")
        if self.peek()[1] in ("-", "+"):
            sign = self.take()[1]
            inner = self.factor(depth + 1)
            return ("neg", inner) if sign == "-" else inner
        node = self.atom(depth)
        if self.peek()[1] == "^":
            self.take()
            kind, raw = self.take()
            n = _literal(raw) if kind == "num" else None
            if n is None or n != int(n) or int(n) not in POWERS:
                raise Refused("a power that is not a whole number from 1 to 4")
            node = ("pow", node, int(n))
        return node

    def atom(self, depth: int) -> tuple:
        kind, raw = self.take()
        if kind == "num":
            return ("num", _literal(raw))
        if kind == "name":
            return self.call(raw, depth) if self.peek()[1] == "(" else self.name(raw)
        if raw == "(":
            node = self.expr(depth + 1)
            self.take(")")
            return node
        raise Refused("the expression is not in the fixed form")

    def call(self, raw: str, depth: int) -> tuple:
        if raw not in FUNCTIONS:
            raise Refused(
                f"the expression calls {raw!r}: only sqrt() and days() are taken"
            )
        self.take("(")
        args = [self.expr(depth + 1)]
        while self.peek()[1] == ",":
            self.take()
            args.append(self.expr(depth + 1))
        self.take(")")
        if len(args) != FUNCTIONS[raw]:
            raise Refused(f"{raw}() takes {FUNCTIONS[raw]} figure(s)")
        return (raw, *args)

    def name(self, raw: str) -> tuple:
        if raw in CONSTANTS:
            return ("num", CONSTANTS[raw])
        if raw not in self.names:
            raise Refused(
                f"the expression names {raw!r}, which is not one of the inputs"
            )
        return ("in", raw)


def _has_number(tree) -> bool:
    return tree[0] == "num" or any(
        isinstance(t, tuple) and _has_number(t) for t in tree[1:]
    )


def constant_on(tree, ids: set[str]) -> bool:
    """Anywhere in the expression a product or a quotient has one of `ids` on one side and a numeric literal on the other
    (``p * 100``, ``p * 50 * 2``, ``p / 0.01``, ``(1 + p) * 2``); adding to or subtracting from it (``1 + p``) is not."""
    if tree[0] in ("*", "/"):
        left, right = tree[1], tree[2]
        for one, other in ((left, right), (right, left)):
            if inputs_of(one) & ids and _has_number(other):
                return True
    return any(isinstance(t, tuple) and constant_on(t, ids) for t in tree[1:])


def hundredfold(tree) -> bool:
    """The expression multiplies by a literal 100 in its top product (``a / b * 100``, ``100 * a / b``, not a divisor): decided
    from the structure alone."""
    head = tree[0]
    if head == "*":
        return any(t == ("num", 100.0) or hundredfold(t) for t in tree[1:3])
    if head == "/":
        return hundredfold(tree[1])
    return False


def inputs_of(tree) -> set[str]:
    head = tree[0]
    if head == "in":
        return {tree[1]}
    if head == "num":
        return set()
    return set().union(*(inputs_of(t) for t in tree[1:] if isinstance(t, tuple)))


def evaluate(tree, values: dict[str, Q]) -> Q:
    head = tree[0]
    if head == "num":
        return Q(tree[1], tree[1], Unit((), 1.0))
    if head == "in":
        return values[tree[1]]
    if head == "neg":
        return negate(evaluate(tree[1], values))
    if head in ("+", "-"):
        return add(
            evaluate(tree[1], values),
            evaluate(tree[2], values),
            1 if head == "+" else -1,
        )
    if head == "*":
        return mul(evaluate(tree[1], values), evaluate(tree[2], values))
    if head == "/":
        return div(evaluate(tree[1], values), evaluate(tree[2], values))
    if head == "pow":
        return power(evaluate(tree[1], values), tree[2])
    if head == "sqrt":
        return sqrt(evaluate(tree[1], values))
    if head == "days":
        return days(evaluate(tree[1], values), evaluate(tree[2], values))
    raise Refused("the expression is not in the fixed form")


# ------------------------------------------------------------------ figures as printed


def half_step(printed: str, comma_decimal: bool) -> float:
    """Half a unit of the last printed digit of a figure in its own unit ("12.50" -> 0.005, "1,250" -> 0.5); counts characters
    only (the value itself is read by `numparse`)."""
    s = str(printed or "").strip().lstrip("+-" + chr(0x2212)).replace(" ", "")
    if "e" in s.casefold():
        raise Refused("a figure in exponent form")
    mark = "," if comma_decimal else "."
    places = len(s.rsplit(mark, 1)[1]) if mark in s else 0
    return 0.5 * 10.0 ** (-places)


def quantity(
    value: float, printed: str, unit: Unit, *, exact: bool, comma_decimal: bool
) -> Q:
    """A stated figure in SI: its printed value, with the rounding of its last digit unless `exact`."""
    h = 0.0 if exact else half_step(printed, comma_decimal)
    if unit.offset:
        return Q((value - h) * unit.factor, (value + h) * unit.factor, unit)
    lo, hi = sorted(((value - h) * unit.factor, (value + h) * unit.factor))
    return Q(lo, hi, unit)


def a_date(ordinal: int) -> Q:
    return Q(float(ordinal), float(ordinal), Unit((), 1.0), date=True)


def agrees(computed: Q, stated: Q) -> bool:
    """The stated figure's interval (its own rounding) meets the computed interval (the inputs' rounding), within float margin."""
    margin = FLOAT_MARGIN * max(
        abs(computed.lo), abs(computed.hi), abs(stated.lo), abs(stated.hi), 1e-300
    )
    return stated.lo <= computed.hi + margin and computed.lo <= stated.hi + margin


def shown(value: float, unit_factor: float = 1.0) -> str:
    """A figure for a sentence: in the stated unit, six significant figures, no exponent."""
    x = value / unit_factor
    if x == 0 or not math.isfinite(x):
        return "0" if x == 0 else "not finite"
    places = max(0, min(10, 5 - math.floor(math.log10(abs(x)))))
    out = f"{x:.{places}f}"
    return out.rstrip("0").rstrip(".") if "." in out else out
