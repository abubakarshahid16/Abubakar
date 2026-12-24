"""The general review's job (order 14, piece B): queued by the ONE Review button, run by the review worker.

`enqueue` makes the `review_runs` row, the `jobs` row (stage `aim_review`) and the `aim_runs` row in ONE transaction, with the
engine choice, the list shown before the start and the consent (the caller's `in_transaction`). ONE review of a paper at a time,
across all three stages (`review_jobs.ReviewAlreadyActive`).

`run` reads the paper as the old jobs do (nothing read: the run fails loudly, nothing is sent), then hands the method
(`app.aim_review.run`) ONLY the rule books on the list the screen showed (`review_shown.shown_ids`, minus the paper itself, inside
the requester's scope). A run with no stored list gets no rule book at all. The method makes every call inside
`claude_spend.for_run` and `claude_approved.reviewing`; this module adds the run's spend record (`review_jobs._review_scope`).
Cancel is honoured between steps and between judge batches. A failed run is NEVER retried by itself (a retry would pay again):
its run row says "failed" in plain words. No document text is logged or stored here: ids, counts and fixed words only.

With the old engine on (`aim_review_gate.old_engine_on()`): nothing is queued, claimed or recovered here.

LOCAL ONLY (planner 25 Nov 2026 22:35): a run whose stored plan puts the AI review on the local model runs the same method on
`aim_review.local_model.LocalModel`, barred from Claude for its whole length (`review_engine.barring`; the start's stored bar raises
it too). Before anything is loaded, `local_model.readiness` must say yes (no other large local model loaded, no heavy job holding
the machine, enough free memory): else the run stops with that sentence and nothing is run. Nothing is sent, so there is no shown
list to cap it: it takes the rule books the plan would list (`aim_review.candidates`) inside the starter's scope, and no book joins
the approved list for it (route 3 is for books the AI reviewer sends to Claude).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import uuid
from contextlib import contextmanager

from . import (
    aim_review,
    aim_review_completeness,
    aim_review_gate,
    aim_review_store,
    aim_round2_store,
    claude_auto_approve,
    job_queue,
    reasoning_provider,
    review_jobs,
    review_shown,
)
from .config import config_version, settings
from .db import connect

log = logging.getLogger(__name__)

STAGE = "aim_review"
STEPS = ("read the paper", "name the paper", "checklist", "judge", "counts")
#: A step inside one of the five, reported by its own name so the child times it on its own limit (`aim_review_child.LIMIT_FIELDS`);
#: the bar keeps the place of the step it belongs to (the total stays five). A question set's answers run after the judging.
SUB_STEPS = {"answer the questions": "judge"}
ACTIVE_RUN = review_jobs.ACTIVE_RUN
#: The run row's words when a run failed (the class of the fault is kept in the job; never a document's text).
FAILED_WORDS = "the general review stopped on an error and was not retried (a retry would pay again); start it again"
CANCELLED_WORDS = "cancelled by an engineer before it finished"
NO_FILE_WORDS = "the paper's stored file could not be found, so nothing was read and nothing was sent"
SWITCHED_OFF_WORDS = (
    "the general review is switched off on this install (REVIEW_OLD_ENGINE_ENABLED)"
)


class GeneralReviewOff(RuntimeError):
    """The old engine is on: the general review queues nothing."""


class _Cancelled(Exception):
    pass


def _now() -> str:
    return job_queue.now_iso()


# ---------------------------------------------------------------- enqueue, claim, recover


def enqueue(
    paper_id: str,
    *,
    allowed_document_ids: frozenset[str],
    requested_by: str | None,
    in_transaction=None,
) -> tuple[str, str]:
    """Create the run and its job together. Returns (run_id, job_id). `in_transaction(conn, run_id)` runs inside the same
    transaction (the engine choice, the shown list, the consent). Raises `GeneralReviewOff` with the old engine on,
    `ValueError` when the caller may not read the paper, `review_jobs.ReviewAlreadyActive` when any review of it is active."""
    if not aim_review_gate.general_on():
        raise GeneralReviewOff(SWITCHED_OFF_WORDS)
    from . import review_engine, submittal_review

    submittal_review.ensure_schema()
    aim_review_store.ensure_schema()
    if paper_id not in allowed_document_ids:
        raise ValueError("no submittal with that id")
    conn = connect()
    run_id, now = str(uuid.uuid4()), _now()
    job_id = review_engine.new_job_id(in_transaction is not None)
    with job_queue.immediate(conn):
        active = conn.execute(
            f"SELECT id FROM review_runs WHERE submittal_document_id = ?"
            f" AND status IN ({','.join('?' * len(ACTIVE_RUN))}) LIMIT 1",
            (paper_id, *ACTIVE_RUN),
        ).fetchone()
        if active is not None:
            raise review_jobs.ReviewAlreadyActive(active["id"])
        conn.execute(
            "INSERT INTO review_runs (id, submittal_document_id, status, started_by,"
            " started_at, created_at, updated_at) VALUES (?,?,'queued',?,?,?,?)",
            (run_id, paper_id, requested_by, now, now, now),
        )
        conn.execute(
            """INSERT INTO jobs (id, document_id, stage, state, started_at, updated_at,
                                 priority, created_by, code_version, config_version,
                                 review_run_id, progress_done, progress_total, progress_label)
               VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, 0, ?, 'queued')""",
            (
                job_id,
                paper_id,
                STAGE,
                now,
                now,
                job_queue.PRIORITY_INTERACTIVE,
                requested_by,
                review_jobs.review_code_version(),
                config_version(),
                run_id,
                len(STEPS),
            ),
        )
        aim_review_store.start_run(conn, run_id, paper_id, now)
        if in_transaction is not None:
            in_transaction(conn, run_id)
        job_queue.audit(
            conn,
            "job.queued",
            job_id,
            actor_user_id=requested_by,
            detail=f"stage={STAGE} run={run_id}",
        )
    claude_auto_approve.on_review_start(
        run_id
    )  # #1584 route 2: the paper joins the approved list, unless blocked or a contract
    return run_id, job_id


def claim_next(worker_id: str) -> str | None:
    """Claim the next general review job (one conditional UPDATE). None with the old engine on or nothing queued."""
    if not aim_review_gate.general_on():
        return None

    now = _now()
    conn = connect()
    with conn:
        row = conn.execute(
            f"""UPDATE jobs SET state = 'running', claimed_by = :me, claimed_at = :now, updated_at = :now
                WHERE id = (SELECT id FROM jobs WHERE stage = :stage AND {review_jobs._CLAIMABLE_READ}
                            ORDER BY priority DESC, started_at LIMIT 1)
                  AND {review_jobs._CLAIMABLE} AND {job_queue.under_limit_sql()}
                RETURNING id, review_run_id""",
            {
                "me": worker_id,
                "now": now,
                "stage": STAGE,
                "stale": job_queue.stale_cutoff(),
                "limit": settings.job_max_running,
            },
        ).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE review_runs SET status = 'running', updated_at = ? WHERE id = ?",
            (now, row["review_run_id"]),
        )
    return row["id"]


def recover_stale(*, at_startup: bool = False) -> int:
    """A job left `running` by a dead process goes back to the queue (it starts again from the beginning; the saved checklist is
    reused, so a restart pays for the judging again, never for the checklist). A job already marked cancelled ends cancelled, and
    its general run says so. Nothing at all with the old engine on."""
    if not aim_review_gate.general_on():
        return 0
    from . import review_recovery

    done = review_recovery.recover(STAGE, at_startup=at_startup)
    if done:
        conn = connect()
        aim_review_store.ensure_schema(conn)
        for row in conn.execute(
            f"SELECT r.id FROM review_runs r JOIN {aim_review_store.RUNS} a ON a.run_id = r.id"
            " WHERE r.status = 'cancelled' AND a.status IN ('queued', 'running')"
        ).fetchall():
            _store_end(conn, row["id"], "cancelled", CANCELLED_WORDS)
    return done


def cancel(job_id: str, *, actor_user_id: str | None) -> tuple[bool, str | None]:
    """Cancel a general review job (7 Dec 2026). Queued: now, and its general run says cancelled. Running: requested; the worker
    stops its process within seconds (`aim_review_child`), or at its next step with that switched back. (accepted, state)."""
    done, state = review_jobs.cancel(job_id, actor_user_id=actor_user_id)
    if done and state == job_queue.CANCELLED:
        conn = connect()
        row = conn.execute(
            "SELECT review_run_id FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is not None:
            try:
                _store_end(conn, row["review_run_id"], "cancelled", CANCELLED_WORDS)
            except Exception as exc:  # noqa: BLE001 - the job and the run row already say cancelled
                log.warning(
                    "general review: run row not closed (%s)", type(exc).__name__
                )
    return done, state


# ---------------------------------------------------------------- the run


def _cancel_requested(conn, job_id: str) -> bool:
    row = conn.execute(
        "SELECT cancel_requested FROM jobs WHERE id = ?", (job_id,)
    ).fetchone()
    return bool(row and row["cancel_requested"])


def _progress(conn, job_id: str, step: int, heartbeat=None) -> None:
    """Record the step and honour a cancellation: between steps, never inside one."""
    if heartbeat is not None:
        heartbeat()
    if _cancel_requested(conn, job_id):
        raise _Cancelled()
    with conn:
        conn.execute(
            "UPDATE jobs SET progress_done = ?, progress_label = ?, claimed_at = ?, updated_at = ? WHERE id = ?",
            (step, STEPS[min(step, len(STEPS) - 1)], _now(), _now(), job_id),
        )


def allowed_books(
    conn, run_id: str, paper_id: str, scope: frozenset[str]
) -> frozenset[str]:
    """The rule books the method may carry: the list the screen showed for this run, minus the paper, inside the requester's
    scope (rule 5: only narrows). No stored list: none."""
    shown = review_shown.shown_ids(conn, run_id)
    if not shown:
        return frozenset()
    earlier = aim_round2_store.earlier_ids(conn, run_id)  # Round 2: not a book
    return frozenset(d for d in shown if d != paper_id and d in scope) - earlier


def names_only(conn, scope: frozenset[str]) -> frozenset[str]:
    """The books kept out of reviews (`kept_out_books.kept_out`) inside the requester's scope: the run reads their number families in the
    paper, so it says what the plan said; it never uses one. Outside the scope: none (rule 5)."""
    from .aim_review import kept_out_books

    return frozenset(kept_out_books.kept_out(conn)) & frozenset(scope)


def _store_end(
    conn, run_id: str, status: str, words: str, result: dict | None = None
) -> None:
    """The general run's row ends truthfully (failed / cancelled), keeping any lines a result already holds."""
    body = dict(result or {})
    body["status"] = status
    body["stop_reason"] = body.get("stop_reason") or words
    body.setdefault("lines", [])
    aim_review_store.finish_run(conn, run_id, body, _now())
    _roles_end(run_id, body)


def _result_dict(result) -> dict:
    return (
        dataclasses.asdict(result) if dataclasses.is_dataclass(result) else dict(result)
    )


def _fail(conn, job_id: str, run_id: str, paper_id: str, exc: Exception) -> str:
    from . import errors

    safe = errors.record_failure(exc, document_id=paper_id, stage=STAGE)
    with conn:
        conn.execute(
            "UPDATE jobs SET state = ?, next_attempt_at = NULL, error_code = ?, error_message = ?, updated_at = ? WHERE id = ?",
            (job_queue.POISONED, type(exc).__name__, safe["message"], _now(), job_id),
        )
        job_queue.audit(
            conn, "job.poisoned", job_id, detail=f"error={type(exc).__name__}"
        )
        conn.execute(
            "UPDATE review_runs SET status = 'failed', outcome_json = ?, updated_at = ? WHERE id = ?",
            (
                json.dumps({"general_review": True, "error": FAILED_WORDS}),
                _now(),
                run_id,
            ),
        )
    try:
        _store_end(conn, run_id, "failed", FAILED_WORDS)
    except Exception as store_exc:  # noqa: BLE001 - the run row above already says failed
        log.warning("general review: run row not closed (%s)", type(store_exc).__name__)
    return job_queue.POISONED


def _cancelled(conn, job_id: str, run_id: str, result: dict | None = None) -> str:
    with conn:
        conn.execute(
            "UPDATE review_runs SET status = 'cancelled', outcome_json = ?, updated_at = ? WHERE id = ?",
            (
                json.dumps({"general_review": True, "error": CANCELLED_WORDS}),
                _now(),
                run_id,
            ),
        )
        conn.execute(
            "UPDATE jobs SET state = ?, updated_at = ? WHERE id = ?",
            (job_queue.CANCELLED, _now(), job_id),
        )
        job_queue.audit(
            conn, "job.cancelled", job_id, detail=f"run={run_id} while running"
        )
    _store_end(conn, run_id, "cancelled", CANCELLED_WORDS, result)
    return job_queue.CANCELLED


def _roles_end(run_id: str, result: dict) -> None:
    """The nine-role record's end rows (`aim_review.updates.nine_end`; off: nothing). A fault here never changes the run's end."""
    from .aim_review.updates import nine_end

    try:
        nine_end(run_id, result)
    except Exception:  # noqa: BLE001 - the record is the team's evidence, never the run's outcome
        log.warning("general review %s: the role record's end rows failed", run_id)


def _done(conn, job_id: str, run_id: str, result: dict, editor=None) -> str:
    """The run's end. `editor` (the run's model, whether it ran locally, the starter's scope, its Stop): the CRS editor pass runs on the stored
    rows before the completeness check (`aim_review_editor_pass`); a fault of it never changes the run's end."""
    from . import sealed_delete

    try:
        aim_review_store.finish_run(conn, run_id, result, _now())
    except sealed_delete.WriteRefused as exc:  # its paper was deleted, or the run sealed, while it ran: nothing more is kept
        run = aim_review_store.run(conn, run_id) or {}
        return _fail(conn, job_id, run_id, str(run.get("paper_document_id") or ""), exc)
    _roles_end(run_id, result)
    if editor is not None:
        from . import aim_review_editor_pass, aim_review_same_issue

        # duplicate step 4: the AI says which flagged lines are one point, code joins (before the editor pass sees the rows)
        aim_review_same_issue.at_end(conn, run_id, *editor)
        aim_review_editor_pass.at_end(conn, run_id, *editor)
    aim_round2_store.keep(conn, run_id, result)  # CRS Round 2: each earlier status
    aim_review_completeness.record_after_run(run_id)
    outcome = {
        "general_review": True,
        "status": result.get("status"),
        "stop_reason": result.get("stop_reason") or None,
        "points": len(result.get("lines") or []),
        # a run that stopped early (run cap, lane closed, a fault) keeps its lines and says so; it is never a finished review
        "partial": result.get("status") == "stopped",
        # the local answer model IN USE (`answer_model_choice`: never one proven unusable), a model name only
        "answer_model": reasoning_provider.answer_model(),
    }
    with conn:
        conn.execute(
            "UPDATE review_runs SET status = 'completed', outcome_json = ?, completed_at = ?, updated_at = ? WHERE id = ?",
            (json.dumps(outcome), _now(), _now(), run_id),
        )
        conn.execute(
            "UPDATE jobs SET state = 'done', progress_done = ?, progress_label = 'done', error_code = NULL,"
            " error_message = NULL, next_attempt_at = NULL, updated_at = ? WHERE id = ?",
            (len(STEPS), _now(), job_id),
        )
        job_queue.audit(conn, "job.done", job_id, detail=f"stage={STAGE} run={run_id}")
    return job_queue.DONE


def _not_read(text) -> dict:
    """The run of a paper with no stored text to read (or still being read in): stopped, no line, the plain reason."""
    return {
        "status": "stopped",
        "stop_reason": text.stop,
        "lines": [],
        "books": [],
        "usd": 0.0,
        "seconds": 0.0,
    }


#: The stop reason of a local run that did not start (`local_model.readiness` said why); nothing was loaded or run.
LOCAL_NOT_READY = "local_not_ready"


def on_local(conn, run_id: str) -> bool:
    """True when the run's stored plan puts the AI review on the local model (Local only). A database error propagates."""
    from . import review_engine

    return review_engine.ai_review_engine(conn, run_id) == review_engine.ON_LOCAL


def local_books(conn, paper_id: str, scope: frozenset[str]) -> frozenset[str]:
    """The rule books a LOCAL run may read: the ones the plan would list for this paper (`aim_review.candidates`, which reads
    only inside `scope`), minus the paper, and again inside `scope` (rule 5: only narrows). Nothing leaves this computer."""
    found = aim_review.candidates(
        conn,
        paper_id,
        frozenset(scope),
        aim_review_store.DbChecklistStore(conn),
        aim_review_store.unlisted_of_last(conn, paper_id),
    )
    from .aim_review import contract_reqs

    # the contract parts the plan would list as a requirement source (`contract_reqs`): read here, nothing leaves
    parts = contract_reqs.local_ids(conn, paper_id, scope, found.equipment_type)
    return frozenset(
        str(b["id"]) for b in found.books if b["id"] != paper_id and b["id"] in scope
    ) | frozenset(d for d in parts if d != paper_id and d in scope)


def local_ready(model) -> str | None:
    """None when a local run may load its models now, else the plain sentence why not (`local_model.readiness`: one model in
    memory at a time, never the 35B, free memory at least the model's need with its window plus 6 GB)."""
    from . import aim_review_gate
    from .aim_review import local_model

    # the way back was turned on after this run was queued: no model is loaded
    if not aim_review_gate.local_on():
        return aim_review_gate.local_off_words()
    return local_model.readiness(model.names(), model.budget.num_ctx)


def paper_tokens(conn, paper_id: str) -> int:
    """The paper's stored text in tokens (an upper bound, `context_budget.estimate_tokens`): a local run's window is sized to
    hold all of it (owner, 25 Nov 2026: no blind chunking)."""
    from . import context_budget

    rows = conn.execute(
        "SELECT text FROM pages WHERE document_id = ?", (paper_id,)
    ).fetchall()
    return sum(context_budget.estimate_tokens(str(r["text"] or "")) + 20 for r in rows)


#: The stop reason of a run that was planned on the connected Claude app (MCP) and found that lane switched off (or barred) when
#: it was to start: it stops; it never moves to the Claude API, whose cost the plan did not show.
MCP_NOT_AVAILABLE = "mcp_not_available"
MCP_NOT_AVAILABLE_WORDS = (
    "this review was planned on the Claude app connected to this computer (MCP) and that route is not open now: nothing was "
    "sent and no Claude API call was made. Start the review again."
)


def _local_not_ready(words: str) -> dict:
    code = MCP_NOT_AVAILABLE if words == MCP_NOT_AVAILABLE_WORDS else LOCAL_NOT_READY
    return {
        "status": "stopped",
        "stop_reason": f"{code}: {words}",
        "lines": [],
        "books": [],
        "usd": 0.0,
        "seconds": 0.0,
    }


def _prepare(conn, run_id: str, paper_id: str, scope, model):
    """(local, the rule books the method may read, the model, why a local run may not start or None). A Claude run: the books on
    the list the screen showed (#1584 route 3: they join the approved list just before the reviewer asks, only when the paper
    qualifies and only inside the starter's scope; the send gate still decides). A local run: one large local model at a time,
    and only with the memory to load it (`local_ready`; a test passes its own model and loads nothing), the model from the
    socket with its window sized to the paper, the books the plan would list, and no book joins the approved list."""
    from .aim_review import model_socket

    if not on_local(conn, run_id):
        books = allowed_books(conn, run_id, paper_id, scope)
        claude_auto_approve.on_agent_standards(paper_id, sorted(books), run_id)
        from . import review_engine, review_engine_general

        # only a run whose STORED PLAN puts the AI review on Claude, and that nothing has barred (a fail-closed bar raised for a
        # job with no readable choice stays a bar: such a run keeps the Claude API model, whose gate refuses it as before)
        planned = (
            review_engine.ai_review_engine(conn, run_id) == review_engine.ON_CLAUDE
        )
        open_now = (
            aim_review_gate.mcp_host_on()
            and planned
            and not review_engine.claude_barred()
        )
        if model is None and open_now:
            # CLAUDE THROUGH MCP (owner, 30 Nov 2026): the same run, list and gate; the connected Claude app answers the steps
            # instead of the Claude API (`aim_review.host_model`). Off by default (AIM_MCP_HOST_ENABLED).
            model = model_socket.model_for_run(model_socket.CLAUDE_MCP, run_id=run_id)
        elif model is None and review_engine_general.planned_on_mcp(conn, run_id):
            # planned on MCP (the plan showed "no Claude API cost") and the lane is not open now: stop, never the Claude API
            return False, frozenset(), None, MCP_NOT_AVAILABLE_WORDS
        return False, books, model, None
    if model is None:
        tokens = paper_tokens(conn, paper_id)
        model = model_socket.model_for_run(model_socket.LOCAL, paper_tokens=tokens)
        words = local_ready(model)
        if words:
            return True, frozenset(), None, words
    return True, local_books(conn, paper_id, scope), model, None


class _ReadOnlyChecklists:
    """The checklist store of a LOCAL run: a saved checklist of the paper's type is reused as on Claude, but a checklist the local
    model writes is used for this run only and never saved (a later Claude review of the same type would reuse it)."""

    def __init__(self, store) -> None:
        self._store = store

    def get(self, key: str):
        return self._store.get(key)

    def keys(self):
        return self._store.keys()

    def put(self, key: str, checklist: dict, *, run_id: str, usd: float) -> str:
        del key, checklist, usd  # nothing is written
        log.info("general review %s: a local-model checklist is not saved", run_id)
        return ""


def _method(conn, job_id, run_id, paper_id, books, progress, model, local: bool, names=frozenset()):  # fmt: skip
    """The method on the run's model. A local run is barred from Claude here too, whatever the stored bar says: no step of it
    can open the Claude lane."""
    from contextlib import nullcontext

    from . import review_engine

    store = aim_review_store.DbChecklistStore(conn)
    # A run answered through MCP is barred from the Claude API too (no step of it can spend API credit; its own send gate is
    # asked by `host_model.gate_refusal`). Its checklist is written by Claude (the connected app) and attacked by a second read,
    # as on the Claude API, so it is SAVED and reused for the same type (package 007, 1 Dec 2026: every MCP run wrote a new
    # checklist and the found count moved between runs of one paper). A local model's checklist is still never saved.
    host = getattr(model, "engine", "") == model_socket_key_mcp()
    apart = local or host
    from .aim_review import host_model, round2

    with (
        review_engine.barring() if apart else nullcontext(),
        host_model.host_run() if host else nullcontext(),
        _unloading(model),
    ):
        result = aim_review.run(
            conn,
            run_id=run_id,
            paper_id=paper_id,
            allowed_books=books,
            name_books=names,
            store=_ReadOnlyChecklists(store) if local else store,
            max_usd=aim_review_gate.max_usd(),
            progress=progress,
            cancelled=lambda: _cancel_requested(conn, job_id),
            model=model,
        )
        result.round2 = round2.after_run(conn, run_id, paper_id, model, result)
    from .aim_review import parts

    parts.after_run(
        conn, paper_id
    )  # what this review read from the paper's pictures and notes becomes searchable for all
    return result


def model_socket_key_mcp() -> str:
    from .aim_review import model_socket

    return model_socket.CLAUDE_MCP


@contextmanager
def _unloading(model):
    """After a local run (done, stopped or failed) its model leaves memory, so the next heavy job finds the memory free."""
    try:
        yield
    finally:
        unload = getattr(model, "unload", None)
        if callable(unload):
            unload()


def _requeue_switched_off(conn, job_id: str, run_id: str) -> str:
    """The old engine was switched on while this job waited: it goes back to the queue untouched (nothing sent)."""
    with conn:
        conn.execute(
            "UPDATE jobs SET state = 'queued', claimed_by = NULL, claimed_at = NULL, updated_at = ? WHERE id = ?",
            (_now(), job_id),
        )
        conn.execute(
            "UPDATE review_runs SET status = 'queued', updated_at = ? WHERE id = ?",
            (_now(), run_id),
        )
    return job_queue.QUEUED


def _cross_document(
    conn, paper_id: str, scope, start: int, calls: list | None = None
) -> list[dict]:
    """The cross-document check, inside the starter's read set: by tag (`tag_cross`; code only, Questions only), or with its own
    switches the two lanes (`cross_doc` exact facts by code; `cross_doc_meaning` questions only). A fault of a check adds no line
    and never stops the review: the run records it (D2)."""
    from . import cross_doc, cross_doc_meaning, tag_cross

    out: list[dict] = []
    try:
        # lane 1 (builder H, switch CROSS_DOC_FACTS_ENABLED) replaces C's check by tag; off, C's check runs exactly as before
        out = (cross_doc if cross_doc.lane_on() else tag_cross).lines(
            conn, paper_id, frozenset(scope), start
        )
        out += tag_cross.drawing_lines(
            conn, paper_id, frozenset(scope), start + len(out), calls
        )  # P&ID item 4; [] switched off
        from .aim_review import calc_flags

        if calc_flags.on():  # AI-first: values code read from two papers: a flag for the checking engineer, never sent
            out = calc_flags.flagged(out, calc_flags.CROSS_DOCUMENT)
    except Exception as exc:  # noqa: BLE001 - the check is an addition: the review stands without it, and its run says so (D2)
        from .aim_review import faults

        with faults.recording(calls if calls is not None else []):
            faults.record("aim_cross_document", "the cross-document check by tag", exc)
        return []
    if (
        cross_doc_meaning.lane_on()
    ):  # lane 2 (switch CROSS_DOC_MEANING_ENABLED): questions to the engineer only
        try:
            out += cross_doc_meaning.lines(
                conn, paper_id, frozenset(scope), start + len(out)
            )
        except Exception as exc:  # noqa: BLE001 - the same: an addition, and its run says so (D2)
            from .aim_review import faults

            with faults.recording(calls if calls is not None else []):
                faults.record(
                    "aim_cross_document", "the cross-document meaning check", exc
                )
    return out


@review_jobs._review_scope  # the run's spend lines carry its id; its spend goes in its record
def run(job_id: str, worker_id: str, heartbeat=None, *, model=None) -> str:
    """Run one claimed general review job to its end. Returns the job's final state. `model`: tests pass the method's fake model;
    the shipped worker passes nothing (the method builds the Claude model)."""
    from . import (
        agent_review_text,
        nothing_read,
    )  # nothing_read: a stored file found absent while the paper is read

    conn = connect()
    job = conn.execute(
        "SELECT * FROM jobs WHERE id = ? AND state = 'running' AND claimed_by = ? AND stage = ?",
        (job_id, worker_id, STAGE),
    ).fetchone()
    if job is None:
        return "not_claimed"
    run_id, paper_id = job["review_run_id"], job["document_id"]
    if not aim_review_gate.general_on():
        return _requeue_switched_off(conn, job_id, run_id)
    scope = review_jobs._scope_of(job["created_by"])
    holder: dict = {}
    try:
        if paper_id not in scope:
            raise PermissionError("the requester can no longer read this paper")
        _progress(conn, job_id, 0, heartbeat)
        # THE PAPER'S STORED TEXT ONLY (rehearsal, 18 Nov): the method reads the stored pages and, for a page with no text layer,
        # its recognised text (`aim_review.paper.load_paper`). The older datasheet field reader (`agent_review_text.read_step` ->
        # `submittal_review.ensure_facts_extracted`) made 23+ Claude calls on one paper before the method began, and the method
        # uses none of its facts, so it is not run here. A paper still being read in, or with no text at all, stops with words.
        text = agent_review_text.read(conn, paper_id)
        if text.stops_run(True):
            return _done(conn, job_id, run_id, _not_read(text))
        local, books, model, words = _prepare(conn, run_id, paper_id, scope, model)
        if words:  # a local run that may not load the local model now: nothing is loaded, the run says why
            return _done(conn, job_id, run_id, _local_not_ready(words))
        if local:  # the models this run starts with, on its own record (its progress page names these, never the settings of now)
            aim_review_store.keep_identity(
                conn, run_id, {"local_models": sorted(getattr(model, "names", list)())}
            )

        def progress(_pct: int, words: str) -> None:
            if heartbeat is not None:
                heartbeat()
            if words in STEPS or words in SUB_STEPS:
                at = STEPS.index(SUB_STEPS.get(words, words))  # sub-step: own label
                with conn:
                    conn.execute(
                        "UPDATE jobs SET progress_done = ?, progress_label = ?, claimed_at = ?, updated_at = ? WHERE id = ?",
                        (at, words, _now(), _now(), job_id),
                    )

        names = names_only(conn, scope)
        result = _method(conn, job_id, run_id, paper_id, books, progress, model, local, names)  # fmt: skip
        from .aim_review.updates import u8

        if u8():  # update 8 switched off: no cross-document lines, as main
            result.lines += _cross_document(
                conn, paper_id, scope, len(result.lines), result.calls
            )
        holder["result"] = _result_dict(result)
        if _cancel_requested(conn, job_id):
            raise _Cancelled()
        _progress(conn, job_id, 4, heartbeat)
    except nothing_read.StoredFileAbsent as exc:
        state = nothing_read.fail_run(job_id, run_id, exc)
        _store_end(conn, run_id, "failed", NO_FILE_WORDS)
        return state
    except _Cancelled:
        return _cancelled(conn, job_id, run_id, holder.get("result"))
    except Exception as exc:  # noqa: BLE001 - a failed review must not kill the worker
        log.warning(
            "general review failed: %s", type(exc).__name__
        )  # the class only, never a text
        return _fail(conn, job_id, run_id, paper_id, exc)
    return _done(
        conn,
        job_id,
        run_id,
        holder["result"],
        (model, local, scope, lambda: _cancel_requested(conn, job_id)),
    )
