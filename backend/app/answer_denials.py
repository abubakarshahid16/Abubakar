"""A QUERY REPLY THAT SAYS A VALUE IS NOT STATED, READ AGAINST THE SOURCES IT WAS GIVEN (scores of 22 Dec 2026: a reply told the contractor
that the contract states no temperature for an operation, while ten of the sources in front of the AI gave one).

`denied(text, passages)` finds each sentence that denies a pressure, a temperature, a flow, a voltage or a thickness ("states no ...", "is not
given") and the numbers of the sources that print such a value, with its unit, close to the words the sentence is about. Code decides
nothing about the value: the connected Claude app is asked ONCE to read those sources again (`answer_correction.reread`). The denial is labelled and the confirmed
sentences that give the value are put after it (`answered`); nothing of the first reply is ever taken away or changed. Nothing here
leaves the machine and no text is logged.
"""

from __future__ import annotations

import re
from typing import Any

_NUM = r"(?<![\w.])[-+\u2212]?\d[\d,.]{0,9}\s?"
#: The quantities a query asks for, with the units that show a value of them.
QUANTITIES: dict[str, tuple[re.Pattern, re.Pattern]] = {
    "pressure": (re.compile(r"\bpressures?\b", re.I), re.compile(_NUM + r"(?:bar[ga]?|mbar[ga]?|psi[ga]?|k?Pa[ga]?|MPa[ga]?|kg/cm2?)(?![A-Za-z])", re.I)),
    "temperature": (re.compile(r"\btemperatures?\b", re.I), re.compile(_NUM + r"(?:[\u00b0\u00ba\u02da]\s?[CFK]|deg\.?\s?[CFK]|degrees?\b|[CF]\b)", re.I)),
    "flow": (re.compile(r"\bflow(?:\s?rates?)?\b", re.I), re.compile(_NUM + r"(?:[MK]?M?SCF[DHM]?|BPD|MBD|bbl/d|US?GPM|gpm|m[3\u00b3]/h|kg/h|t/h)\w?\b", re.I)),
    "voltage": (re.compile(r"\bvoltages?\b", re.I), re.compile(_NUM + r"k?V(?:AC|DC)?\b")),
    "thickness": (re.compile(r"\bthickness(?:es)?\b", re.I), re.compile(_NUM + r"(?:mm|microns?|\u00b5m|um|inch(?:es)?|in\.)(?![A-Za-z])", re.I)),
}
_SAYS = r"(?:states?|gives?|specif(?:y|ies)|sets?|defines?|contains?|provides?|includes?|lists?|names?|shows?)"
_DENIES = re.compile(
    rf"\b{_SAYS}\s+no(?:ne|t)?\b|\b(?:do|does|did)\s+not\s+{_SAYS}\b|\b(?:is|are|was|were)\s+(?:not|nowhere)\s+(?:yet\s+)?(?:stated|given|specified|set|defined|"
    r"provided|included|listed|shown|found)\b|\bcould\s+not\s+be\s+found\b|\bno\s+(?:\w+\s+){0,2}(?:source|document|clause|part|page|section|schedule|specification|standard)s?\s+"
    rf"(?:\w+\s+){{0,3}}(?:{_SAYS}|give|state|set|define|provide|contain|list|show)\b|"
    r"\bsilent\s+(?:on|about)\b|\bno\b[^.;]{1,60}\b(?:is|are)\s+(?:stated|given|specified|set|defined|provided|listed|shown|found)\b", re.I)  # fmt: skip
#: Not a denial of a value: a condition ("if it is not given, ..."), that no OTHER value is given, or a clause that does not say who, how or when.
_NO_VALUE_DENIED = re.compile(rf"\b(?:no|an?|any)\s+(?:different|other|contrary|conflicting)\b(?:\s+[\w-]+){{0,4}}\s+(?:pressure|temperature|flow|voltage|thickness)|\b(?:no|any)\s+(?:different|other)\s+(?:value|limit|figure)|\b{_SAYS}\s+(?:otherwise|another)\b|\b(?:if|when|where|unless|until)\b[^.;]{{0,80}}\bnot\b|\bnot\s+{_SAYS}\s+(?:who|whom|whose|how|when|whether|why|where)\b", re.I)
_WORD = re.compile(r"[A-Za-z][A-Za-z]+(?:-[A-Za-z]+)*")
#: Words that name no subject: a source holding only these near a value says nothing about the point.
_GENERAL = frozenset(
    ["company", "contractor", "contract", "contracts", "document", "documents", "source", "sources", "clause", "clauses", "schedule", "section", "table", "feed", "specification", "specifications", "standard", "standards", "value", "values", "limit", "limits", "maximum", "minimum", "design", "operating", "operation", "condition", "conditions", "required", "requirement", "requirements", "state", "states", "stated", "given", "gives", "specify", "specifies", "specified", "defined", "provided", "provide", "shown", "shows", "found", "listed", "there", "which", "their", "these", "those", "with", "from", "this", "that", "does", "should", "shall", "must", "will", "been", "being", "have", "only", "also", "item", "query", "request", "requested", "case", "needed", "used", "under", "over", "between", "both", "each", "other", "more", "than", "either", "neither", "nor", "pressure", "pressures", "temperature", "temperatures", "flow", "rate", "rates", "voltage", "thickness", "figure", "figures", "number", "confirm", "confirmed", "information", "data", "applicable", "exact", "specific"])  # fmt: skip
NEAR = 160
MAX_SOURCES = 6


#: The app's own labels in a sentence ("AI recommendation, to be checked:", "(clause not checked)"): never a word of its subject.
_APP_LABEL = re.compile(r"\bAI recommendation\b[^:.]{0,40}:|\([^()]{0,120}\b(?:to be checked|not checked)\)", re.I)


def _own_words(sentence: str) -> str:
    """The sentence without its source marks and the app's labels."""
    from .answer import _QUOTED_CITATION

    return _APP_LABEL.sub(" ", _QUOTED_CITATION.sub(" ", sentence))


def _pattern(word: str) -> re.Pattern:
    """A word as the sources may print it: hyphen, space or neither between its parts, singular or plural."""
    parts = [re.escape(p) for p in word.lower().rstrip("s").split("-")]
    return re.compile(r"(?<![a-z])" + r"[-\s]{0,2}".join(parts), re.I)


def _subject(sentence: str) -> tuple[list[re.Pattern], list[re.Pattern]]:
    """(compound words, single words) that say what the sentence is about."""
    words = list(dict.fromkeys(w.lower() for w in _WORD.findall(sentence)))
    compound = [w for w in words if "-" in w]
    single = [w for w in words if "-" not in w and len(w) >= 5 and w not in _GENERAL]
    return [_pattern(w) for w in compound], [_pattern(w) for w in single]


def _sources_with(sentence: str, unit: re.Pattern, passages: list[dict[str, Any]]) -> list[int]:
    compound, single = _subject(sentence)
    if not compound and not single:
        return []
    need = 0 if compound else min(2, len(single))
    out = []
    for n, p in enumerate(passages, start=1):
        text = str(p.get("text") or "")
        for m in unit.finditer(text):
            near = text[max(0, m.start() - NEAR) : m.end() + NEAR]
            if all(c.search(near) for c in compound) and sum(bool(s.search(near)) for s in single) >= need:
                out.append(n)
                break
        if len(out) >= MAX_SOURCES:
            break
    return out


def denied(text: str, passages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """[{"text": the sentence as it stands, "quantity", "sources": [numbers]}]: denials beside a given source that prints such a value."""
    from .answer import _segments

    out = []
    for line in (text or "").split("\n"):
        for sentence in _segments(line):
            plain = _own_words(sentence)
            if not _DENIES.search(plain) or _NO_VALUE_DENIED.search(plain):
                continue
            # a sentence that gives a value of that kind itself denies something else
            found = {name: hits for name, (word, unit) in QUANTITIES.items() if word.search(plain) and not unit.search(plain) and (hits := _sources_with(plain, unit, passages))}
            if found:
                out.append({"text": sentence, "quantity": " and ".join(found), "sources": sorted({n for hits in found.values() for n in hits})[:MAX_SOURCES]})
    return out


def found(second: str, against: list[dict[str, Any]], check) -> list[tuple[str, set[str], dict, list]]:
    """The sentences of the second reply that GIVE a denied value: each checked by itself (`check`, the unchanged quote check), confirmed whole,
    with a value of that kind on that subject. [(sentence as checked, the kinds it gives, its counts, its claims)]."""
    from .answer import QUERY_LABELS, _segments

    out: list[tuple[str, set[str], dict, list]] = []
    for line in (second or "").split("\n"):
        for sentence in _segments(line):
            own = _own_words(sentence)
            kinds = {name for d in against for name in d["quantity"].split(" and ") if QUANTITIES[name][1].search(own) and _about(own, d["text"])}
            if not kinds or _DENIES.search(own):
                continue
            text, counts, claims, _removed = check(re.sub(r"^\s*(?:[-*\u2022]|\d{1,2}[.)])\s+", "", sentence))
            if counts["verified"] and counts["verified"] == counts["total"] and text.strip() and not any(label in text for label in QUERY_LABELS):
                out.append((text.strip(), kinds, counts, claims))
    return out


def _about(words: str, denial: str) -> bool:
    compound, single = _subject(_own_words(denial))
    return all(c.search(words) for c in compound) and sum(bool(w.search(words)) for w in single) >= (0 if compound else min(2, len(single)))


#: Said before the values, so the denial and the value after it read as what they are (no process words: the letter shows them).
SECOND_READING = "However, the sources give this: "


def answered(text: str, against: list[dict[str, Any]], values: list[tuple[str, set[str], dict, list]]) -> tuple[str, list]:
    """(the first reply with each denial labelled and the values found put after it, the values used). NOTHING of the first reply is ever taken
    away or changed: whether the value answers the denied point (the same item, the same limit) is the engineer's to judge."""
    from .answer import _with_query_label

    used: list = []
    for d in {d["text"]: d for d in against}.values():
        wanted = set(d["quantity"].split(" and "))
        mine = list({v[0]: v for v in values if v[1] & wanted and _about(_own_words(v[0]), d["text"]) and v[0] not in text}.values())[:2]
        new = _with_query_label(d["text"]) + (f" {SECOND_READING}{' '.join(v[0] for v in mine)}" if mine else "")
        whole = re.escape(d["text"]) + ("" if d["text"].rstrip(" *_")[-1:] in ".!?" else r"(?=[ \t]*(?:\n|$))")  # never the head of a longer sentence
        text, put = re.subn(whole, lambda _m, new=new: new, text)
        used += mine if put else []  # only a value that is shown is counted
    return text, used
