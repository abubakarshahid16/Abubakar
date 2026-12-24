"""READING A TECHNICAL QUERY'S ATTACHMENT PICTURES through the Claude app connected to this computer (owner, 1 Dec 2026, WORK
PACKAGE 007 AUTHORIZATION, purpose 2: "... Word and PDF attachments, tables, formulas, drawings and pictures"; CLAUDE.md rule 1).

On its own background line (`enqueue`), never while a person waits and never holding up a query's preparation: the pictures
stored in a Word attachment and the pages of a PDF attachment that hold a drawing, a diagram, a graph, a picture, equations or a
scan are handed to the app as images, one at a time, and what it reads is stored in the common store (`document_parts`, method
claude_mcp, shown with how it was read, `document_parts.METHOD_WORDS`), exactly as a review reads its paper (`aim_review.parts.read`
is reused as it is). From there the readings reach the query's Claude-app draft as labelled context (`technical_query_material`),
never as a source, never as the author's words. A pass is queued after each preparation of the query, when a Claude-app reply
is asked for, and when a person opens a query whose attachments were never read (`catch_up`); what is already read is never asked
again. Every outcome, a skip included, is stored in the query's pass record (`query_picture_passes`) and logged (ids and counts).

What may go: only THIS query's own attachments the caller may send (`technical_query_material.own_attachment_ids`), never a
blocked one (the client's register by name or checksum), never a page or a picture where COMPANY has written its own answer, declared with `claude_approved.technical_query_lane(...,
own_attachments=...)` and recorded in the query's consent record (`technical_query_claude.record`) BEFORE anything is handed over.
Only the connected app (`claude_host.HostProvider`, USD 0), never the Claude API: the gate lets a query's own attachments through
only inside the app's own check (`claude_app_lane`). Reviews come first: nothing is asked while a review runs or one of its steps
waits for the app. A pass stops after `BUDGET_SECONDS`, on Stop, or at the first request the app does not answer (then reading
pauses for `PAUSE_SECONDS`); what is left stays "not read yet" with that reason. The way back: TECHNICAL_QUERY_PICTURES_ENABLED=false.
"""

from __future__ import annotations

import base64
import json
import logging
import sqlite3
import threading
import time
from datetime import UTC, datetime
from types import SimpleNamespace

from . import claude_host
from . import reasoning_provider as rp
from .config import settings

log = logging.getLogger(__name__)

STEP = "tq_attachment_picture"
#: The longest one pass may spend asking the app, and how long reading pauses after a request the app did not answer.
BUDGET_SECONDS, PAUSE_SECONDS = 600, 600
WHY_LATER = (
    "not read yet: the query's picture reading stopped (time, Stop, a review using the Claude app, or the app not answering); "
    "it is tried again when the query is prepared again or a Claude reply is asked for"
)
#: The reason the review's reader stores when it is stopped; for a query's pass it means `WHY_LATER`.
_STOPPED_REASON = "not read: the review was stopped"
SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string"},
        "reading": {"type": "string"},
        "not_understood": {"type": "string"},
    },
    "required": ["kind", "reading", "not_understood"],
}
_paused_until = 0.0


def on() -> bool:
    return bool(getattr(settings, "technical_query_pictures_enabled", True))


def _image(png: bytes) -> rp.PageImage:
    """The reader hands PNG bytes (`part_reading.to_png`); a packet carries a `PageImage` (base64)."""
    return rp.PageImage(
        media_type="image/png",
        data=base64.b64encode(png).decode("ascii"),
        width=0,
        height=0,
    )


class _Unanswered(Exception):
    """The app did not answer, or answered with something that is not a reading: the pass ends (the picture is tried later)."""


class _AppReader:
    """The review's picture-reader contract (`ask`, `meter`, `engine`) answered by the connected Claude app for ONE query."""

    def __init__(self, stopped) -> None:
        from .aim_review import host_model

        self.engine = (
            host_model.ENGINE
        )  # the reuse of `aim_review.parts.read` asks the app only for this engine
        self.close_ups = True  # each diagram of a page also given larger (`figure_pages.close_ups`)
        self.meter = SimpleNamespace(calls=[])
        self.cancel = SimpleNamespace(
            is_set=stopped
        )  # Stop ends a waiting request too, not only between pictures
        self.unanswered = False

    def ask(self, *, step: str, model: str, system: str, cached: str | None, prompt: str, carries, max_tokens: int,
            effort: str | None = None, images: tuple[bytes, ...] = ()):  # fmt: skip
        from . import claude_approved

        del model, effort
        docs = frozenset(str(c) for c in carries or ())
        packet = rp.Packet(prompt=prompt, system=system + (cached or ""), num_ctx=8192, num_predict=int(max_tokens), step=STEP,
                           images=tuple(_image(i) for i in images), json_schema=SCHEMA)  # fmt: skip
        try:
            with (
                claude_approved.carrying(docs),
                claude_approved.technical_query_lane(docs, own_attachments=docs),
            ):
                response = claude_host.HostProvider(
                    claude_host.TECHNICAL_QUERY, step=STEP
                ).reason(packet, cancel=self.cancel)
        except claude_host.HostRefused as exc:
            self.unanswered = True
            raise _Unanswered("the Claude app did not answer") from exc
        if response.finish_reason == "cancelled":
            raise _Unanswered("stopped")
        self.meter.calls.append(
            SimpleNamespace(model=response.model_tag, step=step, ok=True)
        )
        try:
            answer = json.loads(response.text)
        except (
            ValueError
        ) as exc:  # not a reading: never stored as "nothing to read"; tried again later
            raise _Unanswered("the answer was not a reading") from exc
        if not isinstance(answer, dict):
            raise _Unanswered("the answer was not a reading")
        return answer


def _relabel_stopped(conn, document_id: str, since: str) -> None:
    """A part THIS pass stored as stopped says, for a query, why and when it is tried again (a review's own rows are untouched)."""
    from . import document_parts as DP

    with conn:
        conn.execute(
            f"UPDATE {DP.TABLE} SET reason = ? WHERE document_id = ? AND state = ? AND method = ? AND at >= ? "
            "AND (reason = ? OR reason LIKE 'not read: the picture reader stopped%')",
            (WHY_LATER, document_id, DP.REFUSED, DP.CLAUDE_MCP, since, _STOPPED_REASON),
        )


def _review_busy() -> bool:
    from . import technical_query_jobs

    return claude_host.busy_with_review() or technical_query_jobs._review_running()


def read(
    query_id: str, allowed_document_ids, user_id: str | None, *, stop=None
) -> dict:
    """Read the pictures of this query's own attachments through the app; counts of what this pass asked and stored, or
    {"skipped": why}. Never raises: a break leaves the parts "not read" with their reason, and the query goes on as before.
    Every outcome, a skip included, is stored in the query's pass record (`query_picture_passes`) and logged: counts and ids
    only, never a name or text (fix of 15 Dec 2026: a skip was silent, so a pass that never read anything looked like no pass)."""
    note(
        query_id, {"running": "reading now"}
    )  # repeated opens meanwhile queue nothing more (`catch_up`)
    result, covered = _read(query_id, allowed_document_ids, user_id, stop=stop)
    note(query_id, result, covered)
    return result


def _read(
    query_id: str, allowed_document_ids, user_id: str | None, *, stop=None
) -> tuple[dict, frozenset[str]]:
    """(`read`'s answer, the attachments this pass went through to the end: what a later `catch_up` counts as already read)."""
    result, covered = _pass(query_id, allowed_document_ids, user_id, stop)
    return result, frozenset(covered)


def _pass(
    query_id: str, allowed_document_ids, user_id: str | None, stop
) -> tuple[dict, list[str]]:
    global _paused_until
    from . import claude_approved, technical_query_claude, technical_query_material
    from . import document_parts as DP
    from .aim_review import parts
    from .db import connect

    if not on():
        return {"skipped": "reading a query's attachment pictures is switched off"}, []
    ready, why = claude_host.ready(claude_host.TECHNICAL_QUERY)
    if not ready:
        return {"skipped": why}, []
    if not parts.on():
        return {"skipped": "picture reading is switched off"}, []
    if time.monotonic() < _paused_until:
        return {
            "skipped": "paused: the Claude app did not answer a picture request a few minutes ago"
        }, []
    if _review_busy():
        return {"skipped": "a review is using the Claude app"}, []
    try:
        with connect() as conn:
            allowed, held = technical_query_material.own_attachment_scope(
                conn, query_id, allowed_document_ids
            )
            own = sorted(
                d for d in allowed if not technical_query_material._blocked(conn, d)
            )
            counts: dict = {
                **held
            }  # a benchmark says what it held out, and why (counts and words only)
            if len(allowed) > len(own):
                counts["blocked attachments"] = len(allowed) - len(own)
            if not own:
                return {**counts, "skipped": "no attachment to read"}, []
            technical_query_claude.record(
                conn, query_id, frozenset(own), user_id
            )  # before anything is handed over
        deadline = time.monotonic() + BUDGET_SECONDS

        def stopped() -> bool:
            return (
                time.monotonic() > deadline
                or (stop is not None and stop())
                or _review_busy()
            )

        from . import document_parts as DP
        from . import technical_query_company_words

        with connect() as conn:
            DP.create_table(conn)  # a query whose every page is left out reads no part, and the pass still looks here
            query_own = technical_query_material._own(conn, query_id)
            names = {str(r[0]): str(r[1] or "") for r in conn.execute(
                "SELECT a.document_id, a.filename FROM query_attachments a JOIN query_messages m ON m.id = a.message_id WHERE m.query_id = ?", (query_id,))}  # fmt: skip
        reader = _AppReader(stopped)
        since = datetime.now(UTC).isoformat(timespec="seconds")
        covered: list[str] = []
        for doc in own:
            if reader.unanswered or stopped():
                break
            with connect() as conn:
                pages = {int(r[0]): str(r[1] or "") for r in conn.execute(
                    "SELECT page_no, text FROM pages WHERE document_id = ?", (doc,))}  # fmt: skip
                with claude_approved.technical_query_lane({doc}, own_attachments={doc}):
                    parts.read(
                        conn,
                        doc,
                        SimpleNamespace(pages=pages),
                        reader,
                        cancelled=stopped,
                        skip=technical_query_company_words.closed_pictures(conn, doc, names.get(doc, ""), query_own),
                    )
                _relabel_stopped(conn, doc, since)
                left = False  # a part of this attachment this pass could not read (stopped, limit, refused)
                for row in DP.of(conn, doc, DP.file_sha(conn, doc) or ""):
                    if row["method"] == DP.CLAUDE_MCP and str(row["at"] or "") >= since:
                        key = f"{row['kind']} {row['state']}"
                        counts[key] = counts.get(key, 0) + 1
                        left = left or row["state"] == DP.REFUSED
            if not reader.unanswered and not left:
                covered.append(
                    doc
                )  # read to the end: a later catch-up does not ask for it again
        if len(covered) < len(
            own
        ):  # a pass that ended early is unfinished, never "done"
            counts[NOT_REACHED] = len(own) - len(covered)
        if reader.unanswered:
            _paused_until = time.monotonic() + PAUSE_SECONDS
            counts["paused"] = "the Claude app did not answer"
        return counts, covered
    except Exception as exc:  # noqa: BLE001 - never a failed query: the parts stay "not read" and say why
        log.warning("technical query pictures: stopped (%s)", type(exc).__name__)
        return {"skipped": f"stopped ({type(exc).__name__})"}, []


# ------------------------------------------------------------------ the background line (one pass at a time, never the query job's)

_pending: dict[str, tuple] = {}
_lock = threading.Lock()
_wake = threading.Event()
_thread: threading.Thread | None = None


def enqueue(
    query_id: str, allowed_document_ids, user_id: str | None, *, stop=None
) -> bool:
    """Queue a pass for this query on the background line (a newer request for the same query replaces a waiting one). False when
    nothing will be asked (switched off, or the app is not connected)."""
    global _thread
    if not on():
        note(
            query_id,
            {"skipped": "reading a query's attachment pictures is switched off"},
        )
        return False
    ready, why = claude_host.ready(claude_host.TECHNICAL_QUERY)
    if not ready:
        note(query_id, {"skipped": why})
        return False
    note(
        query_id, {"waiting": "queued"}
    )  # repeated opens meanwhile queue nothing more (`catch_up`)
    with _lock:
        _pending[str(query_id)] = (frozenset(allowed_document_ids or ()), user_id, stop)
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(
                target=_loop, name="tq-attachment-pictures", daemon=True
            )
            _thread.start()
    _wake.set()
    return True


def _loop() -> None:
    while True:
        with _lock:
            item = next(iter(_pending.items()), None)
            if item is not None:
                del _pending[item[0]]
        if item is None:
            _wake.wait(30)
            _wake.clear()
            continue
        query_id, (allowed, user_id, stop) = item
        if stop is not None and stop():
            continue
        try:
            read(query_id, allowed, user_id, stop=stop)
        except Exception as exc:  # noqa: BLE001 - the line keeps running for the next query
            log.warning(
                "technical query pictures: pass failed (%s)", type(exc).__name__
            )


# ------------------------------------------------------------------ the pass record: every outcome stored and logged, a skip included

TABLE = "query_picture_passes"
DONE, UNFINISHED, SKIPPED, WAITING, RUNNING = (
    "done",
    "unfinished",
    "skipped",
    "waiting",
    "running",
)
NOT_REACHED = "attachments not reached"
#: The pass record. `attachment_document_ids`: a JSON list of the attachment documents the last pass went through to the end
#: (ids only, kept by design: `document_refs`). Created with the technical-query schema (`technical_queries._ensure_schema`).
SCHEMA_SQL = (
    f"CREATE TABLE IF NOT EXISTS {TABLE} (query_id TEXT PRIMARY KEY, state TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', "
    "counts_json TEXT NOT NULL DEFAULT '{}', attachment_document_ids TEXT NOT NULL DEFAULT '[]', at TEXT NOT NULL)"
)


def ensure_table(conn) -> None:
    conn.execute(SCHEMA_SQL)


def _state(result: dict) -> tuple[str, str]:
    for key, state in (
        ("skipped", SKIPPED),
        ("waiting", WAITING),
        ("running", RUNNING),
        ("paused", UNFINISHED),
    ):
        if key in result:
            return state, str(result[key])
    if NOT_REACHED in result or any(str(k).endswith(" refused") for k in result):
        return UNFINISHED, WHY_LATER
    return DONE, ""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def note(query_id: str, result: dict, covered=None) -> None:
    """Store this pass's outcome as the query's pass record and log it (ids, counts and fixed words only). `covered`: the
    attachments the pass went through to the end (None keeps the ones recorded before: a waiting or running mark). An unchanged
    skip only refreshes its time. Never raises."""
    from .db import connect

    state, reason = _state(result)
    counts = {
        k: v
        for k, v in result.items()
        if k not in ("skipped", "paused", "waiting", "running")
    }
    body = json.dumps(counts, sort_keys=True)
    try:
        with connect() as conn:
            ensure_table(conn)
            last = conn.execute(
                f"SELECT state, reason, counts_json, attachment_document_ids FROM {TABLE} WHERE query_id = ?",
                (query_id,),
            ).fetchone()
            ids = (
                json.dumps(sorted(str(d) for d in covered))
                if covered is not None
                else (last[3] if last is not None else "[]")
            )
            unchanged = last is not None and tuple(last) == (
                state,
                reason[:300],
                body,
                ids,
            )
            with conn:
                conn.execute(
                    f"INSERT OR REPLACE INTO {TABLE}(query_id, state, reason, counts_json, attachment_document_ids, at) "
                    "VALUES (?,?,?,?,?,?)",
                    (query_id, state, reason[:300], body, ids, _now()),
                )
    except Exception as exc:  # noqa: BLE001 - the record never breaks a query
        log.warning(
            "technical query pictures: pass record not stored (%s)", type(exc).__name__
        )
        return
    if not unchanged:  # an unchanged skip refreshes its time and is not logged again
        log.info("technical query pictures: query %s %s%s %s", query_id, state, f" ({reason})" if reason else "",
                 body if counts else "")  # fmt: skip


def last_pass(conn, query_id: str) -> dict | None:
    """The query's pass record ({state, reason, counts, read, at}), or None when no pass was ever asked for."""
    try:
        row = conn.execute(
            f"SELECT state, reason, counts_json, attachment_document_ids, at FROM {TABLE} WHERE query_id = ?",
            (query_id,),
        ).fetchone()
    except sqlite3.OperationalError:  # no table yet: no pass yet
        return None
    if row is None:
        return None
    return {"state": row[0], "reason": row[1], "counts": json.loads(row[2] or "{}"),
            "read": frozenset(json.loads(row[3] or "[]")), "at": row[4]}  # fmt: skip


def _age(at: str) -> float:
    return (datetime.now(UTC) - datetime.fromisoformat(str(at))).total_seconds()


def catch_up(query_id: str, allowed_document_ids, user_id: str | None) -> bool:
    """When a person opens a query: queue a pass, with THAT person's access, when an attachment this person may send has not been
    read to the end by a finished pass (a pass under narrower access never stops a wider one: "already read" is the set of
    attachments a pass actually went through), unless a pass waits or runs now, or was skipped or left unfinished less than
    `PAUSE_SECONDS` ago. Before this (fix of 15 Dec 2026) a pass was asked for only after a new preparation or a Claude-app reply,
    so the queries prepared before the feature was installed were never read. True when a pass was queued. Never raises."""
    from . import technical_query_material
    from .db import connect

    try:
        with connect() as conn:
            mine = frozenset(
                d
                for d in technical_query_material.own_attachment_ids(
                    conn, query_id, allowed_document_ids
                )
                if not technical_query_material._blocked(conn, d)
            )
            if not mine:
                return False  # nothing this person may send: nothing to read, nothing to record
            last = last_pass(conn, query_id)
        if last is not None:
            if (
                last["state"] in (WAITING, RUNNING)
                and _age(last["at"]) < BUDGET_SECONDS + PAUSE_SECONDS
            ):
                return False
            if (
                last["state"] in (SKIPPED, UNFINISHED)
                and _age(last["at"]) < PAUSE_SECONDS
            ):
                return False
            if last["state"] == DONE and mine <= last["read"]:
                return False
        return enqueue(query_id, allowed_document_ids, user_id)
    except Exception as exc:  # noqa: BLE001 - opening a query never fails for this
        log.warning(
            "technical query pictures: catch-up not queued (%s)", type(exc).__name__
        )
        return False
