"""WHAT THE CONTRACT GIVES COMPANY IN MONEY AND TIME (owner, 25 Dec 2026: business insight, cost control, our benefit).

The terms (price, damages for a late finish, bond, money kept from invoices, time limits) are read from the contract once, by Claude, into a
file of the data folder (`FILE`): each with its paper, page, clause and the exact words. It is client material and never enters the
repository; without it nothing is shown. The file is not believed: at every showing code finds the words on their page again, finds the figure
with its unit in the words, and drops a term whose paper has a newer revision in the library. A term that fails is counted as not proven and
not shown. Every sum is worked out here from the price and the percentages. Shown only to who may open the papers the terms stand in.

The same page part has Claude's reading of the questions and letters for money: `READING`, one press, by the rules of `assistant_today`.
"""

from __future__ import annotations

import json
import logging
import math
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .access import AccessScope
from .agent_review_context import quote_on_page
from .assistant_today import CARD_FORM, Fixed
from .db import connect, rows_at_once
from .numparse import as_number

log = logging.getLogger(__name__)

FILE = "contract_terms.local.json"
QUESTION = (
    "Where can COMPANY lose or save money or time on this contract, and what should we do about it now? Look for questions and letters in which the "
    "contractor asks for more money, more time or a change, or moves a risk or a cost to us, and for a saving that is ours to claim. Begin with every question "
    "whose line \"ITS FORM ALSO SAYS\" speaks of a cost, a time or a scope, and judge from its words whether it is such a request; a value of a machine or a process is none. "
    "Search the library for the letters between the contractor and us and open them, and read the clauses on changes, claims, notices and conflicts whole. "
    "A design note or an answer to a bidder may already have settled who pays: look for it, and say what it says.\n"
    "A manager reads only the first lines, so give each card two more fields: \"short\", one sentence of at most 16 words with what it can cost or save us, and \"do\", one sentence "
    "of at most 16 words with the next step and its date when there is one. Both are as careful as the text (\"may\", \"if\") and say nothing that the text does not say; the rules for the text hold for them too.\n"
    "Here a card's text may have 45 words: what the contractor wants, what our papers say about it, what we do now and by when, and whether an answer of ours is on record. "
    "One card, one matter. Its title is the advice in at most seven plain words. Its text begins with what the contractor wants and what it can cost us, in words a manager without technical "
    "knowledge understands at once; explain a technical word or leave it out, and name at most one clause. "
    "Name the question, or the letter by the short end of its number and its date (\"letter L-00012 of 3 May\"), never by the long code; no code of any other paper stands in the text. When a letter asks us to confirm something, warn before a quick yes that gives our position away. "
    "If the paper does not give a date, say so; do not work out a legal deadline. Where a letter of ours sets a number of days, give the date it comes to, and say when it has passed. Waiting costs time: when the form of a question that is still open says that waiting for our answer delays the project, one card names those questions, how many days each waits and what holds the answer up. What our contract position should be is for the contract person: word a contract point as what to check, to ask or to answer without accepting anything, never as a refusal or a consent. A printed footnote of a form that speaks of cost is no claim. "
    "A letter that wants a yes from us is never left without an answer: advise to answer in writing and to accept nothing before the contract person has read it. "
    "Before a card speaks of a saving, read what the contract says about who gets it: a proposal of the contractor's own may give them a share, a change that we order may not. "
    "Never advise to ask the contractor for a proposal or a price: name both ways and leave the choice to the contract person. "
    "Where the contractor may be right, or a paper speaks against us, say it as a question for the contract person to check, with whose words they are; what a bidder or a licensor said is not our word. "
    "A clause with an exception is told with both sides in the same sentence, what stays with the contractor first; when 45 words do not hold both, leave the clause to the contract person. "
    "Call the contractor \"the contractor\" or \"they\". "
    "When a draft of ours says something else than your card, say so. "
    "A draft of ours proves no saving, and a draft that says there is no cost is no saving. A saving is ours to claim only when a paper says so; otherwise say what the contract person should check. "
    "Give a sum only when a paper states it. In each card's tag give only the role that acts, in at most three words, and rest each card on the letter, question or clause it comes from. Give no chart."
)

#: Papers a cost control needs -> a file or title that would be one. A blank form or a part of the contract that only describes it is none.
NEEDED: dict[str, str] = {
    "the signed contract form": r"^(?!.*\b(?:not|un|to be) ?signed\b)(?!.*\b(?:minutes|unsigned)\b).*(?:\bsigned\b.*\b(?:agreement|contract)\b|\b(?:agreement|contract)\b.*\bsigned\b|\bexecuted (?:agreement|contract)\b)",
    "the bank\u2019s signed bonds": r"^(?!.*\b(?:comments?|wording|draft|unsigned)\b).*(?:\b(?:performance|advance payment|warranty|bank) bonds?\b|\bbank guarantees?\b)",
    "the insurance certificates": r"\binsurance\b.*\bcertificates?\b|\bcertificates?\b.*\binsurance\b",
    "a list of Change Orders": r"\b(?:change orders?|variation orders?)\b.*\b(?:log|list|register|status)\b|\b(?:log|list|register) of (?:change orders?|variation orders?)\b",
    "a list of invoices and payments": r"\b(?:invoices?|payments?)\b.*\b(?:log|list|register|status|record)\b|\b(?:log|list|register) of (?:invoices?|payments?)\b",
}
_BLANK = re.compile(r"(?i)\b(?:form of|template|blank|sample|schedule [a-z]\b|attachment|appendix|exhibit|procedure)\b")

#: A figure in digits, no part of a longer one ("5 1/2", "1 130" of a scan, "zero point 5"). A figure in words is not read: contracts write both.
#: Only the shape beside a unit is written here; the value itself is read by numparse.
_NUMBER = r"(?<![\w.,/\-])(?<!\d\s)(?<!\.\s)(?<!point\s)(\d+(?:\.\d+)?)"
_PERCENT, _USD, _DAYS, _DAY = "percent", "dollars", "days", "a day"
#: How a figure and its unit stand together; "working days" are no calendar days, "5 1/2 %" and "10 million" are other figures.
_TOGETHER = {
    _PERCENT: (_NUMBER + r"\)?\s?(?:%|per\s?cent\b)",),
    _DAYS: (_NUMBER + r"\)?\s(?:calendar\s)?days?\b(?!\s\(?(?:working|business))",),
    # something must follow the sum: where the words end with it, the page may go on with more of the figure
    _USD: (r"\b(?:us\s?\$|usd)\s?(\d+(?:\.\d+)?)(?![\d.,]*\d)(?!\s?(?:k|m|bn|mn|thousand|million|billion|per)\b)(?=\)|[.,;]?\s\w)",),
}
#: Each term the page knows, and the unit that must stand beside its figure.
UNITS = {
    "price": _USD, "delay_rates": _PERCENT, "delay_cap": _PERCENT, "bond": _PERCENT, "retention_most": _PERCENT,
    "claim_notice_days": _DAYS, "claim_details_days": _DAYS, "conflict_days": _DAYS, "start": _DAY, "completion_day": _DAYS, "damages_day": _DAYS,
}  # fmt: skip
#: How long a delay is said to last on the page (weeks), besides the week in which the most is reached.
POINTS = (4, 12, 20)
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_WEEK = r"(?:[a-z\-]+\s)?\(?(\d+)\)?"
_SPANS = (
    (rf"(?<!after the )(?<!beyond the )(?<!until the )(?<!following the )(?<!following )(?<!completion of )(?<!of the )(?<!after )(?<!beyond )\bfirst {_WEEK} weeks?\b", lambda m: (1, int(m[1]))),
    (rf"\bweeks? {_WEEK} (?:till|until|to|through|-) (?:week )?{_WEEK}(?!\w)", lambda m: (int(m[1]), int(m[2]))),
    # open to the end only in these very words with nothing after them: an end, or a number of weeks, can be said in too many ways to list
    (rf"(?:^|\b(?:for|in)\s)(?:(?:each |every )week|(?:all |the )?weeks) after (?:the )?(?:said )?(?:first )?(?:week )?{_WEEK}(?: weeks?)?(?: of delay)?[.:;,]?$", lambda m: (int(m[1]) + 1, None)),
)


_MONTH = "(?P<m>" + "|".join(f"{m}|{m[:3]}" for m in _MONTHS) + ")"
_DATES = (
    rf"(?<![\w.,/\-])(?<!\d\s)(?P<d>\d\d?)(?:st|nd|rd|th)?[\s\-](?:of\s)?{_MONTH},?[\s\-](?P<y>\d{{4}})(?!\w|[.,/\-]\d)",
    rf"\b{_MONTH}\s(?P<d>\d\d?)(?:st|nd|rd|th)?,?\s(?P<y>\d{{4}})(?!\w|[.,/\-]\d)",
)
_DAY_TRACE = rf"\b(?:{'|'.join(m[:3] for m in _MONTHS if m != 'may')})[a-z]{{0,6}}\b(?=\.?[\s\-,]*\d)|\d(?:st|nd|rd|th)?\s?(?:day )?(?:of )?[\s\-]?(?:{'|'.join(m[:3] for m in _MONTHS)})|\bmay \d|\b(?:19|20)\d\d\b|\d[/.\-]\d+[/.\-]\d|\d(?:st|nd|rd|th)? (?:or|and|to|\u2013) $"
#: "5 to 10%", "five to ten percent (10%)", "2 months plus 21 days": the last figure alone is not the term.
_COUNT = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|sixty|ninety)"
_RANGE = {
    _PERCENT: rf"(?:\d\)?\s?%?\s?[\-\u2013]\s?|(?:\d\)?\s?%?|percent|{_COUNT})\s(?:to|or)\s)(?:[a-z\-]+\s)?\(?\d+(?:\.\d+)?\)?\s?(?:%|per\s?cent\b)|\b{_COUNT} (?:to|or) {_COUNT}\b",
    _DAYS: rf"(?:\d\)?\s?[\-\u2013]\s?|(?:\d\)?|days|{_COUNT})\s(?:to|or)\s)(?:[a-z\-]+\s)?\(?\d+\)?\sdays?\b|\b{_COUNT} (?:to|or) {_COUNT}\b|\b(?:\d+\)?|{_COUNT}) (?:months?|weeks?|years?)\b",
}


def _plain(text: str) -> str:
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", " ".join(text.lower().split()))


def says(quote: str, value: Any, unit: str) -> bool:
    """Do these words hold this figure, and no other of its kind, with its unit directly beside it (a day: written as one date)? What only contains the
    digits, or is a part of a longer number, does not count."""
    text = _plain(quote)
    if unit == _DAY:
        day = date.fromisoformat(value)
        if re.search(r"\b(?:days?|weeks?|fortnights?|months?|years?|later|following|thereafter)\b", text):
            return False  # a day counted from the one that is named
        found = [m for form in _DATES for m in re.finditer(form, text)]
        if len(found) != 1 or (int(found[0]["d"]), found[0]["m"][:3], int(found[0]["y"])) != (day.day, _MONTHS[day.month - 1][:3], day.year):
            return False
        # any other trace of a day in the words: which one is meant is not certain
        return not re.search(_DAY_TRACE, text[: found[0].start()]) and not re.search(_DAY_TRACE, text[found[0].end() :])
    if unit in _RANGE and re.search(_RANGE[unit], text):
        return False
    found = [(as_number(m[1]), re.search(r"\w", text[: m.start()])) for form in _TOGETHER[unit] for m in re.finditer(form, text)]
    # two figures of one unit: which one is meant is not certain; a figure the words begin with may be the end of a longer one
    return len({f for f, _before in found}) == 1 and any(before and f is not None and abs(f - value) < 1e-9 for f, before in found)


def _span(quote: str) -> tuple[int, int | None] | None:
    """The weeks of delay these words speak of: (from, to), to None for all later ones. None when they name none, or two that differ."""
    text = _plain(quote)
    if re.search(r"\b(?:next|further|additional|another|excluding|up to|until|maximum)\b", text):
        return None
    found = {of(m) for form, of in _SPANS for m in re.finditer(form, text)}
    if len(found) != 1:
        return None
    span = found.pop()
    return None if span[1] and re.search(r"\bafter\b", text) else span


def _on_page(quote: str, text: str) -> bool:
    """The words stand on the page, and no figure at either end is a piece of a longer one there."""
    if not quote_on_page(quote, text):
        return False
    said = re.sub(r"\s|[.,;:]+$", "", quote)
    if not (said[0].isdigit() or said[-1].isdigit()):
        return True
    spaced = r"\s*".join(re.escape(c) for c in said)
    return bool(re.search(rf"(?<!\d)(?<!\d[.,]){spaced}(?!\d|[.,]\d)", text, re.I))


#: How a form marks a sum that is still to be written, and the currency that stands directly beside it.
_BLANK_MARK = r"(?:_{3,}|\.{4,}|\u2026|(?:_ ){2,}|\[[\s_.\u25cf\u2022*x]*\]|\(\s*\))"
_CURRENCY = r"(?:us ?\$|\$|\busd\b|\b(?:(?:united states|u\.?s\.?|american) )?dollars?\b)"
_NO_SUM = re.compile(rf"{_CURRENCY}(?:[^\w.\u2026]{{0,4}}{_BLANK_MARK}|[^\w.\u2026)]{{0,3}} \))|{_BLANK_MARK}[^\w]{{0,4}}{_CURRENCY}")
_A_SUM = re.compile(rf"{_CURRENCY}[^\w)]{{0,4}}\d|(?<!\d)(?!(?:19|20)\d\d\b)\d{{4}}|\d[ .]\d{{3}}|\b(?:hundred|thousand|million|billion)\b(?! per ?cent)")

#: Only words that lead up to the price itself may stand between "contract price" and its blank: a list of the words that make it another sum (a bond, a
#: change, a fee, a rate) never ends (two reviews, 25 Dec 2026). What is missing here leaves a blank unsaid, never a wrong one said.
_LEADS_UP = re.compile(r"(?:[^\w.;\u2026]|\b(?:is|of|shall|will|be|being|the|a|an|this|which|sum|amount|total|fixed|firm|lump|price|contract|in|figures?|words?|numbers?|united|states|us|usd|dollars?|and|or|"
                       r"for|to|as|say|namely|equals?|all|whole|entire|complete|works?|services|contractor|company|currency)\b)*")
#: "Change in the", "balance of the", "effect on": what follows is a part of the price or a change to it.
_PART_OF_IT = re.compile(r"\b(?:of|to|in|on|from|by|against|under|within|above|over|new|revised|adjusted|amended|added|additional)[^\w.;]+(?:(?:the|original|initial|current|agreed|total|fixed|firm|lump|sum)\b[^\w.;]*)*$")


def unfilled(document_id: str, price: float) -> bool:
    """Does this paper leave the contract price blank? Wherever it speaks of the contract price, a sum that is still to be written stands beside its
    currency at least once with nothing between them that could make it another sum, no sum stands near it anywhere, and the price
    itself is on no page. A line to sign on is no blank price. The first words of the sentence do not matter: a schedule and its attachment word it
    differently (live, 25 Dec 2026)."""
    with connect() as conn:
        rows = conn.execute("SELECT p.text, o.text AS scanned FROM pages p LEFT JOIN page_ocr o ON o.document_id=p.document_id AND o.page_no=p.page_no AND o.error IS NULL WHERE p.document_id=? ORDER BY p.page_no", (document_id,)).fetchall()
    text = _plain(" ".join((r["text"] or "").strip() or r["scanned"] or "" for r in rows))
    left = False
    for m in re.finditer(r"(?<!sub-)(?<!sub )\b(?:total |lump sum )?contract (?:price|sum|value|amount)\b", text):
        before, after = text[max(0, m.start() - 100) : m.start()], text[m.end() : m.end() + 250]
        if _A_SUM.search(before) or _A_SUM.search(after):
            return False
        blank = _NO_SUM.search(after)
        left = left or bool(blank and _LEADS_UP.fullmatch(after[: blank.start()]) and not _PART_OF_IT.search(before))
    whole = "|".join(re.sub(r"\\?,", "[ .,]?", f"{n:,}") for n in {int(price), round(price)})  # the price in any way of parting its thousands
    return left and not re.search(rf"(?<!\d)(?:{whole})(?!\d)|\b{price / 1e6:g} ?million\b", text)


def _figure(key: str, value: Any) -> bool:
    """Is this a value the term can have at all?"""
    if key == "start":
        return isinstance(value, str)
    if not isinstance(value, int | float) or isinstance(value, bool) or not math.isfinite(value) or value <= 0:
        return False
    return isinstance(value, int) if UNITS[key] == _DAYS else UNITS[key] != _PERCENT or value <= 100


def _file() -> dict[str, Any]:
    from .config import settings

    try:
        held = json.loads((Path(settings.data_dir) / FILE).read_text(encoding="utf-8"))
        return held if isinstance(held, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("contract terms: the file cannot be read (%s)", type(exc).__name__)
        return {}


def _page(conn, document_id: str, page: int) -> str:
    row = conn.execute("SELECT p.text, o.text AS scanned FROM pages p LEFT JOIN page_ocr o ON o.document_id=p.document_id AND o.page_no=p.page_no AND o.error IS NULL "
                       "WHERE p.document_id=? AND p.page_no=?", (document_id, page)).fetchone()  # fmt: skip
    return ((row["text"] or "").strip() or row["scanned"] or "") if row else ""


def _clause(conn, item: dict[str, Any]) -> str:
    """The clause Claude named, only when its number stands on the page of the words or the one before."""
    clause = " ".join(str(item.get("clause") or "").split())
    number = re.search(r"\d+(?:\.\d+)+$|\d{2,}$", clause)  # a lone "1" stands on every page
    near = f"{_page(conn, item['document_id'], item['page'] - 1)}\n{_page(conn, item['document_id'], item['page'])}"
    return clause if number and re.search(rf"(?<![\d.]){re.escape(number[0])}(?!\d|\.\d)", near) else ""


def _holds(conn, item: dict[str, Any]) -> bool:
    """Does the paper say this term, in these words, on this page?"""
    key, value, doc, page = item["key"], item["value"], item["document_id"], item["page"]
    weeks: tuple[int, int | None] | None = None
    if key == "delay_rates":
        weeks, value = (value["from_week"], value["to_week"]), value["percent"]
        if any(not isinstance(w, int) or isinstance(w, bool) or w < 1 for w in weeks if w is not None) or weeks[0] is None:
            return False
    if not (isinstance(page, int) and _figure(key, value) and says(item["quote"], value, UNITS[key]) and _on_page(item["quote"], _page(conn, doc, page))):
        return False
    if weeks is None:
        return True
    if re.search(r"\b(?:days?|daily|months?|monthly)\b", _plain(f"{item['quote']} {(item.get('weeks') or {}).get('quote', '')}")):
        return False  # a rate for a day or a month is none for a week
    where = item.get("weeks")  # the words that name the weeks can stand on the page before
    return _span(item["quote"]) == weeks if where is None else _span(where["quote"]) == weeks and _on_page(where["quote"], _page(conn, doc, where["page"]))


#: What a term means for a manager, in plain words: kept in the private file beside its quote, for the words come from the contract.
MEANS = ("happens", "for_us", "do", "who")


def _means(conn, item: dict[str, Any]) -> dict[str, Any] | None:
    """The plain words of a term, only while every passage they rest on still stands on its page of the same paper; without a passage there are none."""
    means = item.get("means")
    if not isinstance(means, dict) or not isinstance(proof := means.get("proof"), list) or not proof:
        return None
    for p in proof:
        if not (isinstance(p, dict) and isinstance(p.get("page"), int) and 0 < p["page"] < 100_000 and isinstance(p.get("quote"), str) and re.search(r"\w{3}", p["quote"]) and _on_page(p["quote"], _page(conn, item["document_id"], p["page"]))):
            return None
    said = {k: " ".join(means[k].split()) for k in MEANS if isinstance(means.get(k), str) and means[k].strip()}
    return said or None


def _proven(conn, scope: AccessScope) -> tuple[dict[str, list[dict[str, Any]]], int]:
    """({term: its entries that code proved}, how many were left out). Two answers to one question prove neither. All of it is judged over the whole
    library; then the terms of a paper the person may not open are left out unsaid."""
    from . import technical_query_revisions as R
    from .technical_query_contracts import contract_ids

    items = _file().get("items")
    items = [i for i in items if isinstance(i, dict) and isinstance(i.get("key"), str) and i["key"] in UNITS] if isinstance(items, list) else []
    if not items:
        return {}, 0
    # a newer one the person may not open is newer all the same; one that cannot be ordered is no proof
    every = frozenset(i for (i,) in rows_at_once(conn, "SELECT id FROM documents"))
    older = {d for d, s in R.standings(conn, contract_ids(every)).items() if s != R.NEWEST}
    older |= {r["document_id"] for r in conn.execute("SELECT document_id FROM document_classification WHERE superseded_by IS NOT NULL")}
    good: dict[str, list[dict[str, Any]]] = {}
    lost = 0
    for item in items:
        doc = item.get("document_id")
        try:
            held = doc in every and doc not in older and _holds(conn, item)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError):
            held = False
        if held:
            name = conn.execute("SELECT filename FROM documents WHERE id=?", (doc,)).fetchone()["filename"]
            good.setdefault(item["key"], []).append(item | {"name": name, "clause": _clause(conn, item), "means": _means(conn, item)})
        else:
            lost += isinstance(doc, str) and scope.may_read(doc)
    for key in [k for k, v in good.items() if k != "delay_rates" and len(v) > 1]:
        lost += sum(scope.may_read(i["document_id"]) for i in good.pop(key))
    return {k: seen for k, v in good.items() if (seen := [i for i in v if scope.may_read(i["document_id"])])}, lost


def _at(item: dict[str, Any]) -> dict[str, Any]:
    return {k: item[k] for k in ("document_id", "name", "page", "clause", "quote")}


def _late(price: float, rates: list[dict[str, Any]], cap: float) -> dict[str, Any] | None:
    """What a late finish costs in whole weeks, by the contract's steps up to its limit, each step worked out so that a reader can do the sum
    again. None: the steps leave a gap, overlap or never reach the limit."""
    steps, week, total = [], 0, 0.0
    for n, r in enumerate(ordered := sorted(rates, key=lambda i: i["value"]["from_week"])):
        v = r["value"]
        if v["from_week"] != week + 1 or v["percent"] <= 0 or (v.get("to_week") is None) != (n == len(ordered) - 1):
            return None
        last = week + math.ceil(round((cap - total) / v["percent"], 9))  # the week in which the limit is reached at this step
        week = min(last, v["to_week"] or last)
        total = min(cap, total + v["percent"] * (week - v["from_week"] + 1))
        steps.append({"from_week": v["from_week"], "to_week": week, "percent": v["percent"], "week_usd": price * v["percent"] / 100, "sum_percent": total, "sum_usd": price * total / 100, "at": _at(r)})
        if week == last:
            break
    if not steps or total + 1e-9 < cap:
        return None

    def cost(weeks: int) -> float:
        return price * min(cap, sum(s["percent"] * max(0, min(weeks, s["to_week"]) - s["from_week"] + 1) for s in steps)) / 100

    return {"cap_week": week, "steps": steps, "points": [{"weeks": w, "usd": cost(w)} for w in (*(p for p in POINTS if p < week), week)]}


def terms(scope: AccessScope, today: date) -> dict[str, Any] | None:
    """What the page shows; None without a proven price, on which every sum rests."""
    with connect() as conn:
        proven, lost = _proven(conn, scope)
    one = {k: v[0] for k, v in proven.items()}
    if "price" not in one:
        return None
    price = float(one["price"]["value"])
    late = None
    held: list[dict[str, Any]] = []
    start = date.fromisoformat(one["start"]["value"]) if "start" in one else None

    def on(key: str) -> date | None:
        return start + timedelta(days=one[key]["value"]) if start and key in one else None

    if "delay_cap" in one and (worked := _late(price, proven.get("delay_rates", []), float(one["delay_cap"]["value"]))):
        first = on("damages_day")
        cap = float(one["delay_cap"]["value"])
        late = worked | {"from_day": first.isoformat() if first else None, "cap_usd": price * cap / 100, "cap_percent": cap, "at": _at(one["delay_cap"]), "means": one["delay_cap"]["means"]}
    for name, key in (("delay", "delay_cap"), ("bond", "bond"), ("retention", "retention_most")):
        if key in one:
            percent = float(one[key]["value"])
            held.append({"id": name, "percent": percent, "usd": price * percent / 100, "at": _at(one[key]), "means": one[key]["means"]})
    days = [{"id": name, "day": day.isoformat(), "left": (day - today).days, "at": _at(one[key]), "means": one[key]["means"]}
            for name, key in (("conflicts", "conflict_days"), ("damages", "damages_day"), ("completion", "completion_day")) if (day := on(key))]  # fmt: skip
    return {
        "read_on": str(_file().get("read_on") or ""), "price_usd": price, "price_at": _at(one["price"]), "held": sorted(held, key=lambda h: -h["usd"]), "late": late, "days": days,
        "start": {"day": start.isoformat(), "at": _at(one["start"])} if start else None,
        "limits": [{"id": name, "days": one[key]["value"], "at": _at(one[key]), "means": one[key]["means"]} for name, key in (("claim_notice", "claim_notice_days"), ("claim_details", "claim_details_days")) if key in one],
        "unproven": lost,
    }  # fmt: skip


def known(scope: AccessScope) -> tuple[str, frozenset[str]]:
    """(the proven days and time limits for Claude's reading, the papers they come from): a card can then name a day that code worked out. A term of a
    paper that the app's own send gate holds back is not given."""
    from .chat_analyst import hand_over
    from .technical_query_inbox import today

    got = terms(scope, today())
    if got is None:
        return CARD_FORM, frozenset()
    names = {"conflicts": "last day for the contractor to report conflicts in our design papers", "damages": "the last day on time for start-up tests; after it a late plant costs the contractor money", "completion": "everything must be finished",
             "claim_notice": "days for the contractor's written notice of a claim", "claim_details": "days for the details of a claim, after we receive the notice"}  # fmt: skip
    # a day is counted from the start, which stands in a paper of its own
    said = [(f"- {d['day']}: {names[d['id']]}", d["at"], {d["at"]["document_id"], got["start"]["at"]["document_id"]}) for d in got["days"]] + [(f"- {n['days']} {names[n['id']]}", n["at"], {n["at"]["document_id"]}) for n in got["limits"]]
    may_go = hand_over(frozenset(d for _line, _at, papers in said for d in papers))
    said = [one for one in said if one[2] <= may_go]
    lines = [f"{line} ({at['clause'] or at['name']})" for line, at, _papers in said]
    return "\n".join([CARD_FORM, *(["Days and limits the app has proven in the contract:", *lines] if lines else [])]), frozenset(d for one in said for d in one[2])


READING = Fixed(QUESTION, "Money and risk", "money_reading", facts=known, label="Claude's reading of the records and papers. The contract person checks it before anyone acts on it.")


def missing(scope: AccessScope) -> list[str]:
    """The papers of a cost control that no file or title of the library names. Said only to who sees the whole library: for anybody else a
    paper they may not open would be called missing."""
    if not scope.is_admin:
        return []
    with connect() as conn:
        names = [str(n or "") for (n,) in rows_at_once(conn, "SELECT filename FROM documents")]
    held = [re.sub(r"[_\-.]+", " ", n) for n in names]
    return [what for what, like in NEEDED.items() if not any(re.search(like, n, re.I) and not _BLANK.search(n) for n in held)]
