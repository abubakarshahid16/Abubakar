"""THE SENTENCES OF A LETTER, LOOKED AT BY CODE (audit of 28 Dec 2026): a sentence on cost, time or permission that names no source, and what the
second writing took out and added. No AI and no change to a word: each finding is a hint for the person who reads the letter.

`alone` : the sentences that settle cost, time, a permission or a refusal and carry no source mark. Not named are a sentence that only keeps COMPANY's
          rights or orders no change, a place still to fill in, and one that sums up what a marked sentence of the letter says.
`compared` : the sentences of the first writing without a like in the second, and the other way round. `facts` says the same of dates, quantities and who pays. `weighty` picks those that a person has to
          see before the letter goes: a right or a condition that went, a permission or a promise that came."""

from __future__ import annotations

import re
from itertools import pairwise

_SOURCE = re.compile(r"\[S\d{1,3}\]")
_ABBREVIATED = re.compile(r"(?:\b(?:No|Nos|Art|Cl|Rev|Mr|Mrs|Ms|Dr|Sr|Jr|Eng|Ref|approx|e\.g|i\.e|vs|Sec|Sect|Fig|para|Co|Ltd|Inc|etc|a\.m|p\.m|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec|(?-i:[A-Z]))|^\W*\(?\w{1,2})\.$", re.IGNORECASE)
#: What settles something between the two sides.
_MONEY_TIME = re.compile(r"\b(?:pays?|paid|payable|reimburs\w+|compensat\w+|bears?|deducts?|extends?|grants?|free of charge|included in the (?:contract )?price|"
                         r"no (?:more|extra|additional|further) (?:time|costs?|payments?)|(?:gives?|gets?|has)\b[^.;]{0,30}\b(?:extension|more time|additional time|extra time)|"
                         r"at (?:no|(?:its|CONTRACTOR.?s|COMPANY.?s)(?: own)?) (?:extra |additional )?(?:costs?|expense))\b", re.IGNORECASE)
_PERMITS = re.compile(r"\b(?:(?-i:may)|approves?|(?:is|are|was|were|been|be) approved|agree(?:s|d)?|accept(?:s|ed)?|no objection|permitted|permits?(?= (?:CONTRACTOR|the|it|this|them)\b)|allow(?:s|ed)?|consents?|waive[sd]?|(?:prior|COMPANY.?s) (?:written )?approval|releases?|can (?:proceed|start|begin|go ahead))\b", re.IGNORECASE)
_REFUSES = re.compile(r"\b(?:rejects?|rejected|refuses?|not (?:agreed?|accept(?:ed|able)?|approved?|entitled|allowed|permitted)|no (?:right|entitlement|claim)|bears?|at (?:its|CONTRACTOR'?s) own)\b", re.IGNORECASE)
#: What only keeps COMPANY safe: it gives nothing away and needs no page.
_KEEPS = re.compile(
    r"\b(?:orders? no|(?:is|are|makes?|means?|gives?|contains?|constitutes?) (?:no|not an?)|accepts? no|approves? no(?:thing)?|no\b[^.;]{0,40}\b(?:is|are) approved|sole discretion|agrees? to no|waives? no\w*|releases? no\w*|"
    r"(?:does|do|shall|will) not (?:order|change|amend|approve|accept|waive|release|relieve|extend|constitute|mean|give)|without (?:any )?(?:change|prejudice|waiv\w+)|"
    r"(?:keeps?|reserves?|retains?)\b[^.;]{0,40}\brights?|rights? (?:remain|stay|are)\b[^.;]{0,20}\b(?:reserved|kept)|remains? (?:fully )?responsible)\b", re.IGNORECASE)  # fmt: skip
#: A right, a condition or a limit: what the contractor may no longer have to keep when it goes.
_LIMITS = re.compile(r"\b(?:rights?|reserv\w+|suspen\w+|deduct\w*|set[- ]off|provided that|on condition|conditional|subject to|only (?:after|when|if)|not (?:before|until)|until|unless|before|must|shall|at least|minimum|no\b[^.;]{0,60}\b(?:may|can) be|(?:lower|less|later) than|no (?:change|order|approval|waiver)|own cost|bears?)\b", re.IGNORECASE)
_GIVES = re.compile(r"\b(?:(?-i:may)|approves?|agrees?|accepts?|no objection|permits?(?= (?:CONTRACTOR|the|it|this|them)\b)|allows?|consents?|waives?|pays?|will (?:pay|provide|send|issue|give)|can (?:proceed|start|begin|go ahead))\b", re.IGNORECASE)
_NOT = re.compile(r"\b(?:not|no|never|neither|without)\b", re.IGNORECASE)
#: "the Approved Vendors List", "the Price Breakdown": a name settles nothing.
_NAME = re.compile(r"(?<=[A-Za-z,;] )(?:[A-Z][a-z]+[ -]){1,5}[A-Z][a-z]+")
#: A date, a quantity with its unit, or who pays.
_FACT = re.compile(r"\b\d{1,2} [A-Z][a-z]{2,8} \d{4}\b|\b\d+(?:[.,]\d+)*\)?(?: ?\([a-z -]+\))?\s*(?:%|per ?cent\b|(?:working |calendar )?(?:days?|weeks?|months?|hours?)\b|(?:KWD|USD|SAR|KD|EUR)\b)|"
                   r"\b(?:KWD|USD|SAR|KD|EUR)\s*\d+(?:[.,]\d+)*|\b(?:COMPANY|CONTRACTOR)\s+(?:pays|bears)\b")
_SMALL = frozenset(["that", "this", "with", "from", "have", "been", "will", "shall", "company", "contractor", "letter", "under", "which", "their", "there", "these", "those"])
#: Two sentences are alike when this share of the shorter one's words stands in the other; for "went" and "came" the words of the sentence itself count.
LIKE = 0.5
#: One sentence that became two: this share of its words stands in two neighbours together.
BOTH = 0.8


def split(letter: str, parts: bool = False) -> list[str]:
    """The sentences (`parts`: also what a ";" parts); a source mark behind the full stop belongs to the sentence before it, and "No. 12" is no end."""
    out: list[str] = []
    ends = re.compile(r"(?<=[.!?;:])\s+" if parts else r"(?<=[.!?:])\s+")
    for paragraph in re.split(r"\n+", re.sub(r"(?<=[^\n.:;!?\]])[ \t]*\n(?=[a-z])", " ", letter)):  # a line broken inside a sentence
        begins = True
        for part in ends.split(paragraph.strip()):
            marks = re.match(r"(?:\[S\d{1,3}\][\s.,;]*)+", part)
            if out and not begins and marks:
                out[-1] += " " + marks[0].strip()
                part = part[marks.end() :]
            if not part.strip():
                continue
            if out and not begins and (_ABBREVIATED.search(out[-1]) or out[-1].endswith(":") or (part[0].islower() and not out[-1].endswith(";")) or out[-1].count("(") > out[-1].count(")")):
                out[-1] += " " + part
            else:
                out.append(part)
            begins = False
    return out


def _words(text: str) -> set[str]:
    bare = _SOURCE.sub(" ", text).casefold()
    long = {w[:6] for w in re.findall(r"[^\W\d_]{4,}", bare) if w not in _SMALL} | set(re.findall(r"\d+(?:[.,]\d+)*", bare))
    return long or set(re.findall(r"\w+", bare))


def _share(one: str, other: str) -> float:
    words = _words(one)
    return len(words & _words(other)) / len(words) if words else 1.0


def _against(text: str) -> bool:
    """A "not" of the sentence itself; one in brackets speaks of something beside it."""
    return bool(_NOT.search(re.sub(r"\([^()]*\)", " ", text)))


def _behind(every: list[str], n: int) -> bool:
    """The source stands right behind: in the list that this line opens, or for a refusal in the next sentence. For a permission that is not enough."""
    following = n + 1 < len(every) and bool(_SOURCE.search(every[n + 1]))
    return following and (every[n].endswith(":") or bool(_REFUSES.search(every[n]) or _against(every[n])))


def alone(letter: str) -> list[str]:
    """The sentences that settle cost, time, a permission or a refusal without naming a source."""
    every = split(letter)
    marked = [x for x in every if _SOURCE.search(x)]
    out = []
    for n, x in enumerate(every):
        if _SOURCE.search(x) or _behind(every, n) or re.search(r"[\[(]\s*COMPANY\b", x):
            continue
        named = _NAME.sub(" ", x)
        bare = settles = _KEEPS.sub(" ", named)
        if bare != named and not re.search(r"\b(?:pays?|paid|bears?|may|approves?|agrees?)\b", bare):
            continue  # it only keeps COMPANY safe
        if not any(p.search(settles) for p in (_MONEY_TIME, _PERMITS, _REFUSES)):
            continue
        if any(_share(x, y) >= LIKE and _against(x) == _against(y) for y in marked):
            continue  # it sums up what a marked sentence says
        out.append(_plain(x))
    return out


def compared(first: str, second: str) -> tuple[list[str], list[str]]:
    """(sentences of the first writing without a like in the second, sentences of the second without a like in the first)."""
    was, now = split(first, parts=True), split(second, parts=True)

    def lone(some: list[str], others: list[str]) -> list[str]:
        return [_plain(x) for x in some if not any(_share(x, y) >= LIKE and _against(x) == _against(y) for y in others)
                and not any(_share(x, f"{y} {z}") >= BOTH for y, z in pairwise(others))]

    return lone(was, now), lone(now, was)


def facts(first: str, second: str) -> tuple[list[str], list[str]]:
    """The sentences with a date, a quantity or a payer that the other writing holds nowhere, also when the rest of the sentence is the same."""

    def of(x: str) -> set[str]:
        return {re.sub(r"\([a-z -]+\)|[\s,)]", "", m[0].casefold()) for m in _FACT.finditer(_SOURCE.sub("", x))}

    was, now = split(first, parts=True), split(second, parts=True)
    return [_plain(x) for x in was if of(x) - of(second)], [_plain(x) for x in now if of(x) - of(first)]


def weighty(went: list[str], came: list[str]) -> tuple[list[str], list[str]]:
    """Of these the ones a person has to see: a right or a condition that went, a permission or a promise that came."""
    return ([x for x in went if _LIMITS.search(x) and not x.endswith(":")],
            [x for x in came if _GIVES.search(re.sub(r"\bCOMPANY may\b", " ", _NAME.sub(" ", x))) and not _against(x)])  # fmt: skip


def _plain(sentence: str) -> str:
    return " ".join(re.sub(r"^\W*(?:\d{1,2}[.)]|\(?[a-z]\))\s+", "", _SOURCE.sub("", sentence)).split()).replace(" .", ".")
