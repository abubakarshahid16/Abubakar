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
#: "schedule" as time: never "Schedule B" or "coating schedule".
_TIME = r"(?:(?:project|completion|delivery|the|or|and|on|no|nor|any)[ ])schedule\b(?![ ]\W?[a-z0-9]\b)"
_MONEY = r"(?:costs?|prices?|expenses?)\b"
_BEARS = re.compile(
    r"\b(?:bears?|carr(?:y|ies)|absorbs?|pays?(?: for)?)[ ](?:(?:all|any|the|its|this|such|own|related|resulting|additional|extra)[ ]){0,3}(?:costs?|expenses?)\b"
    r"|\bborne[ ]by\b|\bfor[ ](?:the[ ])?(?:contractor|company)(?:['\u2019]s)?[ ](?:own[ ]|sole[ ])?account\b"
    r"|\bat[ ](?:(?:the|its|their|contractor|company|own|sole|no)(?:['\u2019]s)?[ ]){1,4}(?:additional[ ]|extra[ ]|further[ ])?(?:costs?|expenses?|charge)\b"
    rf"|\b(?:no|not|without|neither)\b[^.;]{{0,40}}?\b(?:affects?|effects?|change[sd]?|bearing|influence|impact)\b[^.;]{{0,25}}?(?:\b{_MONEY}|\b{_TIME})"
    rf"|\b(?:no|without)[ ](?:(?:any|additional|extra|further)[ ])?(?:costs?|expenses?)\b"
    r"|\bprice\b[^.;]{0,30}\b(?:unchanged|not[ ]change|as[ ](?:it[ ]is|agreed)|stands|same)\b|\blump[ -]?sum\b|\bcost[ -]neutral\b"
    r"|\b(?:time[ ]extensions?|extensions?[ ]of[ ]time)\b", re.IGNORECASE)  # fmt: skip


def on_cost(quote: str) -> bool:
    """The quoted contract words speak of cost, price or time."""
    return bool(_ON_COST.search(quote))


def is_open(segment: str) -> bool:
    """The sentence is `COST_OPEN` and nothing else."""
    return " ".join(segment.replace("*", " ").split()).strip(" -\u2022.") == COST_OPEN


def states(segment: str) -> bool:
    """The sentence's own words, without its quotations, take a cost or schedule position."""
    from .technical_query_position import raises_cost
    from .technical_query_reply_checks import _COST_POSITION

    bare = " ".join(_QUOTED.sub(" ", segment).replace(COST_OPEN, " ").split())
    return bool(_BEARS.search(bare) or (raises_cost(bare) and _COST_POSITION.search(bare)))


def unproved(segment: str) -> bool:
    """A cost or schedule position with no source, or whose quoted source speaks of the technical requirement alone. A cited sentence that prints no quotation is
    left to the checks of its citation."""
    if not states(segment):
        return False
    quotes = _QUOTED.findall(segment)
    return "[S" not in segment or (bool(quotes) and not any(on_cost(q) for q in quotes))
