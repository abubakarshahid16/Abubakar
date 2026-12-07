"""THE RULE SENTENCE WHITELIST: the one strict, small form of a held rule's words that a code verdict may rest on (review of #2176,
fifth round of "code guesses what free text means": a negation before the modal, a condition with no condition word, a leading
phrase, a permission word each turned a rule's direction or scope, and code gave a wrong Pass or Fail).

Code decides Pass / Fail on a held rule's limit only when its verified words are exactly:

    [clause number] [The] <subject> shall|must <comparison> <limit or relative amount and reference>.  [a note without a modal.]

* THE SUBJECT comes first: one to six plain words (letters, dots, hyphens, slashes), after at most "The"; no comma, no bracket,
  no figure, no preposition, no negation ("Under no circumstances shall ...", "For cyclic service, the ..." are not this form).
* ONE MODAL, "shall" or "must", straight after the subject ("need not exceed", "should not exceed", "may exceed" are not).
* ONE COMPARISON from a closed list (`_PHRASES`: "not exceed", "be at least", "be not less than", ...), or "be" alone when the
  subject opens with a limit word ("The minimum wall thickness shall be 3 mm").
* THEN THE LIMIT (`absolute`: exactly one figure and its unit, the same figure in a second unit in brackets allowed) or the
  relative amount and its reference (`relative_limits.parse`), then the sentence's end. Another sentence may follow only when it
  holds no modal (a note); no condition word anywhere in the quote (`_CONDITION`: if, unless, except, when, where, provided,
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
_LIMIT_HEAD = frozenset({"minimum", "maximum", "min", "max", "min.", "max."})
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
    + r")(?:\s*\(\s*"
    + _FIG
    + r"\s?(?:"
    + _UNIT
    + r")\s*\))?"
)


@dataclass(frozen=True)
class Form:
    """A rule sentence in the plain form."""

    subject: str  # the subject's words, as printed
    names: frozenset  # its folded names (`page_rows.fold`); without the limit word too when the op comes from it
    op: str  # "<=", ">=", "<", ">"
    rest: str  # the words after the comparison, up to the sentence's end (its full stop dropped)


def read(rule_quote: str) -> Form | str:
    """The rule's verified words in the plain form (`Form`), or the reason they are not (`CONDITION`, `NOT_PLAIN`)."""
    from .page_rows import fold

    text = _CLAUSE_NUMBER.sub("", str(rule_quote or "")).strip()
    if _CONDITION.search(text):
        return CONDITION
    sentences = [x for x in _SENTENCE_END.split(text) if x.strip()]
    if not sentences or any(_MODAL.search(x) for x in sentences[1:]):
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
    op, rest = _comparison(tail, words[0].lower())
    if op is None or not rest:
        return NOT_PLAIN
    subject = " ".join(words)
    names = {fold(subject)}
    bare = not any(
        tail.lower().startswith(w + " ") for _, w in _PHRASES
    )  # "shall be <figure>": the limit word gives the op
    if bare and len(words) > 1:
        names.add(fold(" ".join(words[1:])))
    return Form(
        subject=subject, names=frozenset(n for n in names if n), op=op, rest=rest
    )


def _head_op(head: str) -> str | None:
    if head not in _LIMIT_HEAD:
        return None
    return ">=" if head.startswith("min") else "<="


def _comparison(tail: str, head: str) -> tuple[str | None, str]:
    """(the comparison's operator, the words after it) from the closed list; "be" alone only after a limit word heading the
    subject. (None, "") when the words after the modal open with nothing on the list."""
    low = tail.lower()
    for op, words in _PHRASES:
        if low.startswith(words + " "):
            return op, tail[len(words) :].strip()
    if (
        low.startswith("be ")
        and _head_op(head)
        and re.match(r"[-+]?\d", tail[3:].strip())
    ):
        return _head_op(head), tail[3:].strip()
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
    return m.group("fig"), m.group("unit")


# ------------------------------------------------------------------ the gate on a code comparison (both whitelists)

#: The words of a code comparison that is not a code verdict: the rule's words or the paper's row are not in the plain form
#: (`whitelist_blocked`), so the AI's pairing of value and limit stands, to be checked.
PAIRED_BY_AI = "calculation by code, pairing by AI, to be checked"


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
    """`decide_quoted`, and with A10 on (`figure_words.on`) a Pass or a Fail only when both whitelists hold (`whitelist_blocked`):
    else the comparison is a calculation by code whose pairing is the AI's (`paired_by_ai`), never a Pass or a Fail."""
    from . import code_numbers as CN
    from .figure_words import on

    if not on():
        return CN.decide_quoted(nums, paper, rule, rule_quote, notes)
    tried: list[str] = []
    label, cmp_ = CN.decide_quoted(nums, paper, rule, rule_quote, tried)
    passed_or_failed = cmp_.get("result") in ("pass", "fail")
    blocked = (
        whitelist_blocked(rule_quote, quote, paper_doc, page, rule)
        if passed_or_failed
        else None
    )
    if blocked:
        return paired_by_ai(cmp_, blocked, notes)
    notes.extend(tried)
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
