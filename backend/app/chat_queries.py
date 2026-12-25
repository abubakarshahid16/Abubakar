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
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from . import management_words
from . import technical_query_inbox as inbox
from .chat_query_reader import Reader
from .db import connect

REASON = "counted from the app's own records of the queries"
KINDS = ("TQ", "CFC", "IQ")
#: The most queries an answer names; the rest are counted, said and found on the page.
SHOWN = 15
#: A "how many" with a filter names its queries too when they are this few.
FEW = 8
PAGE = "the Technical Queries and CFCs page"

OPEN, OVERDUE, DUE, UNDATED, CONFIRM, UNAPPROVED = "open", "overdue", "due", "undated", "confirm", "unapproved"
#: The words of a status, as a person says them -> the inbox's status or one of the six groups above.
_STATUS_WORDS: tuple[tuple[str, str], ...] = (
    (r"approved\s+(?:but|and)\s+(?:is\s+|are\s+)?not\s+(?:yet\s+)?(?:been\s+)?sent(?:\s+yet)?|(?:ready\s+)?to\s+(?:be\s+)?sen[dt]", inbox.APPROVED),
    (r"(?:awaiting|waiting(?:\s+for)?|waits?\s+for|needs?|needing|pending|ready\s+for|for)\s+(?:my\s+|our\s+|an?\s+|the\s+|your\s+|engineers?\s+)?(?:approval|review|approving|approve)"
     r"|(?:awaiting\s+|waiting\s+)?(?:with\s+(?:a\s+)?repl(?:y|ies)\s+)?(?:for|needs?|needing)\s+(?:an?\s+|the\s+|our\s+)?engineers?\s+to\s+(?:check|review|approve)"
     r"|(?:awaiting|waiting(?:\s+(?:for|on|with))?|waits?\s+(?:for|on)|needs?|needing|pending\s+with)\s+(?:an?\s+|the\s+|our\s+)?engineers?(?:\s+(?:check(?:ing)?|review|approval))?|(?:for|with)\s+(?:an?\s+|the\s+|our\s+)?engineers?(?:\s+(?:check(?:ing)?|review|approval))?$"
     r"|(?:not|never)\s+(?:yet\s+)?(?:been\s+)?checked(?:\s+by\s+(?:an?\s+|the\s+|our\s+)?engineers?)?(?:\s+yet)?"
     r"|to\s+be\s+approved|(?:left\s+|need\s+|have\s+)?to\s+approve", inbox.AWAITING),
    (r"(?:not|isn t|aren t|haven t|hasn t|weren t|wasn t|never)\s+(?:yet\s+)?(?:been\s+)?approved(?:\s+yet)?|unapproved", UNAPPROVED),
    (r"(?:not|isn t|aren t|haven t|hasn t|weren t|wasn t|never)\s+(?:yet\s+)?(?:been\s+)?(?:answered|replied|closed|sent|finished|completed)(?:\s+yet)?|(?:we|you)\s+(?:didn\s+t|haven\s+t|did\s+not|have\s+not)\s+(?:yet\s+)?(?:answer(?:ed)?|repl(?:y|ied)(?:\s+to)?)(?:\s+yet)?|unanswered|unclosed|(?:left|remaining|remain)$|(?:awaiting|waiting(?:\s+for)?)\s+(?:an?\s+|our\s+|the\s+)?(?:reply|answer|response)|(?:have\s+|need\s+|still\s+|left\s+)*to\s+(?:be\s+)?(?:answer(?:ed)?|repl(?:y|ied)|respond(?:ed)?)(?:\s+to)?|outstanding|pending|still\s+open|open|opened|owed", OPEN),
    (r"(?:no|without(?:\s+(?:a|any))?|missing(?:\s+a)?)\s+(?:deadline|due\s+date|response\s+date)s?|undated", UNDATED),
    (r"waiting", inbox.AWAITING),
    (r"deadlines?\s+(?:to\s+(?:be\s+)?confirm(?:ed)?|not\s+clear|unclear|to\s+check)|unclear\s+deadlines?", CONFIRM),
    (r"over\s?due|late|delayed|past\s+(?:their\s+|the\s+)?(?:due(?:\s+date)?|deadline)|missed\s+(?:their\s+|the\s+)?deadlines?", OVERDUE),
    (r"approved|(?:we|you)\s+approve", inbox.APPROVED),
    (r"sent|answered|replied(?:\s+to)?|issued|(?:we|you)\s+(?:send|answer|reply(?:\s+to)?|issue)", inbox.SENT),
    (r"closed|resolved|(?:we|you)\s+(?:close|resolve)", inbox.CLOSED),
    (r"(?:(?:with|have|has)\s+)?(?:an?\s+|the\s+)?repl(?:y|ies)\s+(?:is\s+|are\s+)?(?:already\s+)?on\s+record", inbox.ON_RECORD),
    (r"failed|stopped", inbox.FAILED),
    (r"drafts?|drafted", inbox.DRAFT),
    (r"in\s+progress|being\s+(?:written|prepared|drafted|worked\s+on)", inbox.IN_PROGRESS),
    (r"due|(?:with|have|has)\s+(?:an?\s+|any\s+)?(?:deadline|due\s+date)s?", DUE),
)  # fmt: skip
_STATUS = tuple((re.compile(rf"\b(?:{words})\b"), status) for words, status in _STATUS_WORDS)
#: The page's own filter that holds a status (`?show=`), when it has one.
_VIEW = {OVERDUE: "overdue", inbox.AWAITING: "waiting", inbox.APPROVED: "approved", inbox.SENT: "sent", inbox.CLOSED: "closed",
         inbox.FAILED: "stopped", inbox.ON_RECORD: "record", inbox.DRAFT: "draft", inbox.IN_PROGRESS: "progress", CONFIRM: "confirm"}  # fmt: skip
_SAID = {OPEN: "still open", UNAPPROVED: "still open and not approved yet", OVERDUE: "overdue", UNDATED: "open with no deadline known", CONFIRM: "with a deadline to confirm",
         inbox.AWAITING: "with a reply for an engineer to check", inbox.APPROVED: "approved, with no sending recorded", inbox.SENT: "with our reply sent", inbox.CLOSED: "closed",
         inbox.FAILED: "stopped with a fault", inbox.ON_RECORD: "with a reply on record that the app did not send", inbox.DRAFT: "in draft", inbox.IN_PROGRESS: "in progress"}  # fmt: skip


def _status_words(status: str) -> str:
    """A status as the page says it: "Awaiting approval" was read as the reader's own approval; an engineer checks the reply."""
    return "For an engineer to check" if status == inbox.AWAITING else status


#: The statuses that are an EVENT when a time is asked with them ("approved this week"): counted by the day it happened.
_EVENTS = {inbox.APPROVED: "approved", inbox.SENT: "with our reply sent", inbox.CLOSED: "closed"}
#: A query has one of these at a time.
_PLAIN_STATUS = frozenset([inbox.ON_RECORD, inbox.AWAITING, inbox.APPROVED, inbox.SENT, inbox.CLOSED, inbox.FAILED, inbox.DRAFT, inbox.IN_PROGRESS])
#: The statuses that are true NOW and have no day of their own: "open today" is what is open, and "open last week" cannot be told.
_NOW = frozenset([OPEN, OVERDUE, UNDATED, CONFIRM, UNAPPROVED, inbox.AWAITING, inbox.FAILED, inbox.DRAFT, inbox.IN_PROGRESS, inbox.ON_RECORD])

_NOUN = re.compile(
    r"\b(?:(?P<TQ>tqs?|technical\s+quer(?:y|ies))|(?P<CFC>cfcs?|conflict\s+finding\s+clarifications?)|(?P<IQ>iqs?)|(?P<ANY>quer(?:y|ies)))\b"
)
#: "TQs and CFCs", "tq or cfc": one named thing.
_NOUNS = re.compile("(?:{0})(?:\\s+(?:and|or|&)\\s+(?:{0}))*".format(re.sub(r"\?P<[A-Z]+>", "?:", _NOUN.pattern)))
_ONE = re.compile(r"\b(?P<kind>tq|cfc|iq)\s*(?:no|number|nr)?\s*0*(?P<num>\d{1,9})\b(?!\s+(?:days?|weeks?|months?|hours?)\b)")
#: The same questions in other words, put into the words read below.
_REWORDED = (
    # "tqs r open", "tq n cfc": one letter for a word, read only beside the queries' own words
    (re.compile(r"\b(tqs?|cfcs?|iqs?|queries|which|what|how|they|that|replies|who)\s+r\b"), r"\1 are"),
    (re.compile(r"\b(tqs?|cfcs?|iqs?|queries)\s+(?:n|nd|adn|an)\s+(?=(?:tqs?|cfcs?|iqs?)\b)"), r"\1 and "),
    (re.compile(r"\b(tqs?)\s+(?=cfcs?\b)|\b(cfcs?)\s+(?=tqs?\b)"), lambda m: f"{m[1] or m[2]} and "),
    (re.compile(r"^((?:(?:any|show|me|the|our|list|all|please|give)\s+)*new\s+(?:tqs?|cfcs?|iqs?|queries)(?:\s+(?:and|or)\s+(?:tqs?|cfcs?|iqs?))?)$"), r"\1 this week"),  # the answer names the days
    (re.compile(r"\b(?P<kind>tqs?|cfcs?|iqs?|quer(?:y|ies)|questions?)\s+(?:is|are)\s+(?:the\s+)?(?P<which>oldest|newest|latest|earliest)$"), r"\g<which> \g<kind>"),
    (re.compile(r"\breplies\s+(?=(?:(?:are\s+)?waiting|wait|need|awaiting|for)\s+(?:for\s+)?(?:an?\s+|the\s+|our\s+)?engineers?\b)"), "queries "),
    (re.compile(r"\breplies\s+(?=(?:(?:is|are)\s+)?(?:approved|ready\s+to\s+(?:be\s+)?sen[dt]|waiting|awaiting|pending|overdue|late|due)\b)"), "queries "),
    (re.compile(r"\b(?:replies|answers|responses)\s+(?=(?:have|did|had)\s+(?:we|you)\s+(?:sen[dt]|approved?|issued?)\b|(?:were|was|did|have|has)\s+(?:been\s+)?(?:sent|approved|issued)\b)"), "queries "),
    (re.compile(r"\b(which\s+(?:contractor|discipline)s?)\s+(?:asks?|asked|raises?|sends?)\s+(?:us\s+)?((?:the\s+)?(?:most|maximum|highest|more))\b(?:\s+(?:questions?|requests?|queries))?"), r"\1 has \2 queries"),
    (re.compile(r"\b(?:did|have|has)\s+we\s+(?:already\s+)?(?:answer(?:ed)?|repl(?:y|ied)\s+to|responded\s+to)\s+(?=(?:tq|cfc|iq)\s*\d|this\b|it\b)"), "answered "),
    (re.compile(r"\b(?:did|has|have)\s+(?:the\s+|any\s+)?contractors?\s+(?:sen[dt]|raised?)\s+(?:to\s+)?(?:us\s+)?(?:anything|something)\b"), "what came"),
    (re.compile(r"\b(?:the\s+)?contractors?\s+(?:s\s+)?questions?\b(?=\s+(?:(?:is|are|which|that)\s+)*(?:late|overdue|due|open|pending|waiting|awaiting)\b)"), "queries"),
    (re.compile(r"\b(?:the\s+)?(?:contractors?(?:\s+s)?|contractor's|contractors')\s+questions\b"), "queries"),
    (re.compile(r"\bquestions?\s+(?=(?:(?:is|are)\s+)?(?:late|overdue|awaiting|waiting\s+for\s+approval)\b)"), "queries "),
    (re.compile(r"^(?=(?:contractor|discipline|status|month)\s+wise(?:\s+(?:count|list|total))?$)"), "queries "),
    (re.compile(r"^how\s+old\s+(?:is|are)\s+(?=(?:the\s+|our\s+)?(?:oldest|latest|newest|last)\b)"), "show "),
)
#: The labels of a form's own sign-off table, and the bars of a table read as text: a line holding one can be people's names, not what the query is about.
_BY_WHOM = r"\b(?:prepared|checked|reviewed|approved|issued|submitted|raised|requested|signed|originated)\s+by\b"
_SIGN_OFF = re.compile(
    rf"{_BY_WHOM}\s*:|{_BY_WHOM}.*{_BY_WHOM}|\b(?:signature|initials|designation|originator|initiator|job\s+title)\b"
    r"|\|\s*\||\b(?:name|position|attention|attn|to|from|cc)\s*:|(?-i:\b(?:Mr|Mrs|Ms|Eng|Engr)\.?\s+[A-Z][a-z])", re.IGNORECASE
)
_PAGE_OF = re.compile(r"^\W*page\s+\d+\s+(?:of|/)\s+\d+\W*", re.IGNORECASE)
_FULL = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z0-9._]+-){1,5}(?:TQ|CFC|IQ)(?:-[A-Za-z])?-\d{1,9}(?!\d)", re.IGNORECASE)
_COUNT = re.compile(r"\b(?:how\s+many|(?:number|no|nos)\s+of|count(?:\s+of)?|total(?:\s+number)?(?:\s+of)?|how\s+much)\b")
_LIST = re.compile(r"\b(?:which|what|list|show(?:\s+(?:me|us))?|give(?:\s+(?:me|us))?|tell(?:\s+(?:me|us))?|are\s+there|is\s+there|do\s+we\s+have|any)\b")
_RECEIVED = re.compile(r"\b(?:received?|receiving|got|get|came(?:\s+in)?|come(?:\s+in)?|arrived?|incoming|new|sent\s+(?:to\s+)?us)\b")
_BY = re.compile(r"\b(?:by|per|for\s+each|from\s+each|each|every)\s+(contractors?|status(?:es)?|disciplines?|months?|kinds?|types?)\b|\b(contractor|status|discipline|month|kind|type)\s+wise\b")
_MINE = re.compile(r"\b(?:assigned\s+to\s+me|on\s+my\s+(?:desk|name)|my\s+own|mine)\b")
#: "What needs me", with no query named: the person's own to-do list among the queries.
_TODO = re.compile(
    r"^(?:(?:so|ok|please|hi|hello)\s+)*(?:what|which|anything|something|is\s+there\s+anything|show\s+me\s+what|list\s+what|tell\s+me\s+what|do\s+i\s+have\s+anything)"
    r"(?:\s+(?:is|are|s|do|does|should|must|can|to|i|we|have|has|else|items?|things?|replies|that))*"
    r"\s+(?:needs?\s+(?:me|us|my\s+attention|my\s+(?:approval|review)|attention|approval|approving)|(?:waiting|pending)\s+(?:for\s+(?:me|us|my\s+approval|approval)|(?:on|with)\s+(?:me|us))"
    r"|awaiting\s+(?:my\s+)?approval|to\s+approve|overdue|late|due|urgent)"
    r"(?:\s+(?:today|tomorrow|next\s+week|this\s+month|now|first|next|this\s+week|please|right|at|the|moment))*$"
    r"|^(?:which|what)\s+replies\s+(?:(?:must|should|does|do|has|can)\s+(?:(?:an|the|our)\s+)?engineers?\s+(?:(?:need|have)\s+to\s+)?|(?:are\s+)?(?:waiting\s+)?for\s+(?:an|the|our)\s+engineers?\s+to\s+)check(?:\s+(?:today|now|first))*$"
    r"|^(?:(?:so|ok|please|hi|hello)\s+)*what\s+(?:should|must|shall|do|can)\s+(?:i|we)\s+(?:(?:need|have)\s+to\s+)?do\s+(?:first|today|this\s+morning)(?:\s+(?:today|first|now|this\s+morning|please))*$"
)
#: Words that narrow nothing, wherever they stand. A word that can carry a condition (until, by, or, not, they, i, reply, today ...) is never
#: here: it is read where its part is known (`_period`, `_STATUS_WORDS`, `_PLAIN`) and otherwise said back as not understood.
_NEUTRAL = frozenset(
    ["a", "an", "are", "at", "all", "any", "be", "been", "being", "can", "could", "did", "do", "does", "ever", "for", "from", "give", "had", "has", "have", "how", "in", "is", "it", "its", "kindly", "let", "list", "many", "now", "of", "on", "our", "ours", "overall", "please", "right", "show", "so", "tell", "that", "the", "there", "this", "total", "was", "we", "were", "what", "when", "where", "which", "will", "with", "would", "you", "your", "app", "system", "assistant", "currently", "altogether", "number", "numbers", "count", "still", "already", "also", "just", "s", "exist", "exists", "moment", "hello", "hi", "hey", "yet", "pls", "plz"]
)  # fmt: skip
#: Whole turns of speech that narrow nothing, taken out before the words are weighed.
_PLAIN = re.compile(
    r"\b(?:as\s+of\s+(?:now|today)|(?:until|till|upto|up\s+to|to)\s+(?:now|date|today)|so\s+far|by\s+now"
    r"|i\s+(?:want|need|would\s+like|like)\s+to\s+(?:know|see)|let\s+me\s+know|do\s+i\s+have|i\s+have|(?<=did\s)i(?=\s+(?:receive|get)\b)|(?:can|may|could)\s+i\s+(?:see|have))\b"
)
#: Words that join or turn a condition round: left over beside a known filter, the question is about the records and is not understood.
_JOINING = frozenset(["these", "those", "and", "or", "not", "but", "by", "to", "i", "me", "my", "they", "them", "their", "until", "till", "up", "before", "after", "between", "except", "excluding", "without", "no", "us", "with", "than", "more", "less", "nor", "neither", "today", "only", "either", "both"])
#: Words a question about ONE query's standing may hold beside its number.
_ABOUT_ONE = frozenset(
    ["status", "state", "stand", "stands", "standing", "received", "receive", "when", "came", "come", "arrive", "arrived", "deadline", "due", "date", "approved", "sent", "closed", "overdue", "late", "about", "subject", "title", "happened", "happening", "update", "latest", "progress", "next", "step", "action", "ready", "answered", "done", "open", "find", "see", "waiting", "left", "days", "today", "me", "i", "my", "far", "get", "got", "who"]
)
#: The query's kinds of work where WE are the ones who send, and the verbs whose doer matters.
_OURS = re.compile(r"\b(?:we|you|our)\b|\bsent\s+to\b")
_DONE_BY = re.compile(r"\b(?:approved?|closed?|resolved?|answered|replied|received)\b")
#: "What is the answer to TQ-9001" asks for the reply's words, not for its standing.
_WORDS_OF_A_REPLY = frozenset(["answer", "answers", "reply", "replies", "response", "responses"])
_MONTHS = {name.lower(): n for n, name in enumerate(calendar.month_name) if name}
_MON = {name.lower(): n for n, name in enumerate(calendar.month_abbr) if name} | {"sept": 9}
_M = "|".join(sorted([*_MONTHS, *_MON], key=len, reverse=True))
#: Spelling is repaired only towards these words, and only where a word is close to exactly one of them.
_SPELLED = ("received", "receive", "overdue", "approval", "approved", "contractor", "contractors", "yesterday", "tomorrow", "pending", "waiting", "awaiting",
            "answered", "unanswered", "unapproved", "deadline", "deadlines", "discipline", "disciplines", "technical", "queries", "query", "progress", "status",
            "closed", "month", "review", "clarification", "clarifications", "assigned", "engineer", "engineers", "replies", "replied", "contracts", "contract", "standards", "standard", "documents", "document", "number", "january", "february", "september", "october", "november", "december")  # fmt: skip
_BEFORE_APPROVAL = frozenset(["pending", "awaiting", "waiting", "for", "my", "our", "need", "needs", "needing", "your", "an", "under"])
#: Short forms people type.
_SHORT = {"tmrw": "tomorrow", "tmr": "tomorrow", "tmrow": "tomorrow", "2moro": "tomorrow", "2day": "today", "tdy": "today", "yday": "yesterday", "ystrdy": "yesterday", "snt": "sent", "recd": "received",
          "rcvd": "received", "apprvd": "approved", "aprvd": "approved", "apprd": "approved", "whats": "what is", "wats": "what is", "wht": "what", "wat": "what", "whch": "which", "hw": "how", "mny": "many",
          "wk": "week", "mnth": "month", "ths": "this", "lst": "last", "nxt": "next", "qry": "query", "qries": "queries", "tq's": "tqs", "wich": "which", "whcih": "which", "wihch": "which", "whichh": "which", "tis": "this", "thsi": "this", "teh": "the", "hwo": "how", "hwow": "how", "chek": "check", "chekc": "check", "chk": "check",
          "wen": "when", "shw": "show", "opne": "open", "opn": "open", "oldst": "oldest", "cnt": "count", "nedd": "need", "ned": "need", "latr": "late", "wrk": "work", "todya": "today", "toady": "today", "tday": "today",
          "wit": "with", "frm": "from", "repli": "reply", "rply": "reply", "ansr": "answer", "answrd": "answered", "urgnt": "urgent", "giv": "give", "gve": "give", "wek": "week", "weak": "week", "shoud": "should", "shuld": "should", "shud": "should", "didnt": "didn t", "isnt": "isn t", "arent": "aren t", "hasnt": "hasn t",
          "havent": "haven t", "wasnt": "wasn t", "werent": "weren t", "tqz": "tqs", "tsq": "tqs", "cfsc": "cfcs", "ccf": "cfc"}  # fmt: skip
#: Real words that look like one of the above and are not it: never "repaired".
_NOT_SPELLED = frozenset(["reviewed", "reviews", "reviewer", "relieved", "deceived", "approve", "approver", "contract", "contracts", "contractual", "close", "closes", "checked", "checks", "documented", "documentation", "contact", "contacts", "engine", "engines", "repaired", "relied", "applied", "reapplied", "supplied", "cloned", "replica", "replicas", "subcontractor", "subcontractors", "engineering", "engineered", "standardised", "standardized", "replay", "relies", "letter", "letters", "latter", "latest", "answer", "answers", "clarify", "months", "resolved", "statuses"])


#: A question that names no query and asks what came, is due or was done: "what came yesterday", "did anything come in today".
_UNNAMED = re.compile(
    r"^(?:(?:so|ok|and|then|please|pls|hi|hello)\s+)*(?:(?P<did>(?:what|which\s+ones?)\s+(?:did|have|has)\s+)(?=we\s)"
    r"|(?:what(?:\s+(?:else|all))?|which\s+ones?|(?:did|has|have|is|was)\s+(?:anything|something)|anything|is\s+there\s+anything)\s+)"
)
#: The words that point at the query open beside the assistant ("is it approved", "has the reply been sent").
_HERE = re.compile(
    r"\b(?:(?:this|that|the|our|your)\s+(?:open\s+)?(?:query|question|tq|cfc|iq|request|reply|answer|response)|this(?!\s+(?:week|month|quarter|year|morning|afternoon|evening))|it|its|here)\b"
)
#: Several queries are asked about: the open one is not meant.
_MANY = re.compile(r"\b(?:tqs|cfcs|iqs|queries|how\s+many(?!\s+days?\b)|each|every)\b")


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
    #: how a name was matched to what the records hold, said in the answer
    read_as: str = ""
    #: only those with no discipline recorded
    blank: bool = False
    todo: bool = False
    #: a time that was said and that this answer cannot use ("overdue this week")
    unused: str = ""
    #: one query: (kind, number) or a whole reference
    one: tuple[str, int] | None = None
    reference: str | None = None
    #: "did we approve": what was ever done, not what has that status now
    ever: bool = False
    #: "answered", not "sent": a reply that went out another way answers it too
    answered: bool = False
    #: ("newest" | "oldest", how many)
    pick: tuple[str, int] | None = None
    #: a second question beside one with a time: this count is over all days, and says so
    whenever: bool = False
    #: no kind of query was named: the answer says how the question was read
    unnamed: bool = False
    #: words the form has no place for
    left: tuple[str, ...] = ()


# ------------------------------------------------------------------------------------------------------------ reading the question


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w&]", " ", (text or "").lower().replace("&", " & ")).split())


def _spelled(text: str, guessed: list[tuple[str, str]] | None = None) -> str:
    """`text` with a misspelt word of the app's own vocabulary put right ("recieved", "contarctor"); `guessed` gets each (word, taken as)."""
    out: list[str] = []
    for word in " ".join(_SHORT.get(w, w) for w in text.split()).split():
        typed = word
        if out and out[-1] == "how" and word != "money" and difflib.SequenceMatcher(None, word, "many").ratio() >= 0.75:
            word = "many"
        if out and word == "many" and out[-1] in ("hw", "hwo", "ho", "hoe", "who"):
            out[-1] = "how"
        if len(word) >= 5 and word.isalpha() and word not in _SPELLED and word not in _NEUTRAL and word not in _ABOUT_ONE and word not in _NOT_SPELLED and word not in _MONTHS:
            near = difflib.get_close_matches(word, _SPELLED, n=2, cutoff=0.8)
            if len(near) == 2 and set(near) == {"approval", "approved"} and difflib.SequenceMatcher(None, near[0], word).ratio() - difflib.SequenceMatcher(None, near[1], word).ratio() < 0.05:
                # "approvel" is as near to one as to the other, and they mean the opposite: the word before decides, else it is not guessed
                near = ["approval"] if out and out[-1] in _BEFORE_APPROVAL else []
            word = near[0] if near else word
        if word != typed and guessed is not None:
            guessed.append((typed, word))
        out.append(word)
    said = " ".join(out)
    for pattern, words in _REWORDED:
        said = pattern.sub(words, said)
    return said


def _month(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _nearest(options: list[tuple[date, date]], today: date, ahead: bool) -> tuple[date, date] | None:
    """Which year a day or month without one means: the latest that has begun, or, for a deadline (`ahead`), the one nearest to today."""
    if ahead:
        return min(options, key=lambda o: 0 if o[0] <= today <= o[1] else min(abs((o[0] - today).days), abs((o[1] - today).days)), default=None)
    return max((o for o in options if o[0] <= today), default=None)


def _said(first: date, last: date | None) -> str:
    if last is None:
        return f"since {_date(first)}"
    if first == date.min:
        return f"up to {_date(last)}"
    return f"on {_date(first)}" if first == last else f"from {_date(first)} to {_date(last)}"


def _date(day: date | str | None) -> str:
    if day is None:
        return "no date"
    day = date.fromisoformat(day) if isinstance(day, str) else day
    return f"{day.day} {calendar.month_abbr[day.month]} {day.year}"


_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DAY = "|".join(_DAYS)
_DATED = rf"20\d\d\s\d{{1,2}}\s\d{{1,2}}|\d{{1,2}}\s\d{{1,2}}\s20\d\d|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_M})(?:\s+20\d\d)?|(?:{_M})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:\s+20\d\d)?"
_SPAN = rf"(?:the\s+)?(?:day\s+before\s+yesterday|yesterday(?:\s+s)?|tomorrow|today(?:\s+s)?|now|(?:last|past|previous|this|current|next|coming)\s+(?:\d{{1,3}}\s+(?:day|week|month)s?|week|month|year|{_DAY})|(?:{_DAY})|{_DATED}|(?:{_M})(?:\s+20\d\d)?|20\d\d)"
_RANGE = re.compile(rf"\b(?:between\s+(?P<a>{_SPAN})\s+and\s+(?P<b>{_SPAN})|(?:from\s+|since\s+|on\s+)?(?P<c>{_SPAN})\s+(?:to|till|until|upto|up\s+to)\s+(?P<d>{_SPAN}))\b")
#: A bare month or year stands alone only where it cannot be another word ("may", "march", "2026" need "in", "since" ...).
_TIME = re.compile(
    rf"\b(?:(?P<how>since|starting\s+from|starting|from|after|before|until|till|upto|up\s+to|by|in|on|during|for|of|over|within)\s+(?P<span>{_SPAN})(?P<on>\s+(?:on|onwards?|forward))?"
    rf"|(?P<bare>(?!(?:may|mar|march)\b(?!\s+\d))(?!20\d\d\b(?!\s\d{{1,2}}\s\d))(?!now\b){_SPAN}))\b"
)


def _span(words: str, today: date, ahead: bool) -> tuple[date, date] | None:
    """The first and last day of one named time. A week begins on Sunday, as the Saudi working week does."""
    words = re.sub(r"^the\s+", "", words)
    week = today - timedelta(days=(today.weekday() + 1) % 7)
    month = today.replace(day=1)
    before = month - timedelta(days=1)
    after = (month + timedelta(days=32)).replace(day=1)
    fixed = {
        "day before yesterday": (today - timedelta(days=2),) * 2, "yesterday": (today - timedelta(days=1),) * 2, "today": (today, today), "now": (today, today),
        "tomorrow": (today + timedelta(days=1),) * 2, "this week": (week, week + timedelta(days=6)), "last week": (week - timedelta(days=7), week - timedelta(days=1)),
        "next week": (week + timedelta(days=7), week + timedelta(days=13)), "this month": _month(today.year, today.month), "last month": (before.replace(day=1), before),
        "next month": _month(after.year, after.month), "this year": (date(today.year, 1, 1), date(today.year, 12, 31)),
        "last year": (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)), "next year": (date(today.year + 1, 1, 1), date(today.year + 1, 12, 31)),
    }  # fmt: skip
    said = re.sub(r"\s+s$", "", words)
    said = {"past week": "last 7 days", "past month": "last 30 days"}.get(said, said)
    said = re.sub(r"^(?:past|previous)\b", "last", re.sub(r"^current\b", "this", re.sub(r"^coming\b", "next", said)))
    if said in fixed:
        return fixed[said]
    if m := re.fullmatch(rf"(?:(last|this|next)\s+)?({_DAY})", said):
        ago = (today.weekday() - _DAYS.index(m[2])) % 7
        if m[1] == "last":
            day = today - timedelta(days=ago or 7)
        elif m[1] == "next" or ahead:
            day = today + timedelta(days=(7 - ago) % 7 or (7 if m[1] == "next" else 0))
        else:
            day = today - timedelta(days=ago)
        return day, day
    if m := re.fullmatch(r"(last|this|next)\s+(\d+)\s+(day|week|month)s?", said):
        n = int(m[2]) * {"day": 1, "week": 7, "month": 30}[m[3]]
        if m[1] == "this" or n < 1:
            return None
        return (today + timedelta(days=1), today + timedelta(days=n)) if m[1] == "next" else (today - timedelta(days=n - 1), today)
    if re.fullmatch(r"20\d\d", said):
        return date(int(said), 1, 1), date(int(said), 12, 31)
    if m := re.fullmatch(r"(20\d\d)\s(\d+)\s(\d+)", said) or re.fullmatch(r"(?P<d>\d+)\s(?P<m>\d+)\s(?P<y>20\d\d)", said):
        y, mo, d = (m["y"], m["m"], m["d"]) if m.re.groupindex else m.groups()
        numbers, years = (int(d), int(mo)), [int(y)]
    elif m := re.fullmatch(rf"(?:(?P<d>\d+)(?:st|nd|rd|th)?\s+(?:of\s+)?)?(?P<mon>{_M})(?:\s+(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?)?(?:\s+(?P<y>20\d\d))?", said):
        numbers = (int(m["d"] or m["d2"] or 0), _MONTHS.get(m["mon"]) or _MON[m["mon"]])
        years = [int(m["y"])] if m["y"] else [today.year - 1, today.year, today.year + 1]
    else:
        return None
    options = []
    for year in years:
        try:
            options.append((date(year, numbers[1], numbers[0]),) * 2 if numbers[0] else _month(year, numbers[1]))
        except ValueError:
            continue
    found = options[0] if len(years) == 1 and options else _nearest(options, today, ahead)
    if found and len(years) > 1 and numbers[0] and not ahead and (today - found[1]).days > 300:
        return None  # "on 26 December", said on the 24th: not last year's
    return found


def _period(text: str, today: date, ahead: bool = False) -> tuple[Period | None, str]:
    """The time the question names, and the question without it. `ahead`: it is asked of a deadline."""
    if m := _RANGE.search(text):
        first, last = _span(m["a"] or m["c"], today, ahead), _span(m["b"] or m["d"], today, ahead)
        if not first or not last or last[1] < first[0]:
            return None, text
        days: tuple[date, date | None] = (first[0], last[1])
    elif (m := _TIME.search(text)) and (found := _span(m["span"] or m["bare"], today, ahead)):
        how = " ".join((m["how"] or "").split())
        if how in ("since", "starting", "starting from") or (how == "from" and m["on"]):
            days = (found[0], None)
        elif how == "from" and re.fullmatch(_DATED, m["span"]):
            return None, text  # "from 10 December": of that day, or since it?
        elif how == "after":
            days = (found[1] + timedelta(days=1), None)
        elif how == "before":
            days = (date.min, found[0] - timedelta(days=1))
        elif how in ("until", "till", "upto", "up to", "by"):
            days = (date.min, found[1])
        else:
            days = found
    else:
        return None, text
    return Period(days[0], days[1], _said(*days)), " ".join(f"{text[: m.start()]} {text[m.end() :]}".split())


#: Words of a firm's name that do not tell it from another.
_FIRM_WORDS = frozenset(["&", "co", "ltd", "llc", "company", "contracting", "and", "the", "for", "of", "limited", "group", "est", "corporation", "corp", "inc"])


def _firm(name: str | None) -> str:
    """A contractor's name without its spelling ("SAMPLE STEEL CO." and "Sample Steel Co" are one)."""
    said = _norm(str(name or ""))
    return " ".join(w for w in said.split() if w not in _FIRM_WORDS) or said


def _same_firm(row: dict, name: str) -> bool:
    return _firm(name) in {_firm(v) for v in (row.get("contractor_name"), row.get("contractor_code")) if v}


def _contractor_of(rows: list[dict], text: str) -> tuple[str | None, str, str]:
    """(a contractor of the visible queries named in the question, the rest, the word before the name). One word alone names a contractor
    only after "from", "by", "of" ... or right before the queries; a word two contractors share names neither, and stays in the rest."""
    names = {_firm(v): str(v).strip() for r in rows for v in (r.get("contractor_code"), r.get("contractor_name")) if v and _norm(str(v))}
    disciplines = {str(r.get("discipline_code") or "").lower() for r in rows}
    said = text.split()
    longest = max((len(_norm(str(v)).split()) for v in names.values()), default=0) + 2
    best: tuple[int, int, int, set[str]] = (0, 0, 0, set())
    for start in range(len(said)):
        for end in range(start + 1, min(len(said), start + longest) + 1):
            run = [w for w in said[start:end] if w not in _FIRM_WORDS]
            if not run or said[start] in _FIRM_WORDS or said[end - 1] in _FIRM_WORDS - {"co", "ltd", "llc", "limited", "company", "corporation", "corp", "inc", "est", "group", "contracting"}:
                continue
            whole = {k for k in names if k == " ".join(run)}
            hit = whole or {k for k in names if set(run) <= set(k.split()) and any(len(w) >= 3 for w in run)}
            if not hit:
                continue
            led = start > 0 and said[start - 1] in (("from", "by", "for", "of", "to", "contractor") if whole else ("from", "by", "to", "contractor"))
            beside = end < len(said) and said[end] == "\x00"
            if len(run) == 1 and (run[0] in disciplines or run[0] in _NEUTRAL or not (led or (whole and beside))):
                continue
            if (len(run), end - start) > best[:2]:
                best = (len(run), end - start, start, hit)
    size, length, start, hit = best
    if not size or len(hit) != 1:
        return None, text, ""
    end, lead = start + length, ""
    while start > 0 and said[start - 1] in ("from", "by", "of", "for", "to", "the", "contractor"):
        start -= 1
        lead = lead or (said[start] if said[start] in ("from", "by", "for", "of", "to") else "")
    if not lead and end < len(said) and (said[end] in ("sent", "send", "issued", "issue") or _DONE_BY.fullmatch(said[end])):
        lead = "by"  # "the TQs Sample Steel sent"
    return names[next(iter(hit))], " ".join([*said[:start], *said[end:]]), lead


def asked(question: str, rows: list[dict] | None = None, today: date | None = None) -> Asked | None:
    """What a question about the queries asks for (None: it is not one, or it asks for what a query SAYS, which the documents answer)."""
    today = today or inbox.today()
    text = _spelled(_norm(question))
    got = Asked()
    if todo := _TODO.match(text):
        if late := re.search(r"\b(?:overdue|late|due)\b", todo[0]):  # "what is overdue": that group only, not everything that waits
            got.listing, got.statuses = True, (DUE if late[0] == "due" else OVERDUE,)
            got.period = _period(text, today, ahead=True)[0] if late[0] == "due" else None
        else:
            got.todo = True
        if got.statuses != (DUE,) and (when := re.search(r"\b(?:tomorrow|(?:next|this)\s+(?:week|month))\b", todo[0])):
            got.unused = when[0]
        return got
    if full := _FULL.search(question or ""):
        rest = set(_norm(question.replace(full.group(0), " ")).split()) - (_NEUTRAL - _WORDS_OF_A_REPLY) - _ABOUT_ONE
        got.reference = full.group(0).upper()
        return None if rest else got
    counted_kind = re.search(r"\b(?:how\s+many|number\s+of|total|count(?:\s+of)?)\s+(?:tq|cfc|iq)\s+\d", text)  # "how many TQ 2026" names no query
    if (one := _ONE.search(text)) and len(_ONE.findall(text)) == 1 and not counted_kind:
        rest = set(f"{text[: one.start()]} {text[one.end() :]}".split())
        got.one = (one["kind"].upper(), int(one["num"]))
        if "what" in rest and rest & {"sent", "approved", "received", "answered"} and not rest & {"date", "status", "when"}:
            return None  # "what was sent in it" asks for words
        return None if rest - (_NEUTRAL - _WORDS_OF_A_REPLY) - _ABOUT_ONE else got
    noun = _NOUN.search(text)
    if not noun and (short := re.match(r"(?:(?:so|ok|and|then|please|pls|hi|hello)\s+)*how\s+many\b", text)):
        # "how many approved this month": taken only when every word is a known filter of the queries
        found = asked(f"how many queries {text[short.end() :]}", rows, today)
        if found and not found.left and (found.statuses or (found.received and found.period)) and not (found.contractor or found.by):
            found.unnamed = True
            return found
    if not noun and not _HERE.search(text) and (short := _UNNAMED.match(text)):
        # "what came yesterday", "what did we approve today": the same, and it must say what happened or what is due
        found = asked(f"{(short['did'] and 'which queries did ') or 'which queries '}{text[short.end() :]}", rows, today)
        if found and not found.left and not found.one and ((found.received and found.period) or found.statuses or found.mine):
            found.unnamed = True
            return found
    if not noun:
        return None
    count = _COUNT.search(text)
    if count and noun.start() > count.end() and _counts_another_thing(text[count.end() : noun.start()]):
        return None
    if count and count[0].startswith("how much") and set(text[count.end() : noun.start()].split()) - _NEUTRAL:
        return None  # "how much late are the TQs"
    got.count = bool(count) and (noun.start() >= count.end() or bool(re.search(r"\b(?:count|total)$", text)))
    got.listing = (bool(_LIST.search(text)) and not got.count) or bool(re.search(r"\b(?:list|names?|show)\b", text))
    asks = got.listing and bool(re.search(r"\b(?:list|show|which|do we have|are there)\b", text))
    got.kinds = tuple(k for k in KINDS if any(m.lastgroup == k for m in _NOUN.finditer(text)))
    left = ["how many"] if len(re.findall(r"\bhow\s+many\b", text)) > 1 else []  # two counts in one question
    if len(got.kinds) > 1 and len(named := _NOUNS.findall(text)) > 1:
        left.append(named[-1])  # "TQs that have a CFC": not the two together
    text = _NOUNS.sub(" \x00 ", _COUNT.sub(" ", text))
    if m := re.search(r"\b(?:latest|newest|most\s+recent|oldest|earliest|last)\s+(?:(\d{1,2})\s+)?(?=(?:(?!days?\b|weeks?\b|months?\b|years?\b|\d)\w+\s+){0,3}\x00)", text):
        many = bool(re.search(r"\b(?:tqs|cfcs|iqs|queries)\b", _norm(question)))
        got.pick = ("oldest" if m[0].startswith(("oldest", "earliest")) else "newest", int(m[1] or (5 if many else 1)))
        got.listing, asks, text = True, True, f"{text[: m.start()]} {text[m.end() :]}"
        if got.count:
            left.append(m[0].strip())
    if m := re.search(r"\bwhich\s+(contractor|discipline)s?\s+(?:has|have|had|sent|raised|got)\s+(?:the\s+)?(?:most|maximum|highest|more)\b", text):
        got.by, text = m[1], f"{text[: m.start()]} {text[m.end() :]}"
    elif m := _BY.search(text):
        if (m[1] or m[2]).startswith("contractor") and not _OURS.search(text) and (theirs := re.search(r"\b(?:sen[dt]|answered|replied|issued?|checked)\b", text)):
            left.append(theirs[0])  # sent by them, or our replies, contractor by contractor?
        got.by = {"c": "contractor", "s": "status", "d": "discipline", "m": "month", "k": "kind", "t": "kind"}[(m[1] or m[2])[0]]
        text = _BY.sub(" ", text, count=1)  # a second one stays, and is said back
    if _MINE.search(text):
        got.mine, text = True, _MINE.sub(" ", text)
    lead = ""
    if rows:  # before the times and statuses: a contractor's name may hold such a word
        got.contractor, text, lead = _contractor_of(rows, text)
    text = text.replace("\x00", " ")
    if got.contractor and (verb := re.search(r"\b(?:sen[dt]|issued?)\b(?:\s+(?:to\s+)?us\b)?", text)) and not _OURS.search(text):
        if lead == "by":  # sent BY a contractor: their query came to us
            got.received, text = True, f"{text[: verb.start()]} {text[verb.end() :]}"
        elif not re.search(r"\bnot\b|\bto\s+(?:be\s+)?sen[dt]\b", text):
            left.append(verb[0])  # sent by them, or our reply to them?
    elif got.contractor and lead == "by" and (verb := _DONE_BY.search(text)):
        left.append(f"{verb[0]} by {got.contractor}")
    text = re.sub(rf"\b(?:got|get|gets|getting)\s+(?={_DONE_BY.pattern}|sent\b|issued\b|overdue\b|late\b|stopped\b|failed\b)", " ", text)
    text = re.sub(r"\breceived\s+(?:but|and)\s+(?=not\b)", " ", text)
    if maybe := re.search(r"\b(?:can|could|will|would|should|may|must|shall)\s+(?:\w+\s+){0,2}?(?:be\s+)?(?:approved?|sen[dt]|closed?|answer(?:ed)?|issued?)\b", text):
        left.append(maybe[0])  # what may come is not recorded
    ahead = bool(re.search(r"\b(?:due|deadlines?)\b", text))

    def plain_words(t: str) -> str:  # "until today" narrows a deadline, and nothing else
        return _PLAIN.sub(lambda m: m[0] if ahead and re.search(r"\b(?:now|date|today)$", m[0]) else " ", t)

    if not _RANGE.search(text):
        text = plain_words(text)
    got.period, text = _period(text, today, ahead)
    text = plain_words(text)
    if not got.period and (unread := _TIME.search(text)):  # a time that is named and not understood
        left.append(unread[0])
        text = f"{text[: unread.start()]} {text[unread.end() :]}"
    if got.period and (second := _period(text, today, ahead))[0]:  # "today and yesterday"
        left.append(" ".join(w for w in text.split() if w not in second[1].split()))
        text = second[1]
    if late := re.search(r"\b(?:received|came|arrived|approved?|sent|answer(?:ed)?|closed|issued|replied)\s+(?:late|after\s+the\s+deadline)\b", text):
        left.append(late[0])
        text = text.replace(late[0], " ")
    got.received = got.received or bool(_RECEIVED.search(text))
    # "new" with no time names no group of queries: it is left over, and said back as not understood
    text = _RECEIVED.sub(lambda m: m[0] if m[0] == "new" and got.period is None else " ", text)
    got.ever = got.period is None and bool(re.search(r"\b(?:we|you)\s+(?:have\s+)?(?:approved?|sen[dt]|answer(?:ed)?|repl(?:y|ied)|issued?|closed?|resolved?)\b", text))
    if re.search(r"\bsent\s+to\s+(?:the\s+)?contractors?\b", text):
        text = re.sub(r"\bto\s+(?:the\s+)?contractors?\b", " ", text)
    found, words, twice = [], {}, False
    for pattern, status in _STATUS:
        if m := pattern.search(text):
            twice = twice or status in found or len({x[0] for x in pattern.finditer(text)}) > 1
            found.append(status)
            words[status] = m[0]
            text = pattern.sub(" ", text)
    got.statuses = tuple(dict.fromkeys(found))
    got.answered = bool(re.match(r"answered|replied|(?:we|you)\s+(?:answer|reply)", words.get(inbox.SENT, "")))
    statuses = set(got.statuses)
    if got.period is None and len(statuses) == 1 and not got.received and (got.by == "month" or got.pick or inbox.SENT in statuses):
        got.ever = got.ever or got.statuses[0] in _EVENTS  # a query closed after our reply went is still one we sent
    plain = [w for w in got.statuses if w in _PLAIN_STATUS]
    if len(plain) > 1 or (len(got.statuses) > 1 and statuses & set(_EVENTS) and got.period and not got.received):
        left += [words[w] for w in got.statuses[1:]]  # both at once, either, or one after the other?
    if statuses & {inbox.SENT, inbox.CLOSED} and statuses & {OVERDUE, DUE}:
        left += [words[w] for w in (OVERDUE, DUE) if w in words]  # an answered query's days are not kept
    if got.period and words.get(inbox.APPROVED, "").endswith(("send", "sent")):
        left.append(words[inbox.APPROVED])  # "to be sent last month": what was waiting then is not recorded
    if got.period and DUE in statuses and got.period.last and got.period.last < today:
        left.append(f"due {got.period.words}")  # what was due then and is answered now is not counted anywhere
    elif got.period and not got.received and DUE not in statuses and statuses & _NOW:
        if got.period.first == got.period.last == today:
            got.period = None  # "open today" is what is open
        else:
            left.append(f"{words[next(w for w in got.statuses if w in _NOW)]} {got.period.words}")
    rest = [w for w in _LIST.sub(" ", text).split() if w not in _NEUTRAL and w not in ("list", "names", "name", "show")]
    parts = len(statuses) + bool(got.period or got.received) + got.mine + bool(got.contractor) + bool(got.discipline)
    if parts > 1 and len(plain) <= 1 and not left and set(rest) <= {"and", "but"} and not (got.received and statuses & set(_EVENTS)):
        rest = []  # "overdue and not approved": both must hold, and the answer says both
    if parts == 1 and twice and not left and rest == ["and"]:
        rest = []  # "still pending and not replied": one thing, said twice
    if rows and rest:
        codes = {str(r["discipline_code"]).lower(): r["discipline_code"] for r in rows if r.get("discipline_code") and str(r["discipline_code"]).upper() not in KINDS}
        if (hit := [w for w in rest if w in codes]) and len(hit) == 1:
            got.discipline, rest = codes[hit[0]], [w for w in rest if w not in (hit[0], "discipline")]
    if rest and not got.count and not left and set(rest) <= {"status", "summary", "overview", "report"} and set(rest) != {"report"}:
        got.by, rest = got.by or "status", []  # "TQ status report"
    got.left = tuple(dict.fromkeys([*left, *rest]))
    filtered = bool(got.period or got.statuses or got.by or got.mine or got.contractor or got.discipline)
    if not (got.count or got.listing or got.by):  # "TQs received since 1 December": the words of a list, without "show"
        got.listing = not got.left and bool(got.period or got.statuses or got.contractor or got.discipline)
        if not got.listing:
            return None
    if set(rest) & _DOCUMENT_WORDS or (got.left and not got.count and not got.by and not ((filtered or left) and set(rest) <= _JOINING)):
        return None  # it asks what the queries or the papers say: the documents answer it
    if not got.count and not (filtered or got.received or asks):
        return None  # "what is a TQ"
    return got


#: After an unknown word between "how many" and the queries, one of these shows that the word is the thing counted ("how many copies must be
#: submitted with a TQ"); without one it only describes the queries ("how many urgent TQs").
_JOINS_A_THING = frozenset(["in", "of", "with", "a", "an", "the", "must", "per", "does", "do", "did", "to", "for", "have", "has", "had", "are", "is", "can", "and", "or", "were", "was", "will", "on", "about", "should", "need", "needed", "be", "by", "came", "come", "sent", "answer", "left", "we", "i"])


def _counts_another_thing(between: str) -> bool:
    known = between
    for pattern, _ in _STATUS:
        known = pattern.sub(" ", known)
    known = _RECEIVED.sub(" ", _TIME.sub(" ", known))
    unknown = next((w for w in known.split() if w not in _NEUTRAL and w not in _JOINING), None)
    if unknown is None:
        return False
    words = between.split()
    return any(w in _JOINS_A_THING for w in words[words.index(unknown) + 1 :])


#: Words that say the question is about the content of papers.
_DOCUMENT_WORDS = frozenset(
    ["contract", "contracts", "document", "documents", "standard", "standards", "specification", "specifications", "clause", "clauses", "schedule", "allow", "allows", "allowed", "say", "says", "said", "mention", "mentions", "state", "states", "require", "requires", "review", "reviews", "datasheet", "datasheets", "drawing", "drawings", "page", "pages", "paper", "papers", "procedure", "procedures", "file", "files", "uploaded"]
)


# ------------------------------------------------------------------------------------------------------------------- the answer


#: Small words after a number ("CFC-00001 to ...") that an unusual subject leaves where a discipline stands.
_NO_DISCIPLINE = ("TO", "AND", "FOR", "RE", "ON", "OF", "THE", "FROM", "NO")


@dataclass
class _Row:
    row: dict
    line: dict
    #: the day its FIRST e-mail came (Saudi)
    came: date | None
    #: only papers of the library stand behind it: its day is the day the app opened it
    loaded: bool
    #: someone typed it in: no e-mail stands behind it
    typed: bool = False
    #: the files the person may open (None: all)
    readable: frozenset[str] | None = None

    @property
    def test(self) -> bool:
        """A record someone made to try the app: counted nowhere in an answer, as on the Dashboard."""
        return self.line["test"]

    @property
    def discipline(self) -> str | None:
        """Its discipline code; the kind itself ("TQ"), read from an unusual number, is none."""
        code = self.row.get("discipline_code")
        return None if str(code or "").upper() in (*KINDS, *_NO_DISCIPLINE) else code

    @property
    def status(self) -> str:
        return self.line["status"]

    @property
    def owed(self) -> bool:
        return self.status not in (*inbox.DONE, inbox.ON_RECORD)


def _rows(user_id: str | None, is_admin: bool, readable: frozenset[str] | None) -> list[_Row]:
    from . import technical_queries

    rows = technical_queries.list_queries(user_id, is_admin, False)
    conn = connect()
    _contractor_codes(rows)
    lines = inbox.describe(conn, rows, readable)
    by: dict[str, set[str]] = {}
    for query_id, provider in conn.execute("SELECT DISTINCT query_id, provider FROM query_messages WHERE is_inbound=1"):
        by.setdefault(query_id, set()).add(provider)
    return [_Row(r, lines[r["id"]], inbox.saudi_day(lines[r["id"]]["received_at"]), not by.get(r["id"], set()) - {"library"}, by.get(r["id"]) == {"manual"}, readable) for r in rows]


def _contractor_codes(rows: list[dict]) -> None:
    """Put right a contractor's code read from a longer number: "<project>-<contractor>-<package>-<company>-CFC-8" holds the code the
    other queries have, and the package is no contractor."""
    seen = Counter(str(r["contractor_code"]).upper() for r in rows if r.get("contractor_code"))
    for r in rows:
        if own := str(r.get("contractor_code") or "").upper():
            parts = str(r.get("ref_key") or r.get("subject") or "").upper().split("-")
            best = max((p for p in parts[:6] if p in seen), key=lambda p: seen[p], default=own)
            if len(parts) > 5 and seen[best] > seen[own]:
                r["contractor_code"] = best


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
    if status == UNAPPROVED:
        return r.owed and r.status != inbox.APPROVED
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
    one, many = (kinds[0], f"{kinds[0]}s") if len(kinds) == 1 else ("contractor question", "contractor questions")
    return f"{count} {one if count == 1 else many}"


def _by_kind(rows: list[_Row], kinds: tuple[str, ...]) -> str:
    """ " (12 TQs, 3 CFCs)" when more than one kind can be in the count."""
    if len(kinds) == 1 or not rows:
        return ""
    counts = Counter(str(r.row.get("ref_type") or "").upper() for r in rows)
    parts = [f"{counts[k]} {k}{'' if counts[k] == 1 else 's'}" for k in KINDS if counts[k] or k in kinds]
    other = len(rows) - sum(counts[k] for k in KINDS)
    return f" ({', '.join([*parts, *([f'{other} with no query number'] if other else [])])})"


def _titles(rows: list[_Row]) -> dict[str, str]:
    """{query id: what it is about}, as the page says it: the request itself where the subject is only a number or a file name."""
    from . import technical_query_about as about

    said = about.lines([r.row for r in rows], rows[0].readable) if rows else {}
    out: dict[str, str] = {}
    for r in rows:
        asks = _PAGE_OF.sub("", said.get(r.row["id"], ""))
        out[r.row["id"]] = asks if asks and not _SIGN_OFF.search(asks) else _own_title(r)
    return out


def _own_title(r: _Row) -> str:
    """The title in the e-mail's own subject; nothing from an attachment."""
    from . import technical_query_about as about
    from .technical_query_subject import parse

    own = (r.row.get("title_short"), (parse(r.row["subject"]) or {}).get("title"), r.row["subject"])
    raw = next((str(t) for t in own if t and not about.only_a_number(str(t))), "")
    words = " ".join(about._FILE_END.sub(" ", about._MAIL.sub("", raw)).replace("_", " ").split())
    return "" if _SIGN_OFF.search(words) else words


def _ref(r: _Row) -> str:
    from .technical_query_subject import display_number

    return display_number(r.row) or "No query number"


def _short(r: _Row) -> str:
    """ "TQ-09001" of a whole reference: the project's code stays out of a question; "" when it has no number."""
    return m[0].upper() if (m := re.search(r"(?:TQ|CFC|IQ)(?:-[A-Z])?-\d+$", _ref(r), re.IGNORECASE)) else ""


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


def _record(r: _Row, title: str) -> dict[str, Any]:
    return {"id": r.row["id"], "ref": _ref(r), "short": re.sub(r"-0+(?=\d)", "-", _short(r)) or _ref(r), "title": title, "received": _date(r.came) if r.came else None, "status": r.status,
            "deadline": _when(r) or None, "late": (r.line["days_left"] or 0) < 0, "next_action": _next_step(r)}  # fmt: skip


def _line(one: dict[str, Any]) -> str:
    return " · ".join(p for p in (f"**{one['ref']}**", one["title"], _status_words(one["status"]), one["deadline"]) if p)


def _why(r: _Row) -> str:
    """Why this one stands near the top of a "what first" list, in one short sentence."""
    left = r.line["days_left"]
    ready = f"Approved, no sending recorded: {CHECK_FIRST}. " if r.status == inbox.APPROVED else ""
    if r.owed and left is not None:
        many = "1 day" if abs(left) == 1 else f"{abs(left)} days"
        return ready + (f"{many} overdue." if left < 0 else "Due today." if left == 0 else f"Due in {many}.")
    age = (inbox.today() - r.came).days if r.came and not r.loaded else None
    since = "" if age is None else " It came today." if age == 0 else f" It has waited {age} day{'' if age == 1 else 's'}."
    return f"{ready}{'Its deadline must be confirmed.' if r.line['deadline_state'] == 'uncertain' else 'No deadline is known.'}{since}"


def _result(question: str, lines: list[str], named: list[_Row] = (), *, view: str | None = None, view_count: int | None = None, start: int = 0) -> dict:
    """`answer`: the whole reply as text (what a copy or a report holds). `query_records`: the same queries for the screen's links.
    `start`: how many of the first ones the screen shows open, each with why it comes first; the rest wait behind one press."""
    first = list(named)[:SHOWN]
    titles = _titles(first)
    shown = [_record(r, titles[r.row["id"]]) | ({"why": _why(r)} if n < start else {}) for n, r in enumerate(first)]
    more = len(named) - len(shown)
    kinds = Counter((_short(r).partition("-")[0] or "Other") for r in named)
    body = [*(f"- {_line(one)}" for one in shown), *([f"- and {more} more on {PAGE}"] if more else [])]
    text = "\n".join(lines) + ("\n\n" + "\n".join(body) if body else "")
    return {
        "question": question, "retrieval_mode": "metadata", "reranked": False, "timings": {}, "candidates_considered": 0,
        "answer_type": "metadata", "answer": text, "reason": REASON, "input_kind": "records_question", "examples": [], "passages": [],
        "seconds": 0.0, "query_records": {"summary": "\n".join(lines), "rows": shown, "more": more, "view": view, "view_count": view_count, "start": min(start, len(shown)),
                          "kinds": [{"kind": k, "count": n} for k, n in sorted(kinds.items(), key=lambda one: -one[1])], "how": [x for x in lines if x.startswith("Not counted: ")],
                          "caution": [x for x in lines[1:] if CHECK_FIRST in x or x == _MAY_NOT_KNOW or "a reply on record" in x]},
    }  # fmt: skip


def _tests(rows: list[_Row]) -> list[str]:
    """The note that names what was left out as a test."""
    named = [_ref(r) for r in rows if r.test]
    return [f"Not counted: {len(named)} test record{'' if len(named) == 1 else 's'} ({', '.join(named[:3])}{' ...' if len(named) > 3 else ''}). The page still lists {'it' if len(named) == 1 else 'them'}."] if named else []


#: A person sends a reply outside the app. One may have gone out already, and a second reply does harm.
CHECK_FIRST = "check first whether a reply already went out"
#: The whole sentence, the same on the Dashboard and in the report.
_MAY_NOT_KNOW = management_words.CHECK_FIRST


def _on_record(rows: list[_Row]) -> list[str]:
    """The ones a register or an e-mail says were answered: neither open nor sent by the app, so every such count names them."""
    n = sum(1 for r in rows if r.status == inbox.ON_RECORD)
    return [f"{n} {'has' if n == 1 else 'have'} a reply on record that the app did not send: {'it is' if n == 1 else 'they are'} not counted as open. A person must look at {'it and close it' if n == 1 else 'them and close them'}."] if n else []


def _record_words(r: _Row) -> str | None:
    """Who says that a reply exists, for one query."""
    known = r.line["on_record"]
    if not known:
        return None
    if known["state"] == "company_text":
        return f"COMPANY\u2019s text stands in its form without a signature ({known['source']}): nobody has said yet whether it went out."
    held = "" if known["held"] else " The app does not hold that reply."
    return f"A reply of {_date(date.fromisoformat(known['replied_on']))} is on record ({known['source']}); the app did not send it.{held}"


def _next_step(r: _Row) -> str:
    """The queries' page's own next step; an approved reply is never advised for sending before that check."""
    step = r.line["next_action"].rstrip(".")
    if r.status != inbox.APPROVED or step.startswith("Wait") or r.line["on_record"]:  # the record's own step asks for that check
        return step
    return f"{CHECK_FIRST[0].upper()}{CHECK_FIRST[1:]}. If none did: {step[0].lower()}{step[1:]}"


def _may_have_gone(rows: list[_Row]) -> list[str]:
    """What a list of late ones must say: which are approved, and that the app cannot see a reply sent another way."""
    ready = sum(1 for r in rows if r.status == inbox.APPROVED)
    if not rows:
        return []
    of = "It is" if len(rows) == 1 else "All of them are" if ready == len(rows) else f"{ready} of these {len(rows)} {'is' if ready == 1 else 'are'}"
    said = [f"{of} approved, with no sending recorded."] if ready else []
    return [*said, _MAY_NOT_KNOW]


def _boundary(is_admin: bool) -> str:
    over = "every contractor question in the app" if is_admin else "the contractor questions you may see: your own and those assigned to you"
    return f"Counted on {_date(inbox.today())} over {over}."


def points_here(question: str) -> bool:
    """Whether the question means the one query open beside it: it says "this", "it", "the reply" ..., and names no query of its own."""
    text = _spelled(_norm(question))
    # "what is a gate valve and how does it work": "it" is what the question itself named
    here = any(not (m[0] in ("it", "its") and re.search(r"\b(?:and|then|so|if|when|because)\b", text[: m.start()])) for m in _HERE.finditer(text))
    return here and not (_ONE.search(text) or _FULL.search(question or "") or _MANY.search(text))


def _stands(question: str) -> bool:
    """Whether a question asked beside an open query asks only where that query stands ("when is it due", "deadline?")."""
    text = _spelled(_norm(question))
    if _ONE.search(text) or _FULL.search(question or "") or _MANY.search(text):
        return False
    rest = set(_HERE.sub(" ", text).split())
    if "what" in rest and rest & {"sent", "approved", "received", "answered"} and not rest & {"date", "status", "when"}:
        return False  # "what was sent in it" asks for words
    known = _ABOUT_ONE | {"who", "send", "approve", "close", "to", "and", "gone", "out", "confirmed", "be"}
    return bool(rest & (known - {"about", "me", "i", "my", "see", "find", "far", "get", "got", "who", "today", "to", "and", "out", "be"}) or {"who", "from"} <= rest) and not rest - _NEUTRAL - known


@dataclass(frozen=True)
class Named:
    """A question with the open query named in it, for this turn's search only."""

    question: str
    #: with the number alone: what may be stored
    short: str
    number: str
    title: str
    #: the attachments whose words the title may hold
    papers: frozenset[str] = frozenset()


def named(question: str, query_id: str, *, user_id: str | None, is_admin: bool, readable: frozenset[str] | None, papers: frozenset[str], title: bool = True) -> Named | None:
    """ "About TQ-9001 (pipe class): what does the contract say about this?" (None: the question does not mean the open query, or the
    person may not see it). What it is about may be read from its attachments: only where all of them are in `papers`; else the e-mail's
    own subject is used. `title` False: nothing beyond the number may go."""
    if not points_here(question):
        return None
    r = next((r for r in _rows(user_id, is_admin, readable) if r.row["id"] == query_id), None)
    if r is None:
        return None
    words, held = "", frozenset()
    if title:
        held = frozenset(d for (d,) in connect().execute(
            "SELECT a.document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id WHERE m.query_id=? AND a.document_id IS NOT NULL", (query_id,)))  # fmt: skip
        words = _own_title(r)
        if words and not _only_number(words):
            held = frozenset()
        else:
            words, held = (_titles([r])[query_id], held) if held <= papers else ("", frozenset())
    words = words if len(words) <= 160 else words[:160].rsplit(" ", 1)[0]
    number = _short(r)
    short = f"About {number or 'the open query'}: {question}"
    return Named(f"About {number or 'the open query'} ({words}): {question}" if words else short, short, number, words, held)


def _only_number(words: str) -> bool:
    from . import technical_query_about as about

    return about.only_a_number(words)


def answer(question: str, *, user_id: str | None = None, is_admin: bool = False, readable: frozenset[str] | None = None, about: str | None = None, reader: Reader | None = None, replying: bool = False) -> dict | None:
    """The chat answer to a question about the technical queries themselves (None: not one). `readable`: the files the person may open,
    their query attachments included; a deadline from any other file is not told. `about`: the query open beside the assistant, which
    "it" and "this" mean. `replying`: the app's last turn asked something back. `reader`: Claude reads a question the word rules cannot place whole (`chat_query_reader`); code still counts."""
    from . import chat_stream, technical_queries

    text = _spelled(_norm(question))
    today = inbox.today()
    if not technical_queries.enabled():
        return None
    guessed: list[tuple[str, str]] = []
    _spelled(_norm(question), guessed)
    told = _by_rules(question, text, today, user_id, is_admin, readable, about)
    # an answer to what the app asked back is read together with it, or "the overdue ones" loses its "CFCs"; a whole new question is not one
    replying = replying and reader is not None and not (told is not None and told[1] and _NOUN.search(text) and len(text.split()) > 3)
    if told is not None and told[1] and not replying:
        # every word is one the rules know, or was put right towards one: code answers at once, and says what it put right. Claude's reading of
        # "how many cfc still pendng" took ten seconds (live, 25 Dec 2026).
        return _with_guesses(told[0], guessed)
    if not replying and told is None and _others_know(question, text):
        return None  # a count of the library or a question for the contract: neither needs the form
    if reader is not None and (replying or _may_be_ours(question, text, about)):
        form = reader(question, bool(about))
        if form is not None:
            return _from_form(question, form, user_id, is_admin, readable, about, today)
        if chat_stream.cancelled():
            return {**_result(question, []), "query_records": None, "answer_type": "cancelled", "answer": None, "reason": "stopped by the reader", "cancelled": True}
    if told is None:
        return None
    return _with_guesses(told[0], guessed)


def _with_guesses(out: dict, guessed: list[tuple[str, str]]) -> dict:
    """The answer with the words it was read by: nobody confirmed the guess, so it is said."""
    if guessed:
        note = "I read " + ", ".join(f"\u201c{a}\u201d as \u201c{b}\u201d" for a, b in dict(guessed).items()) + "."
        out["answer"] = f"{out['answer']}\n\n{note}"
        if out.get("query_records"):
            out["query_records"]["summary"] += f"\n{note}"
    return out


def _others_know(question: str, text: str) -> bool:
    """Whether another way answers it without Claude's reading of the form: the library's own count, or the papers of the contract."""
    from . import chat_agentic, chat_counts

    if chat_counts.asked(text) is not None:
        return True
    return not (_NOUN.search(text) or _COUNT.search(text)) and chat_agentic.asks_the_papers(question)


def library_count(question: str, **who) -> dict | None:
    """`chat_counts.answer`, with the spelling put right where the typed words are no count ("how many contarct we have")."""
    from . import chat_counts, corpus

    if (out := chat_counts.answer(question, **who)) is not None or corpus.inventory_question(question) is not None:
        return out  # the library's own list reads this spelling itself and says how many there are of each kind
    guessed: list[tuple[str, str]] = []
    text = _spelled(_norm(question), guessed)
    out = chat_counts.answer(text, **who) if text != _norm(question) else None
    return None if out is None else _with_guesses(out, guessed)


#: Where a second question begins: "how many TQs came and how many are answered", "... and which are late".
_SECOND = re.compile(r"\s+(?:(?:and|also|then|plus)\s+)*(?=how\s+many\b)|\s+(?:and|also|then|plus)\s+(?:also\s+)?(?=(?:which|what)\b)")


def _halves(text: str) -> tuple[str, str, bool] | None:
    """The two questions of one line, the second with the queries of the first named in it, and whether it asks only about those of the first
    ("how many of them") (None: it is one question, or more than two)."""
    cuts = [m for m in _SECOND.finditer(text) if m.start()]
    noun = _NOUNS.search(text)
    if len(cuts) != 1 or not noun or noun.start() >= cuts[0].start():
        return None
    first, second = text[: cuts[0].start()], text[cuts[0].end() :]
    if not _COUNT.search(first) and not re.match(r"(?:which|what|show|list|give)\b", first):
        return None
    of_them = False
    if not _NOUN.search(second):
        lead = re.match(r"(how\s+many|which|what)(\s+(?:ones?|of\s+(?:them|these|those)))?(?:\s+(?:are|is)\s+(?:they|those|these|it))?(?:$|\b)", second)
        if not lead:
            return None
        of_them = bool(lead[2]) or lead[0] == second  # "... and which"
        second = f"{lead[1]} {noun[0]} {second[lead.end() :].strip()}"
    return first, second, of_them


def _narrow(got: Asked) -> bool:
    """Whether a condition is said (that it was received, with no time, is none)."""
    return bool(got.statuses or got.period or got.contractor or got.discipline or got.mine or got.by)


def _apart(first: Asked, second: Asked, own: bool) -> bool:
    """Whether the two halves can only be read as two counts on their own. "How many TQs are late and how many CFCs" may mean the late CFCs, and
    "... and how many from Sample Steel" the late ones of that firm: such a line is never split here. `own`: the second names its own kind."""
    if own and (first.contractor, first.discipline, first.mine, first.by) != (second.contractor, second.discipline, second.mine, second.by):
        return False  # "how many TQs from Sample Steel and how many CFCs are late": that firm's CFCs, or everybody's?
    if own:
        return _narrow(first) == _narrow(second) and not (first.received and not first.period and _narrow(second))
    if not _narrow(first):
        return True
    where_it_stands = bool(second.statuses) and set(second.statuses) <= _NOW and not (second.period or second.contractor or second.discipline or second.mine or second.by)
    return where_it_stands and not (first.contractor or first.discipline or first.mine or first.by)


def _both(question: str, text: str, rows: list[_Row], user_id: str | None, is_admin: bool, today: date) -> dict | None:
    """Two questions in one line, each counted on its own (None: not two, or one of them is not placed whole)."""
    if (halves := _halves(text)) is None:
        return None
    records = [r.row for r in rows if not r.test]
    first, second = (asked(half, records, today) for half in halves[:2])
    if any(g is None or g.left or g.todo or g.one or g.reference or g.pick for g in (first, second)):
        return None
    own = bool(_NOUN.search(text[_SECOND.search(text).end() :]))
    if halves[2] and not (_narrow(second) or second.received):  # "how many are late and which": the first count, named
        first.listing = True
        return _counted(question, first, rows, user_id, is_admin, today)
    theirs: list[_Row] = []
    if halves[2]:  # "how many of them are open": counted among those of the first question only
        a = _counted(question, first, rows, user_id, is_admin, today, theirs)
        b = _counted(question, second, theirs, user_id, is_admin, today)
        words = b["query_records"]["summary"].split("\n")
        summary = "\n".join([f"Of those, {words[0]}", *words[1:]])
        b = {**b, "answer": summary + b["answer"][len(b["query_records"]["summary"]) :], "query_records": {**b["query_records"], "summary": summary, "view": None, "view_count": None}}
    else:
        if not _apart(first, second, own):
            return None
        second.whenever = bool(first.period) and not own  # every late one, not only those that came in that time: it says so
        a, b = (_counted(question, g, rows, user_id, is_admin, today) for g in (first, second))
    if not a["query_records"]["rows"] or not b["query_records"]["rows"]:
        holds = b if b["query_records"]["rows"] else a
    else:
        holds = a if first.listing and not second.listing else b
    said = (a, b) if holds is b or halves[2] else (b, a)  # the list stands under the words it belongs to
    lines = list(dict.fromkeys(x for one in said for x in one["query_records"]["summary"].split("\n")))
    if first.listing and second.listing and (named := said[0]["query_records"])["rows"]:  # the screen holds one list: the other's numbers are said
        rest = len(named["rows"]) + named["more"] - FEW
        lines[1:1] = [f"By number: {', '.join(r['short'] for r in named['rows'][:FEW])}{f' and {rest} more' if rest > 0 else ''}."]
    last = _boundary(is_admin)
    summary = "\n".join([*(x for x in lines if x != last), last])
    listed = holds["answer"][len(holds["query_records"]["summary"]) :]
    records_ = {**holds["query_records"], "summary": summary, "caution": list(dict.fromkeys([*a["query_records"]["caution"], *b["query_records"]["caution"]])),
                "how": list(dict.fromkeys([*a["query_records"]["how"], *b["query_records"]["how"]]))}  # fmt: skip
    return {**holds, "answer": summary + listed, "query_records": records_}


#: "... and which comes first", "... and which should we answer first" after a question that lists: the same list, the first one named.
_WHICH_FIRST = re.compile(
    r"\s+(?:(?:and|then|so)\s+)*(?:which|what)(?:\s+(?:one|ones|of\s+(?:them|these|those)))?\s+(?:comes?|goes|is|should|must|do|shall|needs?|has|to)\b(?:\s+(?:be|we|i|to|do|done|answer|answered|handle|handled|come|go|act|on|start|started|with|urgent|most)){0,4}\s+first\b"
    r"(?:\s+(?:today|now|please|pls))*$"
)
#: Who must act: a person, not a query, is asked for. The queries are named, or "act" alone is asked; never "this", never a paper's subject.
_WHO_ACTS = re.compile(
    r"^(?:(?:so|ok|and|then|please|pls|tell\s+me)\s+)*who\s+(?:must|should|shall|has\s+to|have\s+to|needs?\s+to|will|is)\s+"
    r"(?:act(?:\s+(?:first|today|now|next|please|pls))*"
    r"|(?:act\s+on|work\s+on|reply\s+to|answer|responsible\s+for|in\s+charge\s+of)(?:\s+(?:the|our|all|open|late|overdue|waiting|and|of))*\s+(?:tqs|cfcs|iqs|queries|questions|ones)(?:\s+(?:and|tqs|cfcs|iqs|first|today|now|please|pls))*)$"
)
#: The same of the one query open beside the assistant, and of nothing else ("for the hydrotest in this" asks its papers).
_WHO_FOR_THIS = re.compile(
    r"^(?:(?:so|ok|and|then|please|pls|tell\s+me)\s+)*who\s+(?:must|should|shall|has\s+to|have\s+to|needs?\s+to|will|is)\s+"
    r"(?:act\s+on|work\s+on|reply\s+to|answer|responsible\s+for|in\s+charge\s+of|assigned\s+to)\s+(?:it|(?:this|the|that)(?:\s+open)?(?:\s+(?:query|question|tq|cfc|iq|one))?)(?:\s+(?:now|today|first|please|pls))*$"
)
#: "which one is most urgent", "most urgent tq", "what is the most urgent cfc now".
_MOST_URGENT = re.compile(
    r"^(?:(?:so|ok|and|then|please|pls|tell\s+me|show\s+me)\s+)*(?:(?:which|what)\s+)?(?:one\s+)?(?:(?P<kind>tqs?|cfcs?|iqs?|quer(?:y|ies))\s+)?(?:(?:is|are)\s+)?(?:the\s+)?(?:most|more)\s+urgent"
    r"(?:\s+(?P<kind2>tqs?|cfcs?|iqs?|quer(?:y|ies)|one))?(?:\s+(?:now|today|please|pls|right|for\s+us))*$"
)
#: "which TQs should I check first": the same.
_WHICH_TO_DO = re.compile(r"^(?:(?:so|ok|please|pls)\s+)*(?:which|what)\s+(?P<kind>tqs?|cfcs?|iqs?|quer(?:y|ies))\s+(?:should|must|do|shall)\s+(?:i|we)\s+(?:check|answer|do|handle|start|open|look|read|take)(?:\s+(?:with|at|on))?\s+first(?:\s+(?:now|today))*$")
_WHAT_DAY = re.compile(r"^(?:what|which)\s+(?:is\s+)?(?:(?:the\s+)?(?:date|day)\s+(?:is\s+)?(?:it\s+)?(?:today|now)|(?:the\s+)?today(?:\s+s)?\s+(?:date|day)|(?:date|day)\s+is\s+it)$")


def _people() -> dict[str, str]:
    return {i: name for i, name in connect().execute("SELECT id, display_name FROM users") if name}


def _start_with(out: dict, r: _Row) -> dict:
    """The answer with the one to begin with said first."""
    first = f"Start with **{_ref(r)}**: {_status_words(r.status).lower()}{', ' + when if (when := _when(r)) else ''}. {_next_step(r)}."
    return out | {"answer": f"{first}\n{out['answer']}", "query_records": out["query_records"] | {"summary": f"{first}\n{out['query_records']['summary']}"}}


def _who_acts(question: str, text: str, every: list[_Row], is_admin: bool) -> dict:
    """Who must act: the person a query is assigned to, where the app holds one; nobody is guessed."""
    kinds = tuple(k for k in KINDS if re.search(rf"\b{k.lower()}s\b", text))
    pool = [r for r in every if not r.test and r.owed and (not kinds or str(r.row.get("ref_type") or "").upper() in kinds)]
    if re.search(r"\b(?:late|overdue)\b", text):
        what, rows = "overdue", [r for r in pool if _has(OVERDUE, r)]
    elif re.search(r"\bopen\b", text):
        what, rows = "still open", pool
    elif re.search(r"\bwaiting\b", text):
        what, rows = "for an engineer to check", [r for r in pool if r.status == inbox.AWAITING]
    else:
        what, rows = "overdue, due today or for an engineer to check", [r for r in pool if _has(OVERDUE, r) or r.line["days_left"] == 0 or r.status == inbox.AWAITING]
    rows.sort(key=_soonest)
    if not rows:
        return _result(question, [f"{'No ' + ' or '.join(kinds) if kinds else 'No contractor question'} is {what} now, so nobody has to act on that.", _boundary(is_admin)])
    names = _people()
    held = Counter(names[r.row["assignee_user_id"]] for r in rows if r.row.get("assignee_user_id") in names)
    without = len(rows) - sum(held.values())
    lines = [f"**{_n(len(rows), kinds)}** {what}{_by_kind(rows, kinds)}."]
    lines += [f"- {name}: {n} assigned" for name, n in held.most_common()]
    if without:
        which = "None of them has a" if not held else f"{without} of them {'has' if without == 1 else 'have'} no"
        lines.append(f"{which} responsible person recorded, so I cannot say who must act{' on those' if held else ''}. The most urgent stand first.")
    if any(_has(OVERDUE, r) or r.status == inbox.APPROVED for r in rows):
        lines.append(_MAY_NOT_KNOW)
    lines += _on_record([r for r in every if not r.test and (not kinds or str(r.row.get("ref_type") or "").upper() in kinds)])
    return _result(question, [*lines, *_tests(every), _boundary(is_admin)], rows, start=START if len(rows) > START else 0)


def _by_rules(question: str, text: str, today: date, user_id: str | None, is_admin: bool, readable: frozenset[str] | None, about: str | None) -> tuple[dict, bool] | None:
    """(the answer read by the word rules, whether every word of the question has its place)."""
    if _WHAT_DAY.match(text):
        return _asks_back(question, f"Today is {today:%A}, {_date(today)} (Saudi time)."), True
    if about and _WHO_FOR_THIS.match(text):
        rows = _rows(user_id, is_admin, readable)
        if here := [r for r in rows if r.row["id"] == about]:
            name = _people().get(here[0].row.get("assignee_user_id") or "")
            out, line = _one("status", Asked(), rows, here), f"It is assigned to {name}." if name else "No responsible person is recorded for it."
            return out | {"question": question, "answer": f"{line}\n{out['answer']}", "query_records": out["query_records"] | {"summary": f"{line}\n{out['query_records']['summary']}"}}, True
    if urgent := _MOST_URGENT.match(text) or _WHICH_TO_DO.match(text):  # the list of what is open, and the one to begin with
        kind = urgent.groupdict().get("kind") or urgent.groupdict().get("kind2") or "one"
        text = f"which {kind.replace('one', 'queries')} are open and which comes first"
    if _WHO_ACTS.match(text):
        return _who_acts(question, text, _rows(user_id, is_admin, readable), is_admin), True
    first = _WHICH_FIRST.search(text)
    if first and first.start():  # "what is late and which comes first": the same list, and the one to begin with
        text = text[: first.start()]
        rows = _rows(user_id, is_admin, readable)
        got = asked(text, [r.row for r in rows if not r.test], today)
        if got is None or got.left or got.by or got.one or got.reference or got.pick:
            return None
        found: list[_Row] = []
        got.listing = True
        out = _todo(question, rows, is_admin, got.unused, found) if got.todo else _counted(question, got, rows, user_id, is_admin, today, found)
        owed = [r for r in found if r.owed]
        return (_start_with(out, min(owed, key=_first)) if owed else out), True
    if about and _stands(question) and (points_here(question) or asked(question, None, today) is None):
        rows = _rows(user_id, is_admin, readable)
        if here := [r for r in rows if r.row["id"] == about]:
            return _one(question, Asked(), rows, here), True
    if not (_NOUN.search(text) or _ONE.search(text) or _TODO.match(text) or _FULL.search(question or "") or asked(question, None, today)):
        return None  # no database read for a question that is not about the queries
    from . import chat_records

    if chat_records.kind_of(question) == chat_records.WAITING_EVIDENCE:
        return None  # Chat's own records answer (its switch is on) keeps this question
    rows = _rows(user_id, is_admin, readable)
    if (two := _both(question, text, rows, user_id, is_admin, today)) is not None:
        return two, True
    got = asked(question, [r.row for r in rows if not r.test], today)
    if got is None:
        return None
    if got.todo:
        return _todo(question, rows, is_admin, got.unused), True
    if got.one or got.reference:
        return _one(question, got, rows), True
    return _counted(question, got, rows, user_id, is_admin, today), not got.left


#: Words that make a question worth reading as one about the queries, once the rules could not place all of it.
_OURS_PERHAPS = re.compile(
    r"\b(?:how\s+many|contractors?|repl(?:y|ies)|answered|questions?|letters?|pending|waiting|late|overdue|due|new|today|yesterday|tomorrow|week|month|approv\w*|sen[dt]|came|received|wise)\b"
)


_PAPERS_TOO = frozenset(["agreement", "annex", "appendix", "exhibit", "spec", "specs", "code", "codes", "saes", "samss", "iso", "api", "asme", "nace", "astm", "iec", "nfpa", "ieee"])
NOT_READ = (
    "I could not read this as a count or a list, and Claude, which reads the rest, cannot be asked now. "
    "Try a full sentence, such as \u201cHow many CFCs are for an engineer to check?\u201d, or ask again a little later."
)


def not_read(question: str) -> dict | None:
    """What is said at once for two or three words that name the queries and nothing else ("tq cnt"), when no count could place them and
    Claude is not connected: nobody should wait on a search for that. Any longer question, a number, a paper or a standard goes on to the
    search as before (None): there may be a passage for it."""
    from . import chat_records, standard_ids, technical_queries

    text = _spelled(_norm(question))
    words = text.split()
    if not technical_queries.enabled() or len(words) > 3 or set(words) & (_DOCUMENT_WORDS | _PAPERS_TOO) or not _NOUN.search(text) or re.search(r"\d", question):
        return None
    if standard_ids.cited_standards(question):
        return None
    return None if chat_records.kind_of(question) is not None else _asks_back(question, NOT_READ)


def _may_be_ours(question: str, text: str, about: str | None) -> bool:
    """Whether the reader is worth asking: a short question, in the words of counting and dates, not about what papers say."""
    words = text.split()
    if not 1 < len(words) <= 30:
        return False
    if _NOUN.search(text) or _ONE.search(text) or _FULL.search(question or ""):
        return True
    return not set(words) & _DOCUMENT_WORDS and bool(_OURS_PERHAPS.search(text) or (about and _HERE.search(text)))


_FORM_STATUS = {"open": OPEN, "not_approved": UNAPPROVED, "awaiting_approval": inbox.AWAITING, "approved_not_sent": inbox.APPROVED, "sent": inbox.SENT, "closed": inbox.CLOSED,
                "overdue": OVERDUE, "no_deadline": UNDATED, "deadline_to_confirm": CONFIRM, "draft": inbox.DRAFT, "in_progress": inbox.IN_PROGRESS, "failed": inbox.FAILED,
                "reply_on_record": inbox.ON_RECORD}  # fmt: skip
#: What only an open query can be: one sent or closed owes nothing more, and its deadline is no longer kept.
_OF_OPEN_ONES = frozenset([OPEN, UNAPPROVED, OVERDUE, UNDATED, CONFIRM, DUE])
_FORM_DETAIL = {"who_approved": "who approved it", "who_sent": "who sent it", "can_send": "can I send it"}


def _cannot_both(statuses: Iterable[str]) -> str:
    """Conditions the one status and the deadline kept of a query cannot show together, in words ("" when they can): "sent and not closed"
    may well exist, so neither a 0 nor "there is none" would be true."""
    said = set(statuses)
    clash = said & _PLAIN_STATUS if len(said & _PLAIN_STATUS) > 1 else set()
    if (done := said & {*inbox.DONE, inbox.ON_RECORD}) and said & _OF_OPEN_ONES:
        clash |= done | said & _OF_OPEN_ONES
    if {UNAPPROVED, inbox.APPROVED} <= said:
        clash |= {UNAPPROVED, inbox.APPROVED}
    if said & {OVERDUE, DUE} and said & {UNDATED, CONFIRM}:
        clash |= said & {OVERDUE, DUE, UNDATED, CONFIRM}
    return " and also ".join(_SAID.get(x, "with a deadline") for x in sorted(clash))


#: One discipline's name and the code the records hold for it both begin it ("process" and PRO); two names together are no name.
_DISCIPLINES = ("ARCHITECTURAL", "CIVIL", "ELECTRICAL", "HVAC", "INSTRUMENTATION", "MECHANICAL", "METALLURGY", "PIPING", "PROCESS", "SAFETY", "STRUCTURAL", "TELECOMMUNICATION")


def _asks_back(question: str, words: str) -> dict:
    return {**_result(question, [words]), "query_records": None, "answer_type": "guidance"}


def _from_form(question: str, form, user_id: str | None, is_admin: bool, readable: frozenset[str] | None, about: str | None, today: date) -> dict | None:
    """The answer to a question Claude read into the form (`chat_query_reader`): counted here, over the queries the person may see."""
    if form.about == "other":
        return None
    if form.about == "unclear":
        return _asks_back(question, form.ask_back)
    rows = _rows(user_id, is_admin, readable)
    narrowed = bool(form.statuses or form.kinds or form.days_of or form.contractor or form.discipline or form.mine)
    beside = [r for r in rows if r.row["id"] == about] if form.about == "open_query" else []
    if beside and form.number and not _is_number(beside[0], form.number):
        beside = []  # another query is named: that one is meant
    if form.number or form.about == "open_query":
        if not (form.number or beside):
            return None
        if form.not_held:
            return None  # it asks more than where the query stands: its papers answer
        if form.want not in ("one", "count", "list") or (form.want != "one" and narrowed):
            return _asks_back(question, _ABOUT_ONE_OR_ALL)  # one query, or a count over many: the form says both
        return _one(_FORM_DETAIL.get(form.detail, "status"), Asked(one=form.number), rows, beside) | {"question": question}
    if form.want == "what_first" and not (narrowed or form.not_held):
        return _todo(question, rows, is_admin) | {"question": question}
    got = Asked(count=form.want == "count", listing=form.want in ("list", "newest", "oldest", "what_first"), kinds=form.kinds, mine=form.mine)
    got.by = {"per_contractor": "contractor", "per_status": "status", "per_discipline": "discipline", "per_month": "month", "per_kind": "kind"}.get(form.want)
    if form.want in ("newest", "oldest"):
        got.pick = (form.want, 1)
    left = [form.not_held] if form.not_held else []
    statuses = [value for name, value in _FORM_STATUS.items() if name in form.statuses]
    event = {"approved": inbox.APPROVED, "sent": inbox.SENT, "closed": inbox.CLOSED}.get(form.days_of)
    if event == inbox.APPROVED and not (form.first or form.last) and statuses:
        event, statuses = None, [inbox.APPROVED, *statuses]  # "approved and late": how it stands, no day of approval was named
    if form.want == "what_first" and not statuses and not event:
        statuses = [OPEN]  # what is sent or closed needs nobody
    if form.want == "per_month" and not event and set(statuses) & set(_EVENTS):
        left.append(f"{' and '.join(_SAID.get(x, x.lower()) for x in statuses)}, per month")  # the month it came, or the month it was done?
    if form.days_of and (event or form.first or form.last):
        got.ever = not (form.first or form.last)  # "approved so far": every day up to today
        first, last = form.first or date.min, today if got.ever else form.last
        got.period = Period(first, last, _said(first, last))
        if form.days_of == "came":
            got.received = True
        elif form.days_of == "deadline":
            statuses.append(DUE)
            if OVERDUE in statuses:
                left.append("overdue, with a date of its own")
            elif form.last and form.last < today:
                left.append(f"due {got.period.words}")
        elif set(statuses) - ({event} & set(inbox.DONE)):  # "approved this week, not sent yet": the step and the standing are two counts
            left.append(f"{form.days_of} {got.period.words}")
        else:
            statuses = [event]
    if form.contractor:
        names = {_firm(v): str(v) for r in rows if not r.test for v in (r.row.get("contractor_name"), r.row.get("contractor_code")) if v}
        wanted = _firm(form.contractor)
        hits = {k for k in names if k == wanted} or {k for k in names if set(wanted.split()) <= set(k.split())} or set(difflib.get_close_matches(wanted, names, n=2, cutoff=0.8))
        if len(hits) == 1:
            got.contractor = names[hits.pop()]
        else:
            left.append(f"from {form.contractor}")
    if form.discipline.lower() == "none":
        got.blank = True
    elif form.discipline:
        codes = {str(r.discipline).upper(): r.discipline for r in rows if r.discipline and not r.test}
        said = form.discipline.upper()
        near = [c for c in codes if min(len(c), len(said)) >= 3 and any(name.startswith(said) and name.startswith(c) for name in _DISCIPLINES)]
        got.discipline = codes.get(said) or (codes[near[0]] if len(near) == 1 else None)
        if got.discipline and said not in codes:
            got.read_as = f"I read \u201c{form.discipline}\u201d as discipline {got.discipline}."
        if got.discipline is None:
            left.append(f"of discipline {form.discipline}")
    got.statuses, got.left = tuple(dict.fromkeys(statuses)), tuple(left)
    if not (got.count or got.by):
        got.listing = True
    return _counted(question, got, rows, user_id, is_admin, today)


_ABOUT_ONE_OR_ALL = "Do you mean where this one query stands, or a count of all the queries like it?"


def _is_number(r: _Row, number: tuple[str, int]) -> bool:
    kind, digits = str(r.row.get("ref_type") or "").upper(), str(r.row.get("ref_number") or "")
    return digits.isdigit() and (kind, int(digits)) == number


def _soonest(r: _Row) -> tuple:
    """The most urgent first, in the Dashboard's own order: the longest late, then by its id; those with no date last, by the day they came."""
    left = r.line["days_left"]
    return (left is None, left or 0, r.row["id"] if left is not None else str(r.came or date.max), r.row["id"])


def _first(r: _Row) -> tuple:
    """The same for a list that holds finished ones too: they come after every open one."""
    left = r.line["days_left"]
    # among those with no date, a reply that only waits for an engineer's check comes before one that must still be written
    return (not r.owed, left is None, left or 0, left is None and r.status != inbox.AWAITING, *_soonest(r))


#: How many a "what first" answer names before the rest (owner, 24 Dec 2026: the long approval list told nobody where to begin).
START = 3


def _not_used(time: str) -> list[str]:
    return [f"This is how it stands today; \u201c{time}\u201d does not narrow it. For the ones with a date in that time, ask \u201cwhat is due {time}\u201d."] if time else []


def _todo(question: str, every: list[_Row], is_admin: bool, unused: str = "", found: list[_Row] | None = None) -> dict:
    """`found`, here and in `_counted`, takes the queries the answer is about."""
    rows = [r for r in every if not r.test]
    late = [r for r in rows if _has(OVERDUE, r)]
    waiting = sorted((r for r in rows if r.status == inbox.AWAITING), key=_first)
    today = [r for r in rows if r.line["days_left"] == 0]
    person = [r for r in rows if r.status not in (*inbox.DONE, inbox.AWAITING) and not r.line["next_action"].startswith("Wait")]
    first = sorted({r.row["id"]: r for r in [*late, *today, *waiting, *person]}.values(), key=_first)
    if not first:
        return _result(question, ["No contractor question needs you now.", _boundary(is_admin)])
    parts = [(len(late), "overdue"), (len(today), "due today"), (len(waiting), "for an engineer to check"), (len(person), "to finish or check")]
    said = ", ".join(f"{n} {words}" for n, words in parts if n)
    lines = [f"{_n(len(first), ())} need{'s' if len(first) == 1 else ''} a person: {said}. The most urgent come first."]
    if not waiting and re.search(r"\bapprov|\bengineer", _norm(question)):
        lines = ["No written reply waits for an engineer now.", f"{_n(len(first), ())} {'needs' if len(first) == 1 else 'need'} a person for another reason: {said}."]
    elif waiting and re.search(r"\bapprov|\bengineer", _norm(question)):
        others = len(first) - len(waiting)
        first = waiting
        lines = [f"**{_n(len(waiting), ())}** {'has a reply' if len(waiting) == 1 else 'have replies'} for an engineer to check{_by_kind(waiting, ())}, the most urgent first."]
        if due := sum(1 for r in waiting if _has(OVERDUE, r)):
            lines.append(f"{'It is' if due == len(waiting) == 1 else 'All of them are' if due == len(waiting) else f'{due} of them ' + ('is' if due == 1 else 'are')} overdue.")
        if others:
            lines.append(f"{others} more {'needs' if others == 1 else 'need'} a person for another reason: ask \u201cwhat needs my attention\u201d.")
    elif sum(n for n, _ in parts) > len(first):
        lines.append("One query can be in more than one of these groups.")
    if any(r.status == inbox.APPROVED or _has(OVERDUE, r) for r in first):
        lines.append(_MAY_NOT_KNOW)
    lines += [*_not_used(unused), *_tests(every)]
    if found is not None:
        found += first
    lines.append(f"This covers the contractor questions (TQs and CFCs) only, not reviews. {_boundary(is_admin)}")
    return _result(question, lines, first, view="waiting" if waiting else None, view_count=sum(1 for r in every if r.status == inbox.AWAITING and not r.test) if waiting else None,
                   start=START if len(first) > START else 0)


def _one(question: str, got: Asked, rows: list[_Row], here: list[_Row] = ()) -> dict:
    from .technical_query_subject import parse

    if here:
        found, name = here, _short(here[0]) or "This query"
    elif got.reference:
        key = (parse(got.reference) or {}).get("reference")
        found = [r for r in rows if str(r.row.get("ref_key") or "").upper() == key]
        name = got.reference
    else:
        kind, number = got.one
        found = [r for r in rows if _is_number(r, got.one)]
        name = f"{kind}-{number}"
    if not found:
        return _result(question, [f"There is no {name} among the queries you may see."])
    if len(found) > 1:
        whole = {(str(r.row.get("ref_key") or "").upper().split("-")[0], str(r.row.get("contractor_code") or "").upper()) for r in found}
        why = ", from different projects or contractors" if len(whole) == len(found) else ". They may be the same question recorded twice" if len(whole) == 1 else ". Some may be the same question recorded twice"
        return _result(question, [f"{len(found)} queries have the number {name}{why}:"], found)
    r = found[0]
    line = r.line
    came = f"The app opened it from a library paper on {_date(r.came)}." if r.loaded else f"It came on {_date(r.came)}." if r.came else "The day it came is not recorded."
    if line["follow_up_at"]:
        came += f" The latest follow-up came on {_date(inbox.saudi_day(line['follow_up_at']))}."
    lines = [f"{name} is **{_status_words(r.status).lower()}**. {came}", *([words] if (words := _record_words(r)) else [])]
    if r.owed and not line["next_action"].startswith("Wait") and re.search(r"\b(?:can|may|could|should|ready)\b.*\bsend\b|\bready\b", _spelled(_norm(question))):
        lines.insert(0, f"The reply is approved, so it can be sent. {_MAY_NOT_KNOW}" if r.status == inbox.APPROVED else "Not yet: an engineer has not approved the reply.")
    if r.owed:
        note = f" {line['deadline_note'].rstrip('.')}." if line["deadline_note"] else ""
        lines.append(f"Deadline: {_when(r)}.{note}")
    done = [f"{word} on {_date(max(days))}" for status, word in ((inbox.APPROVED, "approved"), (inbox.SENT, "sent"), (inbox.CLOSED, "closed")) if (days := _event_days(status).get(r.row["id"]))]
    if done:
        again = r.owed and r.status != inbox.APPROVED and any(d.startswith("approved") for d in done)
        lines.append(f"It was {', '.join(done)}{', then opened again: the reply as it is now is not approved' if again else ''}.")
    lines.append(f"Next step: {_next_step(r)}.")
    if sender := r.row.get("contractor_name") or r.row.get("contractor_code"):
        lines.append(f"From: {sender}.")
    if re.search(r"\bwho\b", _norm(question)) and (did := re.search(r"\b(?:approved?|sent|send|closed?|answered)\b", _norm(question))):
        row = connect().execute("SELECT u.display_name FROM query_decisions d JOIN users u ON u.id=d.actor_user_id WHERE d.query_id=? AND d.decision='approve' ORDER BY d.created_at DESC LIMIT 1", (r.row["id"],)).fetchone()  # fmt: skip
        if did[0].startswith("approve"):
            lines.insert(1, f"Last approved by {row['display_name']}." if row and row["display_name"] else "Nobody is recorded as having approved it.")
        elif r.owed and did[0] in ("sent", "send"):  # nothing of ours has gone out: who sent the question is meant
            lines.insert(1, f"The question came from {sender}. The app has no record of sending our reply." if sender else "The record does not name who sent the question. The app has no record of sending our reply.")
        else:
            lines.insert(1, "The record does not say who did that.")
    return _result(question, lines, found)


def _counted(question: str, got: Asked, every: list[_Row], user_id: str | None, is_admin: bool, today: date, found: list[_Row] | None = None) -> dict:
    kinds = got.kinds
    of_kind = [r for r in every if not kinds or str(r.row.get("ref_type") or "").upper() in kinds]
    rows = [r for r in of_kind if not r.test]
    if not got.left and (clash := _cannot_both(got.statuses)):
        return _result(question, [
            f"I keep one status for each query, so I cannot count \u201c{clash}\u201d together and I give no number for it. Ask for each on its own, or for \u201cqueries by status\u201d.",
            f"In all there are {_n(len(rows), kinds)}{_by_kind(rows, kinds)}. {_boundary(is_admin)}",
        ])  # fmt: skip
    if got.left:
        return _result(question, [
            f"I could not work out this part of your question: \u201c{' '.join(got.left)}\u201d, so I give no number for it.",
            f"In all there are {_n(len(rows), kinds)}{_by_kind(rows, kinds)}. {_boundary(is_admin)}",
            "I can count them by date received, deadline, status, contractor and discipline.",
        ]) | {"part_unread": True}  # fmt: skip
    if got.mine and not user_id:
        return _result(question, ["Nobody is signed in, so I do not know which queries are assigned to you.", f"In all there are {_n(len(rows), kinds)}{_by_kind(rows, kinds)}. {_boundary(is_admin)}"])
    if got.period and DUE not in got.statuses and got.period.first > today:
        return _result(question, [f"That time has not come yet ({got.period.words}), so nothing can have come in or been done in it. For the deadlines ahead, ask \u201cwhat is due\u201d with the same days."])
    where: list[str] = []
    if got.mine:
        rows = [r for r in rows if user_id and r.row.get("assignee_user_id") == user_id]
        where.append("assigned to you")
    if got.contractor:
        rows = [r for r in rows if _same_firm(r.row, got.contractor)]
        where.append(f"from {got.contractor}")
    if got.discipline:
        rows = [r for r in rows if r.discipline == got.discipline]
        where.append(f"of discipline {got.discipline}")
    if got.blank:
        rows = [r for r in rows if not r.discipline]
        where.append("with no discipline recorded")
    scoped = rows  # before any time or status: what the notes below are said of
    notes: list[str] = []
    statuses = [s for s in got.statuses if s != DUE] if len(got.statuses) > 1 and OVERDUE in got.statuses else list(got.statuses)
    if UNAPPROVED in statuses and OPEN in statuses:
        statuses.remove(OPEN)  # what is open and not approved is open
    period, event, split = got.period, None, ""
    happened: dict[str, set[date]] = {}
    if got.ever and len(statuses) == 1 and statuses[0] in _EVENTS:
        period = Period(date.min, today, _said(date.min, today))
    if period and DUE in statuses:
        late = sum(1 for r in rows if _has(OVERDUE, r) and all(_has(s, r) for s in statuses if s not in (DUE, OVERDUE)))
        rows = [r for r in rows if r.line["deadline"] and r.line["days_left"] is not None and _in(date.fromisoformat(r.line["deadline"]), period) and (r.line["days_left"] >= 0 or period.first == date.min)]
        where.append("due " + (period.words if period.last else f"from {_date(period.first)} on") + (", the overdue ones included" if period.first == date.min else " and not overdue yet" if period.first < today <= (period.last or today) else ""))
        if late and period.first > date.min:
            notes.append(f"{late} more {'is' if late == 1 else 'are'} already overdue.")
        statuses.remove(DUE)
    # what has happened ends today: "this month" is said as "since 1 Dec", never "to 31 Dec"
    past = _said(period.first, None if period.last and period.last > today >= period.first > date.min and period.first != period.last else period.last) if period else ""
    if period and DUE in got.statuses:
        pass
    elif period and not got.received and len(statuses) == 1 and statuses[0] in _EVENTS:
        event = statuses.pop()
        happened = _event_days(event)
        rows = [r for r in rows if any(_in(d, period) for d in happened.get(r.row["id"], ())) or (got.ever and r.status == event)]
        where.append(f"{_EVENTS[event]} {past}")
        if got.answered and got.ever and event == inbox.SENT and (elsewhere := [r for r in scoped if r.status == inbox.ON_RECORD and r not in rows]):
            split = f"Sent by the app: {len(rows)}. With a reply on record that went out another way: {len(elsewhere)}."
            rows, where = [*rows, *elsewhere], [*where[:-1], "answered so far"]
            scoped = [r for r in scoped if r not in elsewhere]  # said above, not a second time below
        if not got.ever:
            notes.append("Counted by the day it was done, not the day the query came.")
        if event == inbox.APPROVED and (again := sum(1 for r in rows if r.owed and r.status != inbox.APPROVED)):
            notes.append(f"{again} of these {'was' if again == 1 else 'were'} opened again since and {'is' if again == 1 else 'are'} not approved now.")
        if not got.ever and (unknown := sum(1 for r in scoped if r.status == event and r.row["id"] not in happened)):
            notes.append(f"{unknown} more {'has' if unknown == 1 else 'have'} this status with no day recorded.")
    elif period:
        rows = [r for r in rows if _in(r.came, period)]
        where.append(f"received {past}")
        older = [r for r in scoped if r not in rows and r.line["follow_up_at"] and _in(inbox.saudi_day(r.line["follow_up_at"]), period)]
        if older and not statuses:
            notes.append(f"{len(older)} older {'one' if len(older) == 1 else 'ones'} also had a new e-mail in that time.")
        if undated := sum(1 for r in scoped if r.came is None):
            notes.append(f"{undated} {'has' if undated == 1 else 'have'} no readable date and {'is' if undated == 1 else 'are'} not counted.")
    before, unsure = rows, ""
    if not got.pick and (not statuses or inbox.SENT in (*statuses, event) or set(statuses) & {*_OF_OPEN_ONES, inbox.AWAITING, inbox.APPROVED}):
        notes += _on_record(before if event is None else scoped)
    if len(statuses) > 1:  # "overdue, waiting for approval": both must hold (two plain statuses were refused)
        rows = [r for r in rows if all(_has(s, r) for s in statuses)]
        where.append(" and ".join(_SAID.get(s, "with a deadline") for s in statuses))
    elif statuses:
        rows = [r for r in rows if _has(statuses[0], r)]
        where.append(_SAID.get(statuses[0], "with a deadline"))
    if period and event is None and DUE not in got.statuses and (statuses or got.by) and (loaded := sum(1 for r in rows if r.loaded)):
        notes.append(f"{loaded} of these {'was' if loaded == 1 else 'were'} opened by the app from a library paper, not an e-mail, so {'its' if loaded == 1 else 'their'} date is the day the app opened {'it' if loaded == 1 else 'them'}.")
    if set(got.statuses) & {OVERDUE, DUE}:
        among = scoped if DUE in got.statuses and period else before
        unknown = sum(1 for r in among if _has(UNDATED, r))
        if unknown and not rows and UNDATED not in statuses:
            open_ones = sum(1 for r in among if _has(OPEN, r))
            if unknown == open_ones:  # a bare 0 reads as "all is well"
                unsure = f"**Not known**: {'the one open query has' if open_ones == 1 else f'none of the {open_ones} open ones has a'}{' no' if open_ones == 1 else ''} confirmed deadline, so I cannot say."
            else:
                where.append(f"among the {open_ones - unknown} with a confirmed deadline")
                notes.append(f"For the other {'open one' if unknown == 1 else f'{unknown} open ones'} it is not known.")
        elif unknown and UNDATED not in statuses:
            notes.append(f"{unknown} open {'one has' if unknown == 1 else 'ones have'} no confirmed deadline, so {'it is' if unknown == 1 else 'they are'} not in this count.")
    if got.discipline and (blank := sum(1 for r in of_kind if not r.test and not r.discipline)):
        notes.append(f"{blank} of {sum(1 for r in of_kind if not r.test)} have no discipline recorded, so some may be missing here.")
    if inbox.SENT in (*statuses, event) and (ready := sum(1 for r in scoped if r.status == inbox.APPROVED)):
        notes.append(f"{ready} more {'is' if ready == 1 else 'are'} approved, with no sending recorded.")
    if len(statuses) == 1 and statuses[0] in (inbox.APPROVED, inbox.SENT):  # its status now; the step itself may be behind it
        done = _event_days(statuses[0])
        if gone := sum(1 for r in before if r not in rows and r.status in inbox.DONE and r.row["id"] in done):
            notes.append(f"{gone} more {'was' if gone == 1 else 'were'} {_EVENTS[statuses[0]].split()[-1]} earlier and {'is' if gone == 1 else 'are'} already {'sent or closed' if statuses[0] == inbox.APPROVED else 'closed'}.")
    by_name = bool(got.contractor) and any(_firm(r.row.get("contractor_name")) == _firm(got.contractor) for r in every if r.row.get("contractor_name"))
    if (got.contractor or got.by == "contractor") and (
        # asked by a firm's name, a query that holds only a code may be theirs too; asked by the code, or for the table, the code is enough
        nameless := sum(1 for r in every if not r.test and not (r.row.get("contractor_name") or (r.row.get("contractor_code") and not by_name)) and not (got.contractor and _same_firm(r.row, got.contractor)) and (not kinds or str(r.row.get("ref_type") or "").upper() in kinds))
    ):
        notes.append(f"{nameless} {'query has' if nameless == 1 else 'queries have'} no contractor name recorded{', so it may be missing here' if got.contractor and nameless == 1 else ', so some may be missing here' if got.contractor else ''}.")
    lines = [f"**{_n(len(rows), kinds)}** {', '.join(where) or 'in all'}{_by_kind(rows, kinds)}."]
    mailed = [r for r in rows if not r.loaded]
    how = "came by e-mail or were entered by hand" if any(r.typed for r in mailed) else "came by e-mail"
    if len(mailed) < len(rows) and not (got.statuses or got.by or got.pick) and (got.received or period or not where):
        opened = len(rows) - len(mailed)  # a paper found in the library is not a query someone sent us that day
        if period:
            lines = [f"**{_n(len(mailed), kinds)}** {how} {', '.join(where).replace('received ', '', 1)}{_by_kind(mailed, kinds)}.",
                     f"The app also opened {opened} from library papers in that time. The day {'it' if opened == 1 else 'they'} really came is not known."]  # fmt: skip
        else:
            lines.append(f"{len(mailed)} {how} and {opened} {'was' if opened == 1 else 'were'} opened by the app from library papers.")
    if split:
        lines.append(split)
    if unsure:
        lines = [unsure]
    if statuses == [OVERDUE]:
        lines += _may_have_gone(rows)
    elif rows and event is None and {OVERDUE, inbox.APPROVED} & set(statuses):
        lines.append(_MAY_NOT_KNOW)
    lines += _not_used(got.unused)
    if got.read_as:
        lines.append(got.read_as)
    if got.whenever:
        lines[0] = f"{lines[0].rstrip('.')}, whenever they came."
    if got.unnamed:
        lines.append("I read this as a question about the contractor questions (TQs and CFCs).")
    if got.by:
        days = {k: max((d for d in v if _in(d, period)), default=None) for k, v in happened.items()} if event else None
        if DUE in got.statuses:  # due per month: the month of the deadline
            days = {r.row["id"]: date.fromisoformat(r.line["deadline"]) if r.line["deadline"] else None for r in rows}
        elif got.by == "month" and got.statuses and not event and rows:
            lines.append("By the month they came:")
        lines += _table(rows, got.by, days)
    elif not where:
        counts = Counter(_status_words(r.status) for r in rows)
        if rows and not got.pick:
            lines.append("By status: " + ", ".join(f"{n} {s.lower()}" for s, n in counts.most_common()) + ".")
    lines += [*notes, *_tests([r for r in of_kind if r.test and (not period or DUE in got.statuses or event or _in(r.came, period))
                               and (not got.mine or r.row.get("assignee_user_id") == user_id) and (not got.contractor or _same_firm(r.row, got.contractor))
                               and (not got.discipline or r.discipline == got.discipline)]), _boundary(is_admin)]
    order = _soonest if (inbox.APPROVED in statuses and event is None) or set(got.statuses) & {OVERDUE, DUE, OPEN, inbox.AWAITING, UNDATED, CONFIRM, UNAPPROVED} else lambda r: (-(r.came or date.min).toordinal(), r.row["id"])
    named = sorted(rows, key=lambda r: (r.loaded and got.received, order(r))) if (got.listing and not got.by) or (where and len(rows) <= FEW and not got.by) else []
    if found is not None:  # "and which comes first": the one named first stands first
        found += rows
        named = sorted(named, key=_first)
    if got.pick:
        def on(r: _Row) -> str:
            return str(max(happened.get(r.row["id"], {None}), key=str) or "") if event else str(r.line["received_at"] or "")

        dated = sorted((r for r in rows if on(r)), key=lambda r: (on(r), r.row["id"]), reverse=got.pick[0] == "newest")
        named = dated[: got.pick[1]]
        if named:
            many = f"{len(named)} {got.pick[0]}" if len(named) > 1 else got.pick[0]
            lines[0] = f"The **{many}** by the day {'they' if len(named) > 1 else 'it'} {('were ' if len(named) > 1 else 'was ') + _EVENTS[event].split()[-1] if event else 'came'}, of {_n(len(rows), kinds)} {', '.join(where) or 'in all'}:"
            if len(named) > 1 and not event and (papers := sum(1 for r in named if r.loaded)):
                lines[1:1] = [f"{papers} of these {'was' if papers == 1 else 'were'} opened by the app from library papers: the day is the day it opened {'it' if papers == 1 else 'them'}."]
            if len(named) == 1 and not event:
                lines[1:1] = _age(named[0], rows, got.pick[0], kinds, today)
    view, view_count = _view(got, statuses, every, today) if event is None else (None, None)
    return _result(question, lines, named, view=view, view_count=view_count)


#: The assistant's four figures: (key, its name, the question that opens it). Each number is the one its question answers.
_BRIEF = (
    ("overdue", "Overdue", "What is overdue?"),
    ("ready", "Approved, sending not recorded", "Which queries are approved but not sent?"),
    ("waiting", "An engineer must check", "Which replies must an engineer check?"),
    ("came", "Came in this week", "Which queries came in this week?"),
)


def brief(*, user_id: str | None = None, is_admin: bool = False, readable: frozenset[str] | None = None) -> dict[str, Any] | None:
    """What the assistant shows before anyone asks (None: the app keeps no technical queries): four figures and what to do first."""
    from . import technical_queries

    if not technical_queries.enabled():
        return None
    today = inbox.today()
    every = _rows(user_id, is_admin, readable)
    rows = [r for r in every if not r.test]
    week = _period("this week", today)[0]
    groups = {
        "overdue": [r for r in rows if _has(OVERDUE, r)],
        "ready": [r for r in rows if r.status == inbox.APPROVED],
        "waiting": [r for r in rows if r.status == inbox.AWAITING],
        "came": [r for r in rows if not r.loaded and week and _in(r.came, week)],
    }
    late = groups["overdue"]
    soon = sum(1 for r in rows if r.owed and r.line["days_left"] == 0)
    if late:
        first, ask = f"{len(late)} {'contractor question is' if len(late) == 1 else 'contractor questions are'} overdue. Start there, and {CHECK_FIRST}.", "What is overdue?"
    elif soon:
        first, ask = f"{soon} {'contractor question is' if soon == 1 else 'contractor questions are'} due today.", "Which queries are due today?"
    else:
        first, ask = None, None
    unknown = sum(1 for r in rows if _has(UNDATED, r))
    notes = [f"{unknown} open {'one has' if unknown == 1 else 'ones have'} no confirmed deadline, so {'it' if unknown == 1 else 'they'} cannot show as overdue."] if unknown else []
    notes += _on_record(rows)
    return {
        "figures": [{"key": key, "name": name, "count": len(groups[key]), "detail": _by_kind(groups[key], ()).strip(" ()"), "ask": ask_} for key, name, ask_ in _BRIEF],
        "first": first, "first_ask": ask,
"note": " ".join(notes) or None,
        "boundary": _boundary(is_admin),
    }  # fmt: skip


#: How much of a question and of a reply the side panel shows; the page holds the whole of both.
_EXCERPT = 420


def _excerpt(text: str) -> tuple[str | None, bool]:
    """(the first whole words of a text, whether more follows)."""
    words = " ".join(text.split())
    if len(words) <= _EXCERPT:
        return words or None, False
    return words[:_EXCERPT].rsplit(" ", 1)[0] + " ...", True


def explain(item: dict[str, Any], *, user_id: str | None, is_admin: bool, readable: frozenset[str] | None) -> dict[str, Any] | None:
    """The open query for the person beside it. `item`: the query as its page gives it to this person (what they may not open is out)."""
    from . import technical_query_auto, technical_query_checked, technical_query_letter

    r = next((r for r in _rows(user_id, is_admin, readable) if r.row["id"] == item["id"]), None)
    if r is None:
        return None
    asked_, source = technical_query_auto.working(item)
    asks, asks_cut = _excerpt(asked_)
    draft = (item.get("drafts") or [None])[-1]
    written = str((draft or {}).get("answer") or "")
    reply, reply_cut = _excerpt(" ".join(technical_query_letter.letter_words(line)[0].replace("*", "").lstrip("# ") for line in written.splitlines()))
    line, missing = r.line, []
    if r.owed and line["days_left"] is None:
        missing.append("The deadline must be confirmed." if line["deadline_state"] == "uncertain" else "The form is still being read for its deadline." if line["deadline_state"] == "reading" else "No reply date is known.")
    if item.get("attachment_text_hidden"):
        missing.append("It has an attachment you may not open, so its question is not shown here.")
    elif not asked_:
        missing.append("The question has not been read from the e-mail yet.")
    elif source == "proposed" and r.owed:
        missing.append("Nobody has confirmed the question yet: the app read it from the e-mail.")
    if not reply and r.owed:
        missing.append(str(item.get("draft_note") or "").strip() or "No reply has been written yet.")
    if reply and r.owed and r.status != inbox.APPROVED:
        held = len((item.get("reply_holds") or {}).get("points") or technical_query_checked.points(draft))
        if held:
            missing.append(f"{held} sentence{'' if held == 1 else 's'} of the reply must be checked by an engineer before approval.")
        missing.append("An engineer has not approved the reply. Its page lists any points to check first.")
    elif reply and r.status not in inbox.DONE:  # approved, or a reply on record: the page gathers its points from more than the record holds
        missing.append("Its page may still list points to check by hand: look there before the reply is used.")
    return {"id": r.row["id"], "ref": _ref(r), "title": _titles([r])[r.row["id"]], "status": r.status, "deadline": _when(r) or None,
            "late": r.owed and (line["days_left"] or 0) < 0, "asks": asks, "asks_cut": asks_cut, "reply": reply, "reply_cut": reply_cut,
            "missing": missing, "next": _next_step(r)}  # fmt: skip


def _age(r: _Row, rows: list[_Row], which: str, kinds: tuple[str, ...], today: date) -> list[str]:
    """How long ago the one newest or oldest came, and what its number may hide."""
    if r.came is None:
        return []
    days = (today - r.came).days
    ago = "today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago"
    out = [f"The app opened it from a library paper {ago}, on {_date(r.came)}; the day it really came is not known." if r.loaded else f"It came {ago}, on {_date(r.came)}."]
    if same := sum(1 for q in rows if q is not r and q.came == r.came):
        out.append(f"{same} other{'' if same == 1 else 's'} came the same day.")
    if which == "newest" and len(kinds) == 1:
        def number(q: _Row) -> int:
            return int(q.row["ref_number"]) if str(q.row.get("ref_number") or "").isdigit() else 0

        top = max(rows, key=number)
        if number(top) > number(r) and top.came and top.came < r.came and not (top.loaded or r.loaded):
            out.append(f"The highest number is {_ref(top)}, which came before it, on {_date(top.came)}.")
    return out


def _table(rows: list[_Row], by: str, done: dict[str, date | None] | None = None) -> list[str]:
    """`done`: the day each was approved, sent, closed or is due, when that is what was counted: its month, not the month it came."""
    spelled: dict[str, str] = {}

    def key(r: _Row) -> str:
        if by == "contractor":
            name = r.row.get("contractor_name") or r.row.get("contractor_code") or "Not recorded"
            return spelled.setdefault(_firm(name), name)
        if by == "discipline":
            return r.discipline or "Not recorded"
        if by == "status":
            return _status_words(r.status)
        if by == "month":
            day = done.get(r.row["id"]) if done is not None else r.came
            return f"{day:%Y-%m}" if day else "No date"
        return r.row.get("ref_type") or "No query number"

    counts = Counter(key(r) for r in rows)
    ordered = sorted(counts.items(), reverse=True) if by == "month" else counts.most_common()
    said = {k: f"{calendar.month_name[int(k[5:])]} {k[:4]}" if by == "month" and k[:2] == "20" else k for k in counts}
    papers = Counter(key(r) for r in rows if r.loaded) if by == "month" and done is None else Counter()
    return [f"- {said[k]}: {n}{f' ({papers[k]} opened by the app from library papers)' if papers[k] else ''}" for k, n in ordered]


def _view(got: Asked, statuses: list[str], every: list[_Row], today: date) -> tuple[str | None, int | None]:
    """The page's own filter nearest to the question and how many queries IT holds, every kind together (never this answer's number)."""
    day = {r.row["id"]: date.fromisoformat(r.line["day"]) for r in every if r.line["day"]}
    if len(statuses) == 1 and statuses[0] in _VIEW:
        status = statuses[0]
        return _VIEW[status], sum(1 for r in every if _has(status, r) and not r.test)  # the page's filters leave a test record out too
    if got.period and not statuses and DUE not in got.statuses and got.period.first == got.period.last:
        for view, on in (("today", today), ("yesterday", today - timedelta(days=1))):
            if got.period.first == on:
                return view, sum(1 for r in every if not r.test and day.get(r.row["id"]) == on)
    return None, None
