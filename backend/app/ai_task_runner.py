"""The AI task runner (#644): small strict model tasks, run from a queue.

"AI reads, code checks" (owner decision 2026-10-08). A task is a short piece of
source text (about 300 words), one instruction, and a JSON schema. The model
reads; this module and the task's own `check` decide whether what it said can
be kept. Nothing here ever turns a failure into a guess:

  * INVALID, LATE OR EMPTY reply  -> state `could_not_read`, with the reason.
    The data is None. There is no default value and no "best effort" parse.
  * THE SCHEMA is sent in Ollama's `format` field (the engine enforces it), is
    checked again in code (`reasoning_provider.schema_errors`), and the task's
    own `check(data, source_text)` runs on top (for example "every quote is on
    the page"). A reply failing any of the three gets ONE retry that names what
    was wrong; a second failure is `could_not_read`.
  * A CACHE HIT makes no model call. The key is the task, its version, the
    model, the schema and the exact input, so a changed prompt version or a
    different model never reuses an old answer. Only `ok` results are cached,
    so a failure is retried next time.
  * THE MODEL IS A SETTING (`settings.ai_task_model`, qwen3.5:2b by default,
    qwen3.5:4b or a larger local model by changing the value). The same tasks
    run through the same runner with any model.

Gentle on the machine: ONE job at a time (`run_batch` refuses a second
concurrent batch); the model stays loaded between the tasks of one batch
(`keep_alive` "10m") and is unloaded at the end (0); the batch PAUSES, leaving
the queue untouched, while a chat answer is being produced (the user comes
first), while the test suite or the P1 run is going, or while less than
`ai_task_min_free_ram_gb` of memory is free.

Privacy: the only socket is `model_transport` (loopback Ollama), through
`reasoning_provider.OllamaProvider`. This module opens none, logs no source
text, and the queue and the cache live in the local database.

A13/#927: this docstring was stale. The review pipeline does call this now -
`ai_requirements.py` (`TASK`, `CLAUSE_TASK`) and `ai_applicability.py` (`TASK`)
both register a `TaskSpec` and run it through here, and `comparison.py` calls
into both of those as part of the live review flow. A task is added by
registering a `TaskSpec`; this module stays the shared runner underneath them.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, replace
from typing import Callable

from . import (
    ai_call_ledger,
    claude_spend,
    heavy_lock,
    local_engine_bar,
    model_transport,
    progress,
)
from .ai import output_limits
from .ai.json_reply import unfenced
from .config import settings
from .db import connect
from .reasoning_provider import (
    Packet,
    ProviderRefused,
    answer_model,
    schema_errors,
)

_log = logging.getLogger(__name__)

STATE_OK = "ok"
STATE_COULD_NOT_READ = "could_not_read"

#: Queue states. `queued` -> `running` -> `done` | `could_not_read`.
Q_QUEUED = "queued"
Q_RUNNING = "running"
Q_DONE = "done"
Q_COULD_NOT_READ = "could_not_read"

#: Attempts per task: the first, and ONE retry after an invalid reply.
MAX_ATTEMPTS = 2

#: A running job older than this (seconds) belongs to a dead process.
STALE_RUNNING_S = 15 * 60

#: Command-line fragments of the heavy jobs the queue steps aside for.
HEAVY_PROCESS_MARKERS = ("pytest", "run_p1.py")


@dataclass(frozen=True)
class TaskSpec:
    """One kind of task. Built by code; the model only ever fills the schema."""

    name: str
    #: Part of the cache key: change it when the instruction or schema changes.
    version: str
    instruction: str
    schema: dict
    #: Code check on the parsed reply and the source text. Returns a list of
    #: problems; an empty list means the reply can be kept.
    check: Callable[[dict, str], list[str]] | None = None
    num_predict: int = 400
    #: Corrective asks after a code rejection, on the Claude provider only (`division_claude`).
    claude_retries: int = 0
    #: LP3: the settings attribute of the engine setting that governs this task in a Claude-lane run (`own_engine`).
    #: None: it has none, so in such a run it does not run and says so (rule 1: no new way out).
    engine: str | None = None

    def prompt(self, text: str) -> str:
        return (f"{self.instruction.strip()}\n\nANSWER with one JSON object that matches the "
                f"schema and nothing else.\n\nTEXT:\n{text}\n")


@dataclass(frozen=True)
class TaskResult:
    task: str
    state: str
    #: The parsed reply when `state` is `ok`; always None otherwise.
    data: dict | None
    #: Why it could not be read (plain words); None when `ok`.
    reason: str | None
    model: str
    cached: bool = False
    attempts: int = 0
    #: What code rejected along the way, on the Claude provider: fixed wording, no text.
    rejected: tuple = ()
    #: The provider that answered ("claude" / "ollama", its `name`); None when none answered (LP3: where it ran).
    engine: str | None = None


TASKS: dict[str, TaskSpec] = {}


def register(spec: TaskSpec) -> TaskSpec:
    TASKS[spec.name] = spec
    return spec


# ------------------------------------------------------------------ the schema

def ensure_schema() -> None:
    conn = connect()
    with conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS ai_task_cache (
                key TEXT PRIMARY KEY, task TEXT NOT NULL, version TEXT NOT NULL,
                model TEXT NOT NULL, result_json TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS ai_task_queue (
                id TEXT PRIMARY KEY, task TEXT NOT NULL, input_text TEXT NOT NULL,
                ref TEXT, state TEXT NOT NULL, result_json TEXT, reason TEXT,
                model TEXT, attempts INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_ai_task_queue_state
                ON ai_task_queue (state, created_at);
        """)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ------------------------------------------------------------------ one task

def _key_of(name: str, version: str, model: str, schema: dict | None, text: str) -> str:
    material = "\x00".join([name, version, model, json.dumps(schema, sort_keys=True), text])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def cache_key(spec: TaskSpec, model: str, text: str) -> str:
    return _key_of(spec.name, spec.version, model, spec.schema, text)


# ------------------------------------------- raw local answers (reader, matcher)
#
# The datasheet reader and the AI matcher call the local engine with a prompt
# they build themselves, not through `run_task`. They reuse THIS table and
# THIS key shape (task, version, model, schema, exact input) for the raw
# answer text, so there is one cache, not two. A reuse is allowed only when
# every part of the key is unchanged: the prompt text (which carries the page
# text and the rule inputs), the prompt version, the model's identity and the
# answer schema. The reused text then goes through exactly the code gates a
# fresh answer goes through; the cache decides nothing.

#: How long a model's identity (tag + digest) is trusted before it is asked
#: for again. Short, so a model pulled mid-session is noticed within seconds.
IDENTITY_TTL_S = 30.0
_IDENTITY_MEMO: dict[str, tuple[float, str | None]] = {}


def model_identity(requested: str) -> str | None:
    """`tag@digest|ollama/<version>` of the local model and its engine as the
    engine reports them (`/api/tags`, `/api/version`), or None when it cannot be told - in which case nothing is cached or reused
    (a floating tag that was re-pulled must not reuse an old model's answer).
    The probe sends nothing derived from a document."""
    now = time.monotonic()
    hit = _IDENTITY_MEMO.get(requested)
    if hit is not None and now - hit[0] < IDENTITY_TTL_S:
        return hit[1]
    identity: str | None = None
    if local_engine_bar.active():
        return None  # not asked in a Claude-lane run; never remembered as the engine's answer
    try:
        tags = model_transport.get_json("/api/tags", timeout=3.0, required=False) or {}
        # The ENGINE's version joins the identity (order 205): a new Ollama can
        # read the same prompt differently, so it never reuses an old answer. An
        # engine that will not say its version has no identity (no reuse).
        info = model_transport.get_json("/api/version", timeout=3.0, required=False)
        version = str((info or {}).get("version") or "")
        for entry in tags.get("models") or []:
            names = {str(entry.get("name") or ""), str(entry.get("model") or "")}
            if requested in names or f"{requested}:latest" in names:
                digest = str(entry.get("digest") or "")
                if digest and version:
                    identity = (
                        f"{entry.get('name') or requested}@{digest}|ollama/{version}"
                    )
                break
    except Exception as exc:  # noqa: BLE001 - logged (type only); an unreachable engine means "no cache"
        _log.info(
            "model identity unavailable (%s); the answer cache is skipped",
            type(exc).__name__,
        )
    _IDENTITY_MEMO[requested] = (now, identity)
    return identity


def answer_cache_key(
    task: str,
    version: str,
    identity: str,
    schema: dict | None,
    prompt: str,
    nth: int = 0,
) -> str:
    """The key of one raw local answer. `nth` is which time this exact prompt
    has been asked in a row: a stability check asks the SAME question twice to
    see whether the model agrees with itself, and the second ask must be its
    own entry or the check would compare an answer with its own copy."""
    return _key_of(task, version, identity, schema, f"{nth}\x00{prompt}")


def cached_answer(key: str) -> str | None:
    """The stored raw answer for `key`, or None. Best effort: a database that
    cannot be read is a miss, never a failed read of the sheet."""
    try:
        ensure_schema()
        hit = _cache_get(key)
    except Exception as exc:  # noqa: BLE001 - logged (type only); the cache must never fail a review
        _log.info("answer cache unreadable (%s); asking the model", type(exc).__name__)
        return None
    text = hit.get("text") if isinstance(hit, dict) else None
    return text if isinstance(text, str) else None


def store_answer(key: str, task: str, version: str, identity: str, text: str) -> None:
    """Keep a raw answer that was already accepted as complete (not cut off).
    Local database only; best effort, like `cached_answer`."""
    try:
        ensure_schema()
        conn = connect()
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO ai_task_cache (key, task, version, model, result_json,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (key, task, version, identity, json.dumps({"text": text}), _now()),
            )
    except Exception as exc:  # noqa: BLE001 - logged (type only); the cache must never fail a review
        _log.info("answer cache not written (%s)", type(exc).__name__)


def _asked(task: str, model: str, ask: Callable[[], str]) -> str:
    """`ask()`, counted fresh once it answered, else failed (#1525)."""
    with ai_call_ledger.asking(task, model):
        return ask()


def reuse_or_ask(
    task: str,
    version: str,
    model: str,
    schema: dict | None,
    prompt: str,
    ask: Callable[[], str],
    *,
    asked: dict[str, int] | None = None,
    nth: int = 0,
    keep_if: Callable[[str], bool] | None = None,
) -> str:
    """The stored answer to this exact question, or `ask()` (and keep what it
    answers). ONE home for the reuse rule (order 163.3).

    A stored answer is reused only when ALL of these are unchanged: the prompt
    text (page text and rule inputs are in it), `version`, the model's identity
    (tag + digest, and the engine's version, as it reports them) and `schema`;
    `AI_ANSWER_REUSE_ENABLED=false` turns the whole reuse off. Anything different -
    or an engine whose identity cannot be told - calls `ask()` as before.
    `ask` raises on a failure, and a failure is never stored. `keep_if` stores
    only an answer the caller's own code check accepted. `asked` counts how
    often this prompt was asked through it (or `nth` says): each ask is its own
    entry, so a stability check that asks twice still compares two answers.
    The reused text is returned to the caller, whose gates run on it exactly as
    on a fresh one: the cache decides nothing.
    """
    if not settings.ai_answer_reuse_enabled:
        # reuse off (the final client test): nothing read, nothing kept
        return _asked(task, model, ask)
    identity = model_identity(model)
    if identity is None:
        return _asked(task, model, ask)
    if asked is not None:
        nth = asked.get(prompt, 0)
    key = answer_cache_key(task, version, identity, schema, prompt, nth)
    reused = cached_answer(key)
    if reused is not None:
        ai_call_ledger.reused(task, model)  # #1525: never counted as a call
        if asked is not None:
            asked[prompt] = nth + 1
        return reused
    text = _asked(task, model, ask)
    # Only an answer worth keeping uses up its slot: a malformed or empty one
    # is never stored, and the next ask of the prompt takes the same slot.
    if text and (keep_if is None or keep_if(text)):
        store_answer(key, task, version, identity, text)
        if asked is not None:
            asked[prompt] = nth + 1
    return text


def _cache_get(key: str) -> dict | None:
    row = connect().execute("SELECT result_json FROM ai_task_cache WHERE key = ?",
                            (key,)).fetchone()
    return json.loads(row["result_json"]) if row else None


def _cache_put(key: str, spec: TaskSpec, model: str, data: dict) -> None:
    conn = connect()
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO ai_task_cache (key, task, version, model, result_json,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (key, spec.name, spec.version, model, json.dumps(data, sort_keys=True), _now()))


#: How long the engine's list of installed models is trusted (seconds).
_TAGS_TTL_S = 60.0
_tags_cache: dict = {}
_logged: dict = {}


def _installed_tags() -> set[str] | None:
    """The tags the engine holds, or None when it cannot be asked. Cached."""
    now = time.monotonic()
    hit = _tags_cache.get("entry")
    if hit and now - hit[0] < _TAGS_TTL_S:
        return hit[1]
    if local_engine_bar.active():
        return None  # not asked in a Claude-lane run; never remembered as the engine's answer
    try:
        tags = model_transport.get_json("/api/tags", timeout=3.0)
        names = {str(m.get("name", "")) for m in (tags or {}).get("models", [])}
    except Exception as exc:  # noqa: BLE001 - "cannot ask" is the answer; logged, not guessed
        _log.info(
            "AI task model: the engine could not be asked (%s)", type(exc).__name__
        )
        names = None
    _tags_cache["entry"] = (now, names)
    return names


def _holds(names: set[str], tag: str) -> bool:
    return tag in names or (":" not in tag and f"{tag}:latest" in names)


def model_status() -> dict:
    """Which model the AI steps use, and whether that is the one configured.

    The configured tag (`ai_task_model`) is used when the engine holds it. When
    the engine does not, the step falls back to the installed reader model
    (`answer_model`) INSTEAD OF failing every task with a 404, and says so here.
    When the engine cannot be asked, or holds neither, the configured tag stays
    and the task reports it could not read (never a guess)."""
    configured = settings.ai_task_model
    names = _installed_tags()
    status = {
        "configured": configured,
        "used": configured,
        "fallback": False,
        "engine_asked": names is not None,
    }
    if names is None:
        return status
    if _holds(names, configured):
        _logged.clear()  # recovered: a later fall-back is a change worth one line
        return status
    if _holds(names, in_use := answer_model()):
        status.update(
            used=in_use,
            fallback=True,
            reason=f"{configured} is not installed on the engine",
        )
    else:
        status.update(
            reason=f"neither {configured} nor {in_use} is installed"
        )
    if _logged.get("reason") != status["reason"]:
        # Once per change, in the operator's log: never a silent fallback.
        _logged["reason"] = status["reason"]
        _log.warning(
            "AI review steps: %s; they run on %s", status["reason"], status["used"]
        )
    return status


def warnings() -> list[dict]:
    """The operator's warning (metrics format) when the AI steps' model is not
    the configured one, or cannot be had; empty when all is as configured."""
    status = model_status()
    if not status.get("reason"):
        return []
    tail = (
        f"They run on {status['used']} instead."
        if status["fallback"]
        else "They cannot read: the part-scope step holds what it could not read "
        "for the engineer, and the other steps report \"could not read\"."
    )
    return [
        {
            "severity": "warning",
            "code": "ai_steps_model",
            "document_id": None,
            "message": f"The AI review steps: {status['reason']}. {tail}",
        }
    ]


def model_in_use() -> str:
    return model_status()["used"]


def make_provider(model: str | None = None):
    """The task's engine: the connected Claude app under Claude-only reasoning (owner, 16 Dec 2026; `rp.local_provider`), the local
    model only with the way back `LOCAL_REASONING_ENABLED` on."""
    from . import claude_only
    from . import reasoning_provider as rp

    if claude_only.on():
        return claude_only.app_provider()
    return rp.local_provider(model or model_in_use(), timeout=float(settings.ai_task_timeout_s))


def _failed(spec: TaskSpec, model: str, reason: str, attempts: int = 0) -> TaskResult:
    return TaskResult(spec.name, STATE_COULD_NOT_READ, None, reason, model, False, attempts)


#: What a task says when a limit stopped its Claude call; a caller's loop stops on these.
STOPPED_BY_BUDGET = "the USD budget stopped the call"
STOPPED_BY_LIST = "the approved list stopped the call"
STOPPED_BY_LIMIT = "a limit stopped the call"
STOPPED_BY = (STOPPED_BY_BUDGET, STOPPED_BY_LIST, STOPPED_BY_LIMIT)


def _limit_words(exc: claude_spend.StopRun) -> str:
    if isinstance(exc, claude_spend.DocumentNotApproved):
        return STOPPED_BY_LIST
    if isinstance(exc, claude_spend.BudgetExceeded):
        return STOPPED_BY_BUDGET
    return STOPPED_BY_LIMIT


def own_engine(spec: TaskSpec):
    """(provider, None) or (None, why) for a task asked with no provider in a Claude-lane run (LP3, 17 Nov 2026): the task
    runs on the engine its OWN setting names (`spec.engine`) when `claude_for_task` allows it (the provider switch, the lane,
    the approved list; the same gates every Claude step passes, through `reader_transport` only). Otherwise it does not run,
    and `why` says plainly why (`local_engine_bar.why_not_claude`). The local engine is never loaded here."""
    from . import reasoning_provider as rp

    if spec.engine:
        claude = rp.claude_for_task(local_engine_bar.engine_value(spec.engine), step=f"ai_task:{spec.name}")
        if claude is not None:
            return claude, None
    return None, local_engine_bar.why_not_claude(spec.engine)


def run_task(spec: TaskSpec, text: str, *, provider=None, use_cache: bool = True) -> TaskResult:
    """Run one task. Never raises for a model problem; never guesses."""
    ensure_schema()
    if provider is None and local_engine_bar.active():
        provider, why = own_engine(spec)
        if provider is None:
            local_engine_bar.because(f"ai_task:{spec.name}", why)
            local_engine_bar.refuses(f"ai_task:{spec.name}")
            return _failed(spec, "not loaded", f"not run: {why}")
    provider = provider or make_provider()
    model = getattr(provider, "requested_model", None) or model_in_use()
    text = (text or "").strip()
    if not text:
        return _failed(spec, model, "there was no text to read")
    words = len(text.split())
    if words > settings.ai_task_max_words:
        return _failed(spec, model, f"the text is {words} words; a task reads at most "
                                    f"{settings.ai_task_max_words}. Split it into passages.")
    key = cache_key(spec, model, text)
    use_cache = use_cache and settings.ai_answer_reuse_enabled  # order 205: off = fresh
    # On Claude there is one store, behind the approved list and the ledger, and one ask:
    # a repeat read is local-only (`claude_answer_cache`; #1288).
    on_claude = getattr(provider, "name", "") == "claude"
    use_cache = use_cache and not on_claude
    if use_cache:
        hit = _cache_get(key)
        if hit is not None:
            ai_call_ledger.reused(f"ai_task:{spec.name}", model)  # #1525
            return TaskResult(spec.name, STATE_OK, hit, None, model, True, 0, engine=getattr(provider, "name", None))

    problems: list[str] = []
    rejected: list[str] = []
    allowed = 1 + spec.claude_retries if on_claude else MAX_ATTEMPTS
    for attempt in range(1, allowed + 1):
        prompt = spec.prompt(text)
        if problems:
            prompt += ("\nYour previous answer was rejected: " + "; ".join(problems[:5])
                       + ". Answer again with only valid JSON that fixes this.\n")
        packet = Packet(prompt=prompt, num_ctx=2048, num_predict=spec.num_predict,
                        json_schema=spec.schema, step=f"ai_task:{spec.name}",
                        prompt_version=spec.version)
        if on_claude:
            packet = replace(packet, keep_if=_code_accepts(spec, text))
        try:
            with ai_call_ledger.asking(packet.step, model):  # #1525
                response = provider.reason(packet)
        except claude_spend.StopRun as exc:
            # A limit, not a model problem: the service was never asked.
            return _failed(spec, model, _limit_words(exc), attempt)
        except ProviderRefused as exc:
            # A refusal, a timeout, an unreachable host: not an invalid reply,
            # so no retry here. The name of the failure is the reason.
            late = "timeout" in str(exc).lower()
            return _failed(spec, model, "the model did not answer in time" if late
                           else f"the model could not be reached ({_kind(exc)})", attempt)
        problems = _reply_problems(spec, response, text)
        if not problems:
            data = json.loads(unfenced(response.text))
            if use_cache:
                _cache_put(key, spec, model, data)
            done = TaskResult(spec.name, STATE_OK, data, None, model, False, attempt)
            return replace(done, rejected=tuple(rejected), engine=getattr(provider, "name", None))
        if on_claude:
            # Only code's rejection earns a second ask.
            if _shape_problems(spec, response):
                break
            rejected += problems
    why = "the reply was not valid: " + "; ".join(problems[:3])
    return replace(_failed(spec, model, why, allowed), rejected=tuple(rejected))


def _kind(exc: BaseException) -> str:
    # The type only. The message can carry a prompt fragment, which is
    # document text and must not reach a log or a stored reason.
    return type(exc.__cause__ or exc).__name__


def _code_accepts(spec: TaskSpec, text: str) -> Callable[[str], bool]:
    """A stored Claude answer must pass the task's code check, kept or served."""

    def accepts(reply: str) -> bool:
        try:
            data = json.loads(unfenced(reply))
        except ValueError:
            return False
        return isinstance(data, dict) and not (spec.check and spec.check(data, text))

    return accepts


def _reply_problems(spec: TaskSpec, response, text: str) -> list[str]:
    """Everything wrong with a reply: empty, cut off, not JSON, off schema, or
    failing the task's own code check. Empty list = keep it."""
    problems = _shape_problems(spec, response)
    if problems:
        return problems
    data = json.loads(unfenced(response.text))
    return [str(p) for p in spec.check(data, text)] if spec.check is not None else []


def _shape_problems(spec: TaskSpec, response) -> list[str]:
    """What is wrong with the reply itself, before any code check of what it says."""
    # #456: the cap is checked FIRST, by the one vocabulary both engines map
    # to - a reply cut off at zero text is "truncated", not "empty".
    state = output_limits.state_of_response(response)
    if state == output_limits.TRUNCATED:
        return ["the reply was cut off before it ended"]
    if state == output_limits.UNKNOWN:
        return ["the reply was empty"]
    try:
        data = json.loads(unfenced(response.text))
    except ValueError:
        return ["the reply was not JSON"]
    if not isinstance(data, dict):
        return ["the reply was not a JSON object"]
    errors = list(getattr(response, "schema_errors", None) or schema_errors(response.text, spec.schema))
    return [str(e) for e in errors]


# ------------------------------------------------------------------ the queue

def enqueue(task: str, text: str, *, ref: str | None = None) -> str:
    if task not in TASKS:
        raise KeyError(f"unknown AI task {task!r}; register it first")
    ensure_schema()
    job_id = uuid.uuid4().hex
    now = _now()
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO ai_task_queue (id, task, input_text, ref, state, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)", (job_id, task, text, ref, Q_QUEUED, now, now))
    return job_id


def job(job_id: str) -> dict | None:
    ensure_schema()
    row = connect().execute(
        "SELECT id, task, ref, state, result_json, reason, model, attempts, updated_at"
        " FROM ai_task_queue WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        return None
    out = dict(row)
    out["data"] = json.loads(out.pop("result_json")) if out.get("result_json") else None
    return out


def counts() -> dict[str, int]:
    ensure_schema()
    rows = connect().execute("SELECT state, COUNT(*) AS n FROM ai_task_queue GROUP BY state")
    return {r["state"]: r["n"] for r in rows}


def _recover_stale() -> None:
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - STALE_RUNNING_S))
    conn = connect()
    with conn:
        conn.execute("UPDATE ai_task_queue SET state = ?, updated_at = ? WHERE state = ?"
                     " AND updated_at < ?", (Q_QUEUED, _now(), Q_RUNNING, cutoff))


def _claim_next() -> dict | None:
    conn = connect()
    with conn:
        row = conn.execute("SELECT id, task, input_text FROM ai_task_queue WHERE state = ?"
                           " ORDER BY created_at, rowid LIMIT 1", (Q_QUEUED,)).fetchone()
        if row is None:
            return None
        conn.execute("UPDATE ai_task_queue SET state = ?, updated_at = ? WHERE id = ?",
                     (Q_RUNNING, _now(), row["id"]))
    return dict(row)


def _finish(job_id: str, result: TaskResult) -> None:
    conn = connect()
    with conn:
        conn.execute(
            "UPDATE ai_task_queue SET state = ?, result_json = ?, reason = ?, model = ?,"
            " attempts = ?, updated_at = ? WHERE id = ?",
            (Q_DONE if result.state == STATE_OK else Q_COULD_NOT_READ,
             json.dumps(result.data, sort_keys=True) if result.data is not None else None,
             result.reason, result.model, result.attempts, _now(), job_id))


# ------------------------------------------------------------------ the gate

def heavy_work_running() -> str | None:
    """Name of a test run or P1 run on this machine (other than this process),
    or None. Read from the process list: nothing to wire into those jobs."""
    import os

    import psutil
    me = os.getpid()
    try:
        for proc in psutil.process_iter(["pid", "cmdline"]):
            if proc.info["pid"] == me:
                continue
            line = " ".join(proc.info.get("cmdline") or ())
            for marker in HEAVY_PROCESS_MARKERS:
                if marker in line:
                    return marker.replace(".py", "")
    except psutil.Error as exc:
        _log.warning("the process list could not be read (%s); heavy work is assumed absent",
                     type(exc).__name__)
    return None


def free_ram_bytes() -> int:
    import psutil
    return int(psutil.virtual_memory().available)


def pause_reason(*, chat_active: int | None = None, heavy: str | None = "probe",
                 free_ram: int | None = None) -> str | None:
    """Why the queue must wait right now, or None. The user comes first."""
    active = progress.active_count() if chat_active is None else chat_active
    if active:
        return "a chat answer is being produced"
    heavy_name = heavy_work_running() if heavy == "probe" else heavy
    if heavy_name:
        return f"{heavy_name} is running"
    queued = heavy_lock.waiters()
    if queued:
        # Another heavy job (P1, a test run) is queued for the machine; a batch
        # that can pause steps aside rather than make it wait (#680).
        return f"{queued[0].get('kind', 'a heavy job')} is waiting for the machine"
    free = free_ram_bytes() if free_ram is None else free_ram
    floor = settings.ai_task_min_free_ram_gb * 1_000_000_000
    if free < floor:
        return (f"only {free / 1e9:.1f} GB of memory is free "
                f"(needs {settings.ai_task_min_free_ram_gb:g} GB)")
    return None


# ------------------------------------------------------------------ the batch

_batch_lock = threading.Lock()


def _unload(provider) -> None:
    """Free the model's memory: a request with keep_alive 0."""
    model = getattr(provider, "requested_model", None) or model_in_use()
    try:
        with model_transport.keep_alive_override(0):
            model_transport.post_json("/api/generate", {"model": model, "prompt": "", "stream": False},
                                      timeout=30.0)
    except Exception as exc:  # noqa: BLE001 - unloading is a courtesy, never a failure of the batch
        _log.warning("the AI task model could not be unloaded (%s)", type(exc).__name__)


def run_batch(*, provider=None, limit: int | None = None, pause=None, unload=None) -> dict:
    """Run queued tasks ONE AT A TIME until the queue is empty, `limit` tasks
    have run, or the machine needs to be left alone.

    Returns {"ran", "ok", "could_not_read", "cached", "paused", "remaining"};
    `paused` is the plain reason the batch stopped early, else None. A paused
    queue loses nothing: its jobs stay `queued`.
    """
    ensure_schema()
    pause = pause or pause_reason
    if not _batch_lock.acquire(blocking=False):
        return {"ran": 0, "ok": 0, "could_not_read": 0, "cached": 0,
                "paused": "another batch is already running", "remaining": counts().get(Q_QUEUED, 0)}
    summary = {"ran": 0, "ok": 0, "could_not_read": 0, "cached": 0, "paused": None}
    provider = provider or make_provider()
    # The shared heavy-job lock (#680): a batch is a heavy job like P1 and the
    # test run, so it takes the same lock, and does not start while one is held.
    lock = heavy_lock.try_acquire("ai_batch", owner="ai task batch")
    if lock is None:
        _batch_lock.release()
        return {**summary, "paused": f"{heavy_lock.describe(heavy_lock.read())}",
                "remaining": counts().get(Q_QUEUED, 0)}
    called_model = False
    try:
        _recover_stale()
        with model_transport.keep_alive_override(settings.ai_task_batch_keep_alive):
            while limit is None or summary["ran"] < limit:
                reason = pause()
                if reason:
                    summary["paused"] = reason
                    break
                claimed = _claim_next()
                if claimed is None:
                    break
                spec = TASKS.get(claimed["task"])
                if spec is None:
                    result = TaskResult(claimed["task"], STATE_COULD_NOT_READ, None,
                                        "this kind of task is not registered",
                                        getattr(provider, "requested_model", ""), False, 0)
                else:
                    result = run_task(spec, claimed["input_text"], provider=provider)
                _finish(claimed["id"], result)
                summary["ran"] += 1
                summary["cached"] += 1 if result.cached else 0
                called_model = called_model or (not result.cached and result.attempts > 0)
                summary["ok" if result.state == STATE_OK else "could_not_read"] += 1
    finally:
        lock.release()
        _batch_lock.release()
        if called_model:
            (unload or _unload)(provider)
    summary["remaining"] = counts().get(Q_QUEUED, 0)
    return summary
