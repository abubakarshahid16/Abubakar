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
#: EDITORIAL POINTS OF A CONTRACT OR A SPECIFICATION ARE ISSUED (16 Dec 2026, independent score of a live review of a contract's job
#: specification: all 10 points the AI classed "editorial" were real wording faults of the paper (a cross-reference to the wrong
#: item, a misspelt product name, a run-in heading, a word in the wrong case), and the reference item for editorial points asks that
#: they be raised; kept as observations they were off the sheet). On a paper whose WORDS are the deliverable (`EDITORIAL_ISSUED_KINDS`,
#: the paper's recorded kind) an "editorial" bar is issued with the AI's own severity and labelled (`EDITORIAL_ISSUED`), never held.
#: Every other kind keeps it as an observation, as before (the 7 Dec benchmark of datasheets found editorial points weak there).
EDITORIAL_ISSUED_KINDS = frozenset({"contract", "specification"})
EDITORIAL_ISSUED = "editorial point"
EDITORIAL_ISSUED_REASON = "issued: on a contract or specification its wording binds, for the engineer to keep or drop"


def issues_editorial(kind) -> bool:
    """Is an "editorial" bar issued (labelled) on a paper of this recorded kind (`EDITORIAL_ISSUED_KINDS`)?"""
    return str(kind or "").strip().lower() in EDITORIAL_ISSUED_KINDS


#: A point whose comment the writer's bar sends but the checking engineer says states no defect (`CHECKER_NO_DEFECT`) is held on
#: All points as an observation, with this reason (16 Dec 2026: such points went out as issued Questions). New runs only: a stored
#: run keeps the rows it was issued with. The AI's own two conclusions are both kept: the writer's words stay, the checker's label
#: stays in the note, and the engineer can still see and take the point.
CHECKER_NO_DEFECT_REASON = "the checking engineer found no defect stated: held on All points, for the engineer to decide"


def _no_defect_route() -> bool:
    """The checker's no-defect route runs only with AIM_CONTRACT_DRAFTING_ENABLED (it changes what a Claude review issues)."""
    from .prompts import drafting_on

    return drafting_on()


def _code_failed(line: dict) -> bool:
    """Code itself compared a value and it failed: an AI's "no defect" never holds such a line."""
    got = line.get("code_compare")
    return isinstance(got, dict) and got.get("result") == "fail"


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


#: THE CHECKER ANSWERS EACH OBSERVATION (8 Dec 2026; two live reviews lost 7 reference points the writer had classed as
#: observations, and the disagreement list above fired 0 times on them). The other engineer answers EACH observation once, in its
#: existing request: the checking engineer for the writer's (`focused_prompts.OBS_CHECK`), the writer in the resolution for the
#: checking engineer's own (`focused_prompts.OBS_RESOLVE`). Code only routes (`route`): "keep" leaves the observation as it is; a
#: "needed question" or "defect" answer replaces the observation note with the overrule note (the line is sent, as that class); no
#: answer (the step failed, stopped, or skipped it) sends the line labelled `NOT_RECHECKED`: disclosed, never more confident. The
#: contractor copy still needs the engineer's sign-off. Needs `check_on`; off: nothing is asked and nothing routes.
OVERRULED_BY_CHECKER = "observation overruled by checking engineer"
OVERRULED_BY_WRITER = "observation overruled by the writing engineer"
NOT_RECHECKED = "AI observation, not re-checked"
ROUTE_LABELS = (OVERRULED_BY_CHECKER, OVERRULED_BY_WRITER, NOT_RECHECKED)
KEEP = "keep"


def answer_of(raw) -> str:
    """The other engineer's answer about one observation: `KEEP`, "needed question" or "defect"; "" when unreadable."""
    text = " ".join(str(raw or "").split()).strip().lower()
    return text if text in (KEEP, FP.BAR_NEEDED, FP.BAR_DEFECT) else ""


def is_held(comment: dict) -> bool:
    """A live comment whose own bar holds it off the sheet as an observation."""
    return not comment.get("off") and bar_of(comment.get("bar")) in REASONS


def held_of(comments: list[dict], prefix: str) -> list[dict]:
    """The live comments of one author (W the writer, E the checking engineer) its own bar holds as observations, when the checker's
    bar challenge is on (`check_on`); otherwise none (nothing is asked, nothing routes)."""
    if not check_on():
        return []
    return [c for c in comments if str(c["id"]).startswith(prefix) and is_held(c)]


def record_answers(rows: list, bad: int, held: list[dict], by: str, safe) -> int:
    """The other engineer's answer on each observation, kept on the comment for `route`: the first readable answer per comment (an
    explicit answer always wins over the checker's earlier bar disagreement, `fallback`), its reason made safe (`safe`:
    `focused.safe`) and the severity it gave, if any. `rows`, `bad`: the answer's "observations" rows and those already unreadable.
    Returns the unreadable rows."""
    by_id = {c["id"]: c for c in held}
    for raw in rows:
        if not isinstance(raw, dict) or not raw.get("id"):
            bad += 1
            continue
        c = by_id.get(str(raw["id"]))
        answer = answer_of(raw.get("answer"))
        if c is None or ("obs_answer" in c and not c["obs_answer"].get("fallback")):
            continue
        if not answer:
            bad += 1
            continue
        sev = " ".join(str(raw.get("severity") or "").split()).lower()
        c["obs_answer"] = {"answer": answer, "reason": safe(raw.get("reason") or "no reason given"), "by": by,
                           "severity": sev if sev in SEVERITIES else ""}  # fmt: skip
    return bad


#: The severities an answer may give (`focused.SEVERITIES`), and the one code uses for a defect when none was given.
SEVERITIES = ("must fix", "should fix", "clarification")
DEFECT_FALLBACK = "should fix"
#: The item id of the ONE team-copy row that lists the observations nobody re-checked because the step failed (`route_all`).
GROUP_ID = "X001"


def failed(held: list[dict]) -> dict:
    """The step that answers these observations failed or did not run: each is marked (`route_all` groups them). Returns {}."""
    for c in held:
        c["obs_failed"] = True
    return {}


def _sent(comment: dict, got: dict) -> None:
    """Route an observation the other engineer sends: its class, its severity, and the overrule note with the original class."""
    answer, was = (
        got["answer"],
        f"{bar_of(comment.get('bar'))}/{comment.get('severity')}",
    )
    author = "checking engineer" if str(comment.get("id")).startswith("E") else "writer"
    comment["bar"], tail = answer, ""
    if answer == FP.BAR_NEEDED:
        comment["severity"] = "clarification"
    elif got.get("severity") in ("must fix", "should fix"):
        comment["severity"] = got["severity"]
    elif comment.get("severity") == "clarification":
        comment["severity"] = DEFECT_FALLBACK
        tail = f", severity {DEFECT_FALLBACK} set by code (no severity given)"
    by = OVERRULED_BY_WRITER if got.get("by") == "writer" else OVERRULED_BY_CHECKER
    comment["notes"].append(
        f"{by}: {got.get('reason') or 'no reason given'} ({author} - {was}{tail})"
    )


def route(comment: dict) -> str:
    """Route one comment by the answer recorded on it (`obs_answer`: {"answer", "reason", "by", "severity"}), in place, before its
    line is decided. Returns what happened: "kept", "sent", "failed" (no answer: its step failed; it stays held and is listed in the
    one group row), "unchecked" or "" (not a held observation)."""
    if not is_held(comment):
        return ""
    got = comment.get("obs_answer") or {}
    answer = got.get("answer") or ""
    if answer == KEEP:
        return "kept"
    if answer in (FP.BAR_NEEDED, FP.BAR_DEFECT):
        _sent(comment, got)
        return "sent"
    held = bar_of(comment.get("bar"))
    if comment.get("obs_failed"):
        comment["notes"].append(f"{NOT_RECHECKED} - {held}, listed in {GROUP_ID}")
        return "failed"
    # the step answered but skipped it: issued, labelled; the class the AI gave is kept in the label
    comment["bar"] = ""
    comment["notes"].append(f"{NOT_RECHECKED} - {held}")
    return "unchecked"


def route_all(every: list[dict]) -> list[dict]:
    """Route every comment (`route`, needs `check_on`). The observations whose step failed stay held and are listed, every id and
    class, nothing cut, in ONE team-copy Question (returned, to be added as a comment of its own; [] when none)."""
    if not check_on():
        return []
    left = [c for c in every if route(c) == "failed"]
    if not left:
        return []
    names = ", ".join(f"{c['id']} ({bar_of(c.get('bar'))})" for c in left)
    pages = sorted({c["page"] for c in left if c.get("page") is not None})
    return [{
        "id": GROUP_ID, "severity": "clarification", "bar": FP.BAR_NEEDED, "field": "AI observations",
        "finding": f"{len(left)} AI observations not re-checked (the check step failed): {names}.",
        "action": "The engineer checks each listed observation.", "page": pages[0] if pages else None, "quote": "",
        "basis": {"type": "engineering knowledge", "rule": "", "book": "", "clause": "", "see_also": ""},
        "numbers": None, "notes": [f"{NOT_RECHECKED} - {len(left)} listed"], "absorbed": [], "off": "",
    }]  # fmt: skip


def route_flags(code_note) -> list[str]:
    """The routing labels a point's code note carries (`ROUTE_LABELS`), in their fixed words."""
    parts = [p.strip() for p in str(code_note or "").split(";")]
    return [
        w
        for w in ROUTE_LABELS
        if any(p == w or p.startswith((w + ":", w + " - ")) for p in parts)
    ]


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


def reason_of(line: dict, kind=None) -> tuple[str, str]:
    """(note, reason): the observation note of an AI observation (it holds the line off the sheet), else code's quote label (it
    never holds), else ("", ""). On a contract or specification (`issues_editorial`) an "editorial" bar is not an observation: it is
    issued, with code's quote label when its quote was not found, else its own label (`EDITORIAL_ISSUED`); neither holds the line."""
    from . import OBSERVATION, QUOTE_NOT_FOUND

    bar = bar_of(line.get("bar"))
    if bar == FP.BAR_EDITORIAL and issues_editorial(kind):
        # issued like any other row: code's quote check and its label apply exactly as for a defect (review of #2273)
        if not has_verified_quote(line):
            return QUOTE_NOT_FOUND, NO_QUOTE_REASON
        return EDITORIAL_ISSUED, EDITORIAL_ISSUED_REASON
    why = REASONS.get(bar)
    if why:
        return OBSERVATION, why
    if (
        _no_defect_route()
        and CHECKER_NO_DEFECT in checker_flags(line.get("code"))
        and not _code_failed(line)
    ):
        return OBSERVATION, CHECKER_NO_DEFECT_REASON
    if not has_verified_quote(line):
        return QUOTE_NOT_FOUND, NO_QUOTE_REASON
    return "", ""


def mark(decided: list[dict], kind=None) -> int:
    """Append the bar's note to every decided line that would be sent (in place): an AI observation is kept on All points, off the
    sheet; a line with no verified quote is only labelled and stays sendable; on a contract or specification (`kind`) an editorial
    point is labelled and stays sendable. Returns how many. Switch off: nothing."""
    if not on():
        return 0
    from . import sendable
    from .engine import to_line

    marked = 0
    for n, d in enumerate(decided, 1):
        if not sendable(to_line(n, d)):
            continue
        note, why = reason_of(d, kind)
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


def state_phrases() -> list[str]:
    """(`focused._state_phrases`.) Every phrase a reader of code notes looks for (whole note, part, prefix or substring), longest first."""
    from app import aim_review as A

    from . import calc_flags, quote_checks
    from .references import NOTE_CHECKED

    words = {v for k, v in vars(A).items() if k.isupper() and isinstance(v, str)}
    words |= {
        *A.NOT_SENT_NOTES,
        *A.HELD_MARKS,
        *calc_flags.STATE_WORDS,
        quote_checks.CONTRADICTS,
        NOTE_CHECKED,
    }
    words |= {"same point as line", "readers differ", "two readers agree", "not judged", "edited"}  # fmt: skip
    found = {
        " ".join(w.replace("_", " ").split()).lower()
        for w in words
        if isinstance(w, str)
    }
    return sorted((w for w in found if len(w) >= 4), key=len, reverse=True)
