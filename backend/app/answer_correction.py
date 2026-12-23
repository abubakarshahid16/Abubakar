"""ONE BOUNDED, EVIDENCE-BASED CORRECTION of a Claude query reply whose quotes failed the page check (owner's planner correction, 1 Dec
2026, item 6: "a bounded evidence-based correction attempt when an answer fails verification. Do not weaken the quote check or
fabricate evidence").

When NO point of a Claude-lane query reply was confirmed by `answer.verify_claims` (its quoted words were not on the page it cited),
the model is asked once more, with the same sources, told exactly which quotes were not found and why, and reminded of the rule. The new
reply goes through the SAME unchanged check; it is used only if at least one of its points is verified, else the first refusal stands.
Nothing is copied into the reply by code, no quote is relaxed, and the sources are the same ones the engineer kept.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

MAX_LISTED = 8
CORRECTION = (
    "\n\nCORRECTION NEEDED. Your previous reply was rejected: the quoted words of these points were not found on the page of the source "
    "they cite:\n{failed}\n"
    "Write the reply again from the SAME numbered sources. Rules: write each point as your own sentence, then cite it as "
    '[S1 "exact words"] where the 5 to 20 words are copied character for character from that source (no paraphrase inside the quote '
    "marks, no words from the question or from the contractor's material). A point no source states: write that the sources do not "
    "state it, without a citation. Never cite a source for something it does not say."
)


#: Asked when a sentence says a value is not stated and a given source prints one close to its subject (`answer_denials`).
REREAD = (
    "\n\nREAD THESE SOURCES AGAIN. Your previous reply says a value is not stated, but sources you were given print such a value close to the "
    "same subject:\n{denied}\n"
    "Read each named source in full. Write now ONLY the sentences that give those values, as the evaluation; every other part of the reply is "
    "kept as it was and is not written again. When a source answers the point, give each value in one sentence with its unit, the name of the "
    'value and what exactly it applies to (which item, which limit), and cite it as [S1 "exact words"]. When the value belongs to '
    "something else, say again that it is not stated. Give the item its stance as in your previous reply."
)


def correction_prompt(prompt: str, dropped: list[dict]) -> str | None:
    """The first prompt with the correction note, or None when nothing was dropped for a quote (no correction can help then)."""
    failed = [
        d
        for d in dropped
        if "quote" in str(d.get("why", "")) or "source number" in str(d.get("why", ""))
    ]
    if not failed:
        return None
    listed = "\n".join(f"- {d['text'][:240]} ({d['why']})" for d in failed[:MAX_LISTED])
    more = (
        f"\n- and {len(failed) - MAX_LISTED} more" if len(failed) > MAX_LISTED else ""
    )
    return prompt + CORRECTION.format(failed=listed + more)


def corrected(prompt: str, dropped: list[dict], passages: list[dict], question: str, *, dropped_out: list[dict] | None = None):
    """(the second raw reply, its verify_claims result, its milliseconds), or None: when the engine is not the connected Claude app,
    when nothing was dropped for a quote, when the second call fails in any way (the first refusal stands; a refused model HOST, a
    misconfigured privacy boundary, still propagates), or when the second reply verifies no point either. Its cut-off is checked as
    the first reply's is."""
    again = correction_prompt(prompt, dropped)
    asked = None if again is None else _asked_again(again, passages)
    if asked is None:
        return None
    from . import answer

    second, took_ms = asked
    text = (second.get("response") or "").strip()
    if second.get("done_reason") == "length":
        text = answer.strip_half_citation(text)
    # a query reply (the only caller): its failed sentences are kept and labelled, as the first reply's are; listed in `dropped_out`
    checked = answer.verify_claims(text, passages, question=question, label_failed=True, dropped=dropped_out)
    if not checked[1]["verified"]:
        return None
    return second, checked, took_ms


def reread(prompt: str, denials: list[dict], passages: list[dict]):
    """(the second raw reply, its milliseconds) for denials a given source speaks against (`answer_denials.denied`); None as in `corrected`."""
    listed = "\n".join(f"- \"{d['text'][:240]}\": read {', '.join(f'S{n}' for n in d['sources'])} ({d['quantity']})" for d in denials[:MAX_LISTED])
    return _asked_again(prompt + REREAD.format(denied=listed), passages)


def _asked_again(again: str, passages: list[dict]):
    """The one second call: (its raw reply, its milliseconds), or None when it is not the connected Claude app's or it fails."""
    import time

    from . import answer, chat_model, claude_approved, model_transport
    from .claude_host import HostProvider

    if not isinstance(chat_model.provider(answer._PREFERENCE.get()), HostProvider):
        return None
    t0 = time.perf_counter()
    try:
        with claude_approved.carrying(p.get("document_id") for p in passages), answer.without_second_look():
            second = answer._call_model(again)
    except model_transport.ModelHostRefused:
        raise
    except Exception as exc:  # noqa: BLE001 - a failed correction is no correction: the first refusal is the honest answer
        log.info("answer correction: not used (%s)", type(exc).__name__)
        return None
    return second, (time.perf_counter() - t0) * 1000


def look_for_sources(text: str, points: list[dict], passages: list[dict], question: str) -> tuple[str, list[dict], list[dict], int, float]:
    """(the reply, its points still unconfirmed, the claims now verified, how many, the milliseconds): the one request of `answer_sourcing`, to the
    connected Claude app only, under the reply's own send gate. Everything is as it was when another engine answers or the switch is off."""
    import time

    from . import answer, answer_sourcing, chat_model, claude_approved
    from .claude_host import HostProvider
    from .config import settings

    engine = chat_model.provider(answer._PREFERENCE.get())
    if not settings.technical_query_find_sources_enabled or not isinstance(engine, HostProvider):
        return text, points, [], 0, 0.0
    t0 = time.perf_counter()

    def ask(rules: str, request: str, schema: dict) -> str:
        with claude_approved.carrying(p.get("document_id") for p in passages):
            return chat_model.generate(rules, request, temperature=0.0, preference=answer._PREFERENCE.get(), timeout=300.0, engine=engine,
                                       json_schema=schema).get("response") or ""  # fmt: skip

    text, done, claims, found = answer_sourcing.sourced(
        text, [p for p in points if p.get("kept")], passages, question, ask,
        lambda one: answer.verify_claims(one, passages, question=question, label_failed=True))  # fmt: skip
    settled = {(p["text"], p["why"]) for p in done}
    return text, [p for p in points if (p.get("text"), p.get("why")) not in settled], claims, found, (time.perf_counter() - t0) * 1000
