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
_STOPS_LOCK = threading.Lock()


def enabled() -> bool:
    """The investigation runs: its own way-back switch and the query lane to the connected Claude app."""
    from . import claude_host
    from .config import settings

    return bool(getattr(settings, "technical_query_agent_enabled", True)) and claude_host.lane_on(claude_host.TECHNICAL_QUERY)


def stop(query_id: str) -> bool:
    """The person stops a running investigation: the waiting request ends now; the reply is written from what was found."""
    with _STOPS_LOCK:
        event = _STOPS.get(str(query_id))
    if event is None:
        return False
    event.set()
    return True


def round_limit(points: int) -> int:
    """Rounds the loop may take: enough to search, read and follow references for every point, then a challenge."""
    return min(24, 6 + 3 * max(1, int(points)))


@dataclass
class Result:
    points: list[dict] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    requests: int = 0
    rounds: int = 0
    seconds: float = 0.0
    stopped: str = "finished"
    tools: dict[str, int] = field(default_factory=dict)

    def unanswered(self) -> list[str]:
        return [str(p.get("point") or "").strip() for p in self.points if not p.get("answered") and str(p.get("point") or "").strip()]

    def marks(self) -> list[str]:
        """The lines beside the reply: what the investigation did and what it left open (counts and the points' own words)."""
        line = (f"Investigated through the Claude app: {self.requests} request(s) on the subscription (USD 0), {len(self.evidence_ids)} "
                f"source(s) read, {self.seconds:.0f} s")  # fmt: skip
        if self.stopped != "finished":
            line += f"; it stopped early: {self.stopped}"
        out = [line + "."]
        out += [f"Still unanswered after the investigation: {p}" for p in self.unanswered()]
        return out


def _cut(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + " [cut here: the rest of this passage is longer]"


def _norm(number: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (number or "").upper())


class Investigation:
    """One query's investigation. `provider` answers each round (the connected app; a test passes its own); `allowed` is what the person
    may read; `own` the query's own attachments (context only); `material` the query's own mail and attachments as text."""

    def __init__(self, query_id: str, question: str, *, allowed, attachment_documents, own=frozenset(), material: str = "",
                 user_id: str | None = None, provider=None, minutes: float | None = None, clock=time.monotonic) -> None:  # fmt: skip
        from . import technical_query_auto
        from .config import settings

        self.query_id, self.question, self.user_id = str(query_id), question, user_id
        held = technical_query_auto._held_out()
        self.attachments = frozenset(attachment_documents)
        self.readable = frozenset(allowed) - self.attachments - held
        self.own, self.material = frozenset(own), material
        self.provider = provider
        self.clock = clock
        self.deadline = clock() + 60.0 * float(minutes if minutes is not None else getattr(settings, "technical_query_agent_minutes", 15))
        self.sources: list[dict] = []  # numbered from 1: {"evidence_id", "document_id", "page_start", "page_end", "text", "label"}
        self.result = Result()
        self.consented: set[str] = set()
        self.terms: list[str] = []
        from . import technical_query_match

        self.terms = technical_query_match.key_terms(question)
        from .technical_query_auto import key

        self.found_for = key(question)

    # ------------------------------------------------------------ sources

    def _label(self, conn, document_id: str) -> str:
        from . import technical_query_contracts as C

        kind, name = C.source_of(conn, document_id)
        return f"{kind}: {name}" if name else kind

    def add(self, conn, passage: dict, *, limit: int = SOURCE_CHARS) -> int | None:
        """Keep one passage as a proposed source of the query and number it (an already numbered one keeps its number). None: not
        readable by the person, an attachment, or not verbatim on its pages."""
        from . import technical_queries

        doc = str(passage.get("document_id") or "")
        if doc not in self.readable or passage.get("page_start") is None or passage.get("page_end") is None:
            return None
        stored = technical_queries.store_found(conn, self.query_id, passage, terms=self.terms, found_for=self.found_for, refresh=False)
        if stored is None:
            return None
        for n, s in enumerate(self.sources, 1):
            if s["evidence_id"] == stored["evidence_id"]:
                return n
        self.sources.append({"evidence_id": stored["evidence_id"], "document_id": doc, "page_start": passage["page_start"],
                             "page_end": passage["page_end"], "text": _cut(stored["quote"], limit), "label": self._label(conn, doc),
                             "locator": passage.get("locator")})  # fmt: skip
        return len(self.sources)

    def number_row(self, conn, row: dict) -> int | None:
        """Number a source the query already holds (the automatic selection), as it is: never stored again."""
        doc = str(row.get("document_id") or "")
        if doc not in self.readable or not (row.get("exact_quote") or "").strip():
            return None
        for n, s in enumerate(self.sources, 1):
            if s["evidence_id"] == row["id"]:
                return n
        self.sources.append({"evidence_id": row["id"], "document_id": doc, "page_start": row.get("page_start"),
                             "page_end": row.get("page_end"), "text": _cut(row["exact_quote"], SOURCE_CHARS),
                             "label": self._label(conn, doc), "locator": row.get("locator")})  # fmt: skip
        return len(self.sources)

    def shown(self, numbers: list[int]) -> str:
        lines = []
        for n in numbers:
            s = self.sources[n - 1]
            pages = f"page {s['page_start']}" if s["page_start"] == s["page_end"] else f"pages {s['page_start']}-{s['page_end']}"
            where = f", {s['locator']}" if s.get("locator") else ""
            lines.append(f"[S{n}] {s['label']} (document {s['document_id']}, {pages}{where})\n{s['text']}")
        return "\n\n".join(lines) if lines else "(nothing new: no readable passage)"

    # ------------------------------------------------------------ tools (local, within the person's access)

    def _search(self, query: str, within: frozenset[str], kind: str = "") -> list[dict]:
        from . import search, technical_query_contracts as C

        if not query.strip() or not within:
            return []
        res = search.search(query, limit=SEARCH_HITS, rerank=True, dense=True, allowed_document_ids=within,
                            candidates=C.WIDE_CANDIDATES, rerank_candidates=C.WIDE_SHORTLIST)  # fmt: skip
        return [h for h in (res.get("hits") or []) if (h.get("text") or "").strip()]

    def tool_search(self, conn, inp: dict) -> str:
        ids = inp.get("document_ids")
        within = self.readable & frozenset(str(d) for d in ids) if isinstance(ids, list) and ids else self.readable
        numbers = [n for h in self._search(str(inp.get("query") or ""), within) if (n := self.add(conn, h)) is not None]
        return self.shown(list(dict.fromkeys(numbers)))

    def tool_clause(self, conn, inp: dict) -> str:
        from . import technical_query_cited as TC

        doc, number = str(inp.get("document_id") or ""), str(inp.get("clause") or "").strip().rstrip(".")
        if doc not in self.readable:
            return "not found among the documents you may read"
        if not re.fullmatch(r"\d+(?:\.\d+)*", number):
            return "a clause is asked by its number, such as 7.3.2"
        pages = TC._part_pages(conn, doc)
        parts = number.split(".")
        wanted = [number]
        if len(parts) > 1:
            wanted.insert(0, ".".join(parts[:-1]))  # the parent clause
        if int(parts[-1]) > 1:
            wanted.append(".".join([*parts[:-1], str(int(parts[-1]) - 1)]))  # the clause before
        wanted += [".".join([*parts[:-1], str(int(parts[-1]) + 1)]), f"{number}.1"]  # the clause after, the first sub-clause
        numbers, said = [], []
        for w in wanted:
            found = TC.find_clause(pages, w, max_chars=CLAUSE_CHARS)
            if found is None:
                if w == number:
                    said.append(f"clause {number} was not found as a heading in this document")
                continue
            n = self.add(conn, {"document_id": doc, "page_start": found["page"], "page_end": found["page"], "text": found["text"],
                                "locator": found["heading"], "cited": True}, limit=CLAUSE_CHARS)  # fmt: skip
            if n is not None:
                numbers.append(n)
                if found["shortened"]:
                    said.append(f"[S{n}] is the start of a longer clause: ask for its sub-clauses")
        return "\n".join(said + [self.shown(list(dict.fromkeys(numbers)))])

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
        number = str(inp.get("number") or "").strip()
        found = self.documents_numbered(conn, number)
        if not found:
            return f"no document you may read carries the number {number!r} (it may not be held here)"
        from .aim_review import library as L

        listed = "\n".join(f"- document {e['id']}: {e.get('title') or L.identifier_of(e)} ({self._label(conn, e['id'])})" for e in found[:8])
        ids = frozenset(e["id"] for e in found[:8])
        looking = str(inp.get("looking_for") or "") or self.question
        numbers = [n for h in self._search(looking, ids) if (n := self.add(conn, h)) is not None]
        more = f"\n({len(found) - 8} more carry it)" if len(found) > 8 else ""
        return f"Documents carrying {number}:\n{listed}{more}\n\nTheir best passages for this:\n{self.shown(list(dict.fromkeys(numbers)))}"

    def tool_replies(self, conn, inp: dict) -> str:
        from . import technical_query_contracts as C

        replies = frozenset(C.approved_reply_ids(self.readable, conn))
        if not replies:
            return "no earlier approved COMPANY reply with a number is held that you may read"
        numbers = [n for h in self._search(str(inp.get("query") or ""), replies) if (n := self.add(conn, h)) is not None]
        return "Earlier approved COMPANY replies (precedents, not authorities):\n" + self.shown(list(dict.fromkeys(numbers)))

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
        from . import technical_query_auto

        with connect() as conn:
            numbers = [n for e in start if (n := self.number_row(conn, e)) is not None]
        items = technical_query_auto.items_of_question(self.question) or []
        listed = "\n".join(f"{i}. {t}" for i, t in enumerate(items, 1))
        parts = [f"THE QUERY:\n{self.question}"]
        if listed:
            parts.append(f"ITS NUMBERED ITEMS:\n{listed}")
        if self.material:
            parts.append(f"THE QUERY'S OWN MAIL AND ATTACHMENTS (context, never an authority):\n{self.material}")
        parts.append("SOURCES FOUND SO FAR:\n" + self.shown(list(dict.fromkeys(numbers))))
        return "\n\n".join(parts)

    def _carried(self) -> frozenset[str]:
        return frozenset(s["document_id"] for s in self.sources) | self.own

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
        packet = rp.Packet(prompt="", system=SYSTEM, num_ctx=200_000, num_predict=4000, temperature=0.0, step=STEP,
                           prompt_version="tq-investigation-v1", messages=tuple(messages), tools=TOOLS,
                           tool_choice={"type": "auto"})  # fmt: skip
        self.result.requests += 1
        # declared (the gate reads `carrying`) and consented to for the connected app only, as the route's automatic selection is
        with claude_approved.technical_query_lane(carried, own_attachments=carried), claude_approved.carrying(carried):
            return self.provider.reason(packet, cancel=cancel)

    def run(self, start: list[dict], cancel: threading.Event | None = None) -> Result:
        """The loop: Claude's tool calls answered here, until its second `finish`, the limits, a stop or a refusal. Never raises for the
        app's own failure: what was found so far stands and the reason is said."""
        began = self.clock()
        cancel = cancel or threading.Event()
        with _STOPS_LOCK:
            _STOPS[self.query_id] = cancel
        try:
            self._loop(start, cancel)
        except Exception as exc:  # noqa: BLE001 - a refused or failed request ends the investigation, said beside the reply
            log.info("technical query investigation ended (%s)", type(exc).__name__)
            self.result.stopped = _why(exc)
        finally:
            with _STOPS_LOCK:
                _STOPS.pop(self.query_id, None)
            self.result.seconds = round(self.clock() - began, 1)
            self.result.evidence_ids = [s["evidence_id"] for s in self.sources]
        return self.result

    def _loop(self, start: list[dict], cancel: threading.Event) -> None:
        from . import technical_query_auto

        messages: list[dict] = [{"role": "user", "content": self._first_message(start)}]
        limit = round_limit(len(technical_query_auto.items_of_question(self.question) or []))
        finished, idle = 0, 0
        while True:
            if cancel.is_set():
                self.result.stopped = "the person stopped it"
                return
            if self.clock() >= self.deadline:
                self.result.stopped = "its time ran out"
                return
            if self.result.rounds >= limit:
                self.result.stopped = f"it reached {limit} rounds"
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
            before = len(self.sources)
            results = []
            for n, call in enumerate(calls):
                name, inp = str(call.get("name")), call.get("input") or {}
                if name == "finish":
                    self.result.points = _points(inp, len(self.sources))
                    finished += 1
                    text = CHALLENGE if finished == 1 else "Finished."
                elif n >= CALLS_PER_ROUND:
                    text = f"not run in this round (at most {CALLS_PER_ROUND} a round): ask again"
                else:
                    text = self.run_tool(name, inp)
                results.append({"type": "tool_result", "tool_use_id": call.get("id"), "content": [{"type": "text", "text": text}]})
            if finished >= 2:
                return
            idle = idle + 1 if len(self.sources) == before and not any(c.get("name") == "finish" for c in calls) else 0
            if idle >= IDLE_ROUNDS:
                self.result.stopped = "two rounds brought nothing new"
                return
            messages.append({"role": "user", "content": results})


def _points(inp: dict, count: int) -> list[dict]:
    out = []
    for p in inp.get("points") or []:
        if isinstance(p, dict) and str(p.get("point") or "").strip():
            sources = [int(n) for n in p.get("sources") or [] if isinstance(n, int) and 1 <= n <= count]
            out.append({"point": str(p["point"]).strip()[:400], "sources": sources, "answered": bool(p.get("answered")) and bool(sources)})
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
            "points": len(result.points), "unanswered": len(result.unanswered()), "stopped": result.stopped, "tools": result.tools}))  # fmt: skip


def investigate_for_draft(query_id: str, item: dict[str, Any], question: str, start: list[dict[str, Any]], *, allowed,
                          attachment_documents, user_id: str | None, provider=None) -> Result:  # fmt: skip
    """The investigation before a Claude-app reply with nothing ticked (api/technical_queries.generate_query_draft): the query's own
    mail and attachments as context (`technical_query_material`), the automatic selection as the first sources, the connected app as
    the provider; the history line written at the end."""
    from . import claude_host, technical_query_material

    with connect() as conn:
        material, own = technical_query_material.material(conn, query_id, allowed)
    run = Investigation(query_id, question, allowed=allowed, attachment_documents=attachment_documents, own=own, material=material,
                        user_id=user_id, provider=provider or claude_host.HostProvider(claude_host.TECHNICAL_QUERY, step=STEP))  # fmt: skip
    result = run.run(start)
    record(query_id, result, user_id)
    return result
