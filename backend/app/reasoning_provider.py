"""One interface for "give this bounded packet to a model and tell me exactly
what answered".

WHY THIS EXISTS. Nothing in the system could say WHICH model produced an
answer. `review_runs.model_name` was always NULL (`claude_models.record_run` now writes it);
there was no `provider`, no `model_tag` and no digest column anywhere; and on
the local path the information was available and thrown away, because Ollama
reports the tag it loaded in every response and `synthesis.Generation` kept
only the text. That is B54, and it is symmetric - neither engine recorded
itself, so provenance is not a cost of adding a second provider. It is a debt
the first one already had.

So provenance is not an optional field here. A `Response` cannot be built
without a provider name, and the model tag is whatever the ENGINE reported,
never what configuration asked for: a floating tag can move under a running
system, and that is precisely the case where the recorded value earns its keep.

WHAT THIS IS NOT. It is not a refactor of the `claude_*` modules. Those take
an injected `model_call(prompt) -> str` and each one owns a prompt builder, a
`Reason` enum and gates that encode measured defects; flattening them into a
generic interface would spend risk in the wrong place for no gain. When cloud
processing is authorised in writing, `ClaudeProvider` becomes a thin adapter
over the existing `reader_api` / `reader_transport` client - one request
builder, one socket, one audit line - and those modules are left alone.

EGRESS. `OllamaProvider` is local and carries no egress question: it talks to
the URL `model_transport` validates, which is loopback unless an explicit
allow-list says otherwise. A future `ClaudeProvider` inherits the two existing
flags (`STANDARDS_READER_ENABLED`, `STANDARDS_READER_ALLOW_PUBLIC_EGRESS`) and
any new switch is ANDed with them, never ORed - a second switch that can turn
egress ON is not a guard, it is a bypass.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Protocol

from . import claude_image_tokens as image_rule
from . import local_engine_bar, model_metrics, model_transport, worker_review
from .ai.json_reply import unfenced
from .config import settings

log = logging.getLogger(__name__)

#: Every provider name that may appear in a stored answer. A closed set,
#: because "which engine produced this" is a question with a finite list of
#: answers and an open string invites a typo to become a new provider.
OLLAMA = "ollama"
CLAUDE = "claude"
PROVIDERS = (OLLAMA, CLAUDE)


class ProviderRefused(RuntimeError):
    """The provider would not make the call, and says why.

    A refusal is not an empty answer. The distinction is the same one B44 draws
    for an unreadable file and B50 for an unparseable response: "it did not
    happen, here is the reason" and "it happened and produced nothing" are
    different facts, and only one of them is about the model.

    `cost_usd` is what the failed call was charged in the spend ledger: 0
    when it provably cost nothing, otherwise its reported usage or its worst
    case (`claude_spend.settle_failure`) - a caller adding up a turn's cost
    must count it.
    """

    cost_usd: float = 0.0


def _unbilled(exc: BaseException) -> bool:
    """`reader_transport.unbilled`: only a failure that PROVES the API did no
    billable work releases a reservation; everything else is charged."""
    from . import reader_transport

    return reader_transport.unbilled(exc)


def _charged(entry: dict | None) -> float:
    return float(entry["cost_usd"]) if entry else 0.0


@dataclass(frozen=True)
class PageImage:
    """One image sent WITH a packet (B4 vision reader): a rendered datasheet
    page. Only the Claude provider can carry it, through the one request
    builder (`reader_api.build_request`) and the one transport. `data` is
    base64; `width`/`height` are pixels, used only for the worst-case cost."""

    media_type: str
    data: str
    width: int
    height: int

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data.encode("ascii")).hexdigest()

    @property
    def tokens(self) -> int:
        """Anthropic's published estimate (`claude_image_tokens.image_tokens`)."""
        return image_rule.image_tokens(self.width, self.height)


@dataclass(frozen=True)
class Packet:
    """What is sent. Built by Python, never by a model.

    `num_ctx` and `num_predict` are REQUIRED and explicit. The Phase A matrix
    was run with them pinned for exactly this reason: a defaulted context
    window silently changes what the model saw between two runs that are then
    compared as if they were the same test.
    """

    prompt: str
    num_ctx: int
    num_predict: int
    temperature: float = 0.0
    #: A JSON schema the answer must satisfy. Ollama enforces it in the
    #: engine (`format`); for Claude it is stated in the prompt AND checked in
    #: code here (`schema_errors`) - the gate never depends on the model.
    json_schema: dict | None = None
    #: Stable text sent as a CACHED system block (Claude prompt caching), e.g.
    #: instructions and a standard's text reused across calls. Ollama gets it
    #: prepended to the prompt.
    system: str = ""
    #: The budget step this call is charged to (claude_spend).
    step: str = "unassigned"
    #: Part of the Claude response-cache key (`claude_answer_cache`): a changed prompt must say so.
    prompt_version: str = "unversioned"
    #: Off by default. Measured on the frozen packet: thinking on cost roughly
    #: seven times the wall time for the same answer, and twice ran out of
    #: budget inside the thinking channel and returned nothing at all.
    think: bool = False
    seed: int | None = None
    options: dict[str, object] = field(default_factory=dict)
    #: B4 vision reader: page images sent with the prompt. Empty for every
    #: text-only caller, whose digest and cache key are unchanged by it.
    images: tuple[PageImage, ...] = ()
    #: Seconds for the Claude call; None keeps the 120 s default. A page read
    #: from an image answers at length and needs longer.
    timeout_s: float | None = None
    #: Claude `output_config.effort` ("low" ... "max"); None sends nothing and
    #: keeps the model's default. Measured 2026-09-25 on a datasheet page:
    #: default effort spent ~6,300 output tokens to write ~1,500 of answer.
    effort: str | None = None
    #: Chat tool-use loop (2026-09-27): a FULL Anthropic Messages array
    #: (system/user/assistant/tool_result turns), replacing the single
    #: `prompt` string. None (the default) keeps every existing caller on the
    #: one-prompt path unchanged. When set, `.prompt` is ignored by the
    #: request builder; the response cache's key is the whole request body, so
    #: two different conversations never share a stored answer, and a turn that
    #: stopped for a tool is not an answer and is not kept.
    messages: tuple[dict, ...] | None = None
    #: Anthropic tool definitions offered on this call. Empty for every other caller.
    tools: tuple[dict, ...] = ()
    #: Thinking budget in tokens; None sends no `thinking` field (`_request`, `claude_models.thinking_for`).
    thinking_budget: int | None = None
    #: Messages API `tool_choice` (e.g. {"type": "none"} once the chat tool cap
    #: is reached: the tools stay defined, because the history holds tool
    #: blocks, but none may be called). None leaves the API default.
    tool_choice: dict | None = None
    keep_if: object = None  # the caller's code check of a reply, for the Claude cache

    @property
    def sha256(self) -> str:
        """What was actually sent, so a result can be tied to its input -
        every image included, so two pages never share one cached answer."""
        text = self.prompt if not self.system else self.system + "\x00" + self.prompt
        if self.images:
            text += "".join("\x00image:" + image.sha256 for image in self.images)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Response:
    """What came back, and what produced it.

    `provider` and `model_tag` are not optional and not defaulted: a stored
    answer that cannot name its engine is a claim without provenance.
    `finish_reason` carries Ollama's `done_reason` verbatim, because "stop" and
    "length" are different outcomes and a truncated answer that reads as
    complete is the failure mode the Phase A runs hit twice.
    """

    text: str
    provider: str
    #: As the ENGINE reported it, never as configuration asked for it.
    model_tag: str
    #: sha256 of the response text. There is no content-addressed digest from
    #: either engine, so this is ours: it identifies the answer, not the model.
    digest: str
    finish_reason: str
    prompt_sha256: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    wall_time_s: float = 0.0
    thinking: str = ""
    #: Empty when the packet had no schema or the answer satisfied it; else
    #: why not. A caller treats a non-empty tuple exactly like invalid JSON.
    schema_errors: tuple = ()
    cost_usd: float | None = None
    #: Raw Messages API content blocks (text, tool_use, thinking), in order -
    #: empty for every text-only caller. The chat tool loop reads `tool_use`
    #: blocks from here; `.text` above stays the flattened text, unchanged.
    content_blocks: tuple[dict, ...] = ()

    def __post_init__(self) -> None:
        if self.provider not in PROVIDERS:
            raise ValueError(f"unknown provider {self.provider!r}; expected one of {PROVIDERS}")
        if not self.model_tag:
            raise ValueError(
                "a response with no model tag cannot be stored: provenance is "
                "the one thing this interface exists to guarantee")

    @property
    def truncated(self) -> bool:
        """The cap ended it, not the model - `synthesis.Generation`'s rule."""
        return self.finish_reason == "length"


class ReasoningProvider(Protocol):
    """One method. A third provider must require no change to any caller."""

    name: str

    def reason(self, packet: Packet) -> Response: ...


class OllamaProvider:
    """The local engine, through the one transport allowed to reach it.

    Never calls httpx itself: `model_transport` is on the socket allow-list
    that `test_socket_containment` enforces across the whole package, and it
    re-validates the URL immediately before the socket. A module that opened
    its own connection would fail that test by construction, which is the
    point of it.
    """

    name = OLLAMA

    def __init__(
        self,
        model: str | None = None,
        *,
        timeout: float = 900.0,
        retry_timeouts: bool = False,
    ) -> None:
        #: Configuration's ANSWER, not the engine's. Recorded separately from
        #: the tag the response reports, so the two can disagree visibly.
        self.requested_model = model or answer_model()
        #: Seconds. A 9B model on this four-core CPU takes minutes on a long
        #: packet; model_transport requires the caller to choose.
        self.timeout = timeout
        #: One retry of a call that TIMED OUT (order 163.3). Off by default: a
        #: caller that has decided a timed-out page is not asked again (the
        #: review AI check) keeps that; the datasheet and form readers turn it
        #: on, so one slow answer does not void a sheet.
        self.retry_timeouts = retry_timeouts

    def stream(self, packet: Packet, on_text, cancel=None) -> Response:
        """`reason`, streamed: `on_text(piece)` as text arrives; `cancel`
        (threading.Event) stops the engine and closes the connection."""
        return _ollama_stream(self, packet, on_text, cancel)

    def reason(self, packet: Packet) -> Response:
        # CLAUDE-ONLY REASONING (owner, 16 Dec 2026): the local engine reasons only with the way back on. THE ONE CHOKEPOINT of
        # every `OllamaProvider` reasoning call (factories, scripts, old direct sites): nothing is asked of the local model.
        _local_reasoning_allowed(packet.step)
        if packet.images:
            # The local engine is not a vision reader here; an image packet is
            # refused rather than sent as text that silently lost its page.
            raise ProviderRefused(f"{self.name}: this provider does not read images")
        if local_engine_bar.refuses(packet.step):
            raise ProviderRefused(f"{self.name}: {local_engine_bar.NOTE}")
        options: dict[str, object] = {
            "temperature": packet.temperature,
            "num_ctx": packet.num_ctx,
            "num_predict": packet.num_predict,
            **packet.options,
        }
        if packet.seed is not None:
            options["seed"] = packet.seed
        body = {
            "model": self.requested_model,
            "prompt": (packet.system + "\n\n" + packet.prompt) if packet.system else packet.prompt,
            "stream": False,
            "think": packet.think,
            "options": options,
        }
        if packet.json_schema is not None:
            body["format"] = packet.json_schema
        started = worker_review.beat_now()
        try:
            post = (
                model_transport.post_json_retrying
                if self.retry_timeouts
                else model_transport.post_json
            )
            raw = post("/api/generate", body, timeout=self.timeout)
        # Broad on purpose and it RE-RAISES: every transport failure becomes a named refusal.
        except Exception as exc:
            model_metrics.failed(self.requested_model, started, exc)
            raise ProviderRefused(f"{self.name}: {type(exc).__name__}: {exc}") from exc
        wall = worker_review.beat_now() - started
        model_metrics.note(self.requested_model, wall)

        text = str(raw.get("response") or "").strip()
        # THE ENGINE'S OWN ANSWER about what ran. Falling back to the requested
        # tag would quietly paper over precisely the case worth recording - a
        # floating tag that resolved to something else - so the fallback is
        # marked rather than silent.
        reported = str(raw.get("model") or "")
        model_tag = reported or f"{self.requested_model} (unreported)"
        return Response(
            text=text,
            provider=self.name,
            model_tag=model_tag,
            digest=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            finish_reason=str(raw.get("done_reason") or ""),
            prompt_sha256=packet.sha256,
            tokens_in=raw.get("prompt_eval_count"),
            tokens_out=raw.get("eval_count"),
            wall_time_s=round(wall, 3),
            thinking=str(raw.get("thinking") or ""),
            schema_errors=schema_errors(text, packet.json_schema),
        )


def _local_reasoning_allowed(step: str | None) -> None:
    """Raises `LocalReasoningOff` while Claude-only reasoning holds (`claude_only.refuse_local`); nothing otherwise."""
    from . import claude_only

    claude_only.refuse_local(step)


def _ollama_stream(provider: "OllamaProvider", packet: Packet, on_text, cancel) -> Response:
    """The local engine, streamed through `model_transport.stream_json`."""
    # Claude-only reasoning: see `OllamaProvider.reason`
    _local_reasoning_allowed(packet.step)
    if local_engine_bar.refuses(packet.step):
        raise ProviderRefused(f"{provider.name}: {local_engine_bar.NOTE}")
    options: dict[str, object] = {"temperature": packet.temperature, "num_ctx": packet.num_ctx,
                                  "num_predict": packet.num_predict, **packet.options}
    body = {"model": provider.requested_model,
            "prompt": (packet.system + "\n\n" + packet.prompt) if packet.system else packet.prompt,
            "think": packet.think, "options": options}
    started = time.time()
    parts: list[str] = []
    last: dict = {}
    try:
        # CLOSED on every path (update 7): an open stream holds the local model gate (`local_model_gate`); an exception kept
        # with its traceback would otherwise keep the generator, and the model, until garbage collection
        with contextlib.closing(model_transport.stream_json("/api/generate", body, timeout=provider.timeout,
                                                            cancel=cancel)) as stream:
            for chunk in stream:
                piece = str(chunk.get("response") or "")
                if piece:
                    parts.append(piece)
                    on_text(piece)
                last = chunk
    except Exception as exc:
        raise ProviderRefused(f"{provider.name}: {type(exc).__name__}: {exc}") from exc
    text = "".join(parts).strip()
    stopped = cancel is not None and cancel.is_set()
    return Response(
        text=text, provider=provider.name,
        model_tag=str(last.get("model") or "") or f"{provider.requested_model} (unreported)",
        digest=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        finish_reason="cancelled" if stopped else str(last.get("done_reason") or ""),
        prompt_sha256=packet.sha256, tokens_in=last.get("prompt_eval_count"),
        tokens_out=last.get("eval_count"), wall_time_s=round(time.time() - started, 3))


# ------------------------------------------------------------ JSON schema gate

def _check(value, schema: dict, path: str, errors: list[str]) -> None:
    """The subset of JSON Schema this project uses: type (incl. lists of
    types), enum, properties, required, items. Unknown keywords are ignored."""
    kinds = schema.get("type")
    kinds = [kinds] if isinstance(kinds, str) else (kinds or [])
    ok_type = {
        "object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
        "string": lambda v: isinstance(v, str), "boolean": lambda v: isinstance(v, bool),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "null": lambda v: v is None,
    }
    if kinds and not any(ok_type.get(k, lambda v: False)(value) for k in kinds):
        errors.append(f"{path or '$'}: expected {'/'.join(kinds)}")
        return
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path or '$'}: not one of the allowed values")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key}: required")
        for key, sub in (schema.get("properties") or {}).items():
            if key in value:
                _check(value[key], sub, f"{path}.{key}", errors)
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            _check(item, schema["items"], f"{path}[{i}]", errors)


def schema_errors(text: str, schema: dict | None) -> tuple:
    """() when `schema` is None or `text` is JSON satisfying it."""
    if schema is None:
        return ()
    body = unfenced(text.strip())
    try:
        value = json.loads(body)
    except json.JSONDecodeError:
        return ("not valid JSON",)
    errors: list[str] = []
    _check(value, schema, "", errors)
    return tuple(errors)


# -------------------------------------------------------------- Claude provider

#: Anthropic `stop_reason` -> the `finish_reason` vocabulary Ollama uses, so
#: `Response.truncated` means the same thing for both engines.
_STOP = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length"}


class ClaudeProvider:
    """The Claude API through the ONE approved transport (`reader_transport`).

    The request is built by `reader_api.build_request` - both egress flags,
    https, allowed host and key are checked there - and this class only adds
    the model (from configuration), max_tokens, a CACHED system block and the
    schema instruction. Before the call leaves, `claude_spend.reserve` holds
    its worst case in the ledger, or refuses it if that could cross a USD cap;
    after it returns - or fails - the reservation is settled to tokens and
    cost (never text, never the key), and a failure that may have been billed
    is charged, never dropped.
    """

    name = CLAUDE

    def __init__(self, model: str | None = None, *, transport=None, step: str | None = None,
                 stream_transport=None) -> None:
        self.requested_model = model or settings.claude_reasoning_model
        self._transport = transport
        self._step = step
        #: `reader_transport.stream`, or a test's fake with the same shape.
        self._stream_transport = stream_transport

    def stream(self, packet: Packet, on_text, cancel=None) -> Response:
        """`reason`, streamed. `on_text(piece)` as text arrives; `cancel`
        (threading.Event) closes the connection and the call is recorded as
        cancelled - with what it cost."""
        return _claude_stream(self, packet, on_text, cancel)

    def _send(self):
        if self._transport is None:
            from . import reader_transport
            self._transport = reader_transport.transport()
            if self._transport is None:
                raise ProviderRefused("claude: egress is disabled (STANDARDS_READER_ENABLED / "
                                      "STANDARDS_READER_ALLOW_PUBLIC_EGRESS)")
        return self._transport

    def _request(self, packet: Packet) -> tuple[dict, dict, str]:
        """(request from `reader_api.build_request`, final body, prompt) -
        one builder for a single call and a batch request alike."""
        from dataclasses import replace

        from . import claude_models, reader_api

        prompt = packet.prompt
        if packet.json_schema is not None:
            prompt += ("\n\nReturn ONLY one JSON value that satisfies this JSON schema, with no "
                       "other text:\n" + json.dumps(packet.json_schema, separators=(",", ":")))
        cfg = replace(reader_api.ReaderSettings.from_env(), model=self.requested_model,
                      max_tokens=packet.num_predict,
                      timeout_seconds=float(packet.timeout_s or 120.0))
        # `packet.images` builds the single-content-block request below; in
        # the chat tool loop (`packet.messages` set) any image already rides
        # inside `messages`'s own tool_result blocks, and `packet.images` is
        # only a cost-accounting placeholder (`chat_claude_first.
        # _images_for_accounting`) - never real image data, so it must never
        # reach the real image validator here.
        images = () if packet.messages is not None else packet.images
        try:
            request = reader_api.build_request(
                prompt, cfg=cfg,
                images=[(image.media_type, image.data) for image in images])
        except reader_api.ReaderRefused as exc:
            raise ProviderRefused(f"{self.name}: {exc}") from exc
        body = dict(request["body"])
        if packet.messages is not None:
            # Chat tool loop: the caller's own turns replace the single user
            # message `build_request` made from `prompt` above.
            body["messages"] = list(packet.messages)
        if packet.tools:
            body["tools"] = list(packet.tools)
            if packet.tool_choice:
                body["tool_choice"] = dict(packet.tool_choice)
        if no_temperature(self.requested_model) or packet.thinking_budget:
            # MEASURED 2026-09-25: a 400 on Sonnet 5. Sampling cannot be pinned there,
            # so repeatability rests on the response cache and the code gates.
            # Anthropic also refuses `temperature` while thinking is enabled.
            body.pop("temperature", None)
        else:
            body["temperature"] = packet.temperature
        if packet.thinking_budget:
            body["thinking"] = claude_models.thinking_for(
                self.requested_model, packet.thinking_budget
            )
        claude_models.shape_output(body, self._step or packet.step)
        if packet.effort:
            body["output_config"] = {"effort": packet.effort}
        if packet.system:
            body["system"] = [{"type": "text", "text": packet.system,
                               "cache_control": {"type": "ephemeral"}}]
        return request, body, prompt

    def _response(self, payload: dict | None, packet: Packet, wall: float, cost: float) -> Response:
        """The Response for one Messages answer, fresh or stored."""
        from . import reader_api

        text = reader_api.response_text(payload).strip() if payload else ""
        blocks = tuple((payload or {}).get("content") or []) if isinstance(payload, dict) else ()
        thinking_text = "".join(
            str(b.get("thinking") or "") for b in blocks
            if isinstance(b, dict) and b.get("type") == "thinking")
        usage = (payload.get("usage") if isinstance(payload, dict) else None) or {}
        stop = str((payload or {}).get("stop_reason") or "")
        return Response(
            text=text, provider=self.name,
            model_tag=str((payload or {}).get("model") or "") or f"{self.requested_model} (unreported)",
            digest=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            finish_reason=_STOP.get(stop, stop or "error"), prompt_sha256=packet.sha256,
            tokens_in=usage.get("input_tokens"), tokens_out=usage.get("output_tokens"),
            wall_time_s=round(wall, 3), schema_errors=schema_errors(text, packet.json_schema),
            cost_usd=cost, thinking=thinking_text, content_blocks=blocks,
        )

    def _answered(self, payload: dict | None, packet: Packet, key: str, step: str, wall: float,
                  *, batch: bool = False, reservation=None) -> Response:
        """Ledger, cache and Response for one Messages answer."""
        from . import claude_spend

        usage = payload.get("usage") if isinstance(payload, dict) else None
        reported = str((payload or {}).get("model") or "")
        stop = str((payload or {}).get("stop_reason") or "")
        finish = _STOP.get(stop, stop or "error")
        if reservation is not None:
            entry = claude_spend.settle(reservation, model=reported or self.requested_model,
                                        usage=usage, wall_time_s=wall, finish_reason=finish)
        else:
            entry = claude_spend.record(step=step, model=reported or self.requested_model, usage=usage,
                                        prompt_sha256=packet.sha256, wall_time_s=wall,
                                        finish_reason=finish, batch=batch)
        # #458: only a complete AND valid answer is kept. A truncated one or one
        # that fails its schema would be served again, free, on every repeat.
        claude_spend.keep_answer(key, step, payload, cost_usd=entry["cost_usd"], valid=_valid_for(packet))
        return self._response(payload, packet, wall, entry["cost_usd"])

    def reason_batch(self, packets: list[Packet], *, poll_seconds: float = 30.0, max_wait_s: float = 86400.0,
                     sleep=time.sleep, client=None) -> list[Response]:
        """Many packets through the Message Batches API at half price, one
        Response per packet in order. Cached packets are answered from disk
        and never sent. Before the batch is created, the WORST CASE of every
        uncached request together (batch-priced) must fit the caps, and is
        reserved in one locked step (`claude_spend.reserve_all`) - one
        refusal, nothing sent. A failure to create or finish the batch is
        charged by `claude_spend.settle_failure`. A
        request that errored or expired comes back as an empty "error"
        Response, which a caller's validity check rejects."""
        from . import claude_spend

        if client is None:
            from . import reader_transport
            if not reader_transport.available():
                raise ProviderRefused("claude: egress is disabled (STANDARDS_READER_ENABLED / "
                                      "STANDARDS_READER_ALLOW_PUBLIC_EGRESS)")
            client = reader_transport
        out: list[Response | None] = [None] * len(packets)
        todo: dict[str, tuple[int, Packet, str, str]] = {}
        batch_requests, worsts, request = [], [], None
        for i, packet in enumerate(packets):
            step = self._step or packet.step
            request, body, prompt = self._request(packet)
            stored, key = _stored_answer(step, body, packet)
            if stored is not None:
                out[i] = self._response(stored, packet, 0.0, 0.0)
                continue
            worsts.append((step, claude_spend.worst_case_usd(
                self.requested_model, len(packet.system) + len(prompt), packet.num_predict,
                image_tokens=sum(i.tokens for i in packet.images), batch=True)))
            todo[f"r{i}"] = (i, packet, key, step)
            batch_requests.append({"custom_id": f"r{i}", "params": body})
        if batch_requests:
            held = dict(zip(todo, claude_spend.reserve_all(
                worsts, model=self.requested_model, batch=True)))
            started = time.time()
            try:
                batch = client.batch_create(request["url"], headers=request["headers"],
                                            requests=batch_requests)
                while batch.get("processing_status") != "ended":
                    if time.time() - started > max_wait_s:
                        # Still running at the API, so still billable.
                        raise ProviderRefused(f"{self.name}: batch not ended after {max_wait_s:.0f} s")
                    sleep(poll_seconds)
                    worker_review.beat_now()  # waiting for a batch is a review working, not a hung worker
                    batch = client.batch_retrieve(request["url"], str(batch.get("id")),
                                                  headers=request["headers"])
            except BaseException as exc:
                for reservation in held.values():
                    claude_spend.settle_failure(reservation, exc, unbilled=_unbilled)
                raise
            wall = time.time() - started
            for row in client.batch_results(str(batch.get("results_url")), headers=request["headers"]):
                slot = todo.pop(str(row.get("custom_id")), None)
                if slot is None:
                    continue
                i, packet, key, step = slot
                result = row.get("result") or {}
                message = result.get("message") if result.get("type") == "succeeded" else None
                out[i] = self._answered(message, packet, key, step, wall, batch=True,
                                        reservation=held[str(row.get("custom_id"))])
            for cid, (i, packet, key, step) in todo.items():      # no result row at all
                # Errored and expired batch requests are not billed.
                out[i] = self._answered(None, packet, key, step, wall, batch=True,
                                        reservation=held[cid])
        return out  # type: ignore[return-value]

    def reason(self, packet: Packet) -> Response:
        from . import claude_spend

        step = self._step or packet.step
        request, body, prompt = self._request(packet)
        # RESPONSE CACHE (owner rule 2026-09-25): the same request is answered
        # from disk at USD 0, never re-bought. The key is the whole request body,
        # so a tool-loop turn is its whole conversation and two never collide.
        stored, key = _stored_answer(step, body, packet)
        if stored is not None:
            return self._response(stored, packet, 0.0, 0.0)
        prompt_chars, image_tokens = image_rule.packet_counts(packet, prompt)
        max_tokens = packet.num_predict + (packet.thinking_budget or 0)
        send = self._send()     # egress off refuses here, before anything is held
        held = claude_spend.reserve(
            step, claude_spend.worst_case_usd(self.requested_model, prompt_chars,
                                              max_tokens, image_tokens=image_tokens),
            model=self.requested_model, prompt_sha256=packet.sha256)
        started = time.time()
        try:
            with worker_review.keep_beating():  # a long Claude call beats the worker's heartbeat (it is working, not hung)
                payload = send(request["url"], headers=request["headers"], body=body,
                               timeout=request["timeout"])
        except BaseException as exc:
            # MAY HAVE BEEN BILLED (a read timeout after the API did the
            # work): charged its worst case unless it provably was not.
            charged = _charged(claude_spend.settle_failure(held, exc, unbilled=_unbilled))
            if isinstance(exc, (ProviderRefused, claude_spend.StopRun)) or not isinstance(exc, Exception):
                if isinstance(exc, ProviderRefused):
                    exc.cost_usd = charged
                raise
            # The type and the transport's own message (status + host + error
            # TYPE only - reader_transport never puts headers in it).
            refused = ProviderRefused(f"{self.name}: {type(exc).__name__}: {exc}")
            # #872: and, for the one failure the owner must act on, plain words.
            why = claude_spend.failure_words(exc)
            if why:
                refused = ProviderRefused(f"{refused} - {why}")
            refused.cost_usd = charged
            raise refused from exc
        return self._answered(
            payload, packet, key, step, time.time() - started, reservation=held
        )


def _stream_delta(block: dict | None, delta: dict, parts: list[str], on_text) -> None:
    """One `content_block_delta` into its block (None: a block never started), and
    text to the reader as it arrives."""
    dtype = delta.get("type")
    if dtype == "input_json_delta":
        if block is not None:
            block["_input_json"] = block.get("_input_json", "") + str(delta.get("partial_json") or "")
    elif dtype == "thinking_delta":
        if block is not None:
            block["thinking"] = block.get("thinking", "") + str(delta.get("thinking") or "")
    elif dtype == "signature_delta":
        # A thinking block is only valid when sent back WITH its
        # signature (2026-09-30: it was dropped, so round 2 of a
        # thinking turn with a tool call was refused).
        if block is not None:
            block["signature"] = str(delta.get("signature") or "")
    else:
        piece = str(delta.get("text") or "")
        if piece:
            parts.append(piece)
            on_text(piece)
            if block is not None and block.get("type") == "text":
                block["text"] = block.get("text", "") + piece


def _claude_stream(provider: "ClaudeProvider", packet: Packet, on_text, cancel) -> Response:
    """The Messages API through `reader_transport.stream`: the same gates and worst-case
    RESERVATION, settled AFTER whether it finished, was stopped (it cost what it produced)
    or failed (may have been billed: its reported final usage, else its worst case). A
    refusal raises `ProviderRefused`, charged. A stored answer is played back through
    `on_text` once, whole, at USD 0; only a stream that finished by itself is kept."""
    from . import claude_spend

    step = provider._step or packet.step
    request, body, prompt = provider._request(packet)
    stored, key = _stored_answer(step, body, packet)
    if stored is not None:
        response = provider._response(stored, packet, 0.0, 0.0)
        on_text(response.text)
        return response
    prompt_chars, image_tokens = image_rule.packet_counts(packet, prompt)
    max_tokens = packet.num_predict + (packet.thinking_budget or 0)
    send = provider._stream_transport
    if send is None:
        from . import reader_transport
        if not reader_transport.available():
            raise ProviderRefused("claude: egress is disabled (STANDARDS_READER_ENABLED / "
                                  "STANDARDS_READER_ALLOW_PUBLIC_EGRESS)")
        send = reader_transport.stream
    held = claude_spend.reserve(
        step, claude_spend.worst_case_usd(provider.requested_model, prompt_chars, max_tokens, image_tokens),
        model=provider.requested_model, prompt_sha256=packet.sha256)
    started = time.time()
    parts: list[str] = []
    usage: dict = {}
    #: True once `message_delta` has reported the call's final output count -
    #: only then is `usage` the whole bill rather than a partial one.
    final_usage = False
    model = provider.requested_model
    stop = ""
    #: Tool-loop streaming: a `tool_use` or `thinking` block arrives as separate events,
    #: assembled here by index and finished (`input` parsed) at `content_block_stop`.
    blocks: dict[int, dict] = {}
    order: list[int] = []
    try:
        for event in send(request["url"], headers=request["headers"], body=body,
                          timeout=request["timeout"], cancel=cancel):
            kind = event.get("type")
            if kind == "message_start":
                message = event.get("message") or {}
                model = str(message.get("model") or model)
                usage.update(message.get("usage") or {})
            elif kind == "content_block_start":
                idx = event.get("index")
                block = dict(event.get("content_block") or {})
                if block.get("type") == "tool_use":
                    block["_input_json"] = ""
                blocks[idx] = block
                if idx not in order:
                    order.append(idx)
            elif kind == "content_block_delta":
                _stream_delta(blocks.get(event.get("index")), event.get("delta") or {}, parts, on_text)
            elif kind == "content_block_stop":
                block = blocks.get(event.get("index"))
                if block is not None and block.get("type") == "tool_use":
                    try:
                        block["input"] = json.loads(block.pop("_input_json", "") or "{}")
                    except json.JSONDecodeError:
                        block["input"] = {}
            elif kind == "message_delta":
                usage.update(event.get("usage") or {})
                final_usage = final_usage or "output_tokens" in (event.get("usage") or {})
                stop = str((event.get("delta") or {}).get("stop_reason") or stop)
    except BaseException as exc:
        charged = _charged(claude_spend.settle_failure(
            held, exc, unbilled=_unbilled, usage=usage if final_usage else None, model=model))
        if isinstance(exc, (ProviderRefused, claude_spend.StopRun)) or not isinstance(exc, Exception):
            if isinstance(exc, ProviderRefused):
                exc.cost_usd = charged
            raise
        refused = ProviderRefused(f"{provider.name}: {type(exc).__name__}: {exc}")
        refused.cost_usd = charged
        raise refused from exc
    text = "".join(parts).strip()
    stopped = cancel is not None and cancel.is_set()
    if stopped and not usage.get("output_tokens"):
        # Stopped before the provider reported its count: charge a generous
        # estimate of what was produced, so the ledger errs towards spent.
        usage["output_tokens"] = len(text) // 3 + 1
    finish = "cancelled" if stopped else _STOP.get(stop, stop or "error")
    entry = claude_spend.settle(held, model=model, usage=usage,
                                wall_time_s=time.time() - started, finish_reason=finish)
    if finish == "refusal":
        refused = ProviderRefused(f"{provider.name}: the model declined this request")
        refused.cost_usd = entry["cost_usd"]
        raise refused
    content_blocks = tuple(blocks[i] for i in order if i in blocks)
    if finish == "stop":
        claude_spend.keep_answer(
            key,
            step,
            {
                "model": model,
                "stop_reason": stop,
                "content": list(content_blocks),
                "usage": usage,
            },
            cost_usd=entry["cost_usd"],
            valid=_valid_for(packet),
        )
    thinking_text = "".join(
        str(b.get("thinking") or "") for b in content_blocks if b.get("type") == "thinking")
    return Response(
        text=text, provider=provider.name, model_tag=model or f"{provider.requested_model} (unreported)",
        digest=hashlib.sha256(text.encode("utf-8")).hexdigest(), finish_reason=finish,
        prompt_sha256=packet.sha256, tokens_in=usage.get("input_tokens"),
        tokens_out=usage.get("output_tokens"), wall_time_s=round(time.time() - started, 3),
        cost_usd=entry["cost_usd"], thinking=thinking_text, content_blocks=content_blocks)


def no_temperature(model: str) -> bool:
    """True for an id in `settings.claude_models_without_temperature` (prefix match)."""
    name = (model or "").lower()
    return any(name == p or name.startswith(p + "-") for p in settings.claude_models_without_temperature)


# ----------------------------------------------------------- response cache

def _cache_version(packet: Packet) -> str:
    """What the request body cannot say: the prompt's version, and the seed of a
    caller that asks once per seed (the seed is not sent to this engine)."""
    return (
        packet.prompt_version
        if packet.seed is None
        else f"{packet.prompt_version}|seed={packet.seed}"
    )


def _valid_for(packet: Packet):
    """The packet's own check on an answer, for keeping it and for serving it again."""
    keep = packet.keep_if or (lambda _text: True)
    return lambda text: not schema_errors(text, packet.json_schema) and keep(text)


def _stored_answer(step: str, body: dict, packet: Packet) -> tuple[dict | None, str]:
    from . import claude_spend

    return claude_spend.answer_on_file(step, body, version=_cache_version(packet),
                                       valid=_valid_for(packet), prompt_sha256=packet.sha256)


# ------------------------------------------------------------------- selection

#: Why Claude may not be used - a closed list, so a screen can say it in
#: plain words without parsing `claude_available`'s message.
UNAVAILABLE_PROVIDER_OFF = "PROVIDER_OFF"
UNAVAILABLE_EGRESS_OFF = "EGRESS_OFF"
UNAVAILABLE_KEY_MISSING = "KEY_MISSING"
#: #501: the provider switch says "per task" and this step's own engine
#: setting does not say claude.
UNAVAILABLE_TASK_LOCAL = "TASK_ENGINE_LOCAL"
#: 12 Nov 2026 (owner, #1584): this run's plan keeps it on this computer (Local only, or a part the plan put on the local
#: model): `review_engine.barring`.
UNAVAILABLE_RUN_LOCAL = "RUN_LOCAL_ONLY"

#: #501 (owner decision, 12 Oct 2026): REASONING_PROVIDER=per_task. The Claude
#: lane may open ONLY for a step whose OWN engine setting says "claude"
#: (the AI reader, the AI matcher, the AI engineering check); every other
#: step stays on the local model. Two steps without a setting of their own follow another step's setting:
#: in a Claude-lane review run, clause_check_proposal follows AI_CLAUSE_REVIEW_ENGINE and field naming
#: (b4-naming2) follows MATCH_ENGINE; requirement_value_question stays local (LP3, 17 Nov 2026;
#: `local_engine_bar.engine_value`). `claude` still means "every reasoning step",
#: and `ollama` still means "nothing leaves": the provider switch stays the
#: master switch, checked first.
PER_TASK = "per_task"


def _provider_setting() -> str:
    return (settings.reasoning_provider or "").strip().lower()


def claude_unavailable() -> tuple[str | None, str]:
    """(code, why) - code is None when Claude may be used. The ONE place the
    three local conditions are checked; `claude_available` is a view of it.
    Never the key itself, only whether one is present.

    This is the question of every step WITHOUT an engine setting of its own.
    Under `per_task` the answer is no: such a step stays local. Except two (LP3, 17 Nov 2026): in a Claude-lane
    review run, clause_check_proposal follows AI_CLAUSE_REVIEW_ENGINE and field naming (b4-naming2) follows
    MATCH_ENGINE, through `claude_for_task`; requirement_value_question stays local."""
    if _provider_setting() != CLAUDE:
        return UNAVAILABLE_PROVIDER_OFF, f"REASONING_PROVIDER={settings.reasoning_provider!r}"
    return _lane_unavailable()


def claude_unavailable_for_task(engine: str | None) -> tuple[str | None, str]:
    """#501: the same question for a step that has its OWN engine setting
    (`engine` is that setting's value). Claude may be used when

      * REASONING_PROVIDER=claude (every reasoning step; unchanged), or
      * REASONING_PROVIDER=per_task AND this step's engine says "claude",

    and, in both cases, the two egress flags are on and a key is present.
    REASONING_PROVIDER=ollama refuses whatever the step's setting says: the
    provider switch is checked FIRST (r2 S5), so one line in `.env` still
    keeps every document on the machine."""
    provider = _provider_setting()
    if provider == CLAUDE:
        return _lane_unavailable()
    if provider != PER_TASK:
        return UNAVAILABLE_PROVIDER_OFF, f"REASONING_PROVIDER={settings.reasoning_provider!r}"
    if (str(engine or "")).strip().lower() != CLAUDE:
        return UNAVAILABLE_TASK_LOCAL, "this step's own engine setting is not claude"
    return _lane_unavailable()


def claude_for_task(engine: str | None, role: str = "reasoning", *, step: str | None = None):
    """#819: the Claude provider for a step whose OWN engine setting says
    claude, when - and only when - the caller's prompt may leave: the lane is
    open for that step (`claude_unavailable_for_task`) AND every document the
    caller declared is on the owner's approved list (`claude_approved.refusal`
    is None; with the list not enforced that check passes, as everywhere).
    Otherwise None, and the caller keeps the engine it had.

    The owner allowed standards text to the cloud model on 12 Oct 2026, under
    the approved-documents list. So a step whose prompt carries a standard
    (the full AI engineering check, the CRS wording) may run on Claude for a
    review whose standards are ALL approved - and stays local, as before, for
    any review where one is not. Nothing here opens the lane: the same check
    is made again where every call reserves its cost."""
    from . import claude_approved, claude_only

    if claude_only.on():
        # CLAUDE-ONLY REASONING (owner, 16 Dec 2026): every step's engine is the connected Claude app, whatever its own setting says;
        # the app's send gate decides at send time what may go (a refusal is shown, never answered locally instead)
        return claude_only.app_provider(step)
    if str(engine or "").strip().lower() != CLAUDE:
        return None
    if claude_unavailable_for_task(engine)[0] is not None:
        return None
    if claude_approved.refusal() is not None:
        return None
    model = settings.claude_labelling_model if role == "labelling" else settings.claude_reasoning_model
    return ClaudeProvider(model, step=step)


_REJECTED = re.compile(  # anchored: the rejection report is the whole text or what follows "<type>: ", and it ends the text; ASCII digits only
    r"(?:^|: )(?P<status>[0-9]{3}) from [A-Za-z0-9.\-]{1,80} \((?P<kind>[a-z][a-z_]{0,39})(?:: (?P<sentence>.{1,200}))?\)$"
)


def refused_words(exc: BaseException) -> str:
    """The screen reason for a provider that would not answer. NEVER the exception's own text: a `ProviderRefused` wraps every
    kind of exception, and its text can hold anything. It shows only what `reader_transport` reports for an API rejection (the
    status, the error TYPE and, for a closed list, one of OUR fixed sentences), else a generic line."""
    from . import reader_transport

    if isinstance(exc, LocalReasoningOff):  # our own fixed sentence, never the exception's text
        from . import claude_only

        return claude_only.LOCAL_OFF_WORDS
    # our own fixed sentence: the paid API is never called (Claude-only reasoning)
    if reader_transport.paid_refusal_in(exc):
        return reader_transport.PAID_API_WORDS
    found = _REJECTED.search(str(exc))
    if not found:
        return "the answer model would not answer (the provider refused the request)"
    detail = f"{found['status']}, {found['kind']}"
    sentence = found["sentence"]
    if sentence and reader_transport.is_fixed_sentence(sentence):
        detail += f"; {sentence}"
    return f"the answer model would not answer ({detail})"


#: #870: what a review step says when it ran on the local model because the
#: cloud model's call FAILED (an API error, a time-out). Not a budget cap -
#: that is the owner's limit and stays a stop.
CLOUD_CALL_FAILED = "ran on the local model: the cloud model's call failed"


def _lane_unavailable() -> tuple[str | None, str]:
    """The lane's own two conditions: both egress flags, and a key. First: a run whose plan keeps it on this computer
    (`review_engine.barring`) has no lane at all."""
    from . import reader_api, review_engine

    if review_engine.claude_barred():
        return UNAVAILABLE_RUN_LOCAL, review_engine.BARRED_WORDS

    cfg = reader_api.ReaderSettings.from_env()
    if not (cfg.enabled and cfg.allow_public_egress):
        return UNAVAILABLE_EGRESS_OFF, "standards-reader egress flags are off"
    import os
    if not (str(os.environ.get(reader_api.API_KEY_ENV) or "").strip()
            or str(settings.anthropic_api_key or "").strip()):
        return UNAVAILABLE_KEY_MISSING, "no ANTHROPIC_API_KEY"
    return None, "claude"


def claude_lane_open() -> bool:
    """#482: whether the Claude lane itself is open (both egress flags and a
    key), whichever step or chat choice would use it. Screens that state the
    privacy posture read this, not the provider switch alone."""
    return _lane_unavailable()[0] is None


def claude_available() -> tuple[bool, str]:
    """Whether Claude may be used, and if not, why (never the key itself)."""
    code, why = claude_unavailable()
    return code is None, why


def get_provider(role: str = "reasoning", *, step: str | None = None) -> ReasoningProvider:
    """The configured provider. `role` = "reasoning" (Sonnet class) or
    "labelling" (Haiku class). Claude only when `claude_available()`;
    otherwise the local engine, and the reason is logged - a fallback is never
    silent.

    CLAUDE-ONLY REASONING (owner, 16 Dec 2026; `claude_only`): the connected Claude app answers every step (it waits for the app
    when it is away); the local engine only while the way back `LOCAL_REASONING_ENABLED` is on."""
    from . import claude_only

    if claude_only.on():
        return claude_only.app_provider(step)
    ok, why = claude_available()
    if ok:
        model = settings.claude_labelling_model if role == "labelling" else settings.claude_reasoning_model
        return ClaudeProvider(model, step=step)
    if (settings.reasoning_provider or "").strip().lower() == CLAUDE:
        log.warning("reasoning provider: claude requested but not available (%s); using ollama", why)
    return OllamaProvider()


def answer_model() -> str:
    """The local answer model in use (`answer_model_choice`: never a model proven unusable here, such as one too large)."""
    from . import answer_model_choice

    return answer_model_choice.name()


# ------------------------------------------------------------------- Claude-only reasoning (owner, 16 Dec 2026)


class LocalReasoningOff(ProviderRefused):
    """The local model was asked to REASON while Claude-only reasoning holds (`claude_only`): nothing was sent anywhere and nothing
    was written. Its screen words are `claude_only.LOCAL_OFF_WORDS` (`refused_words`), never this exception's text."""


class LocalOffProvider:
    """The engine of a step whose caller asked for the LOCAL model by name (a person's "Local only" choice in chat) while
    Claude-only reasoning holds: it refuses every call (`LocalReasoningOff`). A person's local choice is never turned into a Claude
    request (it was not consent to send anything), and the local model does not reason."""

    name = OLLAMA
    requested_model = "not used (Claude-only reasoning)"

    def __init__(self, *_a, **_kw) -> None:
        self.timeout = 0.0

    def reason(self, packet: Packet, cancel=None) -> Response:
        del packet, cancel
        raise LocalReasoningOff("local reasoning is switched off")

    def stream(self, packet: Packet, on_text, cancel=None) -> Response:
        del on_text
        return self.reason(packet, cancel)

    def reason_batch(self, packets, **_kw):
        return [self.reason(p) for p in packets]


def local_provider(model: str | None = None, *, step: str | None = None, timeout: float = 900.0,
                   retry_timeouts: bool = False):  # fmt: skip
    """THE ONE FACTORY of a reasoning step's local engine. Claude-only reasoning (the default): the connected Claude app answers the
    step instead (`claude_only.app_provider`: same send gate; waits when the app is away). The way back `LOCAL_REASONING_ENABLED`
    on: the local model, exactly as `OllamaProvider(...)` before."""
    from . import claude_only

    if claude_only.on():
        return claude_only.app_provider(step)
    kw: dict = {"timeout": timeout}  # as the old call sites built it: the model only when one is named
    if retry_timeouts:
        kw["retry_timeouts"] = True
    return OllamaProvider(model, **kw) if model else OllamaProvider(**kw)


def local_fallback_allowed() -> bool:
    """May a step whose Claude call failed or was refused be answered by the LOCAL model instead (#838, #870)? Only with the way back
    `LOCAL_REASONING_ENABLED` on. Under Claude-only reasoning the failure is shown as it is and the local model never stands in."""
    from . import claude_only

    return claude_only.local_allowed()

