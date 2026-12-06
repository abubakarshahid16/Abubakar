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
  * nothing here logs document text: a log line holds a step name and an exception's type; the counts are the user's to record.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, ClassVar

from . import picture_sources
from .db import connect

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
FINISH = "finish"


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
    for p in inp.get("points") or []:
        if isinstance(p, dict) and str(p.get("point") or "").strip():
            sources = [
                int(n)
                for n in p.get("sources") or []
                if isinstance(n, int) and 1 <= n <= count
            ]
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
                }
            )
    return out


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
    return "an error"


class Loop:
    """One agentic run. A user of the loop sets `readable` (what the person may read, narrowed by its own rules) and `authority`
    (what may be kept as a citable S source; every other readable passage is C context), and implements `store`, `label`,
    `first_message`, `round_cap`, `before_request` and `declared`. `provider` answers each round (the connected app; a test passes
    its own)."""

    STEP = "agentic_rag"
    SYSTEM = ""
    TOOLS: ClassVar[tuple[dict, ...]] = ()
    PROMPT_VERSION = "agentic-rag-v1"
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
        if doc not in self.authority or (reading and not self.readings_citable):
            if reading:  # context (never stored, never cited here), and it says what it is
                label_words = f"{picture_sources.AI_READING_WORDS}; {CONTEXT}"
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
                             "page_end": passage["page_end"], "text": cut(stored["quote"], limit),
                             "label": f"{self.reading_label(conn, doc)} ({picture_sources.AI_READING_WORDS})" if reading else self.label(conn, doc),
                             "ai_reading": reading,
                             "locator": passage.get("locator"), "seq": self._next()})  # fmt: skip
        return f"S{len(self.sources)}"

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
            found = TC.find_clause(pages, w, max_chars=CLAUSE_CHARS)
            if found is None:
                if w == number:
                    said.append(
                        f"clause {number} was not found as a heading in this document"
                    )
                continue
            ref = self.add(conn, {"document_id": doc, "page_start": found["page"], "page_end": found["page"], "text": found["text"],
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

    def tool_open(self, conn, inp: dict) -> str:
        number = str(inp.get("number") or "")[:80].strip()
        places = self.tag_places(
            conn, number
        )  # a TAG's number: where it stands on the drawings (context, never a source)
        found = self.documents_numbered(
            conn, number
        )  # readable and not blocked only (`self.readable`)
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

    def handlers(self) -> dict:
        return {
            SEARCH_LIBRARY: self.tool_search,
            READ_CLAUSE: self.tool_clause,
            OPEN_DOCUMENT: self.tool_open,
            READ_PAGE: self.tool_page,
        }

    def run_tool(self, name: str, inp: dict) -> str:
        self.result.tools[name] = self.result.tools.get(name, 0) + 1
        offered = {str(t.get("name")) for t in self.TOOLS}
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
        )

    def _compact(self, messages: list[dict]) -> list[dict]:
        """The rounds so far, kept short: results name sources by number (their text is in SOURCES); past ROUND_CHARS / 4 the
        oldest results give way first."""
        out = [dict(m) for m in messages]
        size = len(json.dumps(out))
        for m in out[:-1]:
            if size <= ROUND_CHARS // 4:
                break
            if m["role"] == "user" and isinstance(m["content"], list):
                before = len(json.dumps(m))
                m["content"] = [{**b, "content": [{"type": "text", "text": "(an earlier result, left out to keep this request short; "
                                                                             "its sources keep their numbers)"}]}
                                for b in m["content"]]  # fmt: skip
                size -= before - len(json.dumps(m))
        return out

    def _ask(self, messages: list[dict], cancel, *, final: bool = False) -> Any:
        """One request to the app, recorded first (`before_request`), declared (`declared`), counted. `final`: no tool may be called
        (the one correction round of a user of the loop)."""
        from . import reasoning_provider as rp

        carried = self._carried()
        self.before_request(carried)
        history = self._compact(messages[1:])
        room = max(
            20_000, ROUND_CHARS - len(messages[0]["content"]) - len(json.dumps(history))
        )
        first = {
            "role": "user",
            "content": messages[0]["content"]
            + "\n\nSOURCES (each once):\n"
            + self.sources_block(room),
        }
        packet = rp.Packet(prompt="", system=self.SYSTEM, num_ctx=200_000, num_predict=4000, temperature=0.0, step=self.STEP,
                           prompt_version=self.PROMPT_VERSION, messages=(first, *history), tools=self.TOOLS,
                           tool_choice={"type": "none"} if final else {"type": "auto"})  # fmt: skip
        self.sent_chars += len(json.dumps(packet.messages))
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
        if self.sent_chars >= TOTAL_CHARS:
            return "it reached its reading limit"
        return None

    def _loop(self, start: list[dict], cancel: threading.Event) -> None:
        from . import claude_host

        messages: list[dict] = [{"role": "user", "content": self.first_message(start)}]
        self.messages = messages
        limit = self.round_cap()
        finished, idle = 0, 0
        while True:
            over = self._over(cancel)
            if over:
                self.result.stopped = over
                return
            if self.result.rounds >= limit:
                self.result.stopped = f"it reached {limit} rounds"
                return
            root = getattr(self.provider, "root", None)
            if (
                self.result.rounds
                and root is not None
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
            if not calls:  # an answer with no tool: the run ends with what was found
                self.last_text = str(getattr(response, "text", "") or "")
                self.result.stopped = "the app answered without calling finish"
                return
            before = len(self.sources) + len(self.context)
            results, finish_now, ran, late = [], False, 0, None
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
                elif ran >= CALLS_PER_ROUND:
                    text = f"not run in this round (at most {CALLS_PER_ROUND} a round): ask again"
                else:
                    ran += 1
                    text = self.run_tool(name, inp)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call.get("id"),
                        "content": [{"type": "text", "text": text}],
                    }
                )
            self._progress()
            if finish_now:  # several finish calls in one round count once: the challenge round always comes
                finished += 1
                if finished >= 2:
                    return
            if late:
                self.result.stopped = late
                return
            idle = (
                idle + 1
                if len(self.sources) + len(self.context) == before and not finish_now
                else 0
            )
            if idle >= IDLE_ROUNDS:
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
