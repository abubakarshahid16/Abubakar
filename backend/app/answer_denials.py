"""A QUERY REPLY THAT SAYS A VALUE IS NOT STATED, READ AGAINST THE SOURCES IT WAS GIVEN (scores of 22 Dec 2026: a reply told the contractor
that the contract states no temperature for an operation, while ten of the sources in front of the AI gave one).

`denied(text, passages)` finds each sentence that denies a pressure, a temperature, a flow, a voltage or a thickness ("states no ...", "is not
given") and the numbers of the sources that print such a value, with its unit, close to the words the sentence is about. Code decides
nothing about the value: the connected Claude app is asked ONCE to read those sources again and write the reply again
(`answer_correction.reread`), and a denial that still stands beside such a source is labelled, never deleted (`answer`). Nothing here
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
    "company contractor contract contracts document documents source sources clause clauses schedule section table feed specification specifications "
    "standard standards value values limit limits maximum minimum design operating operation condition conditions required requirement requirements state states "
    "stated given gives specify specifies specified defined provided provide shown shows found listed there which their these those with from this that does "
    "should shall must will been being have only also item query request requested case needed used under over between both each other more than either neither nor "
    "pressure pressures temperature temperatures flow rate rates voltage thickness figure figures number confirm confirmed information data applicable exact specific".split())  # fmt: skip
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


_NEGATION = frozenset("no not none nor neither never cannot without unless except only until".split())
SAME_WORDS = 0.85


def _said_again(sentence: str, others: list[set[str]]) -> bool:
    """True when one of `others` says this sentence again: nearly all of the same words, and every number and negation the same."""
    words = _bag(sentence)
    hard = {w for w in words if w in _NEGATION or any(ch.isdigit() for ch in w)}
    return any(len(words & o) >= SAME_WORDS * max(len(words), len(o)) and hard == {w for w in o if w in _NEGATION or any(ch.isdigit() for ch in w)} for o in others)


def _bag(sentence: str) -> set[str]:
    return set(re.findall(r"[^\W_]+(?:[.,]\d+)*", sentence.lower()))


def keeps_all(first: str, second: str, against: list[dict[str, Any]]) -> bool:
    """True when the second checked reply says every sentence of the first one again, with its sources, except those about what was denied, and
    still speaks about each of those: a second reply may never cost the first one a point, a condition or a position."""
    from .answer import _CITATION, _QUOTED_CITATION, _segments

    def sentences(text: str) -> list[tuple[str, set[str]]]:
        """(words without their source marks, sources) of each sentence."""
        marked = _QUOTED_CITATION.sub(lambda m: f"[S{m.group(1)}]", text)
        return [(_CITATION.sub(" ", s), {m.group(1) for m in _CITATION.finditer(s)}) for line in marked.split("\n") for s in _segments(line) if s.strip()]

    abouts = []
    for d in against:
        compound, single = _subject(_own_words(d["text"]))
        for name in d["quantity"].split(" and "):
            abouts.append((QUANTITIES[name][0], compound, single, 0 if compound else min(2, len(single))))

    def speaks_of(words: str, about: tuple) -> bool:
        kind, compound, single, need = about
        return bool(kind.search(words)) and all(c.search(words) for c in compound) and sum(bool(w.search(words)) for w in single) >= need

    new = sentences(second)
    kept = all(any(sources <= theirs and _said_again(words, [_bag(said)]) for said, theirs in new)
               for words, sources in sentences(first) if _bag(words) and not any(speaks_of(words, a) for a in abouts))
    return kept and all(any(speaks_of(words, a) for words, _sources in new) for a in abouts)


def labelled(text: str, still: list[dict[str, Any]]) -> str:
    """The reply with each such sentence carrying the one "to be checked" label; no word of it is changed."""
    from .answer import _with_query_label

    for sentence in dict.fromkeys(d["text"] for d in still):
        text = text.replace(sentence, _with_query_label(sentence))
    return text
