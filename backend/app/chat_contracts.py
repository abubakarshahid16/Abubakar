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
  * every batch's answer is quote-checked against ITS OWN passages (`chat_agentic._check`, one correction), then its source numbers are
    moved up so one numbering covers the whole answer. The answer is the batches' checked findings put together by code, never a
    second AI synthesis (nothing is added that no page was checked for). A batch that found nothing says so in the coverage, not as text.
  * the coverage at the top of the answer, from the counts: "Investigated N of M contract documents you may read ...", what was not
    investigated and why, and `result["contract_coverage"]` (the counts; they add up, checked by `balanced`). A run that stopped early
    (Stop, the time limit, the app not answering) says how far it got and never claims the whole collection.
  * the boundary of every count is "contract documents you may read": a document outside the person's grants is never counted or
    named (CLAUDE.md rules 4 and 5).
The way back is CHAT_CONTRACT_SWEEP_ENABLED=false (then such a question is investigated as before). No document text is logged here.
"""

from __future__ import annotations

import logging
import re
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
TOTAL_MINUTES = 60
#: The role the library files a contract paper under.
CONTRACT_ROLE = "CONTRACT_DOCUMENT"
#: The one line a batch finishes with when its documents hold nothing relevant.
NOTHING = "Nothing relevant in this batch."
#: Most document names listed under "not investigated"; the rest is a count.
LIST_MAX = 15

_CONTRACT = re.compile(r"\bcontract(?:s|ual)?\b|\bschedules?\b|\bagreements?\b", re.IGNORECASE)
_WHOLE = re.compile(
    r"\b(?:all|every|each|whole|entire|complete|comprehensive(?:ly)?|thorough(?:ly)?|exhaustive(?:ly)?|throughout|across|"
    r"investigate|go through)\b",
    re.IGNORECASE,
)
_LISTING = re.compile(r"^\s*(?:list|count|how many)\b", re.IGNORECASE)


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "chat_contract_sweep_enabled", True))


def asks(question: str) -> bool:
    """The question asks of the whole contract collection: a contract word and a word of breadth ("all", "every schedule", "the entire
    contract", "comprehensive"). A request to list or count documents is the records' (never this)."""
    q = question or ""
    return bool(_CONTRACT.search(q) and _WHOLE.search(q)) and not _LISTING.search(q)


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
    }


def balanced(cov: dict) -> bool:
    """Every contract document the person may read is in exactly one bucket (the count is never claimed unless it adds up)."""
    return cov["investigated"] + cov["not_reached"] + cov["not_ready"] + cov["left_out"] + cov["no_text"] == cov["total"]


def _renumber(text: str, offset: int) -> str:
    return re.sub(r"\[S(\d+)(?=[\s:,\]\"“])", lambda m: f"[S{int(m.group(1)) + offset}", text) if offset else text


def _batch(index: int, ids: list[str], question: str, key: str, provider, cancel, minutes: float) -> dict:
    """One batch's investigation, quote-checked against its own passages. Never raises."""
    out: dict = {"status": "no_answer", "text": "", "claims": [], "passages": [], "removed": 0, "dropped": [], "verification": {},
                 "seen": set(), "cited": set(), "context": set(), "requests": 0, "pictures": 0, "stopped": ""}  # fmt: skip
    try:
        run = chat_agentic.ChatInvestigation(f"{key}-b{index}", question, readable=frozenset(ids), selected=frozenset(ids),
                                             provider=provider, minutes=minutes)  # fmt: skip
        result = run.run([], cancel)
    except Exception as exc:  # noqa: BLE001 - one batch failing never stops the others; it is counted as not reached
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
    out["context"] = {c["document_id"] for c in run.context} | set(run.named)
    if text.strip() == NOTHING or text.strip().rstrip(".").lower() == NOTHING.rstrip(".").lower():
        out["status"] = "nothing"
        return out
    checked = chat_agentic._check(text, passages, question)
    if checked[3]:  # the quote check removed a point: ONE correction, then the same check again
        again = run.correct(text, checked[4])
        if again:
            second = chat_agentic._check(again, passages, question)
            if second[1].get("verified", 0) >= checked[1].get("verified", 0):
                checked = second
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
    return (f"{question}\n\n(This is one batch of an investigation of the whole contract collection: answer only from the documents "
            f"listed below, citing every fact. If they hold nothing relevant to the question, finish with exactly: {NOTHING})")


def _coverage_text(cov: dict, names: dict[str, str], stopped: str | None) -> str:
    lines = [f"Coverage (counted by code, of the {cov['total']} contract documents you may read):",
             f"- Investigated: {cov['investigated']} of {cov['total']}, in {cov['batches_done']} of {cov['batches']} batches "
             f"({cov['pages_with_text']} pages with text)."]  # fmt: skip
    if cov["nothing_found"]:
        lines.append(f"- {cov['nothing_found']} of them were in batches that found nothing relevant to the question.")
    lines.append(f"- Cited in this answer: {cov['cited']} documents.")
    for label, key, why in (("Not investigated, still being read or failed", "not_ready_names", None),
                            ("Not investigated, no readable text", "no_text_names", None),
                            ("Not investigated, the run stopped before them", "not_reached_names", None)):  # fmt: skip
        listed = cov.get(key) or []
        if listed:
            shown = "; ".join(names.get(d, d) for d in listed[:LIST_MAX])
            more = f"; and {len(listed) - LIST_MAX} more" if len(listed) > LIST_MAX else ""
            lines.append(f"- {label} ({len(listed)}): {shown}{more}.")
    if cov["left_out"]:
        lines.append(f"- {cov['left_out']} contract document(s) were left out: blocked for the Claude app or not filed into the "
                     "library (not named).")  # fmt: skip
    if stopped:
        lines.append(f"- The run stopped early ({stopped}); this is NOT the whole collection.")
    return "\n".join(lines)


def answer(question: str, *, allowed_document_ids: frozenset[str], key: str = "", provider=None, cancel=None,
           on_fallback=None, tell_step=None, clock=time.monotonic) -> dict | None:  # fmt: skip
    """The sweep's answer, or None to leave the turn to the ordinary path (switch off, app not ready or busy, no contract document the
    person may read, or no batch answered). `on_fallback(words, skip_app)` says why, as `chat_agentic.answer` does."""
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
            provider = claude_host.HostProvider(claude_host.CHAT, step=chat_agentic.STEP)
        turn = chat_stream.current()
        cancel = cancel if cancel is not None else (turn.cancel if turn is not None else None)
        step = tell_step or (lambda words: turn.emit("step", {"label": words, "count": None, "done": False}) if turn is not None else None)
        batches = p["batches"]
        question_b = _batch_question(question)
        passages: list[dict] = []
        claims: list[dict] = []
        sections: list[str] = []
        dropped: list[dict] = []
        removed = 0
        verified = total = 0
        seen: set[str] = set()  # documents whose text a search or a read brought back (kept for the stored context)
        cited: set[str] = set()
        context: set[str] = set()
        investigated: list[str] = []
        nothing_docs: set[str] = set()
        done = 0
        requests = pictures = 0
        stopped: str | None = None
        for i, ids in enumerate(batches, start=1):
            if cancel is not None and cancel.is_set():
                stopped = "you pressed Stop"
                break
            if (clock() - started) / 60 >= TOTAL_MINUTES:
                stopped = f"the {TOTAL_MINUTES}-minute limit of one answer was used"
                break
            step(f"Contract documents: batch {i} of {len(batches)}")
            b = _batch(i, ids, question_b, key or f"chat-{started}", provider, cancel, BATCH_MINUTES)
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
                continue  # this batch gave no answer: its documents are counted as not reached, the next batch goes on
            done += 1
            investigated += ids
            if b["status"] == "nothing":
                nothing_docs |= set(ids)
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
        if not done:
            return None
        not_reached = [d for d in p["investigable"] if d not in set(investigated)]
        cov = {
            "total": p["total"], "investigated": len(investigated), "nothing_found": len(nothing_docs),
            "cited": len(cited), "batches": len(batches), "batches_done": done, "pages_with_text": p["pages_with_text"],
            "not_ready": len(p["not_ready"]), "left_out": p["left_out"], "no_text": len(p["no_text"]),
            "not_reached": len(not_reached), "not_ready_names": [r[0] for r in p["not_ready"]],
            "no_text_names": list(p["no_text"]), "not_reached_names": not_reached,
        }  # fmt: skip
        names.update({r[0]: r[1] for r in p["not_ready"]})
        for d in not_reached:
            names.setdefault(d, d)
        cov["balanced"] = balanced(cov)
        if not cov["balanced"]:  # a count that does not add up is never shown as one
            log.warning("contract sweep: coverage counts do not add up")
        body = "\n\n".join(sections) if sections else "No contract document of those investigated holds a point that answers this question."
        text = (_coverage_text(cov, names, stopped) if cov["balanced"] else "Coverage could not be counted.") + "\n\n" + body
        notices = [f"Investigated with the Claude app: {requests} question(s) to the app, no cost, in {done} batch(es); every quote "
                   "checked against its page by code; the findings of each batch are put together by code, not rewritten by an AI."]  # fmt: skip
        if stopped:
            notices.append(f"This answer is partial: it stopped early ({stopped}). {cov['investigated']} of {cov['total']} contract documents were investigated.")  # fmt: skip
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
        listed = set(cov["not_ready_names"]) | set(cov["no_text_names"]) | set(cov["not_reached_names"])
        ctx = sorted(set(context) | set(investigated) | listed)  # a revoked grant withholds the stored answer, whatever it names
        for k in ("not_ready_names", "no_text_names", "not_reached_names"):
            out["contract_coverage"].pop(k, None)  # counts only are stored
        if ctx:
            out["context_document_ids"] = ctx
        return out
    finally:
        chat_agentic.SLOTS.release()


def used_line(cov: dict) -> str:
    """The grey line above the answer: counts and their boundary, never "your submittal"."""
    line = f"Investigated {cov['investigated']} of {cov['total']} contract documents you may read · {cov['cited']} cited"
    if cov["investigated"] < cov["total"]:
        line += " · not the whole collection"
    return line + " · Claude"


__all__ = ["asks", "plan", "balanced", "answer", "used_line", "enabled"]
