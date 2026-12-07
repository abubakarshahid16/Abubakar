"""W19 P4: the SECTION READER of the whole-contract investigation (trace-A causes A1 and A2: a 1,586-page schedule was given 38 pages,
and a document with one passage was called "investigated").

The whole-contract sweep (`chat_contracts`) searched; nothing made it READ a long document. Now, before its batches, CODE walks every
contract document the person may read in page WINDOWS of about `WINDOW_CHARS` characters of new text (never more than one request
holds: `agentic_rag.ROUND_CHARS`), and asks for ONE structured note per window: obligations, deadlines and milestones (with clause and
page), responsibilities, approvals, commercial terms, dependencies and cross-references, contradictions noticed, unreadable parts.

  * every window covers whole pages; the windows of a document cover every page WITH TEXT exactly once (`windows`); a page longer than
    a window is given cut, with a visible mark, and counted as read in part, never as read through; a page with no text is counted
    unreadable, never read;
  * several whole small documents may share one request (at most `PACK_DOCS`, within the same size); their notes are stored per
    document;
  * every quotation of a note is checked by code on its page (`model_evidence.claim_quote_verified`, the check every chat quote
    passes): found on the cited page, "verified"; found on another page of the same window, "verified, page corrected by code"; not
    found, kept and labelled "quote not found on the page", never silently cut and never used as a fact;
  * notes are STORED per document version (`contract_reading_notes`: document id + the sha256 of its pages' text + the reading plan) as
    soon as each window is answered, so a stopped or failed run keeps what it read and the next run reads only what is missing
    (resumable); a document whose pages change gets a new hash, its old notes are marked stale (kept, never deleted) and not used;
  * notes are given back only while the person may still read the document (`notes_for` re-checks the grant at reuse); they hold
    document excerpts: local database only, never a log line, never GitHub;
  * THE GATES, exactly as for the sweep's batch requests: every window's request is sent inside `claude_approved.carrying` (the
    documents it carries) and, on the connected Claude app, `claude_app_lane.chat_documents` (consent for exactly those documents);
    the provider asks the send gate (`claude_approved.refusal`, the block list first) before anything is written. The grant is asked
    again before every window (`allowed_now`). Lanes: "app" (the connected Claude app, USD 0), "local" (the local model, nothing
    leaves the machine, no app consent). The Claude API is NOT a lane of this reader (it keeps every older limit): asked for it, the
    reader sends nothing and says so;
  * ONE window at a time in the whole app (`_READING`; the one-heavy-job rule), Stop is honoured between windows and while a window is
    waited for, a review step waiting for the app pauses the reading, and the time of every window is stored.
The way back is CONTRACT_SECTION_READER_ENABLED=false (then the sweep searches as before). Nothing here logs document text: a log line
names an exception's type.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import threading
import time

from .db import connect

log = logging.getLogger(__name__)

STEP = "contract_section_reader"
PROMPT_VERSION = "contract-section-reader-v1"
TABLE = "contract_reading_notes"
#: Characters of NEW document text one window holds (the instructions and labels come on top; the whole stays under ROUND_CHARS).
WINDOW_CHARS = 100_000
#: Whole small documents one request may carry together (each keeps its own note).
PACK_DOCS = 8
#: Minutes one sweep may spend reading; what is not read now is read by the next question (the notes are kept).
READ_MINUTES = 60
#: Windows in a row whose note could not be read before the reading stops for this run (two similar failures: stop, not loop).
FAILURES_IN_A_ROW = 2
#: The kinds of point a note holds.
KINDS = ("obligation", "deadline", "responsibility", "approval", "commercial", "dependency", "contradiction", "unreadable")
NOTE_CHARS = 600
QUOTE_CHARS = 600
#: The most points kept of one window's note (a longer note is cut, and the cut is counted).
ITEMS_PER_WINDOW = 120
CUT_MARK = " [cut here: this page is longer than one reading part; the rest of it was not read]"

UNVERIFIED = "quote not found on the page"
#: A packed request whose answer named no point of one of its documents: that document is NOT counted read; it is read again,
#: alone, by the next reading (alone, an empty note is a real answer).
NO_POINTS = "the note named no point of this document (read again alone)"
PAGE_CORRECTED = "page corrected by code"

#: One reading at a time in the whole app.
_READING = threading.Lock()

SYSTEM = """You read part of a contract document for an engineer, page by page, and write a structured note of it. Read EVERY page
given. For each point, copy the exact words of the page that state it (word for word, at least three words) and give the page number
printed in the '--- page N ---' line above those words, and the clause or section number when the page shows one. Kinds of point:
obligation (who shall do what), deadline (a date, a duration or a milestone), responsibility, approval (who approves, reviews or
accepts what), commercial (price, payment, penalty, liquidated damages, bond, insurance, warranty), dependency (a reference to another
document, schedule, clause or standard), contradiction (two statements of these pages that disagree; quote one of them), unreadable (a
page or table you could not read; quote may be empty). Never invent a quote, a page or a clause; never summarise what is not on these
pages; never judge compliance."""

SCHEMA = {
    "type": "object",
    "required": ["points"],
    "properties": {
        "points": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["kind", "document", "page", "quote", "note"],
                "properties": {
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "document": {"type": "string"},
                    "page": {"type": "integer"},
                    "clause": {"type": "string"},
                    "quote": {"type": "string"},
                    "note": {"type": "string"},
                    "party": {"type": "string"},
                    "when": {"type": "string"},
                },
            },
        }
    },
}

CREATE = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    document_id   TEXT NOT NULL,
    content_hash  TEXT NOT NULL,
    plan_key      TEXT NOT NULL,
    window_index  INTEGER NOT NULL,
    window_count  INTEGER NOT NULL,
    page_from     INTEGER NOT NULL,
    page_to       INTEGER NOT NULL,
    pages_json    TEXT NOT NULL,
    cut_pages_json TEXT NOT NULL DEFAULT '[]',
    state         TEXT NOT NULL CHECK(state IN ('done', 'failed')),
    why           TEXT,
    items_json    TEXT NOT NULL DEFAULT '[]',
    verified      INTEGER NOT NULL DEFAULT 0,
    unverified    INTEGER NOT NULL DEFAULT 0,
    lane          TEXT NOT NULL,
    seconds       REAL,
    stale         INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    PRIMARY KEY (document_id, content_hash, plan_key, window_index)
)"""


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "contract_section_reader_enabled", True))


def create_table(conn) -> None:
    conn.execute(CREATE)


def plan_key(window_chars: int = WINDOW_CHARS) -> str:
    return f"{PROMPT_VERSION}|{int(window_chars)}"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ------------------------------------------------------------------ the windows (code, never the model)


def _pages(conn, document_id: str) -> list[tuple[int, str]]:
    return [(int(r[0]), r[1] or "") for r in conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no",
                                                          (document_id,))]  # fmt: skip


def content_hash(pages: list[tuple[int, str]]) -> str:
    h = hashlib.sha256()
    for no, text in pages:
        h.update(f"{no}\x00{text}\x01".encode())
    return h.hexdigest()


def windows(pages: list[tuple[int, str]], window_chars: int = WINDOW_CHARS) -> list[dict]:
    """The reading parts of a document: whole pages in page order, each part at most `window_chars` of text; every page with text is
    in exactly one part; a page longer than a part is a part of its own, cut (listed in `cut`)."""
    out: list[dict] = []
    current: list[int] = []
    size = 0
    for no, text in pages:
        n = len(text.strip())
        if not n:
            continue
        if current and size + n > window_chars:
            out.append({"pages": current, "chars": size, "cut": []})
            current, size = [], 0
        if n > window_chars:
            out.append({"pages": [no], "chars": window_chars, "cut": [no]})
            continue
        current.append(no)
        size += n
    if current:
        out.append({"pages": current, "chars": size, "cut": []})
    for i, w in enumerate(out):
        w["index"] = i
    return out


def _state(conn, document_id: str, window_chars: int = WINDOW_CHARS) -> dict:
    """The document's current version, its parts and the notes stored for them (stale ones of an older version are marked)."""
    create_table(conn)
    pages = _pages(conn, document_id)
    digest = content_hash(pages)
    parts = windows(pages, window_chars)
    key = plan_key(window_chars)
    conn.execute(f"UPDATE {TABLE} SET stale = 1, updated_at = ? WHERE document_id = ? AND content_hash <> ? AND stale = 0",
                 (_now(), document_id, digest))  # fmt: skip
    rows = {int(r["window_index"]): r for r in conn.execute(
        f"SELECT * FROM {TABLE} WHERE document_id = ? AND content_hash = ? AND plan_key = ?", (document_id, digest, key))}  # fmt: skip
    return {"pages": pages, "hash": digest, "windows": parts, "rows": rows, "key": key}


def status(conn, document_id: str, window_chars: int = WINDOW_CHARS) -> dict:
    """Counts of one document's reading (the caller has checked the person may read it): parts, parts read, failed; pages with text,
    pages read through (every page of a part read, not cut), pages read in part (cut), pages without text."""
    st = _state(conn, document_id, window_chars)
    done = [w for w in st["windows"] if (r := st["rows"].get(w["index"])) is not None and r["state"] == "done"]
    failed = [w for w in st["windows"] if (r := st["rows"].get(w["index"])) is not None and r["state"] == "failed"]
    return {
        "windows": len(st["windows"]),
        "windows_done": len(done),
        "windows_failed": len(failed),
        "pages_with_text": sum(1 for _no, t in st["pages"] if t.strip()),
        "pages_no_text": sum(1 for _no, t in st["pages"] if not t.strip()),
        "pages_read_through": sum(len([p for p in w["pages"] if p not in w["cut"]]) for w in done),
        "pages_cut": sum(len(w["cut"]) for w in done),
        "read_pages": sorted(p for w in done for p in w["pages"]),
        "seconds": round(sum(float(st["rows"][w["index"]]["seconds"] or 0) for w in done), 1),
    }


def notes_for(conn, document_id: str, *, allowed) -> list[dict] | None:
    """The stored note points of the document's CURRENT version, or None when the person may not read it now (re-checked at every
    reuse). Each point: kind, page, clause, quote, note, verified, label."""
    if str(document_id) not in {str(d) for d in (allowed or ())}:
        return None
    st = _state(conn, document_id)
    items: list[dict] = []
    for w in st["windows"]:
        r = st["rows"].get(w["index"])
        if r is None or r["state"] != "done":
            continue
        for it in json.loads(r["items_json"] or "[]"):
            items.append({**it, "window": w["index"]})
    return items


# ------------------------------------------------------------------ one window's note, checked by code


def _cut(text, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit].rstrip() + " [cut]"


def parse(text: str) -> list[dict] | None:
    """The points of the app's answer, or None when it is no note at all."""
    raw = (text or "").strip()
    value = None
    for candidate in (raw, raw[raw.find("{") : raw.rfind("}") + 1] if "{" in raw else ""):
        if not candidate:
            continue
        try:
            value = json.loads(candidate)
            break
        except ValueError:
            continue
    if isinstance(value, dict) and isinstance(value.get("text"), str):  # the app wrapped the note as its text
        return parse(value["text"])
    if not isinstance(value, dict) or not isinstance(value.get("points"), list):
        return None
    return [p for p in value["points"] if isinstance(p, dict)]


def check(points: list[dict], page_texts: dict[int, str]) -> list[dict]:
    """Every quote checked by code on its page; a point is never dropped for a failed check, it is labelled."""
    from .model_evidence import claim_quote_verified

    out = []
    for p in points[:ITEMS_PER_WINDOW]:
        kind = str(p.get("kind") or "").strip().lower()
        kind = kind if kind in KINDS else "obligation"
        try:
            page = int(p.get("page"))
        except (TypeError, ValueError):
            page = None
        quote = _cut(p.get("quote"), QUOTE_CHARS)
        item = {"kind": kind, "page": page, "clause": _cut(p.get("clause"), 40) or None, "quote": quote,
                "note": _cut(p.get("note"), NOTE_CHARS), "party": _cut(p.get("party"), 80) or None,
                "when": _cut(p.get("when"), 120) or None, "verified": False, "label": UNVERIFIED}  # fmt: skip
        if kind == "unreadable" and not quote:
            item["label"] = "the reader could not read this part"
        elif quote and page in page_texts and claim_quote_verified(quote, page_texts[page]):
            item.update(verified=True, label="verified")
        elif quote:
            other = next((n for n, t in page_texts.items() if n != page and claim_quote_verified(quote, t)), None)
            if other is not None:
                item.update(page=other, verified=True, label=PAGE_CORRECTED)
        out.append(item)
    return out


# ------------------------------------------------------------------ reading


def _lane_refusal(provider, lane: str) -> str | None:
    """Why this provider may not be used by the reader (None: it may). The Claude API is never a lane of this reader."""
    from . import agentic_rag
    from . import reasoning_provider as rp

    if lane == "app":
        if isinstance(provider, rp.ClaudeProvider) and not agentic_rag.app_lane(provider):
            return "the Claude API is not used by the section reader"
        return None
    if lane == "local":
        return None if getattr(provider, "name", None) == rp.OLLAMA else "a local reading needs the local model"
    return "the Claude API is not used by the section reader"


@contextlib.contextmanager
def _declared(carried: frozenset[str], lane: str):
    from . import claude_app_lane, claude_approved

    with contextlib.ExitStack() as stack:
        stack.enter_context(claude_approved.carrying(carried))
        if lane == "app":
            stack.enter_context(claude_app_lane.chat_documents(carried))
        yield


def _request_text(group: list[dict]) -> str:
    parts = ["Write the note of the pages below. Each document is named D1, D2 ...: give that name as 'document' in every point."]
    for n, g in enumerate(group, start=1):
        w = g["window"]
        span = f"page {w['pages'][0]}" if len(w["pages"]) == 1 else f"pages {w['pages'][0]}-{w['pages'][-1]}"
        parts.append(f"=== DOCUMENT D{n}: {g['label']} (document {g['document_id']}); reading part {w['index'] + 1} of {g['count']}, "
                     f"{span} ===")  # fmt: skip
        for no in w["pages"]:
            text = g["texts"][no].strip()
            if no in w["cut"]:
                text = text[: w["chars"]].rstrip() + CUT_MARK
            parts.append(f"--- page {no} ---\n{text}")
    return "\n\n".join(parts)


def _store(conn, g: dict, *, state: str, why: str | None, items: list[dict], lane: str, seconds: float) -> None:
    w = g["window"]
    conn.execute(
        f"INSERT OR REPLACE INTO {TABLE}(document_id,content_hash,plan_key,window_index,window_count,page_from,page_to,pages_json,"
        "cut_pages_json,state,why,items_json,verified,unverified,lane,seconds,stale,created_at,updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)",
        (g["document_id"], g["hash"], g["key"], w["index"], g["count"], w["pages"][0], w["pages"][-1], json.dumps(w["pages"]),
         json.dumps(w["cut"]), state, why, json.dumps(items, ensure_ascii=False), sum(1 for i in items if i["verified"]),
         sum(1 for i in items if not i["verified"]), lane, round(seconds, 2), _now(), _now()),
    )  # fmt: skip


def _missing(conn, document_ids: list[str], window_chars: int) -> tuple[list[dict], dict[str, str]]:
    """Every part not yet read (never read, or failed before), in document order. Labels by document."""
    from . import chat_agentic

    todo: list[dict] = []
    labels: dict[str, str] = {}
    for d in document_ids:
        st = _state(conn, d, window_chars)  # the page text is held only while this document is planned, never for the whole reading
        labels[d] = chat_agentic._shown_name(conn, d) or d
        for w in st["windows"]:
            r = st["rows"].get(w["index"])
            if r is None or r["state"] != "done":
                todo.append({"document_id": d, "window": w, "count": len(st["windows"]), "hash": st["hash"], "key": st["key"],
                             "label": labels[d], "alone": r is not None and r["why"] == NO_POINTS})  # fmt: skip
        del st
    return todo, labels


def _load(conn, g: dict) -> None:
    """The text of ONE part's pages, loaded just before its request (and dropped after it). A page changed since the part was planned
    is read as it is now; its note is stored under the planned version's hash, which no longer matches, so it is never reused."""
    pages = g["window"]["pages"]
    marks = ",".join("?" * len(pages))
    got = {int(r[0]): r[1] or "" for r in conn.execute(
        f"SELECT page_no, text FROM pages WHERE document_id = ? AND page_no IN ({marks})", (g["document_id"], *pages))}  # fmt: skip
    g["texts"] = {no: got.get(no, "") for no in pages}


def _groups(todo: list[dict], window_chars: int) -> list[list[dict]]:
    """One request per part; whole small documents (one part) may share a request, within one part's size."""
    out: list[list[dict]] = []
    for g in todo:
        last = out[-1] if out else None
        if (last is not None and g["count"] == 1 and not g["alone"] and all(x["count"] == 1 and not x["alone"] for x in last)
                and len(last) < PACK_DOCS
                and sum(x["window"]["chars"] for x in last) + g["window"]["chars"] <= window_chars):  # fmt: skip
            last.append(g)
        else:
            out.append([g])
    return out


def read(document_ids, *, provider, lane: str = "app", allowed_now=None, cancel=None, progress=None, minutes: float = READ_MINUTES,
         busy=None, clock=time.monotonic, window_chars: int = WINDOW_CHARS) -> dict:  # fmt: skip
    """Read every part not yet read of these documents (in this order), one request at a time, storing each note as soon as it is
    answered. Never raises. The summary: requests, parts read now, parts failed now, parts already read (reused), withdrawn documents
    (counted, never named), seconds, and why it stopped early (None: everything missing was read)."""
    from . import agentic_rag
    from . import reasoning_provider as rp

    out = {"requests": 0, "read": 0, "failed": 0, "reused": 0, "withdrawn": 0, "refused": 0, "seconds": 0.0, "stopped": None,
           "lane": lane}  # fmt: skip
    ids = [str(d) for d in document_ids]
    refusal = _lane_refusal(provider, lane)
    if refusal:
        out["stopped"] = refusal
        return out
    if not _READING.acquire(blocking=False):
        out["stopped"] = "another reading is running (one at a time)"
        return out
    began = clock()
    try:
        with connect() as conn:
            todo, _labels = _missing(conn, ids, window_chars)
            out["reused"] = sum(status(conn, d, window_chars)["windows_done"] for d in ids)
        groups = _groups(todo, window_chars)
        withdrawn: set[str] = set()
        in_a_row = 0
        per_doc_total = {g["document_id"]: g["count"] for g in todo}
        doc_order = list(dict.fromkeys(g["document_id"] for g in todo))
        for k, group in enumerate(groups, start=1):
            if cancel is not None and cancel.is_set():
                out["stopped"] = "you pressed Stop"
                break
            if (clock() - began) / 60 >= minutes:
                out["stopped"] = f"the {minutes:g}-minute reading time of one answer was used; the next question reads on"
                break
            if busy is not None and busy():
                out["stopped"] = "a review step needed the Claude app; the next question reads on"
                break
            if allowed_now is not None:  # the grant again, before EVERY request
                still = {str(d) for d in allowed_now()}
                gone = {g["document_id"] for g in group if g["document_id"] not in still}
                withdrawn |= gone
                group = [g for g in group if g["document_id"] not in gone]
                if not group:
                    continue
            first = group[0]
            if progress is not None:
                n_doc = doc_order.index(first["document_id"]) + 1
                progress(f"Reading contract documents part by part: document {n_doc} of {len(doc_order)}, part "
                         f"{first['window']['index'] + 1} of {per_doc_total[first['document_id']]} (request {k} of {len(groups)})")  # fmt: skip
            carried = frozenset(g["document_id"] for g in group)
            with connect() as conn:
                for g in group:
                    _load(conn, g)
            packet = rp.Packet(prompt=_request_text(group), system=SYSTEM, num_ctx=200_000 if lane == "app" else 32_768,
                               num_predict=8000, temperature=0.0, json_schema=SCHEMA, step=STEP, prompt_version=PROMPT_VERSION)  # fmt: skip
            t0 = clock()
            why, response = None, None
            out["requests"] += 1
            try:
                with _declared(carried, lane):
                    response = provider.reason(packet, cancel=cancel)
            except Exception as exc:  # noqa: BLE001 - a part that fails is stored as failed and read again next time
                log.info("section reader: one part not read (%s)", type(exc).__name__)
                why = agentic_rag.why(exc)
                if type(exc).__name__ == "DocumentNotApproved":
                    out["refused"] += 1
            seconds = clock() - t0
            if response is not None and getattr(response, "finish_reason", "") == "cancelled":
                # the request was sent (counted); its part stays unread and is read by the next question
                out["stopped"] = "you pressed Stop"
                break
            points = parse(str(getattr(response, "text", "") or "")) if response is not None else None
            if response is not None and points is None:
                why = "the note could not be read"
            with connect() as conn:
                create_table(conn)
                stored_done = 0
                for n, g in enumerate(group, start=1):
                    if why:
                        _store(conn, g, state="failed", why=why, items=[], lane=lane, seconds=seconds)
                        continue
                    mine = [p for p in points or () if str(p.get("document") or "D1").strip().upper() in (f"D{n}", str(n))
                            or (len(group) == 1)]  # fmt: skip
                    if len(group) > 1 and not mine:  # a packed answer that named nothing of this document: never counted read
                        _store(conn, g, state="failed", why=NO_POINTS, items=[], lane=lane, seconds=seconds)
                        out["unlabelled"] = out.get("unlabelled", 0) + 1
                        continue
                    texts = {no: (g["texts"][no][: g["window"]["chars"]] if no in g["window"]["cut"] else g["texts"][no])
                             for no in g["window"]["pages"]}  # fmt: skip
                    _store(conn, g, state="done", why=None, items=check(mine, texts), lane=lane, seconds=seconds)
                    stored_done += 1
            for g in group:
                g.pop("texts", None)  # the part's text is not kept after its request
            if why:
                out["failed"] += len(group)
                in_a_row += 1
                if why.startswith("the Claude app") or in_a_row >= FAILURES_IN_A_ROW:
                    out["stopped"] = f"a part could not be read ({why}); the next question reads on"
                    break
            else:
                out["read"] += stored_done
                out["failed"] += len(group) - stored_done
                in_a_row = 0
        out["withdrawn"] = len(withdrawn)
    except Exception as exc:  # noqa: BLE001 - the reading is a first step: the sweep goes on with what is stored
        log.info("section reader: reading stopped (%s)", type(exc).__name__)
        out["stopped"] = out["stopped"] or "the reading failed"
    finally:
        out["seconds"] = round(clock() - began, 1)
        _READING.release()
    return out


# ------------------------------------------------------------------ what the sweep hands the app


_WORDS = {"obligation": "obligation", "deadline": "deadline or milestone", "responsibility": "responsibility", "approval": "approval",
          "commercial": "commercial term", "dependency": "dependency or cross-reference", "contradiction": "contradiction noticed",
          "unreadable": "unreadable part"}  # fmt: skip


def note_line(item: dict, ref: str | None) -> str:
    """One point of a note as the app is shown it: a verified quote carries its source number; an unverified one says so and has none."""
    where = f"p. {item['page']}" if item.get("page") else "page not given"
    clause = f", clause {item['clause']}" if item.get("clause") else ""
    extra = "".join(f"; {k}: {item[k]}" for k in ("party", "when") if item.get(k))
    head = f"- {_WORDS.get(item['kind'], item['kind'])} ({where}{clause}{extra}): {item['note']}"
    if item.get("verified") and ref:
        corrected = " (page corrected by code)" if item.get("label") == PAGE_CORRECTED else ""
        return f'{head} [{ref} "{item["quote"]}"]{corrected}'
    if item.get("quote"):
        return f"{head} (the reader's quote was NOT found on the page by code: do not quote it or state it as a fact)"
    return head


__all__ = ["check", "content_hash", "create_table", "enabled", "note_line", "notes_for", "parse", "read", "status", "windows"]
