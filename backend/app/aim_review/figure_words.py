"""HOW A FIGURE'S OWN WORDS ARE READ, THE SHAPES `verify` DID NOT READ (owner, 7 Dec 2026: every point where the rule book is held,
its words state a numeric limit and the paper gives the value must be compared by code). Read by `verify.quoted_value` (the paper
side and the rule side alike) and `code_numbers.limits`, all behind A10's way-back switch (`updates.numeric_checks`): off, each
answers as before.

* A unit printed as the last word of a field's label, straight before its value ("Over pressure % 10", "Flow m3/h 40"): the value's
  unit, when the app's unit code knows it and a word of the label (never a figure) stands before it (`unit_before`).
* The unit WORDS of a figure the unit code does not know are the whole phrase, never a qualifier alone: "10 working days" is in
  "working days", so it is never compared with "10 working hours" (`word_after`); a figure in brackets after its spelt form ("ten
  (10) working days") takes the words after the bracket. Two such figures are compared only when the words are the same.
* "within 10 days" on the paper is a bound (at most 10), never an exact value (`within`); its bound words may stand before the
  figure's spelt form (`past_spelt`).
* Comparison words the app's vocabulary misreads or does not read (`extra_op`): "equal to or less than" is at most (the vocabulary's
  "less than" alone made it strict), a negated "below" / "lower than" is at least, a negated "above" / "higher than" at most.

Pure: no model, no database, no network. General: no paper, standard or field is named.
"""

from __future__ import annotations

import re

#: Comparison words read before the app's vocabulary (`extra_op`).
_EXTRA = (
    (re.compile(r"\bequal\s+to\s+or\s+(?:less|lower|smaller)\s+than\s*$", re.IGNORECASE), "<="),
    (re.compile(r"\bequal\s+to\s+or\s+(?:greater|more|higher|larger)\s+than\s*$", re.IGNORECASE), ">="),
    (re.compile(r"\b(?:no|not)\s+(?:be\s+)?(?:lower|smaller)\s+than\s*$", re.IGNORECASE), ">="),
    (re.compile(r"\b(?:no|not)\s+(?:be\s+)?(?:higher|larger)\s+than\s*$", re.IGNORECASE), "<="),
    (re.compile(r"\b(?:shall|must|should|may|will)\s+not\s+(?:be\s+|fall\s+|drop\s+)?(?:below|under)\s*$", re.IGNORECASE), ">="),
    (re.compile(r"\b(?:shall|must|should|may|will)\s+not\s+(?:be\s+|rise\s+|go\s+)?(?:above|over)\s*$", re.IGNORECASE), "<="),
)  # fmt: skip
#: A unit written as the last word of a label, after a word of the label (never after a figure: "41.5 barg 9").
_UNIT_BEFORE = re.compile(
    r"(?<=[A-Za-z.)])\s+(%|[A-Za-z"
    + chr(0xB0)
    + chr(0xB5)
    + r"][\w/"
    + chr(0xB0)
    + r"]*)\s*[:=]?\s*$"
)
#: Calendar units the app's unit code does not convert (it knows days and hours).
_CALENDAR = frozenset({"week", "weeks", "month", "months", "year", "years"})
#: A figure's spelt form and its opening bracket straight before it ("ten (", "twenty-one (").
_SPELT_BEFORE = re.compile(
    r"\b(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen"
    r"|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)[\s-]*)+\(\s*$",
    re.IGNORECASE,
)


def on() -> bool:
    from .updates import numeric_checks

    return numeric_checks()


def _extra(before: str) -> str | None:
    for rx, op in _EXTRA:
        if rx.search(before or ""):
            return op
    return None


def extra_op(before: str) -> str | None:
    """The operator the words straight before a figure give when the app's vocabulary misreads them (`_EXTRA`), else None. Off: None."""
    return _extra(before) if on() else None


def op_of(quote: str, span, comparator, end) -> str | None:
    """A measured figure's operator (`verify.quoted_value`): `extra_op` first, then the vocabulary's comparator before it, then the
    few words after it (`verify.op_after`)."""
    from .verify import _OP_OF, op_after

    return (
        (extra_op(quote[: span[0]]) if span else None)
        or _OP_OF.get(str(comparator or ""))
        or (op_after(quote, end) if end is not None else None)
    )


def unit_before(head: str) -> str:
    """The unit a label prints last, straight before its value, when the app's unit code knows it (a one-letter word or an everyday
    word is never read so: `verify._NOT_LABEL_UNITS`); else "". Off: ""."""
    from app import claims

    from .verify import _NOT_LABEL_UNITS

    m = _UNIT_BEFORE.search(head or "") if on() else None
    if not m:
        return ""
    unit = m.group(1)
    if unit == "%":
        return unit
    known = len(unit) > 1 and unit.casefold() not in _NOT_LABEL_UNITS
    return unit if known and claims.unit_dimension(unit) else ""


def _unit_word(word: str) -> bool:
    """Is `word` a unit that completes the unit words before it ("working days")? A unit the app's unit code knows or a calendar
    unit; never a comparison or plain word ("15 HRC min": min is a limit word there, not minutes)."""
    from app import claims

    from .verify import _NOT_LABEL_UNITS, _PLAIN_WORDS

    w = str(word or "").casefold()
    if not w or w in _PLAIN_WORDS or w in _NOT_LABEL_UNITS:
        return False
    return w in _CALENDAR or bool(claims.unit_dimension(word))


def word_after(quote: str, n, inch: bool) -> tuple[str, int]:
    """(the unit word after the bare number `n`, where the figure's words end) for `verify._bare_number`: the word straight after
    the number unless it is plain English ("30 HRB"); an inch mark is one character. On: a figure in brackets after its spelt form
    takes the word after the bracket, and a qualifier and the unit after it are one phrase ("working days")."""
    from .verify import _PLAIN_WORDS, _WORD_AFTER

    shut = (
        1
        if on()
        and quote[n.start - 1 : n.start] == "("
        and quote[n.end : n.end + 1] == ")"
        else 0
    )
    after = None if inch else _WORD_AFTER.match(quote[n.end + shut :])
    word = (
        after.group(1)
        if after and after.group(1).casefold() not in _PLAIN_WORDS
        else ""
    )
    end = n.end + (1 if inch else (after.end() + shut) if word else 0)
    if word and on():
        unit_after = _WORD_AFTER.match(quote[end:])
        if unit_after and _unit_word(unit_after.group(1)):
            word, end = f"{word} {unit_after.group(1)}", end + unit_after.end()
    return word, end


def within() -> tuple:
    """The paper-side bound words this module adds to `verify._BOUND_BEFORE`: "within" is at most. Off: none."""
    return ((r"within", "<="),) if on() else ()


def past_spelt(before: str) -> str:
    """The words before a figure without its spelt form and bracket ("within ten (" -> "within "), so the bound words are read."""
    return _SPELT_BEFORE.sub("", before) if on() else before
