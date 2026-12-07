"""THE ONE READING OF A PAPER PAGE'S ROWS THAT A CODE VERDICT MAY REST ON (review of #2176, third round of the same fault kind: a
label wrapped over two lines or split over two cells was joined to the rule's quantity, and code gave a false Pass or Fail).

POSITIVE EVIDENCE ONLY. Code decides Pass / Fail for a paper value, or reads a reference value for a relative limit, only from a
row of the PAGE (never from a quote's words) whose label is read whole and whose start is proven:

* THE WHOLE LABEL: every word cell from the row's start (the line's start, a row number, or the cell after a value or a note
  reference) up to the value cell, with the words before the figure in the value's own cell ("Minimum   Design pressure   5 barg"
  is labelled "Minimum Design pressure", never "Design pressure").
* A PROVEN START (`Row.proven`): the line above (the previous non-blank line of the page) ends in a value (a figure with a unit,
  a note reference or a unit cell after it allowed) and every row on it is simple; or the row carries its own row number and so
  does the line above, which holds a value with a unit and does not end in a words-only cell; or it is the first line of the
  paper's first page. Anything else (a line above holding only words, "Maximum"; a line ending in words, "Set pressure   10 barg
  Maximum"; a row number on the continuation line only) may hold the start of the label: no verdict.
* EXACT NAMES (`fold`): a label names a quantity only when its folded words EQUAL the quantity's folded words. Folding is case and
  spacing (dots, hyphens and slashes are spaces), one trailing ":", "=" or "." dropped, a trailing bracketed unit dropped (it is
  the value's unit: it is read as such, and gauge and absolute are never joined by the unit code), and the standard engineering
  abbreviations expanded word for word (a whole-word alias table, `_WORD`, `_ACRONYM`). Nothing else is trimmed; no containment.
* ONE ROW: a name printed on more than one row of the page (`count`) gives no verdict.
* ONE MENTION (review of #2176, eleventh round, `mentions`): exactly one line of the WHOLE paper may hold the quantity's folded words
  (any order, any place), and it is the decided row. A second mention anywhere (a qualified row, a note, another page) gives no
  verdict. A datasheet for several tags repeats its rows per tag: it gets no code verdict (WEAK, accepted for now).
* THE PLAIN ROW FORM (review of #2176, fifth round: WHITELIST, `_plain`): one row on its line, one label cell, a bracket only as a
  unit of the value's own dimension (never "(min)", "(max)" or one letter), exactly one figure and its unit, nothing after it but
  a note reference; a page's first line is proven only on the paper's first page (`around`), and two numbered lines only when
  the line above holds a value with a unit.
* A CLOSED ROW (`_open_below`): the line below (or the next page's first line) closes the row only when it opens with a complete
  simple row that is a field of its own by positive evidence (`_closes`): a value of a different dimension, or a label ending in
  a noun naming its quantity whole. "Upset   30 barg" under "Design pressure   20 barg" may be a case of that field: no verdict.

A missed join is WEAK, a false join is WRONG: a row under a heading stays undecided by design (the line keeps the AI's label, or
a calculation by code with the AI's pairing, to be checked). Pure: no model, no database, no network."""

from __future__ import annotations

import re
from dataclasses import dataclass

CELLS = re.compile(r"\s{2,}|\t|\s\|\s")
#: A row number that opens a cell ("1 Set pressure", "12. Design pressure").
ROW_NUMBER = re.compile(r"^\s*\d{1,3}[.)]?\s+(?=[A-Za-z])")
_ROW_NO_CELL = re.compile(r"\d{1,3}[.)]?")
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
#: A value cell that is exactly ONE figure and its unit (a note reference after it allowed): "12 barg", "-46 °C", "40 mm (Note 2)".
_FIGURE_UNIT = re.compile(
    r"[-+]?\d+(?:[.,]\d+)?\s?(?P<u>%|[A-Za-z"
    + chr(0xB0)
    + chr(0xB5)
    + r"][\w/"
    + chr(0xB0)
    + r"]*(?:\s?\([ga]\))?)"
)
_FIGURE_END = re.compile(r"[-+]?\d+(?:[.,]\d+)?\s*\(?\s*([^\s\d()]{1,12})\s*\)?\s*$")


@dataclass(frozen=True)
class Row:
    label: str  # the row's whole label, as printed (its word cells joined by one space)
    value: str  # the value cell ("" when the row holds two values: never chosen), a unit printed apart joined to it
    line: str  # the page line
    proven: bool  # the row's start is proven (module docstring)


def cells(line: str) -> list[str]:
    return [c.strip() for c in CELLS.split(str(line or "").strip()) if c.strip()]


def unit_only(cell: str) -> str:
    """The unit a cell holding only a unit prints ("barg", "(psig)", "%"), else ""."""
    from app import claims

    inner = re.fullmatch(r"\(?\s*([^()\d]{1,12}?)\s*\)?", str(cell or "").strip())
    u = inner.group(1).strip() if inner else ""
    return u if u and (u == "%" or claims.is_unit(u)) else ""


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
    """A name's folded words (module docstring, EXACT NAMES): two printed names of one quantity fold to the same words."""
    words = printed_words(text)
    out: list[str] = []
    for w in words:
        out.extend((_ACRONYM.get(w) or _WORD.get(w) or w).split())
    return " ".join(out)


def _row_number(cs: list[str], i: int) -> bool:
    """Is cell i a row number: a bare number of up to three digits followed by a cell that starts with a letter and is not a
    unit ("20   barg" is a value)."""
    return bool(
        _ROW_NO_CELL.fullmatch(cs[i])
        and i + 1 < len(cs)
        and re.match(r"[A-Za-z]", cs[i + 1])
        and not unit_only(cs[i + 1])
    )


def opens_with_row_number(text: str) -> bool:
    """Does a cell or a quote open with a row number ("1 Set pressure"), not a value ("20 barg By Vendor")?"""
    from app import claims

    m = ROW_NUMBER.match(str(text or ""))
    word = re.match(r"[^\s(]+", str(text or "")[m.end() :]) if m else None
    return bool(m) and not (word and claims.is_unit(word.group()))


def _has_unit_figure(text: str) -> bool:
    """Does `text` END with a figure and a unit the app's unit code knows, a note reference after it allowed ("12 barg", "40 mm
    (Note 2)")?"""
    from app import claims

    m = _FIGURE_END.search(NOTE_REF.sub(" ", str(text or "")).rstrip())
    return bool(m) and (m.group(1) == "%" or claims.is_unit(m.group(1)))


@dataclass(frozen=True)
class _Line:
    rows: list[Row]
    starts: list[int]  # the cell index each row starts at
    numbered_rows: list[bool]  # each row opens with its own row number
    numbered: bool  # the line opens with a row number
    ends_in_value: bool  # it ends in a value with a unit (past note references and unit cells) and every row on it is simple
    open_tail: bool  # its last cell holds only words, not right after a row number
    has_value: bool  # some row on it holds a figure with a unit
    plain: bool  # its one row is in the plain form code decides on (`_plain`)
    opens_row: bool  # it opens with a complete simple row at its first cell (`_opens_row`): it does not go on with a label above


def _simple(cs: list[str], found: list[list]) -> bool:
    """Is every row of the line complete and simple, so the line may prove the next row's start (review of #2176, a sheet in
    two halves): each label is ONE word cell, or the words before the figure in the value's own cell; no value cell may be the other
    half's row number ("Maximum   45   Design temp   200 degC": 45 may close a label with no value); and no word cell stands outside
    a row (a label with no value, closed by a note or by the line's end)."""
    covered = {k for f in found for k in range(f[3], f[4] + 1)}
    return all(f[5] == 1 and not _row_number(cs, f[4]) for f in found) and not any(
        k not in covered
        and not re.search(r"\d", c)
        and not unit_only(c)
        and not NOTE_REF.fullmatch(c)
        for k, c in enumerate(cs)
    )


def _plain(cs: list[str], found: list[list]) -> bool:
    """THE PAGE ROW WHITELIST (review of #2176, fifth round: code decides only on a row in a strict, small form). The line holds ONE
    row; its label is ONE word cell (or the words before the figure in the value's own cell) from the line's start, a row number
    before it allowed; a bracket in the label only as its last words and only a unit of two letters or more of the value's own
    dimension (`bracket_unit`: never "(min)", "(max)", "(g)"); unit cells only between the label and the value or right after
    it; the value cell exactly one figure and its unit (`_FIGURE_UNIT`); and after it nothing but note references."""
    from app import claims

    # ONE row on the line. Removing this check alone changes no result: a second row's label and value stand after the first
    # row's value, and only note references may stand there (the last check below); it stays as the rule's own words.
    if len(found) != 1:
        return False
    label, value, _numbered, start, vi, parts = found[0]
    if parts != 1 or not (start == 0 or (start == 1 and _ROW_NO_CELL.fullmatch(cs[0]))):
        return False
    from .rule_form import TWO_WAY_FIGURE

    m = _FIGURE_UNIT.fullmatch(NOTE_REF.sub(" ", str(value or "")).strip())
    unit = m.group("u") if m else ""
    if (
        not unit
        or not (unit == "%" or claims.is_unit(unit))
        or TWO_WAY_FIGURE.search(m.group(0))
    ):
        return False  # "1,250 MPa": a thousands mark or a decimal one, code does not choose
    if "(" in label or ")" in label:
        said = bracket_unit(re.sub(r"\s*[:=]\s*$", "", label))
        rest = _UNIT_BRACKET.sub("", re.sub(r"\s*[:=]\s*$", "", label))
        if not said or "(" in rest or ")" in rest:
            return False
        if flat(said) != flat(unit):
            return False  # "Design temperature (°F)   90 °C": the label's unit and the value's disagree, code does not choose
    between = [c for c in cs[start:vi] if not unit_only(c)]
    after = cs[vi + 1 :]
    if (
        after
        and unit_only(after[0])
        and flat(value).endswith(flat(unit_only(after[0])))
    ):
        after = after[1:]
    return len(between) <= 1 and all(NOTE_REF.fullmatch(c) for c in after)


def _tail(cs: list[str], last_value: int, found: list[list]) -> tuple[bool, bool]:
    """(the line ends in a value with a unit; its last cell holds only words, not right after a row number), its last cell read
    past note references and unit cells."""
    j = len(cs) - 1
    while j >= 0 and (NOTE_REF.fullmatch(cs[j]) or unit_only(cs[j])):
        j -= 1
    ends = (
        j >= 0
        and j == last_value
        and (
            _has_unit_figure(cs[j])
            or bool(found and found[-1][4] == j and _has_unit_figure(found[-1][1]))
        )
    )
    open_tail = (
        j >= 0
        and not re.search(r"\d", cs[j])
        and not (j > 0 and _ROW_NO_CELL.fullmatch(cs[j - 1]))
    )
    return bool(ends), bool(open_tail)


def _read_line(line: str) -> _Line:
    from app import claims

    cs = cells(line)
    found: list[list] = []  # [label, value, numbered, start cell, value cell]
    start, numbered, last_value, line_numbered = 0, False, -1, False
    for i in range(len(cs)):
        c = cs[i]
        if i == start and opens_with_row_number(c):
            c = cs[i] = ROW_NUMBER.sub("", c)
            numbered, line_numbered = True, line_numbered or i == 0
        m = re.search(r"[-+]?\d", c)
        if m is None:
            if i == start and last_value == i - 1 and unit_only(c):
                # a unit printed after the row's value ("MAWP   20   barg"): the value's, never a label word
                if (
                    found
                    and found[-1][4] == last_value
                    and not any(
                        x.raw_unit for x in claims.extract_measurements(found[-1][1])
                    )
                ):
                    found[-1][1] = f"{found[-1][1]} {unit_only(c)}"
                start = i + 1
            continue
        if NOTE_REF.fullmatch(c):
            start, numbered = i + 1, False
            continue
        if i == start and _row_number(cs, i):
            start, numbered, line_numbered = i + 1, True, line_numbered or i == 0
            continue
        head = c[: m.start()] if re.search(r"[A-Za-z]", c[: m.start()]) else ""
        before = cs[start:i]
        unit = next((unit_only(x) for x in reversed(before) if unit_only(x)), "")
        label = " ".join(
            [x for x in before if not unit_only(x)] + ([head.strip()] if head else [])
        )
        value = c[m.start() :] if head else c
        if label:
            unit = unit or bracket_unit(re.sub(r"\s*[:=]\s*$", "", label))
            if unit and not any(x.raw_unit for x in claims.extract_measurements(value)):
                value = re.sub(
                    r"^([-+]?\d+(?:[.,]\d+)?)",
                    lambda x, u=unit: f"{x.group(1)} {u}",
                    value,
                )
            nxt = cs[i + 1] if i + 1 < len(cs) else ""
            if (
                re.match(r"[-+]?\d", nxt)
                and not _row_number(cs, i + 1)
                and not NOTE_REF.fullmatch(nxt)
            ):
                value = ""  # two values in one row: never chosen
            parts = sum(1 for x in before if not unit_only(x)) + bool(head)
            found.append([label, value, numbered, start, i, parts])
        last_value, start, numbered = i, i + 1, False
    ends, open_tail = _tail(cs, last_value, found)
    return _Line(
        rows=[Row(f[0], f[1], line, False) for f in found],
        starts=[f[3] for f in found],
        numbered_rows=[f[2] for f in found],
        numbered=line_numbered,
        ends_in_value=ends and _simple(cs, found),
        open_tail=open_tail,
        has_value=any(_has_unit_figure(f[1]) for f in found),
        plain=_plain(cs, found),
        opens_row=_opens_row(cs, found),
    )


def _opens_row(cs: list[str], found: list[list]) -> bool:
    """Does the line open with a complete simple row at its first cell (a row number before it allowed): its value a figure with a
    unit, every row on the line simple (`_simple`), and its label starting clean (`_starts_clean`)? Only such a line MAY close the
    label of the row above, and only with positive evidence (`_closes`); "minimum (Note 1)", "minimum, see note 2", "Minimum
    Inlet size   2 in", "maximum   250 C", "(hot, corroded)   18 barg" and "Tube side   25 barg" never do."""
    if not found:
        return False
    start = found[0][3]
    at_start = start == 0 or (start == 1 and bool(_ROW_NO_CELL.fullmatch(cs[0])))
    complete = at_start and _simple(cs, found) and _has_unit_figure(found[0][1])
    return complete and _starts_clean(cs[start], found[0][0])


_SIDE_OR_CASE = frozenset({"side", "sides", "case", "cases"})


def _starts_clean(cell: str, label: str) -> bool:
    """Not a bracketed cell, not opening in lower case, and no "side" or "case" in its first two words ("Tube side", "Fire case":
    the other side or case of the field above)."""
    if str(cell or "").lstrip().startswith("("):
        return False  # "(hot, corroded)   18 barg"
    letter = re.search(r"[A-Za-z]", str(label or ""))  # first letter
    if not letter or not letter.group().isupper():
        return False  # "maximum   250 C"
    words = [w for w in re.split(r"[\s,./\-()]+", str(label).lower()) if w]
    return bool(words) and not any(w in _SIDE_OR_CASE for w in words[:2])


#: The nouns that name a quantity WHOLE, by the value's dimension (the app's unit code, `claims.unit_dimension`): a folded label
#: ending in one of them names a field of its own ("Operating pressure", "MAWP", "Hydrotest pressure"); "Upset", "Peak",
#: "Short-term", "Full vacuum" and "Max. allowable" name no quantity and may be a case of the field above (review of #2176, eighth
#: round). A noun missing here is a missed verdict (WEAK), never a wrong one. Power units carry no dimension in the unit code yet,
#: so their nouns never apply.
_WHOLE_NOUN = {
    "pressure": frozenset({"pressure"}),
    "temperature": frozenset({"temperature"}),
    "length": frozenset(
        {
            "size",
            "diameter",
            "thickness",
            "allowance",
            "length",
            "width",
            "height",
            "bore",
        }
    ),
    "volumetric_flow": frozenset({"flow", "capacity", "rate"}),
    "mass_flow": frozenset({"flow", "capacity", "rate"}),
    "power": frozenset({"power", "rating"}),
    "speed": frozenset({"speed"}),
}


def dimension(value: str) -> str | None:
    """The dimension of a value cell's unit by the app's unit code ("20 barg" -> pressure), None when it has no figure and unit or
    the unit code gives no dimension."""
    from app import claims

    m = _FIGURE_UNIT.search(NOTE_REF.sub(" ", str(value or "")))
    unit = m.group("u").strip() if m else ""
    if not unit:
        return None
    return claims.unit_dimension(unit) or claims.unit_dimension(
        re.sub(r"\s?\([ga]\)$", "", unit)
    )


def _closes(label: str, value: str, above: str) -> bool:
    """POSITIVE EVIDENCE that a row below is a field of its own, so it closes the label of the row above (review of #2176, eighth
    round: a negative list of qualifier words over an open set of words leaked "Upset", "Peak", "Startup"): (1) its value has a
    DIFFERENT dimension from the value above, both known (a case of a field shares the field's dimension); or (2) its folded label
    (abbreviations and acronyms expanded, `fold`) ENDS in a noun that names a quantity whole of its value's dimension (`_WHOLE_NOUN`)
    AND holds a word before that noun that is not a limit word (`_NOT_A_UNIT`: min, max, minimum, maximum and their short forms).
    "Operating pressure", "MAWP" (maximum allowable working pressure) and "Upset pressure" close; "Pressure" or "Temp." alone (no
    word before the noun, review of #2176 eighth round) and "Max. pressure   18 barg" under "Operating pressure   15 barg" (only a
    limit word before it: that field's maximum, ninth round) do not."""
    below, top = dimension(value), dimension(above)
    if below and top and below != top:
        return True
    words = fold(label).split()
    if all(w in _NOT_A_UNIT for w in words[:-1]):
        return False  # no word before the noun, or only limit words: a case or a limit of the field above (eighth, ninth rounds)
    return bool(below) and words[-1] in _WHOLE_NOUN.get(below, ())


def _open_below(line: str | None, above: str = "") -> bool:
    """May the line below a row (its value `above`) go on with that row's label or field? Every line may, except none at all and a
    line that opens with a complete simple row at its first cell (`_Line.opens_row`) which is a field of its own by positive
    evidence (`_closes`). Review of #2176, sixth round: "minimum (Note 1)", "minimum, see note 2" and "Minimum   Inlet size   2 in"
    hold a digit and still go on with the label above; eighth round: "Upset   30 barg" under "Design pressure   20 barg"."""
    if line is None:
        return False
    got = _read_line(line)
    return not (got.opens_row and _closes(got.rows[0].label, got.rows[0].value, above))


def around(pages: dict, page) -> dict:
    """`rows`' page context for a page of a paper: whether it is the paper's first page (`first`), and the next page's text
    (`after`), whose first line may go on with the page's last label."""
    keys = sorted(k for k in (pages or {}) if isinstance(k, int))
    nxt = next((k for k in keys if page is not None and k > page), None)
    return {
        "first": bool(keys) and page == keys[0],
        "after": (pages.get(nxt) or "") if nxt is not None else "",
    }


def rows(text: str, first: bool = False, after: str = "") -> list[Row]:
    """Every row of a page that holds a value cell, its whole label and whether code may decide on it (`Row.proven`): the row is in
    the plain form (`_plain`); the line below it (on this page, or the next page's first line, `after`) does not go on with a label
    (`_open_below`); and its start is proven: the line above ends in a value and every row on it is simple, or the row and the line
    above carry their own row numbers and the line above holds a value with a unit, or it is the first line of the paper's FIRST
    page (`first`; a page's first line may go on from the page before)."""
    lines = [x for x in str(text or "").splitlines() if cells(x)]
    nxt = next((x for x in str(after or "").splitlines() if cells(x)), None)
    out: list[Row] = []
    above: _Line | None = None
    for idx, line in enumerate(lines):
        got = _read_line(line)
        below = lines[idx + 1] if idx + 1 < len(lines) else nxt
        for k, row in enumerate(got.rows):
            start_ok = (above is None and first) or (
                above is not None
                and (
                    above.ends_in_value
                    or (
                        got.numbered_rows[k]
                        and above.numbered
                        and above.has_value
                        and not above.open_tail
                    )
                )
            )
            proven = got.plain and not _open_below(below, row.value) and start_ok
            out.append(Row(row.label, row.value, line, proven))
        above = got
    return out


def names(label: str, folded: set[str]) -> bool:
    """Does a printed label name one of these folded names: its folded words EQUAL one of them (never containment)."""
    return fold(label) in folded


def flat(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def count(text: str, name: str) -> int:
    """How many rows of the page carry `name` (folded): rows with a value, and cells naming it with no figure beside them ("MAWP   By
    Vendor")."""
    n = sum(1 for r in rows(text) if names(r.label, {name}))
    for line in str(text or "").splitlines():
        cs = cells(line)
        for i, c in enumerate(cs):
            if names(ROW_NUMBER.sub("", c), {name}):
                rest = [x for x in cs[i + 1 : i + 3] if not unit_only(x)]
                if not rest or not re.match(r"[-+]?\d", rest[0]):
                    n += 1
    return n


def _tokens(text: str) -> list[str]:
    """A text's folded words for `mentions`: lower case, abbreviations and acronyms expanded word by word (`_WORD`, `_ACRONYM`),
    every run of letters and digits one word (`[a-z0-9]+`: every other character separates), one trailing "s" dropped."""

    def one(w: str) -> str:
        return w[:-1] if len(w) > 1 and w.endswith("s") else w

    out: list[str] = []
    for w in re.findall(r"[a-z0-9]+", str(text or "").lower()):
        full = (
            _ACRONYM.get(w)
            or _WORD.get(w)
            or _ACRONYM.get(one(w))
            or _WORD.get(one(w))
            or w
        )
        out.extend(x for x in (one(y) for y in re.findall(r"[a-z0-9]+", full)) if x)
    return out


def mentions(pages: dict, name: str) -> list[tuple]:
    """THE ONE-MENTION RULE (review of #2176, eleventh round, a design change after the sibling-row fault came back in new shapes:
    a paper may hold a second value of the quantity in a shape code cannot read, "Design temperature, max. 250 C", "Note 2: 250 C
    is the maximum design temperature.", "Upset   Design temperature   250 C", "Max. temp. (design)", or a single-space line of two halves
    line). Every line of the WHOLE paper (`pages`: every page code reads for it) that MENTIONS the folded `name`: every folded word
    of the name (`_tokens`) is among the line's folded words, in any order and at any place (a sub-multiset). (page, line number,
    line) each. Code decides only when exactly ONE line of the whole paper mentions the quantity and it is the decided row
    (`decidable`, `relative_limits.on_page`). It only ever removes a verdict, and it removes many: a line that holds the words for
    another reason, and every repeat of a row on another page (a datasheet for several tags repeats its rows per tag), give no
    verdict. A missed verdict is WEAK, never WRONG; that is accepted."""
    from collections import Counter

    want = Counter(_tokens(name))
    if not want:
        return []
    out: list[tuple] = []
    for page in sorted(k for k in (pages or {}) if isinstance(k, int)):
        for i, line in enumerate(str(pages.get(page) or "").splitlines()):
            have = Counter(_tokens(line))
            if all(have[w] >= n for w, n in want.items()):
                out.append((page, i, line))
    return out


def quote_rows(
    text: str, quote: str, first: bool = False, after: str = ""
) -> list[Row]:
    """The rows of a page that hold a quote: the row's value cell starts with the quote's first figure and what follows it, and
    the row's own line holds the WHOLE quote (a quote that starts on the line above is not this row's)."""
    body = str(quote or "")
    if opens_with_row_number(body):
        body = ROW_NUMBER.sub(
            "", body
        )  # a row number the quote opens with is not its figure
    m = re.search(r"[-+]?\d", body)
    if m is None:
        return []
    want, whole = flat(body[m.start() :]), flat(quote)
    return [
        r
        for r in rows(text, first, after)
        if r.value and flat(r.value).startswith(want) and whole in flat(r.line)
    ]


def decidable(text: str, row: Row, wanted: set[str], pages: dict) -> bool:
    """May code decide on this row as a value of the quantity `names` (folded spellings) gives: its start is proven, its whole
    label folds to one of them exactly, no other row of the page carries that label, and exactly ONE line of the whole paper
    (`pages`) mentions the row's name or any wanted name, the row's own line (`mentions`)."""
    if not (
        row.proven
        and row.value
        and names(row.label, wanted)
        and count(text, fold(row.label)) == 1
    ):
        return False
    seen = {m[:2]: m[2] for w in {*wanted, fold(row.label)} for m in mentions(pages, w)}
    return list(seen.values()) == [row.line]


def figure_unit(value: str) -> tuple[str, str] | None:
    """(figure, unit) of a value cell that is exactly ONE figure and its unit, a note reference after it allowed (`_FIGURE_UNIT`);
    None otherwise."""
    m = _FIGURE_UNIT.fullmatch(NOTE_REF.sub(" ", str(value or "")).strip())
    if not m:
        return None
    return m.group(0)[: m.start("u") - m.start()].strip(), m.group("u").strip()


def quoted_row(
    text: str,
    quote: str,
    wanted: set[str],
    pages: dict,
    first: bool = False,
    after: str = "",
) -> Row | None:
    """The ONE row of the page that holds the quote (`quote_rows`), when code may decide on it (`decidable`, the whole paper
    `pages`); else None."""
    found = quote_rows(text, quote, first, after)
    if len(found) != 1 or not decidable(text, found[0], wanted, pages):
        return None
    return found[0]
