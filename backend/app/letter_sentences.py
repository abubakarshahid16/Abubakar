"""THE SENTENCES OF A LETTER, LOOKED AT BY CODE (audit of 28 Dec 2026): a sentence on cost, time or permission that names no source, and what the
second writing took out and added. No AI and no change to a word: each finding is a hint for the person who reads the letter.

`alone` : the sentences that settle cost, time, a permission or a refusal and carry no source mark. Not named are a sentence that only keeps COMPANY's
          rights or orders no change, a place still to fill in, and one that sums up what a marked sentence of the letter says.
`compared` : the sentences of the first writing without a like in the second, and the other way round. `weighty` picks those that a person has to
          see before the letter goes: a right or a condition that went, a permission or a promise that came."""

from __future__ import annotations

import re

_SOURCE = re.compile(r"\[S\d{1,3}\]")
_ABBREVIATED = re.compile(r"(?:\b(?:No|Nos|Art|Cl|Rev|Mr|Mrs|Ms|Dr|Eng|Ref|approx|e\.g|i\.e|vs|Sec|Fig|para)|^\W*\(?\w{1,2})\.$", re.IGNORECASE)
#: What settles something between the two sides.
_MONEY_TIME = re.compile(r"\b(?:costs?|expenses?|pa(?:y|ys|id|yable|yments?)|reimburs\w+|compensat\w+|prices?|fees?|charges?|free of charge|extension of time|more time|additional time|extra time|delay(?:s|ed)?)\b", re.IGNORECASE)
_PERMITS = re.compile(r"\b(?:may|approv(?:es?|ed)|agree(?:s|d)?|accept(?:s|ed)?|no objection|permit(?:s|ted)?|allow(?:s|ed)?|consents?|waive[sd]?|releases?|can (?:proceed|start|begin|go ahead))\b", re.IGNORECASE)
_REFUSES = re.compile(r"\b(?:rejects?|rejected|refuses?|not (?:agreed?|accept(?:ed|able)?|approved?|entitled|allowed|permitted)|no (?:right|entitlement|claim)|bears?|at (?:its|CONTRACTOR'?s) own)\b", re.IGNORECASE)
#: What only keeps COMPANY safe: it gives nothing away and needs no page.
_KEEPS = re.compile(
    r"\b(?:orders? no|(?:is|are|makes?|means?|gives?|contains?|constitutes?) (?:no|not an?)|accepts? no|approves? no|agrees? to no|waives? no\w*|releases? no\w*|"
    r"(?:does|do|shall|will) not (?:order|change|amend|approve|accept|waive|release|relieve|extend|constitute|mean|give)|without (?:any )?(?:change|prejudice|waiv\w+)|"
    r"(?:keeps?|reserves?|retains?)\b[^.;]{0,40}\brights?|rights? (?:remain|stay|are)\b[^.;]{0,20}\b(?:reserved|kept)|remains? (?:fully )?responsible)\b", re.IGNORECASE)  # fmt: skip
#: A right, a condition or a limit: what the contractor may no longer have to keep when it goes.
_LIMITS = re.compile(r"\b(?:rights?|reserv\w+|suspen\w+|deduct\w*|set[- ]off|provided that|on condition|conditional|subject to|only (?:after|when|if)|not (?:before|until)|until|unless|before|must|shall|no (?:change|order|approval|waiver)|own cost|bears?)\b", re.IGNORECASE)
_GIVES = re.compile(r"\b(?:may|approves?|agrees?|accepts?|no objection|permits?|allows?|consents?|waives?|pays?|will (?:pay|provide|send|issue|give)|can (?:proceed|start|begin|go ahead))\b", re.IGNORECASE)
_NOT = re.compile(r"\b(?:not|no|never|neither|without)\b", re.IGNORECASE)
_SMALL = frozenset(["that", "this", "with", "from", "have", "been", "will", "shall", "company", "contractor", "letter", "under", "which", "their", "there", "these", "those"])
#: Two sentences are alike when this share of the shorter one's words stands in the other; for "went" and "came" the words of the sentence itself count.
LIKE = 0.5


def split(letter: str) -> list[str]:
    """The sentences; a source mark behind the full stop belongs to the sentence before it, and "No. 12" is no end."""
    out: list[str] = []
    for paragraph in re.split(r"\n+", letter):
        begins = True
        for part in re.split(r"(?<=[.!?;:])\s+", paragraph.strip()):
            marks = re.match(r"(?:\[S\d{1,3}\][\s.,;]*)+", part)
            if out and not begins and marks:
                out[-1] += " " + marks[0].strip()
                part = part[marks.end() :]
            if not part.strip():
                continue
            if out and not begins and (_ABBREVIATED.search(out[-1]) or out[-1].endswith(":")):
                out[-1] += " " + part
            else:
                out.append(part)
            begins = False
    return out


def _words(text: str) -> set[str]:
    bare = _SOURCE.sub(" ", text).casefold()
    return {w[:6] for w in re.findall(r"[^\W\d_]{4,}", bare) if w not in _SMALL} | set(re.findall(r"\d+(?:[.,]\d+)*", bare))


def _share(one: str, other: str) -> float:
    words = _words(one)
    return len(words & _words(other)) / len(words) if words else 1.0


def alone(letter: str) -> list[str]:
    """The sentences that settle cost, time, a permission or a refusal without naming a source."""
    every = split(letter)
    marked = [x for x in every if _SOURCE.search(x)]
    out = []
    for x in every:
        if _SOURCE.search(x) or re.search(r"[\[(]\s*COMPANY\b", x):
            continue
        bare = _KEEPS.sub(" ", x)
        settles = bare if bare != x else x
        if bare != x and not re.search(r"\b(?:pays?|paid|bears?|may|approves?|agrees?)\b", bare):
            continue  # it only keeps COMPANY safe
        if not any(p.search(settles) for p in (_MONEY_TIME, _PERMITS, _REFUSES)):
            continue
        if any(_share(x, y) >= LIKE and bool(_NOT.search(x)) == bool(_NOT.search(y)) for y in marked):
            continue  # it sums up what a marked sentence says
        out.append(_plain(x))
    return out


def compared(first: str, second: str) -> tuple[list[str], list[str]]:
    """(sentences of the first writing without a like in the second, sentences of the second without a like in the first)."""
    was, now = split(first), split(second)

    def lone(some: list[str], others: list[str]) -> list[str]:
        return [_plain(x) for x in some if not any(_share(x, y) >= LIKE and bool(_NOT.search(x)) == bool(_NOT.search(y)) for y in others)]

    return lone(was, now), lone(now, was)


def weighty(went: list[str], came: list[str]) -> tuple[list[str], list[str]]:
    """Of these the ones a person has to see: a right or a condition that went, a permission or a promise that came."""
    return [x for x in went if _LIMITS.search(x)], [x for x in came if _GIVES.search(x) and not _NOT.search(x)]


def _plain(sentence: str) -> str:
    return " ".join(re.sub(r"^\W*(?:\d{1,2}[.)]|\(?[a-z]\))\s+", "", _SOURCE.sub("", sentence)).split()).replace(" .", ".")
