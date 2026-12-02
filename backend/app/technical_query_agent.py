"""AGENTIC INVESTIGATION OF A TECHNICAL QUERY THROUGH THE CONNECTED CLAUDE APP (owner's permanent direction, 2 Dec 2026: agentic RAG,
activated and validated in TQ / CFC first, then reused by the review, chat and comparison).

Before the reply is written, the Claude app connected through MCP (USD 0, the owner's subscription) investigates the query in a
bounded loop of tool-like steps. Each step is ONE request in the app's task lane (`claude_host.HostProvider`): Claude asks for
material, this computer answers within the person's access, and Claude asks again, until it finishes:

  * `search_library`   search the documents the person may read (all of them, or the ones it names), again with other words when the
                       first evidence is thin;
  * `read_clause`      the complete clause of one document by its number, with its parent and the clauses before and after it;
  * `open_document`    a document by its number (a specification, a standard, a drawing a passage refers to): which documents carry it,
                       and its best passages for the question; only documents the person may read;
  * `earlier_replies`  earlier approved COMPANY replies that carry a number (`correspondence_store`; held-out numbers are outside every
                       scope already): a precedent, never an authority;
  * `finish`           the question points, the sources that answer each, the points still unanswered. The first `finish` is answered
                       with a challenge (look for what contradicts each conclusion: an exception, a later revision, a deviation, a
                       wrong item); the second is final.

Every source handed to Claude is first kept as a proposed source of the query (`technical_queries.store_found`: its quote verbatim on
its pages), so the reply can cite it and the existing checks (`technical_query_auto.checked_reply`: every quote in its cited source, no
source it was not given) judge the reply exactly as before. Nothing here writes the reply.

WHAT MAY BE CITED (coordinator's decision on review A of b6afb313): the look-through may READ every document the person may open, but
only contracts, held standards and numbered, signed COMPANY replies are kept as sources and may be cited (S numbers); any other
document is handed over as "context, not an authority" (C numbers) and is never kept or cited. Under a benchmark policy
(`correspondence_store.policy()` is not "normal") only those authorities are read at all, never a correspondence item with no number,
and never a document of the tested query's own number (`technical_query_auto._held_out(item)`, as the evidence job).

LIMITS ARE ADAPTIVE, never a fixed retrieval cut: the rounds grow with the question's points (`round_limit`), the time with the setting
(`technical_query_agent_minutes`); the loop also ends when two rounds bring nothing new. The person can stop it (`stop`). Every request
is counted (`requests`), with the seconds, in the query's history and beside the reply.

PRIVACY (CLAUDE.md rule 1, owner decisions of 1 Dec 2026, #1584: through the connected Claude app every library document the person
may open may go). Each request declares every document its material carries (`claude_approved.technical_query_lane`), after the
query's consent record holds them (`technical_query_claude.record`); the send gate (`claude_approved.refusal` inside
`claude_app_lane.app_request`) decides as for every app request: the block list, Local only, an unfiled attachment of another query.
The whole path needs the query lane (`TECHNICAL_QUERY_MCP_ENABLED`, `AIM_MCP_HOST_ENABLED`) and its own way-back switch
(`TECHNICAL_QUERY_AGENT_ENABLED`). Nothing here logs document text: the history line holds counts.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from .db import connect

log = logging.getLogger(__name__)

STEP = "technical_query_investigation"
#: Characters of one source handed to Claude (a clause: CLAUSE_CHARS). A longer one is cut with a visible mark.
SOURCE_CHARS = 3000
CLAUSE_CHARS = 6000
#: Results one search gives (the person may ask again with other words, as often as the rounds allow).
SEARCH_HITS = 8
#: Tool calls run in one round; more are answered "not run in this round" (Claude may ask for them again).
CALLS_PER_ROUND = 6
#: Rounds that bring no new source before the loop ends by itself.
IDLE_ROUNDS = 2

SEARCH = {
    "name": "search_library",
    "description": "Search the project's documents the person may read (contracts, company standards, held standards, earlier replies, "
    "other project documents). Use other words, a clause number or a tag when the first search is thin. Optional: document_ids "
    "narrows the search to those documents.",
    "input_schema": {"type": "object", "properties": {"query": {"type": "string"}, "document_ids": {"type": "array", "items": {"type": "string"}}},
                     "required": ["query"]},
}  # fmt: skip
CLAUSE = {
    "name": "read_clause",
    "description": "Read one clause of a document completely, by its number (\"7.3.2\"), with its parent clause and the clauses just "
    "before and after it.",
    "input_schema": {"type": "object", "properties": {"document_id": {"type": "string"}, "clause": {"type": "string"}},
                     "required": ["document_id", "clause"]},
}  # fmt: skip
OPEN = {
    "name": "open_document",
    "description": "Open a document by the number a passage or the question names (a specification, a standard, a drawing, a "
    "schedule): which documents carry that number and its best passages for the question.",
    "input_schema": {"type": "object", "properties": {"number": {"type": "string"}, "looking_for": {"type": "string"}},
                     "required": ["number"]},
}  # fmt: skip
REPLIES = {
    "name": "earlier_replies",
    "description": "Search earlier approved COMPANY replies to other queries (signed, numbered). A precedent to compare with, never "
    "an authority: the contract and the standards decide.",
    "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
}  # fmt: skip
FINISH = {
    "name": "finish",
    "description": "End the investigation: the question points, for each the S numbers of the sources that answer it (empty when none "
    "does), and whether it is answered.",
    "input_schema": {"type": "object", "required": ["points"], "properties": {"points": {"type": "array", "items": {
        "type": "object", "required": ["point", "sources", "answered"],
        "properties": {"point": {"type": "string"}, "sources": {"type": "array", "items": {"type": "integer"}},
                       "answered": {"type": "boolean"}}}}}},
}  # fmt: skip
TOOLS = (SEARCH, CLAUSE, OPEN, REPLIES, FINISH)

SYSTEM = """You investigate a contractor's technical query (a TQ or a CFC) for COMPANY's engineer, before COMPANY's reply is written.
You do not write the reply. You find, in the project's documents on this computer, the text that decides each point of the query.

1. Split the query into its question points (each numbered item, each separate thing asked).
2. For each point find the governing text: search the library; read the COMPLETE clause and the clauses next to it (a requirement
   often continues, or is qualified, in the next clause); when a passage or the question names another document by its number (a
   specification, a standard, a schedule, a drawing), open that document; look at earlier approved COMPANY replies on the same subject
   as precedents.
3. When the evidence for a point is thin, search again with other words, the clause number, the equipment tag or the document number.
4. Call finish when every point has its governing text or nothing more can be found. Cite sources by their S numbers.
The contractor's own attachments are context, never an authority. Never invent a source, a clause or a number."""

CHALLENGE = (
    "Before this ends, challenge your own conclusions. For each point: does the source you name really say it (its exact words)? "
    "Is there an exception, a later revision, a deviation, an order of precedence or another clause that changes it? Is it about the "
    "same item? Look with the tools where you are not sure, then call finish again with the points as they now stand."
)

_STOPS: dict[str, threading.Event] = {}
#: What a running investigation has done so far, for the query page (counts only): {query id: {...}}.
_PROGRESS: dict[str, dict] = {}
_STOPS_LOCK = threading.Lock()
#: Characters of the material of ONE request (the sources shown in full, newest first) and of all of a query's requests together.
ROUND_CHARS = 120_000
TOTAL_CHARS = 1_500_000
#: The longest clause number read ("7.3.2.1"): a longer text is no clause number.
CLAUSE_NUMBER = re.compile(r"\d{1,4}(?:\.\d{1,4}){0,7}")
#: The longest point kept from `finish`; a longer one is cut with a mark.
POINT_CHARS = 400
CONTEXT = "context, not an authority"


def enabled() -> bool:
    """The investigation runs: its own way-back switch and the query lane to the connected Claude app."""
    from . import claude_host
    from .config import settings

    return bool(getattr(settings, "technical_query_agent_enabled", True)) and claude_host.lane_on(claude_host.TECHNICAL_QUERY)


def stop(query_id: str) -> bool:
    """The person stops a running investigation: the waiting request ends now; the reply is written from what was found. False:
    nothing was running for this query."""
    with _STOPS_LOCK:
        event = _STOPS.get(str(query_id))
    if event is None:
        return False
    event.set()
    return True


def progress(query_id: str) -> dict:
    """{"running", "requests", "sources", "seconds"} of the query's investigation now (counts only; running False when none runs)."""
    with _STOPS_LOCK:
        now = dict(_PROGRESS.get(str(query_id)) or {})
    return {"running": bool(now), "requests": now.get("requests", 0), "sources": now.get("sources", 0),
            "seconds": round(time.monotonic() - now["began"], 0) if now else 0}  # fmt: skip


def round_limit(points: int) -> int:
    """Rounds the loop may take: enough to search, read and follow references for every point, then a challenge."""
    return min(24, 6 + 3 * max(1, int(points)))


def policy() -> str:
    """The hold-out policy in force ("normal" outside a benchmark: `correspondence_store.policy`)."""
    from . import correspondence_store

    return correspondence_store.policy()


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
        return [str(p.get("point") or "").strip() for p in self.points if not p.get("answered") and str(p.get("point") or "").strip()]

    def marks(self) -> list[str]:
        """The lines beside the reply: what the investigation did and what it left open (counts and the points' own words)."""
        line = (f"Looked through the documents with the Claude app first: {self.requests} question(s) to the Claude app, no cost; "
                f"{len(self.evidence_ids)} source(s) that may be cited, {self.context_read} passage(s) read as context only; "
                f"{self.seconds:.0f} s")  # fmt: skip
        if self.stopped != "finished":
            line += f"; it stopped early: {self.stopped}"
        out = [line + "."]
        if not self.points:
            out.append("No point-by-point check was made: the look-through ended before the Claude app listed the points.")
        out += [f"Still unanswered after the look-through: {p}" for p in self.unanswered()]
        return out


def _cut(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + " [cut here: the rest of this passage is longer]"


def _norm(number: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (number or "").upper())


class Investigation:
    """One query's investigation. `provider` answers each round (the connected app; a test passes its own); `allowed` is what the person
    may read; `own` the query's own attachments (context only); `material` the query's own mail and attachments as text; `item` the
    query (its number decides, in a benchmark, which documents hold its OWN answer: `technical_query_auto._held_out(item)`, the same
    rule as the evidence job's); `held` replaces that set when given."""

    def __init__(self, query_id: str, question: str, *, allowed, attachment_documents, own=frozenset(), material: str = "",
                 user_id: str | None = None, provider=None, minutes: float | None = None, clock=time.monotonic,
                 held=None, item: dict | None = None) -> None:  # fmt: skip
        from . import technical_query_auto, technical_query_contracts as C, technical_query_match
        from .config import settings

        self.query_id, self.question, self.user_id = str(query_id), question, user_id
        # held-out numbers and, under a benchmark policy, every document of the query's own number: never searched, read, opened,
        # listed or sent by any tool (review B of b6afb313)
        held = technical_query_auto._held_out(item) if held is None else frozenset(held)
        self.attachments = frozenset(attachment_documents)
        readable = frozenset(allowed) - self.attachments - held
        with connect() as conn:
            readable = frozenset(d for d in readable if not _blocked(conn, d))  # a blocked file: never read, never stored
            replies = frozenset(C.approved_reply_ids(readable, conn))
            unnumbered = _unnumbered_correspondence(conn, readable)
        # what may be STORED and CITED: contracts, held standards and numbered, signed COMPANY replies (coordinator's decision on
        # review A of b6afb313); everything else the person may open is read as context only. Under a benchmark policy only these.
        self.authority = frozenset(C.contract_ids(readable)) | C.standard_ids(readable) | replies
        self.readable = readable if policy() == "normal" else self.authority - unnumbered
        self.own, self.material = frozenset(own), material
        self.provider = provider
        self.clock = clock
        self.deadline = clock() + 60.0 * float(minutes if minutes is not None else getattr(settings, "technical_query_agent_minutes", 15))
        self.sources: list[dict] = []  # S1.. citable: {"evidence_id", "document_id", "page_start", "page_end", "text", "label"}
        self.context: list[dict] = []  # C1.. context only: never stored, never cited
        self.named: set[str] = set()  # documents NAMED in a result (open_document's listing): declared like the ones read
        self.tags_unread: str | None = None  # after a tag lookup: how many drawings were not read for tags yet (rule 4)
        self.question_unread: str | None = None  # the same, for the tags the query itself names (said in the opening message)
        self.result = Result()
        self.consented: set[str] = set()
        self.sent_chars = 0
        self.terms = technical_query_match.key_terms(question)
        self.found_for = technical_query_auto.key(question)  # the query's own wording, never the words Claude searched with
        self.began = clock()

    # ------------------------------------------------------------ sources

    def _label(self, conn, document_id: str) -> str:
        from . import technical_query_contracts as C

        kind, name = C.source_of(conn, document_id)
        return f"{kind}: {name}" if name else kind

    def add(self, conn, passage: dict, *, limit: int = SOURCE_CHARS) -> str | None:
        """One passage handed over: an AUTHORITY's is kept as a proposed source of the query and numbered S (citable); any other
        readable document's is numbered C and marked context (never stored, never cited). None: not readable, blocked, or (an
        authority's) not verbatim on its pages."""
        from . import technical_queries

        doc = str(passage.get("document_id") or "")
        if doc not in self.readable or passage.get("page_start") is None or passage.get("page_end") is None:
            return None
        text = (passage.get("text") or "").strip()
        if doc not in self.authority:
            for n, c in enumerate(self.context, 1):
                if c["document_id"] == doc and c["page_start"] == passage["page_start"] and c["raw"] == text:
                    return f"C{n}"
            self.context.append({"document_id": doc, "page_start": passage["page_start"], "page_end": passage["page_end"], "raw": text,
                                 "text": _cut(text, limit), "label": f"{self._label(conn, doc)} ({CONTEXT})",
                                 "locator": passage.get("locator"), "seq": self._next()})  # fmt: skip
            self.result.context_read += 1
            return f"C{len(self.context)}"
        stored = technical_queries.store_found(conn, self.query_id, passage, terms=self.terms, found_for=self.found_for, refresh=False)
        if stored is None:
            return None
        for n, s in enumerate(self.sources, 1):
            if s["evidence_id"] == stored["evidence_id"]:
                return f"S{n}"
        self.sources.append({"evidence_id": stored["evidence_id"], "document_id": doc, "page_start": passage["page_start"],
                             "page_end": passage["page_end"], "text": _cut(stored["quote"], limit), "label": self._label(conn, doc),
                             "locator": passage.get("locator"), "seq": self._next()})  # fmt: skip
        return f"S{len(self.sources)}"

    def number_row(self, conn, row: dict) -> str | None:
        """Number a source the query already holds (the automatic selection), as it is: never stored again. Only an authority's."""
        doc = str(row.get("document_id") or "")
        if doc not in self.authority or not (row.get("exact_quote") or "").strip():
            return None
        for n, s in enumerate(self.sources, 1):
            if s["evidence_id"] == row["id"]:
                return f"S{n}"
        self.sources.append({"evidence_id": row["id"], "document_id": doc, "page_start": row.get("page_start"),
                             "page_end": row.get("page_end"), "text": _cut(row["exact_quote"], SOURCE_CHARS),
                             "label": self._label(conn, doc), "locator": row.get("locator"), "seq": self._next()})  # fmt: skip
        return f"S{len(self.sources)}"

    def _next(self) -> int:
        self._seq = getattr(self, "_seq", 0) + 1
        return self._seq

    def _entry(self, ref: str) -> dict:
        return (self.sources if ref[0] == "S" else self.context)[int(ref[1:]) - 1]

    def _head(self, ref: str) -> str:
        s = self._entry(ref)
        pages = f"page {s['page_start']}" if s["page_start"] == s["page_end"] else f"pages {s['page_start']}-{s['page_end']}"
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
        refs = [f"S{n}" for n in range(1, len(self.sources) + 1)] + [f"C{n}" for n in range(1, len(self.context) + 1)]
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

    def _search(self, query: str, within: frozenset[str]) -> list[dict]:
        from . import search, technical_query_contracts as C

        if not query.strip() or not within:
            return []
        res = search.search(query, limit=SEARCH_HITS, rerank=True, dense=True, allowed_document_ids=within,
                            candidates=C.WIDE_CANDIDATES, rerank_candidates=C.WIDE_SHORTLIST)  # fmt: skip
        return [h for h in (res.get("hits") or []) if (h.get("text") or "").strip()]

    def tag_places(self, conn, text: str, within: frozenset[str] | None = None) -> list[str]:
        """Where the tags `text` names stand, among the tags already read from drawings (`drawing_tags`, nothing read here): each
        place a C context line ("P-101A (looks like an equipment tag) found on the drawing at x .., y .. of page N ..."), never an S
        source; a word counts only when it is itself a tag by the drawing reader's rules (never a standard or material code)."""
        from . import drawing_tags

        self.tags_unread = None
        if not drawing_tags.enabled():
            return []
        scope = self.readable if within is None else self.readable & within
        refs: list[str] = []
        self.tags_unread = drawing_tags.unread_words(drawing_tags.not_read_yet(conn, scope)) if drawing_tags.names_a_tag(text) else None
        for word in dict.fromkeys(w.strip(drawing_tags._TRIM).upper() for w in (text or "").split()):
            if not drawing_tags.kind_of(word):
                continue
            for hit in drawing_tags.find(conn, word, scope, limit=6)["hits"]:
                raw = f"{hit['tag']} ({drawing_tags.kind_words(hit['kind'])}) {drawing_tags.where_words(hit)}"
                doc = hit["document_id"]
                known = next((n for n, c in enumerate(self.context, 1) if c["document_id"] == doc and c["raw"] == raw), None)
                if known is None:
                    self.context.append({"document_id": doc, "page_start": hit["page_no"], "page_end": hit["page_no"], "raw": raw,
                                         "text": raw, "label": f"{self._label(conn, doc)} (a tag on a drawing, {CONTEXT})",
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
        within = self.readable & frozenset(str(d) for d in ids) if isinstance(ids, list) and ids else self.readable
        query = str(inp.get("query") or "")
        refs = [r for h in self._search(query, within) if (r := self.add(conn, h)) is not None]
        return self.shown(refs + self.tag_places(conn, query, within)) + self._unread_line()

    def tool_clause(self, conn, inp: dict) -> str:
        from . import technical_query_cited as TC

        doc, number = str(inp.get("document_id") or ""), str(inp.get("clause") or "").strip().rstrip(".")
        if doc not in self.readable:
            return "not found among the documents you may read"
        if len(number) > 24 or not CLAUSE_NUMBER.fullmatch(number):
            return "a clause is asked by its number, such as 7.3.2"
        pages = TC._part_pages(conn, doc)
        parts = number.split(".")
        wanted = [number]
        if len(parts) > 1:
            wanted.insert(0, ".".join(parts[:-1]))  # the parent clause
        if int(parts[-1]) > 1:
            wanted.append(".".join([*parts[:-1], str(int(parts[-1]) - 1)]))  # the clause before
        wanted += [".".join([*parts[:-1], str(int(parts[-1]) + 1)]), f"{number}.1"]  # the clause after, the first sub-clause
        refs, said = [], []
        for w in wanted:
            found = TC.find_clause(pages, w, max_chars=CLAUSE_CHARS)
            if found is None:
                if w == number:
                    said.append(f"clause {number} was not found as a heading in this document")
                continue
            ref = self.add(conn, {"document_id": doc, "page_start": found["page"], "page_end": found["page"], "text": found["text"],
                                  "locator": found["heading"], "cited": True}, limit=CLAUSE_CHARS)  # fmt: skip
            if ref is not None:
                refs.append(ref)
                if found["shortened"]:
                    said.append(f"[{ref}] is the start of a longer clause: ask for its sub-clauses")
        return "\n".join(said + [self.shown(refs)])

    def documents_numbered(self, conn, number: str) -> list[dict]:
        """The readable documents that carry `number` (their recorded number, a standard's identifier, or the file name)."""
        from .aim_review import library as L

        want = _norm(number)
        if len(want) < 4:
            return []
        out = []
        for e in L.library(conn, within=self.readable):
            names = {_norm(str(e.get(k) or "")) for k in ("document_number", "title")} | {_norm(L.identifier_of(e))}
            names.add(_norm(str(e.get("filename") or "").rsplit(".", 1)[0]))
            if any(want == n or (len(want) >= 6 and want in n) for n in names if n):
                out.append(e)
        return out

    def tool_open(self, conn, inp: dict) -> str:
        number = str(inp.get("number") or "")[:80].strip()
        places = self.tag_places(conn, number)  # a TAG's number: where it stands on the drawings (context, never a source)
        found = self.documents_numbered(conn, number)  # readable and not blocked only (`self.readable`)
        if not found and places:
            return f"No document carries the number {number!r}; it is a tag on these drawings:\n{self.shown(places)}{self._unread_line()}"
        if not found:
            return f"no document you may read carries the number {number!r} (it may not be held here){self._unread_line()}"
        from .aim_review import library as L

        shown = found[:8]
        self.named |= {e["id"] for e in shown}  # NAMED in this result: declared and recorded before the request that carries it
        listed = "\n".join(f"- document {e['id']}: {e.get('title') or L.identifier_of(e)} ({self._label(conn, e['id'])}"
                           + ("" if e["id"] in self.authority else f", {CONTEXT}") + ")" for e in shown)  # fmt: skip
        looking = str(inp.get("looking_for") or "") or self.question
        refs = [r for h in self._search(looking, frozenset(e["id"] for e in shown)) if (r := self.add(conn, h)) is not None]
        more = f"\n({len(found) - 8} more carry it)" if len(found) > 8 else ""
        tag_line = f"\n\nIt is also a tag on these drawings:\n{self.shown(places)}" if places else ""
        return f"Documents carrying {number}:\n{listed}{more}\n\nTheir best passages for this:\n{self.shown(refs)}{tag_line}{self._unread_line()}"

    def tool_replies(self, conn, inp: dict) -> str:
        from . import technical_query_contracts as C

        replies = frozenset(C.approved_reply_ids(self.readable, conn))
        if not replies:
            return "no earlier approved COMPANY reply with a number is held that you may read"
        refs = [r for h in self._search(str(inp.get("query") or ""), replies) if (r := self.add(conn, h)) is not None]
        return "Earlier approved COMPANY replies (precedents, not authorities):\n" + self.shown(refs)

    def run_tool(self, name: str, inp: dict) -> str:
        self.result.tools[name] = self.result.tools.get(name, 0) + 1
        with connect() as conn:
            if name == "search_library":
                return self.tool_search(conn, inp)
            if name == "read_clause":
                return self.tool_clause(conn, inp)
            if name == "open_document":
                return self.tool_open(conn, inp)
            if name == "earlier_replies":
                return self.tool_replies(conn, inp)
        return "unknown tool"

    # ------------------------------------------------------------ the loop

    def _first_message(self, start: list[dict]) -> str:
        with connect() as conn:
            for e in start:
                self.number_row(conn, e)
            self.tag_places(conn, self.question)  # a tag the query names: where it stands on the drawings, as context
            self.question_unread = self.tags_unread
        return self._head_text()

    def _head_text(self) -> str:
        from . import technical_query_auto

        items = technical_query_auto.items_of_question(self.question) or []
        listed = "\n".join(f"{i}. {t}" for i, t in enumerate(items, 1))
        parts = [f"THE QUERY:\n{self.question}"]
        if listed:
            parts.append(f"ITS NUMBERED ITEMS:\n{listed}")
        if self.material:
            parts.append(f"THE QUERY'S OWN MAIL AND ATTACHMENTS (context, never an authority):\n{self.material}")
        if self.question_unread:
            parts.append(f"TAGS ON DRAWINGS: {self.question_unread}.")
        parts.append("Sources numbered S may be cited; passages numbered C are context, not an authority, and are never cited.")
        return "\n\n".join(parts)

    def _carried(self) -> frozenset[str]:
        return frozenset(s["document_id"] for s in self.sources + self.context) | self.named | self.own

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

    def _ask(self, messages: list[dict], cancel) -> Any:
        """One request to the app, declared and recorded first (`technical_query_claude.record`), counted."""
        from . import claude_approved, technical_query_claude
        from . import reasoning_provider as rp

        carried = self._carried()
        new = set(carried) - self.consented
        if new:
            with connect() as conn:
                technical_query_claude.record(conn, self.query_id, carried, self.user_id)
            self.consented |= new
        history = self._compact(messages[1:])
        room = max(20_000, ROUND_CHARS - len(messages[0]["content"]) - len(json.dumps(history)))
        first = {"role": "user", "content": messages[0]["content"] + "\n\nSOURCES (each once):\n" + self.sources_block(room)}
        packet = rp.Packet(prompt="", system=SYSTEM, num_ctx=200_000, num_predict=4000, temperature=0.0, step=STEP,
                           prompt_version="tq-investigation-v2", messages=(first, *history), tools=TOOLS,
                           tool_choice={"type": "auto"})  # fmt: skip
        self.sent_chars += len(json.dumps(packet.messages))
        self.result.requests += 1
        self._progress()
        # declared (the gate reads `carrying`) and consented to for the connected app only, as the route's automatic selection is
        with claude_approved.technical_query_lane(carried, own_attachments=carried), claude_approved.carrying(carried):
            return self.provider.reason(packet, cancel=cancel)

    def _progress(self) -> None:
        with _STOPS_LOCK:
            if self.query_id in _PROGRESS:
                _PROGRESS[self.query_id].update(requests=self.result.requests, sources=len(self.sources))

    def run(self, start: list[dict], cancel: threading.Event | None = None) -> Result:
        """The loop: Claude's tool calls answered here, until its second `finish`, the limits, a stop or a refusal. Never raises for the
        app's own failure: what was found so far stands and the reason is said."""
        began = self.clock()
        cancel = cancel or threading.Event()
        with _STOPS_LOCK:
            _STOPS[self.query_id] = cancel
            _PROGRESS[self.query_id] = {"requests": 0, "sources": 0, "began": time.monotonic()}
        try:
            self._loop(start, cancel)
        except Exception as exc:  # noqa: BLE001 - a refused or failed request ends the investigation, said beside the reply
            log.info("technical query investigation ended (%s)", type(exc).__name__)
            self.result.stopped = _why(exc)
            self.result.first_failed = self.result.requests == 1 and self.result.stopped.startswith("the Claude app")
        finally:
            with _STOPS_LOCK:  # this run's own handle only: a newer run of the same query keeps its own
                if _STOPS.get(self.query_id) is cancel:
                    _STOPS.pop(self.query_id, None)
                    _PROGRESS.pop(self.query_id, None)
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
        from . import claude_host, technical_query_auto

        messages: list[dict] = [{"role": "user", "content": self._first_message(start)}]
        limit = round_limit(len(technical_query_auto.items_of_question(self.question) or []))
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
            if self.result.rounds and root is not None and claude_host.busy_with_review(root):
                self.result.stopped = "a review step needed the Claude app"
                return
            self.result.rounds += 1
            response = self._ask(messages, cancel)
            if getattr(response, "finish_reason", "") == "cancelled":
                self.result.stopped = "the person stopped it"
                return
            blocks = list(getattr(response, "content_blocks", ()) or ())
            calls = [b for b in blocks if b.get("type") == "tool_use"]
            messages.append({"role": "assistant", "content": blocks or [{"type": "text", "text": response.text or ""}]})
            if not calls:  # an answer with no tool: the investigation ends with what was found
                self.result.stopped = "the app answered without calling finish"
                return
            before = len(self.sources) + len(self.context)
            results, finish_now, ran, late = [], False, 0, None
            for call in calls:
                name, inp = str(call.get("name")), call.get("input") or {}
                if name == "finish":
                    self.result.points = _points(inp, len(self.sources))
                    finish_now = True
                    text = CHALLENGE if finished == 0 else "Finished."
                elif late or (late := self._over(cancel)):  # the time is checked inside a round too
                    text = f"not run: {late}"
                elif ran >= CALLS_PER_ROUND:
                    text = f"not run in this round (at most {CALLS_PER_ROUND} a round): ask again"
                else:
                    ran += 1
                    text = self.run_tool(name, inp)
                results.append({"type": "tool_result", "tool_use_id": call.get("id"), "content": [{"type": "text", "text": text}]})
            self._progress()
            if finish_now:  # several finish calls in one round count once: the challenge round always comes
                finished += 1
                if finished >= 2:
                    return
            if late:
                self.result.stopped = late
                return
            idle = idle + 1 if len(self.sources) + len(self.context) == before and not finish_now else 0
            if idle >= IDLE_ROUNDS:
                self.result.stopped = "two rounds brought nothing new"
                return
            messages.append({"role": "user", "content": results})


def _blocked(conn, doc: str) -> bool:
    from . import technical_query_material

    return technical_query_material._blocked(conn, doc)


def _unnumbered_correspondence(conn, ids: frozenset[str]) -> frozenset[str]:
    """Recognised correspondence items with no number among `ids` (could be any query's answer): out under a benchmark policy."""
    import sqlite3

    try:
        rows = conn.execute("SELECT document_id FROM correspondence_items WHERE reference IS NULL AND kind IS NOT NULL").fetchall()
    except sqlite3.OperationalError:
        return frozenset()
    return frozenset(r[0] for r in rows) & ids


def _points(inp: dict, count: int) -> list[dict]:
    out = []
    for p in inp.get("points") or []:
        if isinstance(p, dict) and str(p.get("point") or "").strip():
            sources = [int(n) for n in p.get("sources") or [] if isinstance(n, int) and 1 <= n <= count]
            text = " ".join(str(p["point"]).split())
            text = text if len(text) <= POINT_CHARS else text[:POINT_CHARS].rstrip() + " [cut]"
            out.append({"point": text, "sources": sources, "answered": bool(p.get("answered")) and bool(sources)})
    return out


def _why(exc: BaseException) -> str:
    from . import claude_host

    if isinstance(exc, claude_host.HostRefused):
        return "the Claude app did not answer in time" if "in time" in str(exc) else "the Claude app could not be reached"
    name = type(exc).__name__
    if name in ("DocumentNotApproved", "ProviderRefused"):
        return "a document may not be sent to the Claude app"
    return "an error"


def draft_evidence(item: dict[str, Any], result: Result, automatic: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The passages the reply is written from: the ones the investigation's final points name first, then every other source it read,
    then the automatic selection; each once, never a superseded or rejected row."""
    named = [eid for p in result.points for n in p["sources"] if (eid := result.evidence_ids[n - 1] if n <= len(result.evidence_ids) else None)]
    order = list(dict.fromkeys([*named, *result.evidence_ids]))
    rows = {e["id"]: e for e in item.get("evidence", [])}
    picked = [rows[i] for i in order if i in rows and rows[i]["evidence_state"] != "rejected" and rows[i]["supersession_state"] != "superseded"]
    seen = {e["id"] for e in picked}
    return picked + [e for e in automatic if e["id"] not in seen]


def record(query_id: str, result: Result, user_id: str | None) -> None:
    """The query's history line: counts only (requests, rounds, seconds, sources, tools), never a passage."""
    from . import technical_queries

    with connect() as conn:
        technical_queries._event(conn, query_id, "investigated", user_id, json.dumps({
            "requests": result.requests, "rounds": result.rounds, "seconds": result.seconds, "sources": len(result.evidence_ids),
            "points": len(result.points), "unanswered": len(result.unanswered()), "stopped": result.stopped, "tools": result.tools,
            "context_read": result.context_read}))  # fmt: skip


def investigate_for_draft(query_id: str, item: dict[str, Any], question: str, start: list[dict[str, Any]], *, allowed,
                          attachment_documents, user_id: str | None, provider=None) -> Result:  # fmt: skip
    """The investigation before a Claude-app reply with nothing ticked (api/technical_queries.generate_query_draft): the query's own
    mail and attachments as context (`technical_query_material`), the automatic selection as the first sources, the connected app as
    the provider; the history line written at the end."""
    from . import claude_host, technical_query_material

    with connect() as conn:
        material, own = technical_query_material.material(conn, query_id, allowed)
    run = Investigation(query_id, question, allowed=allowed, attachment_documents=attachment_documents, own=own, material=material,
                        user_id=user_id, item=item,
                        provider=provider or claude_host.HostProvider(claude_host.TECHNICAL_QUERY, step=STEP))  # fmt: skip
    result = run.run(start)
    record(query_id, result, user_id)
    return result
