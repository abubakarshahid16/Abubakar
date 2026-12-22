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
    from .answer import _QUOTED_CITATION, _segments

    out = []
    for line in (text or "").split("\n"):
        for sentence in _segments(line):
            plain = _QUOTED_CITATION.sub(" ", sentence)
            if not _DENIES.search(plain) or _NO_VALUE_DENIED.search(plain):
                continue
            # a sentence that gives a value of that kind itself denies something else
            found = {name: hits for name, (word, unit) in QUANTITIES.items() if word.search(plain) and not unit.search(plain) and (hits := _sources_with(plain, unit, passages))}
            if found:
                out.append({"text": sentence, "quantity": " and ".join(found), "sources": sorted({n for hits in found.values() for n in hits})[:MAX_SOURCES]})
    return out


def keeps_all(first: tuple[str, dict], second: tuple, against: list[dict[str, Any]]) -> bool:
    """True when the second checked reply confirms at least as many points, still rests on every source the first one cited, and still speaks
    about what each denial was about: a second reply may never cost the first one's points, nor leave the denied one out."""
    from .answer import _CITATION, _QUOTED_CITATION, _segments

    def cited(text: str) -> set[str]:
        return {m.group(1) for m in _CITATION.finditer(_QUOTED_CITATION.sub(lambda m: f"[S{m.group(1)}]", text))}

    said = second[0]
    sentences = [_QUOTED_CITATION.sub(" ", s) for line in said.split("\n") for s in _segments(line)]

    def spoken_of(denial: dict[str, Any]) -> bool:
        compound, single = _subject(_QUOTED_CITATION.sub(" ", denial["text"]))
        kinds = [QUANTITIES[name][0] for name in denial["quantity"].split(" and ")]
        need = 0 if compound else min(2, len(single))
        return all(any(kind.search(s) and all(c.search(s) for c in compound) and sum(bool(w.search(s)) for w in single) >= need for s in sentences)
                   for kind in kinds)

    about = all(spoken_of(d) for d in against)
    return second[1]["verified"] >= first[1]["verified"] and cited(first[0]) <= cited(said) and about


def labelled(text: str, still: list[dict[str, Any]]) -> str:
    """The reply with each such sentence carrying the one "to be checked" label; no word of it is changed."""
    from .answer import _with_query_label

    for sentence in dict.fromkeys(d["text"] for d in still):
        text = text.replace(sentence, _with_query_label(sentence))
    return text
