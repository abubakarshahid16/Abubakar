"""THE RULE SENTENCE FORM code reads a RELATIVE limit from (`relative_limits.parse`), and the gate on a code comparison of an
absolute limit (`decide_plain`).

THE FORM (review of #2176, fifth round of "code guesses what free text means": a negation before the modal, a condition with no
condition word, a leading phrase, a permission word each turned a rule's direction or scope). Code reads a held rule's relative
limit only when its verified words are exactly:

    [clause number] [The] <subject> shall|must <comparison> <relative amount and reference>.  [a pointer sentence.]

* THE SUBJECT comes first: one to six plain words (letters, dots, hyphens, slashes), after at most "The"; no comma, no bracket,
  no figure, no preposition, no negation ("Under no circumstances shall ...", "For cyclic service, the ..." are not this form).
* ONE MODAL, "shall" or "must", straight after the subject ("need not exceed", "should not exceed", "may exceed" are not).
* ONE COMPARISON from a closed list (`_PHRASES`: "not exceed", "be at least", "be not less than", ...). "Shall be <figure>" is
  never this form, even when a limit word opens the subject ("The minimum design metal temperature shall be -46 C"): in an
  engineering name that word belongs to the quantity, not to a direction (review of #2176, sixth round).
* THEN the relative amount and its reference, then the sentence's end. Another sentence may follow only when it is a pure pointer
  to a table, figure, clause, annex ("See Table 3."; never to a note, which may hold the exception); no figure that may be read two
  ways ("1,500", "1.000", `TWO_WAY_FIGURE`); no condition word anywhere in the quote (`_CONDITION`: if, unless, except, when,
  where, provided, during, only, for / in ... service, ...).

THE GATE (review of #2176, twelfth round, lead decision). With A10 on, a comparison code makes on a paper value is never a Pass or a
Fail: the paper value comes from the page's text, and page text does not prove which field a value belongs to. It is "calculation
by code, pairing by AI, to be checked" (`paired_by_ai`). A missed verdict is WEAK, a wrong one is WRONG. Proven verdicts will come
from stored table cells, in a later change; nothing writes the proven mark (`PLAIN_FORM`) until then.
Pure: no model, no database, no network. General: nothing here names a paper, an equipment type, a standard or a field."""

from __future__ import annotations

import re
from dataclasses import dataclass

#: The code-note words (`not_compared._FROM_NOTES` reads their starts back). Code's own fixed words: never the rule's.
CONDITION = "the rule's words hold a condition word; code does not decide whether the limit applies"
NOT_PLAIN = (
    "the rule's words are not in the plain form code reads a limit from (the subject, shall or must, one comparison, the limit, "
    "the sentence's end)"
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
#: or one and a half; "1.000" one or a thousand). Never in the plain form.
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


@dataclass(frozen=True)
class Form:
    """A rule sentence in the plain form."""

    subject: str  # the subject's words, as printed
    op: str  # "<=", ">=", "<", ">"
    rest: str  # the words after the comparison, up to the sentence's end (its full stop dropped)


def read(rule_quote: str) -> Form | str:
    """The rule's verified words in the plain form (`Form`), or the reason they are not (`CONDITION`, `NOT_PLAIN`)."""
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
    return Form(subject=" ".join(words), op=op, rest=rest)


def _comparison(tail: str) -> tuple[str | None, str]:
    """(the comparison's operator, the words after it) from the closed list; (None, "") when the words after the modal open with
    nothing on the list ("be <figure>" included: a limit word opening the subject is part of the quantity's name)."""
    low = tail.lower()
    for op, words in _PHRASES:
        if low.startswith(words + " "):
            return op, tail[len(words) :].strip()
    return None, ""


# ------------------------------------------------------------------ the gate on a code comparison

#: The words of a code comparison that is not a code verdict (`decide_plain`): the AI's pairing of value and limit stands, to be
#: checked.
PAIRED_BY_AI = "calculation by code, pairing by AI, to be checked"
#: The mark (`code_compare["plain"]`) of a PROVEN Pass or Fail. Round 2 compares by code only against a limit so marked
#: (`round2._limit_of`). NOTHING WRITES IT NOW (review of #2176, twelfth round: page text never gives a verdict); proven verdicts
#: from stored table cells will, in a later change. 1 to 5 were the page-text verdicts of #2176's earlier review rounds, never
#: installed: never reused.
PLAIN_FORM = 6


def decide_plain(
    nums: dict, paper: dict, rule: dict, rule_quote: str, notes: list[str]
) -> tuple:
    """`decide_quoted`, and a Pass or a Fail only when the rule's own words give the direction: a limit that takes its direction
    from a limit word opening the subject ("The minimum X shall be 3 mm", `code_numbers.HEAD_WORD`) is never one, on any setting.
    With A10 on (`figure_words.on`) never a Pass or a Fail: the paper value is read from the page's text (`code_numbers.PAGE_TEXT`),
    so the comparison is a calculation by code whose pairing is the AI's (`paired_by_ai`). A10 off: as before."""
    from . import code_numbers as CN
    from .figure_words import on

    tried: list[str] = []
    label, cmp_ = CN.decide_quoted(nums, paper, rule, rule_quote, tried)
    if cmp_.get("result") in ("pass", "fail"):
        if rule.get("head_word"):
            return paired_by_ai(cmp_, CN.HEAD_WORD, notes)
        if on():
            return paired_by_ai(cmp_, CN.PAGE_TEXT, notes)
    notes.extend(tried)
    return label, cmp_


def paired_by_ai(cmp_: dict, blocked: str, notes: list[str]) -> tuple[str, dict]:
    """A code comparison that is not a code verdict (`blocked` says why): ("Question", a calculation by code whose pairing is the
    AI's), the comparison and the reason in the notes. Never a Pass or a Fail."""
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
