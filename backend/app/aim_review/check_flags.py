"""STORE-TIME FLAGS (owner decision of 7 Dec 2026, "AI-first engineering review"; design `checking-engineer-design.md`, PR 1).

The judge's raw label and words are stored unchanged (`aim_lines.judge_label`, the line's label and comment). Every code check that
used to relabel, drop, hold or rewrite an AI line while the review ran is, with the way-back switch on (`on`), a FLAG: the line stays
as the AI wrote it and the check's reason is one short fixed sentence in `aim_lines.flags_json`, shown in the team note (the card's
flags, `aim_review_ai_first`), never in a client or contractor cell. Nothing here calls a model or sends anything.

THE SITES (design section (d)): 1 a label word not recognised; 2-4 a quote or a scope code did not verify, 7-10 and 13 a number code
could not settle (all kept by AI-first numbers, `fail_words`; their notes are read back as flags here); 5 a value left to the vendor
(the AI's label stays, shown as an AI opinion, never a Pass or a Fail by code); 11 a knowledge item's Met or Not met (the AI's label,
shown as an AI opinion); 14 places past the cap (every judge line kept); 15 two items (`items`), 19 the editor's moves, 20 the quote
support reader's hold, 21 asks nothing: the line stays sent; 16 the contract's precedence sentence (already a note, read back).
Sites 17 (the second reader) and 18 (the whole-paper check, off by default) are left to the checking engineer's own PR.

Switch off, or either AI-first switch off: nothing is written, nothing here changes any line (byte for byte as before).
"""

from __future__ import annotations

import json

from app.config import settings

from .fail_words import KNOWLEDGE_FLAG, VALUE_LEFT_FLAG

#: The key of a decided line (the run's own dict) that holds the flags a site added; the notes' flags are read back at storing (`stored`).
KEY = "store_flags"

#: The words of the flags. One home; `aim_review_ai_first.FLAGGED` shows the hold marks' plain words from here.
LABEL_NOT_RECOGNISED = "the judge's label word was not recognised: stored as a Question"
VALUE_LEFT = VALUE_LEFT_FLAG
KNOWLEDGE = KNOWLEDGE_FLAG
DIRECTION = "direction not settled, no calculation"
COULD_NOT_COMPARE = "code could not compare"
LIMIT_NO_NUMBERS = "a limit with no numbers for code to compare"
ASKS_NOTHING = "asks nothing by code's word list"
TWO_ITEMS = "two different equipment items (code)"
QUOTE_MAY_NOT_SHOW = "the quote may not show the claim (support reader)"
#: What the editor's moves become (the line stays on the sheet): "repeats line N" / "the paper gives a value ...".
EDITOR_REPEATS = "the editor reads this line as repeating line"
EDITOR_OTHERWISE = "the editor reads the paper as stating otherwise"
MORE_PLACES = "more than {n} places of this item"
OTHER_ANSWER = "another answer to this item, kept"


def on() -> bool:
    """The store-time flags are in force: their own switch, with AI-first numbers and AI-first output (a flag is read by the card
    rule of the second, and the AI's label stands only under the first). Inside `updates.forced(False)` (what code would have found
    with AI-first numbers off) it is off, so that comparison is the earlier code."""
    from .updates import ai_first

    return (
        bool(getattr(settings, "aim_store_flags_enabled", False))
        and ai_first()
        and bool(getattr(settings, "crs_ai_first_enabled", False))
    )


def add(d: dict, words: str) -> None:
    """Add a flag to a decided line (in place), once."""
    if words and words not in d.setdefault(KEY, []):
        d[KEY].append(words)


def with_flag(d: dict, words: str) -> dict:
    """A copy of the decided line with the flag added (the original untouched)."""
    out = {**d, KEY: list(d.get(KEY) or [])}
    add(out, words)
    return out


def from_notes(note) -> list[str]:
    """The flags a line's code note already says (the sites the AI-first numbers keep: 2-4, 5, 9, 10, 11, 16 and the discrepancy):
    each part of the note, split on ";", that is one of the fixed flag words, by its text before any ":"."""
    from .fail_words import (
        DISCREPANCY,
        LINE_FLAGS,
        NO_DIRECTION,
    )

    known = {*LINE_FLAGS, DISCREPANCY, VALUE_LEFT, KNOWLEDGE}
    out: list[str] = []
    for part in (x.strip() for x in str(note or "").split(";")):
        head = part.split(":", 1)[0].strip()
        if head in known or part in known:
            words = head if head in known else part
        elif part == NO_DIRECTION or part.startswith(
            "the direction of this comparison is not settled"
        ):
            words = DIRECTION
        elif part.startswith("code could not compare"):
            words = COULD_NOT_COMPARE
        elif part == LIMIT_NO_NUMBERS:
            words = LIMIT_NO_NUMBERS
        else:
            continue
        if words not in out:
            out.append(words)
    return out


def flags_of(d: dict) -> list[str]:
    """Every flag of a decided line: what the sites added, then what its code note says."""
    out = list(d.get(KEY) or [])
    for words in from_notes(d.get("code")):
        if words not in out:
            out.append(words)
    return out


def stored(d: dict) -> str | None:
    """`aim_lines.flags_json` of a decided line: the flags as a JSON list; None when it has none (or the switch is off)."""
    if not on():
        return None
    flags = flags_of(d)
    return json.dumps(flags, ensure_ascii=False) if flags else None


def judge_label(d: dict) -> str | None:
    """`aim_lines.judge_label`: the judge's raw label word as it answered (None: code's own line, or the switch is off)."""
    if not on():
        return None
    raw = d.get("judge_label")
    return str(raw)[:60] if raw is not None else None


def of_row(row: dict) -> list[str]:
    """The flags of a STORED line (`aim_lines.flags_json`); [] when it is empty or unreadable."""
    try:
        got = json.loads(row.get("flags_json") or "[]")
    except (TypeError, ValueError):
        return []
    return (
        [str(x) for x in got if isinstance(x, str) and x]
        if isinstance(got, list)
        else []
    )


def label_word(raw, labels) -> tuple[str, list[str]]:
    """(the label word to use, the flags): the judge's word when it is one of `labels`, else a Question (the store needs one of the
    five words); with the switch on, the raw word is stored and the line is flagged."""
    if raw in labels:
        return raw, []
    return "Question", [LABEL_NOT_RECOGNISED] if on() else []


def left_open(
    label: str, deferred: bool, notes: list[str], off_words: str
) -> tuple[str, bool]:
    """(the label, whether the AI's label was kept for a value left to the vendor): switch off, any label other than a Question
    becomes one and `off_words` is noted (as before); on, the label stays and `VALUE_LEFT` is noted (site 5)."""
    if not deferred or label == "Question":
        return label, False
    if on():
        notes.append(VALUE_LEFT)
        return label, True
    notes.append(off_words)
    return "Question", False


def knowledge(label: str, notes: list[str], off_words: str) -> str:
    """A knowledge item's Met or Not met (site 11): off, Does not apply / AI opinion and a note (as before); on, the AI's label
    stays and `KNOWLEDGE` is noted (a person sees it as an AI opinion: `aim_review_store.shown_label`)."""
    if on():
        notes.append(KNOWLEDGE)
        return label
    notes.append(off_words)
    return "AI opinion" if label == "Not met" else "Does not apply"


def of_decided(raw, flags: list[str]) -> dict:
    """The keys `steps._decide` adds to a line with the switch on: the judge's raw label and the flags the sites added."""
    return {"judge_label": raw, KEY: flags} if on() else {}


def columns(d: dict) -> dict:
    """The two new `aim_lines` columns of a decided line (`engine.to_line`); nothing with the switch off."""
    return {"judge_label": judge_label(d), "flags_json": stored(d)} if on() else {}
