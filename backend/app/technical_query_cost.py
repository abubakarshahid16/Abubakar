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
_TIME = (r"programmes?|timelines?|extensions?[ ](?:is|are|will|shall)|(?:(?:project|completion|delivery|the|or|and|on|no|nor|any|contract)[ ])schedule\b(?![ ]\W?[a-z0-9]\b|[ ]\d)|(?:completion|delivery|handover|milestones?)[ ]dates?|time[ ]for[ ]completion|(?:effect|impact)s?[ ]on[ ](?:the[ ])?time|time[ ]extensions?|extensions?[ ]of[ ]time"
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
#: The short lines of a reply ("Time: no added time, ..."), missed until 25 Dec 2026: "no more time", "nothing extra is due", "no extension".
_SHORT = re.compile(r"\bwithout[ ](?:any[ ])?costs?[ ](?:and|or)[ ](?:schedule|time)\b|\bat[ ](?:the[ ])?(?:sole[ ]|own[ ])?(?:costs?|expense)[ ]of[ ](?:the[ ])?(?:contractor|company)\b|\b(?:no|nor[ ]any)[ ](?:\w+[ ])?time[ ](?:is|are|will[ ]be|shall[ ]be)[ ](?:added|given|granted|allowed|due|lost)\b"
                    r"|\b(?:for|by)[ ](?:the[ ])?(?:contractor|company)[ ]to[ ](?:fund|pay|finance|bear(?![ ]\d[\d.,]*[ ]?(?:[kmg]?n(?:/m\w*|m)?|k?g|tons?|tonnes?|m?bar\w*|[kmg]?pa|psi\w*)\b(?![ ]of[ ](?:the[ ])?(?:extra|additional|added|further)\b)))\b|\b(?:funded|financed|paid)[ ]by[ ](?:the[ ])?(?:contractor|company)\b|"
                    r"\b(?:no|without|nor|any|gives?|allows?|grants?)\b[^.;]{0,20}\b(?:(?:added|additional|extra|further)[ ]time\b|more[ ]time\b(?![ ](?:to|than|for)\b))|\badds?[ ]no[ ](?:costs?|time)\b"
                    r"|\bno[ ]extensions?\b(?=\W*$|[ ]of[ ](?:the[ ])?(?:\w+[ ]){0,3}(?:time|dates?|schedule|completion)\b|[ ](?:is|are|will[ ]be)[ ](?:due|given|granted|allowed)\b|[,;:])"
                    r"|\bnothing[ ](?:extra|additional|more|further)\b[^.;]{0,30}\b(?:due|paid|payable|owed)\b", re.IGNORECASE)  # fmt: skip
#: ... and the ones the independent check of 28 Dec 2026 found.
_MORE = re.compile(r"\bpart[ ]of[ ](?:the[ ])?lump[ -]?sum\b|\b(?:contractor|company)[ ](?:(?:shall|will|must)[ ])?(?:refunds?|reimburses?|compensates?)\b|\b(?:contractor|company)[ ](?:(?:shall|will|must)[ ])?(?:credits?|deducts?)[ ][^.;]{0,30}\b(?:contractor|company|costs?|prices?|difference|amounts?|payments?|invoices?)\b"
                   r"|\b(?:contractor|company)[ ](?:(?:is|will[ ]be|shall[ ]be)[ ](?:given|granted|allowed)|gets?|receives?|has|gives?|grants?|allows?)[ ](?:contractor[ ])?(?:(?:an?|one|two|three|four|five|six|\d{1,3})[ ])?(?:extra|additional|more|further)[ ](?:\w+[ ])?(?:days?|weeks?|months?|time|money)\b(?![ ](?:notice\b|of[ ](?!time)))"
                   r"|\bneither[ ](?:money|costs?|time)[ ]nor[ ](?:money|costs?|time)\b|\b(?:the[ ])?(?:bill|invoice|difference[ ]in[ ](?:price|cost)|(?:price|cost)[ ]difference)[ ](?:goes|falls|is[ ](?:for|with|paid|borne|settled))\b"
                   r"|\b(?:takes?|taken)[ ]over[ ][^.;]{0,30}\b(?:costs?|prices?|expenses?)\b|\b(?:does|do|shall|will)[ ]not[ ]entitle\b[^.;]{0,40}\b(?:costs?|time|payments?|variations?|claims?|extensions?|compensation|change[ ]orders?|money)\b|\b(?:not[ ])?entitled[ ]to[ ][^.;]{0,30}\b(?:costs?|(?<!any[ ])time|payment|variations?|compensation|change[ ]orders?)\b"
                   r"|\bfrom[ ]its[ ]own[ ](?:budget|funds?|pocket)\b", re.IGNORECASE)  # fmt: skip
#: A line that opens with the word itself ("Time impact: none"), where what follows gives or refuses something.
_LABEL_WORD = r"(?:costs?|time|schedule|price)(?:[ ](?:impacts?|effects?|positions?))?"
_LABELLED = re.compile(rf"^\W*(?:(?:added|additional|extra)[ ])?{_LABEL_WORD}(?:(?:[ ](?:and|or)[ ]|,[ ]){_LABEL_WORD})?\W{{0,3}}(?::|[ ][-\u2013\u2014][ ])\W{{0,3}}(?=\w)", re.IGNORECASE)
_GIVES = re.compile(r"\b(?:none|nothing|no|not|nil|zero|unchanged|remains?|stays?|added|additional|extra|more|extensions?|contractor|company)\b", re.IGNORECASE)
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


def asked_of(question: str) -> bool:
    """The question is one of cost or time for the contract ("Who bears the cost?", "Is extra time due?"), not of a schedule paper or a test's time."""
    bare = _NAMES.sub(" ", question)
    return bool(re.search(rf"\b(?:{_MONEY}|{_TIME})\b|\b(?:costs?|money)[ ](?:and|or)[ ]time\b|\b(?:extra|additional|added|more)[ ]time\b", bare, re.IGNORECASE))


def leaves_open(segment: str) -> bool:
    """The sentence says that this reply does not decide cost or time."""
    bare = _ITEM.sub("", " ".join(_CITED.sub(" ", segment).split()), count=1)
    return is_open(segment) or bool(_DECIDES_NOTHING.fullmatch(bare)) or bool(re.search(rf"\bnot[ ](?:yet[ ])?(?:decide[sd]?|settled?)\b[^.;]{{0,30}}\b{_WHAT}\b|\b{_WHAT}\b[^.;]{{0,30}}\bnot[ ](?:yet[ ])?(?:decided|settled)\b", bare, re.IGNORECASE))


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
    if (label := _LABELLED.match(alone)) and _DECIDES_NOTHING.fullmatch(alone[label.end():]):
        return False
    if label and _GIVES.search(alone[label.end():]):
        return True
    if _SHORT.search(bare) or _MORE.search(bare):
        return True
    said = " ".join(_QUOTED.sub(" ", _CITED.sub(" ", segment)).split())  # with the names of papers and tests too: "the impact test will not delay the works"
    return bool(_POSITION.search(bare) or (raises_cost(said) and _COST_POSITION.search(said)))


_NO_MORE = (rf"\b(?:no|without|not)[ ](?:\w+[ ]){{0,4}}?(?:additional|extra|increase[ds]?|adjustments?|further)[ ](?:\w+[ ]){{0,3}}?(?:{_MONEY}|{_TIME}|time|amounts?)\b"
            r"|\b(?:at[ ]no|without(?:[ ]any)?)[ ](?:costs?|expense|charge)[ ](?:(?:or|and)[ ](?:schedule|time)[ ])?(?:impacts?[ ])?(?:whatsoever[ ])?to[ ](?:the[ ])?company\b|\bfree[ ]of[ ]charge[ ]to[ ](?:the[ ])?company\b"
            r"|\bcontract[ ]price[ ]shall[ ](?:not[ ]be[ ](?:adjusted|increased|changed)|remain[ ]unchanged)\b|\bno[ ](?:change|adjustment|increase)[ ](?:to|in|of)[ ](?:the[ ])?contract[ ]price\b"
            r"|\bnot[ ](?:be[ ])?(?:entitled[ ]to|(?:constitute|be|give)[ ](?:any[ ]|a[ ])?(?:grounds?|basis)[ ]for)[ ](?:an?[ ]|any[ ])?(?:change|variation)[ ]orders?\b|\bno[ ](?:change|variation)[ ]order[ ]shall[ ]be[ ](?:issued|given|made)\b")  # fmt: skip
_OWN_COST = (r"\b(?:at|to)[ ](?:the[ ])?(?:contractor(?:['\u2019]?s)?|its)[ ](?:own[ ]|sole[ ]){0,2}(?:costs?|expenses?|account)\b|\bcontractor[ ](?:(?!not\b)\w+[ ]){0,3}?(?:bears?|absorbs?)[ ](?:\w+[ ]){0,4}?(?:costs?|expenses?)\b"
             r"|\bborne[ ](?:solely[ ])?by[ ](?:the[ ])?contractor\b|\bfor[ ](?:the[ ])?contractor(?:['\u2019]?s)[ ](?:own[ ]|sole[ ])?account\b")  # fmt: skip
_BY_COMPANY = (r"\bcompany[ ](?:\w+[ ]){0,3}?(?:reimburses?|compensates?|(?:bears?|pays?)[ ](?:\w+[ ]){0,4}?(?:additional|extra|difference|costs?|expenses?))\b|\bat[ ](?:the[ ])?company(?:['\u2019]?s)?[ ](?:own[ ]|sole[ ]){0,2}(?:costs?|expenses?)\b"
               r"|\bborne[ ](?:solely[ ])?by[ ](?:the[ ])?company\b|\bcompany[ ]shall[ ]issue[ ](?:an?[ ]|the[ ])?(?:change|variation)[ ]orders?\b|\bentitled[ ]to[ ](?:an?[ ]|the[ ])?(?:change|variation)[ ]orders?\b"
               r"|\b(?:adjusted|settled|paid|compensated|reimbursed)[ ](?:for[ ])?(?:by|through|with|under|via)[ ](?:an?[ ]|the[ ])?(?:change|variation)[ ]orders?\b")  # fmt: skip
_DECIDES = {"contractor": re.compile(rf"{_NO_MORE}|{_OWN_COST}", re.IGNORECASE), "company": re.compile(_BY_COMPANY, re.IGNORECASE)}
_DECIDES["no_impact"] = _DECIDES["contractor"]
#: Words that turn the party round: "CONTRACTOR shall not bear any additional costs", and any "not" beside COMPANY's duty to pay.
_TURNED = {"contractor": re.compile(r"\bcontractor[ ](?:shall|will|is|does|must)[ ]not[ ](?:be[ ])?(?:\w+[ ]){0,2}?(?:bear|absorb|pay|liable|responsible|required)\b|\bcontractor[ ](?:shall[ ])?(?:bears?|pays?|absorbs?)[ ]no\b|\bcontractor[ ]shall[ ]not[ ](?:incur|proceed|submit)\b|\bcompany[ ]shall[ ]not[ ](?:refuse|withhold|be[ ]entitled)\b|\bcompany[ ][^.;]{0,80}\bat[ ]its[ ]own\b|\b(?:charged|paid)[ ]to[ ](?:the[ ])?contractor\b|\bcosts?[ ]to[ ](?:the[ ])?contractor\b", re.IGNORECASE),
           "company": re.compile(r"\b(?:no|not|never|without|neither|nor)\b", re.IGNORECASE)}  # fmt: skip
_TURNED["no_impact"] = _TURNED["contractor"]
#: Quoted words with a condition of their own decide nothing until somebody says that it is met.
CONDITION = re.compile(r"\b(?:unless|except(?:ion|ions|ed)?|if|whether|provided[ ]that|subject[ ]to|until|save[ ]as|other[ ]than|notwithstanding)\b", re.IGNORECASE)
#: Time, and never a part of the contract ("Schedule B").
_OF_TIME = re.compile(rf"\b(?:{_TIME}|extensions?|(?:additional|extra|more|further|or|and)[ ]time|time[ ](?:or|and|impact)|milestones?|schedule(?![ ]\W?[a-z0-9]\b|[ ]\d)|delay(?:s|ed)?)\b", re.IGNORECASE)


_OF_MONEY = re.compile(rf"\b(?:{_MONEY}|(?:change|variation)[ ]orders?)\b", re.IGNORECASE)


def turned(kind: str, words: str) -> bool:
    """The words say the opposite of `kind`."""
    return _TURNED[kind].search(words) is not None


def clause_decides(answer: object, said: str, quote: str) -> bool:
    """The quoted contract words say themselves who bears the cost, without a condition, and it is the one that `answer` names. Words on what a price includes,
    or that a paper governs, never do. `said` has to be a position by its own words too (`states`: that is what holds approval), and speaks of time only
    where the quoted words do."""
    kind = str(answer)
    if kind not in _DECIDES or not _DECIDES[kind].search(quote) or turned(kind, quote) or CONDITION.search(quote) or not states(said):
        return False
    own = _CITED.sub(" ", said)
    if _DECIDES["contractor" if kind == "company" else "company"].search(own) or turned(kind, own) or (_OF_MONEY.search(own) and not _OF_MONEY.search(quote)):
        return False  # the sentence says the other party's position, or speaks of money on words that speak of time only
    return not _OF_TIME.search(_NAMES.sub(" ", _CITED.sub(" ", said))) or _OF_TIME.search(quote) is not None


def unproved(segment: str) -> bool:
    """A cost or schedule position: a person confirms it, whatever is quoted beside it. That a quotation speaks of a price does not show that it settles who
    pays here, or that notice was given in time (trial of 23 Dec 2026)."""
    return states(segment)
