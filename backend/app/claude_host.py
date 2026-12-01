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
line (`logs/mcp-usage.jsonl`) holds the step, counts, seconds and the model's name only.
"""

from __future__ import annotations

import base64
import json
import logging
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
_SWITCH = {TECHNICAL_QUERY: "technical_query_mcp_enabled", CHAT: "chat_mcp_enabled"}
MODEL_PREFIX = "claude (through MCP)"
POLL_SECONDS = 0.5
#: The answer of a free-text request comes back as {"text": ...}: the host answers ONE JSON object.
TEXT_KEY = "text"
FREE_TEXT_FORMAT = (
    '\n\nANSWER FORMAT: reply with ONE JSON object {"text": "<your whole answer>"}. The value of "text" is your answer exactly as '
    "the instructions above ask for it (its citations, quotes and layout included)."
)


#: The question of every task: the caller's whole prompt (its passages and its question) is the request's material.
ASK = "Answer the request in the material above exactly as the instructions ask, from the material only."


def queue_dir(data_dir=None) -> Path:
    return Path(data_dir if data_dir is not None else settings.data_dir) / "mcp_host"


def lane_on(feature: str) -> bool:
    """The MCP lane is switched on (`AIM_MCP_HOST_ENABLED`) AND this feature's own way-back switch is on."""
    if not bool(getattr(settings, "aim_mcp_host_enabled", False)):
        return False
    return bool(getattr(settings, _SWITCH.get(feature, ""), False))


#: Why the lane cannot answer now, in plain words, by reason (shown to the engineer; never a setting value).
WHY = {
    "switched_off": "the Claude connection is switched off for this on this computer",
    "not_connected": "the Claude app is not connected to this computer (Settings, Connect Claude)",
}


def ready(feature: str, root: Path | None = None) -> tuple[bool, str | None]:
    """(True, None) when a request of this feature would be answered now; else (False, plain words why)."""
    if not lane_on(feature):
        return False, WHY["switched_off"]
    if not host_queue.host_alive(Path(root) if root is not None else queue_dir()):
        return False, WHY["not_connected"]
    return True, None


class HostRefused(rp.ProviderRefused):
    """The connected Claude app could not answer (not connected, switched off, timed out, no answer)."""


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
    """One line per request: step, counts, seconds, model, outcome. Never text, never a document name."""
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

    def __init__(self, feature: str, *, step: str | None = None, root: Path | None = None, timeout: float | None = None) -> None:  # fmt: skip
        super().__init__(MODEL_PREFIX, step=step)
        self.feature = feature
        self.root = Path(root) if root is not None else queue_dir()
        self.timeout = float(timeout or getattr(settings, "claude_host_task_timeout_seconds", 300) or 300)
        self._lock = threading.Lock()
        self._seq = 0

    # the API's own paths are never used by this provider
    def _send(self):  # pragma: no cover - a guard: nothing may reach the paid API through this class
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
        from . import claude_spend

        step = self._step or packet.step
        t0 = time.time()
        row = {"at": round(t0, 3), "feature": self.feature, "step": step, "prompt_chars": len(packet.system) + len(packet.prompt),
               "images": len(packet.images), "ok": False}  # fmt: skip
        if packet.messages or packet.tools:
            raise HostRefused("claude_mcp: a tool-use conversation is not answered through MCP")
        if not lane_on(self.feature):
            raise HostRefused(f"claude_mcp: {WHY['switched_off']}")
        # the app's own send gate, BEFORE anything is written (the register, the block list, Local only, consent, contracts)
        claude_spend._refuse_unapproved([step], model=MODEL_PREFIX, prompt_sha256=packet.sha256, batch=False)
        if not host_queue.host_alive(self.root):
            _usage({**row, "code": "not_connected"})
            raise HostRefused(f"claude_mcp: {WHY['not_connected']}")
        pictures_png = [_png(i) for i in packet.images]
        keys = sorted((packet.json_schema or {}).get("required") or ()) if packet.json_schema else [TEXT_KEY]
        system = packet.system + ("" if packet.json_schema else FREE_TEXT_FORMAT)
        if packet.json_schema:
            system += "\n\nANSWER FORMAT: ONE JSON object matching this schema:\n" + json.dumps(packet.json_schema)
        with self._lock:
            self._seq += 1
            rid = f"{int(t0 * 1000):013d}-{self._seq:04d}-{uuid.uuid4().hex[:8]}"
        request = self.root / "requests" / f"{rid}.json"
        answer = self.root / "answers" / f"{rid}.json"
        deadline = t0 + self.timeout
        pictures = host_queue.write_images(self.root, rid, pictures_png)
        try:
            host_queue._write_atomic(request, {
                "id": rid, "run_id": "", "lane": LANE, "feature": self.feature, "deadline": deadline, "step": step,
                "instructions": system, "material": packet.prompt, "question": ASK, "max_tokens": int(packet.num_predict),
                "answer_keys": keys, "images": [p.name for p in pictures],
            })  # fmt: skip
            body, cancelled = self._wait(answer, deadline, cancel)
        finally:  # the request, its answer and its pictures never stay on disk after the call
            for f in (request, answer, *pictures):
                f.unlink(missing_ok=True)
        seconds = round(time.time() - t0, 2)
        if cancelled:
            _usage({**row, "seconds": seconds, "code": "cancelled"})
            return self._response("", packet, "cancelled", MODEL_PREFIX, seconds)
        if body is None:
            _usage({**row, "seconds": seconds, "code": "timeout"})
            raise HostRefused("claude_mcp: the connected Claude app did not answer in time")
        model = str(body.get("host_model") or "").strip()[:80]
        model_tag = f"{MODEL_PREFIX} {model}".strip() if model else MODEL_PREFIX
        text = _answer_text(body.get("text"), bool(packet.json_schema))
        _usage({**row, "seconds": seconds, "ok": bool(text), "model": model_tag, "answer_chars": len(text)})
        if not text:
            raise HostRefused("claude_mcp: the connected Claude app gave an empty answer")
        return self._response(text, packet, "stop", model_tag, seconds)

    def _response(self, text: str, packet: rp.Packet, finish: str, model_tag: str, seconds: float) -> rp.Response:
        import hashlib

        return rp.Response(
            text=text, provider=rp.CLAUDE, model_tag=model_tag, digest=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            finish_reason=finish, prompt_sha256=packet.sha256, tokens_in=None, tokens_out=max(1, len(text) // 4) if text else 0,
            wall_time_s=seconds, schema_errors=rp.schema_errors(text, packet.json_schema) if text else (), cost_usd=0.0,
        )  # fmt: skip

    def _wait(self, answer: Path, deadline: float, cancel) -> tuple[dict | None, bool]:
        from . import worker_review

        with worker_review.keep_beating():  # a long wait beats the worker's heartbeat (it is working, not hung)
            while time.time() < deadline:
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


def _answer_text(raw, structured: bool) -> str:
    """The answer's text. A structured request keeps the JSON object as text (the caller's schema check reads it); a free-text
    request unwraps {"text": ...} (an answer sent as a bare string is taken as it is)."""
    if raw is None:
        return ""
    if structured:
        return raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    value = raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except ValueError:
            return raw.strip()
    if isinstance(value, dict):
        got = value.get(TEXT_KEY)
        return got.strip() if isinstance(got, str) else ""
    return str(value).strip() if isinstance(value, str) else ""
