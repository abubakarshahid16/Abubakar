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
  * `earlier_replies`  earlier COMPANY replies that carry a number, signed or with signing not proven (`technical_query_rulings`;
                       held-out numbers are outside every scope already): a precedent, never an authority; an unsigned one is
                       labelled so wherever it is cited, never a ruling until confirmed;
  * `finish`           the question points, the sources that answer each, the points still unanswered. The first `finish` is answered
                       with a challenge (look for what contradicts each conclusion: an exception, a later revision, a deviation, a
                       wrong item); the second is final.

Every source handed to Claude is first kept as a proposed source of the query (`technical_queries.store_found`: its quote verbatim on
its pages), so the reply can cite it and the existing checks (`technical_query_auto.checked_reply`: every quote in its cited source, no
source it was not given) judge the reply exactly as before. Nothing here writes the reply.

WHAT MAY BE CITED (coordinator's decision on review A of b6afb313): the look-through may READ every document the person may open, but
only contracts, held standards and numbered COMPANY replies (signed, or labelled "not a signed reply": 16 Dec 2026) are kept as
sources and may be cited (S numbers); any other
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

import contextlib
import json
import logging
import re
import threading
import time
from typing import Any

from . import (
    agentic_rag,
    picture_sources,
    technical_query_about,
    technical_query_complete,
)
from .agentic_rag import (  # noqa: F401 - the loop's limits, named here as before (the shared loop holds them: `agentic_rag`)
    CALLS_PER_ROUND,
    CLAUSE_CHARS,
    CLAUSE_NUMBER,
    CONTEXT,
    IDLE_ROUNDS,
    POINT_CHARS,
    ROUND_CHARS,
    SEARCH_HITS,
    SOURCE_CHARS,
    TOTAL_CHARS,
)
from .db import connect

log = logging.getLogger(__name__)

STEP = "technical_query_investigation"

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
    "description": "Search earlier COMPANY replies to other queries (numbered; each says whether its signing is proven). A precedent "
    "to compare with, never an authority: the contract and the standards decide.",
    "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
}  # fmt: skip
FINISH = {
    "name": "finish",
    "description": "End the investigation: the question points, for each the S numbers of the sources that answer it (empty when none "
    "does), and whether it is answered; for each that is not answered `open_because`: contractor_must_give_it (only the contractor has this fact), "
    "paper_not_held (name the paper in the point; only after open_document was asked for its number), read_and_no_paper_sets_it, no_earlier_reply, searched_not_found, or not_searched_yet. pictures_seen: for each page picture you looked at, what it shows that matters to the query "
    "(tags, sizes, materials, what connects to what, and every crossed-out or marked word). route: how the contract itself says this KIND of "
    "request is handled, with the S numbers of the text that says so (empty when no such text was found); applies: each plan or procedure "
    "that applies here, by its name, with what the contractor does under it in a few words, the governing one first (never one you set aside).",
    "input_schema": {"type": "object", "required": ["points", "route"], "properties": {"route": {
        "type": "object", "required": ["request_kind", "handled_by", "sources"],
        "properties": {"request_kind": {"type": "string"}, "handled_by": {"type": "string"}, "applies": {"type": "array", "items": {"type": "string"}},
                       "sources": {"type": "array", "items": {"type": "integer"}}}}, "pictures_seen": {"type": "array", "items": {
        "type": "object", "required": ["document_id", "page", "shows"],
        "properties": {"document_id": {"type": "string"}, "page": {"type": "integer"}, "shows": {"type": "string"}}}}, "points": {"type": "array", "items": {
        "type": "object", "required": ["point", "sources", "answered"],
        "properties": {"point": {"type": "string"}, "sources": {"type": "array", "items": {"type": "integer"}},
                       "answered": {"type": "boolean"}, "open_because": {"type": "string", "enum": list(technical_query_complete.REASONS)}}}}}},
}  # fmt: skip
LOOK = {
    "name": agentic_rag.LOOK_AT_PAGE,
    "description": "See the PICTURE of one page: a diagram, a P&ID, a drawing, a sketch, a stamp or a table whose layout matters, in the "
    "query's own attachment or in a library document, by the document's id. grid 1 is the whole page; grid 2 or 3 cuts it into 2 x 2 "
    "or 3 x 3 overlapping parts drawn larger, so small tags, materials and crossed-out words can be read. parts: which parts, numbered "
    "row by row from the top left (at most 4 a call).",
    "input_schema": {"type": "object", "properties": {"document_id": {"type": "string"}, "page": {"type": "integer"},
                                                      "grid": {"type": "integer", "enum": [1, 2, 3]},
                                                      "parts": {"type": "array", "items": {"type": "integer"}}},
                     "required": ["document_id", "page"]},
}  # fmt: skip
TOOLS = (SEARCH, CLAUSE, OPEN, REPLIES, LOOK, FINISH)

SYSTEM = """You investigate a contractor's technical query (a TQ or a CFC) for COMPANY's engineer, before COMPANY's reply is written.
You do not write the reply. You find, in the project's documents on this computer, the text that decides each point of the query.

1. Split the query into its question points (each numbered item, each separate thing asked). The query text below is put together by
   code: it can hold one request twice, cut short or under another number, or a field name or a sub-line of the form as an item. Take the
   requests and their numbers from the contractor's own form in the query's attachments, when it is there.
2. For each point find the governing text: search the library; read the COMPLETE clause and the clauses next to it (a requirement
   often continues, or is qualified, in the next clause); when a passage or the question names another document by its number (a
   specification, a standard, a schedule, a drawing), open that document; when it names a bid query or a clarification by its number, look that number up in the contract's record of
   clarifications and read COMPANY's answer there; look at earlier approved COMPANY replies on the same subject
   as precedents (call earlier_replies for every subject of the query: COMPANY's reply is expected to agree with its earlier rulings).
   Find also the ROUTE: how the project handles this KIND of request (a procedure or plan the contract names, a deviation procedure, an
   approved list, or the way an earlier COMPANY reply sent the same kind of request). First name the kind, apart from its technical
   subject: who asks whom for what (information or documents another party holds, a clarification of two texts, a choice of vendor or
   material, a change, a deviation, a permission, a study, a check of earlier design). Then search for it in SEPARATE searches with the words
   a contract uses for procedures, duties and plans, never with the subject's words: the clause that decides seldom names the subject.
   How far a plan or a procedure reaches is what its own clause, and the register or matrix that belongs to it, say: never judge it by its
   name. Before you set one aside, look there for an entry on this subject or on the party who holds the data.
   That route often answers several points at once; give it in finish, with every plan or procedure that applies.
3. When the contractor proposes a change or a deviation, also find the contract text that decides it: whether COMPANY's approval is
   needed, and who bears its cost and schedule (clauses on deviations, design development, the verification of the earlier design).
4. For EVERY point of the query ask also: who must supply, select, define or design this, and what the contractor must check or confirm again, and when,
   before it relies on it, and which of its own documents (a list, a datasheet, a diagram, a calculation) it must revise after the answer.
   Search for each of those duties separately, naming the kind of data, material or equipment the point rests on. When the query covers
   more than one kind of equipment, search for the rule of each kind: each has its own standard.
   Give what you find as points of their own, with their sources.
5. When the evidence for a point is thin, search again with other words, the clause number, the equipment tag or the document number.
   Send all the look-ups you already know you need together in one turn, for every point at once (up to 16), not one after another.
6. When the query rests on a diagram, a P&ID or a sketch (its own attachment, or a drawing it names), LOOK at that page with
   look_at_page before you finish, in enlarged parts when the words are small. Crossed-out words no longer apply; say what a mark, a
   cloud or a colour changes. Read the drawing's own notes too, wherever they stand on it: a location, a limit or a rule may be given
   only there. When a drawing the query names is not held, say so as a point that is not answered.
7. Call finish when every point has its governing text or nothing more can be found. Cite sources by their S numbers.
In a source that is a table row, | parts the cells and … stands for words that could not be read there: read the page before you rest on it.
The contractor's own attachments are context, never an authority. Never invent a source, a clause or a number."""

CHALLENGE = (
    "Before this ends, challenge your own conclusions. For each point: does the source you name really say it (its exact words)? "
    "Is there an exception, a later revision, a deviation, an order of precedence or another clause that changes it? Is it about the "
    "same item? Did you set a plan or a procedure aside by its name, without reading how far its clause and its register or matrix reach? "
    "Where you are not sure, look with the tools: this is the last round for that, so send ALL the look-ups you still need together in this one "
    "turn. What they bring goes to the one who decides. When nothing needs a look, call finish again with the points as they now stand; when a point, "
    "its sources or the route changes, call finish too, in the same turn as the look-ups."
)
#: Added to the challenge when no source was named for the route: the reply would otherwise send the contractor somewhere the contract does not.
CHALLENGE_ROUTE = (
    " You named no source for the ROUTE of this kind of request. Search for it now, at least three times, each time in other words for the "
    "procedure, the plan, the duty or the people who handle such a request, and without the subject's own words; read the complete clause "
    "found. Leave its sources empty only when those searches found nothing."
)
CHALLENGE_KEEP = " When none of them governs, give the route you gave before again, unchanged."
CHALLENGE_PLANS = (
    " The route you gave names none of the plans, procedures and registers listed for you from the contract. A clause that is only about "
    "the subject is not the route. Go through that list again: for each one that could govern a request of this kind, search its name and "
    "read its clause. Then name the one that governs in handled_by, with its S number."
)
#: Asked whenever listed ways stay unnamed (22 Dec 2026: the same query named the governing plan in one run and left it out in the next).
CHALLENGE_REST = (
    " Your answer does not name these ways the contract lists: {names}. Think which of them could reach this request: by its kind, by who "
    "holds the data asked for, by who must be asked or who approves. Read the clause, the register or the matrix of each of those, and add "
    "every one that covers the request to route.applies; leave out the ones that do not. Give the whole route again, with the ways you already named."
)
#: Papers the query names that are opened before the first request.
MOST_NAMED = 6
LOOKED_FIRST = "ALREADY LOOKED UP FOR YOU (the results are in SOURCES; do not ask for these again, go on from them):"
#: The most unnamed ways listed in the challenge (the most often named in the contract come first).
MOST_REST = 20
#: The most applying ways kept from an answer.
MOST_APPLIES = 12

_STOPS: dict[str, threading.Event] = {}
#: What a running investigation has done so far, for the query page (counts only): {query id: {...}}.
_PROGRESS: dict[str, dict] = {}
_STOPS_LOCK = threading.Lock()


def enabled() -> bool:
    """The investigation runs: its own way-back switch and the query lane to the connected Claude app."""
    from . import claude_host
    from .config import settings

    return bool(getattr(settings, "technical_query_agent_enabled", True)) and claude_host.lane_on(claude_host.TECHNICAL_QUERY)


def stop(query_id: str) -> bool:
    """The person stops a running investigation: the waiting request ends now; the reply is written from what was found. False:
    nothing was running for this query."""
    return agentic_rag.stop(Investigation, query_id)


def progress(query_id: str) -> dict:
    """{"running", "requests", "sources", "seconds"} of the query's investigation now (counts only; running False when none runs)."""
    return agentic_rag.progress(Investigation, query_id)


def round_limit(points: int) -> int:
    """Rounds the loop may take: enough to search, read and follow references for every point, then a challenge."""
    return min(24, 6 + 3 * max(1, int(points)))


def policy() -> str:
    """The hold-out policy in force ("normal" outside a benchmark: `correspondence_store.policy`)."""
    from . import correspondence_store

    return correspondence_store.policy()


PICTURES_HEAD = (
    "WHAT THE LOOK-THROUGH SAW ON PAGE PICTURES (an AI visual reading, to be checked; context, never a source and never quoted as a "
    "document's words; crossed-out words no longer apply):"
)


ROUTE_HEAD = (
    "HOW THE CONTRACT HANDLES THIS KIND OF REQUEST (read by the look-through; its text is among the FIRST sources given, cite it from "
    "there). When that text says so, the resolution sends the contractor to this route and names the plan or procedure; when "
    "two plans or procedures apply it names both, the second in one short sentence. It never sends the contractor another way:"
)


#: The route's own words reach the writer whole (a point's 400 characters dropped the second and third plan it named, 22 Dec 2026).
ROUTE_CHARS = 2000
ROUTE_APPLIES = (
    "EACH OF THESE APPLIES. The reply names every one of them and says what the contractor does under it, in one short sentence each, even "
    "when another clause already answers part of the request:"
)


class Result(agentic_rag.Result):
    #: what the app saw on the page pictures it looked at, and every document looked at (only those in `pictures_seen` go into, and are declared with, the reply's request)
    pictures_seen: tuple | list = ()
    #: the contract documents whose listed plan the route names: declared with the reply's request, which carries the route's words
    route_documents: frozenset = frozenset()
    looked: frozenset = frozenset()
    #: COMPANY's answers to bidders handed over at the start by code (evidence ids): written from only when a point or the route names them
    bid_answers: frozenset = frozenset()
    #: how the contract handles this KIND of request, as the app read it: {"point", "sources"}; None when no source was named
    route: dict | None = None
    #: what code looked up for the exceptions and referred clauses of the deciding sources (`technical_query_complete`)
    followed: technical_query_complete.Followed | None = None

    def open_text(self) -> str:
        """What stayed open, told to the one who decides: each with its kind, so nothing is invented for it and nothing is called absent."""
        return technical_query_complete.open_text(self.points, self.followed or technical_query_complete.Followed())

    def route_text(self, usable=()) -> str:
        """Told to the reply's writer: the route decides where the contractor is sent. Its sources stand first among the reply's sources;
        nothing is said when none of them is among the passages the reply is written from (`usable`)."""
        given = {i for e in usable for i in (e.get("id"), *(e.get("covers") or ()))}
        named = [self.evidence_ids[n - 1] for n in (self.route or {}).get("sources", ()) if n <= len(self.evidence_ids)]
        if not self.route or not given.intersection(named):
            return ""
        applies = [f"- {a}" for a in self.route.get("applies") or ()]
        return "\n".join([ROUTE_HEAD, self.route["point"], *([ROUTE_APPLIES, *applies] if applies else [])])

    def pictures_text(self) -> str:
        if not self.pictures_seen:
            return ""
        return "\n".join([PICTURES_HEAD, *(f"- document {p['document_id']}, page {p['page']}: {p['shows']}" for p in self.pictures_seen)])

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
        words = technical_query_complete.REASON_WORDS
        out += [f"Still unanswered after the look-through: {p['point']}" + (f" ({words[p['open_because']]})" if p.get("open_because") in words else "")
                for p in self.points if not p.get("answered") and str(p.get("point") or "").strip()]  # fmt: skip
        try:
            return out + self.authority_marks()
        except Exception as exc:  # noqa: BLE001 - the authority marks never stop a draft (they are help for the engineer)
            log.info("technical query: the look-through's authority marks were not made (%s)", type(exc).__name__)
            return out

    def authority_marks(self) -> list[str]:
        """The authority marks of the look-through's own points (`evidence_authority.check_answer`, as every reply gets): a point
        that states a requirement or a COMPANY position resting only on the contractor's documents, correspondence that is not a
        signed reply or an AI reading, and two cited contract parts said to conflict. Each names its point, not the look-through's
        own source numbers (the reply numbers its sources again). The point is the app's own text: it is only ever inserted as
        plain text (a function replacement, never a pattern), and a point that cannot be checked is skipped, logged by its class:
        a mark never stops a draft."""
        from . import evidence_authority as EA

        sources, allowed = getattr(self, "authority_sources", None), getattr(self, "allowed", None)
        out: list[str] = []
        for p in self.points if sources else ():
            try:
                out += _point_marks(EA, p, sources, allowed)
            except Exception as exc:  # noqa: BLE001 - one point's mark is help for the engineer, never a reason to lose the draft
                log.info("technical query: a look-through point was not checked by authority (%s)", type(exc).__name__)
        return list(dict.fromkeys(out))


def _point_marks(EA, point: dict, sources: list[dict], allowed) -> list[str]:
    """`check_answer`'s marks for one look-through point, each naming the point instead of the look-through's own S numbers."""
    tags = "".join(f"[S{n}]" for n in point.get("sources") or [])
    if not tags:
        return []
    words = str(point.get("point") or "")
    text = re.sub(r"([.!?])(?=\s|$)", lambda m: f" {tags}{m.group(1)}", words)
    text = text if tags in text else f"{text} {tags}"
    named = f" (look-through point: {words}):"
    return [re.sub(r" \((?:\[S\d+\](?: and )?)+\):", lambda _m: named, m, count=1) for m in EA.check_answer(text, sources, allowed)]


_cut = agentic_rag.cut
_norm = agentic_rag.norm


class Investigation(agentic_rag.Loop):
    """One query's investigation on the shared loop (`agentic_rag.Loop`). `provider` answers each round (the connected app; a test
    passes its own); `allowed` is what the person may read; `own` the query's own attachments (context only); `material` the query's
    own mail and attachments as text; `item` the query (its number decides, in a benchmark, which documents hold its OWN answer:
    `technical_query_auto._held_out(item)`, the same rule as the evidence job's); `held` replaces that set when given."""

    STEP = STEP
    ASK_AGAIN = True
    SYSTEM = SYSTEM
    TOOLS = TOOLS
    CHALLENGE = CHALLENGE
    # v3: each source says its authority, and the rule on what each kind may carry; v4: earlier rulings for every subject, and the
    # contract text deciding a proposed change's approval, cost and schedule
    # v6: how the project handles this kind of request (its route), looked for with the governing text
    # v5: earlier replies whose signing is not proven are offered too, labelled; the earlier query records as context
    #: the plans and procedures the held contract names: the words for the app, and {name: its document} (`_routes` sets both, per run)
    routes: str = ""
    plans: dict[str, str] = {}  # noqa: RUF012 - never changed in place: replaced whole
    #: the source numbers of COMPANY's answers to bidders nearest the query (`_bid_answers`), named in the opening message
    bid_refs: tuple[str, ...] = ()
    # v18: the look-ups already known to be needed go together in one round; the papers named and the earlier replies are looked up before the first one; the
    # challenge gets one round
    # v17: the exceptions and referred clauses of the deciding sources are looked up by code, and each open point says why it is open
    # v15: COMPANY's answers to bidders on the subject are sources from the start
    # v14: a clarification named by its number, the rule of each kind of equipment, the documents to revise
    # v12: the challenge names the listed ways the answer leaves out
    # v11: every plan or procedure that applies is listed on its own, and each one is named in the reply
    # v10: how far a listed plan reaches is read in its clause and its register, never judged by its name
    # v9: the plans, procedures and registers the held contract names are listed for the choice of the route
    # v8: the route is its own answer of `finish`, asked for again when it names no source
    # v7: the diagrams of the query and the drawings it names are looked at, in enlarged parts; what they show goes to the reply writer
    PROMPT_VERSION = "tq-investigation-v18"
    asked_last = False  # the one last round for the points left open, not yet asked
    #: every round sends the query's own papers and the earlier rulings again: two of nine replies of 22 Dec 2026 ended at the shared limit
    #: after 3 and 6 rounds, before the deciding text was found. The time and the rounds still bound a run.
    READING_LIMIT = 4 * TOTAL_CHARS
    #: a look-up costs this computer a second or two, a further round costs a whole request to the app (23 Dec 2026)
    CALLS_PER_ROUND = 16
    PICTURES = True
    PICTURE_IS_SOURCE = False
    STOPS, PROGRESS, LOCK = _STOPS, _PROGRESS, _STOPS_LOCK

    def __init__(self, query_id: str, question: str, *, allowed, attachment_documents, own=frozenset(), material: str = "",
                 user_id: str | None = None, provider=None, minutes: float | None = None, clock=time.monotonic,
                 held=None, item: dict | None = None, cited=frozenset()) -> None:  # fmt: skip
        from . import (
            technical_query_auto,
            technical_query_match,
            technical_query_rulings,
        )
        from . import technical_query_contracts as C
        from .config import settings

        # held-out numbers and, under a benchmark policy, every document of the query's own number: never searched, read, opened,
        # listed or sent by any tool (review B of b6afb313)
        held = technical_query_auto._held_out(item) if held is None else frozenset(held)
        attachments = frozenset(attachment_documents)
        readable = frozenset(allowed) - attachments - held
        with connect() as conn:
            readable = frozenset(d for d in readable if not _blocked(conn, d))  # a blocked file: never read, never stored
            # this query's own earlier reply (or one that may be: a bare number) is never read as context either: the model could repeat
            # its position uncited (review A of #2340)
            self.same_query = technical_query_rulings.same_query_reply_ids(conn, item or {})
            readable -= self.same_query
            # numbered earlier COMPANY replies, signed or not (technical_query_rulings): an unsigned one is labelled "correspondence,
            # not a signed reply" wherever it is cited (`evidence_authority`), never a ruling until confirmed
            replies = frozenset(C.approved_reply_ids(readable, conn)) | technical_query_rulings.numbered_reply_ids(readable, conn)
            replies -= self.same_query  # this query's own earlier reply is never support
            unnumbered = _unnumbered_correspondence(conn, readable)
        # what may be STORED and CITED: contracts, held standards and numbered, signed COMPANY replies (coordinator's decision on
        # review A of b6afb313); everything else the person may open is read as context only. Under a benchmark policy only these.
        authority = frozenset(C.contract_ids(readable)) | C.standard_ids(readable) | replies
        minutes = minutes if minutes is not None else getattr(settings, "technical_query_agent_minutes", 15)
        super().__init__(query_id, question, readable=readable if policy() == "normal" else authority - unnumbered,
                         authority=authority, provider=provider, minutes=minutes, clock=clock)  # fmt: skip
        self.query_id, self.user_id = str(query_id), user_id
        self.attachments = attachments
        # `cited`: papers an approved earlier reply cites (technical_query_rulings), carried with every request but never declared as
        # the query's own attachments
        self.cited = frozenset(cited) - frozenset(own)
        self.own, self.material = frozenset(own) | self.cited, material
        self.question_unread: str | None = None  # the tags the query itself names, not read yet (said in the opening message)
        self.consented: set[str] = set()
        self.terms = technical_query_match.key_terms(question)
        self.found_for = technical_query_auto.key(question)  # the query's own wording, never the words Claude searched with
        self.began = clock()
        self.title = str((item or {}).get("title_short") or (item or {}).get("subject") or "")
        self.followed = technical_query_complete.Followed()
        self.item, self.looked_first = item or {}, ""
        self.route_settled = False
        self.failed: dict[tuple[str, str], str] = {}  # the look-ups that did not work and were not made since

    def new_result(self) -> Result:
        return Result()

    # ------------------------------------------------------------ sources

    def label(self, conn, document_id: str) -> str:
        """What the source is: its kind and name, then its authority (`evidence_authority`: "; contract requirement", "; contractor's
        document, not a COMPANY requirement", nothing when not recorded), as every other path numbers its sources."""
        from . import evidence_authority as EA
        from . import technical_query_contracts as C

        kind, name = C.source_of(conn, document_id)
        cls = EA.classes_of(conn, [document_id]).get(str(document_id), EA.UNKNOWN)
        return (f"{kind}: {name}" if name else kind) + EA.prompt_label(cls)

    def reading_label(self, conn, document_id: str) -> str:
        """An AI's reading of a picture: its kind and name only. The document's authority class (a contract requirement ...) is the
        class of its WORDS, never of an AI's reading of a picture of them."""
        from . import technical_query_contracts as C

        kind, name = C.source_of(conn, document_id)
        return f"{kind}: {name}" if name else kind

    def on_finish(self, inp: dict) -> None:
        """The points, and what the result needs to mark them by authority: its numbered sources (in order) and the readable set."""
        from . import evidence_authority as EA
        from . import technical_query_routes

        before = self.result.points
        super().on_finish(inp)
        if self.asked_last:  # the last round asks for the open points: an earlier point it does not give again stands as it was
            again = {_words_of(p["point"]) for p in self.result.points}
            self.result.points = [*self.result.points, *(p for p in before if _words_of(p["point"]) not in again)]
        route = inp.get("route") if isinstance(inp.get("route"), dict) else {}
        said = " ".join(f"{route.get('request_kind') or ''}: {route.get('handled_by') or ''}".split()).strip(": ")
        found = agentic_rag.points_of({"points": [{"point": said, "sources": route.get("sources")}]}, len(self.sources))
        if found and found[0]["sources"]:  # a later finish that leaves the route out never takes it away
            applies = route.get("applies") if isinstance(route.get("applies"), list) else []
            applies = [agentic_rag.cut(" ".join(a.split()), 400) for a in applies if isinstance(a, str) and a.strip()][:MOST_APPLIES]
            before = self.result.route or {}
            if "applies" not in route and before.get("point") == agentic_rag.cut(said, ROUTE_CHARS):  # the same route said again without its list
                applies = before.get("applies") or []
            self.result.route = found[0] | {"point": agentic_rag.cut(said, ROUTE_CHARS), "applies": applies}
            said = " ".join([said, *applies])
        self.CHALLENGE = plain = CHALLENGE if self.result.route else CHALLENGE + CHALLENGE_ROUTE
        by, whole = (technical_query_routes.key(str(t or "")) for t in (f"{route.get('handled_by') or ''} {route.get('applies') or ''}", said))
        ways = [name for name in self.plans if technical_query_routes.governs(name)]
        if ways and not any(name in by for name in ways):
            self.CHALLENGE += CHALLENGE_PLANS + (CHALLENGE_KEEP if self.result.route else "")
        elif rest := [name for name in ways if name not in by][:MOST_REST]:
            self.CHALLENGE += CHALLENGE_REST.format(names="; ".join(rest))
        self.route_settled = bool(self.result.route) and plain == self.CHALLENGE  # nothing about the way was asked back
        self.CHALLENGE += self._completed(found[0]["sources"] if found else [])
        self.result.route_documents |= {doc for name, doc in self.plans.items() if name in whole}
        seen = [p for p in inp.get("pictures_seen") or [] if isinstance(p, dict) and (str(p.get("document_id")), agentic_rag._page_of(p)) in self.looked_pages
                and str(p.get("shows") or "").strip()]  # only pages really handed over in this run
        if seen:
            self.result.pictures_seen = [{"document_id": str(p["document_id"]), "page": p.get("page"),
                                          "shows": agentic_rag.cut(str(p["shows"]), 3000)} for p in seen[:agentic_rag.PICTURES_PER_RUN]]
        self.result.looked = frozenset(self.looked)
        self.result.authority_sources = EA.label(
            [{"document_id": s["document_id"], "ai_reading": bool(s.get("ai_reading"))} for s in self.sources])  # a reading is an AI's
        self.result.allowed = self.readable

    def _completed(self, route: list[int]) -> str:
        """The evidence check of the points just given (`technical_query_complete`): its look-ups are made here, once; a failure is logged and said to nobody
        as a finding, the look-through goes on."""
        try:
            with connect() as conn:
                technical_query_complete.follow_up(self, conn, list(dict.fromkeys([*route, *(n for p in self.result.points for n in p["sources"])])), technical_query_about.of_question(self.question) or "")
            self.result.followed = self.followed
            return technical_query_complete.told(self.followed, self.result.points, list(self.failed.values()))
        except Exception as exc:  # noqa: BLE001 - logged by its kind; the look-through goes on
            from . import errors

            return errors.fell_back("technical_query_agent: the exceptions of the deciding clauses were not looked up", exc, "")

    def run(self, start: list[dict], cancel=None) -> Result:
        result = super().run(start, cancel)
        if self.asked_last:  # it had finished before its last round: a stop in that round takes nothing away
            result.stopped = "finished"
        return result

    @staticmethod
    def _call_key(name: str, inp: dict) -> tuple[str, str]:
        return name, json.dumps(inp, sort_keys=True, default=str)

    def not_run(self, name: str, inp: dict) -> None:
        self.failed[self._call_key(name, inp)] = agentic_rag.doing(name, inp)

    def run_tool(self, name: str, inp: dict):
        got = super().run_tool(name, inp)
        self.failed.pop(self._call_key(name, inp), None)
        return got

    def settled(self) -> bool:
        """Every point is answered with a source, the way that handles the request is named with its source and was not asked back, no page picture was looked at
        and every look-up was made. Anything else only the app can say, once it has seen what its last look-ups found (reviews of 23 Dec 2026)."""
        points = self.result.points
        return self.route_settled and bool(points) and all(p["answered"] for p in points) and not self.looked and not self.failed and not self.asked_last

    def last_round(self) -> str:
        """Once more for the points that are open without an honest end (not the contractor's to give, not in a paper that is not held)."""
        still = technical_query_complete.unfinished(self.result.points)
        if self.asked_last or not still:
            return ""
        self.asked_last = True
        return technical_query_complete.LAST_ROUND + "\n".join(f"- {p['point']}" for p in still)

    #: an AI's reading of an authority's picture may be a citable S source: kept as evidence of kind "AI reading of the picture"
    #: (`technical_queries.store_reading`), never as page text; the reply says it rests on an AI reading
    readings_citable = True

    def store(self, conn, passage: dict) -> dict | None:
        """An authority's passage, kept as a proposed source of the query (`technical_queries.store_found`: verbatim on its pages);
        a picture reading is kept as a quote of the reading itself (`store_reading`)."""
        from . import technical_queries

        if passage.get("ai_reading"):
            stored = technical_queries.store_reading(conn, self.query_id, passage, terms=self.terms, found_for=self.found_for)
        else:
            stored = technical_queries.store_found(conn, self.query_id, passage, terms=self.terms, found_for=self.found_for, refresh=False)
        conn.commit()  # a source is whole by itself: the database is not held for the rest of the tool's search
        return stored

    def number_row(self, conn, row: dict) -> str | None:
        """Number a source the query already holds (the automatic selection), as it is: never stored again. Only an authority's."""
        doc = str(row.get("document_id") or "")
        reading = row.get("evidence_kind") == "AI reading of the picture"  # technical_queries.EVIDENCE_AI_READING
        if doc not in self.authority or not (row.get("exact_quote") or "").strip():
            return None
        for n, s in enumerate(self.sources, 1):
            if s["evidence_id"] == row["id"]:
                return f"S{n}"
        self.sources.append({"evidence_id": row["id"], "document_id": doc, "page_start": row.get("page_start"),
                             "page_end": row.get("page_end"), "text": _cut(row["exact_quote"], agentic_rag.most_shown(row["exact_quote"], SOURCE_CHARS)),
                             "label": (f"{self.reading_label(conn, doc)} ({picture_sources.AI_READING_WORDS})" if reading
                                       else self.label(conn, doc)),
                             "ai_reading": reading, "locator": row.get("locator"), "seq": self._next()})  # fmt: skip
        return f"S{len(self.sources)}"

    # ------------------------------------------------------------ the query's own tool

    def tool_replies(self, conn, inp: dict) -> str:
        from . import technical_query_contracts as C
        from . import technical_query_rulings

        replies = frozenset(C.approved_reply_ids(self.readable, conn)) | technical_query_rulings.numbered_reply_ids(self.readable, conn)
        replies -= getattr(self, "same_query", frozenset())
        if not replies:
            return "no earlier COMPANY reply with a number is held that you may read"
        refs = [r for h in self._search(str(inp.get("query") or ""), replies) if (r := self.add(conn, h)) is not None]
        return ("Earlier COMPANY replies (precedents, not authorities; each label says whether its signing is proven: an unsigned one "
                "is not a ruling until confirmed):\n" + self.shown(refs))  # fmt: skip

    def may_look(self, doc: str) -> bool:
        """The query's own attachments (the ones its material carries: allowed, not blocked): context to look at, never a source."""
        return doc in self.own - self.cited

    def handlers(self) -> dict:
        return {**super().handlers(), "earlier_replies": self.tool_replies}

    # ------------------------------------------------------------ the loop's hooks

    def first_message(self, start: list[dict]) -> str:
        with connect() as conn:
            for e in start:
                self.number_row(conn, e)
            self.tag_places(conn, self.question)  # a tag the query names: where it stands on the drawings, as context
            self.question_unread = self.tags_unread
        self.routes = self._routes()
        self.looked_first = self._look_first()
        self.bid_refs = self._bid_answers({e["id"] for e in start if e.get("rank_score") is not None or e.get("evidence_state") != "proposed"})
        return self._head_text()

    def _look_first(self) -> str:
        """The look-ups every query needs, made by code before the first request: the papers it names by number are opened, the earlier COMPANY replies on
        its subject are searched (most first rounds were these, 23 Dec 2026). "" when there is nothing; a failure is logged by its class, the app can still ask."""
        from . import technical_query_named
        from .technical_query_items import lead_of

        said: list[str] = []
        subject = " ".join(f"{self.title} {lead_of(self.question)}".split())[:600]
        try:
            with connect() as conn:
                named = technical_query_named.readable_named(conn, self.item, self.readable, self.attachments)
                for number in list(dict.fromkeys(named.values()))[:MOST_NAMED]:
                    said.append(f"open_document {number}:\n{self.tool_open(conn, {'number': number, 'looking_for': subject})}")
                said.append(f"earlier_replies on the subject of the query:\n{self.tool_replies(conn, {'query': subject})}")
        except Exception as exc:  # noqa: BLE001
            log.info("technical query: the first look-ups were not made (%s)", type(exc).__name__)
        return LOOKED_FIRST + "\n\n" + "\n\n".join(said) if said else ""

    def add(self, conn, passage: dict, **kw) -> str | None:
        ref = super().add(conn, passage, **kw)
        if ref in self.bid_refs:  # a search of the app itself found it too: a source like every other it found
            self.result.bid_answers -= {self._entry(ref)["evidence_id"]}
        return ref

    def _bid_answers(self, chosen: set[str]) -> tuple[str, ...]:
        """COMPANY's answers to bidders nearest the query (`technical_query_bid_answers`), kept and numbered as sources; () when the contract
        holds no such record or it cannot be read (logged by its class: a help, never a reason to lose the look-through). `chosen`: rows
        the evidence search scored or an engineer decided on, sources whether a point names them or not (one kept by an earlier look-through
        alone is not)."""
        from . import technical_query_auto
        from . import technical_query_bid_answers as B
        from .technical_query_contracts import contract_ids
        from .technical_query_items import lead_of

        refs: list[str] = []
        try:
            items = technical_query_auto.items_of_question(self.question)
            with connect() as conn:
                for passage in B.nearest(conn, contract_ids(self.readable), self.title, lead_of(self.question), items or [self.question]):
                    if (ref := self.add(conn, passage)) is not None and ref[0] == "S":
                        refs.append(ref)
        except Exception as exc:  # noqa: BLE001
            log.info("technical query: the answers to bidders were not listed (%s)", type(exc).__name__)
        refs = list(dict.fromkeys(refs))
        self.result.bid_answers = frozenset(self._entry(r)["evidence_id"] for r in refs) - chosen
        return tuple(refs)

    def _routes(self) -> str:
        """The plans and procedures the held contract names (`technical_query_routes`), declared with every request; "" when it cannot be
        read (logged by its class: a help, never a reason to lose the look-through)."""
        from . import technical_query_routes as R
        from .technical_query_contracts import contract_ids

        try:
            entries = R.named(contract_ids(self.readable))
        except Exception as exc:  # noqa: BLE001
            log.info("technical query: the contract's plans were not listed (%s)", type(exc).__name__)
            return ""
        self.named |= {e["document_id"] for e in entries}
        self.plans = {R.key(e["name"]): e["document_id"] for e in entries}
        return R.text(entries)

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
        if self.looked_first:
            parts.append(self.looked_first)
        if self.routes:
            parts.append(self.routes)
        if self.bid_refs:
            from .technical_query_bid_answers import HEAD

            parts.append(HEAD.format(refs=", ".join(self.bid_refs)))
        parts.append("Sources numbered S may be cited; passages numbered C are context, not an authority, and are never cited.")
        from .evidence_authority import PROMPT_RULE

        parts.append(PROMPT_RULE)  # what each source's label says it is, and what it may carry (owner, 2 Dec 2026, corrective action 2)
        return "\n\n".join(parts)

    def round_cap(self) -> int:
        from . import technical_query_auto

        return round_limit(len(technical_query_auto.items_of_question(self.question) or []))

    def before_request(self, carried: frozenset[str]) -> None:
        """The query's consent record holds every document of the request before it is built (`technical_query_claude.record`)."""
        from . import technical_query_claude

        new = set(carried) - self.consented
        if new:
            with connect() as conn:
                technical_query_claude.record(conn, self.query_id, carried, self.user_id)
            self.consented |= new

    def declared(self, carried: frozenset[str]):
        """Declared (the gate reads `carrying`) and consented to for the connected app only, as the route's automatic selection is."""
        from . import claude_approved

        stack = contextlib.ExitStack()
        # the papers an approved earlier reply cites are carried and consented to as cited papers, never as the query's own
        # attachments (review A of #2268): they do not pass the unfiled-attachment hold
        stack.enter_context(claude_approved.technical_query_lane(carried, own_attachments=carried - self.cited))
        stack.enter_context(claude_approved.carrying(carried))
        return stack


def _words_of(point: str) -> str:
    return re.sub(r"\W+", " ", point).strip().casefold()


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


_points = agentic_rag.points_of
_why = agentic_rag.why


def draft_evidence(item: dict[str, Any], result: Result, automatic: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The passages the reply is written from: the route's and the ones the investigation's final points name first, then every other source it read,
    then the automatic selection; each once, never a superseded or rejected row."""
    named = [eid for p in [*([result.route] if result.route else []), *result.points] for n in p["sources"] if (eid := result.evidence_ids[n - 1] if n <= len(result.evidence_ids) else None)]
    unasked = result.bid_answers if result.points else frozenset()  # given by code, and no point rests on them: not this reply's sources
    unasked = {e["id"] for e in item.get("evidence", []) if e["id"] in unasked and e.get("rank_score") is None and e["evidence_state"] == "proposed"}
    order = list(dict.fromkeys([*named, *(i for i in result.evidence_ids if i not in unasked)]))
    rows = {e["id"]: e for e in item.get("evidence", [])}
    picked = [rows[i] for i in order if i in rows and rows[i]["evidence_state"] != "rejected" and rows[i]["supersession_state"] != "superseded"]
    seen = {e["id"] for e in picked}
    from .technical_query_tables import whole_only

    return whole_only(picked + [e for e in automatic if e["id"] not in seen | unasked])


def record(query_id: str, result: Result, user_id: str | None) -> None:
    """The query's history line: counts only (requests, rounds, seconds, sources, tools), never a passage."""
    from . import technical_queries

    with connect() as conn:
        technical_queries._event(conn, query_id, "investigated", user_id, json.dumps({
            "requests": result.requests, "rounds": result.rounds, "seconds": result.seconds, "sources": len(result.evidence_ids),
            "points": len(result.points), "unanswered": len(result.unanswered()),
            "open_because": {r: n for r in technical_query_complete.REASONS if (n := sum(p.get("open_because") == r and not p.get("answered") for p in result.points))},
            "followed": len(result.followed.found) if result.followed else 0, "stopped": result.stopped, "tools": result.tools,
            "context_read": result.context_read}))  # fmt: skip


def investigate_for_draft(query_id: str, item: dict[str, Any], question: str, start: list[dict[str, Any]], *, allowed,
                          attachment_documents, user_id: str | None, provider=None, rulings=None) -> Result:  # fmt: skip
    """The investigation before a Claude-app reply with nothing ticked (api/technical_queries.generate_query_draft): the query's own
    mail and attachments as context (`technical_query_material`), the automatic selection as the first sources, the connected app as
    the provider; the history line written at the end."""
    from . import claude_host, technical_query_material, technical_query_rulings

    with connect() as conn:
        material, own = technical_query_material.material(conn, query_id, allowed)
        if rulings is not None:  # the earlier query records (technical_query_rulings): context, never a source
            material = "\n\n".join(t for t in (material, technical_query_rulings.app_context(conn, rulings)) if t)
    # the documents an approved earlier reply cites ride with every request (declared, recorded first) as CITED papers
    cited = frozenset(d for r in (rulings.records if rulings is not None else []) if r["text"] for d in r.get("cites") or [])
    for _attempt in range(2):  # once more when it broke off by an error before any conclusion: never a reply on the thin first sources
        run = Investigation(query_id, question, allowed=allowed, attachment_documents=attachment_documents, own=own, material=material,
                            user_id=user_id, item=item, cited=cited,
                            provider=provider or claude_host.HostProvider(claude_host.TECHNICAL_QUERY, step=STEP))  # fmt: skip
        result = run.run(start)
        if result.points or not result.stopped.startswith(agentic_rag.ERROR):
            break
    record(query_id, result, user_id)
    return result
