"""QUESTIONS ABOUT THE TECHNICAL QUERIES THEMSELVES, ANSWERED IN CHAT BY CODE (the in-app assistant, stage 1; owner, 24 Dec 2026: "inside
the app you ask any question, how many TQs you received"). "How many TQs did we receive this month", "which CFCs are overdue", "what needs
my approval", "where does TQ-9001 stand": no model is asked, on any engine, and nothing is sent anywhere.

NO SECOND COUNT. The rows are the TQ and CFC page's own (`technical_queries.list_queries` with `technical_query_inbox.describe`): its
statuses, its deadlines, its Saudi days, its next actions. The Dashboard reads the same two, so the three cannot disagree. Where the page
counts something else under a like name ("Received Today" also holds an older query with a follow-up e-mail today), the answer gives both.

NEVER A NARROWING DROPPED IN SILENCE. The question is read into one fixed form (`Asked`: kinds, period, statuses, contractor ...). A word
that finds no place in it means the form is NOT the question: a "how many" says which words it could not place and gives no number for them;
anything else is left to the documents (None). The answer always repeats the filters it used, with the dates.

ACCESS (rule 5): only the queries the person may see; a deadline read from a file they may not open is not told. An answer names queries by
their subject, so no model ever reads it as history (`input_kind` records_question, `chat_model.CODE_ONLY_KINDS`).
"""

from __future__ import annotations

import calendar
import difflib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from . import technical_query_inbox as inbox
from .db import connect

REASON = "counted from the app's own records of the queries"
KINDS = ("TQ", "CFC", "IQ")
#: The most queries an answer names; the rest are counted, said and found on the page.
SHOWN = 15
#: A "how many" with a filter names its queries too when they are this few.
FEW = 8
PAGE = "the Technical Queries and CFCs page"

OPEN, OVERDUE, DUE, UNDATED, CONFIRM = "open", "overdue", "due", "undated", "confirm"
#: The words of a status, as a person says them -> the inbox's status or one of the five groups above.
_STATUS_WORDS: tuple[tuple[str, str], ...] = (
    (r"(?:awaiting|waiting(?:\s+for)?|waits?\s+for|needs?|needing|pending|ready\s+for|for)\s+(?:my\s+|our\s+|an?\s+|the\s+|your\s+|engineers?\s+)?(?:approval|review|approving|approve)"
     r"|(?:to\s+be|not\s+(?:yet\s+)?(?:been\s+)?)approved(?:\s+yet)?|unapproved|to\s+approve", inbox.AWAITING),
    (r"(?:not|isn t|aren t|never)\s+(?:yet\s+)?(?:been\s+)?(?:answered|replied|closed|sent|finished|completed)(?:\s+yet)?|unanswered|unclosed|outstanding|pending|still\s+open|open|opened|owed", OPEN),
    (r"(?:no|without(?:\s+(?:a|any))?|missing(?:\s+a)?)\s+(?:deadline|due\s+date|response\s+date)s?|undated", UNDATED),
    (r"deadlines?\s+(?:to\s+(?:be\s+)?confirm(?:ed)?|not\s+clear|unclear|to\s+check)|unclear\s+deadlines?", CONFIRM),
    (r"over\s?due|late|delayed|past\s+(?:their\s+|the\s+)?(?:due(?:\s+date)?|deadline)|missed\s+(?:their\s+|the\s+)?deadlines?", OVERDUE),
    (r"approved|(?:we|i|you)\s+approve", inbox.APPROVED),
    (r"sent|answered|replied(?:\s+to)?|issued|(?:we|i|you)\s+(?:send|answer|reply\s+to|issue)", inbox.SENT),
    (r"closed|resolved|(?:we|i|you)\s+(?:close|resolve)", inbox.CLOSED),
    (r"failed|stopped", inbox.FAILED),
    (r"drafts?|drafted", inbox.DRAFT),
    (r"in\s+progress|being\s+(?:written|prepared|drafted|worked\s+on)", inbox.IN_PROGRESS),
    (r"due", DUE),
)  # fmt: skip
_STATUS = tuple((re.compile(rf"\b(?:{words})\b"), status) for words, status in _STATUS_WORDS)
#: The page's own filter that holds a status (`?show=`), when it has one.
_VIEW = {OVERDUE: "overdue", inbox.AWAITING: "waiting", inbox.APPROVED: "approved", inbox.SENT: "sent", inbox.CLOSED: "closed",
         inbox.FAILED: "stopped", inbox.DRAFT: "draft", inbox.IN_PROGRESS: "progress", CONFIRM: "confirm"}  # fmt: skip
_SAID = {OPEN: "still open", OVERDUE: "overdue", UNDATED: "open with no deadline known", CONFIRM: "with a deadline to confirm",
         inbox.AWAITING: "awaiting approval", inbox.APPROVED: "approved and not sent yet", inbox.SENT: "sent", inbox.CLOSED: "closed",
         inbox.FAILED: "stopped with a fault", inbox.DRAFT: "in draft", inbox.IN_PROGRESS: "in progress"}  # fmt: skip
#: The statuses that are an EVENT when a time is asked with them ("approved this week"): counted by the day it happened.
_EVENTS = {inbox.APPROVED: "approved", inbox.SENT: "sent", inbox.CLOSED: "closed"}

_NOUN = re.compile(
    r"\b(?:(?P<TQ>tqs?|technical\s+quer(?:y|ies))|(?P<CFC>cfcs?|conflict\s+finding\s+clarifications?)|(?P<IQ>iqs?)|(?P<ANY>quer(?:y|ies)))\b"
)
_ONE = re.compile(r"\b(?P<kind>tq|cfc|iq)\s*(?:no|number|nr)?\s*0*(?P<num>\d{1,9})\b")
_FULL = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z0-9._]+-){1,5}(?:TQ|CFC|IQ)(?:-[A-Za-z])?-\d{1,9}(?!\d)", re.IGNORECASE)
_COUNT = re.compile(r"\b(?:how\s+many|number\s+of|count(?:\s+of)?|total(?:\s+number)?(?:\s+of)?|how\s+much)\b")
_LIST = re.compile(r"\b(?:which|what|list|show(?:\s+me)?|give(?:\s+me)?|tell(?:\s+me)?|are\s+there|is\s+there|do\s+we\s+have|any)\b")
_RECEIVED = re.compile(r"\b(?:received?|receiving|got|get|came(?:\s+in)?|come(?:\s+in)?|arrived?|incoming|new|sent\s+to\s+us)\b")
_BY = re.compile(r"\b(?:by|per|for\s+each|from\s+each|each|every)\s+(contractors?|status(?:es)?|disciplines?|months?|kinds?|types?)\b")
_MINE = re.compile(r"\b(?:assigned\s+to\s+me|on\s+my\s+(?:desk|name)|my\s+own|mine)\b")
#: "What needs me", with no query named: the person's own to-do list among the queries.
_TODO = re.compile(
    r"^(?:(?:so|ok|please|hi|hello)\s+)*(?:what|which|anything|something|is\s+there\s+anything|show\s+me\s+what|list\s+what|tell\s+me\s+what|do\s+i\s+have\s+anything)"
    r"(?:\s+(?:is|are|s|do|does|should|must|can|to|i|we|have|has|else|items?|things?|replies|that))*"
    r"\s+(?:needs?\s+(?:me|us|my\s+attention|my\s+(?:approval|review)|attention|approval|approving|doing)|waiting\s+(?:for\s+(?:me|us|my\s+approval|approval)|on\s+(?:me|us))"
    r"|awaiting\s+(?:my\s+)?approval|do(?:\s+first|\s+next)?|to\s+approve|approve|overdue|late|due|urgent)"
    r"(?:\s+(?:today|now|first|next|this\s+week|please|right|at|the|moment))*$"
)
#: Words that narrow nothing. Anything else left over is a part of the question the form does not hold.
_NEUTRAL = frozenset(
    ["a", "an", "and", "are", "as", "at", "all", "any", "be", "been", "being", "can", "could", "did", "do", "does", "ever", "far", "for", "from", "get", "give", "had", "has", "have", "how", "i", "in", "is", "it", "its", "kindly", "let", "list", "many", "me", "my", "now", "of", "off", "on", "or", "our", "ours", "out", "overall", "please", "right", "show", "so", "tell", "than", "that", "the", "their", "them", "there", "these", "they", "this", "those", "to", "too", "total", "up", "us", "was", "we", "were", "what", "when", "where", "which", "who", "will", "with", "would", "you", "your", "yet", "app", "system", "assistant", "currently", "altogether", "number", "numbers", "count", "until", "till", "still", "already", "also", "just", "today", "s", "exist", "exists", "moment", "hello", "hi", "hey", "reply", "replies", "answer", "answers", "response", "responses", "status", "by", "email", "emails", "mail", "e", "company", "contractors"]
)  # fmt: skip
#: Words a question about ONE query's standing may hold beside its number.
_ABOUT_ONE = frozenset(
    ["status", "state", "stand", "stands", "standing", "received", "receive", "when", "came", "come", "arrive", "arrived", "deadline", "due", "date", "approved", "sent", "closed", "overdue", "late", "about", "subject", "title", "happened", "happening", "update", "latest", "progress", "next", "step", "action", "ready", "answered", "done", "open", "find", "see", "waiting", "left", "days"]
)
#: "What is the answer to TQ-9001" asks for the reply's words, not for its standing.
_WORDS_OF_A_REPLY = frozenset(["answer", "answers", "reply", "replies", "response", "responses"])
_MONTHS = {name.lower(): n for n, name in enumerate(calendar.month_name) if name}
_MON = {name.lower(): n for n, name in enumerate(calendar.month_abbr) if name} | {"sept": 9}
_M = "|".join(sorted([*_MONTHS, *_MON], key=len, reverse=True))
#: Spelling is repaired only towards these words, and only where a word is close to exactly one of them.
_SPELLED = ("received", "receive", "overdue", "approval", "approved", "contractor", "contractors", "yesterday", "tomorrow", "pending", "waiting", "awaiting",
            "answered", "unanswered", "unapproved", "deadline", "deadlines", "discipline", "disciplines", "technical", "queries", "query", "progress", "status",
            "closed", "month", "review", "clarification", "clarifications", "assigned", "progress", "number")  # fmt: skip
#: Real words that look like one of the above and are not it: never "repaired".
_NOT_SPELLED = frozenset(["reviewed", "reviews", "reviewer", "relieved", "deceived", "approve", "approver", "contract", "contracts", "contractual", "month's", "close", "closes", "answer", "clarify", "months", "resolved", "statuses"])


@dataclass(frozen=True)
class Period:
    """Whole Saudi days, both ends counted. `last` None: up to now."""

    first: date
    last: date | None
    words: str


@dataclass
class Asked:
    count: bool = False
    listing: bool = False
    kinds: tuple[str, ...] = ()
    period: Period | None = None
    received: bool = False
    statuses: tuple[str, ...] = ()
    by: str | None = None
    mine: bool = False
    #: a contractor's name or code, or a discipline code, as the rows hold it
    contractor: str | None = None
    discipline: str | None = None
    todo: bool = False
    #: one query: (kind, number) or a whole reference
    one: tuple[str, int] | None = None
    reference: str | None = None
    #: words the form has no place for
    left: tuple[str, ...] = ()
    values: list[str] = field(default_factory=list)


# ------------------------------------------------------------------------------------------------------------ reading the question


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w&]", " ", (text or "").lower().replace("&", " & ")).split())


def _spelled(text: str) -> str:
    """`text` with a misspelt word of the app's own vocabulary put right ("recieved", "contarctor")."""
    out = []
    for word in text.split():
        if len(word) >= 5 and word.isalpha() and word not in _SPELLED and word not in _NEUTRAL and word not in _ABOUT_ONE and word not in _NOT_SPELLED and word not in _MONTHS:
            near = difflib.get_close_matches(word, _SPELLED, n=1, cutoff=0.8)
            word = near[0] if near else word
        out.append(word)
    return " ".join(out)


def _month(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _day(d: int, m: int, y: int | None, today: date) -> date | None:
    """A day as written; with no year, the latest one that is not after today."""
    for year in [y] if y else [today.year, today.year - 1]:
        try:
            found = date(year, m, d)
        except ValueError:
            continue
        if y or found <= today:
            return found
    return None


def _said(first: date, last: date | None) -> str:
    if last is None:
        return f"since {_date(first)}"
    return f"on {_date(first)}" if first == last else f"from {_date(first)} to {_date(last)}"


def _date(day: date | str | None) -> str:
    if day is None:
        return "no date"
    day = date.fromisoformat(day) if isinstance(day, str) else day
    return f"{day.day} {calendar.month_abbr[day.month]} {day.year}"


def _period(text: str, today: date) -> tuple[Period | None, str]:
    """The time the question names, and the question without it. A week begins on Sunday, as the Saudi working week does."""
    week = today - timedelta(days=(today.weekday() + 1) % 7)
    month = today.replace(day=1)
    before = month - timedelta(days=1)

    def days(m) -> tuple[date, date]:
        n = int(m["n"] or 1) * {"day": 1, "week": 7, "month": 30}[m["unit"]]
        return (today + timedelta(days=1), today + timedelta(days=n)) if m["way"] == "next" else (today - timedelta(days=n - 1), today)

    def named(m) -> tuple[date, date | None] | None:
        number = _MONTHS.get(m["mon"]) or _MON[m["mon"]]
        year = int(m["y"]) if m["y"] else today.year - (1 if number > today.month else 0)
        first, last = _month(year, number)
        return (first, None) if m["how"] in ("since", "from") else (first, last)

    def dated(m) -> tuple[date, date | None] | None:
        groups = m.groupdict()
        if groups.get("iy"):
            found = _day(int(groups["id"]), int(groups["im"]), int(groups["iy"]), today)
        else:
            mon = groups.get("mon") or groups.get("mon2")
            found = _day(int(groups.get("d") or groups["d2"]), _MONTHS.get(mon) or _MON[mon], int(groups["y"]) if groups.get("y") else None, today)
        if found is None:
            return None
        return (found, None) if m["how"] in ("since", "from", "after") else (found, found)

    ways: tuple[tuple[str, Any], ...] = (
        (r"\b(?:the\s+)?day\s+before\s+yesterday\b", lambda _m: (today - timedelta(days=2),) * 2),
        (r"\byesterday(?:\s+s)?\b", lambda _m: (today - timedelta(days=1),) * 2),
        (r"\btomorrow\b", lambda _m: (today + timedelta(days=1),) * 2),
        (r"\b(?:today|so\s+far\s+today)(?:\s+s)?\b", lambda _m: (today, today)),
        (r"\b(?:in\s+|over\s+|during\s+|within\s+)?(?:the\s+)?(?P<way>last|past|next|previous|coming)\s+(?P<n>\d{1,3})\s+(?P<unit>day|week|month)s?\b", days),
        (r"\b(?:in\s+|during\s+)?(?:this|the\s+current)\s+week\b", lambda _m: (week, week + timedelta(days=6))),
        (r"\b(?:in\s+|during\s+)?(?:the\s+)?(?:last|previous|past)\s+week\b", lambda _m: (week - timedelta(days=7), week - timedelta(days=1))),
        (r"\b(?:in\s+|during\s+)?(?:the\s+)?(?:next|coming)\s+week\b", lambda _m: (week + timedelta(days=7), week + timedelta(days=13))),
        (r"\b(?:in\s+|during\s+)?(?:this|the\s+current)\s+month\b", lambda _m: _month(today.year, today.month)),
        (r"\b(?:in\s+|during\s+)?(?:the\s+)?(?:last|previous|past)\s+month\b", lambda _m: (before.replace(day=1), before)),
        (r"\b(?:in\s+|during\s+)?(?:this|the\s+current)\s+year\b", lambda _m: (date(today.year, 1, 1), date(today.year, 12, 31))),
        (r"\b(?:in\s+|during\s+)?(?:the\s+)?(?:last|previous|past)\s+year\b", lambda _m: (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31))),
        (r"\b(?:(?P<how>since|from|after|on)\s+)?(?P<iy>20\d\d)\s(?P<im>\d{1,2})\s(?P<id>\d{1,2})\b", dated),
        (rf"\b(?:(?P<how>since|from|after|on)\s+)?(?:the\s+)?(?:(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon>{_M})|(?P<mon2>{_M})\s+(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?)(?:\s+(?P<y>20\d\d))?\b", dated),
        (rf"\b(?P<how>in|during|for|since|from|of)\s+(?P<mon>{_M})(?:\s+(?P<y>20\d\d))?\b", named),
        (rf"\b(?P<how>)(?P<mon>{'|'.join(m for m in _MONTHS if m not in ('may', 'march'))})(?:\s+(?P<y>20\d\d))?\b", named),
        (r"\b(?:in|during|for)\s+(?P<y>20\d\d)\b", lambda m: (date(int(m["y"]), 1, 1), date(int(m["y"]), 12, 31))),
    )  # fmt: skip
    for pattern, make in ways:
        if m := re.search(pattern, text):
            got = make(m)
            if got is None:
                return None, text
            rest = f"{text[: m.start()]} {text[m.end() :]}"
            return Period(got[0], got[1], _said(*got)), " ".join(rest.split())
    return None, text


def _contractor_of(rows: list[dict], text: str) -> tuple[str | None, str]:
    """A contractor of the visible queries named in the question (whole name, its code, or words of one name only), and the rest."""
    names = {str(v).strip() for r in rows for v in (r.get("contractor_name"), r.get("contractor_code")) if v and str(v).strip()}
    for name in sorted(names, key=len, reverse=True):
        said = _norm(name)
        if said and (m := re.search(rf"\b{re.escape(said)}\b", text)) and said not in _NEUTRAL:
            return name, " ".join(f"{text[: m.start()]} {text[m.end() :]}".split())
    words = {name: set(_norm(name).split()) - {"&", "co", "ltd", "llc", "company", "contracting", "and", "the", "for", "of", "limited", "group"} for name in names}
    for word in text.split():
        if len(word) >= 3 and word not in _NEUTRAL and (having := [n for n, w in words.items() if word in w]) and len(having) == 1:
            rest = [w for w in text.split() if w not in set(_norm(having[0]).split())]
            return having[0], " ".join(rest)
    return None, text


def asked(question: str, rows: list[dict] | None = None, today: date | None = None) -> Asked | None:
    """What a question about the queries asks for (None: it is not one, or it asks for what a query SAYS, which the documents answer)."""
    today = today or inbox.today()
    text = _spelled(_norm(question))
    got = Asked()
    if todo := _TODO.match(text):
        if late := re.search(r"\b(?:overdue|late|due)\b", todo[0]):  # "what is overdue": that group only, not everything that waits
            got.listing, got.statuses = True, (DUE if late[0] == "due" else OVERDUE,)
            got.period = _period(text, today)[0] if late[0] == "due" else None
        else:
            got.todo = True
        return got
    if full := _FULL.search(question or ""):
        rest = set(_norm(question.replace(full.group(0), " ")).split()) - (_NEUTRAL - _WORDS_OF_A_REPLY) - _ABOUT_ONE
        got.reference = full.group(0).upper()
        return None if rest else got
    if (one := _ONE.search(text)) and len(_ONE.findall(text)) == 1:
        rest = set(f"{text[: one.start()]} {text[one.end() :]}".split()) - (_NEUTRAL - _WORDS_OF_A_REPLY) - _ABOUT_ONE
        got.one = (one["kind"].upper(), int(one["num"]))
        return None if rest else got
    if not (noun := _NOUN.search(text)):
        return None
    # "how many" must count the queries: "how many days to answer a TQ" counts days
    count = _COUNT.search(text)
    got.count = bool(count) and noun.start() >= count.end() and not (set(text[count.end() : noun.start()].split()) & _OTHER_THINGS)
    if count and not got.count and noun.start() > count.end():
        return None
    got.listing = (bool(_LIST.search(text)) and not got.count) or bool(re.search(r"\b(?:list|names?|show)\b", text))
    got.kinds = tuple(k for k in KINDS if any(m.lastgroup == k for m in _NOUN.finditer(text)))
    text = _NOUN.sub(" ", _COUNT.sub(" ", text))
    if m := _BY.search(text):
        got.by = {"c": "contractor", "s": "status", "d": "discipline", "m": "month", "k": "kind", "t": "kind"}[m[1][0]]
        text = _BY.sub(" ", text)
    if _MINE.search(text):
        got.mine, text = True, _MINE.sub(" ", text)
    if rows:  # before the times and statuses: a contractor's name may hold such a word
        got.contractor, text = _contractor_of(rows, text)
    got.period, text = _period(text, today)
    got.received = bool(_RECEIVED.search(text))
    # "new" with no time names no group of queries: it is left over, and said back as not understood
    text = _RECEIVED.sub(lambda m: m[0] if m[0] == "new" and got.period is None else " ", text)
    found = []
    for pattern, status in _STATUS:
        if pattern.search(text):
            found.append(status)
            text = pattern.sub(" ", text)
    got.statuses = tuple(dict.fromkeys(found))
    rest = [w for w in _LIST.sub(" ", text).split() if w not in _NEUTRAL and w not in ("list", "names", "name", "show")]
    if rows and rest:
        codes = {str(r["discipline_code"]).lower(): r["discipline_code"] for r in rows if r.get("discipline_code")}
        if (hit := [w for w in rest if w in codes]) and len(hit) == 1:
            got.discipline, rest = codes[hit[0]], [w for w in rest if w not in (hit[0], "discipline")]
    got.left = tuple(rest)
    if not (got.count or got.listing or got.by):  # "TQs received since 1 December": the words of a list, without "show"
        got.listing = not rest and bool(got.period or got.statuses)
        if not got.listing:
            return None
    if rest and not (got.count and not set(rest) & _DOCUMENT_WORDS):
        return None  # it asks what the queries or the papers say: the documents answer it
    if not got.count and not (got.period or got.statuses or got.by or got.mine or got.contractor or got.discipline or got.received
                              or re.search(r"\b(?:list|show|which|do we have|are there)\b", _norm(question))):  # fmt: skip
        return None  # "what is a TQ"
    return got


#: Things a "how many" may count that are not the queries, though a query is named after them.
_OTHER_THINGS = frozenset(["days", "day", "hours", "weeks", "documents", "document", "papers", "standards", "contracts", "reviews", "comments", "pages", "clauses", "questions", "times", "people", "files", "attachments", "words", "does", "in", "per"])
#: Words that say the question is about the content of papers.
_DOCUMENT_WORDS = frozenset(
    ["contract", "contracts", "document", "documents", "standard", "standards", "specification", "specifications", "clause", "clauses", "schedule", "allow", "allows", "allowed", "say", "says", "said", "mention", "mentions", "state", "states", "require", "requires", "review", "reviews", "datasheet", "datasheets", "drawing", "drawings", "page", "pages", "paper", "papers", "procedure", "procedures"]
)


# ------------------------------------------------------------------------------------------------------------------- the answer


@dataclass
class _Row:
    row: dict
    line: dict
    #: the day its FIRST e-mail came (Saudi)
    came: date | None
    #: only papers of the library stand behind it: its day is the day the app opened it
    loaded: bool

    @property
    def status(self) -> str:
        return self.line["status"]

    @property
    def owed(self) -> bool:
        return self.status not in inbox.DONE


def _rows(user_id: str | None, is_admin: bool, readable: frozenset[str] | None) -> list[_Row]:
    from . import technical_queries

    rows = technical_queries.list_queries(user_id, is_admin, False)
    conn = connect()
    lines = inbox.describe(conn, rows, readable)
    mailed = {r[0] for r in conn.execute("SELECT DISTINCT query_id FROM query_messages WHERE is_inbound=1 AND provider<>'library'")}
    return [_Row(r, lines[r["id"]], inbox.saudi_day(lines[r["id"]]["received_at"]), r["id"] not in mailed) for r in rows]


def _in(day: date | None, period: Period) -> bool:
    return day is not None and day >= period.first and (period.last is None or day <= period.last)


def _has(status: str, r: _Row) -> bool:
    left = r.line["days_left"]
    if status == OPEN:
        return r.owed
    if status == OVERDUE:
        return left is not None and left < 0
    if status == DUE:
        return left is not None
    if status == UNDATED:
        return r.owed and left is None
    if status == CONFIRM:
        return r.owed and r.line["deadline_state"] == "uncertain"
    return r.status == status


def _event_days(status: str) -> dict[str, set[date]]:
    """{query id: the Saudi days it was approved / sent / closed}, from the record of each step."""
    sql = {
        inbox.APPROVED: "SELECT query_id, created_at FROM query_decisions WHERE decision='approve'",
        inbox.SENT: "SELECT query_id, created_at FROM query_sends WHERE state='sent' AND is_test=0",
        inbox.CLOSED: "SELECT id, resolved_at FROM technical_queries WHERE resolved_at IS NOT NULL",
    }[status]
    out: dict[str, set[date]] = {}
    for query_id, at in connect().execute(sql):
        if day := inbox.saudi_day(at):
            out.setdefault(query_id, set()).add(day)
    return out


def _n(count: int, kinds: tuple[str, ...]) -> str:
    one, many = (kinds[0], f"{kinds[0]}s") if len(kinds) == 1 else ("technical query", "technical queries")
    return f"{count} {one if count == 1 else many}"


def _by_kind(rows: list[_Row], kinds: tuple[str, ...]) -> str:
    """ " (12 TQs, 3 CFCs)" when more than one kind can be in the count."""
    if len(kinds) == 1 or not rows:
        return ""
    counts = Counter(str(r.row.get("ref_type") or "").upper() for r in rows)
    parts = [f"{counts[k]} {k}{'' if counts[k] == 1 else 's'}" for k in KINDS if counts[k] or k in kinds]
    other = len(rows) - sum(counts[k] for k in KINDS)
    return f" ({', '.join([*parts, *([f'{other} with no query number'] if other else [])])})"


def _title(r: _Row) -> str:
    from .technical_query_subject import parse

    return str(r.row.get("title_short") or (parse(r.row["subject"]) or {}).get("title") or r.row["subject"] or "").strip()


def _ref(r: _Row) -> str:
    from .technical_query_subject import display_number

    return display_number(r.row) or "No query number"


def _when(r: _Row) -> str:
    line = r.line
    if not r.owed:
        return ""
    if line["days_left"] is not None:
        left = line["days_left"]
        how = f"{-left} day{'' if left == -1 else 's'} overdue" if left < 0 else "due today" if left == 0 else f"{left} day{'' if left == 1 else 's'} left"
        return f"{how} ({_date(line['deadline'])})"
    if line["deadline_state"] == "uncertain":
        return f"deadline to confirm{' (' + _date(line['deadline']) + '?)' if line['deadline'] else ''}"
    return "the form is being read" if line["deadline_state"] == "reading" else "no deadline known"


def _record(r: _Row) -> dict[str, Any]:
    return {"id": r.row["id"], "ref": _ref(r), "title": _title(r), "received": _date(r.came) if r.came else None, "status": r.status,
            "deadline": _when(r) or None, "late": (r.line["days_left"] or 0) < 0, "next_action": r.line["next_action"]}  # fmt: skip


def _line(one: dict[str, Any]) -> str:
    return " · ".join(p for p in (f"**{one['ref']}**", one["title"], one["status"], one["deadline"]) if p)


def _result(question: str, lines: list[str], named: list[_Row] = (), *, view: str | None = None, view_count: int | None = None) -> dict:
    """`answer`: the whole reply as text (what a copy or a report holds). `query_records`: the same queries for the screen's links."""
    shown = [_record(r) for r in list(named)[:SHOWN]]
    more = len(named) - len(shown)
    body = [*(f"- {_line(one)}" for one in shown), *([f"- and {more} more on {PAGE}"] if more else [])]
    text = "\n".join(lines) + ("\n\n" + "\n".join(body) if body else "")
    return {
        "question": question, "retrieval_mode": "metadata", "reranked": False, "timings": {}, "candidates_considered": 0,
        "answer_type": "metadata", "answer": text, "reason": REASON, "input_kind": "records_question", "examples": [], "passages": [],
        "seconds": 0.0, "query_records": {"summary": "\n".join(lines), "rows": shown, "more": more, "view": view, "view_count": view_count},
    }  # fmt: skip


def _boundary(is_admin: bool) -> str:
    return "Counted over every query in the app." if is_admin else "Counted over the queries you may see: your own and those assigned to you."


def answer(question: str, *, user_id: str | None = None, is_admin: bool = False, readable: frozenset[str] | None = None) -> dict | None:
    """The chat answer to a question about the technical queries themselves (None: not one). `readable`: the files the person may open,
    their query attachments included; a deadline from any other file is not told."""
    from . import technical_queries

    text = _spelled(_norm(question))
    if not (_NOUN.search(text) or _ONE.search(text) or _TODO.match(text) or _FULL.search(question or "")):
        return None  # no database read for a question that is not about the queries
    today = inbox.today()
    if not technical_queries.enabled():
        return None
    plain = asked(question, None, today)
    if plain is None:
        return None
    rows = _rows(user_id, is_admin, readable)
    got = asked(question, [r.row for r in rows], today) or plain
    if got.todo:
        return _todo(question, rows, is_admin)
    if got.one or got.reference:
        return _one(question, got, rows)
    return _counted(question, got, rows, user_id, is_admin, today)


def _soonest(r: _Row) -> tuple:
    left = r.line["days_left"]
    return (left is None, left or 0, r.came or date.max, r.row["id"])


def _todo(question: str, rows: list[_Row], is_admin: bool) -> dict:
    late = sorted((r for r in rows if _has(OVERDUE, r)), key=_soonest)
    waiting = sorted((r for r in rows if r.status == inbox.AWAITING), key=_soonest)
    today = [r for r in rows if r.line["days_left"] == 0]
    person = [r for r in rows if r.status not in (*inbox.DONE, inbox.AWAITING) and not r.line["next_action"].startswith("Wait")]
    first = list({r.row["id"]: r for r in [*late, *today, *waiting, *person]}.values())
    if not first:
        return _result(question, ["Nothing among the technical queries needs you now.", _boundary(is_admin)])
    parts = [(len(late), "overdue"), (len(today), "due today"), (len(waiting), "awaiting approval"), (len(person), "to finish or check")]
    said = ", ".join(f"{n} {words}" for n, words in parts if n)
    lines = [f"{_n(len(first), ())} need{'s' if len(first) == 1 else ''} a person: {said}. The most urgent come first."]
    if sum(n for n, _ in parts) > len(first):
        lines.append("One query can be in more than one of these groups.")
    lines.append(f"This covers the technical queries only, not reviews. {_boundary(is_admin)}")
    return _result(question, lines, first, view="waiting" if waiting else None, view_count=len(waiting) if waiting else None)


def _one(question: str, got: Asked, rows: list[_Row]) -> dict:
    from .technical_query_subject import parse

    if got.reference:
        key = (parse(got.reference) or {}).get("reference")
        found = [r for r in rows if str(r.row.get("ref_key") or "").upper() == key]
        name = got.reference
    else:
        kind, number = got.one
        found = [r for r in rows if str(r.row.get("ref_type") or "").upper() == kind and str(r.row.get("ref_number") or "").isdigit() and int(r.row["ref_number"]) == number]
        name = f"{kind}-{number}"
    if not found:
        return _result(question, [f"There is no {name} among the queries you may see."])
    if len(found) > 1:
        return _result(question, [f"{len(found)} queries have the number {name}, from different projects or contractors:"], found)
    r = found[0]
    line = r.line
    came = f"The app opened it from a library paper on {_date(r.came)}." if r.loaded else f"It came on {_date(r.came)}." if r.came else "The day it came is not recorded."
    if line["follow_up_at"]:
        came += f" The latest follow-up came on {_date(inbox.saudi_day(line['follow_up_at']))}."
    lines = [f"{name} is **{r.status.lower()}**. {came}"]
    if r.owed:
        note = f" {line['deadline_note'].rstrip('.')}." if line["deadline_note"] else ""
        lines.append(f"Deadline: {_when(r)}.{note}")
    lines.append(f"Next step: {line['next_action']}.")
    return _result(question, lines, found)


def _counted(question: str, got: Asked, every: list[_Row], user_id: str | None, is_admin: bool, today: date) -> dict:
    kinds = got.kinds
    rows = [r for r in every if not kinds or str(r.row.get("ref_type") or "").upper() in kinds]
    if got.left:
        return _result(question, [
            f"I could not work out this part of your question: \u201c{' '.join(got.left)}\u201d, so I give no number for it.",
            f"In all there are {_n(len(rows), kinds)}{_by_kind(rows, kinds)}. {_boundary(is_admin)}",
            "I can count them by date received, deadline, status, contractor and discipline.",
        ])  # fmt: skip
    where: list[str] = []
    if got.mine:
        rows = [r for r in rows if user_id and r.row.get("assignee_user_id") == user_id]
        where.append("assigned to you")
    if got.contractor:
        rows = [r for r in rows if got.contractor in (r.row.get("contractor_name"), r.row.get("contractor_code"))]
        where.append(f"from {got.contractor}")
    if got.discipline:
        rows = [r for r in rows if r.row.get("discipline_code") == got.discipline]
        where.append(f"of discipline {got.discipline}")
    scoped = rows  # before any time or status: what the notes below are said of
    notes: list[str] = []
    statuses = [s for s in got.statuses if s != DUE] if len(got.statuses) > 1 and OVERDUE in got.statuses else list(got.statuses)
    period, event = got.period, None
    if period and DUE in statuses:
        late = sum(1 for r in rows if _has(OVERDUE, r))
        rows = [r for r in rows if r.line["deadline"] and r.line["days_left"] is not None and _in(date.fromisoformat(r.line["deadline"]), period) and (r.line["days_left"] >= 0 or period.last is None or period.last < today)]
        where.append(f"due {period.words}" + (" and not overdue yet" if period.first < today <= (period.last or today) else ""))
        if late and (period.last is None or period.last >= today):
            notes.append(f"{late} more {'is' if late == 1 else 'are'} already overdue.")
        statuses.remove(DUE)
    # what has happened ends today: "this month" is said as "since 1 Dec", never "to 31 Dec"
    past = _said(period.first, None if period.last and period.last > today >= period.first and period.first != period.last else period.last) if period else ""
    if period and DUE in got.statuses:
        pass
    elif period and not got.received and len(statuses) == 1 and statuses[0] in _EVENTS:
        event = statuses.pop()
        happened = _event_days(event)
        rows = [r for r in rows if any(_in(d, period) for d in happened.get(r.row["id"], ()))]
        where.append(f"{_EVENTS[event]} {past}")
        notes.append("Counted by the day it was done, not the day the query came.")
    elif period and statuses == [OVERDUE] and period.first == period.last == today:
        pass  # "overdue today": the days are today's already
    elif period:
        rows = [r for r in rows if _in(r.came, period)]
        where.append(f"received {past}")
        older = [r for r in scoped if r not in rows and r.line["follow_up_at"] and _in(inbox.saudi_day(r.line["follow_up_at"]), period)]
        if older and not statuses:
            notes.append(f"{len(older)} older {'one' if len(older) == 1 else 'ones'} also had a new e-mail in that time.")
        if loaded := sum(1 for r in rows if r.loaded):
            notes.append(f"{loaded} of these {'was' if loaded == 1 else 'were'} opened by the app from a library paper, not an e-mail, so {'its' if loaded == 1 else 'their'} date is the day the app opened {'it' if loaded == 1 else 'them'}.")
        if undated := sum(1 for r in scoped if r.came is None):
            notes.append(f"{undated} {'has' if undated == 1 else 'have'} no readable date and {'is' if undated == 1 else 'are'} not counted.")
    if len(statuses) > 1:  # "approved or sent", "open and overdue": every one asked must hold when one is a group, any when they are statuses
        plain = [s for s in statuses if s in _SAID and s not in (OPEN, OVERDUE, UNDATED, CONFIRM, DUE)]
        groups = [s for s in statuses if s not in plain]
        rows = [r for r in rows if (not plain or any(_has(s, r) for s in plain)) and all(_has(s, r) for s in groups)]
        where.append(" and ".join(p for p in (" or ".join(_SAID[s] for s in plain), " and ".join(_SAID.get(s, "with a deadline") for s in groups)) if p))
    elif statuses:
        rows = [r for r in rows if _has(statuses[0], r)]
        where.append(_SAID.get(statuses[0], "with a deadline"))
    if set(statuses) & {OVERDUE, DUE} or "due" in " ".join(where):
        unknown = sum(1 for r in scoped if _has(UNDATED, r))
        if unknown and UNDATED not in statuses:
            notes.append(f"{unknown} open {'one has' if unknown == 1 else 'ones have'} no confirmed deadline, so {'it is' if unknown == 1 else 'they are'} not in this count.")
    if inbox.SENT in (*statuses, event) and (ready := sum(1 for r in scoped if r.status == inbox.APPROVED)):
        notes.append(f"{ready} more {'is' if ready == 1 else 'are'} approved and not sent yet.")
    if (got.contractor or got.by == "contractor") and (
        nameless := sum(1 for r in every if not r.row.get("contractor_name") and r.row.get("contractor_code") != got.contractor and (not kinds or str(r.row.get("ref_type") or "").upper() in kinds))
    ):
        notes.append(f"{nameless} {'query has' if nameless == 1 else 'queries have'} no contractor name recorded{', so it may be missing here' if got.contractor and nameless == 1 else ', so some may be missing here' if got.contractor else ' (its number may give a code)' if nameless == 1 else ' (their numbers may give a code)'}.")
    lines = [f"**{_n(len(rows), kinds)}** {', '.join(where) or 'in all'}{_by_kind(rows, kinds)}."]
    if got.by:
        lines += _table(rows, got.by)
    elif not where:
        counts = Counter(r.status for r in rows)
        if rows:
            lines.append("By status: " + ", ".join(f"{n} {s.lower()}" for s, n in counts.most_common()) + ".")
    lines += [*notes, _boundary(is_admin)]
    order = _soonest if set(got.statuses) & {OVERDUE, DUE, OPEN, inbox.AWAITING, UNDATED, CONFIRM} else lambda r: (-(r.came or date.min).toordinal(), r.row["id"])
    named = sorted(rows, key=order) if got.listing or (where and len(rows) <= FEW and not got.by) else []
    view, view_count = _view(got, statuses, every, today)
    return _result(question, lines, named, view=view, view_count=view_count)


def _table(rows: list[_Row], by: str) -> list[str]:
    def key(r: _Row) -> str:
        if by == "contractor":
            return r.row.get("contractor_name") or r.row.get("contractor_code") or "Not recorded"
        if by == "discipline":
            return r.row.get("discipline_code") or "Not recorded"
        if by == "status":
            return r.status
        if by == "month":
            return f"{r.came:%Y-%m}" if r.came else "No date"
        return r.row.get("ref_type") or "No query number"

    counts = Counter(key(r) for r in rows)
    ordered = sorted(counts.items(), reverse=True) if by == "month" else counts.most_common()
    said = {k: f"{calendar.month_name[int(k[5:])]} {k[:4]}" if by == "month" and k[:2] == "20" else k for k in counts}
    return [f"- {said[k]}: {n}" for k, n in ordered]


def _view(got: Asked, statuses: list[str], every: list[_Row], today: date) -> tuple[str | None, int | None]:
    """The page's own filter nearest to the question and how many queries IT holds, every kind together (never this answer's number)."""
    day = {r.row["id"]: date.fromisoformat(r.line["day"]) for r in every if r.line["day"]}
    if len(statuses) == 1 and statuses[0] in _VIEW:
        status = statuses[0]
        return _VIEW[status], sum(1 for r in every if _has(status, r))
    if got.period and not statuses and DUE not in got.statuses and got.period.first == got.period.last:
        for view, on in (("today", today), ("yesterday", today - timedelta(days=1))):
            if got.period.first == on:
                return view, sum(1 for d in day.values() if d == on)
    return None, None
