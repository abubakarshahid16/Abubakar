"""General reviews in the Review page's run list and its counts (order 14, #1899 blocker).

The runs list and the batch counts read `review_runs`, and a general run is excluded from the old readers on purpose (it holds no
findings), so a general review never showed on the Review page and any review it did show said "0 findings". Here a general run
is listed beside the earlier ones, newest first, with ITS OWN numbers: the points it reviewed and the comments it sent (and the
confirmations held back, when the run has them), from the one place that counts them (`aim_review_view.build`).

Rule 5: a general run is its paper's run; a caller sees it only when the caller may read the paper (an intersection with the caller's
grants, never a union). Ids, counts, status words and times only. Read only: no model, no network, no write.
"""

from __future__ import annotations

import copy
import logging
import sqlite3
import threading
import time

from . import aim_review_store, aim_review_view, document_names

log = logging.getLogger("uvicorn.error")

GENERAL = "general"
#: The status words the runs list uses, for a general run's own states. A stopped run ended early but holds its lines: it opens.
STATUS_SHOWN = {
    "done": "completed",
    "stopped": "completed",
    "queued": "queued",
    "running": "running",
    "failed": "failed",
    "cancelled": "cancelled",
}
ENDED_WITH_LINES = ("done", "stopped")


def _waiting(conn, status: str, paper_id: str) -> str | None:
    """ "waiting: its paper is still being read" for a queued run parked behind its paper's reading, else None."""
    from . import review_jobs

    try:
        if status != "queued" or not review_jobs.paper_still_being_read(conn, paper_id):
            return None
        if review_jobs.paper_stopped(conn, paper_id):
            return review_jobs.WAITING_FOR_STOPPED_PAPER_WORDS
        return review_jobs.WAITING_FOR_PAPER_WORDS
    except sqlite3.Error:
        return None


def _rows(conn, allowed: frozenset[str], document_id: str | None = None, scope=None) -> list:
    if not aim_review_store.has_tables(conn):
        return []
    where, args = ("", [])
    if document_id is not None:
        where, args = " WHERE paper_document_id = ?", [document_id]
    rows = conn.execute(
        f"SELECT * FROM {aim_review_store.RUNS}{where} ORDER BY created_at DESC, run_id DESC",
        args,
    ).fetchall()
    out = [r for r in rows if r["paper_document_id"] in allowed]
    if scope is not None:  # a SEALED run of a deleted paper: listed for those who may open it (`sealed_access.may_see_in_list`)
        from . import sealed_access

        have = {r["run_id"] for r in out}
        for r in rows:
            if r["run_id"] not in have and r["run_id"] in sealed_access.deleted_paper_runs(conn, r["paper_document_id"]):
                if sealed_access.may_see_in_list(scope, conn, r["run_id"]):
                    out.append(r)
    return out


#: Load (goal 7, 20 users): a run's counts cost a build of its whole page (about 20 ms to 1 s per run), and the runs list asked for
#: every readable general run's counts on EVERY request, so twenty people on the Review page piled up behind the one interpreter lock
#: (list 38 s p50 for a 0.2 s answer alone). The counts of a run depend on its own stored rows only, so they are kept per run, under a
#: signature of those rows, for a short time; a changed run (new status, line, decision, sign-off or issued copy) is rebuilt at once.
#: In the live server an older count of an unchanged run is shown at once and counted again beside the pages, in the look-up process
#: (`_count_again`): every opening of the list after a quiet half minute waited about 3 seconds for its page of runs (24 Dec 2026).
#: So a change OUTSIDE the run's own rows (a comment rejected on an earlier review, a book now held) shows at the next opening. The
#: review's own page and its files count by themselves, never from here; the management report's "N comments" note does come from here.
COUNTS_KEPT_SECONDS = 30.0
_counts_kept: dict[tuple, tuple[float, tuple, dict | None]] = {}
_counts_lock = threading.Lock()
_counts_gates: dict[tuple, threading.Lock] = {}
_COUNTS_KEPT_MAX = 2000


_TABLE_KEYS = (
    (aim_review_store.LINES, "line_no"),
    (aim_review_store.DECISIONS, "rowid"),
    (aim_review_store.SIGNOFFS, "rowid"),
    (aim_review_store.ISSUED, "rowid"),
    ("record_seals", "rowid"),  # a sealed review shows no numbers any more (`sealed_access`)
)


def _signatures(conn, run_ids: list[str]) -> dict[str, tuple]:
    """{run id: fingerprint} of every stored row `counts_of` reads for each run, for ALL the runs in six grouped queries (not six per
    run: 300 runs at 20 users was most of the time). A run it cannot fingerprint is left out (and is then built, never kept)."""
    out: dict[str, list] = {}
    try:
        for i in range(0, len(run_ids), 500):
            chunk = run_ids[i : i + 500]
            marks = ",".join("?" * len(chunk))
            for r in conn.execute(
                f"SELECT run_id, status, finished_at, stop_reason, method_version FROM {aim_review_store.RUNS} WHERE run_id IN ({marks})", chunk
            ):
                out[str(r[0])] = [tuple(r)[1:]]
            for table, key in _TABLE_KEYS:
                seen = {}
                for r in conn.execute(
                    f"SELECT run_id, COUNT(*), MAX({key}) FROM {table} WHERE run_id IN ({marks}) GROUP BY run_id", chunk
                ):
                    seen[str(r[0])] = (r[1], r[2])
                for rid in chunk:
                    if rid in out:
                        out[rid].append(seen.get(rid, (0, None)))
    except sqlite3.Error:
        return {}
    return {k: tuple(v) for k, v in out.items()}


_UNSET = object()


def counts_of(conn, run_id: str, sig=_UNSET) -> dict | None:
    """`_counts_of`, kept per run for `COUNTS_KEPT_SECONDS` while the run's stored rows are unchanged (same answer, byte for byte).
    `sig` is the run's fingerprint when the caller took many at once (`_signatures`); None: build, keep nothing."""
    if sig is _UNSET:
        sig = _signatures(conn, [run_id]).get(run_id)
    if sig is None:
        return _counts_of(conn, run_id)
    key = (_database(conn), run_id)
    with _counts_lock:
        gate = _counts_gates.setdefault(key, threading.Lock())
    with gate:  # twenty callers asking for the same run at once build it once; the others wait for that answer
        now = time.monotonic()
        with _counts_lock:
            hit = _counts_kept.get(key)
        if hit is not None and hit[1] == sig and (now - hit[0] < COUNTS_KEPT_SECONDS or _count_again([key])):
            return copy.deepcopy(hit[2])
        value = _counts_of(conn, run_id)
        with _counts_lock:
            if len(_counts_kept) >= _COUNTS_KEPT_MAX:
                _counts_kept.clear()
                _counts_gates.clear()
            _counts_kept[key] = (time.monotonic(), sig, copy.deepcopy(value))
        return value


#: The runs waiting to be counted beside the pages: (database, run), in order, each once.
_again: dict[tuple, None] = {}
_again_thread: threading.Thread | None = None


def counts_now(run_id: str) -> tuple[tuple | None, dict | None]:
    """(the run's fingerprint, its counts), read anew. The fingerprint first: a change made meanwhile is then seen as a change."""
    from .db import connect

    conn = connect()
    sig, value = _signatures(conn, [run_id]).get(run_id), _counts_of(conn, run_id)
    return (sig, value) if value is not None else (None, None)  # sealed or a fault while reading: not kept


def _count_again(keys: list[tuple]) -> bool:
    """Count these runs again beside the pages, on one background line. False where there is no look-up process (nothing is begun)."""
    from . import helper_process

    global _again_thread
    if not helper_process.apart():
        return False
    with _counts_lock:
        _again.update(dict.fromkeys(keys))
        if _again and _again_thread is None:
            line = threading.Thread(target=_count_waiting, name="review-counts", daemon=True)
            try:
                line.start()
            except RuntimeError:  # no thread to be had: the page counts by itself, and the next one tries again
                _again.clear()
                return False
            _again_thread = line
    return True


def _count_waiting() -> None:
    from . import db

    try:
        _count_each()
    finally:
        db.close_thread_connection()  # opened only when the look-up process could not be started


def _count_each() -> None:
    from . import helper_process

    global _again_thread
    while True:
        with _counts_lock:
            key = next(iter(_again), None)
            if key is None:
                _again_thread = None
                return
        try:
            sig, value = helper_process.LOOKUP.run(counts_now, key[1])
        except helper_process.ServerStopping:
            with _counts_lock:
                _again.clear()
                _again_thread = None
            return
        except Exception as exc:  # noqa: BLE001 - nothing old is shown for it any more: the list counts it itself, as before
            log.warning("a review's counts were not counted again (%s)", type(exc).__name__)
            sig = value = None
        with _counts_lock:
            _again.pop(key, None)
            if sig is None:
                _counts_kept.pop(key, None)
            else:
                _counts_kept[key] = (time.monotonic(), sig, value)
        time.sleep(0.02)  # a page that needs the look-up process gets its turn


def count_ahead() -> bool:
    """Every ended review once after a start, so the first opening of the list does not wait. Off with the background jobs."""
    from .config import settings
    from .db import connect

    if not settings.startup_warmup:
        return False
    try:
        conn = connect()
        if not aim_review_store.has_tables(conn):
            return False
        marks = ",".join("?" * len(ENDED_WITH_LINES))
        runs = conn.execute(f"SELECT run_id FROM {aim_review_store.RUNS} WHERE status IN ({marks}) ORDER BY created_at DESC", ENDED_WITH_LINES)
        path = _database(conn)
        return _count_again([(path, str(r[0])) for r in runs])
    except Exception as exc:  # noqa: BLE001 - the app opens all the same: the list then counts by itself
        log.warning("the reviews were not counted ahead (%s)", type(exc).__name__)
        return False


def _database(conn) -> str:
    return next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")


def _counts_of(conn, run_id: str) -> dict | None:
    """What a finished general run says of itself: {points, comments, confirmations (when the run has them), stopped}; None when it
    has not ended or cannot be read. A count is a count (0 only when it is 0)."""
    run = aim_review_store.run(conn, run_id)
    if run is None or run.get("status") not in ENDED_WITH_LINES:
        return None
    try:
        counts = aim_review_view.build(conn, run)["counts"]
    except (sqlite3.Error, aim_review_view.NotFinished):
        return None
    out = {
        "points": counts["points"],
        "comments": counts["comments"],
        "stopped": run.get("status") == "stopped",
    }
    if counts.get("confirmations") is not None:
        out["confirmations"] = counts["confirmations"]
    if out["stopped"]:  # the stored reason, as kept: the list says why a review stopped, and says nothing when none was kept
        from . import aim_review_gate

        said = aim_review_gate.account_words(run.get("stop_reason")) or str(run.get("stop_reason") or "").strip()
        if said:
            out["stop_reason"] = said[:300]
    issued = counts.get("issued")
    if issued:  # the one count of what goes to the contractor (CRS output audit A9): the rows words the page and every file say
        out["issued"] = {k: issued[k] for k in ("rows", "comments", "confirmations", "waiting", "rows_words")}
    return out


def _equipment(row) -> list[str]:
    """The equipment the AI named for the paper ("relief valve"), for the Equipment column: a general review has no valve tags of its own
    (planner 19 Nov, item 8: the column was empty on every recent review). [] when the run named none."""
    import json

    try:
        ident = json.loads(row["identity_json"] or "{}")
    except (TypeError, ValueError, KeyError, IndexError):
        return []
    word = (
        str((ident or {}).get("equipment_type") or "").replace("_", " ").strip()
        if isinstance(ident, dict)
        else ""
    )
    return [word] if word else []


def _account_stop(row) -> str | None:
    """The plain words when the run STOPPED because the Claude account cannot answer (no credit, usage limit): such a run is listed as
    failed with that reason, never as a finished review."""
    from . import aim_review_gate

    if str(row["status"]) != "stopped":
        return None
    return aim_review_gate.account_words(row["stop_reason"])


def total(conn, allowed: frozenset[str]) -> int:
    """How many general runs of papers the caller may read there are (every run, not only the newest of a paper)."""
    return len(_rows(conn, allowed))


def entries(
    conn,
    allowed: frozenset[str],
    document_id: str | None = None,
    *,
    newest_only: bool = False,
    scope=None,
    defer_counts: bool = False,
) -> list[dict]:
    """The general runs the caller may read, as rows of the runs list (`ReviewRunSummary`), newest first, each with its engine and
    whether it is its paper's FACE (`aim_review_face`: the newest finished Claude review, else the newest finished); `newest_only` keeps the
    face of each paper (the others are not even counted: reading a run's counts builds its whole page). `defer_counts`: a finished run's
    row carries `_counts_pending` instead of its counts, so a caller that shows one page of the list builds the counts of that page only
    (`fill_counts`, which removes the mark)."""
    from . import aim_review_face, review_jobs

    rows = _rows(conn, allowed, document_id, scope)
    meta = _meta(conn, rows)
    faces = aim_review_face.face_ids(list(meta.values()))
    out = []
    sigs = (
        {}
        if defer_counts
        else _signatures(conn, [str(r["run_id"]) for r in rows if str(r["status"]) in ENDED_WITH_LINES])
    )
    from . import sealed_access

    # owner, 16 Dec 2026: a SEALED run is listed as its frame for everyone (a list never reads a sealed record in full)
    sealed = sealed_access.frames(sealed_access.MACHINE, [str(r["run_id"]) for r in rows], conn)
    for r in rows:
        if newest_only and str(r["run_id"]) not in faces:
            continue
        run_id, status = str(r["run_id"]), str(r["status"])
        if run_id in sealed:
            out.append(_sealed_row(conn, r, meta[run_id], run_id in faces))
            continue
        doc = conn.execute(
            f"SELECT {document_names.shown_sql('')} AS filename FROM documents WHERE id = ?", (r["paper_document_id"],)
        ).fetchone()
        try:
            job = (
                review_jobs.job_for_run(run_id)
                if status in ("queued", "running")
                else None
            )
        except sqlite3.Error:
            job = None
        out.append(
            {
                "review_run_id": run_id,
                "submittal_document_id": r["paper_document_id"],
                "submittal_filename": doc["filename"] if doc else None,
                "status": "failed"
                if _account_stop(r)
                else STATUS_SHOWN.get(status, status),
                "created_at": r["created_at"],
                "completed_at": r["finished_at"],
                "waiting_reason": _waiting(conn, status, r["paper_document_id"]),
                "method": GENERAL,
                "equipment_tags": _equipment(r),
                "general_counts": None
                if status not in ENDED_WITH_LINES or defer_counts
                else counts_of(conn, run_id, sigs.get(run_id)),
                **({"_counts_pending": True} if defer_counts and status in ENDED_WITH_LINES else {}),
                "failure_reason": _account_stop(r)
                or ((r["stop_reason"] or None) if status == "failed" else None),
                "job": job,
                "engine": meta[run_id]["engine"],
                "engine_words": aim_review_face.engine_words(meta[run_id]["engine"]),
                "face": run_id in faces,
                "newer_note": aim_review_face.newer_words(list(meta.values()), run_id)
                if run_id in faces
                else None,
                "last_signed_at": aim_review_face.last_signed_at(list(meta.values()), run_id)
                if run_id in faces
                else None,
                "general_signoff": meta[run_id]["general_signoff"],
            }
        )
    return out


def fill_counts(conn, rows: list[dict]) -> None:
    """In place: the counts of the rows `entries(defer_counts=True)` left pending (the rows of one page), the same answer `entries` gives,
    the fingerprints of those runs taken in one grouped read. A row without the mark is left as it is."""
    pending = [r for r in rows if r.pop("_counts_pending", False)]
    sigs = _signatures(conn, [str(r["review_run_id"]) for r in pending])
    for r in pending:
        r["general_counts"] = counts_of(conn, str(r["review_run_id"]), sigs.get(str(r["review_run_id"])))


def _sealed_row(conn, r, meta: dict, face: bool) -> dict:
    """A sealed run's row in the runs list: its frame (`sealed_access.frame`), nothing read from its text (no equipment, no counts
    built from its lines). Null renders as nothing."""
    from . import aim_review_face, sealed_access

    shown = sealed_access.frame(conn, str(r["run_id"]))
    doc = conn.execute(  # the paper's own shown name (the list holds only papers the caller may read), never the run's text
        f"SELECT {document_names.shown_sql('')} AS filename FROM documents WHERE id = ?", (r["paper_document_id"],)
    ).fetchone()
    return {
        "review_run_id": str(r["run_id"]),
        "submittal_document_id": r["paper_document_id"],
        "submittal_filename": doc["filename"] if doc else None,
        "status": STATUS_SHOWN.get(str(r["status"]), str(r["status"])),
        "created_at": r["created_at"],
        "completed_at": r["finished_at"],
        "waiting_reason": None,
        "method": GENERAL,
        "equipment_tags": [],
        "general_counts": None,
        "failure_reason": None,
        "job": None,
        "engine": meta["engine"],
        "engine_words": aim_review_face.engine_words(meta["engine"]),
        "face": face,
        "newer_note": None,
        "last_signed_at": None,
        "general_signoff": None,
        "not_shown": shown["note"],
        "sealed": True,
    }


def counts_for(conn, run_ids: list[str], allowed: frozenset[str]) -> dict[str, dict]:
    """{run id: counts_of} for the ids that are general runs of a paper the caller may read and that have ended."""
    out: dict[str, dict] = {}
    if not aim_review_store.has_tables(conn):
        return out
    for run_id in run_ids:
        row = conn.execute(
            f"SELECT paper_document_id FROM {aim_review_store.RUNS} WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        if row is not None and row["paper_document_id"] in allowed:
            got = counts_of(conn, run_id)
            if got is not None:
                out[run_id] = got
    return out


def _meta(conn, rows) -> dict[str, dict]:
    """{run id: its id, paper, start, status, engine and sign-off}: what THE RULE of the face reads (`aim_review_face`)."""
    from . import aim_review_face

    return {
        str(r["run_id"]): {
            "review_run_id": str(r["run_id"]),
            "submittal_document_id": r["paper_document_id"],
            "created_at": r["created_at"],
            "status": str(r["status"]),
            "engine": aim_review_face.engine_of(conn, r),
            "general_signoff": aim_review_face.signoff_state(conn, str(r["run_id"]))
            if str(r["status"]) == "done"
            else None,
        }
        for r in rows
    }


def face_fields(conn, allowed: frozenset[str], run_id: str) -> dict | None:
    """ONE general run's own fields as its row in the runs list carries them (method, engine and its words, sign-off, whether it is
    its paper's face, the note naming a newer review), without building any review's counts (lead-4, 26 Nov 2026: `GET
    /api/reviews/runs/{id}` left them out, so the review page could not tell it had opened the signed Claude review and drew the
    paper's newer local rough draft). None when it is not a general run of a paper the caller may read."""
    from . import aim_review_face

    row = conn.execute(f"SELECT paper_document_id FROM {aim_review_store.RUNS} WHERE run_id = ?", (run_id,)).fetchone() if (
        aim_review_store.has_tables(conn)) else None  # fmt: skip
    if row is None:
        return None
    meta = _meta(conn, _rows(conn, allowed, row["paper_document_id"]))
    if run_id not in meta:
        return None  # rule 5: a paper the caller may not read is not answered
    face = run_id in aim_review_face.face_ids(list(meta.values()))
    return {
        "method": GENERAL,
        "engine": meta[run_id]["engine"],
        "engine_words": aim_review_face.engine_words(meta[run_id]["engine"]),
        "general_signoff": meta[run_id]["general_signoff"],
        "face": face,
        "newer_note": aim_review_face.newer_words(list(meta.values()), run_id) if face else None,
        "last_signed_at": aim_review_face.last_signed_at(list(meta.values()), run_id) if face else None,
    }


def is_general(conn, run_id: str) -> bool:
    return aim_review_store.is_general(conn, run_id)


def ai_line_counts(conn, run_ids: list[str]) -> dict[str, int]:
    """{run id: how many lines the earlier AI reviewer stored} for the runs that have any. Those lines live in `agent_review_line`,
    not in the findings table, so the earlier counter (findings only) said 0 for them. A run with no AI line is absent: nothing is
    said about it, never 0."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'agent_review_line'"
    ).fetchone():
        return {}
    out: dict[str, int] = {}
    for run_id in run_ids:
        n = conn.execute(
            "SELECT COUNT(*) FROM agent_review_line WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        if n:
            out[run_id] = int(n)
    return out
