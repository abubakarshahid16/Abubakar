"""WHO PAYS, AND WHETHER TIME IS LOST, IS NEVER CONCLUDED FROM A TECHNICAL DECISION (owner, 23 Dec 2026: that a requirement governs does not say who bears the
cost, and whether a claim was notified in time is a question of its own). The one home of that rule for a query's reply:

  * `COST_OPEN`: what the letter says when no contract words on cost prove a position. It takes no position, so no check asks for its source (`is_open`).
  * `states`: a sentence that takes a cost or schedule position, however it is worded.
  * `unproved`: such a sentence without a quotation that itself speaks of cost, price or time. It is highlighted and holds approval, in stored replies too.
Plain text work: no AI, nothing sent, nothing logged."""

from __future__ import annotations

import re

COST_OPEN = "Cost and schedule are not decided by this reply, and COMPANY reviews them separately under the CONTRACT"

#: Contract words that speak of money or time.
_ON_COST = re.compile(
    r"\b(?:costs?|expenses?|prices?|priced|payments?|compensat\w*|reimburs\w*|charged to|free of charge|change orders?|schedule impact|time impact|"
    r"extensions? of time|time extensions?)\b", re.IGNORECASE)  # fmt: skip
_QUOTED = re.compile(r'["\u201c][^"\u201c\u201d\n]*["\u201d]')
#: Papers and tests that only have such a word in their name.
_NAMES = re.compile(r"\b(?:prices?|costs?|lump[ -]?sum|payment)[ ](?:lists?|breakdowns?|stud(?:y|ies)|estimates?|reports?|tables?|data|schedules?)\b|\bschedules?[ ]of[ ]\w+"
                    r"|\bimpact[ ](?:tests?|testing|tested|energy|values?|resistance|strength|toughness|loads?|forces?)\b", re.IGNORECASE)  # fmt: skip
_MONEY = r"costs?|expenses?|prices?|pay(?:s|ment|ments|able)?|paid|charges?|compensation|lump[ -]?sum"
#: "schedule" as time: never "Schedule B", "schedule 80" or "coating schedule".
_TIME = (r"(?:(?:project|completion|delivery|the|or|and|on|no|nor|any|contract)[ ])schedule\b(?![ ]\W?[a-z0-9]\b|[ ]\d)|(?:completion|delivery|handover)[ ]dates?|time[ ]extensions?|extensions?[ ]of[ ]time"
         r"|delays?[ ](?:to|in|of)[ ](?:the[ ])?(?:project|completion|delivery|schedule|works?)\b")  # fmt: skip
#: Who has it, and that there is none or that nothing changes.
_WHO = (r"responsib\w*|bears?|borne|carr(?:y|ies|ied)|covers?|covered|absorb\w*|meets?|lies?[ ]with|rests?[ ]with|falls?[ ](?:on|to)|included?|includes|within|account|risk[ ]and|own|sole|"
        r"at[ ](?:the[ ])?(?:contractor|company)(?:['\u2019]?s)?|for[ ](?:the[ ])?(?:contractor|company)")  # fmt: skip
_NONE = r"no|not|nor|never|neither|nil|zero|without|free[ ]of|unaffected|unchanged|remains?|stays?|stands|same|neutral|cannot"
_POSITION = re.compile(
    rf"\b(?:{_WHO}|{_NONE})\b.{{0,45}}?\b(?:{_MONEY}|{_TIME})\b|\b(?:{_MONEY}|{_TIME})\b.{{0,45}}?\b(?:{_WHO}|{_NONE})\b"
    r"|\bfor[ ](?:the[ ])?(?:contractor|company)(?:['\u2019]?s)?[ ](?:own[ ]|sole[ ])?account\b|\b(?:no|not|never)\b.{0,20}\b(?:variation|change[ ]to[ ]the[ ]contract)\b", re.IGNORECASE)  # fmt: skip
_CLAUSES = re.compile(r"[.;:](?:\s|$)|,?\s(?:and|but)\s(?=(?:the|a|an|this|these|it|each|all)\s)", re.IGNORECASE)
_UNDECIDED = re.compile(r"\bnot[ ](?:yet[ ])?(?:been[ ])?(?:decided|settled|assessed)\b|\b(?:does|do)[ ]not[ ]decide\b", re.IGNORECASE)
_ITEM = re.compile(r"^\W*(?:items?[ ]\d{1,3}(?:\W{1,3}\d{1,3})?|\d{1,2})[.:)]\s+", re.IGNORECASE)
_CITED = re.compile(r"\[S\d{1,3}[^\[\]\n]{0,900}\]")


def on_cost(quote: str) -> bool:
    """The quoted contract words speak of cost, price or time."""
    return bool(_ON_COST.search(quote))


def is_open(segment: str) -> bool:
    """The sentence is `COST_OPEN` and nothing else but its item number or a source."""
    bare = " ".join(_CITED.sub(" ", segment).replace("*", " ").split())
    return _ITEM.sub("", bare, count=1).strip(" -\u2022.") == COST_OPEN


def states(segment: str) -> bool:
    """The sentence's own words, without its quotations, take a cost or schedule position."""
    from .technical_query_position import raises_cost
    from .technical_query_reply_checks import _COST_POSITION

    bare = " ".join(_NAMES.sub(" ", _QUOTED.sub(" ", _CITED.sub(" ", segment)).replace(COST_OPEN, " ")).split())
    parts = [c for c in _CLAUSES.split(bare) if c and not _UNDECIDED.search(c)]
    whole = " ".join(parts)
    return any(_POSITION.search(c) for c in parts) or bool(raises_cost(whole) and _COST_POSITION.search(whole))


def unproved(segment: str) -> bool:
    """A cost or schedule position with no source, or whose quoted source speaks of the technical requirement alone. A checked reply prints the quotation of
    such a sentence (`answer._shown_citation`), so a cited one without any is not judged by its words."""
    if not states(segment):
        return False
    quotes = _QUOTED.findall(segment)
    return "[S" not in segment or (bool(quotes) and not any(on_cost(q) for q in quotes))
