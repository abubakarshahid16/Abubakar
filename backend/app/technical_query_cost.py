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
    r"|\bchange[ ](?:in|of)[ ](?:the[ ])?scope\b|\bcosts?[ ](?:the[ ])?(?:contractor|company)[ ](?:nothing|more|extra|money|time)\b", re.IGNORECASE)  # fmt: skip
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


#: CONTRACTOR's duty to do design work "without cost or schedule impact". The words alone also name a kind of query, a thing to state or COMPANY's right, and those decide nothing (two reviews, 24 Dec 2026).
_DUTY_NO_IMPACT = (r"\bcontractor(?:['\u2019]s)?[ ](?:shall|must|will|is[ ]to|is[ ]responsible[ ](?:to|for)|responsibility[ ]to)[ ](?:\w+ly[ ])?(?:verif|check|endors|validat|complet|develop|design|correct|rectif|perform|execut|carry[ ]out|implement|incorporat|compl(?:y|ies)|follow|meet)\w*"
                   rf"(?:(?!\b(?:not|that|which|whether|quer(?:y|ies)|requests?|proposals?|changes?|deviations?)\b)[^.;:])" "{1,260}?" rf"\b(?:without|with[ ]no|at[ ]no)[ ](?:any[ ])?{_BOTH}[ ](?:impacts?|effects?|implications?)\b")  # fmt: skip
_DUTY = re.compile(_DUTY_NO_IMPACT, re.IGNORECASE)
_NO_MORE = (rf"{_DUTY_NO_IMPACT}|"
            rf"\b(?:no|without|not)[ ](?:\w+[ ]){{0,4}}?(?:additional|extra|increase[ds]?|adjustments?|further)[ ](?:\w+[ ]){{0,3}}?(?:{_MONEY}|{_TIME}|time|amounts?)\b"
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


def of_time_only(words: str) -> bool:
    """The sentence speaks of time and not of money."""
    bare = _NAMES.sub(" ", words)
    return _OF_TIME.search(bare) is not None and not _OF_MONEY.search(bare)


#: Beside a position: it limits it.
_LIMITS = re.compile(r"\b(?:only(?![ ](?:indicative|approximate|preliminary|for[ ]reference))|limited|excluding|but|however|still|where|when|once|in[ ]case|days|weeks|months|deadlines?|grant(?:s|ed)?|extended)\b", re.IGNORECASE)


def limits(words: str) -> bool:
    """The sentence may limit the position it stands beside, or gives COMPANY a part in the time."""
    return CONDITION.search(words) is not None or _LIMITS.search(words) is not None or (of_time_only(words) and re.search(r"\bcompany\b", words, re.IGNORECASE) is not None)


def moves_time(words: str) -> bool:
    """The sentence speaks of time and does not say that nothing changes."""
    return of_time(words) and re.search(rf"\b(?:{_NONE})\b", words, re.IGNORECASE) is None


def of_time(words: str) -> bool:
    return _OF_TIME.search(_NAMES.sub(" ", words)) is not None


def against(kind: str, words: str) -> bool:
    """The sentence says the position of the party that `kind` does not name."""
    return turned(kind, words) or _DECIDES["contractor" if kind == "company" else "company"].search(words) is not None


#: Beside CONTRACTOR's duty in its clause: something is left out of it, it is for another party's later use, or COMPANY has a part in it.
_CARVED = re.compile(r"\b(?:not|nor|never|neither|exclud\w*|exempt\w*|apart[ ]from|save[ ](?:for|as|that)|less[ ]than|more[ ]than|aside|compensat\w*|reimburs\w*|change[ ]orders?|variations?|to[ ](?:let|allow|enable|permit)"
                     r"|company[ ](?:shall|will|must|may|can|is|does|bears?|pays?))\b", re.IGNORECASE)  # fmt: skip
_ENDING = re.compile(rf"\b(?:without|with[ ]no|at[ ]no)[ ](?:any[ ])?{_BOTH}[ ](?:impacts?|effects?|implications?)\b", re.IGNORECASE)


def _duty_alone(kind: str, said: str, sentence: str) -> bool:
    """The clause's sentence gives CONTRACTOR that duty with no limit, no exception and no part for COMPANY (review of 24 Dec 2026: "... without any cost impact, but errors in
    COMPANY data are compensated" passed); a position on time needs time in the clause's own ending, not anywhere in it ("without delay")."""
    text = " ".join(sentence.split())
    duty = _DUTY.search(text)
    ending = _ENDING.search(duty.group(0)) if duty else None
    if ending is None or CONDITION.search(text) or limits(text) or _CARVED.search(text) or against(kind, text):
        return False
    return not _OF_TIME.search(_NAMES.sub(" ", _CITED.sub(" ", said))) or _OF_TIME.search(ending.group(0)) is not None


def clause_decides(answer: object, said: str, quote: str) -> bool:
    """The quoted contract words say themselves who bears the cost, without a condition, and it is the one that `answer` names. Words on what a price includes,
    or that a paper governs, never do. `said` has to be a position by its own words too (`states`: that is what holds approval), and speaks of time only
    where the quoted words do."""
    kind = str(answer)
    if _DUTY.search(quote) and not _duty_alone(kind, said, quote):
        return False
    if kind not in _DECIDES or not _DECIDES[kind].search(quote) or turned(kind, quote) or CONDITION.search(quote) or not states(said):
        return False
    own = _CITED.sub(" ", said)
    if against(kind, own) or (_OF_MONEY.search(own) and not _OF_MONEY.search(quote)):
        return False  # the sentence says the other party's position, or speaks of money on words that speak of time only
    return not _OF_TIME.search(_NAMES.sub(" ", _CITED.sub(" ", said))) or _OF_TIME.search(quote) is not None


def names_the_duty(quote: str) -> bool:
    return _DUTY.search(" ".join(quote.split())) is not None


def duty_decides(answer: object, said: str, quote: str, sentence: str, before: str = "") -> bool:
    """The quoted words are the duty of a clause or only its end ("without any cost and schedule impact"), and the clause's own whole sentence decides it by itself (trial of
    24 Dec 2026: two right positions fell on a short quote). `before`: what stands right before the sentence; a condition that leads into it, or a sentence cut in two, decides nothing."""
    text = " ".join(sentence.split())
    duty, lead = _DUTY.search(text), " ".join(before.split())
    if duty is None or _OF_MONEY.search(quote) is None or not _duty_alone(str(answer), said, text) or (lead.endswith(":") and CONDITION.search(lead)) or _CUT.search(lead):
        return False
    whole, words = (" ".join(re.findall(r"[\w'\u2019-]+", t.casefold())) for t in (duty.group(0), quote))
    ending = " ".join(re.findall(r"[\w'\u2019-]+", _ENDING.search(duty.group(0)).group(0).casefold()))
    return (words in whole or ending in words) and clause_decides(answer, said, text)


#: The end of what is no sentence: an abbreviation's full stop, or a comma.
_CUT = re.compile(r"(?:\b(?:no|nos|e\.g|i\.e|fig|ref|art|cl|para|sec|rev|etc)\.|,)$", re.IGNORECASE)


def unproved(segment: str) -> bool:
    """A cost or schedule position: a person confirms it, whatever is quoted beside it. That a quotation speaks of a price does not show that it settles who
    pays here, or that notice was given in time (trial of 23 Dec 2026)."""
    return states(segment)
