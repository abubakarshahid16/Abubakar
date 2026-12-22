"""The label job's money lane (owner decision 1, 11 Nov 2026): one call through the app's one Claude lane, booked on an
INJECTED order ledger.

`Lane.call` reserves the call's worst case on the ledger BEFORE anything is sent (the ledger raises when the order's stop
would be passed), sends through `agent_claude._call` (`reader_transport` + `claude_spend.metered`: the app's own caps),
and settles with the real usage afterwards. A transport failure is retried and charged at its worst case (the safe
side); a reply that came back, also a bad one the app paid for, is booked at its real usage. `CapLedger` is an
in-process ledger with a hard stop; a shared, file-backed ledger is injected instead when one exists.

CLAUDE-ONLY REASONING (owner, 16 Dec 2026): in the running app the call goes to the Claude app connected to this computer instead
(`app_call`: the shared adapter `claude_host.HostProvider`, one app task, USD 0, booked on the ledger at USD 0), under the step of
the standards lane's user that opened the call (`APP_STEPS`); a call outside the standards lane is refused before anything is
written. The send gate is the same: the lane's declaration (`standards_lane.open_for`) is what `claude_approved.refusal` reads,
asked before the request is written and again after any wait for the app. The answer comes back in the API's shape (one text
block holding the JSON object {"answers": [...]}), so the label job, the rule approval step and its judge read it unchanged.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from typing import Protocol

from . import agent_claude, claude_spend, rule_labels

MAX_RETRIES = 2
RETRY_BASE_SECONDS = 4.0
#: The step name on the Claude app of each standards lane user (REVIEW.md: every reasoning step names itself).
APP_STEPS = {
    "standards converter": "rule-labels",
    "rule approval": "rule-second-approval",
    "rule approval judge": "rule-second-judge",
}
#: What every answer of this lane is: one object holding the list "answers" (the label passes, the approval step and its judge).
ANSWER_SCHEMA = {
    "type": "object",
    "required": ["answers"],
    "properties": {"answers": {"type": "array", "items": {"type": "object"}}},
}


#: Said when a step that needs a model of ANOTHER family than the ones that already answered would run on the Claude app (the app
#: is always Claude): it is refused before anything is sent, and the rule stays unlabelled / not approved.
SAME_FAMILY_WORDS = (
    "not run on the Claude app: this step needs a model of another family than the Claude models that already answered, and "
    "the app is always Claude; the rules stay unlabelled or not approved"
)


def app_refuses(models) -> str | None:
    """Under Claude-only reasoning (the app answers), SAME_FAMILY_WORDS when any model that already answered is Claude; else None."""
    from . import claude_only

    if not claude_only.on():
        return None
    return (
        SAME_FAMILY_WORDS
        if any("claude" in str(m or "").lower() for m in models)
        else None
    )


class NotInLane(RuntimeError):
    """A call to the Claude app outside the standards lane: nothing was written."""

    code = "not_in_standards_lane"


def _packet(parts: dict, max_tokens: int, step: str):
    """The API body parts as one app request: the system texts, the messages' text, their pictures."""
    from .reasoning_provider import Packet, PageImage

    def texts(blocks) -> list[str]:
        if isinstance(blocks, str):
            return [blocks]
        return [
            str(b.get("text") or "")
            for b in blocks or ()
            if isinstance(b, dict) and b.get("type") == "text"
        ]

    images = tuple(
        PageImage(media_type=str((b.get("source") or {}).get("media_type") or "image/png"),
                  data=str((b.get("source") or {}).get("data") or ""), width=0, height=0)
        for m in parts.get("messages") or () for b in (m.get("content") if isinstance(m.get("content"), list) else ())
        if isinstance(b, dict) and b.get("type") == "image"
    )  # fmt: skip
    prompt = "\n\n".join(
        t for m in parts.get("messages") or () for t in texts(m.get("content"))
    )
    return Packet(prompt=prompt, num_ctx=0, num_predict=int(max_tokens), json_schema=ANSWER_SCHEMA,
                  system="\n\n".join(texts(parts.get("system"))), step=step, prompt_version=step, images=images)  # fmt: skip


def app_call(parts: dict, max_tokens: int) -> dict:
    """One call of this lane on the connected Claude app; the answer in the API's shape (USD 0). Refused outside the standards
    lane, before anything is written."""
    from . import claude_only, standards_lane

    step = APP_STEPS.get(standards_lane.current_user())
    if step is None:
        raise NotInLane(
            "this call was not opened by a user of the standards lane; nothing is sent"
        )
    response = claude_only.app_provider(step).reason(_packet(parts, max_tokens, step))
    return {
        "model": response.model_tag,
        "content": [{"type": "text", "text": response.text}],
        "stop_reason": "max_tokens" if response.truncated else "end_turn",
        "usage": {},
    }


class Ledger(Protocol):
    """What the job needs of an order ledger: `reserve(worst)` raises before anything is sent when the order's stop
    would be passed and returns a reservation id; `settle(...)` closes it with the real cost; `run_usd` is what this
    object has settled."""

    run_usd: float

    def reserve(self, worst: float) -> str: ...

    def settle(
        self,
        worst: float,
        *,
        usd: float,
        model: str,
        kind: str,
        ok: bool,
        ids: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        rid: str | None = None,
    ) -> None: ...


class OrderStopReached(RuntimeError):
    """The order's USD stop would be passed: the call is not sent."""

    code = "order_stop_usd"


class CapLedger:
    """An in-process ledger with a hard stop: settled USD plus every open reservation at its worst case plus this
    call's worst case must stay at or under `stop_usd`. For a shared, file-backed ledger inject another object."""

    def __init__(self, stop_usd: float) -> None:
        if stop_usd <= 0:
            raise ValueError("the stop must be above zero")
        self.stop, self.run_usd = float(stop_usd), 0.0
        self._open: dict[str, float] = {}
        self._lock = threading.Lock()
        self._n = 0
        #: one entry per settled call: model, kind, ok, rules asked, tokens and USD (no text), for the run's report
        self.log: list[dict] = []

    def reserve(self, worst: float) -> str:
        with self._lock:
            if self.run_usd + sum(self._open.values()) + float(worst) > self.stop:
                raise OrderStopReached(f"order stop USD {self.stop:.2f}")
            self._n += 1
            rid = f"r{self._n}"
            self._open[rid] = float(worst)
            return rid

    def settle(
        self,
        worst: float,
        *,
        usd: float,
        model: str,
        kind: str,
        ok: bool,
        ids: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        rid: str | None = None,
    ) -> None:
        with self._lock:
            key = (
                rid
                if rid in self._open
                else next((k for k, v in self._open.items() if v == float(worst)), None)
            )
            if key:
                del self._open[key]
            self.run_usd += float(usd)
            self.log.append(
                {
                    "model": model,
                    "kind": kind,
                    "ok": bool(ok),
                    "rules": ids,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "usd": float(usd),
                }
            )


class Lane:
    """One call through the app's one lane (`agent_claude._call`: reader_transport + claude_spend.metered), reserved on
    the injected ledger first. A transport failure is retried and charged at its worst case (the safe side); a reply
    that came back (also a bad one the app paid for) is booked at its real usage."""

    def __init__(
        self,
        ledger: Ledger,
        send: Callable | None = None,
        env: dict | None = None,
        retry_base: float = RETRY_BASE_SECONDS,
    ) -> None:
        self.ledger, self.send, self.env, self.retry_base = (
            ledger,
            send,
            env,
            retry_base,
        )
        self._tl = threading.local()

    def _recording(self) -> Callable:
        raw = agent_claude._transport(self.send)

        def send(url, *, headers, body, timeout):
            self._tl.last = None
            resp = raw(url, headers=headers, body=body, timeout=timeout)
            self._tl.last = resp
            return resp

        return send

    def _settle_bad_reply(self, model: str, worst: float, n: int, rid: str) -> None:
        resp = getattr(self._tl, "last", None)
        usage = (
            resp.get("usage")
            if isinstance(resp, dict) and isinstance(resp.get("usage"), dict)
            else None
        )
        if usage:
            tin = sum(
                int(usage.get(k) or 0)
                for k in (
                    "input_tokens",
                    "cache_creation_input_tokens",
                    "cache_read_input_tokens",
                )
            )
            self.ledger.settle(
                worst,
                usd=float(claude_spend.cost_usd(model, usage)),
                model=agent_claude._answered_model(resp),
                kind="label",
                ok=False,
                ids=n,
                input_tokens=tin,
                output_tokens=int(usage.get("output_tokens") or 0),
                rid=rid,
            )
        else:
            self.ledger.settle(
                worst,
                usd=worst,
                model="no answer",
                kind="label",
                ok=False,
                ids=n,
                rid=rid,
            )

    def call(
        self, model: str, parts: dict, max_tokens: int, n_rules: int
    ) -> tuple[dict, float]:
        chars = sum(
            len(json.dumps(parts.get(k), ensure_ascii=False, default=str))
            for k in ("messages", "system")
        )
        worst = claude_spend.worst_case_usd(model, chars, int(max_tokens))
        from . import claude_only

        if claude_only.on():  # the running app: the connected Claude app answers (USD 0), never the paid API
            return self._on_app(parts, max_tokens, n_rules)
        for attempt in range(MAX_RETRIES + 1):
            rid = self.ledger.reserve(
                worst
            )  # raises OrderStopReached BEFORE anything is sent
            self._tl.last = None
            try:
                answer, usd = agent_claude._call(
                    model, parts, max_tokens, self._recording(), self.env, None
                )
            except agent_claude.AgentBudgetStop:
                self.ledger.settle(
                    worst,
                    usd=0.0,
                    model="no answer",
                    kind="label",
                    ok=False,
                    ids=n_rules,
                    rid=rid,
                )
                raise
            except agent_claude.AgentTransportError:
                self.ledger.settle(
                    worst,
                    usd=worst,
                    model="no answer",
                    kind="label",
                    ok=False,
                    ids=n_rules,
                    rid=rid,
                )
                if attempt < MAX_RETRIES:
                    time.sleep(self.retry_base * (2**attempt))
                    continue
                raise
            except agent_claude.AgentBadReply:
                self._settle_bad_reply(model, worst, n_rules, rid)
                raise
            except (
                Exception
            ):  # after a send the call may have been billed: booked at its worst case
                self.ledger.settle(
                    worst,
                    usd=worst,
                    model="no answer",
                    kind="label",
                    ok=False,
                    ids=n_rules,
                    rid=rid,
                )
                raise
            use = answer.get("usage") if isinstance(answer.get("usage"), dict) else {}
            tin = sum(
                int(use.get(k) or 0)
                for k in (
                    "input_tokens",
                    "cache_creation_input_tokens",
                    "cache_read_input_tokens",
                )
            )
            self.ledger.settle(
                worst,
                usd=usd,
                model=agent_claude._answered_model(answer),
                kind="label",
                ok=True,
                ids=n_rules,
                input_tokens=tin,
                output_tokens=int(use.get("output_tokens") or 0),
                rid=rid,
            )
            return answer, usd
        raise agent_claude.AgentTransportError("retries_exhausted")

    def _on_app(self, parts: dict, max_tokens: int, n_rules: int) -> tuple[dict, float]:
        """The call on the connected Claude app, booked on the ledger at USD 0 (nothing is billed). The app could not answer:
        `agent_claude.AgentTransportError` with the closed code "claude_app", as a failed send (the job counts it by type)."""
        from . import claude_host

        rid = self.ledger.reserve(0.0)
        try:
            answer = app_call(parts, max_tokens)
        except claude_host.HostRefused as exc:
            self.ledger.settle(
                0.0,
                usd=0.0,
                model="no answer",
                kind="label",
                ok=False,
                ids=n_rules,
                rid=rid,
            )
            raise agent_claude.AgentTransportError("claude_app") from exc
        except Exception:
            self.ledger.settle(
                0.0,
                usd=0.0,
                model="no answer",
                kind="label",
                ok=False,
                ids=n_rules,
                rid=rid,
            )
            raise
        if (
            rule_labels.family(answer["model"]) == "unknown"
        ):  # an app answer with no model name never settles anything
            self.ledger.settle(
                0.0,
                usd=0.0,
                model="no answer",
                kind="label",
                ok=False,
                ids=n_rules,
                rid=rid,
            )
            raise agent_claude.AgentBadReply("app_model_unknown")
        self.ledger.settle(
            0.0,
            usd=0.0,
            model=answer["model"],
            kind="label",
            ok=True,
            ids=n_rules,
            rid=rid,
        )
        return answer, 0.0
