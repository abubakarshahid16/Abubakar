"""The chat's model lane: which engine answers, what it is told, what it costs.

OWNER DECISION 2026-09-24/25: the Claude API is the chat's reader and reasoner,
through the one approved transport (`reader_transport`, via
`reasoning_provider.ClaudeProvider`) and under the USD caps `claude_spend`
enforces BEFORE each call. The local Ollama engine stays the offline fallback.
Which one answers is decided by `reasoning_provider.get_provider` - Claude only
when REASONING_PROVIDER=claude AND both standards-reader egress flags AND a key
are set - and the reader may narrow it to the local engine per question.
Under REASONING_PROVIDER=per_task the chat has its OWN engine setting (`chat_model_engine`): Claude is offered, and answers,
only when it says claude AND the reader chose Claude for that request ("auto" stays local). They
can never widen it: choosing Claude when it is not configured still gets the
local engine, and the answer says which engine wrote it.

CONVERSATION MEMORY, AND WHAT IT IS NOT. The model is shown the recent turns of
the conversation so "that", "in points" and "more detail" mean something. It
is shown them as CONTEXT, never as a source: retrieval still reads documents
only (`chat.resolve_followup` uses earlier USER questions and nothing else), a
document claim still has to cite a passage retrieved for THIS question, and the
prompt says outright that the conversation may not be cited. So a wrong earlier
answer can shape the wording of the next one but cannot become its evidence -
the guarantee `chat.py` states is kept where it matters, at the citation.

PERMISSIONS FIRST. History is read through `chat.get_messages`, which withholds
every assistant turn citing a document the caller can no longer read, and a
withheld turn is dropped here entirely - its placeholder text is not sent
either. The filtering happens before a single character is assembled.
"""
from __future__ import annotations

import logging
import re

from . import answer_model_choice, claude_spend, model_transport
from . import reasoning_provider as rp
from .ai import output_limits
from .config import settings

log = logging.getLogger(__name__)

#: The budget step every chat call is charged to in the Claude ledger.
CHAT_STEP = "chat"
#: A technical query's draft answer (its own lane, not chat's): `answer.answer(model=TQ_DRAFT)`. Claude only when the step's OWN engine
#: setting (`technical_query_draft_engine`) says claude and the lane is open; otherwise the local model.
TQ_DRAFT = "technical_query_draft"

#: A turn's text is cut to this many characters before it enters the history,
#: so one long quoted passage cannot crowd out every other turn.
TURN_CHARS = 1200

#: Characters per token for the history budget. Generous (English runs nearer
#: four), so the budget errs towards sending less.
CHARS_PER_TOKEN = 3

LOCAL = "local"
CLAUDE = "claude"
#: What the reader may ask for. "auto" is the configured default.
PREFERENCES = ("auto", CLAUDE, LOCAL)


def _gate() -> tuple[str | None, str]:
    """(code, why) for the chat's Claude lane: None when Claude may be used in chat.

    Under `REASONING_PROVIDER=per_task` the chat asks its OWN engine setting
    (`chat_model_engine`), like every other step that has one; under `claude` and
    `ollama` the master switch answers exactly as before (`claude_unavailable`)."""
    if rp._provider_setting() == rp.PER_TASK:
        return rp.claude_unavailable_for_task(settings.chat_model_engine)
    return rp.claude_unavailable()


def claude_ready() -> tuple[bool, str]:
    """Whether the Claude lane is configured for chat, and if not, why (never the key)."""
    if rp._provider_setting() == rp.PER_TASK:
        code, why = _gate()
        return code is None, why
    return rp.claude_available()


def claude_will_answer(preference: str | None) -> bool:
    """Whether a request with this preference would be answered by Claude. Under `per_task` Claude answers
    ONLY when the reader chose it; "auto" stays local (the reader picks per request)."""
    if preference == LOCAL:
        return False
    if preference == CLAUDE and _host_ready():
        return True
    if preference == CLAUDE and (_app_lane_on() or _bound_to_app()):
        return False  # chat's route to Claude is the connected app: when it is away the local model answers, never the paid API
    if not claude_ready()[0]:
        return False
    return preference == CLAUDE or rp._provider_setting() != rp.PER_TASK


def _bound_to_app() -> bool:
    """This chat turn was bound to the connected Claude app when it started (`chat_continuation.app_turn`, W19)."""
    from . import chat_continuation

    return chat_continuation.current_app_turn() is not None


def _app_lane_on() -> bool:
    """Chat's route to Claude is the connected Claude app (its switches are on), whether or not the app is connected now. Then a
    Claude request never falls through to the paid API (owner C.1, 6 Dec: Claude is the default only through the app, USD 0)."""
    from . import claude_host

    try:
        return bool(claude_host.lane_on(claude_host.CHAT))
    except Exception as exc:  # noqa: BLE001 - unknown lane state: the API rule as before
        log.debug("chat_model: app lane state unreadable (%s)", type(exc).__name__)
        return False


def _host_ready() -> bool:
    """Chat's own MCP lane is on and the Claude app is connected (`claude_host`)."""
    from . import claude_host

    return claude_host.ready(claude_host.CHAT)[0]


#: Plain words a reader may see, in the picker, for each closed reason. Never a setting
#: name or value, never the key.
_PICKER_WORDS = {
    rp.UNAVAILABLE_PROVIDER_OFF: "Claude is switched off on this computer.",
    rp.UNAVAILABLE_TASK_LOCAL: "Claude is switched off for chat on this computer.",
    rp.UNAVAILABLE_EGRESS_OFF: "Claude access is switched off in the settings.",
    rp.UNAVAILABLE_KEY_MISSING: "No Claude key is set on this computer.",
}


def _local_review_note() -> str | None:
    """While a local AI review holds the computer the Local model still answers, but may be slower (they share the local engine)."""
    try:
        from . import agent_review_local

        return agent_review_local.LOCAL_REVIEW_NOTE if agent_review_local.review_running() else None
    except Exception as exc:  # noqa: BLE001 - the menu must still render
        log.debug("chat_model: local review state unreadable (%s)", type(exc).__name__)
        return None


#: How long a credit refusal hides Claude in Chat's picker when nothing has succeeded since (review of update 12, N6: Chat
#: cannot itself make the call that would clear it, so after a top-up the picker offers Claude again within this many minutes;
#: a refusal on that call hides it again).
CREDIT_REFUSAL_MINUTES = 15


def credit_refused_now(minutes: int = CREDIT_REFUSAL_MINUTES) -> bool:
    """True when, within the last `minutes`, the LATEST Claude call that reached the API was refused for no credit and no later
    call succeeded (the review plan's rule, M4: a later success clears it at once; credit may have been added). Read from the
    spend ledger's own lines: a refusal is a line whose reason or finish ends with `claude_spend.NO_CREDIT`, a success a settled
    line not marked failed; a cache hit or a reservation is neither. Read only."""
    from datetime import UTC, datetime, timedelta

    since = (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    for line in reversed(claude_spend._raw_lines()):
        if str(line.get("at") or "") < since:
            return False
        if line.get("cached"):
            continue
        said = str(line.get("reason") or line.get("finish_reason") or "")
        if said.endswith(":" + claude_spend.NO_CREDIT):
            return True
        if line.get("settles") and not said.startswith("failed:"):
            return False
    return False


def _credit_refused() -> bool:
    """`credit_refused_now`; never raises: an unreadable ledger never hides Claude (the call itself still says why)."""
    try:
        return credit_refused_now()
    except Exception as exc:  # noqa: BLE001 - the menu must still render
        log.debug("chat_model: credit state unreadable (%s)", type(exc).__name__)
        return False


def _no_credit_words() -> str:
    from . import aim_review_gate

    return aim_review_gate.NO_CREDIT_WORDS


def available_models() -> dict:
    """What the composer's Model menu may offer - only what can actually run.

    The local engine is listed as available because it is the configured
    fallback; whether Ollama is up is a health question answered elsewhere
    (System Health), and a model that is down is reported on the answer.

    Claude is listed with the reason in plain words when it cannot be used.
    Under `per_task` the default stays the local model when Claude is offered only
    through the paid Claude API: the reader chooses Claude per request. Claude through
    the connected Claude app (MCP, the subscription, USD 0) is the DEFAULT when the app is
    ready (owner correction C.1, 6 Dec 2026: "Default Chat ... to the smartest authorized
    Claude engine. Clearly identify the actual engine."); the reader can still narrow to
    the local model, and the picker names the model the app last reported.
    """
    try:
        code, _why = _gate()
    except Exception as exc:  # noqa: BLE001 - the menu must still render
        log.debug("chat_model: Claude reason unreadable (%s)", type(exc).__name__)
        code = rp.UNAVAILABLE_PROVIDER_OFF
    ok = code is None
    api_default = ok and rp._provider_setting() != rp.PER_TASK  # the owner set Claude as the server's own engine
    via_app = _host_ready()
    if via_app:  # the Claude app connected to this computer answers chat (no API credit used)
        code, ok = None, True
    app_away = not via_app and _app_lane_on()  # the app is chat's Claude route but is away: Claude cannot answer now
    refused = ok and not via_app and not app_away and _credit_refused()
    if refused:  # the last Claude call was refused for no credit and nothing has succeeded since: not offered until it does
        ok = False
    if app_away:  # every Claude request would be answered locally (`provider`): never offer it as if it could answer
        ok = False
    models = [
        {"id": CLAUDE, "label": "Claude", "model": _app_model_safe() if via_app else settings.claude_reasoning_model,
         "available": ok, "via": "app" if via_app else "api",
         "reason": None if ok else _no_credit_words() if refused
         else _APP_AWAY_PICKER if app_away
         else _PICKER_WORDS.get(code, "Claude cannot be used on this computer right now.")},
        {"id": LOCAL, "label": "The AI on this computer", "model": answer_model_choice.name(),
         "available": True, "reason": _local_review_note()},
    ]
    from . import claude_only

    if claude_only.on():  # Claude-only reasoning (owner, 16 Dec 2026): the AI on this computer is not offered; Claude is the one choice
        models = [m for m in models if m["id"] != LOCAL]
        return {"default": CLAUDE, "models": models}
    # The connected app (USD 0) is pre-selected (owner C.1, 6 Dec); the paid API lane is pre-selected only when the server's own
    # engine is Claude. What a request may carry is unchanged: chat's own per-request selection and gates (rule 1).
    return {"default": CLAUDE if (via_app or api_default) and ok else LOCAL,
            "models": models}


#: Shown when the connected Claude app has not yet said which model answers (it names it on every answer).
APP_MODEL_UNNAMED = "the model the Claude app names on each answer"


def _app_model_safe() -> str:
    """`_app_model`, never raising into the menu."""
    try:
        return _app_model()
    except Exception as exc:  # noqa: BLE001 - the menu must still render
        log.debug("chat_model: app model unreadable (%s)", type(exc).__name__)
        return APP_MODEL_UNNAMED


def _app_model() -> str:
    """The model the connected Claude app reported on its newest answer (`logs/mcp-usage.jsonl`: counts and model only),
    never a configured guess; `APP_MODEL_UNNAMED` until it has named one."""
    import json
    from pathlib import Path

    from . import claude_host

    try:
        path = Path(settings.data_dir) / "logs" / "mcp-usage.jsonl"
        with path.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))
            tail = f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return APP_MODEL_UNNAMED
    for line in reversed(tail):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):  # a line that is valid JSON but not an object is skipped, never raised into the menu
            continue
        tag = str(row.get("model") or "")
        name = tag.removeprefix(claude_host.MODEL_PREFIX).strip()
        if name:
            return name[:80]
    return APP_MODEL_UNNAMED


def provider(preference: str | None = None) -> rp.ReasoningProvider:
    """The engine for this answer. A preference can only NARROW to local.

    Under `per_task` Claude is built only for an explicit "claude" request on a
    chat whose own engine setting says claude; it goes through the same
    `ClaudeProvider` (`reader_transport`, `claude_spend` caps, the approved and
    block lists at call time) as under `claude`.

    CLAUDE-ONLY REASONING (owner, 16 Dec 2026; `claude_only`): chat's answers are written by the connected Claude app only. A turn
    that would use the local model (a person's Local choice, or a turn the app could not take) is refused in plain words
    (`rp.LocalOffProvider`): a Local choice is never turned into a Claude request, and the local model does not answer. Every
    other preference is chat's app lane, also while the app is away (it then says it is not connected; never a local answer).
    A technical query's draft keeps its own lane (`TQ_DRAFT`, unchanged here)."""
    from . import claude_only

    if claude_only.on() and preference != TQ_DRAFT:
        if (preference or "auto") == LOCAL:
            return rp.LocalOffProvider()
        from . import claude_host

        return claude_host.HostProvider(claude_host.CHAT, step=CHAT_STEP)
    if (preference or "auto") == LOCAL:
        return rp.OllamaProvider()
    if preference == TQ_DRAFT:
        # the Claude app connected through MCP first (USD 0, the owner's subscription; package 007), then the Claude API lane
        from . import claude_host

        # CLAUDE ONLY (owner, 16 Dec 2026): while the app lane is on, ONLY the app; when it dropped since the route's check, the request
        # is refused at once (`HostProvider`: not connected) and the reply waits for the app, never the paid API (#2294 review A)
        if claude_host.lane_on(claude_host.TECHNICAL_QUERY) or claude_host.ready(claude_host.TECHNICAL_QUERY)[0]:
            # a whole reply read from up to 30 sources takes the app 3 to 4 minutes, and one took more than the 5 every request has: it was
            # given up while the app was still writing, and the query had no reply (23 Dec 2026). A reply may take twice as long.
            return claude_host.HostProvider(claude_host.TECHNICAL_QUERY, step=TQ_DRAFT, timeout=2 * settings.claude_host_task_timeout_seconds)
        if rp.claude_unavailable_for_task(settings.technical_query_draft_engine)[0] is None:
            return rp.ClaudeProvider(settings.claude_reasoning_model, step=TQ_DRAFT)
        return rp.OllamaProvider()
    if preference == CLAUDE:  # the reader chose Claude: the Claude app connected through MCP first, when chat's lane is on
        from . import claude_host

        if claude_host.ready(claude_host.CHAT)[0]:
            return claude_host.HostProvider(claude_host.CHAT, step=CHAT_STEP)
        if _app_lane_on() or _bound_to_app():
            # the app is chat's Claude route but is away now (or its switch went off during a turn bound to it, W19): the local
            # model, never a silent paid-API answer, and never the API with the app lane's history
            return rp.OllamaProvider()
    if rp._provider_setting() == rp.PER_TASK:
        if preference == CLAUDE and _gate()[0] is None:
            return rp.ClaudeProvider(settings.claude_reasoning_model, step=CHAT_STEP)
        return rp.OllamaProvider()
    return rp.get_provider("reasoning", step=CHAT_STEP)


def engine_name(preference: str | None = None) -> str:
    """Which engine this answer used, as `rp.CLAUDE` or `rp.OLLAMA`.

    Stored on a failed answer so the screen can say WHICH engine failed. Never
    raises: a failure notice must not itself fail."""
    try:
        return rp.CLAUDE if isinstance(provider(preference), rp.ClaudeProvider) else rp.OLLAMA
    except Exception as exc:  # noqa: BLE001 - reporting must not crash
        log.debug(
            "chat_model: reasoning provider could not be read (%s)", type(exc).__name__
        )
        return rp.OLLAMA


#: Plain words for each closed reason `reasoning_provider.claude_unavailable`
#: gives. Written here, never taken from the exception or the settings text:
#: the notice is shown to the reader and must not carry a setting value.
_UNAVAILABLE_WORDS = {
    rp.UNAVAILABLE_PROVIDER_OFF: "the system is not set up to use Claude",
    rp.UNAVAILABLE_EGRESS_OFF: "Claude access is switched off in the settings",
    rp.UNAVAILABLE_KEY_MISSING: "no Claude key is set",
    rp.UNAVAILABLE_TASK_LOCAL: "Claude is switched off for chat on this computer",
}


def unavailable_words() -> str | None:
    """Why Claude cannot be used right now, in plain words; None when it can
    be used or the cause cannot be read. Never raises, never the key."""
    if _app_lane_on() and not _host_ready():  # chat's Claude route is the app, and it is away: say so, not the API's state
        return APP_AWAY_WORDS
    try:
        code, _why = _gate()
    except Exception as exc:  # noqa: BLE001 - reporting must not crash
        log.debug("chat_model: Claude reason unreadable (%s)", type(exc).__name__)
        return None
    return _UNAVAILABLE_WORDS.get(code) if code else None


#: The picker's reason when chat's Claude route is the connected app and the app is not connected now.
_APP_AWAY_PICKER = "The Claude app on this computer is not connected; open it to use Claude."

#: The cause when chat's Claude route is the connected app and the app is not connected now.
APP_AWAY_WORDS = "the Claude app on this computer is not connected"


def fallback_words(exc: BaseException | None) -> str | None:
    """The plain-words cause of a Claude call that failed before it could be
    used (`chat_claude_first`). Classified by TYPE only - the exception text
    can carry a spend figure or a provider message and is not repeated."""
    if exc is None:
        return None
    if isinstance(exc, claude_spend.DocumentNotApproved):
        if getattr(exc, "app_words", None):  # refused inside a request to the connected app: never a "cloud" approval
            return "a document here may not be read by the Claude app on this computer (blocked or outside your access)"
        # #806 S3, the planner's wording: the local model answers instead.
        return "a document here is not approved for the cloud model"
    if isinstance(exc, claude_spend.BudgetExceeded):
        return "the Claude spending cap would be exceeded"
    from .claude_host import HostRefused

    if isinstance(exc, HostRefused):  # busy and away told apart (live test of 16 Dec 2026: a busy app was called "not connected")
        if "not connected" in str(exc):
            return "the Claude app is not connected to this computer"
        if "in time" in str(exc):
            return "the Claude app was busy and did not answer in time; ask again when it is free"
        return "the Claude app connected to this computer did not answer (closed or busy)"
    return "the Claude call failed"


def fallback_notice(result: dict, cause: str | None) -> str | None:
    """The notice of a turn whose Claude call was refused or failed before it could be used (`cause`: `fallback_words`), when
    nothing else says so (rule 4: never silent about which engine answered; review of #2161). None when Claude was not tried
    (`cause` None: a Local only turn), when `provider_note` already says it, or when another engine than the local model wrote
    the answer. "Made on this computer" only for an answer the local model wrote; a result with no answer (a refusal, a
    canned reply) says only that Claude was not used."""
    if not cause or result.get("provider_note"):
        return None
    provider = result.get("provider")
    if provider == rp.OLLAMA and result.get("answer"):
        return f"Claude was not used for this answer ({cause}); it was made on this computer."
    if provider in (None, "", rp.OLLAMA):  # no answer was written (a refusal, a canned reply): nothing was "made"
        return f"Claude was not used for this question ({cause})."
    return None


def downgrade_fields(preference: str | None, result: dict, cause: str | None = None) -> dict:
    """What an answer must say when the reader chose Claude and the LOCAL
    model produced it (audit 101).

    `get_provider` hands back the local engine whenever Claude cannot be used
    and the answer looked like any other. `{}` when the reader did not ask for
    Claude, or the answer was not written by the local model (a Claude answer,
    a metadata count, a canned reply carry no `provider` of "ollama"). The
    reason is the real cause: `cause` when the caller saw one (a Claude call
    that failed), else what the configuration says right now, else the plain
    "Claude was not used". It never changes WHICH engine answers."""
    if preference != CLAUDE or result.get("provider") != rp.OLLAMA:
        return {}
    why = cause or unavailable_words()
    lead = f"Claude was not available ({why})" if why else "Claude was not used"
    ending = ("this answer was written by the local model." if result.get("answer")
              else "the local model was used instead.")
    return {"requested_provider": CLAUDE, "provider_note": f"{lead}; {ending}"}


# ----------------------------------------------------------------- history

#: Answers that are code's words about the library: a records answer (`chat_records`) and a library count (`chat_counts`, `corpus`,
#: `chat_library_counts`, input_kind corpus_question).
CODE_ONLY_KINDS = ("records_question",)
COUNTED_KINDS = ("corpus_question",)


def counted_answer(message: dict | None) -> bool:
    """The answer is the library's counts, or used them (payload `library_counted`: the app called library_counts)."""
    payload = (message or {}).get("payload") or {}
    return payload.get("input_kind") in COUNTED_KINDS or bool(payload.get("library_counted"))


def previous_text(message: dict | None, *, app_lane: bool = False) -> str | None:
    """THE ONLY way code reads an earlier turn's text for a model (history, a rework, an action on the answer): None when no model
    may read it. Withheld answers (a document the caller may no longer open) and records answers never go; the library's counts (and
    an answer that used them) go only to the connected Claude app (`app_lane`), never to the Claude API or another lane.
    `tests/test_o14_chat_library_counts.py` fails on a new reader of an earlier answer's text that does not come through here."""
    if not message:
        return None
    payload = message.get("payload") or {}
    if payload.get("withheld") or payload.get("input_kind") in CODE_ONLY_KINDS:
        return None
    if counted_answer(message) and not app_lane:
        return None
    return message.get("text") or ""

def history(conversation_id: str, *, allowed_document_ids: frozenset[str],
            before_ordinal: int | None = None, from_ordinal: int | None = None,
            max_turns: int | None = None, token_budget: int | None = None, ids_out: set[str] | None = None,
            app_lane: bool = False) -> list[dict]:
    """The recent turns the model may see, oldest first, as {role, text}.

    Read through `chat.get_messages` - permissions applied there, withheld
    turns dropped here. Newest turns are kept first when the budget runs out,
    because the nearest turn is the one "that" points at. `before_ordinal`
    excludes the turn being answered and anything after it. `ids_out`: filled with the documents the KEPT turns refer to (what the
    returned history really carries), for the send gate's declaration. Each earlier answer passes `previous_text` (`app_lane`: the
    turn is bound to the connected Claude app).
    """
    from . import chat

    max_turns = settings.chat_history_turns if max_turns is None else max_turns
    budget_chars = (settings.chat_history_token_budget if token_budget is None
                    else token_budget) * CHARS_PER_TOKEN
    turns = []
    # W19 P9-2 (CHAT_ANSWER_SHAPE_ENABLED on): an earlier answer keeps its lines (a table, a visual), so a turn may be longer, never
    # more than half the history's budget (a small local budget keeps the old per-turn size); off: TURN_CHARS, as before
    turn_limit = max(TURN_CHARS, min(TURN_CHARS_KEPT, budget_chars // 2)) if _lines_kept() else TURN_CHARS
    for message in chat.get_messages(conversation_id, allowed_document_ids=allowed_document_ids):
        if before_ordinal is not None and message["ordinal"] >= before_ordinal:
            continue
        if from_ordinal is not None and message["ordinal"] < from_ordinal:
            continue  # the turns before the one a follow-up works on are not read
        if previous_text(message, app_lane=app_lane) is None:
            continue
        text = _turn_text(message, turn_limit)
        if text:
            turns.append({"role": message["role"], "text": text, "_payload": message.get("payload")})
    kept: list[dict] = []
    used = 0
    for turn in reversed(turns[-max_turns:] if max_turns else []):
        if used + len(turn["text"]) > budget_chars:
            break
        kept.append(turn)
        used += len(turn["text"])
    if ids_out is not None:
        for turn in kept:
            ids_out |= chat.referenced_document_ids(turn.get("_payload") or {})
    return [{"role": t["role"], "text": t["text"]} for t in reversed(kept)]


#: A citation marker from an EARLIER answer. It pointed at that answer's
#: sources, not this one's; left in, the model reads "[S1]" in the history as
#: if it named the first source it is about to be given.
_OLD_CITATION = re.compile(r"\s*\[S\d+\]")


#: W19 P9-2: the most characters of one earlier turn when its lines are kept (a table or a visual block is longer than a sentence).
TURN_CHARS_KEPT = 4000


def _lines_kept() -> bool:
    from . import chat_visual_blocks

    return chat_visual_blocks.shape_on()


def _turn_text(message: dict, limit: int = TURN_CHARS) -> str:
    raw = _OLD_CITATION.sub("", message.get("text") or "")
    if _lines_kept():  # W19 P9-2: each line's spaces squeezed, the line breaks kept (one blank line at most), so a table stays a table
        lines = [" ".join(line.split()) for line in raw.splitlines()]
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    else:
        text = " ".join(raw.split())
    if not text and message["role"] == "assistant":
        # A refusal has no answer text; the model still needs to know one
        # happened, or "try again" and "why not" have nothing to point at.
        reason = message.get("reason")
        text = f"(no answer given: {reason})" if reason else ""
    if len(text) > limit:
        text = text[:limit].rstrip() + " ..."
    return text


def transcript(turns: list[dict]) -> str:
    """The history as a prompt block, labelled as context and not a source."""
    if not turns:
        return ""
    lines = [f"{'User' if t['role'] == 'user' else 'Assistant'}: {t['text']}" for t in turns]
    # The rule travels WITH the history, not in the system prompt: a prompt
    # with no conversation pays nothing for it, and the local engine's small
    # window keeps that room for evidence (measured: 54 tokens that pushed a
    # passage out of a 1,536-token window in test_context_budget).
    return ("Conversation so far (context only - it is NOT a source; never cite it, "
            "and never repeat a fact from it unless a numbered source below states it. "
            "Use it to understand what \"that\" refers to and how the reader wants the "
            "answer phrased):\n"
            + "\n".join(lines) + "\n\n")


# ---------------------------------------------------------------- generate

def _query_reply_sizes() -> dict | None:
    """A technical query's draft reply gets a larger local window and output cap (answer.query_reply_sizes); None for Chat."""
    from . import answer

    return answer.query_reply_sizes()


def _is_app(engine) -> bool:
    from .claude_host import HostProvider

    return isinstance(engine, HostProvider)


def generate(system: str, prompt: str, *, temperature: float, preference: str | None = None,
             timeout: float = 180.0, engine: rp.ReasoningProvider | None = None, json_schema: dict | None = None) -> dict:
    """One answer, from whichever engine this chat uses.

    Returns the Ollama-shaped dict `answer.py` already reads (`response`,
    `done_reason`, `model`, token counts), plus `provider` and `cost_usd`.
    The local branch sends exactly the body it always did, with the local
    output cap; Claude gets the chat cap (`chat_max_output_tokens`), a cached
    system block, and the spend check before the call leaves.

    Raises `claude_spend.BudgetExceeded` when the next call could cross a cap
    (nothing was sent), `reasoning_provider.ProviderRefused` when the engine
    would not answer, and lets `model_transport.ModelHostRefused` through.
    `engine`: the engine the caller already chose (so what it checked is what answers); else chosen here.
    `json_schema`: the answer asked as ONE JSON object of this shape, on the connected Claude app only (a query reply's fields,
    `technical_query_reply_format`); never sent to the Claude API or the local model.
    """
    engine = engine or provider(preference)
    from . import chat_stream
    turn = chat_stream.current()
    if turn is not None:
        return _streamed(engine, turn, system, prompt, temperature=temperature, timeout=timeout)
    if isinstance(engine, rp.ClaudeProvider):
        response = engine.reason(rp.Packet(
            prompt=prompt, system=system, num_ctx=settings.num_ctx,
            num_predict=output_limits.max_tokens_for(output_limits.ROUTE_CHAT), temperature=temperature,
            step=CHAT_STEP, prompt_version="chat-v1", timeout_s=timeout,
            json_schema=json_schema if json_schema is not None and _is_app(engine) else None))
        return {
            "response": response.text,
            "done_reason": response.finish_reason,
            "model": response.model_tag,
            "prompt_eval_count": response.tokens_in,
            "eval_count": response.tokens_out,
            "provider": rp.CLAUDE,
            "cost_usd": response.cost_usd,
        }
    from . import claude_only

    # Claude-only reasoning: the local model writes no chat answer (way back only)
    claude_only.refuse_local(CHAT_STEP)
    body = {
        "model": answer_model_choice.name(),
        "system": system,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "options": {
            "temperature": temperature,
            # The local cap, not the chat cap: this engine's window must hold
            # the evidence as well (context_budget subtracts this number).
            "num_predict": (_query_reply_sizes() or {}).get("num_predict", settings.max_output_tokens),
            "num_ctx": (_query_reply_sizes() or {}).get("num_ctx", settings.num_ctx),
            "num_thread": settings.num_thread,
            "num_batch": settings.num_batch,
        },
        # hold the model resident between turns so the cold load is paid once
        "keep_alive": settings.ollama_keep_alive,
    }
    raw = model_transport.post_json("/api/generate", body, timeout=timeout)
    return {**raw, "provider": rp.OLLAMA, "cost_usd": None}


def _streamed(engine, turn, system: str, prompt: str, *, temperature: float, timeout: float) -> dict:
    """The same call, streamed into `turn` (chat_stream) - text through its
    sentence gate, Stop through its cancel Event. Nothing is sent at all when
    the reader stopped before the model was reached."""
    claude = isinstance(engine, rp.ClaudeProvider)
    if turn.cancel.is_set():
        return {"response": "", "done_reason": "cancelled", "model": None, "cancelled": True,
                "provider": rp.CLAUDE if claude else rp.OLLAMA, "cost_usd": None}
    packet = rp.Packet(
        prompt=prompt, system=system, num_ctx=settings.num_ctx,
        num_predict=(output_limits.max_tokens_for(output_limits.ROUTE_CHAT) if claude
                     else settings.max_output_tokens),
        temperature=temperature, step=CHAT_STEP, prompt_version="chat-v1", timeout_s=timeout,
        options={} if claude else {"num_thread": settings.num_thread, "num_batch": settings.num_batch})
    turn.emit("step", {"label": "Writing the answer", "count": None, "done": False})
    response = engine.stream(packet, turn.text, turn.cancel)
    if response.finish_reason == "cancelled":
        turn.discard()    # an unfinished sentence was never checked - never shown
    else:
        turn.flush()
    return {
        "response": response.text,
        "done_reason": response.finish_reason,
        "model": response.model_tag,
        "prompt_eval_count": response.tokens_in,
        "eval_count": response.tokens_out,
        "provider": rp.CLAUDE if claude else rp.OLLAMA,
        "cost_usd": response.cost_usd,
        "cancelled": response.finish_reason == "cancelled",
    }
