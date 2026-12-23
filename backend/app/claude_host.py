"""THE SHARED CLAUDE MCP ADAPTER (owner, master package 007, 1 Dec 2026: "complete the shared Claude MCP adapter for text and
images"; "connect TQ/CFC to Claude through MCP").

The general review already hands its steps to the Claude app connected to this computer (`aim_review/host_model.py`). This module
gives every OTHER feature the same connection through the app's ordinary model interface (`reasoning_provider`): a
`HostProvider` is a `ClaudeProvider` whose `reason` writes the request into the same file queue (`aim_review/host_queue.py`,
lane "task") instead of calling the Claude API. So a feature that already speaks to Claude (a technical query's draft first)
keeps its prompt, its quote checks and its citation rules unchanged; only who answers changes. No socket, no Claude API call,
USD 0 (the owner's subscription answers through the Claude app).

THE SEND GATE IS THE APP'S OWN, asked first (CLAUDE.md rule 1): `claude_spend._refuse_unapproved` -> `claude_approved.refusal()`
for the documents the caller declared it carries (`claude_approved.carrying`, `technical_query_lane`, ...): the register and the
block list, Local only, unfiled query attachments, contracts without consent, exactly as for the Claude API. A refused request
writes nothing. A feature reaches this lane only through its own way-back switch (`lane_on`), and only while the MCP lane itself
is switched on (`AIM_MCP_HOST_ENABLED`) and a Claude app is connected.

A request file holds the prompt (it may hold document text): it is removed as soon as the request is answered, failed or timed
out, and the MCP server removes a task whose deadline passed without handing it over. Nothing here logs document text: the usage
line (`logs/mcp-usage.jsonl`) holds the step, counts, seconds, the model's name and the ids and file hashes of the documents
carried, never a title or text.
"""

from __future__ import annotations

import base64
import contextlib
import contextvars
import hashlib
import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path

from . import reasoning_provider as rp
from .aim_review import host_queue
from .config import settings

log = logging.getLogger(__name__)

LANE = "task"
#: The features that may use this lane, each with its own way-back switch (setting name).
TECHNICAL_QUERY = "technical_query"
CHAT = "chat"
#: Library pages that are mainly a drawing or sketch, read as pictures at ingestion and in idle time (`drawing_pictures`).
LIBRARY = "library_pictures"
#: CLAUDE-ONLY REASONING (owner requirement, 16 Dec 2026; `claude_only`): every other AI reasoning step of the app. A background
#: request: when the app is away it WAITS for it (`claude_only.wait_for_app`) instead of failing, and never falls back to the local
#: model. Its way back is `LOCAL_REASONING_ENABLED` (read by `claude_only`, which then does not build this provider), so its lane
#: switch is the MCP lane itself.
REASONING = "reasoning"
_SWITCH = {
    TECHNICAL_QUERY: "technical_query_mcp_enabled",
    CHAT: "chat_mcp_enabled",
    LIBRARY: "library_pictures_enabled",
    REASONING: "aim_mcp_host_enabled",
}
#: How many times a REASONING request is written again after the app went away before it was handed the request.
MAX_RESENDS = 3
MODEL_PREFIX = "claude (through MCP)"
POLL_SECONDS = 0.5
#: The longest a feature's request may wait for the connected app, whatever the setting says (seconds).
MAX_TIMEOUT = 900.0
#: The answer of a free-text request comes back as {"text": ...}: the host answers ONE JSON object.
TEXT_KEY = "text"
FREE_TEXT_FORMAT = (
    '\n\nANSWER FORMAT: reply with ONE JSON object {"text": "<your whole answer>"}. The value of "text" is your answer exactly as '
    "the instructions above ask for it (its citations, quotes and layout included)."
)


#: W19 P9-2: said to a chat request that carries the visual grammar (`_visuals_channel`): a visual travels as an OBJECT beside the
#: answer's text, never as a fence escaped inside the "text" string.
VISUALS_FORMAT = ('\n\nVISUALS IN THE REPLY: a reply with no tool_calls may add "visuals": [ ... ], the answer\'s visuals as JSON '
                  'objects of the VISUALS rules (not ```visual fences inside "text"); write a line [visual 1] in "text" where the '
                  'first one goes (without one they follow the text).')


#: The question of every task: the caller's whole prompt (its passages and its question) is the request's material.
ASK = "Answer the request in the material above exactly as the instructions ask, from the material only."


def queue_dir(data_dir=None) -> Path:
    return Path(data_dir if data_dir is not None else settings.data_dir) / "mcp_host"


def _claude_only_on() -> bool:
    from . import claude_only

    return claude_only.on()


#: The longest a person's question waits for the app to come back (a Stop, or closing the page, ends it earlier).
INTERACTIVE_WAIT_SECONDS = 30 * 60.0


def _stop_of(cancel):
    """The wait's Stop: the caller's cancel, else the Stop of the chat turn being written (closing the page stops it too)."""
    if cancel is not None:
        return cancel.is_set
    from . import chat_stream

    turn = chat_stream.current()
    return turn.cancel.is_set if turn is not None and getattr(turn, "cancel", None) is not None else None


def _say_in_turn(words: str) -> None:
    from . import chat_stream

    turn = chat_stream.current()
    if turn is not None:
        turn.emit("step", {"label": words, "count": None, "done": False})


def lane_on(feature: str) -> bool:
    """The MCP lane is switched on (`AIM_MCP_HOST_ENABLED`) AND this feature's own way-back switch is on."""
    if not bool(getattr(settings, "aim_mcp_host_enabled", False)):
        return False
    return bool(getattr(settings, _SWITCH.get(feature, ""), False))


#: Why the lane cannot answer now, in plain words, by reason (shown to the engineer; never a setting value).
WHY = {
    "switched_off": "the Claude connection is switched off for this on this computer",
    "not_connected": "the Claude app is not connected to this computer (Settings, Connect Claude)",
    "busy": "the Claude app is connected and busy answering another request (a review step); a new request waits its turn",
}
#: Shown while an interactive request (a chat answer) waits for the app to finish what it is doing (`HostProvider._wait`).
WAITING_WORDS = "Waiting for the Claude app: it is finishing a review step; your question goes next"


def place_words(ahead: int) -> str:
    """A waiting question's place in the app's queue, in plain words."""
    return f"Waiting for the Claude app: {ahead} question{'s' if ahead != 1 else ''} ahead of yours"


#: Who asks (an interactive request): written with the request so the queue is fair per person (`host_queue.pending`). A short
#: hash of the user id only; never a name.
_PERSON: contextvars.ContextVar[str] = contextvars.ContextVar("claude_host_person", default="")


def _tag(user_id) -> str:
    return hashlib.sha256(str(user_id).encode("utf-8")).hexdigest()[:12] if user_id else ""


def _person() -> str:
    """Who asks now: `asking_person`, else the owner of the chat turn being written (the streaming route); "" when unknown."""
    if _PERSON.get():
        return _PERSON.get()
    from . import chat_stream

    turn = chat_stream.current()
    return _tag(getattr(turn, "owner", None)) if turn is not None else ""


@contextlib.contextmanager
def asking_person(user_id):
    """Around one person's chat turn: their requests to the app take turns fairly with everyone else's."""
    token = _PERSON.set(_tag(user_id))
    try:
        yield
    finally:
        _PERSON.reset(token)


def ready(feature: str, root: Path | None = None) -> tuple[bool, str | None]:
    """(True, None) when a request of this feature would be answered now; else (False, plain words why)."""
    if not lane_on(feature):
        return False, WHY["switched_off"]
    if not host_queue.host_alive(Path(root) if root is not None else queue_dir()):
        return False, WHY["not_connected"]
    return True, None


DID_NOT_ANSWER = ("the Claude app connected to this computer did not answer (it may be closed, or busy with a review); nothing was "
                  "spent. Waiting for the Claude app. Open the Claude app on this computer and try again")  # fmt: skip


def state(feature: str, root: Path | None = None) -> str:
    """"switched_off", "not_connected", "busy" (connected, working on a request or with a review step waiting) or "ready". Busy
    is never reported as not connected: the app asks for no work while it answers a long step (`host_queue.host_alive`)."""
    root = Path(root) if root is not None else queue_dir()
    if not lane_on(feature):
        return "switched_off"
    if not host_queue.host_alive(root):
        return "not_connected"
    if host_queue.all_busy(root):
        return "busy"
    return "ready"


def busy_with_review(root: Path | None = None) -> bool:
    """A review step is waiting for the connected app (a feature's request would queue behind it, up to minutes). Never while
    another of its sessions is free (`host_queue.all_busy`)."""
    root = Path(root) if root is not None else queue_dir()
    if not host_queue.all_busy(root):
        return False
    folder = root / "requests"
    return any(
        not host_queue.is_task(host_queue._read(folder / f"{rid}.json"))
        for rid in host_queue.pending(root)
    )


def send_lane(engine):
    """The context the send gate (`claude_approved.refusal`) is asked in for a request `engine` makes: a request to the connected
    Claude app (`claude_app_lane.app_request`: the app lane's own rules, e.g. `register_allowed`) for this module's provider, nothing
    added for the Claude API. The ONE answer for both: `HostProvider.reason` asks the gate in it at send time, and a caller asking
    the gate ahead (chat, before a tool names a document or hands over a passage) asks in it too, so the two never disagree."""
    import contextlib

    from . import claude_app_lane

    return claude_app_lane.app_request() if isinstance(engine, HostProvider) else contextlib.nullcontext()


class HostRefused(rp.ProviderRefused):
    """The connected Claude app could not answer (not connected, switched off, timed out, no answer)."""


class HostTimeout(HostRefused):
    """The connected Claude app did not answer in time: asking it again at once only waits again."""


def _png(image: rp.PageImage) -> bytes:
    """A packet's picture as PNG bytes (the MCP server hands pictures over as PNG)."""
    data = base64.b64decode(image.data)
    if str(image.media_type).lower() == "image/png":
        return data
    from . import part_reading

    png, why = part_reading.to_png(data)
    if png is None:
        raise HostRefused(f"claude_mcp: a picture could not be prepared ({why})")
    return png


def _usage(row: dict) -> None:
    """One line when a request is handed over and one for its outcome: step, counts, seconds, model, the carried documents' ids and
    file hashes. Never text, never a document name."""
    try:
        path = Path(settings.data_dir) / "logs" / "mcp-usage.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError as exc:  # usage is a measure, never a reason to fail the answer
        log.info("claude_host: usage line not written (%s)", type(exc).__name__)


class HostProvider(rp.ClaudeProvider):
    """`ClaudeProvider`'s contract, answered by the Claude app connected through MCP. Every caller that checks
    `isinstance(provider, ClaudeProvider)` (the quote checks of the Claude lane) treats it as Claude, which it is."""

    name = rp.CLAUDE
    #: the tag of the last answer that named its model (`MODEL_PREFIX` + name), else of the last answer; None before any answer
    model_tag: str | None = None

    def __init__(self, feature: str, *, step: str | None = None, root: Path | None = None, timeout: float | None = None,
                 interactive: bool | None = None) -> None:  # fmt: skip
        super().__init__(MODEL_PREFIX, step=step)
        self.feature = feature
        #: A person waits on the screen for this answer (chat, the Analysis Hub): its requests are handed to the app before every
        #: waiting review step (`host_queue.PRIORITY_INTERACTIVE`; the review waits one step), and the wait is shown. A background
        #: job (the contract sweep) passes False and queues in turn, as every other feature.
        self.interactive = (feature == CHAT) if interactive is None else bool(interactive)
        #: A reasoning step WAITS for the app when it is away and goes on when it is back (`claude_only.wait_for_app`); every other
        #: feature is refused at once, as before.
        #: Chat and the Analysis Hub summary (feature CHAT) wait too under Claude-only reasoning (owner, 16 Dec 2026: "wait and say
        #: so"); their Stop ends the wait.
        self.waits = feature == REASONING or (feature == CHAT and _claude_only_on())
        self.root = Path(root) if root is not None else queue_dir()
        wanted = float(
            timeout or getattr(settings, "claude_host_task_timeout_seconds", 300) or 300
        )
        self.timeout = min(
            wanted, MAX_TIMEOUT
        )  # a request (it may hold document text) never waits on disk longer than this
        self._lock = threading.Lock()
        self._seq = 0

    # the API's own paths are never used by this provider
    def _send(
        self,
    ):  # pragma: no cover - a guard: nothing may reach the paid API through this class
        raise HostRefused("claude_mcp: the Claude API is never called by the MCP lane")

    def stream(self, packet: rp.Packet, on_text, cancel=None) -> rp.Response:
        """The whole answer at once (the Claude app answers a request whole); Stop is honoured while it is waited for."""
        response = self.reason(packet, cancel=cancel)
        if response.finish_reason != "cancelled" and response.text:
            on_text(response.text)
        return response

    def reason_batch(self, packets, **_kw):
        return [self.reason(p) for p in packets]

    def reason(self, packet: rp.Packet, cancel=None) -> rp.Response:

        step = self._step or packet.step
        t0 = time.time()
        row = {"at": round(t0, 3), "feature": self.feature, "step": step, "prompt_chars": len(packet.system) + len(packet.prompt),
               "images": len(packet.images), "ok": False}  # fmt: skip
        if not lane_on(self.feature):
            raise HostRefused(f"claude_mcp: {WHY['switched_off']}")
        if self.feature == REASONING and (not step or step == "unassigned"):  # every reasoning step names itself (REVIEW.md)
            raise HostRefused("claude_mcp: this AI step has no step name, so it was not sent")
        from . import claude_approved

        self._gate(step, packet)
        # the audit line names what this request carries: document ids and file hashes, never a title (as the API lane's ledger)
        row["documents"] = claude_approved.carried_hashes()
        sweep_stale(
            self.root
        )  # a request left by a stopped app process is removed, never handed over later
        if self._app_here(row, step, cancel):
            self._gate(step, packet)  # it waited: the gate is asked again (a block or a revoked grant meanwhile stops it here)
        talk = packet.messages is not None
        visuals_on = self._visuals_channel(packet)
        if talk:  # a tool-use conversation (chat): the transcript is the material, the pictures its tool results gave
            material, pictures_png = conversation(packet.messages)
            system = packet.system + tools_format(packet.tools, packet.tool_choice) + (VISUALS_FORMAT if visuals_on else "")
            keys = [TEXT_KEY]
        else:
            material, pictures_png = packet.prompt, [_png(i) for i in packet.images]
            keys = (
                sorted((packet.json_schema or {}).get("required") or ())
                if packet.json_schema
                else [TEXT_KEY]
            )
            system = packet.system + ("" if packet.json_schema else FREE_TEXT_FORMAT + (VISUALS_FORMAT if visuals_on else ""))
            if packet.json_schema:
                system += (
                    "\n\nANSWER FORMAT: ONE JSON object matching this schema:\n"
                    + json.dumps(packet.json_schema)
                )
        # the pictures this request REALLY hands over (a conversation's come from its tool results, never `packet.images`, which a
        # chat turn fills for its budget estimate only): the usage line counts these
        row["images"] = len(pictures_png)
        for attempt in range(MAX_RESENDS + 1):
            body, cancelled, handed, rid = self._hand_over(row, step, system, material, keys, pictures_png, packet, cancel)
            if body is not None or cancelled or handed or not self.waits or attempt == MAX_RESENDS:
                break
            if host_queue.host_alive(self.root):
                break  # the app is here and did not take it in time: a timeout, as before
            # the app went away before it took the request: wait for it, ask the gate again, then write it again
            if self._app_here(row, step, cancel):
                self._gate(step, packet)
        seconds = round(time.time() - t0, 2)
        if cancelled:
            _usage({**row, "seconds": seconds, "code": "cancelled"})
            return self._response("", packet, "cancelled", MODEL_PREFIX, seconds)
        if body is None:
            _usage({**row, "seconds": seconds, "code": "timeout"})
            raise HostTimeout(
                "claude_mcp: the connected Claude app did not answer in time"
            )
        model = str(body.get("host_model") or "").strip()[:80]
        model_tag = f"{MODEL_PREFIX} {model}".strip() if model else MODEL_PREFIX
        if model or not self.model_tag:
            # the model this provider's answers named, for the callers that store the answer of a whole loop under the provider
            # (`chat_agentic`, `chat_contracts`): before, they read a `model_tag` this class never had, and 17 of 20 chat answers
            # said "model not recorded" (MR scoring of ce58353c, 16 Dec 2026)
            self.model_tag = model_tag
        if talk:
            text, calls = tool_answer(
                body.get("text"),
                packet.tools if packet.tool_choice != {"type": "none"} else (),
                ROUND_KEYS | ({"visuals"} if visuals_on else set()),
            )
            if visuals_on:  # W19 P9-2: visuals carried as data beside the text become ```visual blocks (code only serialises)
                text, calls = _with_visuals(body.get("text"), text, calls)
            _usage({**row, "seconds": seconds, "ok": bool(text or calls), "model": model_tag, "answer_chars": len(text),
                    "tool_calls": len(calls)})  # fmt: skip
            if not text and not calls:
                raise HostRefused(
                    "claude_mcp: the connected Claude app gave an empty answer"
                )
            blocks = ([{"type": "text", "text": text}] if text else []) + [
                {
                    "type": "tool_use",
                    "id": f"toolu_mcp_{rid}_{n}",
                    "name": c["name"],
                    "input": c["input"],
                }
                for n, c in enumerate(calls, start=1)
            ]
            return self._response(
                text,
                packet,
                "tool_use" if calls else "stop",
                model_tag,
                seconds,
                tuple(blocks),
            )
        # a technical query's free-text draft is never decoded from a fence (#2275: its draft is read as the raw text it is)
        text = _answer_text(body.get("text"), bool(packet.json_schema),
                            TEXT_KEYS | ({"visuals"} if visuals_on and not packet.json_schema else set()),
                            fence=self.feature != TECHNICAL_QUERY)  # fmt: skip
        if self.feature in (REASONING, CHAT) and packet.json_schema and packet.messages is None:  # a structured step
            text = _structured(text, keys, packet.json_schema)
        if visuals_on and not packet.json_schema:
            text, _calls = _with_visuals(body.get("text"), text, [])
        _usage(
            {
                **row,
                "seconds": seconds,
                "ok": bool(text),
                "model": model_tag,
                "answer_chars": len(text),
            }
        )
        if not text:
            raise HostRefused(
                "claude_mcp: the connected Claude app gave an empty answer"
            )
        return self._response(text, packet, "stop", model_tag, seconds)

    def _gate(self, step: str | None, packet: rp.Packet) -> None:
        """The app's own send gate, BEFORE anything is written (the register, the block list, Local only, consent, contracts); asked
        as a request to the connected app (a query's own attachments may pass only here, never on the Claude API). Asked again after
        every wait for the app, right before the request is written (review A of #2298)."""
        from . import claude_app_lane, claude_spend

        with send_lane(self):
            try:
                claude_spend._refuse_unapproved(
                    [step], model=MODEL_PREFIX, prompt_sha256=packet.sha256, batch=False
                )
            except claude_spend.DocumentNotApproved as refused:
                # the app's refusal in its own words: never "not approved for the cloud model" (corrective action 1, 2 Dec 2026)
                refused.app_words = claude_app_lane.not_allowed_words()
                raise

    def _app_here(self, row: dict, step: str | None, cancel) -> bool:
        """Returns when the connected app is here: True when it had to wait for it (the caller then asks the gate again). A reasoning
        or chat step WAITS for it (said on the screen, a Stop honoured); any other feature, or a wait that ended without the app
        (switched off, stopped, the limit), is refused with plain words."""
        if host_queue.host_alive(self.root):
            return False
        if self.waits:
            from . import claude_only

            stop = _stop_of(cancel)
            if self.interactive:  # a person waits on the screen: said in their chat, as every other wait
                _say_in_turn(claude_only.WAITING_WORDS)
            limit = INTERACTIVE_WAIT_SECONDS if self.interactive else None
            if claude_only.wait_for_app(self.root, step=step, feature=self.feature, stop=stop, limit=limit):
                return True
            if not lane_on(self.feature):
                _usage({**row, "code": "switched_off"})
                raise HostRefused(f"claude_mcp: {WHY['switched_off']}")
            if stop is None or not stop():  # the whole wait passed: said with its length, never just "not connected"
                _usage({**row, "code": "gave_up_waiting"})
                raise HostRefused(f"claude_mcp: {claude_only.gave_up_words(limit)}")
        _usage({**row, "code": "not_connected"})
        raise HostRefused(f"claude_mcp: {WHY['not_connected']}")

    def _hand_over(self, row: dict, step, system: str, material: str, keys: list[str], pictures_png: list[bytes],
                   packet: rp.Packet, cancel) -> tuple[dict | None, bool, bool, str]:  # fmt: skip
        """Write the request, wait for its answer, remove every file of it. (answer body or None, cancelled, handed over, its id)."""
        t0 = time.time()
        with self._lock:
            self._seq += 1
            rid = f"{int(t0 * 1000):013d}-{self._seq:04d}-{uuid.uuid4().hex[:8]}"
        request = self.root / "requests" / f"{rid}.json"
        answer = self.root / "answers" / f"{rid}.json"
        handed_marker = self.root / "handed" / f"{rid}.json"
        deadline = t0 + self.timeout
        try:
            pictures = host_queue.write_images(self.root, rid, pictures_png)
        except (
            ValueError
        ) as exc:  # too many pictures or one too large: refused, nothing written
            raise HostRefused(
                "claude_mcp: a picture of this request is too large to hand over"
            ) from exc
        handed = False
        try:
            _usage({**row, "code": "sent"})  # the record is written before the material is handed over
            host_queue._write_atomic(request, {
                "id": rid, "run_id": "", "lane": LANE, "feature": self.feature, "deadline": deadline, "step": step,
                "instructions": system, "material": material, "question": ASK, "max_tokens": int(packet.num_predict),
                "answer_keys": keys, "images": [p.name for p in pictures],
                **({"priority": host_queue.PRIORITY_INTERACTIVE} if self.interactive else {}),
                **({"person": person} if self.interactive and (person := _person()) else {}),
            })  # fmt: skip
            body, cancelled = self._wait(answer, deadline, cancel, rid)
            handed = handed_marker.exists()
        finally:  # the request, its answer, its pictures and its handed-over marker never stay on disk after the call
            for f in (request, answer, *pictures, handed_marker):
                f.unlink(missing_ok=True)
        return body, cancelled, handed, rid

    def _visuals_channel(self, packet: rp.Packet) -> bool:
        """W19 P9-2: a chat request that was TOLD the visual grammar (its system prompt carries `visual_spec.PROMPT`) may carry its
        visuals as data beside its text. Every other request, a technical query's, a review step's, the Analysis Hub's, is as before."""
        if self.feature != CHAT:
            return False
        from . import chat_visual_blocks, visual_spec

        return chat_visual_blocks.grammar_on() and visual_spec.PROMPT in (packet.system or "")

    def _response(self, text: str, packet: rp.Packet, finish: str, model_tag: str, seconds: float,
                  blocks: tuple = ()) -> rp.Response:  # fmt: skip
        import hashlib

        return rp.Response(
            text=text, provider=rp.CLAUDE, model_tag=model_tag, digest=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            finish_reason=finish, prompt_sha256=packet.sha256, tokens_in=None, tokens_out=max(1, len(text) // 4) if text else 0,
            wall_time_s=seconds, schema_errors=rp.schema_errors(text, packet.json_schema) if text else (), cost_usd=0.0,
            content_blocks=blocks,
        )  # fmt: skip

    def _waiting_shown(self, rid: str) -> bool:
        """An interactive request not yet handed over while the app works on another one (or a review step is waiting): the person
        is told the chat waits for the app (a step on the chat screen), instead of a silent wait. True when it was said."""
        if not self.interactive or not rid:
            return False
        if (self.root / "handed" / f"{rid}.json").exists():
            return False
        if not host_queue.all_busy(self.root, besides=rid):
            return False
        from . import chat_stream

        turn = chat_stream.current()
        if turn is not None:
            turn.emit("step", {"label": WAITING_WORDS, "count": None, "done": False})
        return True

    def _place_shown(self, rid: str, last: int | None) -> int | None:
        """A person's waiting question is told its place, "N questions ahead of yours", each time the number changes (the queue is fair
        per person: `host_queue.pending`). Returns the place now (None once it was handed over)."""
        now = host_queue.ahead_of(self.root, rid)
        if now is None or now == last:
            return now if now is not None else last
        from . import chat_stream

        turn = chat_stream.current()
        if turn is not None and now > 0:
            turn.emit("step", {"label": place_words(now), "count": None, "done": False})
        return now

    def _wait(self, answer: Path, deadline: float, cancel, rid: str = "") -> tuple[dict | None, bool]:
        from . import worker_review

        told = False
        place: int | None = None
        with (
            worker_review.keep_beating()
        ):  # a long wait beats the worker's heartbeat (it is working, not hung)
            while time.time() < deadline:
                if not told:
                    told = self._waiting_shown(rid)
                if told:
                    place = self._place_shown(rid, place)
                if cancel is not None and cancel.is_set():
                    return None, True
                if answer.exists():
                    try:
                        body = json.loads(answer.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        time.sleep(POLL_SECONDS)  # being written
                        continue
                    return (body if isinstance(body, dict) else {"text": body}), False
                time.sleep(POLL_SECONDS)
        return None, False


#: The keys a free-text answer object may hold, and a conversation round's (`visuals` only when the visual channel was told).
TEXT_KEYS = frozenset({TEXT_KEY})
ROUND_KEYS = frozenset({TEXT_KEY, "tool_calls"})
#: The whole reply is ONE ```json fence and nothing else (no words before or after it).
_FENCE_ONLY = re.compile(r"\A```json[ \t]*\r?\n(.*?)\r?\n?[ \t]*```\Z", re.S)


def _decoded(raw, allowed: frozenset[str], fence: bool = True):
    """The app's answer as an object: the whole string when it is JSON, or when the WHOLE trimmed reply is exactly one ```json fence
    holding an object whose keys are all among the lane's answer keys (`allowed`) with "text" or "tool_calls" in it. Anything else
    (words around a fence, another fence, an example object the person asked for) is the reply in words and is shown whole, as
    before: structure is never read out of prose (review A of #2281)."""
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except ValueError as exc:  # words, not one JSON value: the fence check below decides (the reason only, never the text)
        log.debug("claude_host: the answer is not a JSON value (%s)", type(exc).__name__)
    found = _FENCE_ONLY.match(raw.strip()) if fence else None
    if found is None:  # a ``` inside it is kept only when the whole fence still decodes as ONE object (goal 6: a ```calc block
        return raw     # written inside "text" is the answer's text; a second fence or words after one make the decode fail)
    try:
        obj = json.loads(found.group(1))
    except ValueError as exc:  # a json fence that does not decode: the reply is shown whole
        log.info("claude_host: a json fence in the answer did not decode (%s); shown as written", type(exc).__name__)
        return raw
    if (isinstance(obj, dict) and obj and set(obj) <= allowed
            and (isinstance(obj.get(TEXT_KEY), str) or isinstance(obj.get("tool_calls"), list))):  # fmt: skip
        return obj
    return raw


def _structured(text: str, keys, schema: dict | None = None) -> str:
    """CLAUDE-ONLY REASONING: a step that asked for a JSON object gets that object, whatever words the app wrote around it (a
    sentence, a fenced block, a closing line): `aim_review.prompts.parse_json` finds the first object holding one of the step's
    answer keys, as for every review step (a whole JSON answer is that object). No such object: the text as written (the caller's
    schema check then says malformed)."""
    from .aim_review.prompts import parse_json

    if (schema or {}).get("type") == "array":  # a list answer is read by the caller as written (an object inside is not it)
        return text
    wanted = frozenset(k for k in keys or () if k != TEXT_KEY) or None
    found = parse_json(text, wanted)
    return json.dumps(found, ensure_ascii=False) if found is not None else text


def _answer_text(raw, structured: bool, allowed: frozenset[str] = TEXT_KEYS, fence: bool = True) -> str:
    """The answer's text. A structured request keeps the JSON object as text (the caller's schema check reads it); a free-text
    request unwraps {"text": ...} (an answer sent as a bare string is taken as it is)."""
    if raw is None:
        return ""
    if structured:
        return raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    value = _decoded(raw, allowed, fence)
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        got = value.get(TEXT_KEY)
        return got.strip() if isinstance(got, str) else ""
    return str(value).strip() if isinstance(value, str) else ""


# ------------------------------------------------------------------ a tool-use conversation (chat) through the same queue


def conversation(messages) -> tuple[str, list[bytes]]:
    """A Messages-API conversation as one transcript (each turn and each tool call and result labelled), and the pictures its
    tool results carry (PNG; the newest `host_queue.MAX_IMAGES`, an older one is named as not handed over)."""
    lines: list[str] = []
    pictures: list[bytes] = []
    for m in messages or ():
        role = str(m.get("role") or "")
        content = m.get("content")
        if isinstance(content, str):
            lines.append(f"[{role}]\n{content}")
            continue
        for b in content or ():
            t = b.get("type")
            if t == "text":
                lines.append(f"[{role}]\n{b.get('text') or ''}")
            elif t == "tool_use":
                lines.append(
                    f"[you called the tool {b.get('name')} (call {b.get('id')}) with {json.dumps(b.get('input') or {}, ensure_ascii=False)}]"
                )
            elif t == "tool_result":
                said = []
                for c in b.get("content") or ():
                    if isinstance(c, dict) and c.get("type") == "image":
                        pictures.append(_png(_page_image(c)))
                        said.append(
                            f"[picture {len(pictures)} of this conversation: given with this request if it is among the newest]"
                        )
                    elif isinstance(c, dict):
                        said.append(str(c.get("text") or ""))
                    else:
                        said.append(str(c))
                flag = " (the tool reported an error)" if b.get("is_error") else ""
                lines.append(
                    f"[result of call {b.get('tool_use_id')}{flag}]\n" + "\n".join(said)
                )
            elif t == "image":
                pictures.append(_png(_page_image(b)))
                lines.append(f"[picture {len(pictures)} of this conversation]")
    keep = pictures[-host_queue.MAX_IMAGES :]
    if len(pictures) > len(keep):
        lines.append(
            f"[{len(pictures) - len(keep)} older picture(s) of this conversation are not handed over again]"
        )
    return "\n\n".join(lines), keep


def _page_image(block: dict) -> rp.PageImage:
    src = block.get("source") or {}
    return rp.PageImage(
        media_type=str(src.get("media_type") or "image/png"),
        data=str(src.get("data") or ""),
        width=0,
        height=0,
    )


def tools_format(tools, tool_choice) -> str:
    """The answer format of a conversation round: the tools offered, each with its input shape, and how to call them."""
    if not tools or tool_choice == {"type": "none"}:
        return '\n\nANSWER FORMAT: no tool may be called now. Reply with ONE JSON object {"text": "<your final answer>"}.'
    listed = "\n".join(
        f"- {t.get('name')}: {t.get('description') or ''}\n  input: {json.dumps(t.get('input_schema') or {}, ensure_ascii=False)}"
        for t in tools
    )
    ends = (  # W19 P4 (trace-A A1): a loop that offers `finish` ends ONLY by that call, so its challenge round runs
        ' When you have what you need, CALL the tool finish with your answer: {"text": "", "tool_calls": [{"name": "finish", '
        '"input": {...}}]}. Never end with text alone while finish is offered.'
        if any(str(t.get("name")) == "finish" for t in tools)
        else ' When you have what you need: {"text": "<your final answer>"} with no tool_calls.'
    )
    return (
        "\n\nTOOLS you may call (the app runs them on this computer and asks you again with their results):\n"
        + listed
        + '\n\nANSWER FORMAT: ONE JSON object. To call tools: {"text": "<what you say now, or empty>", "tool_calls": '
        '[{"name": "<tool>", "input": {...}}]}.' + ends
    )


#: The other names the app gives a call's two parts (6 look-ups of one query were lost to them, 23 Dec 2026).
_CALL_NAME, _CALL_INPUT = ("name", "tool", "tool_name", "function"), ("input", "arguments", "args", "parameters", "params")


def _call(raw: dict, inputs: dict[str, frozenset[str]]) -> dict | None:
    """One tool call as {"name", "input"}, whichever of the known names its parts came under, with the tool's own inputs that were written beside "input"
    put into it; None when no offered tool is named, or its input is no object. `inputs`: each offered tool with the names of its inputs."""
    if isinstance(raw.get("function"), dict):  # {"function": {"name": ..., "arguments": ...}}
        raw = {**raw, **raw["function"]}
    name = next((raw[k] for k in _CALL_NAME if isinstance(raw.get(k), str) and raw[k] in inputs), None)
    if name is None:
        return None
    named = [k for k in _CALL_INPUT if k in raw and k not in inputs[name]]
    key = next((k for k in named if raw[k]), named[0] if named else None)  # a filled one before an empty "input"
    given = raw[key] if key else {}
    if isinstance(given, str):
        try:
            given = json.loads(given)
        except ValueError as exc:
            log.warning("claude_host: the input of a tool call did not decode (%s)", type(exc).__name__)
            return None
    if not isinstance(given, dict):
        return None
    beside = {k: v for k, v in raw.items() if k in inputs[name] and k not in given and not (k in _CALL_NAME and v == name)}
    return {"name": name, "input": {**given, **beside}}


def tool_answer(raw, tools, allowed: frozenset[str] = ROUND_KEYS) -> tuple[str, list[dict]]:
    """(text, tool calls) from the app's answer to a conversation round. A call of a tool that was not offered, or whose input
    is not an object, is dropped and counted in the log (the round then goes on with the others, or with the text alone)."""
    value = _decoded(raw, allowed)
    if isinstance(value, str) and value is raw:
        return raw.strip(), []
    if not isinstance(value, dict):
        return "", []
    text = value.get(TEXT_KEY)
    text = text.strip() if isinstance(text, str) else ""
    inputs = {str(t.get("name")): frozenset((t.get("input_schema") or {}).get("properties") or ()) for t in tools or ()}
    given = value.get("tool_calls")
    given = given if isinstance(given, list) else [given] if isinstance(given, dict) else []
    calls = [c for raw_call in given if isinstance(raw_call, dict) and (c := _call(raw_call, inputs)) is not None]
    if len(calls) < len(given):
        log.warning("claude_host: %d of %d tool call(s) of a round could not be used", len(given) - len(calls), len(given))
    return text, calls


def _with_visuals(raw, text: str, calls: list[dict]) -> tuple[str, list[dict]]:
    """W19 P9-2: the reply's "visuals" (objects, beside "text"): written into the text as ```visual blocks when the reply ends the turn;
    given to a `finish` call that carries none of its own when it calls tools. Nothing else of the reply changes."""
    value = _decoded(raw, ROUND_KEYS | {"visuals"})
    visuals = value.get("visuals") if isinstance(value, dict) else None
    if not isinstance(visuals, list) or not visuals:
        return text, calls
    from . import chat_visual_blocks

    if not calls:
        return chat_visual_blocks.place_visuals(text, visuals), calls
    if not any(c["name"] == "finish" for c in calls):  # tools but no finish: kept with the round's text, never dropped silently
        return chat_visual_blocks.place_visuals(text, visuals), calls
    return text, [{**c, "input": {**c["input"], "visuals": visuals}} if c["name"] == "finish" and "visuals" not in c["input"] else c
                  for c in calls]  # fmt: skip


def sweep_stale(root: Path) -> int:
    """Remove every task request whose deadline has passed (its caller stopped waiting, or the app process ended while it
    waited), with its pictures. Review steps are the MCP server's to sweep. Returns how many were removed."""
    folder = Path(root) / "requests"
    gone = 0
    for path in folder.glob("*.json") if folder.is_dir() else ():
        body = host_queue._read(path)
        if host_queue.is_task(body) and not host_queue.task_waiting(body):
            path.unlink(missing_ok=True)
            (Path(root) / "answers" / path.name).unlink(missing_ok=True)
            gone += 1
    if gone:
        host_queue.sweep_images(Path(root))
    return gone
