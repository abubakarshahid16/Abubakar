"""LIBRARY CLASSIFICATION BACKFILL: subjects, kind, equipment type, tags, discipline and standard family for documents already held,
through the app's own classification paths (owner, 16 Dec 2026; read-only check of the live library the same day).

WHY THE TABLES STAYED EMPTY (the root cause, found in code): the subject vocabulary (`subjects`) has ONE writer,
`scripts/import_register.py`, which reads the client's deliverables register; with no register imported, `register_revision()` is
None, `classification.match_subjects` returns nothing for every document, and `write_suggestion` writes no `document_subjects` row.
Nothing was switched off and nothing failed: no subject could ever be named. Beside it: `standards_inventory.backfill_cover_metadata`
(standard number and family) ran only from a one-off script; the equipment-type and title-block readers run only for a contractor
submittal; and documents ingested before the kind router existed were never routed (`doc_router.route_unrouted` is an admin button).

WHAT THIS DOES, ONE DOCUMENT AT A TIME (resumable: a pass row per document and version, `library_classify_passes`):
  1. CODE FIRST, nothing sent. A document with no classification row gets the upload's own suggestion (`classification.suggest`).
     A company standard gets its cover number and family from its own cover page (`standards_inventory.backfill_cover_metadata`,
     page and quote kept), ONLY when that number is the paper's own (the same number stands in its file name: `own_cover_number`);
     a cover that only cites another standard leaves both empty. The standard family is NEVER taken from the AI: it decides which
     standards a Claude lane may carry.
  2. THE ONE REASONING STEP (`STEP`), ON THE CLAUDE APP ONLY (owner rule of 16 Dec 2026: Claude-only reasoning; never the local model,
     never the Claude API): `claude_host.HostProvider` (feature REASONING), whose own send gate (`claude_approved.refusal` inside a
     request to the app) is asked before the request is written and again after any wait for the app. Before anything is handed over
     code checks the document is in the library and READY (`drawing_pictures.not_eligible`), that someone may open it
     (`drawing_pictures.who`) and writes the consent record (ids only). The app reads the file name and the first pages and answers
     ONE JSON object: the kind (from the closed list), the subjects (systems or facilities the paper is about), the main equipment
     type with the phrase that names it, the equipment tags and the discipline as printed.
  3. CODE CHECKS EVERY ANSWER before a write: a kind outside the closed list, an equipment type outside the equipment vocabulary, and
     any subject, tag, equipment phrase or discipline that is not found word for word in the text that was read, are dropped.
  4. WRITES ONLY EMPTY FIELDS of the classification tables: a field a person confirmed, or any value already stored, is never
     replaced; a confirmed or already routed kind is never touched (an existing `needs_engineer` row stays for an engineer); a
     contractor submittal's equipment type stays with its own reader. An AI kind is stored as a SUGGESTION marked a guess
     (`doc_router.Routing.by`), which decides nothing until an engineer confirms it. AI-named subjects are stored in the subject
     vocabulary under `classification.AI_SUBJECTS_REVISION`. Nothing is deleted; no review record is read or written.

When the app is not connected the pass stops and says so; the next run goes on from the next document. When the app gives no usable
answer (not JSON, the wrong shape) the document is recorded as not read (labelled, tried again by a later run), never as "nothing
found". When the send gate refuses the document, only the code steps run (the kind by the code router, `doc_router.route_document`).

CLASSIFICATION IS NOT ACCESS CONTROL (rule 5): nothing here changes who may read a document. Logs hold ids, counts and field names
only, never document text.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from datetime import UTC, datetime

from .db import connect

log = logging.getLogger(__name__)

STEP = "library-classify"
PROMPT_VERSION = "lc1"
#: The pass record's version: a later version reads every document again (only empty fields are ever filled).
VERSION = "library-classify-v1"
#: Who suggested a value (document_subjects.suggested_by, the kind's evidence `by`).
BY = "claude_app"
SUGGESTED_BY = f"{BY}:{STEP}"
#: Pages read, and the most characters of them handed over.
PAGES = 3
TEXT_CAP = 12_000
NUM_PREDICT = 1200
MAX_SUBJECTS = 6
MAX_TAGS = 20
#: A failed reading is asked again by a run after this many seconds.
RETRY_AFTER_SECONDS = 3600

DONE, REFUSED, NOT_ELIGIBLE, NOT_READ = "done", "refused", "not_eligible", "not_read"
WHY_CONSENT = "library classification backfill (subjects, kind, equipment, tags, discipline)"

SCHEMA = {
    "type": "object",
    "required": ["document_kind", "subjects", "equipment_type", "equipment_phrase", "equipment_tags", "discipline"],
    "properties": {
        "document_kind": {"type": ["string", "null"]},
        "subjects": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "type"],
                "properties": {"name": {"type": "string"}, "type": {"type": "string", "enum": ["system", "facility"]}},
            },
        },
        "equipment_type": {"type": ["string", "null"]},
        "equipment_phrase": {"type": ["string", "null"]},
        "equipment_tags": {"type": "array", "items": {"type": "string"}},
        "discipline": {"type": ["string", "null"]},
    },
}

SYSTEM = (
    "You classify one engineering document held in a project library, from its file name and its first pages. Answer from the "
    "text given only; never guess. Leave a field null (or an empty list) when the text does not say it.\n"
    "- document_kind: one of the allowed kinds listed below, or null when none clearly fits.\n"
    "- subjects: up to 6 systems or facilities the document is about (type 'system' for a process or utility system, "
    "'facility' for a plant, unit, area or building), each name copied exactly as the text writes it.\n"
    "- equipment_type: the ONE main equipment type the document is about, from the equipment types listed below, or null.\n"
    "- equipment_phrase: the words of the text that name that equipment, copied exactly, or null.\n"
    "- equipment_tags: equipment tag numbers the document is about, each copied exactly as written (at most 20).\n"
    "- discipline: the discipline or committee the document states for itself, copied exactly as printed, or null."
)


class AppAway(Exception):
    """The Claude app is not connected (or its lane is switched off): the pass stops here; a later run goes on."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# ------------------------------------------------------------------ the pass record (resumable; ids, states and field names only)


def ensure_schema(conn=None) -> None:
    conn = conn or connect()
    with conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS library_classify_passes (
                document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
                version TEXT NOT NULL, state TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
                filled TEXT NOT NULL DEFAULT '[]', at TEXT NOT NULL)"""
        )


def _pass(conn, document_id: str, state: str, reason: str = "", filled: list[str] | None = None) -> None:
    with conn:
        conn.execute(
            "INSERT INTO library_classify_passes (document_id, version, state, reason, filled, at)"
            " SELECT ?, ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM documents WHERE id = ?)"
            " ON CONFLICT(document_id) DO UPDATE SET version = excluded.version, state = excluded.state,"
            " reason = excluded.reason, filled = excluded.filled, at = excluded.at",
            (document_id, VERSION, state, reason[:300], json.dumps(sorted(filled or [])), _now(), document_id),
        )


def pending(conn=None, limit: int = 1) -> list[str]:
    """Answerable documents with no pass of this version (or a reading not read, due again), oldest first."""
    from . import states

    conn = conn or connect()
    ensure_schema(conn)
    cutoff = datetime.fromtimestamp(time.time() - RETRY_AFTER_SECONDS, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    answerable = sorted(states.ANSWERABLE_STATES)
    rows = conn.execute(
        f"SELECT d.id FROM documents d LEFT JOIN library_classify_passes p ON p.document_id = d.id"
        f" WHERE d.status IN ({','.join('?' * len(answerable))})"
        f" AND (p.document_id IS NULL OR p.version != ? OR (p.state = ? AND p.at < ?))"
        f" ORDER BY d.uploaded_at, d.id LIMIT ?",
        (*answerable, VERSION, NOT_READ, cutoff, int(limit)),
    ).fetchall()
    return [r[0] for r in rows]


# ------------------------------------------------------------------ code checks (no regex: whole-word-insensitive containment)


def fold(text: object) -> str:
    """Lower case, every run of white space one space: how a phrase is found in the text that was read."""
    return " ".join(str(text or "").casefold().split())


def found_in(phrase: object, folded_text: str, *, max_len: int = 120) -> str | None:
    """The phrase, trimmed, when it is in the text word for word (case and spacing aside); else None."""
    if not isinstance(phrase, str):
        return None
    value = " ".join(phrase.split())
    if len(value) < 2 or len(value) > max_len:
        return None
    return value if fold(value) in folded_text else None


def _material(conn, document_id: str) -> tuple[str, str, str]:
    """(file name, the text handed over, its folded form): the first PAGES pages from `pages`, at most TEXT_CAP characters."""
    doc = conn.execute("SELECT filename, display_name FROM documents WHERE id = ?", (document_id,)).fetchone()
    name = str((doc["display_name"] if doc is not None and doc["display_name"] else None) or (doc["filename"] if doc else ""))
    pages = conn.execute(
        "SELECT page_no, text FROM pages WHERE document_id = ? AND page_no <= ? ORDER BY page_no", (document_id, PAGES)
    ).fetchall()
    text = "\n\n".join(f"[page {r['page_no']}]\n{r['text'] or ''}" for r in pages)[:TEXT_CAP]
    return name, text, fold(f"{name}\n{text}")


def allowed_kinds() -> list[str]:
    from . import doc_router

    return [k["id"] for k in doc_router.kinds()]


def _equipment_types() -> list[str]:
    from . import subject_scope

    vocab = subject_scope.vocabulary()
    return sorted(t for t, kind in vocab.kind.items() if kind == subject_scope.EQUIPMENT)


def checked(answer: dict, folded_text: str) -> dict:
    """Only what code can stand behind: a kind of the closed list; subjects, tags, the equipment phrase and the discipline found word
    for word in the text read; ONE equipment type of the vocabulary that the found phrase names. Anything else is dropped."""
    from . import subject_scope

    out: dict = {"kind": None, "subjects": [], "equipment_type": None, "equipment_phrase": None, "tags": [], "discipline": None}
    kind = answer.get("document_kind")
    if isinstance(kind, str) and kind.strip() in allowed_kinds():
        out["kind"] = kind.strip()
    seen: set[str] = set()
    for item in answer.get("subjects") or []:
        if not isinstance(item, dict) or item.get("type") not in ("system", "facility"):
            continue
        name = found_in(item.get("name"), folded_text, max_len=80)
        if name and fold(name) not in seen and len(out["subjects"]) < MAX_SUBJECTS:
            seen.add(fold(name))
            out["subjects"].append({"name": name, "type": item["type"]})
    phrase = found_in(answer.get("equipment_phrase"), folded_text)
    named = answer.get("equipment_type")
    if phrase and isinstance(named, str):
        vocab = subject_scope.vocabulary()
        wanted = vocab.equipment_in(named)
        in_phrase = vocab.equipment_in(phrase)
        if len(wanted) == 1 and wanted <= in_phrase:
            out["equipment_type"] = next(iter(wanted)).title()
            out["equipment_phrase"] = phrase
    tags: list[str] = []
    for tag in answer.get("equipment_tags") or []:
        value = found_in(tag, folded_text, max_len=40)
        if value and value not in tags and len(tags) < MAX_TAGS:
            tags.append(value)
    out["tags"] = tags
    out["discipline"] = found_in(answer.get("discipline"), folded_text, max_len=100)
    return out


# ------------------------------------------------------------------ the AI step


def _prompt(name: str, text: str) -> str:
    return (
        f"Allowed kinds: {', '.join(allowed_kinds())}.\n"
        f"Equipment types: {', '.join(_equipment_types())}.\n\n"
        f"File name: {name}\n\nFirst pages:\n{text}"
    )


def ask(provider, document_id: str, name: str, text: str, stop=None) -> dict | None:
    """ONE request to the connected Claude app, carrying this document only. The parsed object, or None when the answer is not a
    reading (labelled by the caller). Raises AppAway when the app is not there; the send gate's refusal propagates."""
    from . import claude_app_lane, claude_approved, claude_host
    from .reasoning_provider import Packet

    packet = Packet(prompt=_prompt(name, text), system=SYSTEM, num_ctx=8192, num_predict=NUM_PREDICT, temperature=0.0,
                    json_schema=SCHEMA, step=STEP, prompt_version=PROMPT_VERSION)  # fmt: skip
    cancel = threading.Event() if stop is None else stop
    try:
        with claude_approved.carrying([document_id]), claude_app_lane.library_documents([document_id]):
            response = provider.reason(packet, cancel=cancel)
    except claude_host.HostRefused as exc:
        raise AppAway(str(exc)[:200]) from None
    if response.finish_reason == "cancelled":
        raise AppAway("stopped")
    if response.truncated or response.schema_errors:
        return None
    try:
        value = json.loads(response.text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def provider():
    """The connected Claude app, as a background reasoning request (it waits while the app is away; a Stop ends the wait)."""
    from . import claude_host

    return claude_host.HostProvider(claude_host.REASONING, step=STEP, interactive=False)


# ------------------------------------------------------------------ writes (classification tables only; empty fields only)


def _subject_id(name: str) -> str:
    return "subj_ai_" + hashlib.sha256(fold(name).encode("utf-8")).hexdigest()[:16]


def _write(conn, document_id: str, role: str | None, got: dict, *, kind_routed: bool) -> list[str]:
    """Write what `checked` kept into EMPTY fields of an unconfirmed row. Returns the field names written."""
    from . import classification, disciplines, doc_router

    filled: list[str] = []
    with conn:
        row = conn.execute(
            "SELECT confirmed_by, equipment_type, equipment_tags, discipline FROM document_classification WHERE document_id = ?",
            (document_id,),
        ).fetchone()
        open_row = row is not None and row["confirmed_by"] is None
        if open_row and got["equipment_type"] and not row["equipment_type"] and role != "CONTRACTOR_SUBMITTAL":
            evidence = json.dumps({"quote": got["equipment_phrase"], "method": "claude_app_reading", "step": STEP,
                                   "prompt_version": PROMPT_VERSION, "guess": True, "classifier_version": VERSION,
                                   "classified_at": _now()})  # fmt: skip
            conn.execute(
                "UPDATE document_classification SET equipment_type = ?, equipment_type_evidence = ?"
                " WHERE document_id = ? AND confirmed_by IS NULL AND (equipment_type IS NULL OR equipment_type = '')",
                (got["equipment_type"], evidence, document_id),
            )
            filled.append("equipment_type")
        if open_row and got["tags"] and (not row["equipment_tags"] or row["equipment_tags"] == "[]"):
            conn.execute(
                "UPDATE document_classification SET equipment_tags = ? WHERE document_id = ? AND confirmed_by IS NULL"
                " AND (equipment_tags IS NULL OR equipment_tags = '' OR equipment_tags = '[]')",
                (json.dumps(got["tags"]), document_id),
            )
            filled.append("equipment_tags")
        if open_row and got["discipline"] and not row["discipline"]:
            conn.execute(
                "UPDATE document_classification SET discipline = ?, discipline_canonical = ? WHERE document_id = ?"
                " AND confirmed_by IS NULL AND (discipline IS NULL OR discipline = '')",
                (got["discipline"], disciplines.canonical(got["discipline"]), document_id),
            )
            filled.append("discipline")
        has_subjects = conn.execute("SELECT 1 FROM document_subjects WHERE document_id = ? LIMIT 1", (document_id,)).fetchone()
        if got["subjects"] and has_subjects is None and row is not None:
            for subject in got["subjects"]:
                sid = _subject_id(subject["name"])
                conn.execute(
                    "INSERT OR IGNORE INTO subjects (id, name, kind, register_revision) VALUES (?, ?, ?, ?)",
                    (sid, subject["name"], subject["type"], classification.AI_SUBJECTS_REVISION),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO document_subjects (document_id, subject_id, suggested_by, confirmed_by)"
                    " SELECT ?, id, ?, NULL FROM subjects WHERE id = ?",
                    (document_id, SUGGESTED_BY, sid),
                )
            filled.append("subjects")
        if got["kind"] and not kind_routed and role != "CONTRACT_DOCUMENT":
            routing = doc_router.Routing(
                kind=got["kind"], state=doc_router.STATE_SUGGESTED, by=BY,
                reason="the Claude app read the first pages; a guess until an engineer confirms the kind",
            )  # fmt: skip
            cur = conn.execute(
                "INSERT INTO document_kinds (document_id, kind, state, evidence, router_version, routed_at)"
                " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(document_id) DO NOTHING",
                (document_id, routing.kind, routing.state, routing.as_json(),
                 str(doc_router.vocabulary().get("router_version", "1")), _now()),
            )  # fmt: skip
            if cur.rowcount:
                filled.append("kind")
    return filled


def _code_steps(conn, document_id: str) -> tuple[str | None, list[str]]:
    """Step 1, nothing sent: the upload's own suggestion when there is no classification row; a company standard's cover number and
    family. (role, fields written)."""
    from . import classification, standards_inventory

    filled: list[str] = []
    if conn.execute("SELECT 1 FROM document_classification WHERE document_id = ?", (document_id,)).fetchone() is None:
        name, text, _ = _material(conn, document_id)
        first = text.split("\n\n[page 2]")[0]
        suggestion = classification.suggest(name, first, classification.register_revision())
        classification.write_suggestion(
            document_id, suggestion,
            suggested_by=(classification.SOURCE_REGISTER if suggestion.register_id
                          else classification.SOURCE_PATTERN if not suggestion.is_empty else classification.SOURCE_NONE),
        )  # fmt: skip
        filled.append("classification_row")
    role_row = conn.execute("SELECT document_role FROM document_classification WHERE document_id = ?", (document_id,)).fetchone()
    role = role_row["document_role"] if role_row is not None else None
    if role == "COMPANY_STANDARD" and own_cover_number(conn, document_id):
        result = standards_inventory.backfill_cover_metadata(document_id)
        if result.get("changed"):
            filled.append("standard_number_and_family")
    return role, filled


#: A client standard number in a FILE NAME: family word, one letter, up to four digits (bounded, no overlapping runs).
_NAME_NUMBER = re.compile(r"SAES[-\s_]{0,3}([A-Z])[-\s_]{0,3}(\d{1,4})(?!\d)", re.I)
#: The same number at the very START of a file name: nothing but punctuation or spaces before it.
_NAME_STARTS = re.compile(r"[\W_]{0,8}SAES[-\s_]{0,3}([A-Z])[-\s_]{0,3}(\d{1,4})(?!\d)", re.I)


def _number_keys(text: str) -> set[tuple[str, int]]:
    return {(m.group(1).upper(), int(m.group(2))) for m in _NAME_NUMBER.finditer(str(text or "")[:400])}


def own_cover_number(conn, document_id: str) -> bool:
    """True only when storing the cover reader's number and family CANNOT change what the Claude standards lane decides for this
    book (review A of #2304, two rounds: by construction, not by a better matcher):
      * the file name STARTS with a standard number (nothing but punctuation before it) and holds exactly ONE;
      * the cover reader's number (`standards_inventory.extract_cover_metadata`, the first one on the cover) is that number;
      * its family equals the family the lane already gives from the file name alone (`standards_lane.family_by_name`), so
        `standards_lane.family_of` answers the same before and after the write.
    Anything else: number and family stay empty (counted as a gap on Library health)."""
    from . import standards_inventory, standards_lane

    doc = conn.execute("SELECT filename FROM documents WHERE id = ?", (document_id,)).fetchone()
    if doc is None:
        return False
    filename = str(doc["filename"] or "")[:400]
    at_start = _NAME_STARTS.match(filename)
    names = _number_keys(filename)
    if at_start is None or len(names) != 1:
        return False
    pages = [dict(r) for r in conn.execute(
        "SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,))]
    number = standards_inventory.extract_cover_metadata(pages).document_number
    if number is None or _number_keys(number.value) != names:
        return False
    family = standards_inventory.family_from_identifier(number.value)
    return family == standards_lane.family_by_name(filename)


def _needs_ai(conn, document_id: str, role: str | None) -> bool:
    row = conn.execute(
        "SELECT confirmed_by, equipment_type, equipment_tags, discipline FROM document_classification WHERE document_id = ?",
        (document_id,),
    ).fetchone()
    kind_open = role != "CONTRACT_DOCUMENT" and conn.execute(
        "SELECT 1 FROM document_kinds WHERE document_id = ?", (document_id,)).fetchone() is None
    subjects_open = conn.execute("SELECT 1 FROM document_subjects WHERE document_id = ? LIMIT 1", (document_id,)).fetchone() is None
    fields_open = row is not None and row["confirmed_by"] is None and (
        (not row["equipment_type"] and role != "CONTRACTOR_SUBMITTAL")
        or not row["equipment_tags"] or row["equipment_tags"] == "[]" or not row["discipline"])
    return bool(kind_open or subjects_open or fields_open)


def classify_one(document_id: str, *, user_id: str | None = None, engine=None, stop=None) -> dict:
    """One document, steps 1 to 4 of the module note. Returns {document_id, state, filled}. Raises AppAway (nothing written for this
    document) when the Claude app is not there."""
    from . import claude_host, claude_spend, doc_router, drawing_pictures

    conn = connect()
    ensure_schema(conn)
    why_not = drawing_pictures.not_eligible(conn, document_id)
    if why_not is not None:
        _pass(conn, document_id, NOT_ELIGIBLE, why_not)
        return {"document_id": document_id, "state": NOT_ELIGIBLE, "filled": []}
    role, filled = _code_steps(conn, document_id)
    kind_routed = conn.execute("SELECT 1 FROM document_kinds WHERE document_id = ?", (document_id,)).fetchone() is not None
    if not _needs_ai(conn, document_id, role):
        _pass(conn, document_id, DONE, "nothing left to fill", filled)
        return {"document_id": document_id, "state": DONE, "filled": filled}
    holder = drawing_pictures.who(conn, document_id, user_id)
    if holder is None:
        _pass(conn, document_id, NOT_ELIGIBLE, "nobody who may open it is recorded", filled)
        return {"document_id": document_id, "state": NOT_ELIGIBLE, "filled": filled}
    ready, why = claude_host.ready(claude_host.REASONING)
    if not ready:
        raise AppAway(why or "the Claude app is not connected")
    name, text, folded = _material(conn, document_id)
    drawing_pictures.record(conn, document_id, holder[0], holder[1], WHY_CONSENT)
    try:
        answer = ask(engine or provider(), document_id, name, text, stop=stop)
    except claude_spend.DocumentNotApproved:
        if not kind_routed and doc_router.route_document(document_id) is not None:
            filled.append("kind_by_code_router")
        _pass(conn, document_id, REFUSED, "the send gate refused this document; only the code steps ran", filled)
        return {"document_id": document_id, "state": REFUSED, "filled": filled}
    if answer is None:
        _pass(conn, document_id, NOT_READ, "not read: the Claude app's answer was not a usable reading (tried again later)", filled)
        return {"document_id": document_id, "state": NOT_READ, "filled": filled}
    got = checked(answer, folded)
    filled += _write(conn, document_id, role, got, kind_routed=kind_routed)
    if not kind_routed and "kind" not in filled and role != "CONTRACT_DOCUMENT":
        # the app named no kind of the closed list: the code router decides (suggested, or needs_engineer for an engineer)
        if doc_router.route_document(document_id) is not None:
            filled.append("kind_by_code_router")
    _pass(conn, document_id, DONE, "", filled)
    log.info("library classify: %s done (%s)", document_id, ", ".join(filled) or "nothing new")
    return {"document_id": document_id, "state": DONE, "filled": filled}


# ------------------------------------------------------------------ the run (script and the Administration page)

_RUN_LOCK = threading.Lock()
_STATE: dict = {"running": False, "done": 0, "last_reason": None, "started_at": None}


def backfill(limit: int = 50, *, user_id: str | None = None, engine=None, stop=None) -> dict:
    """Up to `limit` documents, one at a time. Stops when the app is away or a Stop is pressed. Counts only."""
    counts = {DONE: 0, REFUSED: 0, NOT_ELIGIBLE: 0, NOT_READ: 0, "fields_filled": 0}
    reason = None
    for _ in range(max(0, int(limit))):
        if stop is not None and stop.is_set():
            reason = "stopped"
            break
        ids = pending(limit=1)
        if not ids:
            reason = "nothing left to classify"
            break
        try:
            result = classify_one(ids[0], user_id=user_id, engine=engine, stop=stop)
        except AppAway as exc:
            reason = f"paused: {exc}"
            break
        except Exception as exc:  # noqa: BLE001 - one document's failure is recorded and the run goes on
            log.warning("library classify: %s failed (%s)", ids[0], type(exc).__name__)
            _pass(connect(), ids[0], NOT_READ, f"not read: {type(exc).__name__}")
            counts[NOT_READ] += 1
            continue
        counts[result["state"]] = counts.get(result["state"], 0) + 1
        counts["fields_filled"] += len(result["filled"])
        _STATE["done"] = _STATE.get("done", 0) + 1
    counts["stopped_because"] = reason or f"limit of {limit} reached"
    log.info("library classify run: %s", json.dumps(counts))
    return counts


def start_in_background(limit: int, *, user_id: str | None = None) -> bool:
    """The Administration page's button: one run on its own line. False when one is already running."""
    if not _RUN_LOCK.acquire(blocking=False):
        return False
    _STATE.update(running=True, done=0, last_reason=None, started_at=_now())

    def run() -> None:
        try:
            _STATE["last_reason"] = backfill(limit, user_id=user_id)["stopped_because"]
        except Exception as exc:  # noqa: BLE001 - the screen says the run ended and why, never a stack
            log.warning("library classify run failed (%s)", type(exc).__name__)
            _STATE["last_reason"] = f"ended: {type(exc).__name__}"
        finally:
            _STATE["running"] = False
            _RUN_LOCK.release()

    threading.Thread(target=run, name="library-classify", daemon=True).start()
    return True


def progress(conn=None) -> dict:
    """The run's state and the pass records by state (counts of the whole library)."""
    conn = conn or connect()
    ensure_schema(conn)
    by = {r[0]: r[1] for r in conn.execute(
        "SELECT state, COUNT(*) FROM library_classify_passes WHERE version = ? GROUP BY state", (VERSION,))}
    return {"running": bool(_STATE["running"]), "done_this_run": int(_STATE.get("done") or 0),
            "last_reason": _STATE.get("last_reason"), "passes": {s: by.get(s, 0) for s in (DONE, REFUSED, NOT_ELIGIBLE, NOT_READ)},
            "waiting": len(pending(conn, limit=100_000))}  # fmt: skip
