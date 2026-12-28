"""THE SENTENCES OF A LETTER, LOOKED AT BY CODE (audit of 28 Dec 2026): a sentence on cost, time or permission that names no source, and what the
second writing took out and added. No AI and no change to a word: each finding is a hint for the person who reads the letter.

`alone` : the sentences that settle cost, time, a permission or a refusal and carry no source mark. Not named are a sentence that only keeps COMPANY's
          rights or orders no change, a place still to fill in, and one that sums up what a marked sentence of the letter says.
`compared` : the sentences of the first writing without a like in the second, and the other way round. `facts` says the same of dates, quantities and who pays. `weighty` picks those that a person has to
          see before the letter goes: a right or a condition that went, a position that came; `turned` those that stayed and turn on another condition, leave or party."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from itertools import pairwise

_SOURCE = re.compile(r"\[S\d{1,3}\]")
_ABBREVIATED = re.compile(r"(?:\b(?:No|Nos|Art|Cl|Rev|Mr|Mrs|Ms|Dr|Sr|Jr|Eng|Ref|approx|e\.g|i\.e|vs|Sec|Sect|Fig|para|Co|Ltd|Inc|etc|a\.m|p\.m|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec|(?-i:[A-Z]))|^\W*\(?\w{1,2})\.$", re.IGNORECASE)
#: A letter marks every sentence that takes a position, so one without a mark settles something unless it is plainly one of the kinds below: words for
#: "settles" were always too few (17 of 26 tried sentences slipped through, 28 Dec 2026).
#: What money, time or leave brings into a sentence that otherwise only asks for something.
_DECIDES = re.compile(r"\b(?:pays?|paid|payable|costs?|expenses?|charge|bears?|carr(?:y|ies)|deducts?|extends?|extension|grants?|more time|extra time|(?-i:may)|free to|allowed|permitted|approves?|agree[sd]?|accept(?:s|ed)?|no objection|waive[sd]?|releases?|consents?|"
                      r"reject(?:s|ed)?|refuse[sd]?|declined?|entitled|entitlement)\b", re.IGNORECASE)
#: CONTRACTOR is asked to hand something over or to say something.
_ASKS = re.compile(r"\b(?:CONTRACTOR|it|and|please|then|also)\s+(?:(?:shall|must|is (?:asked|requested) to|therefore|then|also|first)\s+)*(?:re-?)?(?:sends?|submits?|provides?|gives?|names?|states?|shows?|attach(?:es)?|informs?|tells?|includes?|corrects?|hands?|returns?|confirms?|marks?|lists?|explains?|repl(?:y|ies)|answers?|raises?|issues?|updates?|adds?)\b", re.IGNORECASE)
#: What only tells how things are or what lies before COMPANY.
_TELLS = re.compile(r"\b(?:refers?|received|receives|thanks?|notes|noted|acknowledges|has (?:read|seen|received|reviewed)|reviewed|stands?|speaks?|remains?|stays?|takes? place|appl(?:y|ies)|names?|says?|states?|shows?|lists?|describes?|answers|concerns?|follows?|contains?|on record|only (?:by|through|under|with)|"
                    r"(?:is|are|was|were) (?:asked for|attached|enclosed|listed|shown|named|described|dated|answered|dealt with|set out|sent|received|written|stated|said|in|on|at|under|the|an?))\b", re.IGNORECASE)
#: The plain words for pay, time, leave and refusal: a sentence with one of them settles something whatever else stands in it, also in a list.
_MONEY_TIME = re.compile(r"\b(?:pays?|paid|payable|reimburs\w+|compensat\w+|bears?|deducts?|extends?|grants?|free of charge|included in the (?:contract )?price|"
                         r"no (?:more|extra|additional|further) (?:time|costs?|payments?)|(?:gives?|gets?|has)\b[^.;]{0,30}\b(?:extension|more time|additional time|extra time)|"
                         r"at (?:no|(?:its|CONTRACTOR.?s|COMPANY.?s)(?: own)?) (?:extra |additional )?(?:costs?|expense))\b", re.IGNORECASE)
_PERMITS = re.compile(r"\b(?:(?-i:may)|approves?|(?:is|are|was|were|been|be) approved|agree(?:s|d)?|accept(?:s|ed)?|no objection|permitted|permits?(?= (?:CONTRACTOR|the|it|this|them)\b)|allow(?:s|ed)?|consents?|waive[sd]?|(?:prior|COMPANY.?s) (?:written )?approval|releases?|can (?:proceed|start|begin|go ahead))\b", re.IGNORECASE)
#: Beside words that keep COMPANY safe only these still give something away: "accepts no request for more cost" does not.
_GIVES_AWAY = re.compile(r"\b(?:pays?|paid|bears?|(?-i:may)|free to|approves?|agrees?|grants?|waives?|releases?)\b", re.IGNORECASE)
_MAY_ITSELF = re.compile(r"\bCOMPANY (?:may|can)\b")
_REFUSES = re.compile(r"\b(?:rejects?|rejected|refuse[sd]?|declined?|granted|not (?:agreed?|accept(?:ed|able)?|approved?|entitled|allowed|permitted)|no (?:right|entitlement|claim)|bears?|at (?:its|CONTRACTOR'?s) own)\b", re.IGNORECASE)
#: What only keeps COMPANY safe: it gives nothing away and needs no page.
_KEEPS = re.compile(
    r"\b(?:orders? no|(?:is|are|makes?|means?|gives?|contains?|constitutes?) (?:no|not an?)|accepts? no|approves? no(?:thing)?|no\b[^.;]{0,40}\b(?:is|are) approved|sole discretion|agrees? to no|waives? no\w*|releases? no\w*|"
    r"(?:does|do|shall|will) not (?:order|change|amend|approve|accept|waive|release|relieve|extend|constitute|mean|give)|without (?:any )?(?:change|prejudice|waiv\w+)|"
    r"(?:keeps?|reserves?|retains?)\b[^.;]{0,40}\brights?|rights? (?:remain|stay|are)\b[^.;]{0,20}\b(?:reserved|kept)|remains? (?:fully )?responsible)\b", re.IGNORECASE)  # fmt: skip
#: A right, a condition or a limit: what the contractor may no longer have to keep when it goes.
_LIMITS = re.compile(r"\b(?:rights?|reserv\w+|suspen\w+|deduct\w*|set[- ]off|provided that|on condition|conditional|subject to|only (?:after|when|if)|not (?:before|until)|until|unless|before|must|shall|at least|minimum|no\b[^.;]{0,60}\b(?:may|can) be|(?:lower|less|later) than|no (?:change|order|approval|waiver)|own cost|bears?)\b", re.IGNORECASE)
#: A line of fewer than three words, or without a small letter, is a head or a name and no sentence.
_VERB = re.compile(r"\b[A-Za-z]\w*\W+\w+\W+[a-z]\w*|\bIt \w+ \w+")
#: What gives something in a sentence that is new in the second writing.
_GIVES = re.compile(r"\b(?:(?-i:may)|approves?|agrees?|accepts?|no objection|permits?(?= (?:CONTRACTOR|the|it|this|them)\b)|allows?|consents?|waives?|pays?|will (?:pay|provide|send|issue|give)|can (?:proceed|start|begin|go ahead))\b", re.IGNORECASE)
#: A place COMPANY fills in; "(COMPANY's letter 12)" is none.
_TO_FILL = re.compile(r"\[\s*COMPANY\b|\(\s*COMPANY (?:to|has to|must)\b")
_NOT = re.compile(r"\b(?:not|no|never|neither|without)\b", re.IGNORECASE)
#: The small words on which a decision turns, in groups of one meaning. A sentence that has another set of them than its like decides something else.
_TURNS = {
    "a condition": re.compile(r"\b(?:when|if|once|after|provided|condition\w*|subject to|as soon as|upon|receipt)\b", re.IGNORECASE),
    "a limit before": re.compile(r"\b(?:until|unless|before|prior to|except)\b", re.IGNORECASE),
    "a leave": re.compile(r"\b(?:(?-i:may)|can|free to|allowed|permitted|at liberty|(?:go|goes) ahead|not (?:required|obliged|needed|necessary))\b", re.IGNORECASE),
    "a duty": re.compile(r"\b(?:must|shall|has to|have to|is to|are to|required)\b", re.IGNORECASE),
    "first": re.compile(r"\bfirst\b", re.IGNORECASE), "later": re.compile(r"\b(?:later|afterwards)\b", re.IGNORECASE), "a not": _NOT, "a refusal": re.compile(r"\b(?:reject\w*|refus\w*|declin\w*)\b", re.IGNORECASE),
    "CONTRACTOR's cost": re.compile(r"\bCONTRACTOR.?s (?:own )?(?:costs?|expense|account)\b"), "COMPANY's cost": re.compile(r"\bCOMPANY.?s (?:own )?(?:costs?|expense|account)\b"), "a place to decide": re.compile(r"\[\s*COMPANY to decide\b", re.IGNORECASE),
    "a place to confirm": re.compile(r"\[\s*COMPANY to confirm\b", re.IGNORECASE)}
#: "Only" that goes loosens a rule; one that comes gives nothing away.
_ONLY = re.compile(r"\bonly\b", re.IGNORECASE)
_ACTS = re.compile(r"\b(COMPANY|CONTRACTOR)\s+(?:(?:shall|must|will|may|can|also|then|first|only|therefore)\s+)*([a-z]{3,})")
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
#: For a sentence that stays and turns: so much of the longer one too, or the two have only a subject in common.
BOTH_WAYS = 0.34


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


def _plain_words(named: str, bare: str) -> bool:
    """One of the plain words, and not only words that keep COMPANY safe."""
    if bare != named and not re.search(r"\b(?:pays?|paid|bears?|may|approves?|agrees?)\b", bare):
        return False
    return any(p.search(bare) for p in (_MONEY_TIME, _PERMITS, _REFUSES))


def settles(sentence: str, item: bool = False) -> bool:
    """The sentence takes a position between the two sides: it does not only keep COMPANY safe, ask CONTRACTOR for something, tell a fact or stand as a
    head. `item`: one of the things a line above names; only the plain words make it a position."""
    named = _NAME.sub(" ", _SOURCE.sub(" ", sentence)).strip()
    bare = _KEEPS.sub(" ", named)
    ours = _MAY_ITSELF.sub(" ", bare)
    if _plain_words(named, bare):
        return True
    if item:
        return False
    if (_GIVES_AWAY if bare != named else _DECIDES).search(ours):
        return True
    return not (ours != named or named.endswith(":") or not _VERB.search(named) or _ASKS.search(named) or _TELLS.search(named))


def alone(letter: str) -> list[str]:
    """The sentences that settle cost, time, a permission or a refusal without naming a source."""
    every = split(letter)
    marked = [x for x in every if _SOURCE.search(x)]
    out = []
    in_list = False
    for n, x in enumerate(every):
        item = re.match(r"\W*(?:[a-z][.)]\s+)?[a-z]\w", x)
        in_list = x.endswith(":") or (in_list and bool(item))
        if _SOURCE.search(x) or _behind(every, n) or _TO_FILL.search(x):
            continue
        if not settles(x, bool(item) and in_list):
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


def differs(first: str, second: str) -> tuple[list[str], list[str]]:
    """Every sentence of the one that does not stand word for word, and in the same place, in the other: no change goes unsaid, whatever its words.
    Only a list number and a source mark do not count."""
    was, now = ([_plain(x) for x in split(letter, parts=True)] for letter in (first, second))  # signs count: 1.5 is not 15, and + is not -
    changed = [x for x in SequenceMatcher(None, was, now).get_opcodes() if x[0] != "equal"]
    return [x for _what, a, b, _c, _d in changed for x in was[a:b]], [x for _what, _a, _b, c, d in changed for x in now[c:d]]


def facts(first: str, second: str) -> tuple[list[str], list[str]]:
    """The sentences with a date, a quantity or a payer that the other writing holds nowhere, also when the rest of the sentence is the same."""

    def of(x: str) -> set[str]:
        return {re.sub(r"\([a-z -]+\)|[\s,)]", "", m[0].casefold()) for m in _FACT.finditer(_SOURCE.sub("", x))}

    was, now = split(first, parts=True), split(second, parts=True)
    return [_plain(x) for x in was if of(x) - of(second)], [_plain(x) for x in now if of(x) - of(first)]


def weighty(went: list[str], came: list[str]) -> tuple[list[str], list[str]]:
    """Of these the ones a person has to see: a right or a condition that went, a position that came and is no refusal."""
    return ([x for x in went if _LIMITS.search(x) and not x.endswith(":")],
            [x for x in came if (_GIVES.search(re.sub(r"\bCOMPANY may\b", " ", _NAME.sub(" ", x))) and not _against(x)) or _TURNS["a leave"].search(_bare(x)) or (settles(_MAY_ITSELF.sub("COMPANY keeps its right to", x)) and not _against(x))])  # fmt: skip


def turned(first: str, second: str) -> list[tuple[str, str]]:
    """(first, now): the sentences that stayed for the most part and turn on another condition, leave, duty or party now. A group of words counts as
    gone or new only when no changed neighbour of the like sentence has it: a condition may have moved to the next sentence."""
    was, now = split(first, parts=True), split(second, parts=True)
    if not was:
        return []
    keys = [[_key(x) for x in some] for some in (was, now)]
    held = [set(x) for x in keys]
    words = [_words(x) for x in was]
    out = []
    for n, y in enumerate(now):
        if keys[1][n] in held[0] or keys[1][n] in keys[1][:n]:
            continue
        mine = _words(y)
        shares = [(len(mine & w) / (len(mine) or 1), len(mine & w) / (len(w) or 1)) for w in words]
        at = max(range(len(was)), key=lambda k: min(shares[k]) + max(shares[k]) / 10)
        x = was[at]
        if max(shares[at]) < LIKE or min(shares[at]) < BOTH_WAYS:
            continue  # it went or came as a whole: `compared` says it
        round_x, round_y = _around(was, keys[0], at, held[1]), _around(now, keys[1], n, held[0])
        if any((p.search(_bare(x)) and not p.search(_bare(round_y))) or (p.search(_bare(y)) and not p.search(_bare(round_x))) for p in _TURNS.values()) or (_ONLY.search(x) and not _ONLY.search(round_y)) or _other_party(x, y):
            out.append((_plain(x), _plain(y)))
    return out


def _around(some: list[str], keys: list[str], n: int, others: set[str]) -> str:
    """The sentence with those of its neighbours that the other writing does not hold word for word."""
    return " ".join(some[k] for k in range(max(n - 1, 0), min(n + 2, len(some))) if k == n or keys[k] not in others)


def _bare(text: str) -> str:
    return _MAY_ITSELF.sub(" ", _NAME.sub(" ", text))


def _other_party(one: str, other: str) -> bool:
    """The same act, done by the other side now."""
    a, b = ({(m[1], m[2][:5]) for m in _ACTS.finditer(x)} for x in (one, other))
    return any((who, act) not in b and ({"COMPANY": "CONTRACTOR", "CONTRACTOR": "COMPANY"}[who], act) in b - a for who, act in a)


def _key(sentence: str) -> str:
    return " ".join(re.findall(r"\w+", _plain(sentence).casefold()))


def _plain(sentence: str) -> str:
    return " ".join(re.sub(r"^\W*(?:\d{1,2}[.)]|\(?[a-z]\))\s+", "", _SOURCE.sub("", sentence)).split()).replace(" .", ".")
