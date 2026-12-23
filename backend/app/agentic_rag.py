"""THE SHARED AGENTIC RETRIEVAL LOOP (owner's direction, 2 Dec 2026: agentic RAG, activated in TQ / CFC first, then reused by chat,
the review and comparison). One loop, two users today: a technical query's investigation (`technical_query_agent`) and an AI Chat
answer that needs several documents (`chat_agentic`).

Each round is ONE request to the Claude app connected through MCP (`claude_host.HostProvider`, USD 0, never the Claude API): Claude
asks for material with tool calls, this computer answers within the person's access, and Claude asks again, until it calls `finish`:

  plan -> search (`search_library`, again with other words) -> open / read (`read_clause` whole with its neighbours, `open_document`
  by its number, `read_page`) -> collect evidence (each passage numbered S, citable, or C, context only) -> `finish` -> one challenge
  of its own conclusions -> `finish` again.

What this module holds is the part both users share: the numbering of sources (each sent ONCE per request, the newest whole), the
tools that read the library, the bounded loop (rounds, time, reading limit, two idle rounds, Stop, a review step waiting for the app)
and the challenge. What each user decides stays with it, as hooks: who may read what (`readable`, `authority`), how a source is kept
(`store`), what a request declares and records before it is sent (`before_request`, `declared`), the first message and the rules.

THE GATES (CLAUDE.md rule 1 and rule 5), the same for every user of the loop:
  * every search, clause, page and document opened is inside `readable` (the person's own grants, already narrowed by the user of
    the loop: blocked files, held-out documents, a chat's selection); a document id outside it is answered "not found among the
    documents you may read" and counted (`outside`), never named, never read;
  * every request declares exactly the documents its material carries (`_carried`) through the user's own `declared` context, so the
    app's send gate (`claude_approved.refusal` inside `claude_app_lane.app_request`) decides as for every request to the app;
  * nothing here logs document text: a log line holds a step name and an exception's type; the counts are the user's to record;
  * a PAGE PICTURE (`look_at_page`, owner's live test: a P&ID's tags and line numbers are in its picture, not its
    text) is offered only to a user of the loop that says so (`PICTURES`) and only when the request goes to the connected Claude app
    (`app_lane`; never the Claude API, never Local). It is drawn only for a document inside `readable` that the send gate lets
    through on the app lane with everything the run already carries (`claude_approved.refusal`, asked in the user's own `declared`
    context), before anything is drawn; a refused one is counted, never named, never drawn. The picture rides in the tool result
    (`claude_host.conversation` hands it over as a file removed with its request), its document is declared with every later
    request (`looked`), and the source it adds is labelled an AI visual reading, never the document's words.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, ClassVar

from . import page_pictures, picture_sources
from .db import connect
from .technical_query_tables import most_shown

log = logging.getLogger(__name__)

#: Characters of one source handed to Claude (a clause or a page: CLAUSE_CHARS). A longer one is cut with a visible mark.
SOURCE_CHARS = 3000
CLAUSE_CHARS = 6000
#: Results one search gives (the person may ask again with other words, as often as the rounds allow).
SEARCH_HITS = 8
#: Tool calls run in one round; more are answered "not run in this round" (Claude may ask for them again).
CALLS_PER_ROUND = 6
#: Rounds that bring no new source before the loop ends by itself.
IDLE_ROUNDS = 2
#: Characters of the material of ONE request (the sources shown in full, newest first) and of all of a run's requests together.
ROUND_CHARS = 120_000
TOTAL_CHARS = 1_500_000
#: The longest clause number read ("7.3.2.1"): a longer text is no clause number.
CLAUSE_NUMBER = re.compile(r"\d{1,4}(?:\.\d{1,4}){0,7}")
#: The longest point kept from `finish`; a longer one is cut with a mark.
POINT_CHARS = 400
CONTEXT = "context, not an authority"
#: A page with fewer characters than this is thin: its picture reading (a drawing) is given beside it.
THIN_PAGE_CHARS = 300
#: The most reading pieces one tool call hands over.
READING_REFS = 8
NOT_READABLE = "not found among the documents you may read"

#: The tool names the loop answers (each user offers its own descriptions of them; only offered ones are run).
SEARCH_LIBRARY = "search_library"
READ_CLAUSE = "read_clause"
OPEN_DOCUMENT = "open_document"
READ_PAGE = "read_page"
LOOK_AT_PAGE = "look_at_page"
FINISH = "finish"
#: Told once when an answer called no tool that could be read.
NO_CALL = ('Your last answer called no tool that could be read. Call the tools you still need, each as {"name": "<tool>", "input": {...}} in "tool_calls", '
           "or call finish when you have what you need.")
#: Page pictures one run may hand over, and one round (a request carries at most `page_pictures.PER_CALL`).
PICTURES_PER_RUN = 16
PICTURES_PER_ROUND = page_pictures.PER_CALL
#: Said in place of a picture an earlier round carried: each picture is given once, with the round right after it was asked for.
EARLIER_PICTURE = "(a picture given in an earlier round is not given again: look at the page again to see it)"
#: Said when the send gate would not let a page's picture go to the Claude app (the document is never named).
PICTURE_REFUSED = "this page's picture may not be handed to the Claude app (blocked or not allowed; not named here): it was not drawn"


@dataclass
class Result:
    points: list[dict] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    requests: int = 0
    rounds: int = 0
    seconds: float = 0.0
    stopped: str = "finished"
    tools: dict[str, int] = field(default_factory=dict)
    context_read: int = 0
    first_failed: bool = False  # the very first request failed (the app did not answer or could not be reached)
    pictures: int = 0  # page pictures handed to the app
    pictures_refused: int = 0  # page pictures the send gate did not let go (never drawn; counted, never named)

    def unanswered(self) -> list[str]:
        return [
            str(p.get("point") or "").strip()
            for p in self.points
            if not p.get("answered") and str(p.get("point") or "").strip()
        ]


def cut(text: str, limit: int) -> str:
    text = (text or "").strip()
    return (
        text
        if len(text) <= limit
        else text[:limit].rstrip() + " [cut here: the rest of this passage is longer]"
    )


def norm(number: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (number or "").upper())


def points_of(inp: dict, count: int) -> list[dict]:
    """The points of a `finish` call: each with the S numbers that exist (1..count), answered only when a source names it."""
    out = []
    for p in inp.get("points") if isinstance(inp.get("points"), list) else []:
        if isinstance(p, dict) and str(p.get("point") or "").strip():
            named = p.get("sources") if isinstance(p.get("sources"), list) else []
            sources = [n for n in named if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= count]
            text = " ".join(str(p["point"]).split())
            text = (
                text
                if len(text) <= POINT_CHARS
                else text[:POINT_CHARS].rstrip() + " [cut]"
            )
            out.append(
                {
                    "point": text,
                    "sources": sources,
                    "answered": bool(p.get("answered")) and bool(sources),
                    **({"open_because": str(p["open_because"])} if p.get("open_because") else {}),
                }
            )
    return out


def app_lane(provider) -> bool:
    """The provider is the connected Claude app (`claude_host.HostProvider`): the only lane a page picture is offered on."""
    from . import claude_host

    cls = getattr(claude_host, "HostProvider", None)
    return isinstance(cls, type) and isinstance(provider, cls)


def _page_of(inp: dict) -> int | None:
    try:
        page = int(inp.get("page"))
    except (TypeError, ValueError):
        return None
    return page if page >= 1 else None


#: The first and last characters of a scanned page's text: where a drawing's frame prints its own number.
PAGE_EDGE = 100
#: The words in front of a drawing's own number in its title block, as text recognition gives them.
_TITLE_BLOCK = re.compile(r"\b(?:dr[ao]wing|drg|[do]wg|doc(?:ument)?)\b[\s.:]{0,4}(?:number\b|num\b|no\b|n\u00b0|n\u00ba|#)", re.IGNORECASE)


def doing(name: str, inp: dict) -> str:
    """What a tool call is doing, in plain words for the person waiting (numbers only, never a document's text or name)."""
    page = _page_of(inp) if isinstance(inp, dict) else None
    if name == SEARCH_LIBRARY:
        return "Searching the documents"
    if name == READ_CLAUSE:
        number = str((inp or {}).get("clause") or "").strip().rstrip(".")
        return f"Reading clause {number}" if len(number) <= 24 and CLAUSE_NUMBER.fullmatch(number) else "Reading a clause"
    if name == OPEN_DOCUMENT:
        return "Opening a document by its number"
    if name == READ_PAGE:
        return f"Reading page {page}" if page else "Reading a page"
    if name == LOOK_AT_PAGE:
        return f"Looking at page {page} (picture)" if page else "Looking at a page (picture)"
    if name == "library_counts":
        return "Counting the library's documents"
    return "Using a tool"


def _without_pictures(value, note: str | None = None):
    """`value` (messages, or a part of one) with every picture's data left out: replaced by `note` when given, else kept as an empty
    picture (for measuring the text of a request: a picture is counted on its own, never as characters)."""
    if isinstance(value, (list, tuple)):  # a request's messages are a tuple: its pictures were counted as characters (23 Dec 2026)
        return [_without_pictures(v, note) for v in value]
    if isinstance(value, dict):
        if value.get("type") == "image":
            return {"type": "text", "text": note} if note is not None else {"type": "image"}
        return {k: _without_pictures(v, note) for k, v in value.items()}
    return value


def text_size(value) -> int:
    """The characters of a request's text, its pictures left out."""
    return len(json.dumps(_without_pictures(value)))


#: How a run that broke off for a reason of its own starts its `stopped` words.
ERROR = "an error"


def why(exc: BaseException) -> str:
    """Why a request ended the loop, in plain words (never the exception's own text: it may carry a path or a figure)."""
    from . import claude_host

    if isinstance(exc, claude_host.HostRefused):
        return (
            "the Claude app did not answer in time"
            if "in time" in str(exc)
            else "the Claude app could not be reached"
        )
    name = type(exc).__name__
    if name in ("DocumentNotApproved", "ProviderRefused"):
        return "a document may not be sent to the Claude app"
    return f"{ERROR} ({name})"  # its class only, so the cause can be found


class Loop:
    """One agentic run. A user of the loop sets `readable` (what the person may read, narrowed by its own rules) and `authority`
    (what may be kept as a citable S source; every other readable passage is C context), and implements `store`, `label`,
    `first_message`, `round_cap`, `before_request` and `declared`. `provider` answers each round (the connected app; a test passes
    its own)."""

    STEP = "agentic_rag"
    SYSTEM = ""
    TOOLS: ClassVar[tuple[dict, ...]] = ()
    PROMPT_VERSION = "agentic-rag-v1"
    #: Characters of all of a run's requests together before it ends by itself.
    READING_LIMIT = TOTAL_CHARS
    #: Look-ups run in one round (a user of the loop may allow more: each round is a request, a look-up is not).
    CALLS_PER_ROUND: ClassVar[int] = CALLS_PER_ROUND
    CHALLENGE = (
        "Before this ends, challenge your own conclusions. For each point: does the source you name really say it (its exact words)? "
        "Is there an exception, a later revision, a deviation, an order of precedence or another clause that changes it? Is it about the "
        "same item? Look with the tools where you are not sure, then call finish again with the points as they now stand."
    )
    #: The registry of running loops of this kind: {key: stop event} and {key: counts}, under one lock (a user may keep its own).
    STOPS: ClassVar[dict[str, threading.Event]] = {}
    PROGRESS: ClassVar[dict[str, dict]] = {}
    LOCK = threading.Lock()
    #: May an AI's reading of a picture be a citable S source of this loop? Chat's investigation says yes (its quote check reads the
    #: reading's own text); a technical query's evidence is kept verbatim on a document's pages, so its readings are context (C),
    #: labelled, never stored as evidence.
    readings_citable: ClassVar[bool] = False
    #: May this loop look at page pictures (`look_at_page`)? Only a user that offers the tool and labels what is read from one; and
    #: only through the connected app (`pictures_offered`).
    PICTURES: ClassVar[bool] = False
    #: What is read from a looked-at page may be cited by its picture's number; False: it is context (told in `finish`).
    PICTURE_IS_SOURCE: ClassVar[bool] = True
    #: W19 P4 (trace-A A1): an answer given as text with no tool call is taken as a `finish` call, so the challenge round still runs
    #: (the connected app answered every batch of the whole-contract sweep with text and the challenge never ran). Off by default.
    TEXT_IS_FINISH: ClassVar[bool] = False
    #: After the first `finish` the app gets ONE round for the look-ups its challenge still needs; what they bring is kept as sources and the run ends
    #: without asking it again (unless it asked for a picture, which only its next request can show it). False: it goes on until it finishes again.
    ONE_CHALLENGE_ROUND: ClassVar[bool] = False
    #: An answer with no readable tool call is asked once more (`NO_CALL`). Only where such a text is never the answer itself: chat shows it.
    ASK_AGAIN: ClassVar[bool] = False

    def __init__(self, key: str, question: str, *, readable, authority, provider, minutes: float, clock=time.monotonic) -> None:  # fmt: skip
        self.key, self.question = str(key), question
        self.readable, self.authority = frozenset(readable), frozenset(authority)
        self.own: frozenset[str] = (
            frozenset()
        )  # documents every request carries besides its sources (a query's own attachments)
        self.provider = provider
        self.clock = clock
        self.deadline = clock() + 60.0 * float(minutes)
        self.sources: list[
            dict
        ] = []  # S1.. citable: {"evidence_id", "document_id", "page_start", "page_end", "text", "label", ...}
        self.context: list[dict] = []  # C1.. context only: never stored, never cited
        self.named: set[str] = (
            set()
        )  # documents NAMED in a result (open_document's listing): declared like the ones read
        self.tags_unread: str | None = (
            None  # after a tag lookup: how many drawings were not read for tags yet (rule 4)
        )
        self.outside: set[str] = (
            set()
        )  # held documents asked for by id that are outside `readable`: counted, never named
        self.looked_pages: set[tuple[str, int]] = set()
        self.looked: set[str] = set()  # documents whose page picture was handed over: declared with every later request
        self._round_pictures = 0
        self.result = self.new_result()
        self.sent_chars = 0
        self.messages: list[dict] = []
        self.last_text = ""  # the app's text of a round with no tool call (it answered without calling finish)

    # ------------------------------------------------------------ hooks

    def new_result(self) -> Result:
        return Result()

    def label(self, conn, document_id: str) -> str:
        """The source's label in a request: what the document is and its shown name."""
        raise NotImplementedError

    def reading_label(self, conn, document_id: str) -> str:
        """The label of a source that is an AI's reading of a picture: by default the document's own label; a user of the loop whose
        label carries the document's role class (a contract requirement ...) overrides it, since the class belongs to the document's
        words, never to an AI's reading of its picture."""
        return self.label(conn, document_id)

    def store(self, conn, passage: dict) -> dict | None:
        """Keep an AUTHORITY's passage as a citable source: {"evidence_id", "quote"} (the quote verbatim on its pages), else None."""
        raise NotImplementedError

    def first_message(self, start: list[dict]) -> str:
        raise NotImplementedError

    def round_cap(self) -> int:
        raise NotImplementedError

    def before_request(self, carried: frozenset[str]) -> None:
        """Record what the next request carries, before it is built (a consent record); nothing by default."""

    def declared(self, carried: frozenset[str]):
        """The context every request is sent inside: it declares `carried` to the send gate."""
        from . import claude_approved

        return claude_approved.carrying(carried)

    def on_finish(self, inp: dict) -> None:
        self.result.points = points_of(inp, len(self.sources))

    def not_run(self, name: str, inp: dict) -> None:
        """A look-up that was asked for and not made (over the round's number, or the time)."""

    def last_round(self) -> str:
        """Asked before the run ends on its second `finish`, once; "" (the end) when nothing more is to be looked for."""
        return ""

    def on_step(self, words: str) -> None:
        """What the run is doing now, in plain words (`doing`), for the person waiting; nothing by default."""

    def system_prompt(self) -> str:
        return self.SYSTEM

    def pictures_offered(self) -> bool:
        """`look_at_page` is offered: this loop says so AND the request goes to the connected Claude app (never the API, never Local)."""
        return bool(self.PICTURES) and app_lane(self.provider)

    def offered_tools(self) -> tuple[dict, ...]:
        return tuple(t for t in self.TOOLS if str(t.get("name")) != LOOK_AT_PAGE or self.pictures_offered())

    # ------------------------------------------------------------ sources

    def add(self, conn, passage: dict, *, limit: int = SOURCE_CHARS) -> str | None:
        """One passage handed over: an AUTHORITY's is kept (`store`) and numbered S (citable); any other readable document's is
        numbered C and marked context (never stored, never cited). None: not readable, or (an authority's) not kept."""
        doc = str(passage.get("document_id") or "")
        if (
            doc not in self.readable
            or passage.get("page_start") is None
            or passage.get("page_end") is None
        ):
            return None
        text = (passage.get("text") or "").strip()
        reading = bool(passage.get("ai_reading"))
        if reading:  # an AI's reading of a picture is kept whole (a piece is short), never cut so a title block is lost
            limit = max(limit, picture_sources.READING_PIECE * 2)
        # a drawing's structured listing (`drawing_refs`) is context everywhere, never a numbered source: its lines are a reader's
        # list (code's or the picture's), never the document's own words
        if doc not in self.authority or (reading and not self.readings_citable) or passage.get("context_only"):
            if reading:  # context (never stored, never cited here), and it says what it is
                label_words = f"{self._reading_words(passage)}; {CONTEXT}"
            else:
                label_words = CONTEXT
            for n, c in enumerate(self.context, 1):
                if (
                    c["document_id"] == doc
                    and c["page_start"] == passage["page_start"]
                    and c["raw"] == text
                ):
                    return f"C{n}"
            self.context.append({"document_id": doc, "page_start": passage["page_start"], "page_end": passage["page_end"], "raw": text,
                                 "text": cut(text, limit),
                                 "label": f"{self.reading_label(conn, doc) if reading else self.label(conn, doc)} ({label_words})",
                                 "ai_reading": reading,
                                 "locator": passage.get("locator"), "seq": self._next()})  # fmt: skip
            self.result.context_read += 1
            return f"C{len(self.context)}"
        stored = self.store(conn, passage)
        if stored is None:
            return None
        for n, s in enumerate(self.sources, 1):
            if s["evidence_id"] == stored["evidence_id"]:
                return f"S{n}"
        self.sources.append({"evidence_id": stored["evidence_id"], "document_id": doc, "page_start": passage["page_start"],
                             "page_end": passage["page_end"], "text": cut(stored["quote"], most_shown(stored["quote"], limit)),
                             "label": f"{self.reading_label(conn, doc)} ({self._reading_words(passage)})" if reading else self.label(conn, doc),
                             "ai_reading": reading,
                             "locator": passage.get("locator"), "seq": self._next()})  # fmt: skip
        return f"S{len(self.sources)}"

    @staticmethod
    def _reading_words(passage: dict) -> str:
        """An AI's reading of a picture says so; a picture the app looked at in this run says too that it is not checked on text."""
        words = passage.get("reading_words") or picture_sources.AI_READING_WORDS  # a drawing listing says who made it
        return f"{words}; {page_pictures.VISUAL_WORDS}" if passage.get("picture") else words

    def _next(self) -> int:
        self._seq = getattr(self, "_seq", 0) + 1
        return self._seq

    def _entry(self, ref: str) -> dict:
        return (self.sources if ref[0] == "S" else self.context)[int(ref[1:]) - 1]

    def _head(self, ref: str) -> str:
        s = self._entry(ref)
        pages = (
            f"page {s['page_start']}"
            if s["page_start"] == s["page_end"]
            else f"pages {s['page_start']}-{s['page_end']}"
        )
        where = f", {s['locator']}" if s.get("locator") else ""
        return f"[{ref}] {s['label']} (document {s['document_id']}, {pages}{where})"

    def shown(self, refs: list[str]) -> str:
        """A tool's result names its sources by number only: their text is in the SOURCES block of the request, each source ONCE
        (review B of b6afb313: no source sent twice, no old result carried in full)."""
        lines = [self._head(ref) + " (in SOURCES)" for ref in dict.fromkeys(refs)]
        return "\n".join(lines) if lines else "(nothing new: no readable passage)"

    def sources_block(self, budget: int) -> str:
        """Every source handed over so far, each once: S (may be cited) then C (context). The newest are given whole; when the
        request would pass `budget` characters, an older one is named without its text, and says so."""
        refs = [f"S{n}" for n in range(1, len(self.sources) + 1)] + [
            f"C{n}" for n in range(1, len(self.context) + 1)
        ]
        whole, used = set(), 0
        for ref in sorted(refs, key=lambda r: -self._entry(r)["seq"]):  # newest first
            size = len(self._head(ref)) + len(self._entry(ref)["text"]) + 2
            if used + size <= budget:
                whole.add(ref)
                used += size
        lines = [self._head(ref) + ("\n" + self._entry(ref)["text"] if ref in whole else
                                    "\n(its text is left out of this request to keep it short: ask for it again to see it)")
                 for ref in refs]  # fmt: skip
        return "\n\n".join(lines) if lines else "(none yet)"

    # ------------------------------------------------------------ tools (local, within the person's access)

    def _outside(self, conn, doc: str) -> str:
        """A document asked for by id that is not readable here: counted when the library holds it (never named), and answered with
        the same words as an id the library does not hold."""
        if (
            doc
            and conn.execute("SELECT 1 FROM documents WHERE id = ?", (doc,)).fetchone()
            is not None
        ):
            self.outside.add(doc)
        return NOT_READABLE

    def _search(self, query: str, within: frozenset[str]) -> list[dict]:
        from . import search
        from . import technical_query_contracts as C

        if not query.strip() or not within:
            return []
        res = search.search(query, limit=SEARCH_HITS, rerank=True, dense=True, allowed_document_ids=within,
                            candidates=C.WIDE_CANDIDATES, rerank_candidates=C.WIDE_SHORTLIST)  # fmt: skip
        return [h for h in (res.get("hits") or []) if (h.get("text") or "").strip()]

    def tag_places(
        self, conn, text: str, within: frozenset[str] | None = None
    ) -> list[str]:
        """Where the tags `text` names stand, among the tags already read from drawings (`drawing_tags`, nothing read here): each
        place a C context line ("P-101A (looks like an equipment tag) found on the drawing at x .., y .. of page N ..."), never an S
        source; a word counts only when it is itself a tag by the drawing reader's rules (never a standard or material code)."""
        from . import drawing_tags

        self.tags_unread = None
        if not drawing_tags.enabled():
            return []
        scope = self.readable if within is None else self.readable & within
        refs: list[str] = []
        self.tags_unread = (
            drawing_tags.unread_words(drawing_tags.not_read_yet(conn, scope))
            if drawing_tags.names_a_tag(text)
            else None
        )
        for word in dict.fromkeys(
            w.strip(drawing_tags._TRIM).upper() for w in (text or "").split()
        ):
            if not drawing_tags.kind_of(word):
                continue
            for hit in drawing_tags.find(conn, word, scope, limit=6)["hits"]:
                raw = f"{hit['tag']} ({drawing_tags.kind_words(hit['kind'])}) {drawing_tags.where_words(hit)}"
                doc = hit["document_id"]
                known = next(
                    (
                        n
                        for n, c in enumerate(self.context, 1)
                        if c["document_id"] == doc and c["raw"] == raw
                    ),
                    None,
                )
                if known is None:
                    self.context.append({"document_id": doc, "page_start": hit["page_no"], "page_end": hit["page_no"], "raw": raw,
                                         "text": raw, "label": f"{self.label(conn, doc)} (a tag on a drawing, {CONTEXT})",
                                         "locator": None, "seq": self._next()})  # fmt: skip
                    self.result.context_read += 1
                    known = len(self.context)
                refs.append(f"C{known}")
        return refs

    def _unread_line(self) -> str:
        """The drawings not (wholly) read for tags yet, said after a lookup of a tag (rule 4: a tag not found is never absent)."""
        return f"\n({self.tags_unread})" if self.tags_unread else ""

    def tool_search(self, conn, inp: dict) -> str:
        ids = inp.get("document_ids")
        if isinstance(ids, list) and ids:
            asked = frozenset(str(d) for d in ids)
            for d in sorted(asked - self.readable):
                self._outside(conn, d)
            within = self.readable & asked
        else:
            within = self.readable
        query = str(inp.get("query") or "")
        refs = [
            r
            for h in self._search(query, within)
            if (r := self.add(conn, h)) is not None
        ]
        refs += self.reading_search_refs(conn, query, within)  # the pictures' readings that hold the query's words
        return (
            self.shown(refs + self.tag_places(conn, query, within))
            + self._unread_line()
        )

    def tool_clause(self, conn, inp: dict) -> str:
        from . import technical_query_cited as TC

        doc, number = (
            str(inp.get("document_id") or ""),
            str(inp.get("clause") or "").strip().rstrip("."),
        )
        if doc not in self.readable:
            return self._outside(conn, doc)
        if len(number) > 24 or not CLAUSE_NUMBER.fullmatch(number):
            return "a clause is asked by its number, such as 7.3.2"
        pages = TC._part_pages(conn, doc)
        parts = number.split(".")
        wanted = [number]
        if len(parts) > 1:
            wanted.insert(0, ".".join(parts[:-1]))  # the parent clause
        if int(parts[-1]) > 1:
            wanted.append(
                ".".join([*parts[:-1], str(int(parts[-1]) - 1)])
            )  # the clause before
        wanted += [
            ".".join([*parts[:-1], str(int(parts[-1]) + 1)]),
            f"{number}.1",
        ]  # the clause after, the first sub-clause
        refs, said = [], []
        for w in wanted:
            found = TC.whole_clause(pages, w, max_chars=CLAUSE_CHARS, inside=w == number)
            if found is None:
                if w == number:
                    said.append(
                        f"clause {number} was not found as a heading in this document"
                    )
                continue
            ref = self.add(conn, {"document_id": doc, "page_start": found["page"], "page_end": found["page_end"], "text": found["text"],
                                  "locator": found["heading"], "cited": True}, limit=CLAUSE_CHARS)  # fmt: skip
            if ref is not None:
                refs.append(ref)
                if found["shortened"]:
                    said.append(
                        f"[{ref}] is the start of a longer clause: ask for its sub-clauses"
                    )
        return "\n".join([*said, self.shown(refs)])

    def tool_page(self, conn, inp: dict) -> str:
        """One page of a readable document, whole (cut at CLAUSE_CHARS with a mark)."""
        doc = str(inp.get("document_id") or "")
        if doc not in self.readable:
            return self._outside(conn, doc)
        try:
            page = int(inp.get("page"))
        except (TypeError, ValueError):
            return "a page is asked by its number, such as 3"
        row = conn.execute(
            "SELECT text FROM pages WHERE document_id = ? AND page_no = ?", (doc, page)
        ).fetchone()
        text = str(row[0] or "") if row is not None else ""
        # a page with no or little text (a drawing): the AI's reading of its picture, when one is stored, is given as well
        readings = self.reading_refs(conn, doc, page) if len(text.strip()) < THIN_PAGE_CHARS else []
        readings += self.drawing_refs(conn, doc, page)
        if not text.strip():
            if readings:
                return self.shown(readings)
            return f"page {page} of this document has no text read yet (it may be a picture, or not read yet): it is not absent"
        ref = self.add(
            conn,
            {
                "document_id": doc,
                "page_start": page,
                "page_end": page,
                "text": text,
            },
            limit=CLAUSE_CHARS,
        )
        return self.shown(([ref] if ref else []) + readings)

    def reading_refs(self, conn, doc: str, page: int) -> list[str]:
        """The stored picture readings of one page of one readable document, handed over as sources: citable S in a loop that says
        so (`readings_citable`), else labelled context C. Only readable documents; only readings of the document's current file
        (`part_search`); never stops a tool."""
        from . import part_search

        if doc not in self.readable:
            return []
        try:
            hits = part_search.readings_of(conn, doc, self.readable, full=True)
        except Exception as exc:  # noqa: BLE001 - the readings are an extra; the tool's own answer stands
            log.info("agentic rag: picture readings not read (%s)", type(exc).__name__)
            return []
        return self._reading_pieces(conn, [h for h in hits if h.get("page_no") == page], [])

    def drawing_refs(self, conn, doc: str, page: int) -> list[str]:
        """A drawing page's STORED structured reading (`pid_reading`: items with page and box), handed over as an AI reading (context
        unless this loop makes readings citable). Only a readable document; nothing read or sent to make it; never stops a tool."""
        from . import pid_reading

        if doc not in self.readable or not pid_reading.on():
            return []
        try:
            got = pid_reading.stored(conn, doc, page)
        except Exception as exc:  # noqa: BLE001 - the reading is an extra; the tool's own answer stands
            log.info("agentic rag: drawing reading not read (%s)", type(exc).__name__)
            return []
        if not got or not got["reading"]:
            return []
        ref = self.add(conn, {"document_id": doc, "page_start": page, "page_end": page, "text": pid_reading.as_text(got["reading"]),
                              "ai_reading": True, "context_only": True, "reading_words": pid_reading.label_of(got["reading"])},
                       limit=CLAUSE_CHARS)  # fmt: skip
        return [ref] if ref else []

    def reading_search_refs(self, conn, query: str, within: frozenset[str]) -> list[str]:
        """The readings (of the readable documents in `within`) that hold the query's words: their pieces that do, best first."""
        from . import document_parts as DP
        from . import part_search

        words = part_search.terms(query)
        try:
            hits = part_search.search(conn, query, self.readable, limit=3, document_ids=within, exclude_kinds=DP.TABLE_KINDS, full=True)
        except Exception as exc:  # noqa: BLE001 - the readings are an extra; the tool's own answer stands
            log.info("agentic rag: picture readings not searched (%s)", type(exc).__name__)
            return []
        return self._reading_pieces(conn, hits, words)

    def _reading_pieces(self, conn, hits: list[dict], words: list[str]) -> list[str]:
        pieces = [p for h in hits if h.get("page_no") is not None for p in picture_sources.sources(h, words)]
        if words:  # a search: only the pieces holding the words, best first
            pieces = sorted((p for p in pieces if p["score"] > 0), key=lambda p: -p["score"])
        refs = [r for p in pieces[:READING_REFS] if (r := self.add(conn, p, limit=CLAUSE_CHARS)) is not None]
        return refs

    def documents_numbered(self, conn, number: str) -> list[dict]:
        """The readable documents that carry `number` (their recorded number, a standard's identifier, or the file name)."""
        from .aim_review import library as L

        want = norm(number)
        if len(want) < 4:
            return []
        out = []
        for e in L.library(conn, within=self.readable):
            names = {
                norm(str(e.get(k) or "")) for k in ("document_number", "title")
            } | {norm(L.identifier_of(e))}
            names.add(norm(str(e.get("filename") or "").rsplit(".", 1)[0]))
            if any(want == n or (len(want) >= 6 and want in n) for n in names if n):
                out.append(e)
        return out

    def pages_numbered(self, conn, number: str) -> tuple[list[dict], list[dict]]:
        """(the pages whose title block prints `number`, the other pages that name it) in the readable documents: a drawing inside a merged file has its number
        only on its page, never in a file's name (23 Dec 2026: three drawings were called not held while they were). Any dash or space between the parts counts. On a
        scan the words "drawing no" are seldom beside the number: there a page is the drawing's own when the number stands at the very start or end of the page's
        text and no other number of its family (the same first two parts) does (a list of drawings has several). These come first; exact copies of a page are given once."""
        parts = re.findall(r"[A-Za-z0-9]+", number)
        if len(parts) < 2 or len(norm(number)) < 6 or not re.search(r"\d", number):
            return [], []
        whole_text = "COALESCE(p.text, '') || char(10) || COALESCE(o.text, '')"  # a scanned page has its words in `page_ocr`
        likes = " AND ".join(f"{whole_text} LIKE ?" for _ in parts)
        rows = conn.execute(
            f"SELECT p.document_id, p.page_no, {whole_text}, CASE WHEN length(COALESCE(p.text, '')) < 100 THEN o.text END FROM pages p LEFT JOIN page_ocr o ON o.document_id = p.document_id AND o.page_no = p.page_no AND o.error IS NULL WHERE p.document_id IN (SELECT value FROM json_each(?)) AND {likes} ORDER BY p.document_id, p.page_no",
            (json.dumps(sorted(self.readable)), *(f"%{part}%" for part in parts))).fetchall()  # fmt: skip
        whole = re.compile(r"(?<![A-Za-z0-9])" + r"[\W_]{1,3}".join(map(re.escape, parts)) + r"(?![A-Za-z0-9]|[-\u2013]\d)", re.IGNORECASE)
        alike = re.compile(r"(?<![A-Za-z0-9])" + r"[\W_]{1,3}".join(re.escape(p) if i < min(2, len(parts) - 1) else rf"\d{{{len(p)}}}" if p.isdigit() else rf"[A-Za-z0-9]{{{len(p)}}}" for i, p in enumerate(parts)) + r"(?![A-Za-z0-9])", re.IGNORECASE)
        scans, own, named, seen = [], [], [], set()
        for doc, page, text, scan in rows:
            at = list(whole.finditer(text or ""))
            if not at or norm(text) in seen:
                continue
            seen.add(norm(text))
            edges = f"{scan[:PAGE_EDGE]}\n\n{scan[-PAGE_EDGE:]}" if scan else ""
            if whole.search(edges) and {norm(m.group(0)) for m in alike.finditer(edges)} == {norm(number)}:
                scans.append({"document_id": doc, "page": page, "text": text})
            else:
                block = not scan and any(_TITLE_BLOCK.search(text[max(0, m.start() - 160) : m.start()]) for m in at)
                (own if block else named).append({"document_id": doc, "page": page, "text": text})
        own = [*scans, *own]
        return own, named

    def _inside(self, conn, number: str) -> str | None:
        """What the pages say of a number that no file carries; None when none prints it."""
        own, named = self.pages_numbered(conn, number)
        if not own and not named:
            return None
        shown = [*own[:4], *named[: 8 - len(own[:4])]]
        self.named |= {p["document_id"] for p in shown}
        refs = [r for p in own[:4] if (r := self.add(conn, {"document_id": p["document_id"], "page_start": p["page"], "page_end": p["page"], "text": p["text"]})) is not None]
        lines = [f"- page {p['page']} of document {p['document_id']}" for p in shown]
        said = (
            f"No file carries the number {number!r}, but it stands in the title block of a page inside a held file, so the paper seems to be held. Look at that page:"
            if own
            else f"No file carries the number {number!r}. It is named on these pages; one of them may be the paper itself inside a merged file: open or look at the page "
            "before you say that it is not held:"
        )
        more = len(own) + len(named) - len(shown)
        return "\n".join([said, *lines, *([f"({more} more page(s) name it)"] if more > 0 else []), *([self.shown(refs)] if refs else [])])

    def tool_open(self, conn, inp: dict) -> str:
        number = str(inp.get("number") or "")[:80].strip()
        places = self.tag_places(
            conn, number
        )  # a TAG's number: where it stands on the drawings (context, never a source)
        found = self.documents_numbered(
            conn, number
        )  # readable and not blocked only (`self.readable`)
        inside = self._inside(conn, number) if not found else None
        if inside:
            return inside + (f"\n\nIt is also a tag on these drawings:\n{self.shown(places)}" if places else "") + self._unread_line()
        if not found and places:
            return f"No document carries the number {number!r}; it is a tag on these drawings:\n{self.shown(places)}{self._unread_line()}"
        if not found:
            return f"no document you may read carries the number {number!r} (it may not be held here){self._unread_line()}"
        from .aim_review import library as L

        shown = found[:8]
        self.named |= {
            e["id"] for e in shown
        }  # NAMED in this result: declared and recorded before the request that carries it
        listed = "\n".join(f"- document {e['id']}: {e.get('title') or L.identifier_of(e)} ({self.label(conn, e['id'])}"
                           + ("" if e["id"] in self.authority else f", {CONTEXT}") + ")" for e in shown)  # fmt: skip
        looking = str(inp.get("looking_for") or "") or self.question
        refs = [
            r
            for h in self._search(looking, frozenset(e["id"] for e in shown))
            if (r := self.add(conn, h)) is not None
        ]
        more = f"\n({len(found) - 8} more carry it)" if len(found) > 8 else ""
        tag_line = (
            f"\n\nIt is also a tag on these drawings:\n{self.shown(places)}"
            if places
            else ""
        )
        return f"Documents carrying {number}:\n{listed}{more}\n\nTheir best passages for this:\n{self.shown(refs)}{tag_line}{self._unread_line()}"

    def may_look(self, doc: str) -> bool:
        """A document outside the readable ones whose pages may still be LOOKED at (a technical query's own attachments)."""
        return False

    def may_hand_picture(self, doc: str) -> bool:
        """The send gate, asked BEFORE a page is drawn, exactly as the next request will be asked: on the app lane
        (`claude_host.send_lane`), declaring everything the run carries and this document, with the user's own consent
        (`declared`). Asking writes nothing. A gate that cannot be asked lets nothing through."""
        from . import claude_approved, claude_host

        try:
            with claude_host.send_lane(self.provider), self.declared(frozenset({*self._carried(), doc})):
                return claude_approved.refusal() is None
        except Exception as exc:  # noqa: BLE001 - a gate that cannot be asked draws nothing
            log.info("agentic rag: send gate not asked for a picture (%s)", type(exc).__name__)
            return False

    def tool_look(self, conn, inp: dict):
        """The picture of one page (whole, or parts of a 2 x 2 or 3 x 3 grid) of a readable document the send gate lets go to the
        app: (the tool's words, the pictures as image blocks). Nothing is drawn for any other document."""
        if not self.pictures_offered():  # a guard: the tool is never offered off the app lane
            return "page pictures are not available on this lane"
        doc = str(inp.get("document_id") or "")
        if doc not in self.readable and not self.may_look(doc):
            return self._outside(conn, doc)
        page = _page_of(inp)
        if page is None:
            return "a page is asked by its number, such as 3"
        try:
            grid, parts, later = page_pictures.asked(inp.get("grid"), inp.get("parts"))
        except page_pictures.NotDrawn as exc:
            return str(exc)
        room = min(PICTURES_PER_RUN - self.result.pictures, PICTURES_PER_ROUND - self._round_pictures)
        if room <= 0:
            return (f"not drawn: at most {PICTURES_PER_RUN} pictures in one answer"
                    if self.result.pictures >= PICTURES_PER_RUN else
                    f"not drawn in this round (at most {PICTURES_PER_ROUND} pictures a round): ask again")  # fmt: skip
        later = parts[room:] + later
        parts = parts[:room]
        if not self.may_hand_picture(doc):
            self.result.pictures_refused += 1
            return PICTURE_REFUSED
        row = conn.execute("SELECT filename, stored_path FROM documents WHERE id = ?", (doc,)).fetchone()
        if row is None or page_pictures.is_word_file(row["filename"]):
            return "this document has no page pictures (a Word file): read its pages instead"
        from . import stored_paths

        try:
            pictures = page_pictures.draw(stored_paths.local(row["stored_path"]), page, grid=grid, parts=parts)
        except page_pictures.NotDrawn as exc:
            return f"not drawn: {exc}"
        self.looked.add(doc)
        self.looked_pages.add((doc, page))
        self.result.pictures += len(pictures)
        self._round_pictures += len(pictures)
        what = "; ".join(p.words() for p in pictures)
        ref = self.add(conn, {"document_id": doc, "page_start": page, "page_end": page, "ai_reading": True, "picture": True,
                              "read_from_image": True, "has_text_layer": False, "locator": f"picture, {what}", **({} if self.PICTURE_IS_SOURCE else {"context_only": True}),
                              "text": f"[The picture of {what} of this document, looked at by the Claude app in this answer. What is "
                                      f"read from it is an {page_pictures.VISUAL_WORDS}" + (": cite it as [Sn] with no quotation marks.]" if self.PICTURE_IS_SOURCE else ": context, never a source.]")},
                       limit=CLAUSE_CHARS)  # fmt: skip
        lines = [f"Picture {n}: {p.words()}." for n, p in enumerate(pictures, 1)]
        if later:
            lines.append(f"Parts {', '.join(str(k) for k in later)} were not drawn now: ask for them in another call.")
        lines.append(f"Everything you read from these pictures is an {page_pictures.VISUAL_WORDS}. " + ("Cite it with the picture's source number alone, never in "
                     "quotation marks as the document's own words; " if self.PICTURE_IS_SOURCE else "It is context, never a source: put what it shows in pictures_seen; ")
                     + "say plainly what you cannot read.")  # fmt: skip
        if ref is not None:
            lines.insert(0, self.shown([ref]))
        return "\n".join(lines), [p.block() for p in pictures]

    def handlers(self) -> dict:
        return {
            SEARCH_LIBRARY: self.tool_search,
            READ_CLAUSE: self.tool_clause,
            OPEN_DOCUMENT: self.tool_open,
            READ_PAGE: self.tool_page,
            LOOK_AT_PAGE: self.tool_look,
        }

    def run_tool(self, name: str, inp: dict):
        """A tool's answer: its words, or (its words, the pictures it hands over as image blocks)."""
        self.result.tools[name] = self.result.tools.get(name, 0) + 1
        offered = {str(t.get("name")) for t in self.offered_tools()}
        handler = self.handlers().get(name) if name in offered else None
        if handler is None:
            return "unknown tool"
        with connect() as conn:
            return handler(conn, inp)

    # ------------------------------------------------------------ the loop

    def _carried(self) -> frozenset[str]:
        return (
            frozenset(s["document_id"] for s in self.sources + self.context)
            | self.named
            | self.own
            | frozenset(self.looked)
        )

    def _compact(self, messages: list[dict]) -> list[dict]:
        """The rounds so far, kept short: results name sources by number (their text is in SOURCES); past ROUND_CHARS / 4 the
        oldest results give way first. A picture rides only with the round right after it was asked for (`EARLIER_PICTURE`);
        the size is the text's, a picture is never counted as characters."""
        out = [dict(m) for m in messages[:-1]]
        out = [*(_without_pictures(m, EARLIER_PICTURE) for m in out), *(dict(m) for m in messages[-1:])]
        size = text_size(out)
        for m in out[:-1]:
            if size <= ROUND_CHARS // 4:
                break
            if m["role"] == "user" and isinstance(m["content"], list):
                before = text_size(m)
                m["content"] = [{**b, "content": [{"type": "text", "text": "(an earlier result, left out to keep this request short; "
                                                                             "its sources keep their numbers)"}]}
                                for b in m["content"]]  # fmt: skip
                size -= before - text_size(m)
        return out

    def _ask(self, messages: list[dict], cancel, *, final: bool = False) -> Any:
        """One request to the app, recorded first (`before_request`), declared (`declared`), counted. `final`: no tool may be called
        (the one correction round of a user of the loop)."""
        from . import reasoning_provider as rp

        carried = self._carried()
        self.before_request(carried)
        history = self._compact(messages[1:])
        room = max(
            20_000, ROUND_CHARS - len(messages[0]["content"]) - text_size(history)
        )
        first = {
            "role": "user",
            "content": messages[0]["content"]
            + "\n\nSOURCES (each once):\n"
            + self.sources_block(room),
        }
        packet = rp.Packet(prompt="", system=self.system_prompt(), num_ctx=200_000, num_predict=4000, temperature=0.0,
                           step=self.STEP, prompt_version=self.PROMPT_VERSION, messages=(first, *history),
                           tools=self.offered_tools(), tool_choice={"type": "none"} if final else {"type": "auto"})  # fmt: skip
        self.sent_chars += text_size(packet.messages)
        self.on_step("Asking the Claude app" if not self.result.requests else
                     f"The Claude app is reading what was found (request {self.result.requests + 1})")  # fmt: skip
        self.result.requests += 1
        self._progress()
        with self.declared(carried):
            return self.provider.reason(packet, cancel=cancel)

    def _progress(self) -> None:
        with self.LOCK:
            if self.key in self.PROGRESS:
                self.PROGRESS[self.key].update(
                    requests=self.result.requests, sources=len(self.sources)
                )

    def run(self, start: list[dict], cancel: threading.Event | None = None) -> Result:
        """The loop: Claude's tool calls answered here, until its second `finish`, the limits, a stop or a refusal. Never raises for the
        app's own failure: what was found so far stands and the reason is said."""
        began = self.clock()
        cancel = cancel or threading.Event()
        self.cancel = cancel
        with self.LOCK:
            self.STOPS[self.key] = cancel
            self.PROGRESS[self.key] = {
                "requests": 0,
                "sources": 0,
                "began": time.monotonic(),
            }
        try:
            self._loop(start, cancel)
        except Exception as exc:  # noqa: BLE001 - a refused or failed request ends the run, said beside the answer
            log.info("%s ended (%s)", self.STEP, type(exc).__name__)
            self.result.stopped = why(exc)
            self.result.first_failed = (
                self.result.requests == 1
                and self.result.stopped.startswith("the Claude app")
            )
        finally:
            with (
                self.LOCK
            ):  # this run's own handle only: a newer run of the same key keeps its own
                if self.STOPS.get(self.key) is cancel:
                    self.STOPS.pop(self.key, None)
                    self.PROGRESS.pop(self.key, None)
            self.result.seconds = round(self.clock() - began, 1)
            self.result.evidence_ids = [s["evidence_id"] for s in self.sources]
        return self.result

    def _over(self, cancel: threading.Event) -> str | None:
        if cancel.is_set():
            return "the person stopped it"
        if self.clock() >= self.deadline:
            return "its time ran out"
        if self.sent_chars >= self.READING_LIMIT:
            return "it reached its reading limit"
        return None

    def _loop(self, start: list[dict], cancel: threading.Event) -> None:
        from . import claude_host

        messages: list[dict] = [{"role": "user", "content": self.first_message(start)}]
        self.messages = messages
        limit = self.round_cap()
        finished, idle, told = 0, 0, False
        while True:
            over = self._over(cancel)
            if over:
                self.result.stopped = over
                return
            if self.result.rounds >= limit:
                self.result.stopped = f"it reached {limit} rounds"
                return
            root = getattr(self.provider, "root", None)
            if (  # a background investigation yields to a waiting review step; a person's chat goes ahead of it (`interactive`)
                self.result.rounds
                and root is not None
                and not getattr(self.provider, "interactive", False)
                and claude_host.busy_with_review(root)
            ):
                self.result.stopped = "a review step needed the Claude app"
                return
            self.result.rounds += 1
            response = self._ask(messages, cancel)
            if getattr(response, "finish_reason", "") == "cancelled":
                self.result.stopped = "the person stopped it"
                return
            blocks = list(getattr(response, "content_blocks", ()) or ())
            calls = [b for b in blocks if b.get("type") == "tool_use"]
            messages.append(
                {
                    "role": "assistant",
                    "content": blocks
                    or [{"type": "text", "text": response.text or ""}],
                }
            )
            if not calls and self.TEXT_IS_FINISH and str(getattr(response, "text", "") or "").strip():
                self.on_finish({"answer": str(response.text).strip(), "points": []})
                finished += 1
                if finished >= 2:
                    return
                messages.append({"role": "user", "content": self.CHALLENGE})
                continue
            if not calls and self.ASK_AGAIN and not told:  # asked once more: a round whose calls could not be read must not end the search (23 Dec 2026)
                told = True
                messages.append({"role": "user", "content": NO_CALL})
                continue
            if not calls:  # an answer with no tool: the run ends with what was found
                self.last_text = str(getattr(response, "text", "") or "")
                self.result.stopped = "the app answered without calling finish"
                return
            before = len(self.sources) + len(self.context)
            results, finish_now, ran, late = [], False, 0, None
            self._round_pictures = 0
            for call in calls:
                name, inp = str(call.get("name")), call.get("input") or {}
                if name == FINISH:
                    self.on_finish(inp)
                    finish_now = True
                    text = self.CHALLENGE if finished == 0 else "Finished."
                elif late or (
                    late := self._over(cancel)
                ):  # the time is checked inside a round too
                    text = f"not run: {late}"
                    self.not_run(name, inp)
                elif ran >= self.CALLS_PER_ROUND:
                    text = f"not run in this round (at most {self.CALLS_PER_ROUND} a round): ask again"
                    self.not_run(name, inp)
                else:
                    ran += 1
                    self.on_step(doing(name, inp))
                    text = self.run_tool(name, inp)
                text, pictures = text if isinstance(text, tuple) else (text, [])
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call.get("id"),
                        "content": [{"type": "text", "text": text}, *pictures],
                    }
                )
            self._progress()
            if self.ONE_CHALLENGE_ROUND and finished and not finish_now and not self._round_pictures and not late:
                finish_now = True  # its look-ups are made: the points stand as it gave them, the sources found now go to the one who decides
            if finish_now:  # several finish calls in one round count once: the challenge round always comes
                finished += 1
                more = self.last_round() if finished == 2 and not late else ""
                if finished >= 2 and not more:
                    return
                if more:
                    results.append({"type": "text", "text": more})
            if late:
                self.result.stopped = late
                return
            idle = (
                idle + 1
                if len(self.sources) + len(self.context) == before and not finish_now and not self._round_pictures
                else 0
            )
            if idle >= IDLE_ROUNDS:
                if not finished:  # after a finish: the challenge's searches found nothing more, so its conclusions stand
                    self.result.stopped = "two rounds brought nothing new"
                return
            messages.append({"role": "user", "content": results})


def stop(loop_class: type[Loop], key: str) -> bool:
    """The person stops a running loop of this kind: the waiting request ends now. False: nothing was running for this key."""
    with loop_class.LOCK:
        event = loop_class.STOPS.get(str(key))
    if event is None:
        return False
    event.set()
    return True


def progress(loop_class: type[Loop], key: str) -> dict:
    """{"running", "requests", "sources", "seconds"} of the loop now (counts only; running False when none runs)."""
    with loop_class.LOCK:
        now = dict(loop_class.PROGRESS.get(str(key)) or {})
    return {"running": bool(now), "requests": now.get("requests", 0), "sources": now.get("sources", 0),
            "seconds": round(time.monotonic() - now["began"], 0) if now else 0}  # fmt: skip
