"""THE COMMENT BAR (7 Dec 2026; way back AIM_COMMENT_BAR_ENABLED). An independent benchmark over six kinds of paper found 95% of
the points acceptable but only 45% firm comments a senior client engineer would keep. The weak points were checklist items turned
into "add a provision for X" asks, values the paper's own owner sets by policy challenged as "raise or justify", editorial and
revision-block nitpicks, and patterns a senior reviewer does not raise (a numbering gap, one item number under another area code,
gauge and absolute units of one value called a conflict, a package asked for again, a passed check printed as a row).

AI-first (owner, 7 Dec 2026): the AI decides. The focused review's writer and checking engineer are told THE COMMENT BAR
(`focused_prompts.BAR_RULES`) and give every comment a "bar". Code only labels and places, and never deletes:

  * a comment the AI itself classed as no defect ("checklist item, no defect found", "owner's own setting", "editorial",
    "not raised") gets the note "observation: <reason>" (`aim_review.OBSERVATION`): kept on All points with its reason, never a
    Comments row. It is the AI's own conclusion, so AI-first output keeps it off the sheet as it keeps the editor's "repeats";
  * code's own check: a line that would be sent with no quote code found on its page gets the note
    `aim_review.QUOTE_OBSERVATION`. Off the sheet as an observation; under AI-first output it is a FLAG only
    (`aim_review_ai_first.FLAGGED`) and the line is sent as the AI wrote it.

A "defect", a "needed question", an unknown or missing bar: no mark (liberal: a point is never taken off for a word it lacks).
Runs last, after every AI step, at the end of `asks.mark`, on the judge's lines too (only the quote check applies there: the judge
writes no bar). Switch off: nothing runs, no prompt changes, the lines exactly as before.
"""

from __future__ import annotations

from . import focused_prompts as FP

#: The reason written after "observation: " for each bar that is not a comment.
REASONS = {
    FP.BAR_CHECKLIST: "checklist item, no defect found",
    FP.BAR_OWNER: "a value the paper's own owner sets by policy, a question for the engineer, never raise or justify",
    FP.BAR_EDITORIAL: "editorial or revision-block point",
    FP.BAR_NOT_RAISED: "a pattern a senior reviewer does not raise",
}
#: The reason of code's quote check.
NO_QUOTE_REASON = "no quote code found on the page"


def on() -> bool:
    from app.config import settings

    return bool(getattr(settings, "aim_comment_bar_enabled", True))


def bar_of(raw) -> str:
    """The AI's bar as one of `focused_prompts.BARS`, read loosely (case, spaces, straight or curly apostrophe); "" otherwise."""
    text = " ".join(str(raw or "").replace(chr(0x2019), "'").split()).strip().lower()
    return text if text in FP.BARS else ""


def has_verified_quote(line: dict) -> bool:
    """Code found the line's quote on its page (`steps._decide`: a found quote is kept in "quote", an unfound one in
    "quote_unverified")."""
    return (
        bool(str(line.get("quote") or "").strip())
        and not str(line.get("quote_unverified") or "").strip()
    )


def reason_of(line: dict) -> tuple[str, str]:
    """(note, reason) for a line that is an observation under the bar, else ("", "")."""
    from . import OBSERVATION, QUOTE_OBSERVATION

    why = REASONS.get(bar_of(line.get("bar")))
    if why:
        return OBSERVATION, why
    if not has_verified_quote(line):
        return QUOTE_OBSERVATION, NO_QUOTE_REASON
    return "", ""


def mark(decided: list[dict]) -> int:
    """Append the observation note to every decided line that would be sent and is an observation under the bar (in place; the
    line stays on All points). Returns how many. Switch off: nothing."""
    if not on():
        return 0
    from . import sendable
    from .engine import to_line

    marked = 0
    for n, d in enumerate(decided, 1):
        if not sendable(to_line(n, d)):
            continue
        note, why = reason_of(d)
        if note:
            d["code"] = "; ".join(x for x in (d.get("code"), f"{note}: {why}") if x)
            marked += 1
    return marked


def is_observation(code_note) -> bool:
    """The point carries an observation note of the bar (either kind), as a part of its code note."""
    from . import OBSERVATION, QUOTE_OBSERVATION

    heads = {p.split(":", 1)[0].strip() for p in str(code_note or "").split(";")}
    return bool(heads & {OBSERVATION, QUOTE_OBSERVATION})
