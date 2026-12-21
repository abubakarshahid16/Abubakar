"""THE BATCH-TO-QUEUE ADAPTER (Claude-only reasoning, owner 16 Dec 2026; goal 4, understand newly uploaded standards).

The standards batch jobs (compile a rule book into rules, name rule fields, typed checks, material references) were built on the
paid Message Batches API (`claude_batch_run`). Under Claude-only reasoning they run on the Claude app connected to this computer
instead: each request of the batch becomes ONE app task through the shared adapter (`claude_host.HostProvider`, feature
`reasoning`, request lane "task" of `aim_review/host_queue.py`), under the job's OWN step name. No Claude API call, USD 0.

THE SEND GATE IS THE SAME, ASKED PER REQUEST: each request is asked inside its own job's declaration (`claude_approved.carrying`
of that standard alone, exactly as the batch path), and `HostProvider.reason` asks `claude_spend._refuse_unapproved` ->
`claude_approved.refusal()` before it writes the request and AGAIN after any wait for the app (the block list, the register, the
approved list, Local only). A refused document raises and nothing more is sent. The caps are not reserved (nothing is billed); the
consent records and the ledger's refusal lines stay as they are.

RESUMES: every answer is stored as it comes (`claude_batch_requests`, state answered, batch id `APP_SEND`; the raw answer in
`claude_batch_answers`), so a run that stops (the app away past the wait, the lane switched off) keeps what it had and the next
run asks only for the rest. While the app is away the request WAITS for it (`claude_only.wait_for_app`, said on the screens) and
goes on by itself when it is back; it never falls back to the local model or the paid API.

PROGRESS: `progress(words)` is told before each request, "asking the Claude app (N of M)" or "waiting for the Claude app (N of M)".
Counts only; never text, never a standard's name.
"""

from __future__ import annotations

import logging

from . import claude_only
from .aim_review_gate import AI_MARK
from .claude_batch_store import (
    APP_SEND,
    _answered_elsewhere,
    _keep_raw,
    _reopen,
    _state,
)
from .reasoning_provider import ClaudeProvider, ProviderRefused

log = logging.getLogger(__name__)

#: The step names of the standards jobs on the app (each its own; REVIEW.md: every reasoning step names itself).
COMPILE = "standards-compile"
FIELD_NAMING = "rule-field-naming"
TYPED_CHECK = "rule-typed-check"
MATERIAL_REFERENCE = "material-reference"
STEPS = frozenset({COMPILE, FIELD_NAMING, TYPED_CHECK, MATERIAL_REFERENCE})
#: An answer the job could not use is asked once more; then it is kept as it is and the job's own reader counts it.
TRIES = 2
#: The label every rule from the app route carries until an engineer signs (its one home: `aim_review_gate.AI_MARK`).
LABEL = AI_MARK


def on_app(provider) -> bool:
    """This provider is the connected Claude app (the adapter's route), not the paid API."""
    from . import claude_host

    return isinstance(provider, claude_host.HostProvider)


def provider_for(model: str, send=None, step: str = COMPILE) -> ClaudeProvider:
    """The provider of a standards batch job: under Claude-only reasoning (always, in the running app) the connected Claude app
    under the job's own step name; only the test suite's seam reaches the old API provider (whose billed calls are refused)."""
    if claude_only.on():
        if step not in STEPS:
            raise ValueError(f"not a standards job step: {step!r}")
        return claude_only.app_provider(step)
    return ClaudeProvider(model, transport=send)


def lane_closed() -> tuple[str | None, str]:
    """(code, why) when a standards job cannot run now, else (None, ""). Under Claude-only reasoning the question is the app lane
    (`AIM_MCP_HOST_ENABLED`); the egress flags and the key of the paid API are not asked (it is never used)."""
    if claude_only.on():
        return (
            (None, "")
            if claude_only.lane_on()
            else ("APP_OFF", claude_only.SWITCHED_OFF_WORDS)
        )
    from . import reasoning_provider

    return reasoning_provider.claude_unavailable_for_task("claude")


def progress_words(n: int, total: int, *, waiting: bool) -> str:
    """The one wording of a standards job's progress on the app."""
    return f"{'waiting for' if waiting else 'asking'} the Claude app ({n} of {total})"


def answered_model(outcomes, default: str) -> str:
    """The model an app answer names (the first one found), else `default`: a rule records who really answered it."""
    for out in outcomes:
        for answer in out.answers.values():
            if answer.get("batch_id") == APP_SEND and answer.get("model"):
                return str(answer["model"])
    return default


def run(run_state, usable, progress=None) -> None:
    """Answer every packet of `run_state.work` not answered yet, one app task each, in job order. `run_state` is the batch
    runner's `_Run` (its conn, provider, work, declarations and outcomes). Stops at the first request the app could not answer
    and says why (`Outcome.app_stopped`); a refused document raises, as on the API path."""
    from . import claude_host, claude_spend
    from .aim_review import host_queue

    conn, provider = run_state.conn, run_state.provider
    for job in run_state.work:
        _reopen(conn, job, usable)
    todo = [
        (job, custom_id)
        for job, packets in run_state.work.items()
        for custom_id in packets
        if (_state(conn, job).get(custom_id) or {}).get("state") != "answered"
    ]
    for n, (job, custom_id) in enumerate(todo, start=1):
        if progress is not None:
            progress(
                progress_words(
                    n, len(todo), waiting=not host_queue.host_alive(provider.root)
                )
            )
        packet = run_state.work[job][custom_id]
        answer = None
        for _try in range(TRIES):
            try:
                with run_state.carrying(job):
                    answer = provider.reason(packet)
            except claude_spend.DocumentNotApproved:
                raise
            except (claude_host.HostRefused, ProviderRefused) as exc:
                why = str(exc).removeprefix("claude_mcp: ")
                log.info(
                    "standards job on the Claude app stopped at %s of %s (%s)",
                    n,
                    len(todo),
                    type(exc).__name__,
                )
                for out in (
                    run_state.out.values()
                ):  # the next run asks only for the rest (the answers are kept)
                    out.app_stopped, out.waiting = why, True
                return
            if usable is None or usable(
                {"text": answer.text, "finish_reason": answer.finish_reason}
            ):
                break
        _keep_raw(conn, job, custom_id, packet, answer.model_tag, APP_SEND,
                  {"model": answer.model_tag, "stop_reason": answer.finish_reason,
                   "content": [{"type": "text", "text": answer.text}], "sent": APP_SEND})  # fmt: skip
        _answered_elsewhere(conn, job, custom_id, answer, APP_SEND)
        run_state.out[job].sent_app += 1
