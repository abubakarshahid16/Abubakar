"""Starting a review from the ONE Review button: queue the parts the plan runs, in order (owner decision, 12 Nov 2026, #1584).

The plan is made by `review_engine.plan_for` (the one resolver). Here it is ACTED ON:
  1. the rule check is queued (`review_jobs.enqueue`), its choice stored with the plan; when the plan puts it on this computer
     the run is barred from Claude (`review_engine.barring`) for its whole length;
  2. when the plan runs the AI review too, it follows the rule check on the same worker as soon as the rule check is done
     (`follow_up`; the app runs one review of a paper at a time, so the two cannot be queued together). The follow-up is made
     under the same person's scope and checked again against the then-current approvals: a plan that no longer holds starts
     nothing and says why on the run's choice record.

Never a call, never a model load: it only queues. Words and ids only are stored.
"""

from __future__ import annotations

import logging

from . import (
    agent_review_gate,
    agent_review_jobs,
    aim_review_gate,
    aim_review_jobs,
    aim_round2,
    job_queue,
    review_engine,
    review_jobs,
    review_shown,
)
from .db import connect

log = logging.getLogger(__name__)


NOTHING_LEAVES_WORDS = "AI review not started: this review was started with nothing leaving this computer; start again and choose Claude to send it"


def _why_local_off(ai: dict) -> str:
    """The plain reason the local AI review did not start: the local reviewer switched off on this install, else the plan's own words."""
    from . import agent_review_local

    if not agent_review_local.switch_on():
        return "the local AI reviewer is switched off on this install"
    return str(ai.get("why") or "the plan did not allow it")


class StartRefused(Exception):
    """The plan refused the start; `code` and the plain sentence."""

    def __init__(self, code: str, sentence: str) -> None:
        super().__init__(sentence)
        self.code, self.sentence = code, sentence


def start(
    document_id: str,
    allowed: frozenset[str],
    requested_by: str | None,
    choice: str,
    *,
    fresh: bool = False,
    project_document_ids: tuple[str, ...] = (),
    shown_document_ids: tuple[str, ...] | None = None,
    previous_document_id: str | None = None,
) -> tuple[str, dict]:
    """Queue the review the plan allows. Returns (run id of the first part, plan). Raises `StartRefused` (nothing queued) and
    `review_jobs.ReviewAlreadyActive`. `previous_document_id`: the earlier revision the engineer picked (CRS Round 2)."""
    conn = connect()
    projects = project_document_ids
    with aim_round2.picking(previous_document_id):
        plan = review_engine.plan_for(
            conn, document_id, allowed, choice, project_ids=projects
        )
    if refused := aim_round2.refusal(plan):  # CRS Round 2: a pick not usable
        raise StartRefused(*refused)
    if plan["refused"]:
        raise StartRefused(plan["refused_code"] or "REFUSED", plan["refused"])
    if shown_document_ids is None and plan["text_leaves"]:
        # The list of the documents that would leave must have been SHOWN: a start that sends text without it is refused.
        raise StartRefused("LIST_NOT_SHOWN", LIST_NOT_SHOWN_WORDS)
    parts = {p["name"]: p for p in plan["parts"]}
    plan["project_document_ids"] = list(project_document_ids)
    plan["fresh"] = bool(fresh)
    general = aim_review_gate.general_on()
    then_ai = not general and parts[review_engine.AI_REVIEW]["engine"] in (
        review_engine.ON_CLAUDE,
        review_engine.ON_LOCAL,
    )
    # the general review is one run on Claude (a start that would run nothing was refused above): no bar; the old rule check is
    # barred from Claude unless its own plan puts it there
    bar = (
        parts[review_engine.AI_REVIEW]["engine"] != review_engine.ON_CLAUDE
        if general
        else parts[review_engine.RULE_CHECK]["engine"] != review_engine.ON_CLAUDE
    )
    # The cap: only what the screen showed AND what is still allowed now. None = no list was shown (the older behaviour).
    # A run that sends nothing (Local only, or Automatic that fell back to the local model) stores NO list: the list only restricts
    # what is SENT, and an empty one would read as "no book may be used" (live, 15 Nov 2026: the AI review was refused at the start).
    shown = (
        None
        if shown_document_ids is None or not plan["text_leaves"]
        else review_shown.cap(plan, shown_document_ids)
    )
    stored_plan = review_shown.without_titles(plan)
    # THE EXPLICIT CHOICE OF CLAUDE IS THE CONSENT (owner, 12 Nov 2026, #1584): the start records who, when, the run, the engine
    # and each listed document's kind, role and file hash (ids only, no title, no text). Automatic and Local only record none.
    consent = (
        review_shown.consent_documents(conn, plan, shown)
        if shown is not None
        and (plan["choice"] == review_engine.CLAUDE or _automatic_on_the_app(plan))
        else None
    )

    writer = _writer(
        stored_plan, requested_by, then_ai, bar, shown, consent, plan["choice"]
    )
    writer = aim_round2.at_start(writer, plan, allowed, requested_by)  # Round 2
    # Order 14: with the general review on, the ONE Review button runs it; the rule check and the old AI review queue nothing.
    if general:
        run_id, _job = aim_review_jobs.enqueue(
            document_id,
            allowed_document_ids=allowed,
            requested_by=requested_by,
            in_transaction=writer,
        )
    else:
        run_id, _job = review_jobs.enqueue(
            document_id,
            allowed_document_ids=allowed,
            requested_by=requested_by,
            in_transaction=writer,
        )
    return run_id, plan


def _automatic_on_the_app(plan: dict) -> bool:
    """Automatic whose AI review the connected Claude app answers, with the owner's MCP consent on: the same consent record as
    the explicit choice of Claude (`review_engine_general.consent_by_automatic`)."""
    from .config import settings
    from .review_engine_general import GENERAL_ON_CLAUDE_MCP

    ai = next(
        (
            p
            for p in plan.get("parts") or []
            if p.get("name") == review_engine.AI_REVIEW
        ),
        {},
    )
    return (
        plan.get("choice") == review_engine.AUTOMATIC
        and ai.get("why") == GENERAL_ON_CLAUDE_MCP
        and bool(settings.automatic_mcp_consent_enabled)
    )


def _writer(
    stored_plan: dict,
    requested_by,
    then_ai: bool,
    bar: bool,
    shown,
    consent,
    engine: str = "claude",
):
    """What the start writes in the SAME transaction as the job: a worker that claims the job finds its choice (and so its bar),
    the list shown and the consent already there."""

    def choice_with_the_job(txn_conn, new_run_id: str) -> None:
        review_engine.record_in(
            txn_conn,
            new_run_id,
            stored_plan,
            requested_by,
            then_ai=then_ai,
            bar_claude=bar,
            now=job_queue.now_iso(),
        )
        if shown is not None:
            review_shown.record_in(txn_conn, new_run_id, shown, job_queue.now_iso())
        if consent is not None:
            review_shown.record_consent_in(
                txn_conn,
                new_run_id,
                requested_by,
                consent,
                job_queue.now_iso(),
                engine=engine,
            )

    return choice_with_the_job


LIST_NOT_SHOWN_WORDS = "the list of documents was not shown: start from the review page, which shows what will be sent"
LEGACY_START_WORDS = "start from the review page: it shows what will be sent"


def legacy_start_blocked(conn, document_id: str, allowed: frozenset[str]) -> str | None:
    """The older one-click start (`POST /api/reviews/run`) shows no list and has no engine choice. On an install whose Claude lane is
    open and set to Claude it is refused, in one plain sentence (the screen's start step shows what will be sent); on any other
    install it keeps working, because nothing can leave: a local-only or closed-lane start (scripts and tests keep that path)."""
    if aim_review_gate.general_on():
        return LEGACY_START_WORDS  # order 14: only the Review button starts a review (the general review shows its list first)
    facts, _reading = review_engine.read_facts(conn, document_id, allowed)
    claude_set = facts.provider == "claude" or (
        facts.provider == "per_task"
        and (facts.agent_engine_claude or facts.step_engine_claude)
    )
    return LEGACY_START_WORDS if facts.lane_open and claude_set else None


def follow_up(job_id: str, state: str) -> str | None:
    """After a rule-check job: start the AI review its plan asked for. Returns the new run id or None. Never raises: a start that
    cannot be made is recorded on the run's choice (`followed_by`), and the rule check's result stands. With the general review on
    (order 14) no old AI review is queued: a rule check still in flight from before the switch ends on its own."""
    if state != job_queue.DONE or aim_review_gate.general_on():
        return None
    conn = connect()
    try:
        row = conn.execute(
            "SELECT review_run_id, created_by, document_id, stage FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None or row["stage"] != review_jobs.STAGE:
            return None
        got = review_engine.stored(conn, row["review_run_id"])
        if not got or not got["then_ai"] or got["followed_by"]:
            return None
        return _enqueue_ai(conn, got, row)
    except Exception as exc:  # noqa: BLE001 - the rule check's result stands
        log.warning("review follow-up not started: %s", type(exc).__name__)
        return None


def _note(conn, run_id: str, text: str) -> None:
    with conn:
        conn.execute(
            f"UPDATE {review_engine.TABLE} SET followed_by = ? WHERE run_id = ?",
            (text, run_id),
        )


def _enqueue_ai(conn, got: dict, job) -> str | None:
    run_id, doc = got["run_id"], job["document_id"]
    scope = review_jobs._scope_of(job["created_by"])
    if not agent_review_gate.enabled():
        _note(conn, run_id, "not started: the AI review is switched off")
        return None
    # The plan is made again: approvals and caps may have changed since the button was pressed. A part that is no longer
    # allowed is not started, and the record says why in words.
    # THE START DECIDES: a start whose screen said nothing leaves (its stored plan sent no text) can never send anything for its whole
    # life. Its follow-up is planned as Local only, so it can stay local or not start, never widen to Claude (a re-plan may only narrow).
    sends = bool((got["plan"] or {}).get("text_leaves"))
    again = review_engine.plan_for(
        conn, doc, scope, got["choice"] if sends else review_engine.LOCAL
    )
    ai = next(p for p in again["parts"] if p["name"] == review_engine.AI_REVIEW)
    if again["refused"] or ai["engine"] not in (
        review_engine.ON_CLAUDE,
        review_engine.ON_LOCAL,
    ):
        _note(
            conn,
            run_id,
            f"not started: {ai['why']}"
            if sends
            else f"{NOTHING_LEAVES_WORDS} ({_why_local_off(ai)})",
        )
        return None
    on_local = (
        ai["engine"] == review_engine.ON_LOCAL
    )  # a local AI review is barred from Claude for its whole length
    plan = got["plan"]
    general = agent_review_gate.general_kind_enabled(again.get("kind"))
    projects = tuple(plan.get("project_document_ids") or ()) if general else None

    shown = review_shown.shown_ids(
        conn, run_id
    )  # the AI run sends what the same screen showed, no more
    consent = review_shown.consent_of(conn, run_id)

    def choice_with_the_job(txn_conn, new_run_id: str) -> None:
        if shown is not None:
            review_shown.record_in(txn_conn, new_run_id, shown, job_queue.now_iso())
        if (
            consent is not None
        ):  # the AI run that follows is the same start: the same consent, under the same user
            review_shown.record_consent_in(
                txn_conn,
                new_run_id,
                job["created_by"],
                list(consent["documents"].values()),
                job_queue.now_iso(),
                engine=consent.get("engine")
                or "claude",  # the same choice the person made at the start
            )
        review_engine.record_in(
            txn_conn,
            new_run_id,
            review_shown.without_titles(again),
            job["created_by"],
            then_ai=False,
            bar_claude=on_local,
            now=job_queue.now_iso(),
        )

    try:
        ai_run, _ = agent_review_jobs.enqueue(
            doc,
            allowed_document_ids=scope,
            requested_by=job["created_by"],
            project_document_ids=projects,
            fresh=bool(plan.get("fresh")),
            in_transaction=choice_with_the_job,
        )
    except review_jobs.ReviewAlreadyActive:
        _note(
            conn, run_id, "not started: another review of this paper is already running"
        )
        return None
    _note(conn, run_id, ai_run)
    return ai_run
