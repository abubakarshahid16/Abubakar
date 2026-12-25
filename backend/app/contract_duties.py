"""What a contract paper asks the CONTRACTOR to hand over, read from its sentences by code.

The first version took every passage of every paper that held the word "submit" and a section number: standards, answers and COMPANY's own
duties came with it, and the page showed 269 lines nobody could use (25 Dec 2026). Here a sentence counts only when it says that the
contractor (or its vendor) must hand over a paper that has a name: a closed form, so what does not fit is left out, never guessed."""

from __future__ import annotations

import re

#: What can be handed over and followed on a list. Singular; the plural is read too.
_KINDS = (
    "report|programme|program|schedule|plan|procedure|manual|certificate|register|datasheet|calculation|specification|dossier|drawing|diagram|"
    "list|record|statement|minutes|invoice|bond|insurance|guarantee|proposal|log|model|stud(?:y|ie)"
)
_NOUN = (
    r"(?:data\s+(?:sheet|book)|method\s+statement|bill\s+of\s+(?:materials|quantities)|"
    + _KINDS
    + r")s?\b"
)
_WHO = re.compile(
    r"\b(?:sub-?contractor|contractor|vendor|supplier|manufacturer|seller)s?\b(?!['\u2019])",
    re.I,
)
_MUST = re.compile(r"\b(?:shall|must|will|is\s+required\s+to|is\s+to|are\s+to)\b", re.I)
_OTHER = re.compile(r"\b(?:company|client|owner)\b", re.I)
#: a word that ends the name of a paper
_STOP = (
    r"(?:a|an|the|its|his|their|all|any|each|every|and|or|to|for|from|in|on|at|by|with|within|which|that|who|as|if|when|where|not|no|of|"
    r"before|after|prior|upon|until|during|per|is|are|be|shall|must|will|such|this|these|those|company|contractor|vendor)"
)
_WORD = rf"(?!{_STOP}\b)[A-Za-z][\w/&'\u2019-]*"
_TO_WHOM = r"(?:to\s+(?:the\s+)?(?:company|client|owner)(?:['\u2019]s\s+representative|\s+representative)?)"
_WHY = r"(?:for\s+(?:its\s+|company['\u2019]s\s+)?(?:prior\s+)?(?:review|approval|acceptance|information|comments?)(?:\s+(?:and|or|/)\s+(?:approval|acceptance|comments?|information))*)"
_THING = rf"(?P<thing>(?:{_WORD}\s+){{0,6}}?{_NOUN}(?:\s+of\s+(?:the\s+)?{_WORD}(?:\s+{_WORD}){{0,3}})?)"
_BEFORE = rf"(?:\s*,?\s*(?:{_TO_WHOM}|{_WHY}|with\s+(?:its|the)\s+(?:bid|proposal|tender)))*\s*,?\s*"
_COPIES = r"(?:[\w()-]+\s+){0,5}?cop(?:y|ies)\s+of\s+"
_FIRST = rf"{_BEFORE}(?:{_COPIES})?(?:(?:a|an|the|its|all|any|each|every)\s+){{0,2}}"
_HANDS_OVER = re.compile(
    rf"^\s*(?:,[^,;]{{1,60}},\s*)?(?:(?:also|then|promptly|regularly|prepare\s+and|develop\s+and|compile\s+and|issue\s+and|maintain\s+and)\s+)*"
    rf"(?:submit|deliver|provide|furnish|supply|issue){_FIRST}{_THING}",
    re.I,
)
#: "The weld log shall be submitted ...": the paper stands first
_IS_HANDED_OVER = re.compile(
    rf"^\s*(?:\d+(?:\.\d+)*\.?\s+|\(?[\da-z]{{1,3}}[.)]\s+)?(?:(?:a|an|the|all|any|each|every)\s+){{0,2}}{_THING}\s+(?:shall|must|will|is\s+to|are\s+to)\s+(?:also\s+)?be\s+"
    r"(?:prepared\s+and\s+|issued\s+and\s+)?(?:submitted|delivered|furnished)\b(?P<rest>.*)$",
    re.I,
)
#: handed over BY somebody else, or TO the contractor: not the contractor's duty to COMPANY
_NOT_OURS = re.compile(
    r"\bby\s+(?:the\s+)?(?:company|client|owner|others|third)\b|\bto\s+(?:the\s+)?(?:contractor|vendor|supplier)\b",
    re.I,
)
_WHEN = re.compile(
    r"\b(?:no\s+later\s+than|not\s+later\s+than|at\s+least|within)\s+(?:a\s+period\s+of\s+)?(?:[a-z-]+\s+)?\(?\d*\)?\s*(?:calendar\s+|working\s+|business\s+)?"
    r"(?:days?|weeks?|months?)\b(?:\s+(?:of|after|from|before|prior\s+to|following)\s+[^,.;:]{3,80})?"
    r"|\b(?:daily|weekly|bi-?weekly|fortnightly|monthly|quarterly|annually)\b"
    r"|\b(?:prior\s+to|before|upon)\s+(?:the\s+)?(?:start|commencement|completion|mobili[sz]ation|delivery|shipment|fabrication|testing|handover|purchase|mechanical\s+completion)\b[^,.;:]{0,60}",
    re.I,
)

#: the thing, its kind, the words that say by when (None when the sentence gives none), the sentence
Duty = tuple[str, str, str | None, str]
_LONGEST = 600
#: a "sentence" of a table without a full stop can be a whole page: its beginning is read
_READ = 2000


def _sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.;])\s+(?=[A-Z(\d])", " ".join(text.split()))


def _kind(thing: str) -> str:
    """The first paper named: "list of drawings" is a list."""
    return " ".join((re.search(_NOUN, thing, re.I) or [""])[0].lower().split())


def _asked(sentence: str) -> str | None:
    sentence = sentence[:_READ]
    if whole := _IS_HANDED_OVER.match(sentence):
        return None if _NOT_OURS.search(whole["rest"]) else whole["thing"]
    for who in _WHO.finditer(sentence):
        before = sentence[: who.start()].rstrip().lower()
        if re.search(
            r"\b(?:to|by|with|from|of|for|on)(?:\s+(?:the|each|any))?$", before
        ):
            continue  # "a notice to the contractor shall ..."
        must = _MUST.search(sentence, who.end(), who.end() + 90)
        if must is None or _OTHER.search(sentence[who.end() : must.start()]):
            continue
        if found := _HANDS_OVER.match(sentence[must.end() :]):
            return found["thing"]
    return None


def read(text: str) -> list[Duty]:
    """The papers a passage asks the contractor for, in reading order."""
    found: list[Duty] = []
    for sentence in _sentences(text):
        thing = _asked(sentence)
        if thing is None:
            continue
        when = _WHEN.search(sentence)
        said = (
            sentence
            if len(sentence) <= _LONGEST
            else sentence[:_LONGEST].rsplit(" ", 1)[0] + " …"
        )
        found.append(
            (
                thing[:1].upper() + thing[1:],
                _kind(thing),
                when[0].strip() if when else None,
                said,
            )
        )
    return found
