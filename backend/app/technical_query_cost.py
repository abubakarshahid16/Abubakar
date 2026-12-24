"""WHO PAYS, AND WHETHER TIME IS LOST, IS NEVER CONCLUDED FROM A TECHNICAL DECISION (owner, 23 Dec 2026: that a requirement governs does not say who bears the
cost, and whether a claim was notified in time is a question of its own). The one home of that rule for a query's reply:

  * `COST_OPEN`: what the letter says; the clauses found on entitlement and notice stand in the engineer's notes. It takes no position, so no check asks for its source (`is_open`).
  * `states`: a sentence that takes a cost or schedule position, however it is worded.
  * `clause_decides`: contract words that say themselves who bears it ("at no additional cost to COMPANY"). Only with them does the letter propose a position
    (owner, 24 Dec 2026: what the contract settles is answered from the contract, never left open); it stays a proposal that a person confirms.
  * `unproved`: every such sentence. It is highlighted and holds approval until a person confirms it, in stored replies too.
Plain text work: no AI, nothing sent, nothing logged."""

from __future__ import annotations

import re

COST_OPEN = "Cost and schedule are not decided by this reply, and COMPANY reviews them separately under the CONTRACT"
#: The same where the letter gives words of the papers on cost or time ("... at no additional cost"): they are not COMPANY's decision on this case (marks of 24 Dec 2026).
COST_OPEN_BESIDE = "Nothing said above decides cost or schedule for this case: COMPANY reviews them separately under the CONTRACT"
_OPEN = (COST_OPEN, COST_OPEN_BESIDE)

_QUOTED = re.compile(r'["\u201c][^"\u201c\u201d\n]*["\u201d]')
#: Papers and tests that only have such a word in their name.
_NAMES = re.compile(r"\b(?:prices?|costs?|lump[ -]?sum|payment)[ ](?:lists?|breakdowns?|stud(?:y|ies)|estimates?|reports?|tables?|data|schedules?)\b|\bschedules?[ ]of[ ](?:rates|prices|values|quantities|finishes|coatings?|valves|lines|equipment)\b"
                    r"|\bimpact[ ](?:tests?|testing|tested|energy|values?|resistance|strength|toughness|loads?|forces?)\b", re.IGNORECASE)  # fmt: skip
_MONEY = r"costs?|financial[ ]\w+|expenses?|prices?|pay(?:s|ment|ments|able)?|paid|charges?|compensation|lump[ -]?sum"
#: "schedule" as time: never "Schedule B", "schedule 80" or "coating schedule".
_TIME = (r"programmes?|timelines?|extensions?[ ](?:is|are|will|shall)|(?:(?:project|completion|delivery|the|or|and|on|no|nor|any|contract)[ ])schedule\b(?![ ]\W?[a-z0-9]\b|[ ]\d)|(?:completion|delivery|handover)[ ]dates?|time[ ]extensions?|extensions?[ ]of[ ]time"
         r"|delays?[ ](?:to|in|of)[ ](?:the[ ])?(?:project|completion|delivery|schedule|works?|programme)\b")  # fmt: skip
#: Who has it, and that there is none or that nothing changes.
_WHO = (r"responsib\w*|bears?|borne|carr(?:y|ies|ied)|covers?|covered|absorb\w*|meets?|lies?[ ]with|rests?[ ]with|falls?[ ](?:on|to)|included?|includes|within|account|risk[ ]and|own|sole|"
        r"at[ ](?:the[ ])?(?:contractor|company)(?:['\u2019]?s)?|for[ ](?:the[ ])?(?:contractor|company)")  # fmt: skip
_NONE = r"no|not|nor|never|neither|nil|zero|without|free[ ]of|unaffected|unchanged|remains?|stays?|stands|same|neutral|cannot"
_POSITION = re.compile(
    rf"\b(?:{_WHO}|{_NONE})\b.{{0,45}}?\b(?:{_MONEY}|{_TIME})\b|\b(?:{_MONEY}|{_TIME})\b.{{0,45}}?\b(?:{_WHO}|{_NONE})\b"
    r"|\bfor[ ](?:the[ ])?(?:contractor|company)(?:['\u2019]?s)?[ ](?:own[ ]|sole[ ])?account\b|\b(?:no|not|never)\b.{0,20}\b(?:variation|change[ ]to[ ]the[ ]contract)\b"
    r"|\bbasis[ ]for[ ](?:any[ ]|an?[ ]|the[ ])?(?:delays?|claims?|extensions?|additional|extra)\b|\b(?:contractor|company)[ ](?:shall[ ]|will[ ]|must[ ])?(?:pays?[ ]for|funds?)\b|\b(?:contractor|company)[ ](?:shall|will|must)[ ]pay\b"
    r"|\b(?:contract[ ]price|price|completion[ ]dates?|delivery[ ]dates?)[ ](?:is|are|will[ ]be|shall[ ]be|will|shall)?[ ]?(?:adjusted|maintained|kept|held|moves?|moved|extended|increased?|increases|reduced|reduces)\b"
    r"|\bchange[ ](?:in|of)[ ](?:the[ ])?scope\b", re.IGNORECASE)  # fmt: skip
_WHAT = r"(?:cost|price|time|schedule|money)"
_BOTH = rf"{_WHAT}(?:(?:[ ](?:or|and)|,)[ ]{_WHAT})*"
#: Whole sentences that decide nothing, closed on purpose: with any other word beside them the sentence is read like every other one (two reviews, 24 Dec 2026: "not yet decided"
#: or "shall submit" anywhere in a sentence had let the position in its other half through).
_DECIDES_NOTHING = re.compile(
    rf"\W*(?:(?:this[ ](?:reply|response|letter)|company)[ ]does[ ]not[ ]decide[ ](?:any[ ]|the[ ]|on[ ])?{_BOTH}(?:[ ](?:impacts?|effects?|positions?|questions?))?"
    rf"|(?:any[ ]|the[ ])?{_BOTH}(?:[ ](?:impacts?|effects?|positions?))?[ ](?:is|are)[ ]not[ ](?:yet[ ])?(?:decided|settled|assessed)(?:[ ](?:here|by[ ]this[ ]reply))?"
    rf"|(?:the[ ])?contractor[ ](?:has[ ])?(?:raise[sd]|makes?|made)[ ]no[ ](?:{_BOTH}[ ])?claims?(?:,?[ ]so[ ]no[ ](?:{_BOTH}[ ])?position[ ]is[ ](?:given|taken))?"
    rf"|(?:the[ ])?contractor[ ](?:shall|is[ ]to|must)[ ](?:submit|provide|give)[ ](?:any|its|the)[ ](?:{_BOTH}[ ])?claims?(?:[ ]with[ ](?:its|the)[ ]contractual[ ]basis(?:[ ]and[ ]proof[ ]of[ ]timely[ ]notice)?)?"
    r"(?:[ ]for[ ]company(?:['\u2019]s)?[ ]separate[ ]review)?)\W*", re.IGNORECASE)  # fmt: skip
#: What may follow "any cost or schedule impact is not confirmed by this reply": nothing, or that it is handled separately.
_REVIEWED_APART = re.compile(r"[\s.,;]*(?:(?:and|it)[ ](?:is|are|will[ ]be)[ ](?:handled|reviewed|assessed)[ ]separately(?:[ ]by[ ](?:the[ ])?company)?(?:[ ]under[ ]the[ ]contract)?\W*)?", re.IGNORECASE)
_ITEM = re.compile(r"^\W*(?:items?[ ]\d{1,3}(?:\W{1,3}\d{1,3})?|\d{1,2})[.:)]\s+", re.IGNORECASE)
_CITED = re.compile(r"\[S\d{1,3}[^\[\]\n]{0,900}\]")


def is_open(segment: str) -> bool:
    """The sentence is `COST_OPEN` and nothing else but its item number or a source."""
    bare = " ".join(_CITED.sub(" ", segment).replace("*", " ").split())
    return _ITEM.sub("", bare, count=1).strip(" -\u2022.") in _OPEN


def open_beside(lines: list[str]) -> list[str]:
    """The lines of a letter, its open cost sentence worded so that it does not contradict a line that speaks of cost or time itself."""
    from .technical_query_position import raises_cost

    if not any(raises_cost(_NAMES.sub(" ", _CITED.sub(" ", line.replace(COST_OPEN, " ")))) for line in lines):
        return lines
    return [line.replace(COST_OPEN, COST_OPEN_BESIDE) for line in lines]


def states(segment: str) -> bool:
    """The sentence's own words, without its quotations, take a cost or schedule position."""
    from .technical_query_position import raises_cost
    from .technical_query_reply_checks import _COST_LEFT_OPEN, _COST_POSITION

    if is_open(segment):
        return False
    if any(said in _QUOTED.sub(" ", segment) for said in _OPEN):  # the open sentence with anything joined to it: "..., but CONTRACTOR shall absorb it"
        return True

    bare = " ".join(_NAMES.sub(" ", _QUOTED.sub(" ", _CITED.sub(" ", segment))).split())
    alone = _ITEM.sub("", bare, count=1)
    if _DECIDES_NOTHING.fullmatch(alone) or _REVIEWED_APART.fullmatch(_COST_LEFT_OPEN.sub("", alone, count=1)):  # "any cost or schedule impact is not confirmed by this reply", and nothing else
        return False
    said = " ".join(_QUOTED.sub(" ", _CITED.sub(" ", segment)).split())  # with the names of papers and tests too: "the impact test will not delay the works"
    return bool(_POSITION.search(bare) or (raises_cost(said) and _COST_POSITION.search(said)))


_NO_MORE = rf"(?:no|without|not)[ ](?:\w+[ ]){{0,4}}?(?:additional|extra|increase[ds]?|adjustments?|further)[ ](?:\w+[ ]){{0,3}}?(?:{_MONEY}|{_TIME}|time)\b"
_OWN_COST = r"\b(?:at|to)[ ](?:the[ ])?(?:contractor(?:['\u2019]?s)?|its)[ ](?:own[ ]|sole[ ]){0,2}(?:costs?|expenses?|account)\b|\bcontractor[ ]shall[ ](?:\w+[ ]){0,3}?(?:bear|absorb)[ ](?:\w+[ ]){0,4}?(?:costs?|expenses?)\b"
_BY_COMPANY = r"\bcompany[ ]shall[ ](?:\w+[ ]){0,3}?(?:bear|pay|reimburse|compensate)\b|\bat[ ](?:the[ ])?company(?:['\u2019]?s)?[ ](?:own[ ]|sole[ ]){0,2}(?:costs?|expenses?)\b|\b(?:by|through|with|under|via|in)[ ](?:an?[ ]|the[ ])?(?:change|variation)[ ]orders?\b"
_DECIDES = {"contractor": re.compile(rf"\b{_NO_MORE}|{_OWN_COST}", re.IGNORECASE), "company": re.compile(_BY_COMPANY, re.IGNORECASE)}
_DECIDES["no_impact"] = _DECIDES["contractor"]
_OF_TIME = re.compile(rf"\b(?:{_TIME}|schedule|time|days?|dates?|milestones?)\b", re.IGNORECASE)


def clause_decides(answer: object, said: str, quote: str) -> bool:
    """The quoted contract words say themselves who bears the cost, and it is the one that `answer` names. Words on what a price includes, or that a paper governs,
    never do; and `said` speaks of time only where the quoted words do too."""
    rule = _DECIDES.get(str(answer))
    return rule is not None and rule.search(quote) is not None and (not _OF_TIME.search(_NAMES.sub(" ", _CITED.sub(" ", said))) or _OF_TIME.search(quote) is not None)


def unproved(segment: str) -> bool:
    """A cost or schedule position: a person confirms it, whatever is quoted beside it. That a quotation speaks of a price does not show that it settles who
    pays here, or that notice was given in time (trial of 23 Dec 2026)."""
    return states(segment)
