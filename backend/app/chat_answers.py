"""The chat's non-document answers: general knowledge, rewrites, actions, records.

OWNER ORDER 2026-09-26 (chat redesign, 2c). The document pipeline
(`answer.answer`) is unchanged and still the only way a document claim reaches
the reader. Everything here either
  * answers from the model's general knowledge - LABELLED as such, never
    carrying a document citation, never creating a finding; or
  * re-renders the PREVIOUS answer in a new style without searching again -
    a document answer keeps exactly its sources, and its rewritten claims are
    checked against those same passages like any other; or
  * searches the workflow records (`structured_search`), as the Chat screen's
    old records box did.

No function here records a verdict, writes a finding or edits a review. An
action answer returns a DRAFT for the reader to confirm (section 2g).
"""
from __future__ import annotations

import logging

from . import answer as answer_mod
from . import chat_model
from . import claude_spend
from . import intent as intent_mod
from . import reasoning_provider as rp
from .config import settings
from .rates import Timer

log = logging.getLogger(__name__)

GENERAL_SYSTEM = """You are the chat assistant in an engineering document system. This question is answered from your GENERAL knowledge, not from the user's documents.

Rules:
- Lead with a short, direct answer. Then bullet points if they help. End with "What I'd do:" only when there is a practical next step.
- Be accurate and plain. If you are not sure, say so. Give SI units first.
- Never claim to have read the user's documents, and never cite a document, page or clause: this answer is labelled general knowledge.
- Never state that anything is compliant, approved or acceptable - that is an engineer's decision.
- Follow any style the user asks for (points, one paragraph, simpler, more detail, for an engineer).
- Use markdown: **bold**, bullet lists, short tables when they help. No preamble."""

def _general_system() -> str:
    """The general-knowledge prompt with goal 6's calculation instruction (`chat_calc_check.prompt`, the same words on every lane;
    nothing while CHAT_CALC_CHECK_ENABLED is off)."""
    from . import chat_calc_check

    return GENERAL_SYSTEM + chat_calc_check.prompt()


#: What each rewrite style asks the model for.
STYLE_WORDS = {
    "points": "as short bullet points",
    "paragraph": "as one short paragraph",
    "more_detail": "with more detail",
    "shorter": "shorter - keep only what matters",
    "simpler": "simply, for someone who is not an engineer, with an everyday comparison",
    "engineer": "for an engineer - precise, technical, with units",
    "manager": "as a short summary for a manager - the decision, the risk, the next step",
    # W19: the previous answer in another form, drawn by the screen from a checked block (`chat_visual_blocks`), never characters
    "chart": "as a chart: a fenced ```chart block of the numbers the sources give, with the sentences outside it",
    "gantt": ("as a Gantt chart: each task or package with its start and finish, in a fenced block the chart rules below give for "
              "dates when they give one, else a markdown table (task, start, finish, source)"),
    "timeline": ("as a timeline: the dated events in order, in a fenced block the chart rules below give for dates when they give "
                 "one, else a markdown table (date, event, source)"),
    "table": "as a markdown table, every row ending with its own citation",
    "diagram": "as a diagram: a fenced ```diagram block of only what the sources say is connected to what",
}
#: The styles drawn as a block or a table: their rewrite carries chat's chart grammar (`chat_visual_blocks.INSTRUCTIONS`).
VISUAL = frozenset({"chart", "gantt", "timeline", "table", "diagram"})


#: W19 P9-2 (CHAT_ANSWER_SHAPE_ENABLED on, with the visual grammar): the drawn forms named in the one grammar, never a fence of its own.
STYLE_WORDS_SHAPE = {
    "chart": "as a chart: a visual of the VISUALS rules of the numbers the sources give, with the sentences outside it",
    "gantt": "as a Gantt chart: a gantt visual of the VISUALS rules, each task or package with its start and finish",
    "timeline": "as a timeline: a timeline visual of the VISUALS rules, the dated events in order",
    "diagram": "as a diagram: a graph visual of the VISUALS rules of only what the sources say is connected to what",
}


def _shaped(preference: str | None) -> bool:
    """W19 P9-2: the one visual grammar goes to Claude only; the local engine keeps the old chart rules (its small window)."""
    from . import chat_visual_blocks

    return chat_visual_blocks.grammar_on() and chat_model.claude_will_answer(preference)


def instruction(styles: list[str], shaped: bool = False) -> str:
    table = {**STYLE_WORDS, **STYLE_WORDS_SHAPE} if shaped else STYLE_WORDS
    words = [table[s] for s in styles if s in table]
    return " and ".join(words)



def _failed(base: dict, exc: Exception, timer: Timer, preference: str | None = None) -> dict:
    from . import local_model_queue

    if isinstance(exc, local_model_queue.Busy):
        # its place in the local model's queue, in plain words (goal 7), never a silent wait that times out
        return {**base, "answer_type": "model_unavailable", "answer": None, "reason": str(exc), "model_busy": True,
                "provider": chat_model.engine_name(preference), "seconds": timer.seconds()}
    if isinstance(exc, claude_spend.BudgetExceeded):
        reason = claude_spend.refusal_words(
            exc, "the Claude spending cap would be exceeded, so no answer was generated")
    elif isinstance(exc, rp.ProviderRefused):
        reason = rp.refused_words(exc)
    else:
        reason = f"the answer model could not be reached ({type(exc).__name__})"
    engine = rp.CLAUDE if isinstance(exc, claude_spend.BudgetExceeded) else chat_model.engine_name(preference)
    return {**base, "answer_type": "model_unavailable", "answer": None, "reason": reason,
            "provider": engine, "seconds": timer.seconds()}


def _base(question: str, input_kind: str) -> dict:
    return {"question": question, "retrieval_mode": "not_searched", "reranked": False,
            "timings": {}, "candidates_considered": 0, "passages": [], "examples": [],
            "input_kind": input_kind}


def _generate(system: str, prompt: str, temperature: float, preference: str | None) -> dict:
    answer_mod._prepare_stream(None, general=True)
    # #806 S3: a general answer or a rewrite carries no passage. What it CAN
    # carry is the conversation (earlier document answers in the history, the
    # previous answer's text): `chat.ask` declares the conversation's
    # documents for the whole turn, and this adds nothing to them. Declared
    # here as "nothing more" so a general answer outside a conversation (no
    # history at all) is a declared, document-free prompt rather than an
    # undeclared one.
    from . import claude_approved
    with claude_approved.carrying(()):
        return chat_model.generate(system, prompt, temperature=temperature, preference=preference)


# ------------------------------------------------------------- general

def general(question: str, *, styles: list[str], history: str, preference: str | None,
            input_kind: str = "general_question") -> dict:
    """A general-knowledge answer. Never searched, never cited, always labelled."""
    timer = Timer()
    base = _base(question, input_kind)
    style = instruction(styles)
    prompt = f"{history}Question: {question}" + (f"\n\nAnswer {style}." if style else "")
    try:
        raw = _generate(_general_system(), prompt, settings.chat_temperature_general, preference)
    except Exception as exc:  # noqa: BLE001 - reported as unavailable, never a crash
        log.info("chat_answers: model call failed (%s)", type(exc).__name__)
        return _failed(base, exc, timer, preference)
    if raw.get("cancelled"):
        return answer_mod.stopped(base, raw, timer)
    text = answer_mod.strip_half_citation((raw.get("response") or "").strip())
    # A general answer may not carry a document citation, whatever the model
    # wrote: "[S1]" here would point at no source at all.
    text = answer_mod.drop_citations(text)
    if not text:
        return {**base, "answer_type": "model_unavailable", "answer": None,
                "reason": "the model returned no answer", "seconds": timer.seconds()}
    return {**base, "answer_type": "general", "answer": text, "reason": None,
            "truncated": raw.get("done_reason") == "length",
            "model": raw.get("model"), "provider": raw.get("provider"),
            "cost_usd": raw.get("cost_usd"), "seconds": timer.seconds()}


# ------------------------------------------------------------- rewrite

def _previous_passages(previous: dict) -> list[dict]:
    """The passages the previous answer's [S#] numbers refer to.

    Any answer type, not only generated/extract: a STOPPED document answer
    (`answer_type` "cancelled") keeps the passages it was writing from, and
    its partial text is just as document-derived as a finished one."""
    payload = previous.get("payload") or {}
    if previous.get("answer_type") == "extract":
        return list(payload.get("answer_passages") or
                    ([payload["passage"]] if payload.get("passage") else []))
    return [p for p in (payload.get("passages") or []) if isinstance(p, dict) and p.get("text")]


def derived_document_ids(previous: dict | None) -> list[str]:
    """Every document the previous turn drew on (`chat.referenced_document_ids`).

    A turn derived from it - a rewrite, an action draft - carries these, so
    that when a grant is revoked the derived copy is withheld on reopen exactly
    like the original (FOUND 2026-09-30, audit: "in points" after a stopped
    document answer was stored with no document ids and labelled general
    knowledge, and stayed readable after the grant was revoked)."""
    if not previous:
        return []
    from .chat import referenced_document_ids
    return sorted(referenced_document_ids(previous.get("payload") or {}))


def rewrite(previous: dict | None, *, styles: list[str], history: str, preference: str | None,
            question: str, extra: str = "", kind: str = "rewrite", app_lane: bool = False) -> dict:
    """Re-render the previous answer. A document answer keeps its sources and
    its rewritten claims are checked against them exactly as a fresh answer's.
    Its text is read for the model only through `chat_model.previous_text` (`app_lane`: the turn is bound to the connected Claude
    app): the library's counts are reworked by no model on another lane; the person is told so plainly."""
    timer = Timer()
    base = _base(question, kind)
    if previous is None or not (previous.get("text") or "").strip():
        return {**base, "answer_type": "guidance", "reason": None,
                "answer": "There is no earlier answer in this conversation to rework yet - ask a question first.",
                "seconds": timer.seconds()}
    text = chat_model.previous_text(previous, app_lane=app_lane)
    if text is None:
        return {**base, "answer_type": "guidance", "reason": None, "rewrite_of": previous["id"],
                "answer": (COUNTS_NOT_REWORKED if chat_model.counted_answer(previous) else
                           "That answer cannot be reworked here; ask the question again."),
                "seconds": timer.seconds()}
    previous = {**previous, "text": text}
    how = " and ".join(p for p in (instruction(styles, _shaped(preference)), extra) if p) or "more clearly"
    previous, cut = _within_budget(previous)
    passages = _previous_passages(previous)
    derived = derived_document_ids(previous)
    if derived:
        base["derived_document_ids"] = derived
    if derived and not passages:
        # Document-derived text with no passages to check a rewrite against:
        # it may not go down the general path (that path would label it
        # general knowledge and send it out with nothing tying it to its
        # documents). Nothing is sent; the reader is told how to get it.
        return {**base, "answer_type": "guidance", "reason": None,
                "answer": ("That answer came from your documents, and its sources were not "
                           "kept, so I can't rework it without searching again. Use \"Check "
                           "against my documents\" to ask it again."),
                "rewrite_of": previous["id"], "seconds": timer.seconds()}
    if not passages:
        prompt = (f"{history}Previous answer:\n{previous['text']}\n\n"
                  f"Rewrite the previous answer {how}. Keep its meaning; add nothing it did not say.")
        try:
            raw = _generate(_general_system(), prompt, settings.chat_temperature_general, preference)
        except Exception as exc:  # noqa: BLE001
            log.info("chat_answers: model call failed (%s)", type(exc).__name__)
            return _failed(base, exc, timer, preference)
        if raw.get("cancelled"):
            return answer_mod.stopped(base, raw, timer)
        text = answer_mod.drop_citations(raw.get("response") or "")
        return {**base, "answer_type": "general", "answer": text or None, "reason": None,
                "rewrite_of": previous["id"], "model": raw.get("model"),
                "provider": raw.get("provider"), "cost_usd": raw.get("cost_usd"),
                "seconds": timer.seconds()}
    # A DOCUMENT answer: the same passages, numbered as before, and the
    # rewrite goes through the document answer's own citation checks.
    instruction_text = (f"Rewrite the previous answer {how}. Use only the numbered sources; "
                        f"keep every claim cited.\n\nPrevious answer:\n{previous['text']}")
    visual = bool(VISUAL & set(styles))
    if visual:  # W19: the chart grammar, so the form is a checked block and never bars drawn with characters
        from . import chat_visual_blocks

        if _shaped(preference):  # W19 P9-2: the one visual instruction (it says: never characters)
            instruction_text += "\n" + chat_visual_blocks.visual_instructions()
        else:
            instruction_text += "\n" + chat_visual_blocks.prompt_for_now(chat_visual_blocks.INSTRUCTIONS) + (
                "\nNever draw bars or a timeline with characters.")
    from . import answer_sections

    labels = answer_sections.enabled()  # W19 P9-3: sections labelled, nothing removed for being unchecked (way back: off)
    if labels:
        instruction_text += answer_sections.PROMPT
    result = answer_mod.generate_from_passages(
        instruction_text, passages, history=history, preference=preference, timer=timer,
        base={**base, "retrieval_mode": "reused", "rewrite_of": previous["id"]}, visual_blocks=visual,
        **({"evidence_labels": True} if labels else {}))
    if cut:
        result["notices"] = [*(result.get("notices") or []), cut]
    return result


#: A rework of the library's counts outside the connected Claude app: no model reads them there (CLAUDE.md rule 1).
COUNTS_NOT_REWORKED = ("That answer is the library's counts, worked out by code. It is not given to an AI model to rework here. "
                       "Ask for the counts again in the form you want, for example \"documents by kind\" or \"a chart of the "
                       "documents by role\".")


#: W19: the most characters of the previous answer a rework sends as its object (its sources go whole, as before).
PREVIOUS_CHARS = 20_000


def _within_budget(previous: dict) -> tuple[dict, str | None]:
    """The previous answer cut to `PREVIOUS_CHARS` when it is longer (said in a notice), behind CHAT_CONTINUATION_ENABLED."""
    text = previous.get("text") or ""
    if len(text) <= PREVIOUS_CHARS or not getattr(settings, "chat_continuation_enabled", True):
        return previous, None
    return {**previous, "text": text[:PREVIOUS_CHARS].rstrip() + " ..."}, (
        f"The previous answer is long, so its first {PREVIOUS_CHARS:,} of {len(text):,} characters were reworked.")


# ------------------------------------------------------------- records

def records(query: str, *, allowed_document_ids: frozenset[str], include_unowned: bool) -> dict:
    """The workflow-records search the old Chat screen offered, now "/records"."""
    from . import structured_search

    timer = Timer()
    base = _base(query, "records")
    if not query.strip():
        return {**base, "answer_type": "records", "reason": None, "records": [],
                "answer": "Type what to look for after /records - for example: /records pump seal",
                "seconds": timer.seconds()}
    # The same scope the records box used: the caller's documents, plus the
    # rows with no document only for the admin capability.
    found = structured_search.search(query, allowed_document_ids=allowed_document_ids,
                                     include_unowned=include_unowned)
    lines = [f"- **{r.get('title') or r.get('label') or r.get('id')}**"
             + (f" - {r['kind']}" if r.get("kind") else "") for r in found[:10]]
    # Every match is counted now (order 117 item 5), so a long result says
    # that only the first 10 are listed rather than implying they are all.
    shown = f" (the first {len(lines)} shown)" if len(found) > len(lines) else ""
    text = (f"Found {len(found)} workflow record{'' if len(found) == 1 else 's'} for \"{query}\"{shown}:\n"
            + "\n".join(lines)) if found else f"No workflow records match \"{query}\"."
    return {**base, "answer_type": "records", "answer": text, "reason": None,
            "records": found[:10], "seconds": timer.seconds()}


def small_talk(kind: str, *, examples: list[str], model: str | None = None) -> dict:
    ok = chat_model.claude_will_answer(model)
    app = ok and chat_model._host_ready()
    who = ("Answered by the Claude app on this computer through your subscription; documents you may open can be read; "
           "no paid API." if app else
           "Answers are written by Claude: your question and the passages it needs are sent to it, "
           "within the spending caps set for this system." if ok else
           "Answers are written by the local model on this machine; nothing you type leaves it.")
    return {**_base("", kind), "answer_type": "guidance",
            "answer": intent_mod.small_talk_reply(kind, provider_line=who),
            "reason": None, "examples": examples, "seconds": 0.0}
