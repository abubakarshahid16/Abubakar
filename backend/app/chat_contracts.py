"""W18 PR 3: a question over the WHOLE contract collection is investigated document by document, in batches, with the coverage counted
by code (owner, 7 Dec 2026: "chat must investigate the whole authorised contract collection without manual selection").

BEFORE (live ccde45ac, measured by the lead): the same question took one 248 s investigation that read about 7 pages of 22 of the 91
contract documents, said "Checked your submittal and 22 documents" (nothing was picked and no submittal was named), and gave no count of
what was not read.

NOW, only for a question that asks of the whole contract collection (`asks`) with NO document picked (a pick narrows, it never widens):
  * the register: every document the person may read whose role is a contract document (`plan`). Counted by code: how many; how many
    are still being read or failed (named: the person may read them); how many have no text at all (named); how many are blocked for the
    Claude app or not filed (counted, never named); the rest are investigated.
  * batches: the investigable documents, in a fixed order (their shown names), in batches of at most `BATCH_DOCS` documents or
    `BATCH_PAGES` pages. Each batch is ONE investigation of the shared loop (`chat_agentic.ChatInvestigation`) over only its documents,
    through the connected Claude app only (`claude_host.HostProvider`, USD 0), declared and consented exactly as a one-batch chat
    investigation is (the batch's documents only), under the same send gate: a document outside the person's grants or blocked is never
    in a batch. The turn is a streamed worker turn: its progress says "Contract documents: batch 3 of 16" and its Stop ends the run
    between two requests (the batches already done are kept and shown, and the answer says it stopped).
  * a document counts as investigated ONLY when a search or a read of its own batch brought its text back (`seen`); the others of an
    answered batch are "in a batch, not opened", those of a batch that failed are "the batch failed" (three more buckets of `balanced`).
  * every batch's answer is quote-checked against ITS OWN passages (`chat_agentic._check`, one correction), then its source numbers are
    moved up so one numbering covers the whole answer. The sweep runs as a BACKGROUND JOB (`chat_contract_jobs`), and after the batches
    the connected app writes ONE consolidated answer from the checked findings (`_synthesize`); its quotes are checked against the same
    pages (one correction) and the batches' own checked findings follow it, so a consolidation that fails or cannot be checked is
    disclosed and the per-batch report stands. A batch that found nothing says so in the coverage, not as text.
  * the coverage at the top of the answer, from the counts: "N opened ... K read through ... of M contract documents you may read", what was not
    investigated and why, and `result["contract_coverage"]` (the counts; they add up, checked by `balanced`). A run that stopped early
    (Stop, the time limit, the app not answering) says how far it got and never claims the whole collection.
  * the boundary of every count is "contract documents you may read": a document outside the person's grants is never counted or
    named (CLAUDE.md rules 4 and 5).
W19 P4 (trace-A A1, A2, A9): before the batches every contract document is READ part by part by `contract_reader` (stored, quote-checked
notes per document version, reused while the document is unchanged and the person may read it; a stopped run keeps what it read and
the next one reads on); each batch is handed its documents' notes first (`_notes`), an answer given as text is taken as `finish` so the
challenge round runs (`_SweepRun`), and every request is counted, corrections included. Coverage has three levels per document:
opened (some text given), searched, read through (every part read); "opened" is never called investigated or read.
The way back is CHAT_CONTRACT_SWEEP_ENABLED=false (then such a question is investigated as before). No document text is logged here.
"""

from __future__ import annotations

import logging
import re
import threading
import time

from . import chat_agentic, document_names
from .db import connect

log = logging.getLogger(__name__)

STEP = "chat_contract_sweep"
#: One batch: at most this many documents, or this many pages (a long document gets a batch of its own).
BATCH_DOCS = 6
BATCH_PAGES = 400
#: Minutes one batch may take, and the whole sweep (a batch is never started after the whole sweep's time is used).
BATCH_MINUTES = 6
#: 91 documents / about 5,000 pages are some 16 batches of up to BATCH_MINUTES each, then the synthesis: the whole run may take two hours;
#: when this limit is reached the answer says so and says how far it got.
TOTAL_MINUTES = 150
#: Minutes the one consolidating request may take.
SYNTHESIS_MINUTES = 10
#: The role the library files a contract paper under.
CONTRACT_ROLE = "CONTRACT_DOCUMENT"
#: The one line a batch finishes with when its documents hold nothing relevant.
NOTHING = "Nothing relevant in this batch."
#: Most document names listed under "not investigated"; the rest is a count.
LIST_MAX = 15

#: THE TRIGGER: a small explicit list (owner's acceptance question and its close paraphrases), never a broad guess; a question none of
#: these matches is investigated by the ordinary path, which is acceptable. Each rule needs a breadth word AND a contract word.
_C = r"contract(?:ual)?"
_VERB = r"(?:identify|list|find|investigate|read|review|analy[sz]e|go\s+through|summari[sz]e|study|examine|explain|compare|check)"
_RULES = tuple(re.compile(p, re.IGNORECASE) for p in (
    rf"\b(?:all|every|each)\s+(?:of\s+)?(?:the\s+)?{_C}\s+(?:files?|documents?|papers?|obligations?|requirements?|schedules?|attachments?|"
    r"milestones?|terms|clauses|parts|annex(?:es|ures?)?|appendices)\b",
    rf"\b(?:the\s+)?(?:entire|whole|complete|full)\s+{_C}\b",
    rf"\b{_VERB}\s+(?:all|every|each)\s+(?:of\s+)?(?:the\s+)?{_C}\s+(?:schedules?|attachments?|appendices|appendix|annex(?:es|ures?)?)\b",
    rf"\bcomprehensive(?:ly)?\s+(?:\w+\s+){{0,3}}(?:{_C}|schedules?)\b",
))
_HOW_MANY = re.compile(r"^\s*how many\b", re.IGNORECASE)
#: A question that names ONE topic ("regarding X", "clauses on X", "tell me about X") is answered by the ordinary investigation (minutes,
#: not a 150-minute sweep), unless it also asks how the WHOLE collection is built (a structural word below). Words that merely name a kind
#: of content (summarize, schedule, attachment, obligation, milestone) do not make a question an overview: a topic question has them too.
_TOPIC = re.compile(r"\b(?:regarding|concerning|relating\s+to|pertaining\s+to)\b"
                    r"|\b(?:clauses?|provisions?|terms|rights|requirements?|conditions?)\s+(?:on|about|for)\b"
                    r"|\btell\s+me\s+(?:the|about)\b|\bsay\s+(?:about|on)\b", re.IGNORECASE)
_OVERVIEW = re.compile(r"\b(?:overview|divided|structure[sd]?|organi[sz]ed|broken\s+down|breakdown|interdependenc\w*|"
                       r"contradiction\w*|comprehensive\w*|every\s+part)\b", re.IGNORECASE)


#: "tell me about the whole contract" with NOTHING after it names no topic: it is the sweep. Any topic word after it ("... regarding
#: insurance", "... and the payment terms") keeps the ordinary path.
_BARE_WHOLE = re.compile(r"^\W*(?:(?:please|kindly)\s+)?(?:(?:can|could)\s+you\s+)?(?:please\s+)?tell\s+me\s+about\s+(?:the\s+)?"
                         r"(?:entire|whole|complete|full)\s+contract(?:ual|s)?\s*\W*(?:please\W*)?$", re.IGNORECASE)


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "chat_contract_sweep_enabled", True))


def asks(question: str) -> bool:
    """The question asks of the whole contract collection (one of `_RULES`). A count ("how many ...") is the records'."""
    q = question or ""
    if _BARE_WHOLE.match(q):
        return True
    if _TOPIC.search(q) and not _OVERVIEW.search(q):
        return False  # one topic: the ordinary agentic path
    return any(r.search(q) for r in _RULES) and not _HOW_MANY.search(q)


def _label(conn, document_id: str) -> str:
    return chat_agentic._shown_name(conn, document_id) or document_id


def plan(conn, allowed: frozenset[str]) -> dict:
    """The register of the contract documents the person may read, and the batches. Counts by code; ids only (names are looked up
    where a count is listed). Boundary: documents the person may read (`allowed`), nothing else is counted."""
    allowed = frozenset(str(d) for d in allowed)
    rows = conn.execute(
        f"""SELECT d.id, d.status, d.page_count, {document_names.shown_sql('d')} AS shown
            FROM documents d JOIN document_classification c ON c.document_id = d.id
            WHERE c.document_role = ?""",
        (CONTRACT_ROLE,),
    ).fetchall()
    mine = sorted((r for r in rows if str(r["id"]) in allowed), key=lambda r: (str(r["shown"] or "").lower(), str(r["id"])))
    ready = [str(r["id"]) for r in mine if r["status"] == "ready"]
    not_ready = [r for r in mine if r["status"] != "ready"]
    kept, _outside, left_out = chat_agentic.scope(conn, allowed, frozenset(ready)) if ready else (frozenset(), 0, 0)
    text_pages: dict[str, tuple[int, int]] = {}
    for i in range(0, len(ready), 400):
        chunk = ready[i : i + 400]
        marks = ",".join("?" * len(chunk))
        for r in conn.execute(
            f"SELECT document_id, COUNT(*) AS n, SUM(CASE WHEN char_count > 0 THEN 1 ELSE 0 END) AS t FROM pages "
            f"WHERE document_id IN ({marks}) GROUP BY document_id",
            chunk,
        ):
            text_pages[str(r["document_id"])] = (int(r["n"] or 0), int(r["t"] or 0))
    investigable = [d for d in ready if d in kept and text_pages.get(d, (0, 0))[1] > 0]
    no_text = [d for d in ready if d in kept and text_pages.get(d, (0, 0))[1] == 0]
    batches: list[list[str]] = []
    current: list[str] = []
    pages = 0
    for d in investigable:
        n = text_pages[d][0]
        if current and (len(current) >= BATCH_DOCS or pages + n > BATCH_PAGES):
            batches.append(current)
            current, pages = [], 0
        current.append(d)
        pages += n
    if current:
        batches.append(current)
    return {
        "total": len(mine),
        "not_ready": [(str(r["id"]), str(r["shown"] or r["id"]), str(r["status"])) for r in not_ready],
        "left_out": int(left_out),
        "no_text": no_text,
        "investigable": investigable,
        "batches": batches,
        "pages": sum(text_pages[d][0] for d in investigable),
        "pages_with_text": sum(text_pages[d][1] for d in investigable),
        "doc_text_pages": {d: text_pages[d][1] for d in investigable},  # per document: the pages of the INVESTIGATED ones are counted
        "doc_pages": {d: text_pages[d][0] for d in investigable},
    }


def balanced(cov: dict) -> bool:
    """Every contract document the person may read is in exactly one bucket (the count is never claimed unless it adds up)."""
    return (cov["investigated"] + cov["not_reached"] + cov["not_opened"] + cov["batch_failed"] + cov["withdrawn"] + cov["not_ready"] + cov["left_out"]
            + cov["no_text"] == cov["total"])


def _renumber(text: str, offset: int) -> str:
    return re.sub(r"\[S(\d+)(?=[\s:,\]\"“])", lambda m: f"[S{int(m.group(1)) + offset}", text) if offset else text


#: Best passages handed to the app for each document of a batch BEFORE its first request (so a document is never skipped only because
#: another ranked higher), and, for a very large document, the bands its pages are spread over (one best passage per band).
SEED_HITS = 2
SPREAD_PAGES = 200
SPREAD_BANDS = 6
SPREAD_POOL = 60


def _reader_on() -> bool:
    from . import contract_reader

    return contract_reader.enabled()


def _tidy() -> bool:
    from .config import settings

    return bool(getattr(settings, "chat_contract_sweep_tidy_enabled", True))


#: The most seconds one batch's seeding may take (its time is taken from the batch's own minutes).
SEED_SECONDS = 90


def _seed(run, ids: list[str], question: str, cancel=None, max_seconds: float = SEED_SECONDS) -> None:
    """Every document of the batch is OPENED by code: its best passages for the question (spread over a very large document's whole
    page range) are added to the run's sources, so the app sees them in SOURCES. A document with no passage found gets its first page
    that has text. Stop (`cancel`) is checked between documents and the whole seeding is capped at `max_seconds`; a document not reached
    keeps to the app's own search. The evidence ids handed over by code are kept in `run.seeded`. Nothing is added for a document whose text cannot be read: it then stays "not opened", and that is true. Never raises."""
    import time

    from . import search
    from .db import connect

    run.seeded = set()
    began = time.monotonic()
    try:
        with connect() as conn:
            for d in ids:
                if (cancel is not None and cancel.is_set()) or time.monotonic() - began >= max_seconds:
                    break
                try:
                    hits = [h for h in (search.search(question, limit=SPREAD_POOL, rerank=True, dense=True,
                                                      allowed_document_ids=frozenset({d})).get("hits") or [])
                            if (h.get("text") or "").strip() and h.get("document_id") == d]  # fmt: skip
                    top = conn.execute("SELECT MAX(page_no) FROM pages WHERE document_id = ?", (d,)).fetchone()[0] or 0
                    if top >= SPREAD_PAGES and hits:  # the best hit of each band of the page range (one per band)
                        width = max(1, -(-top // SPREAD_BANDS))
                        picked: dict[int, dict] = {}
                        for h in hits:
                            picked.setdefault((int(h["page_start"]) - 1) // width, h)
                        chosen = list(picked.values())
                    else:
                        chosen = hits[:SEED_HITS]
                    if not chosen:
                        row = conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? AND char_count > 0 ORDER BY page_no LIMIT 1",
                                           (d,)).fetchone()
                        if row is not None and (row[1] or "").strip():
                            chosen = [{"document_id": d, "page_start": int(row[0]), "page_end": int(row[0]), "text": row[1]}]
                    for h in chosen:
                        ref = run.add(conn, h)
                        if ref and ref.startswith("S"):
                            run.seeded.add(run.sources[int(ref[1:]) - 1]["evidence_id"])
                except Exception as exc:  # noqa: BLE001 - one document's seed failing leaves it to the app's own search
                    log.info("contract sweep: seed for one document not made (%s)", type(exc).__name__)
    except Exception as exc:  # noqa: BLE001
        log.info("contract sweep: seeding not made (%s)", type(exc).__name__)


#: A checked citation as the answer shows it: [Sn "words"] (before the check's rewrite) or the words kept in the sentence, “words” [Sn].
_CITE = re.compile(r'\[S(\d+)\s*[:,]?\s*(["\u201c])([^"\u201d\]]+)(["\u201d])\]|\u201c([^\u201d\n]+)\u201d (\[S(\d+)\])')
#: A quotation shorter than this is a value ("15.5 barg"), and a value is kept in the sentence that states it; only a sentence-length
#: quotation is shortened when it repeats.
REPEAT_MIN_CHARS = 25


def dedupe_quotes(text: str, seen: set | None = None) -> tuple[str, int]:
    """A quoted fact is stated once: a later quotation with the same source number and the same words becomes "(quoted above) [Sn]"
    (the source reference stays; the first statement keeps its quote). `seen` carries earlier statements across calls.
    (text, how many were shortened)."""
    seen = set() if seen is None else seen
    count = 0

    def one(m: re.Match) -> str:
        nonlocal count
        n, words = (m.group(1), m.group(3)) if m.group(1) else (m.group(7), m.group(5))
        words = " ".join(words.lower().split())
        if len(words) < REPEAT_MIN_CHARS:
            return m.group(0)
        key = (int(n), words)
        if key in seen:
            count += 1
            return f"[S{n}]" if m.group(1) else f"(quoted above) [S{n}]"
        seen.add(key)
        return m.group(0)

    return _CITE.sub(one, text), count


class _SweepRun(chat_agentic.ChatInvestigation):
    """One batch of the sweep: chat's investigation, with the section reader's notes of its documents in the first message, and an
    answer given as text taken as `finish` so the challenge round runs (W19 P4, trace-A A1)."""

    TEXT_IS_FINISH = True
    SEARCH_AHEAD = False  # its question is the batch's long instruction, and its documents are counted as read only when the app searched them
    CHALLENGE = chat_agentic.CHALLENGE  # a second answer given as text is a whole one: never asked for changes only
    notes_block = ""

    def first_message(self, start: list[dict]) -> str:
        base = super().first_message(start)
        return base + ("\n\n" + self.notes_block if self.notes_block else "")


#: Characters of reading notes one batch's requests carry (the rest is counted and the app may search for it).
NOTES_CHARS = 60_000
NOTES_HEAD = ("READING NOTES of these documents (code walked every part of them and the Claude app wrote a note of each part; every "
              "quotation below was checked on its page by code and carries its source number: cite it as [Sn \"the exact words\"]). "
              "Use them first; search and read for more where they are thin.")  # fmt: skip


def _notes(run, conn, ids: list[str], allowed) -> dict:
    """The stored notes of the batch's documents (only while the person may read each: re-checked here), as lines for the first
    message; each verified point's page is handed over as a citable source (the document's own words). Counts."""
    from . import contract_reader

    got = {"points": 0, "unverified": 0, "listed": 0, "not_listed": 0, "documents": 0}
    per_doc: list[tuple[str, list[dict]]] = []
    for d in ids:
        items = contract_reader.notes_for(conn, d, allowed=allowed)
        if items:
            per_doc.append((d, items))
    if not per_doc:
        return got
    share = max(2_000, NOTES_CHARS // len(per_doc))
    blocks = [NOTES_HEAD]
    if not hasattr(run, "seeded"):
        run.seeded = set()
    # EVERY document whose notes go into a request is declared to the send gate with every request of this run (`named` is part of
    # `agentic_rag.Loop._carried`), whether or not a point of it became a source: notes are derived from the document (review A of
    # #2225: a document whose points were all unverified was sent undeclared, and a block-file entry made after its reading missed it)
    run.named |= {d for d, _items in per_doc}
    for d, items in per_doc:
        got["documents"] += 1
        st = contract_reader.status(conn, d)
        lines = [f"### document {d}: {_label(conn, d)} (read part by part: {st['windows_done']} of {st['windows']} parts)"]
        used = len(lines[0])
        for it in items:
            got["points"] += 1
            got["unverified"] += 0 if it.get("verified") else 1
            ref = None
            if it.get("verified") and it.get("page"):
                row = conn.execute("SELECT text FROM pages WHERE document_id = ? AND page_no = ?", (d, int(it["page"]))).fetchone()
                if row is not None and (row[0] or "").strip():
                    ref = run.add(conn, {"document_id": d, "page_start": int(it["page"]), "page_end": int(it["page"]), "text": row[0]})
                    if ref and ref.startswith("S"):
                        run.seeded.add(run.sources[int(ref[1:]) - 1]["evidence_id"])
            line = contract_reader.note_line(it, ref)
            if used + len(line) > share:
                got["not_listed"] += 1
                continue
            lines.append(line)
            used += len(line) + 1
            got["listed"] += 1
        blocks.append("\n".join(lines))
    if got["not_listed"]:
        blocks.append(f"({got['not_listed']} more noted point(s) are not listed here: this request holds a limited amount; search for them.)")
    run.notes_block = "\n\n".join(blocks)
    return got


def _batch(index: int, ids: list[str], question: str, key: str, provider, cancel, minutes: float, allowed_now=None) -> dict:
    """One batch's investigation, quote-checked against its own passages. Never raises."""
    out: dict = {"status": "no_answer", "text": "", "claims": [], "passages": [], "removed": 0, "dropped": [], "verification": {},
                 "seen": set(), "pages": set(), "further": set(), "cited": set(), "context": set(), "requests": 0, "pictures": 0, "stopped": "",
                 "notes": {}}  # fmt: skip
    try:
        run = _SweepRun(f"{key}-b{index}", question, readable=frozenset(ids), selected=frozenset(ids), provider=provider, minutes=minutes)
        if _tidy():
            t0 = time.monotonic()
            _seed(run, ids, question, cancel)
            run.deadline -= time.monotonic() - t0  # the seeding's minutes are the batch's minutes
        if _reader_on():
            with connect() as conn:
                out["notes"] = _notes(run, conn, ids, allowed_now() if allowed_now is not None else ids)
        result = run.run([], cancel)
    except Exception as exc:  # noqa: BLE001 - one batch failing never stops the others; it is counted as a failed batch
        log.info("contract sweep: batch %s not run (%s)", index, type(exc).__name__)
        out["stopped"] = "the batch could not be started"
        return out
    out["requests"], out["pictures"], out["stopped"] = result.requests, result.pictures, result.stopped
    text = run.answer_text or run.last_text.strip()
    if run.cancel.is_set() or not text:
        out["status"] = "stopped" if run.cancel.is_set() else "no_answer"
        return out
    passages = run.shown_passages()
    out["seen"] = {s["document_id"] for s in run.sources}
    seeded = getattr(run, "seeded", set())
    out["pages"] = {(s["document_id"], int(s["page_start"])) for s in run.sources}  # a page counts when its text STARTS a passage the app was given
    out["further"] = {s["document_id"] for s in run.sources if s["evidence_id"] not in seeded}  # searched or read beyond code's seeds
    out["context"] = {c["document_id"] for c in run.context} | set(run.named)
    if text.strip() == NOTHING or text.strip().rstrip(".").lower() == NOTHING.rstrip(".").lower():
        out["status"] = "nothing"
        return out
    checked = chat_agentic._check(text, passages, question)
    if checked[3] and (allowed_now is None or set(ids) <= set(allowed_now())):  # ONE correction (not if a grant was withdrawn meanwhile)
        again = run.correct(text, checked[4])
        if again:
            second = chat_agentic._check(again, passages, question)
            if second[1].get("verified", 0) >= checked[1].get("verified", 0):
                checked = second
    out["requests"] = run.result.requests  # every request of the batch, its correction included (trace-A A9: 67 sent, 54 shown)
    clean, verification, claims, removed, dropped = checked
    clean, visual = chat_agentic._visual(clean, passages)
    out.update(removed=removed, dropped=dropped, verification=verification or {}, passages=passages, claims=claims)
    if not clean.strip() or (not claims and not visual):
        out["status"] = "nothing" if not removed else "unverified"
        out["text"] = ""
        return out
    out["status"], out["text"] = "answered", clean
    out["cited"] = {passages[c["n"] - 1]["document_id"] for c in claims if 1 <= c.get("n", 0) <= len(passages)}
    return out


def _batch_question(question: str) -> str:
    SEEDED = "The best passages of each of them are already in SOURCES; search and read for more. " if _tidy() else ""
    return (f"{question}\n\n(This is one batch of an investigation of the whole contract collection: answer only from the documents "
            f"listed below, citing every fact. {SEEDED}If they hold nothing relevant to the question, finish with exactly: {NOTHING})")


SYNTHESIS_PROMPT = """THE QUESTION:
{question}

You investigated the whole contract collection in batches. Below are the findings of every batch: each fact already carries a source
number and the exact words of that source, and every quote was checked against its page by code. Write the ONE answer the person asked
for, from these findings only: how the contract is divided (its parts, schedules and attachments, each by its document name), a summary
of each schedule and attachment named in the findings, the major obligations, the milestones and dates, the interdependencies between
documents, and any contradictions between documents. Every fact carries [Sn "the exact words of that source"] with the source's own
number as given in the findings (and in SOURCES). {ONCE}Do not state a fact no finding supports; say plainly which part the findings do not
cover. Do not write a coverage count (code writes it), and do not call a tool.

FINDINGS:
{findings}"""
#: Added to the consolidation prompt only with the tidy switch on (off, the prompt is the old one, byte for byte).
ONCE_TEXT = ("State each fact and each quotation ONCE, in the part where it belongs most, and let later parts refer back to it in words "
             "(\"as stated under ...\") without repeating the quotation: do not repeat the order of precedence, a date or a milestone in "
             "every section. ")


#: W19 (CHAT_CONTINUATION_ENABLED on): added before the findings, so a requested chart is a checked block, never characters.
SYNTHESIS_CHARTS = """When the person asked for a table, a chart, a Gantt chart or a timeline, give it in the format the TABLES, CHARTS
AND DIAGRAMS rules of your instructions set (a fenced block, or a markdown table of the values with their sources), never bars or
timelines drawn with characters.

"""


#: W19 P9-2 (CHAT_ANSWER_SHAPE_ENABLED on): the consolidation answers the QUESTION ASKED, shaped as it needs; no fixed sections. What
#: was covered is counted by code beside the answer, as before.
SYNTHESIS_PROMPT_LED = """THE QUESTION:
{question}

You investigated the whole contract collection in batches. Below are the findings of every batch: each fact already carries a source
number and the exact words of that source, and every quote was checked against its page by code. Write the ONE answer to the question
above, from these findings only. Answer what was asked, directly first; choose the shape the question needs (a short answer, a list, a
table or a visual as your instructions give it); add no section the question did not ask for. Every fact carries [Sn "the exact words of that
source"] with the source's own number as given in the findings (and in SOURCES). {ONCE}Do not state a fact no finding supports; say
plainly what the question asks that the findings do not cover. Do not write a coverage count (code writes it), and do not call a tool.

FINDINGS:
{findings}"""


def synthesis_prompt(question: str, findings: str, once: str = "") -> str:
    """The consolidating request's words; the switch off: exactly as before W19."""
    from . import chat_visual_blocks

    if chat_visual_blocks.shape_on():  # W19 P9-2: question-led; the grammar is in the system prompt, told once
        return SYNTHESIS_PROMPT_LED.format(question=question, findings=findings, ONCE=once)
    text = SYNTHESIS_PROMPT.format(question=question, findings=findings, ONCE=once)
    if chat_agentic._charts_on():
        text = text.replace("\n\nFINDINGS:\n", "\n\n" + SYNTHESIS_CHARTS + "FINDINGS:\n", 1)
    return text


def _keep(passages: list[dict], claims: list[dict], findings: str) -> set[int]:
    """The passages (by index) the consolidation is sent: every one a batch answer cited, then the others in order while they fit in
    one request. The numbering never changes. Everything when the tidy switch is off."""
    from . import agentic_rag

    keep = {int(c["n"]) - 1 for c in claims if 1 <= int(c.get("n", 0)) <= len(passages)}
    used = len(findings) + sum(min(len(passages[i]["text"]), agentic_rag.SOURCE_CHARS) + 200 for i in keep)
    for i, p in enumerate(passages):
        size = min(len(p["text"]), agentic_rag.SOURCE_CHARS) + 200
        if i not in keep and used + size <= agentic_rag.ROUND_CHARS:
            keep.add(i)
            used += size
    return keep


def _synthesize(question: str, passages: list[dict], findings: str, key: str, provider, cancel, allowed_now=None,
                keep: set[int] | None = None, told: frozenset[str] = frozenset()) -> tuple[dict | None, str | None]:
    """The one consolidating request of the connected app over the checked findings and their unified sources. Its quotes are checked
    against the same passages (`chat_agentic._check`), one correction. (result, None) or (None, why it could not be used). Never raises."""
    import hashlib

    from . import agentic_rag

    try:
        docs = frozenset(p["document_id"] for i, p in enumerate(passages) if keep is None or i in keep)
        syn = chat_agentic.ChatInvestigation(f"{key}-syn", question, readable=docs, selected=None, provider=provider, minutes=SYNTHESIS_MINUTES)
        # the findings restate what the batches were given, notes and context included: every such document is declared, so the gate
        # (block list first) is asked about each, not only about those behind a kept passage (review of #2225)
        syn.named |= set(told) - set(docs)
        if allowed_now is not None and not (docs | set(told)) <= set(allowed_now()):
            return None, "a document of the findings is no longer open to you"
        for i, p in enumerate(passages):  # the unified numbering: source n of the answer is passages[n - 1]
            if keep is not None and i not in keep:
                continue
            eid = hashlib.sha256(f"{i}\x00{p['document_id']}\x00{p['text']}".encode()).hexdigest()[:16]
            syn.passages[eid] = p
            syn.sources.append({"evidence_id": eid, "document_id": p["document_id"], "page_start": p["page_start"],
                                "page_end": p["page_end"], "text": agentic_rag.cut(p["text"], agentic_rag.SOURCE_CHARS),
                                "label": f"contract document: {p.get('filename') or p['document_id']}", "ai_reading": False,
                                "locator": p.get("section"), "seq": i})  # fmt: skip
        first = {"role": "user", "content": synthesis_prompt(question, findings, ONCE_TEXT if _tidy() else "")}
        syn.messages = [first]
        syn.cancel = cancel if cancel is not None else threading.Event()  # `correct` asks it (a loop that never ran has none yet)
        response = syn._ask([first], cancel, final=True)
        if getattr(response, "finish_reason", "") == "cancelled":
            return None, "stopped"
        text = str(getattr(response, "text", "") or "").strip()
        if not text:
            return None, "the app gave no consolidated answer"
        checked = chat_agentic._check(text, passages, question)
        if checked[3] and (allowed_now is None or docs <= set(allowed_now())):  # ONE correction (not if a grant was withdrawn meanwhile)
            again = syn.correct(text, checked[4])
            if again:
                second = chat_agentic._check(again, passages, question)
                if second[1].get("verified", 0) >= checked[1].get("verified", 0):
                    checked = second
        clean, verification, claims, removed, dropped = checked
        clean, visual = chat_agentic._visual(clean, passages)
        if not clean.strip() or (not claims and not visual):  # nothing of it is shown, but what was removed is still counted
            return {"text": None, "claims": [], "removed": removed, "dropped": dropped, "cited": set(), "requests": syn.result.requests,
                    "verified": 0, "total": 0}, "no point of it could be checked against the pages"  # fmt: skip
        cited = {passages[c["n"] - 1]["document_id"] for c in claims if 1 <= c.get("n", 0) <= len(passages)}
        return {"text": clean, "claims": claims, "removed": removed, "dropped": dropped, "cited": cited, "requests": syn.result.requests,
                "verified": int((verification or {}).get("verified", 0) or 0), "total": int((verification or {}).get("total", 0) or 0)}, None  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - the consolidation is a second step: the per-batch report stands
        log.info("contract sweep: consolidation not made (%s)", type(exc).__name__)
        return None, "the consolidation step failed"


def _pages_given(investigated: list[str], recs: list[dict]) -> int:
    """Pages WITH TEXT of the investigated documents that start a passage the app was given (never more than their pages with text)."""
    from .db import connect

    mine = set(investigated)
    pairs = sorted({(d, pg) for r in recs for d, pg in r["b"].get("pages", ()) if d in mine})
    if not pairs:
        return 0
    n = 0
    with connect() as conn:
        for d, pg in pairs:
            row = conn.execute("SELECT char_count FROM pages WHERE document_id = ? AND page_no = ?", (d, pg)).fetchone()
            n += 1 if row is not None and int(row[0] or 0) > 0 else 0
    return n


def _unverified_words() -> str:
    from . import contract_reader

    return contract_reader.UNVERIFIED


def _levels(p: dict, investigated: list[str], withdrawn: list[str], cov: dict, reading: dict | None, recs: list[dict]) -> dict:
    """W19 P4 (trace-A A2): three levels per document, never "investigated" for one passage. Boundary: the contract documents the
    person may read with readable text, less those withdrawn meanwhile (`accessible`). opened = some of its text was given to the app
    (a code seed counts); searched = the app searched or read it further; read through = every part of its text read by the section
    reader, no page cut; read in part = some parts read. Pages: with text / given to the app (a batch passage or a part read) / read
    through (in a part read, not cut)."""
    from . import contract_reader

    gone = set(withdrawn)
    accessible = [d for d in p["investigable"] if d not in gone]
    out = {"identified": p["total"], "accessible": len(accessible), "opened": len(investigated), "searched": int(cov.get("searched_further", 0)),
           "read_through": 0, "read_in_part": 0, "parts": 0, "parts_read": 0, "parts_failed": 0, "pages_read_through": 0, "pages_cut": 0,
           "pages_available": sum(p["doc_text_pages"].get(d, 0) for d in accessible),
           "pages_unreadable": sum(p.get("doc_pages", {}).get(d, 0) - p["doc_text_pages"].get(d, 0) for d in accessible),
           "reader": _reader_on(), "parts_read_now": int((reading or {}).get("read", 0)),
           "reading_requests": int((reading or {}).get("requests", 0)),
           "notes_unverified": sum(int((r["b"].get("notes") or {}).get("unverified", 0)) for r in recs)}  # fmt: skip
    given = {(d, pg) for r in recs for d, pg in r["b"].get("pages", ()) if d in set(accessible)}
    with connect() as conn:
        if out["reader"]:
            for d in accessible:
                st = contract_reader.status(conn, d)
                out["parts"] += st["windows"]
                out["parts_read"] += st["windows_done"]
                out["parts_failed"] += st["windows_failed"]
                out["pages_read_through"] += st["pages_read_through"]
                out["pages_cut"] += st["pages_cut"]
                given |= {(d, pg) for pg in st["read_pages"]}
                if st["windows"] and st["windows_done"] == st["windows"] and not st["pages_cut"]:
                    out["read_through"] += 1
                elif st["windows_done"]:
                    out["read_in_part"] += 1
        n = 0
        for d, pg in sorted(given):
            row = conn.execute("SELECT char_count FROM pages WHERE document_id = ? AND page_no = ?", (d, pg)).fetchone()
            n += 1 if row is not None and int(row[0] or 0) > 0 else 0
    out["pages_given"] = n
    return out


def _coverage_text(cov: dict, names: dict[str, str], stopped: str | None) -> str:
    if "opened" not in cov:  # the tidy switch off: the coverage words as before, byte for byte (its way back)
        return _old_coverage_text(cov, names, stopped)
    lines = [f"Coverage (counted by code, of the {cov['total']} contract documents you may read):",
             f"- Documents: {cov.get('identified', cov['total'])} identified; {cov.get('accessible', 0)} with readable text; "
             f"{cov['investigated']} opened (some of their text was given to the app, in {cov['batches_done']} of {cov['batches']} "
             f"batches; opening is not reading); {cov.get('searched', cov.get('searched_further', 0))} of them searched or read further "
             f"by the app; {cov.get('read_through', 0)} read through and {cov.get('read_in_part', 0)} read in part, part by part, by the "
             "section reader.",
             f"- Pages: {cov.get('pages_available', cov['pages_with_text'])} pages with text; text from {cov.get('pages_given', 0)} of "
             f"them was given to the app; {cov.get('pages_read_through', 0)} read through."]  # fmt: skip
    if cov.get("reader"):
        lines.append(f"- Section reader: {cov['parts_read']} of {cov['parts']} parts read ({cov['parts_read_now']} now, the others "
                     f"from earlier reading of the same version); {cov['parts_failed']} failed and are read again next time; "
                     f"{cov['pages_cut']} page(s) longer than one part read only in part; {cov['pages_unreadable']} page(s) have no "
                     "text and were not read.")  # fmt: skip
    else:
        lines.append("- Section reader: off, so no document was read through; the documents were searched.")
    return _coverage_tail(lines, cov, names, stopped, "Not opened")


def _old_coverage_text(cov: dict, names: dict[str, str], stopped: str | None) -> str:
    lines = [f"Coverage (counted by code, of the {cov['total']} contract documents you may read):",
             f"- Investigated: {cov['investigated']} of {cov['total']}, in {cov['batches_done']} of {cov['batches']} batches "
             f"({cov['pages_with_text']} pages with text)."]  # fmt: skip
    return _coverage_tail(lines, cov, names, stopped, "Not investigated")


def _coverage_tail(lines: list[str], cov: dict, names: dict[str, str], stopped: str | None, prefix: str) -> str:
    if cov["nothing_found"]:
        lines.append(f"- {cov['nothing_found']} of them were in batches that found nothing relevant to the question.")
    lines.append(f"- Cited in this answer: {cov['cited']} documents.")
    for label, key, _why in (("still being read or failed", "not_ready_names", None),
                            ("no readable text", "no_text_names", None),
                            ("in a batch but not opened (no search or read brought their text back)", "not_opened_names", None),
                            ("the batch failed, gave no answer or was left out because a document of it was withdrawn", "batch_failed_names", None),
                            ("the run stopped before them", "not_reached_names", None)):  # fmt: skip
        listed = cov.get(key) or []
        if listed:
            shown = "; ".join(names.get(d, d) for d in listed[:LIST_MAX])
            more = f"; and {len(listed) - LIST_MAX} more" if len(listed) > LIST_MAX else ""
            lines.append(f"- {prefix}, {label} ({len(listed)}): {shown}{more}.")
    if cov.get("withdrawn"):
        lines.append(f"- {cov['withdrawn']} contract document(s) were no longer open to you when their batch came up and were not sent "
                     "(not named).")  # fmt: skip
    if cov["left_out"]:
        lines.append(f"- {cov['left_out']} contract document(s) were left out: blocked for the Claude app or not filed into the "
                     "library (not named).")  # fmt: skip
    if stopped:
        lines.append(f"- The run stopped early ({stopped}); this is NOT the whole collection.")
    return "\n".join(lines)


def answer(question: str, *, allowed_document_ids: frozenset[str], key: str = "", provider=None, cancel=None,
           on_fallback=None, tell_step=None, progress=None, allowed_now=None, clock=time.monotonic) -> dict | None:  # fmt: skip
    """The sweep's answer, or None to leave the turn to the ordinary path (switch off, app not ready or busy, no contract document the
    person may read, or no batch answered). `on_fallback(words, skip_app)` says why, as `chat_agentic.answer` does.
    `progress(batch, batches, documents_investigated, documents_total, label)` is told before and after every batch and at the
    consolidation (the background job stores it). `allowed_now()` is what the person may read RIGHT NOW (asked before every batch): a
    document whose grant was withdrawn since the job was queued is never sent, only counted ("no longer open to you", not named)."""
    from . import chat_stream, claude_host
    from .config import settings

    tell = on_fallback or (lambda _w, _s: None)
    if not enabled() or not bool(getattr(settings, "chat_agentic_enabled", True)):
        return None
    if provider is None and not chat_agentic.enabled():
        return None
    root = getattr(provider, "root", None) if provider is not None else claude_host.queue_dir()
    if root is not None and claude_host.busy_with_review(root):
        tell(chat_agentic.REVIEW_WAITING, True)
        return None
    if not chat_agentic.SLOTS.acquire(blocking=False):
        tell(chat_agentic.BUSY, True)
        return None
    try:
        started = clock()
        with connect() as conn:
            p = plan(conn, allowed_document_ids)
            names = {d: _label(conn, d) for d in [*p["no_text"], *p["investigable"]]}
        if not p["total"]:
            return None  # no contract document the person may read: the ordinary path says what it finds
        if provider is None:
            provider = claude_host.HostProvider(claude_host.CHAT, step=chat_agentic.STEP, interactive=False)  # a background job
        turn = chat_stream.current()
        cancel = cancel if cancel is not None else (turn.cancel if turn is not None else None)
        step = tell_step or (lambda words: turn.emit("step", {"label": words, "count": None, "done": False}) if turn is not None else None)

        def tell_progress(batch: int, count: int, label: str) -> None:
            step(label)
            if progress is not None:
                progress(batch, len(p["batches"]), count, p["total"], label)

        batches = p["batches"]
        question_b = _batch_question(question)
        reading = None
        if _reader_on() and p["investigable"]:  # W19 P4: every contract document read part by part first (stored notes reused)
            from . import contract_reader

            reading = contract_reader.read(
                p["investigable"], provider=provider, lane="app",
                allowed_now=allowed_now if allowed_now is not None else (lambda: allowed_document_ids), cancel=cancel,
                progress=lambda label: tell_progress(0, 0, label), minutes=min(contract_reader.READ_MINUTES, TOTAL_MINUTES / 2),
                busy=(lambda: root is not None and claude_host.busy_with_review(root)), clock=clock,
            )  # fmt: skip
        passages: list[dict] = []
        claims: list[dict] = []
        sections: list[str] = []
        dropped: list[dict] = []
        removed = 0
        verified = total = 0
        seen: set[str] = set()  # documents whose text a search or a read brought back (kept for the stored context)
        cited: set[str] = set()
        context: set[str] = set()
        investigated: list[str] = []  # documents a search or a read of THIS batch brought text back for (`b["seen"]`), and only those
        not_opened: list[str] = []  # in an answered batch, but no search or read brought their text back: never claimed as investigated
        withdrawn: list[str] = []  # the person's grant was withdrawn before the batch came up: never sent, counted, never named
        failed: list[str] = []  # in a batch that raised or gave no answer
        nothing_docs: set[str] = set()
        recs: list[dict] = []  # one record per batch that answered
        done = 0
        requests = pictures = 0
        reading_requests = reading["requests"] if reading else 0
        stopped: str | None = None
        if cancel is not None and cancel.is_set():
            stopped = "you pressed Stop"
        for i, ids in enumerate(batches, start=1):
            if stopped or (cancel is not None and cancel.is_set()):
                stopped = "you pressed Stop"
                break
            if (clock() - started) / 60 >= TOTAL_MINUTES:
                stopped = f"the {TOTAL_MINUTES}-minute limit of one answer was used"
                break
            if allowed_now is not None:  # the grant is checked again at send time, before EVERY batch
                still = frozenset(allowed_now())
                withdrawn += [d for d in ids if d not in still]
                ids = [d for d in ids if d in still]
                if not ids:
                    continue
            tell_progress(i, len(investigated), f"Contract documents: batch {i} of {len(batches)}; documents opened {len(investigated)} of {p['total']}")
            b = _batch(i, ids, question_b, key or f"chat-{started}", provider, cancel, BATCH_MINUTES, allowed_now)
            requests += b["requests"]
            pictures += b["pictures"]
            if b["status"] == "stopped":
                stopped = "you pressed Stop"
                break
            if b["status"] == "no_answer":
                if b["stopped"].startswith("the Claude app"):  # not reachable or too slow: never waited on again this turn
                    stopped = b["stopped"]
                    if not done:
                        tell(chat_agentic.TIMED_OUT if "in time" in b["stopped"] else chat_agentic.NOT_REACHED, True)
                    break
                failed += ids  # this batch failed: its documents are counted as such, the next batch goes on
                continue
            opened = [d for d in ids if d in b["seen"]]
            recs.append({"i": i, "ids": ids, "b": b, "opened": opened})
            investigated += opened
            tell_progress(i, len(investigated), f"Contract documents: batch {i} of {len(batches)} done; documents opened {len(investigated)} of {p['total']}")
        # THE GRANT AGAIN, right before anything of the batches is put into one more request (the consolidation sends every earlier
        # batch's passages): a batch holding a document whose grant was withdrawn meanwhile is left out whole, its withdrawn documents
        # counted as withdrawn (not named), the others of it as "batch left out".
        if allowed_now is not None and recs:
            still = frozenset(allowed_now())
            gone = {d for r in recs for d in r["ids"] if d not in still}
            if gone:
                hit = [r for r in recs if set(r["ids"]) & gone]
                withdrawn += [d for r in hit for d in r["ids"] if d in gone]
                failed += [d for r in hit for d in r["ids"] if d not in gone]
                recs = [r for r in recs if not set(r["ids"]) & gone]
        investigated, not_opened, nothing_docs = [], [], set()
        for r in recs:  # everything shown, counted or sent on is folded from the batches that remain
            b, ids, i = r["b"], r["ids"], r["i"]
            investigated += r["opened"]
            not_opened += [d for d in ids if d not in b["seen"]]
            if b["status"] == "nothing":
                nothing_docs |= set(r["opened"])
            seen |= b["seen"]
            context |= b["context"]
            removed += b["removed"]
            dropped += b["dropped"]
            verified += int(b["verification"].get("verified", 0) or 0)
            total += int(b["verification"].get("total", 0) or 0)
            if b["status"] == "answered":
                offset = len(passages)
                passages += b["passages"]
                claims += [{**c, "n": int(c["n"]) + offset} for c in b["claims"]]
                cited |= b["cited"]
                heading = f"From {len(ids)} contract document(s), batch {i} of {len(batches)}: " + "; ".join(names[d] for d in ids)
                sections.append(f"**{heading}**\n{_renumber(b['text'], offset)}")
        done = len(recs)
        if not done and not withdrawn and not reading_requests:
            return None
        placed = set(investigated) | set(not_opened) | set(failed) | set(withdrawn)
        not_reached = [d for d in p["investigable"] if d not in placed]
        cov = {
            "total": p["total"], "investigated": len(investigated), "nothing_found": len(nothing_docs),
            "cited": len(cited), "batches": len(batches), "batches_done": done,
            "pages_with_text": sum(p["doc_text_pages"].get(d, 0) for d in investigated),  # only the documents actually investigated
            "pages_read": _pages_given(investigated, recs) if _tidy() else 0,  # pages with text whose text the app was given (at least its start)
            "searched_further": len({d for r in recs for d in r["b"].get("further", ()) if d in set(investigated)}),
            "not_ready": len(p["not_ready"]), "left_out": p["left_out"], "no_text": len(p["no_text"]),
            "not_reached": len(not_reached), "not_opened": len(not_opened), "batch_failed": len(failed), "withdrawn": len(withdrawn),
            "not_opened_names": not_opened, "batch_failed_names": failed, "not_ready_names": [r[0] for r in p["not_ready"]],
            "no_text_names": list(p["no_text"]), "not_reached_names": not_reached,
        }  # fmt: skip
        names.update({r[0]: r[1] for r in p["not_ready"]})
        for d in [*not_reached, *not_opened, *failed]:
            names.setdefault(d, d)
        if _tidy():  # the three levels and their words (tidy off: the counts and words as before)
            cov.update(_levels(p, investigated, withdrawn, cov, reading, recs))
        cov["balanced"] = balanced(cov)
        if not cov["balanced"]:  # a count that does not add up is never shown as one
            log.warning("contract sweep: coverage counts do not add up")
        per_batch = ("\n\n".join(sections) if sections else
                     "No contract document of those investigated holds a point that answers this question." if recs else
                     "No batch was run: the investigation stopped before its batches. What was read part by part is kept for the next question.")
        consolidated, synthesis_note = None, None
        left_out_passages = 0
        if sections and not (cancel is not None and cancel.is_set()):
            tell_progress(done, len(investigated), "Writing the consolidated answer from the checked findings")
            keep = _keep(passages, claims, per_batch) if _tidy() else None
            left_out_passages = 0 if keep is None else len(passages) - len(keep)
            told = frozenset(d for r in recs if r["b"]["status"] == "answered" for d in (*r["ids"], *r["b"]["context"]))
            consolidated, synthesis_note = _synthesize(question, passages, per_batch, key or f"chat-{started}", provider, cancel, allowed_now,
                                                       keep, told)  # fmt: skip
        if consolidated is not None:
            requests += consolidated["requests"]
            removed += consolidated["removed"]
            dropped += consolidated["dropped"]
            verified += consolidated["verified"]
            total += consolidated["total"]
        if consolidated is not None and consolidated["text"] is None:
            consolidated = None
        if consolidated is not None:
            have = {(c["n"], c.get("quote")) for c in claims}
            claims += [c for c in consolidated["claims"] if (c["n"], c.get("quote")) not in have]
            cited |= consolidated["cited"]
            cov["cited"] = len(cited)
            body = consolidated["text"] + "\n\n**Findings by batch (each quote checked against its page)**\n\n" + per_batch
        else:
            body = per_batch
        repeats = 0
        if _tidy():  # a quoted fact is stated once, every later mention keeps its source number
            body, repeats = dedupe_quotes(body)
        text = (_coverage_text(cov, names, stopped) if cov["balanced"] else "Coverage could not be counted.") + "\n\n" + body
        batch_requests = requests - (consolidated["requests"] if consolidated is not None else 0)
        notices = [f"Investigated with the Claude app: {requests + reading_requests} question(s) to the app, no cost: "
                   f"{reading_requests} to read the documents part by part, {batch_requests} in {done} batch(es) (corrections included)"
                   + (f", {consolidated['requests']} for the consolidated answer" if consolidated is not None else "")
                   + "; every quote checked against its page by code."]  # fmt: skip
        if reading is not None and reading.get("stopped"):
            notices.append(f"The reading part by part stopped early ({reading['stopped']}): {cov.get('parts_read', reading.get('read', 0))} of {cov.get('parts', '?')} parts "
                           "are read; what is read is kept and the next question reads on.")  # fmt: skip
        if cov.get("notes_unverified"):
            notices.append(f"{cov['notes_unverified']} point(s) of the reading notes are labelled \"{_unverified_words()}\": code could not "
                           "find their quotation on the page, so they are kept in the notes and never stated as a fact.")  # fmt: skip
        if consolidated is not None:
            notices.append("The consolidated answer was written by the Claude app from the checked findings; its quotes were checked "
                           "against the pages by code, and the findings of each batch follow it.")  # fmt: skip
        elif sections:
            notices.append(f"The consolidated answer could not be used ({synthesis_note}), so the report of each batch is shown as it is.")
        if failed or not_opened or withdrawn:
            notices.append(f"This answer is partial: {len(failed)} document(s) were in a batch that failed, gave no answer or was left out because a "
                           f"document of it was withdrawn; {len(not_opened)} were in a batch but never opened; and {len(withdrawn)} were no longer open to you. "
                           "None is claimed as investigated; the coverage lists them.")  # fmt: skip
        if stopped:
            notices.append(f"This answer is partial: it stopped early ({stopped}). {cov['investigated']} of {cov['total']} contract documents were opened, {cov.get('read_through', 0)} read through.")  # fmt: skip
        if left_out_passages:
            notices.append(f"{left_out_passages} passage(s) handed over in the batches and not cited by them were not sent to the consolidating "
                           "request (it holds a limited amount); the findings of each batch still follow it.")
        if repeats:
            notices.append(f"{repeats} repeated quotation(s) were shortened to their source number; the quotation stands where it is first given.")
        if pictures:
            notices.append(f"Looked at {pictures} page picture(s).")
        out = {
            **chat_agentic._REQUIRED, "answer_type": "generated", "answer": text, "reason": None, "passages": passages,
            "cited": sorted({c["n"] for c in claims}), "claims": claims, "claims_removed": removed, "removed_points": dropped,
            "verification": {"verified": verified, "total": total, "method": "quote on the page"}, "steps": [
                {"label": "Contract documents investigated in batches", "count": done, "done": True}],
            "input_kind": "document", "provider": "claude", "model": getattr(provider, "model_tag", None) or "claude (through MCP)",
            "cost_usd": 0.0, "seconds": round(clock() - started, 3), "candidates_considered": len(passages), "truncated": False,
            "rejected_citations": [], "notices": notices, "contract_coverage": cov,
        }  # fmt: skip
        listed = set(cov["not_ready_names"]) | set(cov["no_text_names"]) | set(cov["not_reached_names"]) | set(not_opened) | set(failed)
        ctx = sorted(set(context) | set(investigated) | listed)  # a revoked grant withholds the stored answer, whatever it names
        for k in ("not_ready_names", "no_text_names", "not_reached_names", "not_opened_names", "batch_failed_names"):
            out["contract_coverage"].pop(k, None)  # counts only are stored
        if ctx:
            out["context_document_ids"] = ctx
        return out
    finally:
        chat_agentic.SLOTS.release()


def used_line(cov: dict) -> str:
    """The grey line above the answer: counts and their boundary, never "your submittal"; "opened" is never "read" (W19 P4)."""
    if "opened" not in cov:  # stored before W19 P4, or the tidy switch off: the words as before
        line = f"Investigated {cov['investigated']} of {cov['total']} contract documents you may read · {cov['cited']} cited"
        return line + (" · not the whole collection" if cov["investigated"] < cov["total"] else "") + " · Claude"
    opened = cov["opened"]
    line = f"Opened {opened} of {cov['total']} contract documents you may read"
    if cov.get("read_through") is not None:  # an answer stored before W19 P4 has no reading counts
        line += f" · read through {cov['read_through']}"
    line += f" · {cov['cited']} cited"
    if opened < cov["total"]:
        line += " · not the whole collection"
    elif cov.get("read_through") is not None and cov["read_through"] < cov["total"]:
        line += " · not all read through"
    return line + " · Claude"


__all__ = ["answer", "asks", "balanced", "enabled", "plan", "used_line"]
