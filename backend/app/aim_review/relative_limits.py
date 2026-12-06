"""A HELD RULE'S LIMIT RELATIVE TO ANOTHER VALUE OF THE PAPER, COMPUTED AND COMPARED BY CODE (owner, 7 Dec 2026: "every point where
the rule book is held AND its words state a numeric limit AND the paper gives the value must be compared by code").

A rule often states its limit relative to another value the paper gives (invented examples): "the set pressure shall not exceed 110 %
of the maximum allowable working pressure", "the test pressure shall be at least 1.3 times the design pressure", "the setting shall be
at least 10 % or 100 kPa (15 psi), whichever is greater, above the maximum operating pressure". Before this module the AI computed the
limit and code refused it (the limit is not in the rule's words; a percentage of another value is not paired). Now:

1. CODE READS THE RULE'S VERIFIED WORDS (`parse`): the comparison words (the app's one vocabulary, `claims.comparator_ending`, before
   the amount), the amount (a percent "of", a factor "times", or a margin "above" / "below": a percent, an offset with its unit, or
   both with "whichever is greater / less"), and the words naming the REFERENCE quantity. A sentence with any other figure, or a
   condition word (if, unless, except, when, where, provided), is not read as a limit: the limit may not apply (`CONDITION`).
2. CODE READS THE REFERENCE VALUE ITSELF from the paper page the paper value stands on: every row whose label names the reference
   quantity (`names`: the folded label EQUALS the rule's reference words, whole words, after a small table of standard engineering
   abbreviations; never containment), one figure with a unit in the cell beside it. The judge's `limit_quote` / `limit_page` only
   says which quote it took: code verifies it is on that page and reads its printed figure and label.
3. CODE COMPUTES THE LIMIT AND COMPARES (`decide`), converting units with the app's unit code (`claims.normalise`). Gauge and absolute
   are never joined; a percent or a factor of an absolute pressure, or of a temperature, is not computed; a temperature margin only in
   one unit. A result within the conversion band of the limit after a unit conversion is not decided.

THE VERDICT RULE. Pass / Fail by code ONLY when the reference value is read from a row of the SAME page whose label names the rule's
reference quantity, and only one such value is stated there. Otherwise, when the judge pointed at a verified paper value, it is a
CALCULATION BY CODE ("calculated", as `relations`): the computed limit, the paper value and the formula, the AI's pairing "to be
checked", never a Pass or a Fail. Two different named values on the page, a reference code cannot read, a condition: no comparison,
and the reason is said (`not_compared`). The paper value is the judge's, verified in its quote, exactly as for an absolute limit
(`steps._numbers`); when the judge gave no numbers, code reads it only when the quote's field label holds every word of the rule's
subject (`code_numbers.names_subject`).

Pure: no model, no database, no network. General: nothing here names a kind of paper, an equipment type, a standard or a field; the
abbreviation table holds standard engineering spellings only. Behind A10's way-back switch (`updates.numeric_checks`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: `code_compare.read_from` of a calculation whose reference value the AI chose (never a Pass or a Fail).
AI_REFERENCE = "verified paper quotes, the reference value chosen by the AI"
CALCULATED = "calculated"
#: The code-note words (`not_compared._FROM_NOTES` reads their starts back). Code's own fixed words: never the paper's or the rule's.
NO_REFERENCE = "the rule's limit is relative to another value of the paper, and code read no value of it on the paper value's page"
SEVERAL = "the rule's limit is relative to another value of the paper, and the page states that value more than once with different figures"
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


def _owner_tail(tail: str) -> bool:
    """What follows the reference's name in its sentence is nothing, or only whose value it is ("of the vessel", "of the protected
    equipment"): no other stop word ("for the fire case", "of the vessel during start-up", "at 10 % overpressure" may limit when the
    rule applies)."""
    words = [w.lower().strip(".,;!'\"") for w in str(tail or "").split()]
    words = [w for w in words if w]
    if not words:
        return True
    if words[0] != "of":
        return False
    rest = [w for w in words[1:] if w not in ("the", "a", "an", "its", "each")]
    return bool(rest) and not any(w in _STOP for w in rest)


_CONDITION_WORDS = re.compile(
    r"\b(?:if|unless|except|when|where|whereas|provided)\b", re.IGNORECASE
)
#: Standard engineering abbreviations, word by word (after folding: dots and hyphens are spaces) and as whole acronyms. A label and
#: the rule's reference name the same quantity only when their expanded words are EQUAL.
_WORD = {
    "max": "maximum", "maxm": "maximum", "min": "minimum", "allow": "allowable", "allw": "allowable", "op": "operating",
    "oper": "operating", "operat": "operating", "press": "pressure", "pr": "pressure", "temp": "temperature", "wkg": "working",
    "des": "design", "dsgn": "design",
}  # fmt: skip
_ACRONYM = {
    "mawp": "maximum allowable working pressure",
    "maop": "maximum allowable operating pressure",
    "mop": "maximum operating pressure",
    "mdmt": "minimum design metal temperature",
}
#: A clause number that opens a rule quote ("7.1.2.3 The ...") is not a figure of its sentence.
_CLAUSE_NUMBER = re.compile(r"^\s*\d+(?:\.\d+)+\s+")
_SENTENCE_END = re.compile(r"(?<=[.;!?])\s+(?=[A-Z0-9])")
#: A note reference inside a cell ("(Note 3)", "Note - 2, 4") is not a figure of the value.
_NOTE_REF = re.compile(
    r"\(?\s*\bnotes?\b\s*[-.:"
    + chr(0x2013)
    + r"]?\s*\d+(?:\s*(?:,|&|and)\s*\d+)*\s*\)?",
    re.IGNORECASE,
)
_CELLS = re.compile(r"\s{2,}|\t|\s\|\s")
_LABEL_TAIL = re.compile(r"[\s:=]+$")
_ROW_NUMBER = re.compile(r"^\s*\d{1,3}[.)]?\s+(?=[A-Za-z])")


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
    limit (a condition or another figure in its sentence, no reference named, a percent and an amount without "whichever"); None
    when the words state no relative limit at all (the absolute-limit path decides). Two relative limits: `CONDITION`."""
    from app import numparse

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
    kind, m, sentence = found[0]
    op = _op_before(sentence[: m.start()])
    ref, used = _reference_words(m.group("ref"))
    end = (
        m.start("ref") + used
    )  # the limit's words end with the reference's name: "at 10 % overpressure" after it is a condition
    inside = [
        n
        for n in numparse.find_numbers(sentence)
        if n.value is not None and not (m.start() <= n.start < end)
    ]
    if inside or _CONDITION_WORDS.search(sentence) or not _owner_tail(sentence[end:]):
        return CONDITION
    if not ref or re.search(r"\d", ref) or all(w in _GENERIC for w in ref.split()):
        return UNNAMED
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


def fold(text: str) -> str:
    """Lower case, a possessive and a trailing bracketed unit dropped, dots / hyphens / slashes as spaces, abbreviations expanded
    word by word (`_WORD`) and as whole acronyms (`_ACRONYM`): two names of one quantity fold to the same words."""
    from app import claims

    t = str(text or "").strip()
    t = _ROW_NUMBER.sub("", t)
    bracket = re.search(r"\(\s*([^()]{1,12})\s*\)\s*$", t)
    if bracket and (
        bracket.group(1).strip() == "%" or claims.is_unit(bracket.group(1).strip())
    ):
        t = t[: bracket.start()]
    t = _LABEL_TAIL.sub("", t).lower()
    t = re.sub("['" + chr(0x2019) + r"]s\b", "", t)
    words = [w for w in re.split(r"[\s.\-/]+", t) if w]
    out: list[str] = []
    for w in words:
        out.extend((_ACRONYM.get(w) or _WORD.get(w) or w).split())
    return " ".join(out)


def names(label: str, reference: str) -> bool:
    """Does a paper field label name the rule's reference quantity? Whole folded words, EQUAL (never containment: "minimum design
    temperature" is not "design temperature")."""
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


def unit_only(cell: str) -> str:
    """The unit a cell holding only a unit prints ("barg", "(psig)", "%"), else ""."""
    from app import claims

    inner = re.fullmatch(r"\(?\s*([^()\d]{1,12}?)\s*\)?", str(cell or "").strip())
    u = inner.group(1).strip() if inner else ""
    return u if u and (u == "%" or claims.is_unit(u)) else ""


def _rows(text: str) -> list[tuple[str, str, str]]:
    """(label, value text, line) of every cell of a page that starts with a figure: its label is the words before the figure in its
    own cell ("Set pressure 615 psig") or the cell before it, past a cell holding only a unit ("Set pressure | barg | 12"); a value
    with no unit of its own takes the unit its label or unit cell prints ("Set pressure (barg) 12"). A value cell followed by another
    figure (a second value of the row, "20 barg   25 barg") gives the value text "" (unreadable): a row number of the sheet's other
    half (a bare number followed by a label) is not a second value. A label with no row number of its own under a line holding only
    words (`_words_only`) may be the end of a name wrapped from that line ("Maximum" / "Operating pressure 10 barg"): unreadable."""
    from app import claims

    out, above = [], ""
    for line in str(text or "").splitlines():
        cells = [c.strip() for c in _CELLS.split(line.strip()) if c.strip()]
        if not cells:
            continue
        wrapped, above = _words_only(above), line
        for i, cell in enumerate(cells):
            m = re.search(r"[-+]?\d", cell)
            if m is None:
                continue
            head, value, unit, k = cell[: m.start()], cell[m.start() :], "", i
            if not re.search(r"[A-Za-z]", head):
                if m.start() or i == 0:
                    continue
                k = i - 1
                unit = unit_only(cells[k])
                if unit and k > 0:
                    k -= 1
                if not re.search(r"[A-Za-z]", cells[k]) or unit_only(cells[k]):
                    continue
                head = cells[k]
            bracket = re.search(r"\(\s*([^()\d]{1,12}?)\s*\)\s*[:=]?\s*$", head)
            unit = unit or (unit_only(bracket.group(1)) if bracket else "")
            if unit and not any(x.raw_unit for x in claims.extract_measurements(value)):
                value = re.sub(
                    r"^([-+]?\d+(?:[.,]\d+)?)",
                    lambda x, u=unit: f"{x.group(1)} {u}",
                    value,
                )
            nxt = cells[i + 1] if i + 1 < len(cells) else ""
            after = cells[i + 2] if i + 2 < len(cells) else ""
            row_number = re.fullmatch(r"\d{1,3}", nxt) and re.match(r"[A-Za-z]", after)
            if (
                re.match(r"[-+]?\d", nxt)
                and not row_number
                and not _NOTE_REF.fullmatch(nxt)
            ):
                value = ""  # two values in one row: never chosen
            if _part_of_label(cells[k - 1] if k else "", head):
                value = ""  # the label may go on in the cell or line before it: never read as the whole name
            numbered = bool(_ROW_NUMBER.match(head)) or bool(
                k and re.fullmatch(r"\d{1,3}[.)]?", cells[k - 1])
            )
            if wrapped and not numbered:
                value = ""  # the line above may hold the start of this label: never read as the whole name
            out.append((head, value, line))
    return out


def _words_only(line: str) -> bool:
    """Does a page line hold only words: one cell (past a row number) with a letter and no figure with a unit ("Maximum",
    "Vessel A", "Upset case:", "3   Maximum")? Such a line may be the start of a label wrapped onto the next line, whatever the
    case of that line's first letter."""
    from app import claims

    cells = [c.strip() for c in _CELLS.split(str(line or "").strip()) if c.strip()]
    if cells and re.fullmatch(r"\d{1,3}[.)]?", cells[0]):
        cells = cells[1:]
    if len(cells) != 1:
        return False
    cell = _ROW_NUMBER.sub("", cells[0])
    return bool(re.search(r"[A-Za-z]", cell)) and not any(
        m.raw_unit and claims.is_unit(m.raw_unit)
        for m in claims.extract_measurements(cell)
    )


def _part_of_label(before: str, head: str) -> bool:
    """Can the label `head` be the end of a longer name: the cell before it holds words that are not a value, a row number, a unit
    or a note ("Minimum | Design pressure | 5 barg"), or it starts with a small letter (a name wrapped from the line above:
    "Maximum" / "operating pressure 10 barg")?"""
    first = re.search(r"[A-Za-z]", _ROW_NUMBER.sub("", head))
    if first and first.group().islower():
        return True
    b = str(before or "").strip()
    return bool(
        re.search(r"[A-Za-z]", b)
        and not re.match(r"[-+]?\d", b)
        and not unit_only(b)
        and not _NOTE_REF.fullmatch(b)
    )


def on_page(
    pages: dict[int, str], page: int, reference: str
) -> tuple[list[Figure], int]:
    """(every figure of a row on `page` whose label names `reference` (`names`), read by code from the page's own text; how many
    such rows code could not read as one stated figure)."""
    got, unread = [], 0
    for label, cell, _line in _rows(pages.get(page) or ""):
        if names(label, reference):
            fig = _figure(cell)
            if fig:
                got.append(Figure(fig[0], fig[1], page, label.strip(), True))
            else:
                unread += 1
    # a cell naming the reference with no figure beside it ("MAWP   By Vendor"): a value of it code cannot read
    for line in str(pages.get(page) or "").splitlines():
        cells = [c.strip() for c in _CELLS.split(line.strip()) if c.strip()]
        for i, cell in enumerate(cells):
            if names(cell, reference):
                rest = [c for c in cells[i + 1 : i + 3] if not unit_only(c)]
                if not rest or not re.match(r"[-+]?\d", rest[0]):
                    unread += 1
    return got, unread


def from_limit_quote(
    nums: dict, pages: dict[int, str], reference: str
) -> Figure | None:
    """The judge's `limit_quote`, verified on its page (`verify.find_page`, `limit_page` a hint only), read by code from the page's
    OWN row that holds it (`_rows`): that row's label and value, never the quote's leading words (a quote may cut a longer label
    short: "design pressure 5 barg" out of "Minimum design pressure 5 barg"). None when it is not on the paper, not one row holds
    it, or the row holds no single stated figure."""
    from .verify import find_page

    quote = str((nums or {}).get("limit_quote") or "")
    hint = nums.get("limit_page") if isinstance(nums.get("limit_page"), int) else None
    page = find_page(quote, pages, hint) if quote else None
    m = re.search(r"[-+]?\d", quote)
    if page is None or m is None:
        return None
    want, whole = _flat(quote[m.start() :]), _flat(quote)
    rows = {
        (label.strip(), cell)
        for label, cell, line in _rows(pages.get(page) or "")
        if cell and _flat(cell).startswith(want) and whole in _flat(line)
    }
    if len(rows) != 1:
        return None
    label, cell = rows.pop()
    fig = _figure(cell)
    if not fig:
        return None
    return Figure(fig[0], fig[1], page, label, names(label, reference))


def _flat(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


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
    if len(distinct) > 1:
        notes.append(SEVERAL)
        return "Question", None
    if distinct and not unread:
        ref, verdict = distinct[0], True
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
    with a unit) only when the quote's field label holds every word of the rule's subject (`code_numbers.names_subject`), then
    `attempt` (no judge's limit quote: the reference is read from the page only). Only a code comparison is recorded: anything
    else is None (not tried, the AI's label stands). Off (`updates.numeric_checks`): None."""
    from app import claims

    from .code_numbers import names_subject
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
        or not names_subject(rule_quote, quote, figures[0].raw_value)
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
