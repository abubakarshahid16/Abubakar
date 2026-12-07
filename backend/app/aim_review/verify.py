"""Code checks of the general review: every quote is found in the stored text; every number and unit comparison is made here,
never by the model.

No second number reader (CLAUDE.md, `scripts/check_second_number_reader.py`): a number is read only by `numparse`; a unit is read,
converted and compared only by the app's unit code (`claims.normalise`, `claims.compare_across_units`, `claims._compatible`, the
same calls `conditions.py` makes). Look-alike characters are folded by `word_fold.fold_compat`, never by a fold of our own.
"""

from __future__ import annotations

import re
from functools import lru_cache

from .table_figures import table_value

#: Typography folded before a quote is looked for (by code point): curly quotes, dashes, the minus sign, no-break space, bullet.
_SUBS = {
    chr(0x2018): "'",
    chr(0x2019): "'",
    chr(0x201C): '"',
    chr(0x201D): '"',
    chr(0x2013): "-",
    chr(0x2014): "-",
    chr(0x2212): "-",
    chr(0x00A0): " ",
    chr(0x2022): " ",
}
MIN_QUOTE = 8


@lru_cache(maxsize=8192)
def norm(text: str) -> str:
    """Whitespace, case and typography folded; look-alike letters folded by the app's one word fold."""
    from app import word_fold

    s = word_fold.fold_compat(str(text or ""), lower=False, decompose=False)
    for a, b in _SUBS.items():
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip().casefold()


def _squeeze(s: str) -> str:
    """No spaces at all: survives a table cell split over two lines or a hyphen break."""
    return re.sub(r"[\s\-]", "", s)


@lru_cache(maxsize=4096)
def _hay(text: str) -> tuple[str, str]:
    h = norm(text)
    return h, _squeeze(h)


def quote_in(quote: str, text: str, loose: bool | None = None) -> bool:
    """True when `quote` (whitespace/case/typography folded; '...' allowed between parts, each part found in order) appears in
    `text`. A part shorter than MIN_QUOTE characters proves nothing and fails. On the local model (`loose` None) a quote not found
    so is found by its words and numbers in order (`_loose`); `loose=False` asks the word-for-word check alone."""
    q = norm(quote)
    if len(q) < MIN_QUOTE:
        return False
    hay, hay_sq = _hay(str(text or ""))
    parts = [p.strip() for p in re.split(r"\.\.\.|\u2026|\[\.\.\.\]", q) if p.strip()]
    if not parts:
        return False
    pos, pos_sq = 0, 0
    for p in parts:
        if len(p) < MIN_QUOTE and len(parts) > 1:
            continue
        i = hay.find(p, pos)
        if i >= 0:
            pos = i + len(p)
            continue
        j = hay_sq.find(_squeeze(p), pos_sq)
        if j < 0:
            return (
                _loose(q, hay)
                if loose is None
                else bool(loose) and _bare(hay).find(_bare(q)) >= 0
            )
        pos_sq = j + len(_squeeze(p))
    return True


#: The local model's note on a quote code found only with spacing, line breaks and punctuation ignored (`quote_in`).
LOOSE_NOTE = "paper quote found by its words and numbers in order (spacing, line breaks and punctuation ignored)"


def _bare(s: str) -> str:
    """Only the words and numbers, in order: a field's label and its value on two lines read as one ("Invented field" /
    "7.25 units" against "Invented field: 7.25 units"). The decimal point, "/", "%" and a sign stay (they change a value)."""
    return re.sub(r"[^\w./%+\u00b1-]|_|-(?!\d)", "", s)


def _loose(q: str, hay: str) -> bool:
    """On the local model only (26 Nov 2026: the 14B joins a label and its value with a colon, and 17 of 52 quotes failed, so
    no value was ever compared): the quote's words and numbers in order on the page."""
    from .budget import is_local

    return is_local() and len(_bare(q)) >= MIN_QUOTE and _bare(hay).find(_bare(q)) >= 0


def loose_note(quote: str, page_text: str | None) -> list[str]:
    """[LOOSE_NOTE] when the quote stands on the page only by its words and numbers in order; [] when word for word."""
    if not quote or page_text is None or quote_in(quote, page_text, loose=False):
        return []
    return [LOOSE_NOTE] if quote_in(quote, page_text) else []


def find_page(quote: str, pages: dict[int, str], hint: int | None = None) -> int | None:
    """The page that holds `quote`: the hinted page first, then any page. None when no page does."""
    order = ([hint] if hint in pages else []) + [n for n in sorted(pages) if n != hint]
    for n in order:
        if quote_in(quote, pages[n]):
            return n
    return None


# ------------------------------------------------------------------ numbers

OPS = ("<=", ">=", "<", ">", "==", "!=")
#: Two numbers with NO unit on either side (a count, a ratio): compared as numbers. Any unit goes through `claims`.
_PLAIN = {
    "<=": lambda a, b: a <= b,
    ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b,
    ">": lambda a, b: a > b,
    "==": lambda a, b: abs(a - b) <= 1e-9 * max(1.0, abs(b)),
    "!=": lambda a, b: abs(a - b) > 1e-9 * max(1.0, abs(b)),
}
NOT_COMPARED = (
    "the units cannot be compared by the app's unit table; no conversion is guessed"
)


def _cannot(why: str) -> dict:
    return {"result": "cannot", "why": why}


def compare(
    paper_value: str, paper_unit: str, op: str, rule_value: str, rule_unit: str
) -> dict:
    """Code's comparison: {"result": "pass"|"fail"|"cannot", "why", "paper", "rule"}.

    Numbers by `numparse`; units by the app's unit code: two units of one quantity are converted by `claims.compare_across_units`
    (it holds a value whose answer the units leave open); one unit, or a unit that code does not convert, by `claims._compatible`
    (a length is never compared with a temperature; gauge against absolute is never compared). Anything else: "cannot"."""
    from app import claims, numparse

    if op not in OPS:
        return _cannot(f"operator {op!r} is not one code compares")
    pv, rv = (
        numparse.parse_value(str(paper_value)),
        numparse.parse_value(str(rule_value)),
    )
    if pv is None or rv is None:
        return _cannot("a value is not a number")
    pu, ru = str(paper_unit or "").strip(), str(rule_unit or "").strip()
    note = ""
    if not pu and not ru:
        ok = _PLAIN[op](pv, rv)
    elif not pu or not ru:
        return _cannot("one value has a unit and the other has none")
    else:
        equality = op in ("==", "!=")
        observed = claims.normalise(str(paper_value), pu)
        limit = claims.normalise(str(rule_value), ru, None if equality else op)
        crossed = claims.compare_across_units(observed, limit)
        if crossed is not None:
            verdict, note = crossed.verdict, str(crossed.note or "")
            if verdict is None:
                return _cannot(str(crossed.obstacle or NOT_COMPARED))
        else:
            verdict = claims._compatible(observed, limit)
            if verdict is None:
                return _cannot(f"unit {pu} or {ru}: {NOT_COMPARED}")
        ok = (not verdict) if op == "!=" else bool(verdict)
    shown = f"{paper_value} {pu}".strip() + f" {op} " + f"{rule_value} {ru}".strip()
    converted = (
        _converted(paper_value, pu, rule_value, ru)
        if pu and ru and pu != ru and not note
        else ""
    )
    note = "; ".join(
        x
        for x in (note or converted, _read_as_gauge(paper_value, pu, rule_value, ru))
        if x
    )
    why = f"{shown}: {'true' if ok else 'false'}" + (f" ({note})" if note else "")
    return {
        "result": "pass" if ok else "fail",
        "why": why,
        "paper": [pv, pu],
        "rule": [rv, ru],
        **({"converted": converted} if converted else {}),
    }


def _read_as_gauge(paper_value: str, pu: str, rule_value: str, ru: str) -> str:
    """The app's unit code reads a pressure with no gauge or absolute mark as gauge when the other side is gauge (`claims`); the
    stored reason says so ("150 psi has no gauge or absolute mark and was read as gauge"), never silently. "" otherwise."""
    from app import claims

    try:
        p, r = (
            claims.normalise(str(paper_value), pu),
            claims.normalise(str(rule_value), ru),
        )
    except (TypeError, ValueError, AttributeError):
        return ""
    if p.dimension != "pressure" or r.dimension != "pressure":
        return ""
    if {p.reference, r.reference} != {"gauge", None}:
        return ""
    value, unit = (paper_value, pu) if p.reference is None else (rule_value, ru)
    return f"{value} {unit} has no gauge or absolute mark and was read as gauge"


def _converted(paper_value: str, pu: str, rule_value: str, ru: str) -> str:
    """The limit in the paper value's unit, as code converted it ("22.2 barg is 322 psig"), for two units of one quantity on
    ONE scale (both gauge, both absolute, or neither: a linear factor); "" otherwise (temperatures carry the unit code's own
    note). Said, so a comparison across units is never silent."""
    from app import claims

    try:
        p, r = (
            claims.normalise(str(paper_value), pu),
            claims.normalise(str(rule_value), ru),
        )
        if (
            p.normalized_unit != r.normalized_unit
            or p.reference != r.reference
            or not p.normalized_value
        ):
            return ""
        per_unit = float(p.normalized_value) / float(str(paper_value).replace(",", ""))
        if per_unit <= 0 or "deg" in pu.lower() or "°" in pu:
            return ""
        return f"{rule_value} {ru} is {float(r.normalized_value) / per_unit:.4g} {pu}"
    except (TypeError, ValueError, ZeroDivisionError, AttributeError):
        return ""


#: The comparison words of the app's one comparator vocabulary (`claims`), as the operators `compare` takes.
_OP_OF = {
    "max": "<=",
    "min": ">=",
    "<=": "<=",
    ">=": ">=",
    "<": "<",
    ">": ">",
    "==": "==",
}


#: A limit written AFTER its number: "300 psig or less", "5 mm and above", "40 C max." (the words before a number are read by the
#: app's comparator vocabulary; this reads the few words straight after it, so a plain "<value> <unit> or less" is a limit too). A
#: trailing max / min counts only when it ENDS the value phrase (end of text, punctuation, a closing bracket or a conjunction): a word
#: after it makes it part of a noun phrase ("Class 150 maximum allowable pressure").
_AFTER = re.compile(
    r"^[\s,()]*(?:(?:or|and)\s+(?:(?P<low>less|lower|below|under|smaller|fewer)|(?P<high>more|greater|higher|above|over|larger))"
    r"\b(?!\s+(?:than|often|frequent))|(?P<max>max(?:imum)?)(?=\s*(?:$|[.,;:)\]]|(?:and|or|but)\b))|(?P<min>min(?:imum)?)(?=\s*(?:$|[.,;:)\]]|(?:and|or|but)\b)))",
    re.IGNORECASE,
)


def op_after(quote: str, end: int) -> str | None:
    """The operator the few words right after position `end` of `quote` give ("or less" -> "<=", "or more" -> ">="), else None."""
    m = _AFTER.match(quote[end:])
    if not m:
        return None
    return "<=" if (m.group("low") or m.group("max")) else ">="


def _span(quote: str, raw_value: str, raw_unit: str) -> tuple[int, int] | None:
    """Where the number as written (with its unit) stands in the quote; None when it is not found as written."""
    pat = re.escape(str(raw_value)) + (
        r"\s?" + re.escape(str(raw_unit)) if raw_unit else ""
    )
    m = re.search(r"(?<![\w.,/])" + pat + r"(?![\w])", quote)
    return m.span() if m else None


#: An approximation written right before a figure ("approx. 20", "about 20", "nominal 25", "typical 15", "~20", "ca. 20",
#: "+/- 2") or right after it ("20 bar approx.", "20 bar (typ.)", "20 +/- 2 bar"): the true value is not stated, so code never
#: compares the figure. The signs, by code point: tilde, almost equal, tilde operator, plus-minus.
_APPROX_SIGNS = "~" + chr(0x2248) + chr(0x223C) + chr(0x00B1)
_APPROX_WORDS = (
    r"approx(?:imately)?|about|around|circa|ca|roughly|nom(?:inal(?:ly)?)?|typ(?:ical(?:ly)?)?|estimated|"
    r"in\s+the\s+order\s+of|of\s+the\s+order\s+of"
)
_APPROX_BEFORE = re.compile(
    r"(?:\b(?:" + _APPROX_WORDS + r")\.?\)?|[" + _APPROX_SIGNS + r"]|\+/-|\+-)\s*$",
    re.IGNORECASE,
)
_APPROX_AFTER = re.compile(
    r"^\s*(?:\(?\s*(?:approx(?:imately)?|nom(?:inal)?|typ(?:ical)?)\b(?!\.?\s*[-+]?\d)|["
    + _APPROX_SIGNS
    + r"]|\+/-|\+-)",
    re.IGNORECASE,
)
#: A paper's own bound written in words the rule vocabulary does not hold as a limit ("above 15 bar", "up to 25 bar", "from 10
#: bar", "15 bar+"). Read on the PAPER side only (`code_numbers.compare_quoted`): in a rule such words name when a clause applies
#: ("equipment above 85 dB(A) shall ..."), never a limit. Reading an exact value as a bound only ever loses a verdict.
_BOUND_BEFORE = (
    (
        r"above|over|exceed(?:s|ing)?|in\s+excess\s+of|beyond|upwards\s+of|higher\s+than",
        ">",
    ),
    (r"below|under|beneath|lower\s+than", "<"),
    (r"up\s+to|until|as\s+much\s+as", "<="),
    (r"from|starting\s+(?:at|from)", ">="),
)
_PLUS_AFTER = re.compile(r"^\s*\+(?![\d/-])")
#: Two numbers joined as a range ("10-30", "10 - 30", "10 to 30", "10...30", an en dash), and with the unit written on both
#: ends ("10 bar to 30 bar"). The dashes and the ellipsis by code point: en dash, em dash, horizontal ellipsis.
_JOIN = r"(?:[-" + chr(0x2013) + chr(0x2014) + r"]|\.{2,3}|" + chr(0x2026) + r"|\bto\b)"
_RANGE_JOIN = re.compile(r"\s*" + _JOIN + r"\s*", re.IGNORECASE)
_UNIT_WORD = r"[A-Za-z%" + chr(0x00B0) + chr(0x00B5) + r"][\w/%()" + chr(0x00B0) + r"]*"
_UNIT_THEN_JOIN = re.compile(
    r"\s?(?P<u>" + _UNIT_WORD + r")\s*" + _JOIN + r"\s*", re.IGNORECASE
)
_UNIT_AT = re.compile(r"\s?(" + _UNIT_WORD + r")")
#: The inch mark straight after a number (2" is two inches): the straight mark, the double prime, the closing curly quote. A
#: figure in quotation marks ("2", `rated "PN 16"`) or a fraction (1/2") is not inches.
_INCH_MARKS = ('"', chr(0x2033), chr(0x201D))
_NOT_BEFORE_INCH = ('"', chr(0x201C), chr(0x201D), "/", "-", ".", ",")
#: The word straight after a bare number: a unit word code does not know ("30 HRB") unless it is plain English.
_WORD_AFTER = re.compile(r"^[ \t]?([A-Za-z][A-Za-z0-9]*)")
#: A scale word in capitals straight before a bare number, after any comparator ("HRB: 30", "HRC max 22").
_SCALE_BEFORE = re.compile(r"(?<![\w-])([A-Z][A-Z0-9]{1,5})\s*:?\s*$")
# fmt: off
_PLAIN_WORDS = frozenset({
    "a", "an", "the", "at", "in", "on", "of", "to", "for", "per", "by", "and", "or", "nor", "is", "are", "was", "be",
    "been", "shall", "must", "should", "will", "may", "with", "from", "as", "each", "than", "when", "where", "if",
    "under", "over", "above", "below", "max", "min", "maximum", "minimum", "not", "no", "see", "note", "notes",
    "approx", "approximately", "x", "times",
})
# fmt: on


def _approx(quote: str, start: int | None, ends: tuple[int, ...]) -> bool:
    """Is the figure at `start` (its number ending, and its unit ending, at `ends`) written as an approximation?"""
    if start is not None and _APPROX_BEFORE.search(quote[:start]):
        return True
    return any(_APPROX_AFTER.match(quote[e:]) for e in ends if e is not None)


#: A negation straight before a bound word, with an optional verb ("not below", "never exceeding", "shall not fall below").
_NEGATED = re.compile(
    r"\b(?:not|never|no)\s+(?:(?:be|been|fall|falls|drop|drops|go|goes|rise|rises|get|gets)\s+)?$",
    re.IGNORECASE,
)
_NEGATION_WORD = re.compile(
    r"\b(?:not|never|nor|neither|without|no|non)\b(?!\.)", re.IGNORECASE
)
#: A negation or a spelt sign code does not read: straight before the figure ("not 25", "minus 40") or just after it ("25 bar,
#: not more", "15 bar or not less"). Fail closed: the figure is never compared.
_UNREAD_BEFORE = re.compile(r"\b(?:not|never|minus)\s*$", re.IGNORECASE)
_UNREAD_AFTER = re.compile(
    r"^(?:\W*\w+){0,3}?\W*\b(?:not|never|nor|neither|no)\b(?!\.)", re.IGNORECASE
)
#: The bound a negated bound word gives: "not above 25" is at most 25, "not below 15" at least 15. Any other: unread ("?").
_FLIP = {">": "<=", "<": ">="}
#: `_bound`'s answer for a negation code does not fully read ("not necessarily above", "never less than"): never compared.
UNREAD_NEGATION = "?"


def _bound(quote: str, start: int, ends: tuple[int, ...]) -> str | None:
    """The bound the paper's own words put on the figure at `start`: a bound word (`_BOUND_BEFORE`) or a "+" straight after it,
    else None. A negation straight before the bound word flips it ("not below 15" is >= 15, "never exceeding 15" is <= 15,
    `_FLIP`); a negation code does not fully read, near the comparison words or straight before the figure ("not necessarily
    above 15", "never less than 15": the app's comparator words hold their negations whole, "not less than"), is
    UNREAD_NEGATION, so the figure is never compared."""
    from app import claims

    before = quote[:start]
    known = re.search(
        r"(?:" + claims._COMPARATOR_RE + r")\s*(?:of\s+)?$", before, re.IGNORECASE
    )
    head, op = (before[: known.start()], "") if known else (before, None)
    for words, b in () if known else _BOUND_BEFORE:
        m = re.search(r"\b(?:" + words + r")\s*$", before, re.IGNORECASE)
        if m:
            head, op = before[: m.start()], b
            break
    if _UNREAD_BEFORE.search(before) or any(
        _UNREAD_AFTER.match(quote[e:]) for e in ends if e
    ):
        return UNREAD_NEGATION
    if op is None:
        return ">=" if any(_PLUS_AFTER.match(quote[e:]) for e in ends if e) else None
    if _NEGATED.search(head):
        return _FLIP.get(op, UNREAD_NEGATION)
    # any other negation in the words before, or one glued on ("non-exceeding", "neither above ... nor below ..."): unread
    if _NEGATION_WORD.search(" ".join(head.split()[-3:])) or re.search(
        r"\bnon-?\s*$", head, re.IGNORECASE
    ):
        return UNREAD_NEGATION
    return op or None


def _range_end(quote: str, n, numbers, unit: str = "") -> str:
    """The other end when the number `n` is one end of a range in the quote ("10-30", "10 to 30"), else "". With the unit
    written on both ends ("10 bar to 30 bar", "10 barg - 30 barg") only when every unit there is of the figure's quantity
    (`unit`): "10 bar to 30 degC" is no range."""
    from app import claims

    for x in numbers:
        if x is n or x.value is None:
            continue
        after = x.start >= n.end
        a, b = (n.end, x.start) if after else (x.end, n.start)
        if a > b:
            continue
        if _RANGE_JOIN.fullmatch(quote, a, b):
            return quote[x.start : x.end].strip()
        m = _UNIT_THEN_JOIN.fullmatch(quote, a, b) if unit else None
        if not m:
            continue
        other = _UNIT_AT.match(quote, x.end) if after else None
        units = [m.group("u")] + ([other.group(1) if other else ""] if after else [])
        if all(claims.same_quantity(u, unit) for u in units):
            # the ends are compared in the figure's own unit: ends written in different units of the quantity ("2.5 MPa to
            # 1500 kPa") are a range code does not read (UNREAD_NEGATION's mark: never compared, no false range in the why)
            same = all(u.casefold() == unit.casefold() for u in units if u)
            return quote[x.start : x.end].strip() if same else UNREAD_NEGATION
    return ""


def _inch(quote: str, n) -> bool:
    """An inch mark straight after the number `n`, not a closing quotation mark: a straight mark closes a quotation when an
    odd number of straight marks not after a digit stand before the number; a curly one when an opening curly mark is open."""
    mark, before = quote[n.end : n.end + 1], quote[: n.start]
    if mark not in _INCH_MARKS or before[-1:] in _NOT_BEFORE_INCH:
        return False
    if mark == '"':
        opened = [
            i
            for i, c in enumerate(before)
            if c == '"' and not before[i - 1 : i].isdigit()
        ]
        return len(opened) % 2 == 0
    return mark != chr(0x201D) or before.count(chr(0x201C)) <= before.count(chr(0x201D))


def _scale_before(quote: str, start: int) -> str:
    """A scale word in capitals straight before the bare number at `start` ("HRB: 30"), past a comparator ("HRC max 22")."""
    from app import claims

    before = re.sub(
        r"(?:" + claims._COMPARATOR_RE + r")\s*(?:of\s+)?$",
        "",
        quote[:start],
        flags=re.IGNORECASE,
    )
    m = _SCALE_BEFORE.search(before)
    return m.group(1) if m and m.group(1).casefold() not in _PLAIN_WORDS else ""


def _bare_number(quote: str, n, numbers) -> dict:
    """A number with no unit the app's unit code reads: an inch mark straight after it is inches (2" is 2 in); else its unit
    word is kept, the word straight after it ("30 HRB") or a scale word straight before it ("HRB: 30"), so two figures in
    different such words are never compared as plain numbers. A comparator after the word ("15 HRC min") is read too."""
    from app import claims

    words = claims.comparator_ending(quote[: n.start]) or ""
    inch = _inch(quote, n)
    after = None if inch else _WORD_AFTER.match(quote[n.end :])
    word = (
        after.group(1)
        if after and after.group(1).casefold() not in _PLAIN_WORDS
        else ""
    )
    end = n.end + (1 if inch else after.end() if word else 0)
    unit = "in" if inch else ""
    if word.casefold() in _PERCENT_WORDS:  # "10 percent" is 10 %
        unit, word = "%", ""
    if (
        not unit and not word
    ):  # a form prints the unit in the field's label: "Overpressure (%) 21", "Allowed pressure (barg) 23.5"
        unit = _label_unit(quote, n.start)
    figure = {
        "value": quote[n.start : n.end].strip(),
        "unit": unit,
        "op": _OP_OF.get(words) or op_after(quote, end),
        "word": word or _scale_before(quote, n.start),
    }
    return _qualified(quote, n, numbers, figure, end)


_PERCENT_WORDS = frozenset({"percent", "pct"})
#: Bracketed label words that are everyday words more often than units: never read as a unit from a label.
_NOT_LABEL_UNITS = frozenset(
    {"in", "min", "max", "no", "ft", "s", "m", "h", "d", "g", "a", "l"}
)
_BRACKETED_BEFORE = re.compile(r"[(\[]\s*([^()\[\]\d]{1,12}?)\s*[)\]]")


def _label_unit(quote: str, start: int) -> str:
    """The unit a field's LABEL carries in brackets straight before its value ("Set pressure (psig): 340" -> "psig"): the last
    bracketed word before the number, with no other figure between them, and only when the app's unit code knows it as a unit
    (`claims.unit_dimension`). "" otherwise: a bracketed note, a letter that is no unit here, or a number in between reads none."""
    from app import claims

    last = None
    for m in _BRACKETED_BEFORE.finditer(quote[:start]):
        last = m
    # only the label's own separators may stand between the bracket and the value: any word in between ("(mm) SCH 80",
    # "(barg) Test duration 30", "(kg/h) see note 3") makes the figure something else, and no unit is read
    if last is None or not re.fullmatch(r"[\s:=<>≤≥.]*", quote[last.end() : start]):
        return ""
    unit = last.group(1).strip()
    return (
        unit
        if len(unit) > 1
        and unit.casefold() not in _NOT_LABEL_UNITS
        and claims.unit_dimension(unit)
        else "%"
        if unit == "%"
        else ""
    )


def _qualified(quote: str, n, numbers, figure: dict, end: int | None) -> dict:
    """The figure with what its quote says around the number `n` (unit ending at `end`): "approx" (an approximation word or
    sign), "bound" (the paper's own bound words, `_bound`), "range" (the other end of a range, `_range_end`)."""
    if n is None:
        return {**figure, "approx": False, "bound": None, "range": ""}
    ends = (n.end, end)
    return {
        **figure,
        "approx": _approx(quote, n.start, ends),
        "bound": _bound(quote, n.start, ends),
        "range": _range_end(quote, n, numbers, figure["unit"]),
    }


def quoted_value(value, quote: str) -> dict | None:
    """The number `value` as the verified `quote` itself states it: {"value", "unit", "op", "word", "approx", "bound", "range"}
    read by code from the quote's own words (`claims.extract_measurements` for a number with its unit, else
    `numparse.find_numbers` for a bare number, `_bare_number`; the operator from the words before it, `claims.comparator_ending`,
    else the few words right after it, `op_after`; the rest by `_qualified`). None when the quote does not state that number.
    Nothing is taken from the model here: a code stamp rests only on what the quotes say."""
    from app import claims, numparse

    target = numparse.parse_value(str(value if value is not None else ""))
    if target is None or not quote:
        return None
    numbers = numparse.find_numbers(quote)
    for m in claims.extract_measurements(quote):
        got = numparse.parse_value(str(m.raw_value))
        if got is not None and abs(got - target) < 1e-9:
            span = _span(quote, m.raw_value, m.raw_unit or "")
            end = span[1] if span else None
            n = next(
                (
                    x
                    for x in numbers
                    if x.value is not None and abs(x.value - got) < 1e-9
                ),
                None,
            )
            figure = {
                "value": str(m.raw_value),
                "unit": str(m.raw_unit or ""),
                "op": _OP_OF.get(str(m.comparator or ""))
                or (op_after(quote, end) if end is not None else None),
                "word": "",
            }
            return _qualified(quote, n, numbers, figure, end)
    for n in numbers:
        if n.value is not None and abs(n.value - target) < 1e-9 and n.sign != "-":
            return _bare_number(quote, n, numbers)
    return None


def rule_operator(rule_quote: str) -> str | None:
    """The ONE comparison the rule's verified words name, with no number needed ("shall not exceed the allowed pressure" -> "<="),
    read by the app's one comparator vocabulary (`claims.comparator_ending`, at every word end). None when the words name none,
    or name two different ones (ambiguous: never guessed)."""
    from app import claims

    text = str(rule_quote or "")
    found = set()
    for m in re.finditer(r"\S+", text):
        words = claims.comparator_ending(text[: m.end()])
        op = _OP_OF.get(str(words or ""))
        if op:
            found.add(op)
    return found.pop() if len(found) == 1 else None


def side(op: str) -> str:
    """Which way a comparator points: "<" and "<=" one side, ">" and ">=" the other; anything else itself."""
    return {"<": "low", "<=": "low", ">": "high", ">=": "high"}.get(
        str(op or "").strip(), str(op or "").strip()
    )


def paper_relation(check: str, value_quote: str, limit_quote: str) -> str | None:
    """Orient a checklist relationship using the two quoted field names.

    These remain AI-selected paper pairs. A different clause about another
    limit must not reverse the relationship this checklist item asks to check.
    """
    from app import claims

    reverse = {"<=": ">=", ">=": "<=", "<": ">", ">": "<", "==": "==", "!=": "!="}
    first, second = norm(value_quote), norm(limit_quote)
    found = set()
    comparator_re = (
        claims._COMPARATOR_RE
        + r"|(?:no|not)\s+(?:be\s+)?(?:below|lower\s+than|above|higher\s+than)"
    )
    for sentence in re.split(r"[.;\n]", norm(check)):
        for match in re.finditer(comparator_re, sentence, re.IGNORECASE):
            phrase = match.group()
            op = (
                ">="
                if re.search(r"(?:below|lower)", phrase, re.IGNORECASE)
                else "<="
                if re.search(r"(?:above|higher)", phrase, re.IGNORECASE)
                else claims.parse_comparator(phrase)
            )
            if op not in reverse:
                continue
            left = re.sub(
                r"\s+(?:(?:shall|must|should|is|be)\s*)+$",
                "",
                sentence[: match.start()],
            ).strip()
            right = re.sub(r"^(?:the|a|an)\s+", "", sentence[match.end() :].strip())
            left = re.sub(r"^(?:the|a|an)\s+", "", left)
            if len(left) < MIN_QUOTE or len(right) < MIN_QUOTE:
                continue
            if (
                left in first
                and right in second
                and left not in second
                and right not in first
            ):
                found.add(op)
            if (
                left in second
                and right in first
                and left not in first
                and right not in second
            ):
                found.add(reverse[op])
    return found.pop() if len(found) == 1 else None


# ------------------------------------------------------------------ a clause number is shown only if the book prints it

CLAUSE_NOT_FOUND = "clause number not confirmed in the book"
_CLAUSE_WORDS = r"(?:clause|section|sec\.?|paragraph|para\.?|\u00a7|annex|appendix)"
#: A clause word written before the number in the line's clause ("Clause 4.2", "Section 5", "\u00a74.2"): not part of the number.
_LEAD_WORD = re.compile(r"^\s*" + _CLAUSE_WORDS + r"\s*", re.IGNORECASE)
_NUMBER = re.compile(r"^\d+(?:\.\d+)*")


def clause_in_book(clause: str, pages: dict[int, str], *, table_cells: bool = False) -> bool:
    """Does the book print `clause` as a clause, anywhere in the WHOLE book?
    A clause word before the number is set aside ("Clause 4.2", "Section 5", "\u00a74.2" -> "4.2", "5"); a sub-item is looked for
    by its base ("4.2.1 (a)" -> "4.2.1"). A dotted number must start a line or follow a clause word, and not run on into more
    digits ("4.2" is not "4.21"). A bare single number ("5") must start a line and be followed by a capitalised word (a heading,
    not "5 valves shall"), or follow a clause word. A clause with no number (a heading word) is found when its words stand in the
    book. A lone number between figures (a table cell, `table_figures`) is no clause, unless `table_cells` (the check before it). Empty:
    nothing to check."""
    c = " ".join(str(clause or "").split())
    if not c:
        return True
    texts = [t or "" for t in pages.values()]
    number = _NUMBER.match(_LEAD_WORD.sub("", c))
    if not number:
        return any(norm(c) in norm(t) for t in texts)
    num, tail = re.escape(number.group(0)), r"(?![0-9]|\.[0-9])"
    after_word = r"\b(?i:" + _CLAUSE_WORDS + r")\s*" + num + tail
    if "." in number.group(0):
        pat = (
            r"(?:^[ \t]*(?:(?i:"
            + _CLAUSE_WORDS
            + r")[ \t]*)?"
            + num
            + tail
            + "|"
            + after_word
            + ")"
        )
    else:
        pat = r"(?:^[ \t]*" + num + tail + r"\.?[ \t]+[A-Z]|" + after_word + ")"
    found = re.compile(pat, re.MULTILINE)  # a lone number between figures is a table cell, never a clause (`table_figures`)
    return any(table_cells or not table_value(t, m) for t in texts for m in found.finditer(t))


def keep_clause_if_found(line: dict, text) -> None:
    """A line's clause is kept only when its book prints it (`clause_in_book`); else the standard stays, the clause is blank and
    the code note says CLAUSE_NOT_FOUND ("not confirmed": never a claim that the book lacks it)."""
    book = line.get("book_document_id")
    if not book or not line.get("clause"):
        return
    if not clause_in_book(str(line["clause"]), text.pages(str(book))):
        line["clause"] = ""
        if line.get("code") not in _whole_notes():  # a line never judged keeps its one note (it is no finding)
            line["code"] = "; ".join(x for x in (line.get("code"), CLAUSE_NOT_FOUND) if x)  # fmt: skip


def _whole_notes() -> tuple[str, ...]:
    """The notes that are a line's whole content (not judged, not on any page, does not apply): never extended. Read from their
    one home each."""
    from . import NOT_JUDGED
    from .engine import NOT_CITED
    from .steps import NOT_ON_ANY_PAGE

    return (NOT_JUDGED, NOT_ON_ANY_PAGE, NOT_CITED)


#: How close a figure the judge converted must come to the quote's own figure after code's conversion (rounding of the judge).
CONVERTED_WITHIN = 0.005


def converted_value(value, unit, quote: str) -> dict | None:
    """The ONE figure the verified `quote` prints that equals `value unit` once the app's unit code converts both (the judge
    converted it: "10.34 barg" for a printed "150 psig"), as `quoted_value` gives a figure: {"value", "unit", "op"}, read from
    the quote's own words, plus "converted" (what code matched). Same quantity and the same gauge or absolute reference only,
    within CONVERTED_WITHIN; none, two such figures or a unit code does not convert: None. Code then compares the PRINTED figure."""
    from app import claims, numparse

    if not unit or not quote:
        return None
    want = claims.normalise(str(value if value is not None else ""), str(unit))
    if want.normalized_value is None:
        return None
    hits = []
    for m in claims.extract_measurements(quote):
        if (
            not m.raw_unit
            or m.raw_unit.strip().casefold() == str(unit).strip().casefold()
        ):
            continue
        got = claims.normalise(str(m.raw_value), m.raw_unit)
        same = (
            got.normalized_unit == want.normalized_unit
            and got.reference == want.reference
        )
        if (
            same
            and got.normalized_value is not None
            and abs(got.normalized_value - want.normalized_value)
            <= (CONVERTED_WITHIN * max(abs(want.normalized_value), 1e-12))
        ):
            hits.append(m)
    if len(hits) != 1:
        return None
    m = hits[0]
    found = quoted_value(numparse.parse_value(str(m.raw_value)), quote) or {
        "value": str(m.raw_value),
        "op": None,
    }
    return {
        **found,
        "unit": str(m.raw_unit),
        "converted": f"{value} {unit} is the quote's {m.raw_value} {m.raw_unit}",
    }


def met_unproven(said, label: str, nums, deferred: bool, code_cmp) -> list[str]:
    """[AI_MET_UNPROVEN] when the judge itself said Met, with numbers, and code could not prove them (no pass or fail on the
    verified quotes, so the line fell back to a Question): an AI verdict of a pass is internal only (owner, 12 Nov 2026: "proven
    by code: Pass" only when code compared), kept on All points, never sent as a concern. Decided by the judge's own label and
    code's result, never by the comment's words. A value left open, or anything else: []."""
    from . import AI_MET_UNPROVEN
    from .budget import is_local
    from .code_numbers import PLAIN_PAIR
    from .updates import u7b

    # two bare paper numbers code would not compare (`code_numbers.plain_pair`): the judge's Met stays internal on every engine
    plain = isinstance(code_cmp, dict) and code_cmp.get("why") == PLAIN_PAIR
    if (
        not (u7b() or is_local() or plain)
        or said != "Met"
        or label != "Question"
        or deferred
        or not isinstance(nums, dict)
    ):
        return []
    if isinstance(code_cmp, dict) and code_cmp.get("result") in ("pass", "fail"):
        return []
    return [AI_MET_UNPROVEN]


def value_in(value, unit, quote: str) -> dict | None:
    """The figure as the quote prints it (`quoted_value`), else the one printed figure the judge's converted `value unit` matches
    (`converted_value`). 7b and A10's switch (`updates.numeric_checks`) both off: the printed figure only, as main."""
    from .updates import numeric_checks, u7b

    found = quoted_value(value, quote)
    if found is not None or not (u7b() or numeric_checks()):
        return found
    return converted_value(value, unit, quote)
