"""THE RULE SENTENCE WHITELIST: the one strict, small form of a held rule's words that a code verdict may rest on (review of #2176,
fifth round of "code guesses what free text means": a negation before the modal, a condition with no condition word, a leading
phrase, a permission word each turned a rule's direction or scope, and code gave a wrong Pass or Fail).

Code decides Pass / Fail on a held rule's limit only when its verified words are exactly:

    [clause number] [The] <subject> shall|must <comparison> <limit or relative amount and reference>.  [a note without a modal.]

* THE SUBJECT comes first: one to six plain words (letters, dots, hyphens, slashes), after at most "The"; no comma, no bracket,
  no figure, no preposition, no negation ("Under no circumstances shall ...", "For cyclic service, the ..." are not this form).
* ONE MODAL, "shall" or "must", straight after the subject ("need not exceed", "should not exceed", "may exceed" are not).
* ONE COMPARISON from a closed list (`_PHRASES`: "not exceed", "be at least", "be not less than", ...). "Shall be <figure>" is
  never this form, even when a limit word opens the subject ("The minimum design metal temperature shall be -46 C"): in an
  engineering name that word belongs to the quantity, not to a direction (review of #2176, sixth round).
* THEN THE LIMIT (`absolute`: exactly one figure and its unit, the same figure in a second unit in brackets allowed when the two
  agree by the app's unit code, "10 barg (145 psig)"; "10 barg (200 psig)" is not this form) or the
  relative amount and its reference (`relative_limits.parse`), then the sentence's end. Another sentence may follow only when it
  is a pure pointer to a table, figure, clause, annex ("See Table 3."; never to a note, which may hold the exception): a note that relaxes the limit or narrows its scope ("Higher values are acceptable
  with approval.", "Not applicable to vacuum vessels.") is not this form (review of #2176, sixth round); no figure that may be read two ways ("1,500", "1.000": a thousands mark or a decimal one,
  `TWO_WAY_FIGURE`); no condition word anywhere in the quote (`_CONDITION`: if, unless, except, when, where, provided,
  during, only, for / in ... service, ...).

Everything else is not this form: code still calculates, but the result is "calculation by code, pairing by AI, to be checked",
never a Pass or a Fail (`code_numbers.whitelist_blocked`, `relative_limits.attempt`). A missed verdict is WEAK, a wrong one is WRONG.
Pure: no model, no database, no network. General: nothing here names a paper, an equipment type, a standard or a field."""

from __future__ import annotations

import re
from dataclasses import dataclass

#: The code-note words (`not_compared._FROM_NOTES` reads their starts back). Code's own fixed words: never the rule's.
CONDITION = "the rule's words hold a condition word; code does not decide whether the limit applies"
NOT_PLAIN = (
    "the rule's words are not in the plain form code decides on (the subject, shall or must, one comparison, the limit, the "
    "sentence's end)"
)

_CLAUSE_NUMBER = re.compile(r"^\s*\d+(?:\.\d+)+\s+")
_SENTENCE_END = re.compile(r"(?<=[.;!?])\s+(?=[A-Z0-9])")
#: A condition word anywhere in the quote: the limit may not apply to this paper, so code never decides on it.
_CONDITION = re.compile(
    r"\b(?:if|unless|except\w*|when|whenever|where|wherever|whereas|provided|providing|during|only|otherwise|however|but"
    r"|subject\s+to|depending|case|cases)\b"
    r"|\b(?:for|in)\s+(?:[\w-]+\s+){1,3}?(?:service|duty|duties|applications?|conditions?|environments?)\b",
    re.IGNORECASE,
)
#: The one kind of sentence that may follow the limit's: a pure pointer to a note, table, figure or clause, nothing else.
#: Never a note: a note may hold the exception (review of #2176, seventh round), so "Note 2." and "See Note 4." are not pointers.
_POINTER = re.compile(
    r"see\s+(?:tables?|figures?|fig\.|clauses?|sections?|paragraphs?|annex|appendix)\s*[\w.\-]*\s*[.;]?",
    re.IGNORECASE,
)
#: A note left in the limit's own words ("22 barg. (Note 2)", "22 barg, note 3"): the note may hold the exception.
_NOTE_IN_REST = re.compile(r"[.;]\s*\(|\bnotes?\b", re.IGNORECASE)
_MODAL = re.compile(
    r"\b(?:shall|must|should|may|might|can|could|will|would|need|needs)\b",
    re.IGNORECASE,
)
#: Words that never stand in a plain subject: prepositions, conjunctions, quantifiers, negations, modals.
_NOT_SUBJECT = frozenset({
    "of", "for", "at", "in", "on", "to", "from", "with", "by", "under", "per", "during", "and", "or", "nor", "no", "not", "never",
    "neither", "none", "any", "each", "every", "all", "its", "their", "this", "that", "these", "those", "which", "a", "an", "the",
    "than", "as", "is", "are", "be", "been", "it",
})  # fmt: skip
_SUBJECT_WORD = re.compile(r"[A-Za-z][A-Za-z.\-/]*")
#: A figure that may be read two ways: one to three digits, a comma or a dot, then exactly three digits ("1,500" is fifteen hundred
#: or one and a half; "1.000" one or a thousand). Never in the plain form, on either side (`page_rows._plain` too).
TWO_WAY_FIGURE = re.compile(r"(?<![\d.,])[-+]?[1-9]\d{0,2}[.,]\d{3}(?![\d.,])")
#: The closed list of comparison words after the modal, longest first (op, words).
_PHRASES = tuple(
    sorted(
        (
            ("<=", "not exceed"),
            ("<=", "not be greater than"),
            ("<=", "not be more than"),
            ("<=", "not be higher than"),
            ("<=", "be not greater than"),
            ("<=", "be not more than"),
            ("<=", "be not higher than"),
            ("<=", "be no greater than"),
            ("<=", "be no more than"),
            ("<=", "be no higher than"),
            ("<=", "be at most"),
            ("<=", "be less than or equal to"),
            ("<=", "be equal to or less than"),
            ("<=", "be limited to"),
            ("<=", "not be above"),
            (">=", "be at least"),
            (">=", "be not less than"),
            (">=", "be not lower than"),
            (">=", "not be less than"),
            (">=", "not be lower than"),
            (">=", "not be below"),
            (">=", "be no less than"),
            (">=", "be no lower than"),
            (">=", "be greater than or equal to"),
            (">=", "be equal to or greater than"),
            ("<", "be less than"),
            ("<", "be lower than"),
            ("<", "be below"),
            (">", "be greater than"),
            (">", "be more than"),
            (">", "be higher than"),
            (">", "be above"),
            (">", "exceed"),
        ),
        key=lambda p: -len(p[1]),
    )
)
_UNIT = (
    "%|[A-Za-z" + chr(0xB0) + chr(0xB5) + r"][\w/" + chr(0xB0) + r"]*(?:\s?\([ga]\))?"
)
_FIG = r"[-+]?\d+(?:[.,]\d+)?"
_ABSOLUTE = re.compile(
    r"(?P<fig>"
    + _FIG
    + r")\s?(?P<unit>"
    + _UNIT
    + r")(?:\s*\(\s*(?P<fig2>"
    + _FIG
    + r")\s?(?P<unit2>"
    + _UNIT
    + r")\s*\))?"
)
#: How far the limit and its own conversion in brackets may differ (rounding of a printed conversion): 2 %.
_SAME_LIMIT = 0.02


@dataclass(frozen=True)
class Form:
    """A rule sentence in the plain form."""

    subject: str  # the subject's words, as printed
    names: frozenset  # its folded name (`page_rows.fold`): the whole subject, its limit word kept
    op: str  # "<=", ">=", "<", ">"
    rest: str  # the words after the comparison, up to the sentence's end (its full stop dropped)


def read(rule_quote: str) -> Form | str:
    """The rule's verified words in the plain form (`Form`), or the reason they are not (`CONDITION`, `NOT_PLAIN`)."""
    from .page_rows import fold

    text = _CLAUSE_NUMBER.sub("", str(rule_quote or "")).strip()
    if _CONDITION.search(text):
        return CONDITION
    sentences = [x for x in _SENTENCE_END.split(text) if x.strip()]
    if not sentences or any(not _POINTER.fullmatch(x.strip()) for x in sentences[1:]):
        return NOT_PLAIN
    sentence = sentences[0].strip()
    m = re.match(
        r"(?P<subject>[^,;:()\d]*?)\s+(?:shall|must)\s+(?P<tail>.*)$",
        sentence,
        re.IGNORECASE | re.DOTALL,
    )
    if not m:
        return NOT_PLAIN
    words = m.group("subject").split()
    if words and words[0].lower() == "the":
        words = words[1:]
    if not (1 <= len(words) <= 6) or any(
        not _SUBJECT_WORD.fullmatch(w)
        or w.lower() in _NOT_SUBJECT
        or _MODAL.fullmatch(w)
        for w in words
    ):
        return NOT_PLAIN
    tail = re.sub(r"\s+", " ", m.group("tail")).strip()
    tail = re.sub(r"\s*[.;]\s*$", "", tail)
    op, rest = _comparison(tail)
    if (
        op is None
        or not rest
        or TWO_WAY_FIGURE.search(rest)
        or _NOTE_IN_REST.search(rest)
    ):
        return NOT_PLAIN
    subject = " ".join(words)
    names = frozenset(
        n for n in {fold(subject)} if n
    )  # the WHOLE subject only: never the name without its limit word
    return Form(subject=subject, names=names, op=op, rest=rest)


def _comparison(tail: str) -> tuple[str | None, str]:
    """(the comparison's operator, the words after it) from the closed list; (None, "") when the words after the modal open with
    nothing on the list ("be <figure>" included: a limit word opening the subject is part of the quantity's name)."""
    low = tail.lower()
    for op, words in _PHRASES:
        if low.startswith(words + " "):
            return op, tail[len(words) :].strip()
    return None, ""


def absolute(form: Form | str) -> tuple[str, str] | None:
    """(the limit's printed figure, its unit) when the plain form's rest is exactly ONE figure and its unit (the same figure in a
    second unit in brackets allowed, "22 barg (319 psig)"), the unit one the app's unit code knows; else None."""
    from app import claims

    if not isinstance(form, Form):
        return None
    m = _ABSOLUTE.fullmatch(form.rest)
    if not m or not (m.group("unit") == "%" or claims.is_unit(m.group("unit"))):
        return None
    if m.group("fig2") is not None and not _agree(
        m.group("fig"), m.group("unit"), m.group("fig2"), m.group("unit2")
    ):
        return None  # "10 barg (200 psig)": the rule's two figures disagree, code does not choose one
    return m.group("fig"), m.group("unit")


def _agree(fig: str, unit: str, fig2: str, unit2: str) -> bool:
    """Do a limit and its conversion in brackets state the same limit: the same reference (gauge or absolute) and, by the app's
    unit code, the same base unit and values within `_SAME_LIMIT`? False when code cannot tell."""
    from app import claims

    a, b = claims.normalise(fig, unit), claims.normalise(fig2, unit2)
    if (
        a.normalized_value is None
        or b.normalized_value is None
        or a.normalized_unit != b.normalized_unit
    ):
        return False
    if claims.split_reference(unit)[1] != claims.split_reference(unit2)[1]:
        return False
    return abs(a.normalized_value - b.normalized_value) <= _SAME_LIMIT * max(
        abs(a.normalized_value), 1e-12
    )


# ------------------------------------------------------------------ the gate on a code comparison (both whitelists)

#: The words of a code comparison that is not a code verdict: the rule's words or the paper's row are not in the plain form
#: (`whitelist_blocked`), so the AI's pairing of value and limit stands, to be checked.
PAIRED_BY_AI = "calculation by code, pairing by AI, to be checked"
#: The mark (`code_compare["plain"]`) of a Pass or a Fail decided under both whitelists, this version of them. Round 2 compares by
#: code only against a limit so marked (`round2._limit_of`); a verdict stored before them, or under another version, is not. RAISE IT
#: whenever either whitelist changes (this module's rule sentence form, `page_rows`' row form): a test pins both modules' source
#: beside this number (`test_relative_limits`, the whitelist hash). 2: the eighth round of #2176 (a row closes only by positive
#: evidence; the rule's subject names stored beside the mark). 3: the ninth round (a limit of the same noun below never closes a row).
#: 4: the tenth round (no verdict while another row of the page names a qualified form of the quantity).
#: 5: the eleventh round (the one-mention rule over the whole paper, `page_rows.mentions`).
PLAIN_FORM = 5


def whitelist_blocked(
    rule_quote: str, quote: str, paper, page: int | None, rule: dict | None = None
) -> str | None:
    """None when code may give a Pass or a Fail on an ABSOLUTE limit: the rule's words are the plain form with exactly one figure
    and its unit as the limit (`rule_form.absolute`); the rule figure code read (`rule`, when given) is that figure with the
    form's own comparison; and the paper value's row passes `row_blocked`. Else the code note why not."""
    from app import numparse

    form = read(rule_quote)
    if not isinstance(form, Form):
        return form
    limit = absolute(form)
    if limit is None:
        return NOT_PLAIN
    if rule is not None and (
        rule.get("op") != form.op
        or numparse.parse_value(str(rule.get("value")))
        != numparse.parse_value(limit[0])
    ):
        return NOT_PLAIN
    from .code_numbers import row_blocked

    return row_blocked(rule_quote, quote, paper, page)


def decide_plain(
    nums: dict,
    paper: dict,
    rule: dict,
    rule_quote: str,
    notes: list[str],
    quote: str,
    paper_doc,
    page,
) -> tuple:
    """`decide_quoted`, and a Pass or a Fail only when the rule's own words give the direction: a limit that takes its direction
    from a limit word opening the subject ("The minimum X shall be 3 mm", `code_numbers.HEAD_WORD`) is never one, on any setting.
    With A10 on (`figure_words.on`) also only when both whitelists hold (`whitelist_blocked`). Else the comparison is a calculation
    by code whose pairing is the AI's (`paired_by_ai`), never a Pass or a Fail."""
    from . import code_numbers as CN
    from .figure_words import on

    tried: list[str] = []
    label, cmp_ = CN.decide_quoted(nums, paper, rule, rule_quote, tried)
    blocked = None
    if cmp_.get("result") in ("pass", "fail"):
        if rule.get("head_word"):
            blocked = CN.HEAD_WORD
        elif on():
            blocked = whitelist_blocked(rule_quote, quote, paper_doc, page, rule)
    if blocked:
        return paired_by_ai(cmp_, blocked, notes)
    notes.extend(tried)
    if on() and cmp_.get("result") in ("pass", "fail"):
        # decided under both whitelists: Round 2 may reuse this limit (`round2._limit_of`), and only on a new row whose whole label
        # folds to one of the rule's subject names, read by the same row whitelist (`round2._code_compare`)
        cmp_ = {**cmp_, "plain": PLAIN_FORM, "names": sorted(read(rule_quote).names)}
    return label, cmp_


def paired_by_ai(cmp_: dict, blocked: str, notes: list[str]) -> tuple[str, dict]:
    """A code comparison that is not a code verdict (`whitelist_blocked` said why): ("Question", a calculation by code whose
    pairing is the AI's), the comparison and the reason in the notes. Never a Pass or a Fail."""
    notes.append(
        f"{PAIRED_BY_AI}: {str(cmp_.get('why') or '').replace(';', ',')}, not a Pass or a Fail"
    )
    notes.append(blocked)
    return "Question", {
        **cmp_,
        "result": "calculated",
        "compared": cmp_.get("result"),
        "read_from": "verified quotes, the pairing of value and limit chosen by the AI",
        "why": f"{PAIRED_BY_AI}: {cmp_.get('why')}",
    }
