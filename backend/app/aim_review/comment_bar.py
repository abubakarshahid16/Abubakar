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
    `aim_review.QUOTE_NOT_FOUND`. A LABEL only, in every mode: the line stays sendable (review of #2211: a needed question
    for a value the paper does not state has no quote by nature, and a defect's quote may be misread by OCR; "label, never
    block", "a missing value is a Question"). Under AI-first output it is shown as a flag (`aim_review_ai_first.FLAGGED`).

A "defect", a "needed question", an unknown or missing bar: no mark (liberal: a point is never taken off for a word it lacks).
Runs last, after every AI step, at the end of `asks.mark`, on the judge's lines too (only the quote check applies there: the judge
writes no bar). Switch off: nothing runs, no prompt changes, the lines exactly as before.
"""

from __future__ import annotations

from . import focused_prompts as FP

#: The reason written after "observation: " for each bar that is not a comment.
REASONS = {
    FP.BAR_CHECKLIST: "no defect found: a checklist item the paper is silent on",
    FP.BAR_OWNER: "no defect found: the paper's owner sets this value",
    FP.BAR_EDITORIAL: "no defect found: an editorial or revision-block point",
    FP.BAR_NOT_RAISED: "no defect found: a point a senior reviewer does not raise",
}
#: The reason of code's quote check (a label, never a hold).
NO_QUOTE_REASON = "code did not find the quote on the page"
#: The same label in the words a person reads (the stored note keeps the key `aim_review.QUOTE_NOT_FOUND` for code).
NO_QUOTE_PLAIN = "quote not found on the page by code, for the engineer to check"


def on() -> bool:
    from app.config import settings

    return bool(getattr(settings, "aim_comment_bar_enabled", True))


def check_on() -> bool:
    """The checking engineer challenges the writer's bar (way back AIM_AI_BAR_CHECK_ENABLED). Needs the comment bar itself."""
    from app.config import settings

    return on() and bool(getattr(settings, "aim_ai_bar_check_enabled", True))


#: THE CHECKER CHALLENGES THE BAR (7 Dec 2026, review of #2211). The checking engineer names, in its existing request, each writer's
#: bar it disagrees with (`focused_prompts.BAR_CHECK`). Code only labels; the point stays where the writer's bar put it (a held
#: observation on All points, a comment on the sheet), never moved, for the engineer to decide. The two labels, as a person reads them:
CHECKER_MAY_BE_DEFECT = "Checker disagrees: may be a real defect"
CHECKER_NO_DEFECT = "Checker: no defect stated"
CHECKER_LABELS = (CHECKER_MAY_BE_DEFECT, CHECKER_NO_DEFECT)


def checker_label(writer_bar, checker_bar) -> str:
    """The label of the checker's disagreement with the writer's bar, or "" (agreement, or a class it did not name). An unknown or
    missing writer's bar counts as a comment (it is sent, as `reason_of` sends it); an unknown checker's class says nothing."""
    held = bar_of(checker_bar)
    if not held:
        return ""
    writer_holds = bar_of(writer_bar) in REASONS
    checker_holds = held in REASONS
    if writer_holds and not checker_holds:
        return CHECKER_MAY_BE_DEFECT
    if checker_holds and not writer_holds:
        return CHECKER_NO_DEFECT
    return ""


def checker_flags(code_note) -> list[str]:
    """The checker's bar labels a point's code note carries (each part led by one of `CHECKER_LABELS`), in their fixed words."""
    parts = [p.strip() for p in str(code_note or "").split(";")]
    return [
        w
        for w in CHECKER_LABELS
        if any(p == w or p.startswith(w + " - ") for p in parts)
    ]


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
    """(note, reason): the observation note of an AI observation (it holds the line off the sheet), else code's quote label (it
    never holds), else ("", "")."""
    from . import OBSERVATION, QUOTE_NOT_FOUND

    why = REASONS.get(bar_of(line.get("bar")))
    if why:
        return OBSERVATION, why
    if not has_verified_quote(line):
        return QUOTE_NOT_FOUND, NO_QUOTE_REASON
    return "", ""


def mark(decided: list[dict]) -> int:
    """Append the bar's note to every decided line that would be sent (in place): an AI observation is kept on All points, off the
    sheet; a line with no verified quote is only labelled and stays sendable. Returns how many. Switch off: nothing."""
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


def plain_note(code_note):
    """A code note for a person to read: the part led by the raw key `QUOTE_NOT_FOUND` ("no_verified_quote: ...") becomes plain words.
    The stored note is unchanged (code reads its key)."""
    from . import QUOTE_NOT_FOUND

    if QUOTE_NOT_FOUND not in str(code_note or ""):
        return code_note
    out = []
    for x in str(code_note or "").split(";"):
        x = x.strip()
        if x and x.split(":", 1)[0].strip() == QUOTE_NOT_FOUND:
            x = NO_QUOTE_PLAIN
        if x:
            out.append(x)
    return "; ".join(out)


def is_observation(code_note) -> bool:
    """The point carries the AI observation note of the bar, as a part of its code note (code's quote label is no observation)."""
    from . import OBSERVATION

    heads = {p.split(":", 1)[0].strip() for p in str(code_note or "").split(";")}
    return OBSERVATION in heads
