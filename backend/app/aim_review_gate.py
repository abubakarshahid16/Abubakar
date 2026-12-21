"""Which review method the ONE Review button runs, and the fixed sentences of the general review (owner's ONE ORDER, 18 Nov 2026).

THE ONE WAY BACK is `REVIEW_OLD_ENGINE_ENABLED` (`settings.review_old_engine_enabled`, default False):
  False -> the button runs the general review (`app.aim_review`, job stage `aim_review`); the old engine (rule check + old AI
           reviewer) queues nothing and its screens are hidden.
  True  -> everything is exactly as before the general review; it is not offered.

Every piece reads the switch and the knobs ONLY through this module. It opens no lane: the general review runs on Claude only when
the AI reviewer's lane is open as today (`AGENT_REVIEW_ENABLED`, the provider, both egress flags, a key), decided elsewhere. With
Local only it runs on the local model (`aim_review.local_model`), barred from Claude for the whole run.
Each sentence below has ONE home: this file (a grep test says so).
"""

from __future__ import annotations

from .config import settings

GENERAL = "general"
EARLIER = "earlier"

#: Every sheet of the general review's file, the page header and each row carry these words.
AI_MARK = "AI, to be checked"
#: Local only while the AI review itself is switched off on this install: nothing is sent and nothing is reviewed.
LOCAL_NOT_AVAILABLE = "The AI review is switched off on this install, so with Local only nothing is sent and nothing is reviewed."
#: LOCAL ONLY RUNS THE GENERAL REVIEW ON THE LOCAL MODEL (planner 25 Nov 2026 22:35, the owner: "if we do not have the Claude API,
#: use the local model until then"): the same steps, code checks and labels, on the installed local model; nothing leaves this
#: computer, USD 0. Its quality is not measured yet, so the page and the file say so until a score of local runs exists.
LOCAL_RUN_WHY = (
    "it runs on this computer on the local model: nothing leaves this computer, USD 0"
)
LOCAL_PLAN_WORDS = (
    "The general review runs on the local model on this computer. Nothing leaves this computer and nothing is paid. "
    "It is slower than Claude (a large paper can take hours) and its quality is not measured yet: local model, not yet scored."
)
#: Local only while the local route is switched off (GENERAL_REVIEW_LOCAL_ENABLED, the way back): refused before the start.
LOCAL_SWITCHED_OFF = (
    "The local model is switched off for the general review on this install, so with Local only nothing is sent and nothing "
    "is reviewed."
)
#: What a local model did in our measured runs on this Mac, BY MODEL NAME (lead-4, 26 Nov 2026; review of update 10, M4): the plan,
#: the sheet and the Review model section show a model's own line, and any other model (or a run whose steps use more than one
#: model) only "not yet scored", never another model's numbers. Change a line with the next measured score.
#: The 9B: valve copy A 32.5 minutes, 2 of 10 planted mistakes found; contract copy A 5 of 10 with the lead's reading.
LOCAL_TEST_NOTE = "Local model (9B): about 33 minutes; found 2 of 10 planted datasheet mistakes and 5 of 10 contract mistakes in our test."
#: The 14B: 3 of 3 valve runs stopped by the swap rule at 26 to 29 minutes; its contract review finished.
LOCAL_14B_NOTE = "Local model (14B): did not finish a valve review on this Mac (3 of 3 runs stopped by the swap rule)."
LOCAL_MEASURED = {
    "qwen3.5:9b-q4_K_M": LOCAL_TEST_NOTE,
    "ministral-3:14b": LOCAL_14B_NOTE,
}
#: The score line of a review made on the local model (page and file), in place of the kind's score measured on Claude.
LOCAL_NOT_SCORED = "local model, not yet scored"
#: A model with no measured score of the general review (the Review model section of the Administration page).
NOT_YET_SCORED = "not yet scored"
#: THE LABEL OF EVERY LOCAL RUN (planner 26 Nov 2026 14:45, lane L2): wherever Local only is offered or shown (the plan, the run
#: page, the file's score lines and every row's team note) it says this, with the model's own measured note beside it
#: (`local_measured_note`). The same for every local model: none is scored as reliable yet (the 9B found 2 of 10).
LOCAL_ROUGH_DRAFT = "rough draft, not scored as reliable"
LOCAL_LABEL = f"local model, {LOCAL_ROUGH_DRAFT}"
#: The same label as a sentence, where the line already names the local model (the run page, the file's score line, the plan).
LOCAL_ROUGH_DRAFT_SENTENCE = f"{LOCAL_ROUGH_DRAFT[0].upper()}{LOCAL_ROUGH_DRAFT[1:]}."
#: The team note every row of a local run's file carries first (team file only; never comment text, never the contractor copy).
LOCAL_TEAM_NOTE = f"Local model: {LOCAL_ROUGH_DRAFT}."


def local_score_words(models) -> str:
    """The label of a local run, whatever model: `LOCAL_LABEL` (rough draft, not scored as reliable). The model's own numbers,
    or "not yet scored", are in its note (`local_measured_note`), shown beside it."""
    del models  # one label for every local model; the note is per model
    return LOCAL_LABEL


def local_plan_words(models) -> str:
    """The Local only plan's sentence (the inline plan on the Review list and the start step): it names the model(s) and takes
    the measured note from `LOCAL_MEASURED` like every other local label, so it never says "not measured" beside a measured
    model nor shows another model's numbers."""
    names = sorted({str(m).strip() for m in models or () if str(m).strip()})
    return (
        f"The general review runs on the local model ({', '.join(names) or 'the local default'}) on this computer. "
        "Nothing leaves this computer and nothing is paid. It is slower than Claude (a large paper can take hours). "
        f"{LOCAL_ROUGH_DRAFT_SENTENCE} " + local_measured_note(names)
    )


def local_measured_note(models) -> str:
    """The measured line of the local model a run uses (`LOCAL_MEASURED`), only when every step uses that one model; otherwise
    "Local model (<names>): not yet scored." with no numbers."""
    names = sorted({str(m).strip() for m in models or () if str(m).strip()})
    if len(names) == 1 and names[0] in LOCAL_MEASURED:
        return LOCAL_MEASURED[names[0]]
    return f"Local model ({', '.join(names) or 'its name was not recorded'}): {NOT_YET_SCORED}."


#: The contractor copy of a general review is refused (409) with these words.
NO_CONTRACTOR_COPY_WORDS = "No contractor copy yet: this review is not signed off. This file is for the team: AI, to be checked."
#: The rule-check part of the plan while the general review is on.
OLD_ENGINE_OFF_WORDS = "the earlier rule check is switched off"
#: The label of a review made by the old engine, in history and on the page.
EARLIER_VERSION = "Earlier version"

#: The per-run cap of CLAUDE.md rule 1; the run's own meter is never set above it.
RUN_CAP_USD = 15.0


def answered_check_on() -> bool:
    """True: the general review runs the whole-paper check (S4b) after the judge (`AIM_ANSWERED_CHECK_ENABLED`, default off)."""
    return bool(settings.aim_answered_check_enabled)


def local_on() -> bool:
    """True: Local only runs the general review on the local model (the way back, GENERAL_REVIEW_LOCAL_ENABLED, is on, AND the
    way back of Claude-only reasoning, LOCAL_REASONING_ENABLED, is on: owner, 16 Dec 2026, `claude_only`)."""
    from . import claude_only

    return (
        bool(getattr(settings, "general_review_local_enabled", True))
        and claude_only.local_allowed()
    )


def local_off_words() -> str:
    """Why Local only does not run, in plain words: Claude-only reasoning (the default), or its own way-back switch."""
    from . import claude_only

    return (
        LOCAL_SWITCHED_OFF
        if claude_only.local_allowed()
        else claude_only.LOCAL_CHOICE_OFF_WORDS
    )


def mcp_host_on() -> bool:
    """True: a general review on Claude is answered by the Claude app connected through MCP, not by the Claude API
    (`AIM_MCP_HOST_ENABLED`, default off)."""
    return bool(getattr(settings, "aim_mcp_host_enabled", False))


def quote_support_on() -> bool:
    """True: on the connected Claude app lane, a reader asks whether each sent line's quote shows its claim, and a line whose quote
    does not (after one retry) is held for the engineer (`aim_review.support`; AIM_QUOTE_SUPPORT_ENABLED, default ON, the way back)."""
    return bool(getattr(settings, "aim_quote_support_enabled", True))


def old_engine_on() -> bool:
    """True: the old engine runs as before and the general review is not offered."""
    return bool(settings.review_old_engine_enabled)


def general_on() -> bool:
    """True: the Review button runs the general review (the production default)."""
    return not old_engine_on()


def method() -> str:
    """ "general" or "earlier"."""
    return GENERAL if general_on() else EARLIER


def max_usd() -> float:
    """The general review run's own meter in USD. A value above the rule-1 run cap (or not above 0) is refused."""
    value = float(settings.general_review_max_usd_per_run)
    if not 0 < value <= RUN_CAP_USD:
        raise ValueError(
            f"general_review_max_usd_per_run must be above 0 and at most {RUN_CAP_USD}"
        )
    return value


def lead_model() -> str:
    """The model of the identify, select, checklist and judge steps."""
    return str(settings.general_review_lead_model)


def strong_model() -> str:
    """The model of the attack on a new checklist."""
    return str(settings.general_review_strong_model)


#: A review that STOPPED because the Claude account itself cannot answer says so in plain words, at the top of its page and in its file:
#: never as a generic failure (the stop codes are `agent_claude.ACCOUNT_STOPS`).
NO_CREDIT_WORDS = "The AI account has no credit left, so the Claude steps cannot run. Ask the owner to add credit, then try again."
USAGE_LIMIT_WORDS = "The AI account's usage limit is reached, so the Claude steps cannot run until it resets. Try again after it resets, or ask the owner to raise the limit."
ACCOUNT_WORDS = {
    "account_no_credit": NO_CREDIT_WORDS,
    "account_usage_limit": USAGE_LIMIT_WORDS,
}


def account_words(stop_reason) -> str | None:
    """The plain sentence for a stop reason that names an account refusal ("aim_judge: stop account_no_credit"), else None."""
    said = str(stop_reason or "")
    return next((words for code, words in ACCOUNT_WORDS.items() if code in said), None)
