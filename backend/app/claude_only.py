"""CLAUDE-ONLY REASONING (owner requirement, 16 Dec 2026: "Claude-only reasoning is now an explicit owner requirement across the
entire application, not just TQ/CFC.").

THE ONE HOME of the rule. Every AI REASONING step runs on Claude through the Claude app connected to this computer (MCP, the
owner's subscription): the shared adapter `claude_host.HostProvider` (feature `claude_host.REASONING`) for every step that speaks
through `reasoning_provider`, and the general review's own route (`aim_review.host_model`). No Claude API call is made by this
lane (USD 0) and no new outbound path is opened: requests are files in the data folder, exactly as every other app request.

THE SEND GATE IS UNCHANGED (CLAUDE.md rule 1): every request still passes `claude_spend._refuse_unapproved` ->
`claude_approved.refusal()` inside an app request (`claude_app_lane.app_request`): access, the block list, the consent records,
contracts, Local only. A step whose documents the gate refuses does not run and says so; it is never sent to the local model
instead.

WHEN THE APP IS AWAY the work WAITS (`wait_for_app`): the step registers itself as waiting (a small file per waiter, ids and step
names only, never document text), the screen says so (`claude_connection.state_of` -> `waiting_words`), and the step goes on by
itself when the app's heartbeat returns. A Stop is honoured while waiting. The local model never answers in its place.

NO WAY BACK IN THE RUNNING APP (owner's newest requirement and the planner's audit, 16 Dec 2026: "no paid API, local reasoning
fallback or weakening ... is authorized"). The old switch `LOCAL_REASONING_ENABLED` is RETIRED: it is still read so an old .env
loads, but it has no effect; set true, it only logs "ignored: reasoning runs on the Claude app". The local paths stay in the code
only for the test suite, which reaches them through the test seam `_LOCAL_FOR_TESTS` (a module attribute, set by `tests/conftest.py`
alone; no setting, environment value or route can set it).

The local model keeps only NON-reasoning work: text and OCR extraction, search embeddings, picture-to-text where no reasoning is
asked. Those paths do not read this module.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import time
import uuid
from pathlib import Path

from .config import settings

log = logging.getLogger(__name__)

#: Shown when the review's "Local only" choice is asked for: it is not offered (Claude-only reasoning, no way back in the app).
LOCAL_CHOICE_OFF_WORDS = (
    "Local only is not offered: the owner asked that every AI step runs on Claude (the Claude app connected to this "
    "computer). Choose Automatic or Claude."
)
#: Shown when any other step would need the local model to reason.
LOCAL_OFF_WORDS = (
    "Not done: the AI on this computer does not write this any more; the owner asked that every AI step runs on Claude (the "
    "Claude app connected to this computer). Connect Claude, choose Claude, and ask again."
)
#: The label of an answer the local model wrote (older records; the test suite's local paths).
LOCAL_LABEL = "written by the AI on this computer"
#: Shown while work waits for the Claude app (one sentence; the count is said beside it).
WAITING_WORDS = (
    "Waiting for the Claude app: it is not connected to this computer. The work goes on by itself when it reconnects "
    "(Connect Claude). The AI on this computer is not used instead."
)
#: A step that cannot run because the Claude connection itself is switched off on this install (nothing to wait for).
SWITCHED_OFF_WORDS = (
    "the Claude connection is switched off on this computer, so this AI step did not run (the AI on this computer is not used "
    "for reasoning)"
)
#: What the screens say runs every AI step (Claude-only reasoning): never "local" for reasoning.
ENGINE_APP = "Claude app ({model})"
ENGINE_WAITING = "waiting for the Claude app"
ENGINE_SWITCHED_OFF = (
    "the Claude app connection is switched off on this computer: AI steps do not run"
)
#: Said in place of a model name the app has not reported yet.
MODEL_NOT_REPORTED = "model named with its first answer"


def engine_words(*, enabled: bool, connected: bool, model: str | None = None) -> str:
    """The one wording of which engine answers the AI steps now: "Claude app (<model>)" when the app is connected, "waiting for the
    Claude app" when it is not, the switched-off sentence when the lane is off. `model`: the name the app last reported (a name
    only; anything that is not a plain model name is not shown, `model_words.safe_name`)."""
    from . import model_words

    if not enabled:
        return ENGINE_SWITCHED_OFF
    if not connected:
        return ENGINE_WAITING
    name = model_words.safe_name(model) if model else model_words.NOT_RECORDED
    return ENGINE_APP.format(
        model=MODEL_NOT_REPORTED if name == model_words.NOT_RECORDED else name
    )


#: The longest a step waits for the app to come back before it ends as "not run" (a Stop ends it earlier).
WAIT_LIMIT_SECONDS = 12 * 3600.0
POLL_SECONDS = 2.0


def gave_up_words(seconds: float | None = None) -> str:
    """Said when a step waited its whole limit and the app never came back (review A of #2298: never just "not connected")."""
    s = float(WAIT_LIMIT_SECONDS if seconds is None else seconds)
    span = f"{s / 3600:g} h" if s >= 3600 else f"{max(1, round(s / 60))} min"
    return f"waited {span} for the Claude app; it did not connect"


#: TEST SEAM ONLY: the test suite's old local paths (`tests/conftest.py` sets it for a test session). False in the running app,
#: and nothing in the app, a setting or the environment changes it.
_LOCAL_FOR_TESTS = False
#: Said (once per process) when the retired switch is found set true.
RETIRED_WORDS = "LOCAL_REASONING_ENABLED ignored: reasoning runs on the Claude app (the switch is retired, 16 Dec 2026)"
_retired_said = False


def local_allowed() -> bool:
    """False in the running app: the local model never reasons. The retired switch `LOCAL_REASONING_ENABLED` is ignored (logged
    once); only the test seam `_LOCAL_FOR_TESTS` reaches the old local paths, for the test suite."""
    global _retired_said
    if getattr(settings, "local_reasoning_enabled", False) and not _retired_said:
        _retired_said = True
        log.warning(RETIRED_WORDS)
    return bool(_LOCAL_FOR_TESTS)


def on() -> bool:
    """True: Claude-only reasoning holds (the default)."""
    return not local_allowed()


def refuse_local(step: str | None = None) -> None:
    """Called first by a function that asks the LOCAL model to reason directly (not through a provider): under Claude-only it raises
    `reasoning_provider.LocalReasoningOff` (screen words `LOCAL_OFF_WORDS`) before anything is asked; through the test seam alone, nothing."""
    if on():
        from . import reasoning_provider as rp

        log.info(
            "claude_only: the local model was not asked to reason (step %s)",
            step or "unnamed",
        )
        raise rp.LocalReasoningOff("local reasoning is switched off")


def lane_on() -> bool:
    """The Claude app lane is switched on on this install (`AIM_MCP_HOST_ENABLED`)."""
    return bool(getattr(settings, "aim_mcp_host_enabled", False))


def app_provider(step: str | None = None):
    """The provider of a reasoning step under Claude-only: the connected Claude app, a background request that waits for the app
    when it is away (`claude_host.HostProvider`, feature REASONING)."""
    from . import claude_host

    # a review step's material can be long: the lane's longest wait for an answer (a request never stays on disk longer)
    return claude_host.HostProvider(
        claude_host.REASONING,
        step=step,
        interactive=False,
        timeout=claude_host.MAX_TIMEOUT,
    )


# ------------------------------------------------------------------ who is waiting (files: the server and a review's child see them)


def _waiting_dir(root: Path | None = None) -> Path:
    from . import claude_host

    return (Path(root) if root is not None else claude_host.queue_dir()) / "waiting"


def _pid_running(pid) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


@contextlib.contextmanager
def waiting(step: str | None, feature: str, root: Path | None = None):
    """Registers one waiter for as long as the block runs: {step, feature, since, pid}. Never document text or a name."""
    folder = _waiting_dir(root)
    path = folder / f"{uuid.uuid4().hex}.json"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"step": str(step or "")[:80], "feature": str(feature)[:40], "since": time.time(),
                                    "pid": os.getpid()}), encoding="utf-8")  # fmt: skip
    except OSError as exc:  # the notice is a display, never a reason to fail the step
        log.info("claude_only: waiting notice not written (%s)", type(exc).__name__)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def waiting_now(root: Path | None = None) -> list[dict]:
    """The steps waiting for the Claude app now. A notice left by a process that ended is removed."""
    folder = _waiting_dir(root)
    out: list[dict] = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(body, dict) or not _pid_running(body.get("pid")):
            path.unlink(missing_ok=True)
            continue
        out.append({"step": str(body.get("step") or ""), "feature": str(body.get("feature") or ""),
                    "since": body.get("since")})  # fmt: skip
    return out


def waiting_words(root: Path | None = None) -> str | None:
    """The plain sentence the screen shows while work waits for the app; None when nothing waits."""
    n = len(waiting_now(root))
    if not n:
        return None
    return f"{WAITING_WORDS} Waiting now: {n} AI step(s)."


def wait_for_app(root: Path | None = None, *, step: str | None = None, feature: str = "reasoning", stop=None,
                 limit: float | None = None, poll: float | None = None) -> bool:  # fmt: skip
    """Wait until the connected Claude app asks for work again. True when it is back; False when the lane was switched off, the
    caller's Stop was pressed (`stop()` true) or `limit` seconds passed. The running review's heartbeat is kept beating meanwhile
    (it is waiting, not hung)."""
    from . import claude_host, worker_review
    from .aim_review import host_queue

    root = Path(root) if root is not None else claude_host.queue_dir()
    if host_queue.host_alive(root):
        return True
    deadline = time.time() + float(WAIT_LIMIT_SECONDS if limit is None else limit)
    poll = float(POLL_SECONDS if poll is None else poll)
    with waiting(step, feature, root), worker_review.keep_beating():
        while time.time() < deadline:
            if not (
                claude_host.lane_on(feature)
                if feature in claude_host._SWITCH
                else lane_on()
            ):
                return False
            if stop is not None and _stopped(stop):
                return False
            if host_queue.host_alive(root):
                log.info("claude_only: the Claude app is back; step %s goes on", step)
                return True
            time.sleep(poll)
    return False


def _stopped(stop) -> bool:
    try:
        return bool(stop())
    except Exception as exc:  # noqa: BLE001 - a Stop that cannot be read is not a Stop
        log.debug("claude_only: the Stop could not be read (%s)", type(exc).__name__)
        return False


#: The general review's plan when the Claude app lane (AIM_MCP_HOST_ENABLED) is off: nothing else may answer (no paid API, no local).
APP_LANE_OFF_WORDS = (
    "the Claude app connection is switched off on this install, and the paid Claude API and the AI on this computer are not "
    "used for AI steps (Claude-only reasoning)"
)
#: The old method's AI reviewer: it answers only through the paid Claude API, which is not used; it has no Claude-app route.
OLD_AI_REVIEW_WORDS = (
    "the old AI reviewer runs only on the paid Claude API, which is not used (Claude-only reasoning); the general review runs "
    "on the Claude app"
)
#: The old method's rule check when its AI steps may not go to Claude for this paper: the code runs, the AI steps do not.
RULE_CHECK_CODE_ONLY = "its code checks run on this computer; its AI steps do not run (never on the AI on this computer)"


def rule_check_here(local_reasoning: bool) -> str:
    """The old method's words for a rule check kept on this computer: its code runs; its AI steps run here only with the way
    back on."""
    return "runs on this computer" if local_reasoning else RULE_CHECK_CODE_ONLY


#: The rule check's AI steps under Claude-only reasoning (`review_engine._rule_check_on_claude`).
RULE_CHECK_ON_APP = "its AI steps use the Claude app connected to this computer (Claude-only reasoning; no Claude API cost)"
RULE_CHECK_ON_INSTALL = "its AI steps use Claude where this install sets them to"


def rule_check_words(app: bool) -> str:
    """Where the old method's rule check sends its AI steps (`review_engine.Facts.local_reasoning` is LOCAL_REASONING_ENABLED)."""
    return RULE_CHECK_ON_APP if app else RULE_CHECK_ON_INSTALL


def local_refused(plan):
    """The old method's plan for a Local only choice: refused before the start, said plainly."""
    from .review_engine import AI_REVIEW, NOT_RUN, RULE_CHECK, Part

    plan.refused, plan.refused_code = LOCAL_CHOICE_OFF_WORDS, "LOCAL_REASONING_OFF"
    plan.parts = [
        Part(RULE_CHECK, NOT_RUN, "refused"),
        Part(AI_REVIEW, NOT_RUN, LOCAL_CHOICE_OFF_WORDS),
    ]
    return plan


def json_call(step: str, engine: str, shape: dict, cut_off: type[Exception]):
    """A reader's model call on the connected Claude app: `(call, None)`, or `(None, note)` when the run bars this step. `call(prompt)`
    sends one structured request (`shape`: json_schema, prompt_version, num_predict, num_ctx) through `app_provider` (the same
    send gate; it waits while the app is away) and returns its text; an answer cut off raises `cut_off`. The call carries `.engine`
    and `.model`. No stored answer is reused: an app answer is asked fresh, as on the Claude API."""
    from . import local_engine_bar
    from .reasoning_provider import Packet

    if local_engine_bar.refuses(step):  # named here, so the CRS line names this reader
        return None, local_engine_bar.NOTE
    provider = app_provider(step)

    def call(prompt: str) -> str:
        response = provider.reason(
            Packet(
                prompt=prompt,
                num_ctx=shape.get("num_ctx", 8192),
                num_predict=shape["num_predict"],
                temperature=0.0,
                json_schema=shape["json_schema"],
                step=step,
                prompt_version=shape["prompt_version"],
            )
        )
        if response.truncated:
            raise cut_off(response.text)
        return response.text

    call.engine = engine
    call.model = provider.requested_model
    return call, None
