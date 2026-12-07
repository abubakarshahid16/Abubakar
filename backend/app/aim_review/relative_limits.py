"""A HELD RULE'S LIMIT RELATIVE TO ANOTHER VALUE OF THE PAPER, COMPUTED AND COMPARED BY CODE (owner, 7 Dec 2026: "every point where
the rule book is held AND its words state a numeric limit AND the paper gives the value must be compared by code").

A rule often states its limit relative to another value the paper gives (invented examples): "the set pressure shall not exceed 110 %
of the maximum allowable working pressure", "the test pressure shall be at least 1.3 times the design pressure", "the setting shall be
at least 10 % or 100 kPa (15 psi), whichever is greater, above the maximum operating pressure". Before this module the AI computed the
limit and code refused it (the limit is not in the rule's words; a percentage of another value is not paired). Now:

1. CODE READS THE RULE'S VERIFIED WORDS (`parse`), ONLY IN THE PLAIN FORM (`rule_form.read`, review of #2176 fifth round): the
   subject, "shall" or "must", one comparison of a closed list, the amount (a percent "of", a factor "times", or a margin "above" /
   "below": a percent, an offset with its unit, or both with "whichever is greater / less"), the words naming the REFERENCE
   quantity, then the sentence's end. A condition word anywhere (`rule_form.CONDITION`) or any other form (`rule_form.NOT_PLAIN`)
   is not read as a limit.
2. CODE READS THE REFERENCE VALUE ITSELF from the paper page the paper value stands on: every row whose label names the reference
   quantity (`names`: the row's WHOLE folded label EQUALS the rule's reference words, after a small table of standard engineering
   abbreviations; never containment) and whose start is proven (`page_rows`: a label that may go on from the line above is not
   read), one figure with a unit in the cell beside it; the name on more than one row gives no verdict. The judge's `limit_quote` / `limit_page` only
   says which quote it took: code verifies it is on that page and reads its printed figure and label.
3. CODE COMPUTES THE LIMIT AND COMPARES (`decide`), converting units with the app's unit code (`claims.normalise`). Gauge and absolute
   are never joined; a percent or a factor of an absolute pressure, or of a temperature, is not computed; a temperature margin only in
   one unit. A result within the conversion band of the limit after a unit conversion is not decided.

THE VERDICT RULE. Pass / Fail by code ONLY when the reference value is read from a row of the SAME page whose label names the rule's
reference quantity, and only one such value is stated there. Otherwise, when the judge pointed at a verified paper value, it is a
CALCULATION BY CODE ("calculated", as `relations`): the computed limit, the paper value and the formula, the AI's pairing "to be
checked", never a Pass or a Fail. Two different named values on the page, a reference code cannot read, a condition: no comparison,
and the reason is said (`not_compared`). The paper value is the judge's, verified in its quote, exactly as for an absolute limit
(`steps._numbers`); a Pass / Fail also needs the paper value's own row to pass the page row whitelist and name the rule's subject
exactly (`code_numbers.row_blocked`, `page_rows`), else it is a calculation; when the judge gave no numbers, code reads it only
from such a row.

Pure: no model, no database, no network. General: nothing here names a kind of paper, an equipment type, a standard or a field; the
abbreviation table holds standard engineering spellings only. Behind A10's way-back switch (`updates.numeric_checks`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import (
    page_rows as PR,
)  # the one reading of a page's rows a code verdict may rest on

#: `code_compare.read_from` of a calculation whose reference value the AI chose (never a Pass or a Fail).
AI_REFERENCE = "verified paper quotes, the reference value chosen by the AI"
CALCULATED = "calculated"
#: The code-note words (`not_compared._FROM_NOTES` reads their starts back). Code's own fixed words: never the paper's or the rule's.
NO_REFERENCE = "the rule's limit is relative to another value of the paper, and code read no value of it on the paper value's page"
SEVERAL = "the rule's limit is relative to another value of the paper, and the page states that value on more than one row"
CONDITION = "the rule's relative limit holds a condition or another figure; code does not decide whether it applies"
UNNAMED = "the rule's relative limit does not name the value it is relative to"
AMBIGUOUS = "the rule's relative limit gives a percentage and an amount without saying which one counts"
BELOW = "the rule's relative limit is a margin below another value; code does not decide which way its words bound it"
SAME_VALUE = "the paper value is the rule's reference value itself"
TO_BE_CHECKED = "The AI chose which paper value is the reference: to be checked; a calculation by code, not a Pass or a Fail"
COMPUTED = "code computed the rule's relative limit"

_NUM = r"\d+(?:[.,]\d+)?"
_PCT = r"(?P<{n}>" + _NUM + r")\s*(?:%|per\s*cent\b|percent\b)"
_UNIT = "[A-Za-z" + chr(0xB0) + chr(0xB5) + r"][\w/" + chr(0xB0) + r"]*(?:\s?\([ga]\))?"
#: An offset with its unit, and the same offset in a second unit in brackets ("100 kPa (15 psi)").
_OFF = (
    r"(?P<off>"
    + _NUM
    + r")\s?(?P<ou>"
    + _UNIT
    + r")(?:\s*\(\s*"
    + _NUM
    + r"\s?"
    + _UNIT
    + r"\s*\))?"
)
_PICK = r"(?:\s*,?\s*whichever\s+is\s+(?P<pick>greater|larger|higher|more|less|lower|smaller)\s*,?)?"
_ABOVE = r"above|over|higher\s+than|greater\s+than|more\s+than|in\s+excess\s+of"
_BELOW = r"below|under|lower\s+than|less\s+than"
_THE = r"(?:the\s+|a\s+|an\s+)?"
_REF = r"(?P<ref>[^.;:,()\[\]]+)"
_SHAPES = (
    ("share", re.compile(_PCT.format(n="pct") + r"\s+of\s+" + _THE + _REF, re.IGNORECASE)),
    ("times", re.compile(r"(?P<k>" + _NUM + r")\s*(?:times|x|" + chr(0xD7) + r")\s+" + _THE + _REF, re.IGNORECASE)),
    ("margin", re.compile(
        r"(?:" + _PCT.format(n="pct") + r"\s+(?:or|and)\s+" + _OFF + r"|" + _OFF.replace("off>", "off2>").replace("ou>", "ou2>")
        + r"\s+(?:or|and)\s+" + _PCT.format(n="pct2") + r"|" + _PCT.format(n="pct3") + r"|"
        + _OFF.replace("off>", "off3>").replace("ou>", "ou3>") + r")" + _PICK
        + r"\s+(?P<dir>" + _ABOVE + r"|" + _BELOW + r")\s+" + _THE + _REF, re.IGNORECASE)),
)  # fmt: skip
#: Words that end the reference's name ("the maximum allowable working pressure of the vessel" -> "maximum allowable working
#: pressure"): a preposition or a conjunction that starts a qualifier, or a verb.
_STOP = frozenset({
    "of", "for", "at", "in", "on", "during", "when", "where", "which", "that", "and", "or", "with", "under", "to", "from",
    "by", "as", "if", "unless", "except", "whichever", "shall", "must", "should", "will", "may", "is", "are", "be", "than",
    "per"
})  # fmt: skip
#: Words that name no quantity: a rule whose reference is only these does not say what its limit is relative to.
_GENERIC = frozenset({
    "value", "values", "figure", "amount", "number", "it", "this", "that", "one", "same", "stated", "specified", "given",
    "said"
})  # fmt: skip


#: A clause number that opens a rule quote ("7.1.2.3 The ...") is not a figure of its sentence.
_CLAUSE_NUMBER = re.compile(r"^\s*\d+(?:\.\d+)+\s+")
_SENTENCE_END = re.compile(r"(?<=[.;!?])\s+(?=[A-Z0-9])")
_NOTE_REF = PR.NOTE_REF
fold = PR.fold
unit_only = PR.unit_only


@dataclass(frozen=True)
class Shape:
    """A relative limit the rule's verified words state."""

    kind: str  # "share" (P % of ref), "times" (k x ref), "margin" (ref +/- the margin)
    op: str  # "<=", ">=", "<", ">"
    percent: float | None
    factor: float | None
    offset: tuple[str, str] | None  # (printed figure, unit) of an amount margin
    pick: str  # "greater" | "less" | "" (one part only)
    sign: int  # +1 above, -1 below; 0 for share and times
    reference: str  # the rule's own words naming the reference quantity


@dataclass(frozen=True)
class Figure:
    value: str  # as printed
    unit: str
    page: int
    label: str  # the row's label, as printed
    named: bool  # the label names the rule's reference quantity (`names`)


def _num(text: str) -> float:
    from app import numparse

    got = numparse.parse_value(str(text))
    if got is None:
        raise ValueError(text)
    return float(got)


# ------------------------------------------------------------------ 1. the rule's words


def parse(rule_quote: str) -> Shape | str | None:
    """The relative limit the rule's verified words state (`Shape`); a reason (str) when they state one code does not read as a
    limit; None when the words state no relative limit at all (the absolute-limit path decides). Two relative limits:
    `CONDITION`. THE RULE SENTENCE WHITELIST (`rule_form.read`): the words must be the plain form (the subject, shall or must, one
    comparison of the closed list, then the relative amount and its reference, then the sentence's end), else its reason
    (`rule_form.CONDITION`, `rule_form.NOT_PLAIN`); the reference's name runs to the sentence's end (no "of the vessel", no
    qualifier after it)."""
    from . import rule_form as RF

    found: list[tuple[str, re.Match, str]] = []
    for sentence in _SENTENCE_END.split(_CLAUSE_NUMBER.sub("", str(rule_quote or ""))):
        hit = next(
            (
                (kind, m)
                for kind, rx in _SHAPES
                for m in rx.finditer(sentence)
                if _op_before(sentence[: m.start()])
            ),
            None,
        )
        if hit:
            found.append((hit[0], hit[1], sentence))
    if not found:
        return None
    if len(found) > 1:
        return CONDITION
    form = RF.read(rule_quote)
    if isinstance(form, str):
        return form
    kind, rx = found[0][0], dict(_SHAPES)[found[0][0]]
    m = rx.match(form.rest)
    if m is None or m.end() != len(form.rest):
        return RF.NOT_PLAIN
    ref, used = _reference_words(m.group("ref"))
    if used != len(m.group("ref").rstrip()):
        return RF.NOT_PLAIN  # the reference's name is followed by a qualifier ("of the vessel", "at 10 % overpressure")
    if not ref or re.search(r"\d", ref) or all(w in _GENERIC for w in ref.split()):
        return UNNAMED
    op = form.op
    g = m.groupdict()
    pct = next((g[k] for k in ("pct", "pct2", "pct3") if g.get(k)), None)
    off = next(
        ((g[k], g["ou" + k[3:]]) for k in ("off", "off2", "off3") if g.get(k)), None
    )
    pick = str(g.get("pick") or "").lower()
    if kind == "margin" and pct and off and not pick:
        return AMBIGUOUS
    if kind == "margin" and re.fullmatch(
        _BELOW, str(g.get("dir") or ""), re.IGNORECASE
    ):
        # "at least 10 % below X" bounds the margin's size (the value <= X - 10 %), "not lower than 7 % below X" bounds the value
        # (>= X - 7 %): the same words point opposite ways, so a margin below is never decided
        return BELOW
    return Shape(
        kind=kind,
        op=str(op),
        percent=_num(pct) if pct else None,
        factor=_num(g["k"]) if kind == "times" else None,
        offset=off if kind == "margin" else None,
        pick="greater" if pick in ("greater", "larger", "higher", "more") else "less" if pick else "",
        sign=(-1 if re.match(_BELOW, str(g.get("dir") or ""), re.IGNORECASE) else 1) if kind == "margin" else 0,
        reference=ref,
    )  # fmt: skip


def _op_before(before: str) -> str | None:
    """The comparison the words straight before an amount give ("at least", "shall not exceed", `_EXTRA`): one of < <= > >=."""
    from app import claims

    from .figure_words import _extra

    op = _extra(before) or claims.comparator_ending(before)
    return op if op in ("<=", ">=", "<", ">") else None


def _reference_words(text: str) -> tuple[str, int]:
    """(the words naming the reference, folded (`fold`), up to the first stop word; how many characters of `text` they take)."""
    out, used = [], 0
    for w in re.finditer(r"\S+", str(text or "")):
        if w.group().lower().strip(".,") in _STOP:
            break
        out.append(w.group())
        used = w.end()
    return (fold(" ".join(out)) if 0 < len(out) <= 6 else ""), used


def names(label: str, reference: str) -> bool:
    """Does a paper field label name the rule's reference quantity? Whole folded words (`page_rows.fold`), EQUAL (never
    containment: "minimum design temperature" is not "design temperature")."""
    a, b = fold(label), fold(reference)
    return bool(a) and a == b


# ------------------------------------------------------------------ 2. the reference value on the paper


def _figure(cell: str) -> tuple[str, str] | None:
    """(printed figure, unit) of a value cell holding ONE figure with a unit the app's unit code knows, stated (not approximate, not
    a bound, not a range, not left open); a note reference or a who-supplies note beside the figure is allowed. Else None."""
    from app import blank_markers, claims, numparse

    from .verify import quoted_value

    text = _NOTE_REF.sub(" ", str(cell or ""))
    if blank_markers.value_left_open(text):
        return None
    nums = [n for n in numparse.find_numbers(text) if n.value is not None]
    if len(nums) != 1 or not re.match(r"^\s*[-+]?\d", text):
        return None
    got = quoted_value(nums[0].value, text)
    if (
        not got
        or not got.get("unit")
        or (not claims.is_unit(got["unit"]) and got["unit"] != "%")
    ):
        return None
    if got.get("approx") or got.get("bound") or got.get("range") or got.get("op"):
        return None
    return str(got["value"]), str(got["unit"])


def on_page(
    pages: dict[int, str], page: int, reference: str
) -> tuple[list[Figure], int]:
    """(every figure of a row on `page` whose WHOLE label folds exactly to `reference` and whose start is proven
    (`page_rows.rows`), read by code from the page's own text; how many rows naming it code could not read: a start not
    proven, no single stated figure, or the name printed with no figure beside it ("MAWP   By Vendor"))."""
    text = pages.get(page) or ""
    want = fold(reference)
    got, unread = [], 0
    for row in PR.rows(text, **PR.around(pages, page)):
        if not PR.names(row.label, {want}):
            continue
        fig = _figure(row.value) if row.proven else None
        if fig:
            got.append(Figure(fig[0], fig[1], page, row.label.strip(), True))
        else:
            unread += 1
    unread += (
        PR.count(text, want) - len(got) - unread
    )  # the name printed with no figure beside it
    if len(PR.mentions(pages, want)) != 1:
        unread += 1  # the one-mention rule (`page_rows.mentions`): another line of the paper names the reference
    return got, unread


def from_limit_quote(
    nums: dict, pages: dict[int, str], reference: str
) -> Figure | None:
    """The judge's `limit_quote`, verified on its page (`verify.find_page`, `limit_page` a hint only), read by code from the page's
    ONE row that holds the whole quote (`page_rows.quote_rows`): that row's label and value, never the quote's leading words (a
    quote may cut a longer label short: "design pressure 5 barg" out of "Minimum design pressure 5 barg"). It names the reference
    only when code may decide on that row (`page_rows.decidable`). None when it is not on the paper, not one row holds it, or the
    row holds no single stated figure."""
    from .verify import find_page

    quote = str((nums or {}).get("limit_quote") or "")
    hint = nums.get("limit_page") if isinstance(nums.get("limit_page"), int) else None
    page = find_page(quote, pages, hint) if quote else None
    if page is None:
        return None
    text = pages.get(page) or ""
    found = PR.quote_rows(text, quote, **PR.around(pages, page))
    if len(found) != 1:
        return None
    row = found[0]
    fig = _figure(row.value)
    if not fig:
        return None
    named = PR.decidable(text, row, {fold(reference)}, pages)
    return Figure(fig[0], fig[1], page, row.label.strip(), named)


# ------------------------------------------------------------------ 3. compute and compare


def _norm(value: str, unit: str):
    from app import claims

    m = claims.normalise(str(value), str(unit))
    return m if m.normalized_value is not None else None


def _limit(shape: Shape, ref: Figure, paper_unit: str) -> tuple[float, str, str] | str:
    """(the limit in the paper value's normalised unit, its unit, the formula in words) or the reason code does not compute it."""
    from app import claims

    r = _norm(ref.value, ref.unit)
    p = _norm("1", paper_unit)
    if r is None or p is None:
        return "code could not compare: a unit is not one the app's unit code converts"
    if r.normalized_unit != p.normalized_unit:
        return "code could not compare: the reference value is another quantity than the paper value (unit)"
    if r.reference and p.reference and r.reference != p.reference:
        return "code could not compare: one pressure is gauge and the other absolute; they are never joined"
    if bool(r.reference) != bool(p.reference):
        return "code could not compare: only one pressure states gauge or absolute; no basis is guessed"
    temp = claims.unit_dimension(ref.unit) == "temperature"
    if temp and (shape.kind != "margin" or shape.percent is not None):
        return "code could not compare: a percentage or a factor of a temperature is not computed (unit scale)"
    if shape.kind != "margin" and r.reference == "absolute":
        return "code could not compare: a percentage or a factor of an absolute pressure is not computed (gauge basis unknown)"
    refv = _num(ref.value) if temp else float(r.normalized_value)
    # a row the label does not name it by (the AI's pairing): its own label is shown beside the figure
    said = "" if ref.named else f" ({ref.label})"
    shown = f"{ref.value} {ref.unit}{said} on page {ref.page}"
    if shape.kind == "share":
        return (
            refv * shape.percent / 100.0,
            r.normalized_unit,
            f"{_g(shape.percent)} % of {shape.reference} {shown}",
        )
    if shape.kind == "times":
        return (
            refv * shape.factor,
            r.normalized_unit,
            f"{_g(shape.factor)} x {shape.reference} {shown}",
        )
    parts, said = [], []
    if shape.percent is not None:
        if r.reference == "absolute":
            return "code could not compare: a percentage of an absolute pressure is not computed (gauge basis unknown)"
        parts.append(refv * shape.percent / 100.0)
        said.append(f"{_g(shape.percent)} %")
    if shape.offset is not None:
        o = _norm(*shape.offset)
        if o is None or o.normalized_unit != r.normalized_unit:
            return "code could not compare: the rule's amount is in a unit code does not put on the reference's scale"
        if o.reference:
            return "code could not compare: the rule's amount states gauge or absolute; a difference has no basis"
        if temp and claims._fold_unit(shape.offset[1]) != claims._fold_unit(ref.unit):
            return "code could not compare: a temperature margin is compared only in one unit"
        parts.append(_num(shape.offset[0]) if temp else float(o.normalized_value))
        said.append(f"{shape.offset[0]} {shape.offset[1]}")
    delta = (
        max(parts)
        if shape.pick == "greater"
        else min(parts)
        if shape.pick == "less"
        else parts[0]
    )
    which = (
        f"the {'greater' if shape.pick == 'greater' else 'less'} of {' and '.join(said)}"
        if len(parts) > 1
        else said[0]
    )
    side = "+" if shape.sign > 0 else "-"
    return (
        refv + shape.sign * delta,
        r.normalized_unit,
        f"{shape.reference} {shown} {side} {which}",
    )


def _g(x: float) -> str:
    return f"{x:.6g}"


def _in_unit(value: float, unit: str) -> float | None:
    p = _norm("1", unit)
    return (
        value / float(p.normalized_value)
        if p is not None and p.normalized_value
        else None
    )


def decide(shape: Shape, paper: dict, ref: Figure, verdict: bool) -> dict:
    """Code's comparison of the paper value (`verify.quoted_value` of the verified quote) with the limit computed from `ref`: a code
    comparison {"result": "pass"|"fail", ...} when `verdict`, else a calculation {"result": "calculated", ...}; "cannot" with the
    reason when code does not compute or decide it."""
    from app import claims

    from .verify import _PLAIN, CONVERTED_WITHIN, _cannot

    if (
        paper.get("approx")
        or paper.get("bound")
        or paper.get("range")
        or paper.get("op")
    ):
        return _cannot(
            "the paper value is approximate, a bound or a range; code does not compare it with a computed limit"
        )
    pu = str(paper.get("unit") or "")
    if claims.unit_dimension(pu) == "temperature" and claims._fold_unit(
        pu
    ) != claims._fold_unit(ref.unit):
        return _cannot("a temperature margin is compared only in one unit")
    got = _limit(shape, ref, pu)
    if isinstance(got, str):
        return _cannot(got.split(": ", 1)[-1])
    limit, _canon, formula = got
    pn = _norm(paper["value"], pu)
    if pn is None:
        return _cannot("the paper value's unit is not one the app's unit code converts")
    temp = claims.unit_dimension(pu) == "temperature"
    pv = _num(paper["value"]) if temp else float(pn.normalized_value)
    limit_shown = limit if temp else _in_unit(limit, pu)
    if limit_shown is None:
        return _cannot("the paper value's unit is not one the app's unit code converts")
    converted = any(
        claims._fold_unit(u) != claims._fold_unit(pu)
        for u in [ref.unit, *([shape.offset[1]] if shape.offset else [])]
    )
    words = f"{paper['value']} {pu} {shape.op} {_g(limit_shown)} {pu}".strip()
    head = f"{COMPUTED}: {formula} = {_g(limit_shown)} {pu}"
    base = {
        "op": shape.op,
        "paper": [_num(paper["value"]), pu],
        "rule": [float(_g(limit_shown)), pu],
        "relative": {"kind": shape.kind, "reference": shape.reference, "reference_value": [ref.value, ref.unit, ref.page],
                     "reference_label_names_it": ref.named, "formula": formula},
    }  # fmt: skip
    if not verdict:
        return {
            **base,
            "result": CALCULATED,
            "computed": [round(limit_shown, 6), pu],
            "stated": [_num(paper["value"]), pu],
            "difference": round(_num(paper["value"]) - limit_shown, 6),
            "tolerance": None,
            "read_from": AI_REFERENCE,
            "why": f"{head}. The paper states {paper['value']} {pu}. {TO_BE_CHECKED}.",
        }
    if converted and abs(pv - limit) <= CONVERTED_WITHIN * max(abs(limit), 1e-12):
        return _cannot(
            f"{head}; the paper value is within the unit conversion band of it, so code does not decide"
        )
    eps = 1e-9 * max(1.0, abs(limit))
    ok = {
        "<=": pv <= limit + eps,
        ">=": pv >= limit - eps,
        "<": pv < limit - eps,
        ">": pv > limit + eps,
    }.get(shape.op)
    if ok is None or shape.op not in _PLAIN:
        return _cannot(f"operator {shape.op!r} is not one code compares")
    return {
        **base,
        "result": "pass" if ok else "fail",
        "why": f"{words}: {'true' if ok else 'false'} ({head})",
    }


def attempt(
    nums: dict | None,
    paper: dict,
    quote: str,
    rule_quote: str,
    paper_doc,
    page: int | None,
    notes: list[str],
):
    """(label, comparison) for a paper value checked against a held rule whose limit is relative to another value of the paper, or
    None when the rule states no relative limit (or the paper value is itself a percentage: compared as the rule writes it). The
    label: Met / Not met on a code comparison (the verdict rule above); a Question on a calculation by code or when code does not
    compare (the reason in `notes`). Off (`updates.numeric_checks`): None, as before."""
    from .figure_words import on

    shape = parse(rule_quote) if on() else None
    if shape is None:
        return None
    from app import claims

    if claims.unit_dimension(str(paper.get("unit") or "")) == "percent":
        return None
    if isinstance(shape, str):
        notes.append(shape)
        return "Question", None
    if paper_doc is None or page is None:
        notes.append(NO_REFERENCE)
        return "Question", None
    pages = paper_doc.pages
    named, unread = on_page(pages, page, shape.reference)
    judged = from_limit_quote(nums or {}, pages, shape.reference) if nums else None
    if (
        judged
        and judged.named
        and judged.page == page
        and not any(_same(judged, f) for f in named)
    ):
        named.append(judged)
    distinct = []
    for f in named:
        if not any(_same(f, d) for d in distinct):
            distinct.append(f)
    if (
        len(named) > 1
    ):  # the name on more than one row of the page, even with one figure: code never chooses (`page_rows`)
        notes.append(SEVERAL)
        return "Question", None
    if distinct and not unread:
        # the paper value's own row must pass the same whitelist, naming the rule's subject (`code_numbers.row_blocked`): else the
        # AI chose which row is the paper value, and the result is a calculation by code, never a Pass or a Fail
        from .code_numbers import row_blocked

        ref, verdict = (
            distinct[0],
            row_blocked(rule_quote, quote, paper_doc, page) is None,
        )
    elif judged:
        ref, verdict = judged, False
    else:
        notes.append(NO_REFERENCE)
        return "Question", None
    if _same_row(quote, shape.reference):
        notes.append(SAME_VALUE)
        return "Question", None
    cmp_ = decide(shape, paper, ref, verdict)
    if cmp_["result"] == "cannot":
        notes.append("code could not compare: " + cmp_["why"].replace(";", ","))
        return "Question", cmp_
    if cmp_["result"] == CALCULATED:
        notes.append(cmp_["why"].replace(";", ","))
        return "Question", cmp_
    cmp_["read_from"] = "verified quotes"
    notes.append("code compared: " + cmp_["why"].replace(";", ","))
    return {"pass": "Met", "fail": "Not met"}[cmp_["result"]], cmp_


def _same(a: Figure, b: Figure) -> bool:
    from .verify import CONVERTED_WITHIN

    x, y = _norm(a.value, a.unit), _norm(b.value, b.unit)
    if (
        x is None
        or y is None
        or x.normalized_unit != y.normalized_unit
        or x.reference != y.reference
    ):
        return False
    return abs(x.normalized_value - y.normalized_value) <= CONVERTED_WITHIN * max(
        abs(y.normalized_value), 1e-12
    )


def _same_row(quote: str, reference: str) -> bool:
    """The paper value's own field label (the quote's words before its first figure) names the rule's reference quantity: the judge
    quoted the reference row as the value."""
    m = re.search(r"[-+]?\d", str(quote or ""))
    return bool(m) and names(str(quote)[: m.start()], reference)


def code_read(
    it: dict,
    nums,
    quote: str,
    notes: list[str],
    paper_doc,
    deferred: bool,
    page: int | None,
):
    """When the judge gave no numbers on a held rule's point: the paper value read by code from the verified quote (its ONE figure
    with a unit) only when the page's ONE row holding the quote names the rule's subject exactly and its start is proven
    (`code_numbers.row_blocked`: the label is the page row's, never the quote's words), then
    `attempt` (no judge's limit quote: the reference is read from the page only). Only a code comparison is recorded: anything
    else is None (not tried, the AI's label stands). Off (`updates.numeric_checks`): None."""
    from app import claims

    from .code_numbers import row_blocked
    from .figure_words import on
    from .verify import quoted_value

    rule_quote = str(it.get("rule_quote") or "")
    if nums or deferred or not quote or it.get("source") != "held standard" or not on():
        return None
    shape = parse(rule_quote)
    if not isinstance(shape, Shape):
        return None
    figures = [
        m
        for m in claims.extract_measurements(quote)
        if m.raw_unit and claims.is_unit(m.raw_unit)
    ]
    if len(figures) != 1 or claims.unit_dimension(figures[0].raw_unit) == "percent":
        return None
    paper = quoted_value(figures[0].raw_value, quote)
    if (
        not paper
        or not paper.get("unit")
        or row_blocked(rule_quote, quote, paper_doc, page) is not None
    ):
        return None
    tried: list[str] = []
    got = attempt(None, paper, quote, rule_quote, paper_doc, page, tried)
    if (
        got is None
        or not isinstance(got[1], dict)
        or got[1].get("result") not in ("pass", "fail")
    ):
        return None  # without the judge's pairing, only a code comparison is recorded
    notes.extend(tried)
    return got
