"""A QUERY REPLY THAT SAYS A VALUE IS NOT STATED, READ AGAINST THE SOURCES IT WAS GIVEN (scores of 22 Dec 2026: a reply told the contractor
that the contract states no temperature for an operation, while ten of the sources in front of the AI gave one).

`denied(text, passages)` finds each sentence that denies a pressure, a temperature, a flow, a voltage or a thickness ("states no ...", "is not
given") and the numbers of the sources that print such a value, with its unit, close to the words the sentence is about. Code decides
nothing about the value: the connected Claude app is asked ONCE to read those sources again (`answer_correction.reread`). Only its confirmed
sentences that give the value are taken, in the place of the denial; every other sentence of the first reply stays exactly as it was
(`answered`), and a denial that still stands is labelled, never deleted. Nothing here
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
    r"provided|included|listed|shown|found)\b|\bsilent\s+(?:on|about)\b|\bno\b[^.;]{1,60}\b(?:is|are)\s+(?:stated|given|specified|set|defined|provided|listed|shown|found)\b", re.I)  # fmt: skip
#: Not a denial of a value: a condition ("if it is not given, ..."), or a clause that does not say who, how or when.
_NO_VALUE_DENIED = re.compile(rf"\b(?:if|when|where|unless|until)\b[^.;]{{0,80}}\bnot\b|\bnot\s+{_SAYS}\s+(?:who|whom|whose|how|when|whether|why|where)\b", re.I)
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


#: A BARE denial, the only one ever replaced: "The contract states no <value> for <subject>." and nothing else. A sentence with a party, a
#: reason, a second verb, a bullet or a source keeps its place, labelled: what else it says is never lost.
_BARE = re.compile(
    rf"(?:the\s+)?(?:contract|contract\s+documents?|feed|specifications?|standards?|sources?|clause\s[\w.]+|schedule\s\w+)\s+(?:{_SAYS}\s+no|(?:do|does)\s+not\s+{_SAYS})"
    r"\s+(?P<rest>[\w\s/-]{1,120})\.", re.I)
_SAYS_MORE = re.compile(r"\b(?:as|because|since|so|if|company|contractor|vendor|licensor|supplier|is|are|was|be|has|have|shall|must|may|will|can|should|therefore|which|that|"
                        r"accepts?|agrees?|rejects?|approves?|objection)\b", re.I)  # fmt: skip


def _bare(sentence: str) -> bool:
    m = _BARE.fullmatch(" ".join(_own_words(sentence).split())) if "[S" not in sentence else None
    return bool(m) and not _SAYS_MORE.search(m.group("rest"))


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
            text, counts, claims, _removed = check(sentence)
            if counts["verified"] and counts["verified"] == counts["total"] and text.strip() and not any(label in text for label in QUERY_LABELS):
                out.append((text.strip(), kinds, counts, claims))
    return out


def _about(words: str, denial: str) -> bool:
    compound, single = _subject(_own_words(denial))
    return all(c.search(words) for c in compound) and sum(bool(w.search(words)) for w in single) >= (0 if compound else min(2, len(single)))


def _all_about(words: str, denial: str) -> bool:
    """Every subject word of the denial is in the value's sentence: a value for the vessel never answers for the pump."""
    compound, single = _subject(_own_words(denial))
    return all(w.search(words) for w in (*compound, *single))


def answered(text: str, against: list[dict[str, Any]], values: list[tuple[str, set[str], dict, list]], second: str = "") -> tuple[str, list[dict[str, Any]], list]:
    """(the first reply with each value said where it was denied, the denials that still stand, the values used). Every other sentence stays
    exactly as it was. Only a bare denial (`_BARE`) is replaced, when every kind it denies is given for every word of its subject and the second
    reading (`second`) does not deny it again; any other stays, labelled, with the value after it."""
    from .answer import _segments, _with_query_label

    again = [own for line in (second or "").split("\n") for s in _segments(line) if _DENIES.search(own := _own_words(s))]
    still, used = [], []
    for d in {d["text"]: d for d in against}.values():
        wanted = set(d["quantity"].split(" and "))
        mine = [v for v in values if v[1] & wanted and _about(_own_words(v[0]), d["text"]) and v[0] not in text][:2]
        full = [v for v in mine if _all_about(_own_words(v[0]), d["text"])]
        if full and _bare(d["text"]) and wanted <= set().union(*(v[1] for v in full)) and not any(_about(own, d["text"]) for own in again):
            mine, new = full, " ".join(v[0] for v in full)
        else:
            new = " ".join([_with_query_label(d["text"]), *(v[0] for v in mine)])
            still.append(d)
        whole = re.escape(d["text"]) + ("" if d["text"].rstrip()[-1:] in ".!?" else r"(?=[ \t]*(?:\n|$))")  # never the head of a longer sentence
        text = re.sub(whole, lambda _m, new=new: new, text)
        used += mine
    return text, still, used
