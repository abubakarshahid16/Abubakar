"""WHAT COMES FIRST, decided in ONE place (28 Dec 2026: the Dashboard and the assistant named two different matters as the most urgent). Code picks
it from the two checked readings the Dashboard shows, the one of the day (`assistant_today`) and the one of money (`money_terms`); the Dashboard, the
assistant's opening, Chat's answer at once and the assistant's own thinking all read it here. The assistant may explain it, never put another first.

THE RULE. The points about money come before those of the day, each in the order of its reading: the first risk that a paper proves; without one, the
first point that a paper proves. A reading of money older than three days leads nothing, nor does a reading of the day that is not of today.
Nothing proven: nothing is named, and the counts stand alone. No AI, writes nothing; a person who may not see the readings gets nothing."""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any

from . import technical_query_inbox as inbox

log = logging.getLogger(__name__)

DAY, MONEY = "day", "money"
#: How many days a reading may lead the page: money, and a day's reading after which a newer one failed.
FRESH_DAYS = 3
ASK = "What should I decide first?"
#: "what is most urgent", "what should I do first today": every word has its place, so nothing that narrows the question is dropped.
_ASKS = re.compile(
    r"^(?:(?:so|ok|okay|and|please|pls|tell me|show me) )*"
    r"(?:(?:(?:what|which(?: one| thing| matter)?) )?(?:is |s )?(?:the |our |my )?(?:single )?(?:most|more) (?:urgent|important|pressing|critical)(?: (?:thing|matter|issue|point|decision))?"
    r"|what(?: is| s)? urgent|what comes first|what (?:should|must|shall|do) (?:i|we|kjo) (?:have to |need to )?(?:decide|do|handle|act on|look at|start with) first)"
    r"(?: (?:now|today|right|for|us|kjo|me|please|pls|in|our|my|the|project))*$"
)


def asked(question: str) -> bool:
    """Does the person ask for the one matter that comes first, of everything (never "the most urgent CFC")? With something beside it that it could
    mean instead (an open question, an earlier answer) the caller lets the assistant think, which is told the same order."""
    return _ASKS.match(" ".join(re.findall(r"[a-z]+|\d+", (question or "").lower().replace("what's", "what is")))) is not None


def _cards(reading: dict[str, Any]) -> list[dict[str, Any]]:
    return reading.get("cards") or [] if reading.get("state") == "ready" and reading.get("made_at") else []


def _of_the_day(reading: dict[str, Any], today: date) -> bool:
    """The day's reading still speaks for today: made or looked at again today, or the last good one after a newer one failed."""
    made = inbox.saudi_day(reading["made_at"])
    looked = inbox.saudi_day(reading["looked_at"]) if reading.get("looked_at") else None
    return today in (made, looked) or bool(reading.get("trouble") and made and made >= today - timedelta(days=FRESH_DAYS))


def pick(day: dict[str, Any], money: dict[str, Any], today: date) -> tuple[str, int] | None:
    """(which reading, which of its cards). None: nothing that a paper proves."""
    of_money, of_day = _cards(money), _cards(day)
    made = inbox.saudi_day(money["made_at"]) if of_money else None
    if made is None or (today - made).days > FRESH_DAYS:
        of_money = []
    if of_day and not _of_the_day(day, today):
        of_day = []
    proven = [(which, i, c) for which, cards in ((MONEY, of_money), (DAY, of_day)) for i, c in enumerate(cards) if c["proven"]]
    best = next((p for p in proven if p[2]["tone"] == "risk"), proven[0] if proven else None)
    return best[:2] if best else None


def now(scope) -> dict[str, Any] | None:
    """The matter that comes first for this person: {of, index, title, words, do, known, risk, made_at}. None: none, or not theirs to see."""
    from . import assistant_today, money_terms

    if not assistant_today.allowed(scope):
        return None
    readings = {DAY: assistant_today.shown(scope), MONEY: assistant_today.shown(scope, money_terms.READING)}
    best = pick(readings[DAY], readings[MONEY], inbox.today())
    if best is None:
        return None
    which, index = best
    card = readings[which]["cards"][index]
    answered = card.get("answered") or []
    return {
        "of": which, "index": index, "title": card["title"], "words": card.get("short") or card.get("text"), "do": card.get("do"), "made_at": readings[which]["made_at"], "risk": card["tone"] == "risk",
        "known": f"KJO has already answered {', '.join(answered)}. Read that before anything new is written." if answered else None,
        "query_id": next((q["id"] for q in card["questions"] if not q.get("beside")), None),
    }  # fmt: skip


def known(scope) -> dict[str, Any] | None:
    """`now` for the assistant: a fault here takes away the matter, never the whole answer."""
    try:
        return now(scope)
    except Exception:
        log.exception("what comes first could not be decided")
        return None


def rests_on(scope, matter: dict[str, Any]) -> frozenset[str]:
    """The papers behind it: an answer that repeats it is withheld with them."""
    from . import assistant_today, money_terms

    return assistant_today.rests_on(scope, money_terms.READING if matter["of"] == MONEY else assistant_today.TODAY)


def as_told(matter: dict[str, Any]) -> str:
    """For the assistant's own thinking: it explains the order, it makes none."""
    said = " ".join(p for p in (matter["words"], f"Next step: {matter['do']}" if matter["do"] else "", matter["known"]) if p)
    return (f"WHAT COMES FIRST IS DECIDED BY THE APP, and the Dashboard shows it to the manager: \"{matter['title']}\". {said}\n"
            "When the manager asks what is most urgent, what comes first or what to decide, name this matter first and explain it; what else waits comes after it. "
            "Never call another matter the most urgent. Where a paper or a question speaks against it, say so in \"against\".")  # fmt: skip


def for_the_reader(scope) -> tuple[str, frozenset[str]]:
    """`as_told` and the papers behind it; empty where there is no such matter, or one of its papers may not go to the AI."""
    from . import chat_analyst

    if (matter := known(scope)) is None:
        return "", frozenset()
    papers = rests_on(scope, matter)
    return (as_told(matter), papers) if chat_analyst.hand_over(papers) == papers else ("", frozenset())
