"""THE ONE READING OF A PAPER PAGE'S ROWS THAT A CODE VERDICT MAY REST ON (review of #2176, third round of the same fault kind: a
label wrapped over two lines or split over two cells was joined to the rule's quantity, and code gave a false Pass or Fail).

POSITIVE EVIDENCE ONLY. Code decides Pass / Fail for a paper value, or reads a reference value for a relative limit, only from a
row of the PAGE (never from a quote's words) whose label is read whole and whose start is proven:

* THE WHOLE LABEL: every word cell from the row's start (the line's start, a row number, or the cell after a value or a note
  reference) up to the value cell, with the words before the figure in the value's own cell ("Minimum   Design pressure   5 barg"
  is labelled "Minimum Design pressure", never "Design pressure").
* A PROVEN START (`Row.proven`): the line above (the previous non-blank line of the page) ends in a value (a figure with a unit,
  a note reference or a unit cell after it allowed); or the row carries its own row number and so does the line above, and, for a
  row that is not the first of its line, the line above does not end in a words-only cell of its own; or there is no line above
  on the page. Anything else (a line above holding only words, "Maximum"; a line ending in words, "Set pressure   10 barg
  Maximum"; a row number on the continuation line only) may hold the start of the label: no verdict.
* EXACT NAMES (`fold`): a label names a quantity only when its folded words EQUAL the quantity's folded words. Folding is case and
  spacing (dots, hyphens and slashes are spaces), one trailing ":", "=" or "." dropped, a trailing bracketed unit dropped (it is
  the value's unit: it is read as such, and gauge and absolute are never joined by the unit code), and the standard engineering
  abbreviations expanded word for word (a whole-word alias table, `_WORD`, `_ACRONYM`). Nothing else is trimmed; no containment.
* ONE ROW: a name printed on more than one row of the page (`count`) gives no verdict.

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
_UNIT_BRACKET = re.compile(r"\(\s*([^()\d]{1,12}?)\s*\)\s*$")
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


def fold(text: str) -> str:
    """A name's folded words (module docstring, EXACT NAMES): two printed names of one quantity fold to the same words."""
    from app import claims

    t = re.sub(r"\s*[:=.]\s*$", "", str(text or "").strip(), count=1)
    bracket = _UNIT_BRACKET.search(t)
    if bracket and (
        bracket.group(1).strip() == "%" or claims.is_unit(bracket.group(1).strip())
    ):
        t = t[: bracket.start()]
    words = [w for w in re.split(r"[\s.\-/]+", t.lower()) if w]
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
            bracket = _UNIT_BRACKET.search(re.sub(r"\s*[:=]\s*$", "", label))
            unit = unit or (unit_only(bracket.group(1)) if bracket else "")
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
    )


def rows(text: str) -> list[Row]:
    """Every row of a page that holds a value cell, its whole label and whether its start is proven (module docstring)."""
    out: list[Row] = []
    above: _Line | None = None
    for line in str(text or "").splitlines():
        if not cells(line):
            continue
        got = _read_line(line)
        for k, row in enumerate(got.rows):
            first = got.starts[k] == 0 or (got.starts[k] == 1 and got.numbered)
            proven = (
                above is None
                or above.ends_in_value
                or (
                    got.numbered_rows[k]
                    and above.numbered
                    and (first or not above.open_tail)
                )
            )
            out.append(Row(row.label, row.value, line, proven))
        above = got
    return out


def names(label: str, folded: set[str]) -> bool:
    """Does a printed label name one of these folded names: its folded words EQUAL one of them (never containment)."""
    return fold(label) in folded


def flat(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def count(text: str, name: str) -> int:
    """How many rows of the page carry `name` (folded): rows with a value, and cells naming it with no figure beside them
    ("MAWP   By Vendor")."""
    n = sum(1 for r in rows(text) if names(r.label, {name}))
    for line in str(text or "").splitlines():
        cs = cells(line)
        for i, c in enumerate(cs):
            if names(ROW_NUMBER.sub("", c), {name}):
                rest = [x for x in cs[i + 1 : i + 3] if not unit_only(x)]
                if not rest or not re.match(r"[-+]?\d", rest[0]):
                    n += 1
    return n


def quote_rows(text: str, quote: str) -> list[Row]:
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
        for r in rows(text)
        if r.value and flat(r.value).startswith(want) and whole in flat(r.line)
    ]


def decidable(text: str, row: Row, wanted: set[str]) -> bool:
    """May code decide on this row as a value of the quantity `names` (folded spellings) gives: its start is proven, its whole
    label folds to one of them exactly, and no other row of the page carries that label."""
    return bool(
        row.proven
        and row.value
        and names(row.label, wanted)
        and count(text, fold(row.label)) == 1
    )


def quoted_row(text: str, quote: str, wanted: set[str]) -> Row | None:
    """The ONE row of the page that holds the quote (`quote_rows`), when code may decide on it (`decidable`); else None."""
    found = quote_rows(text, quote)
    if len(found) != 1 or not decidable(text, found[0], wanted):
        return None
    return found[0]
