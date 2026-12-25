"""A DECISION THAT IS COMPANY'S OWN CHOICE: BOTH READY TEXTS, AND THE ENGINEER PICKS ONE (25 Dec 2026).

Why: the writer took decisions that no paper settles (a method, a refusal, a product) while its own note doubted them, and two repairs of its
wording did not cure that. A form does: at such a place the letter holds an open place and no decision, and the notes hold the question, what
speaks for each side and both texts ready to send. A person picks one on the page; code puts that text in as it was written and checked (a new
version, no second AI run). An open place holds approval, however it is written; approving stays its own step.

While the reply is checked, both texts stand in the letter as lines of their own (`shown_in_letter`), so every check of a letter's sentence
reads them and its labels stay with them; `to_notes` then takes them out and leaves the place."""

from __future__ import annotations

import re
from typing import Any

from .technical_query_reply_format import HEADINGS, NOTES_HEADING, notes_span

#: What the session writes, and what the reader of the stored letter sees.
ASKED = "[COMPANY decides {n}]"
PLACE = "[COMPANY chooses text A or text B of choice {n}]"
#: Any wording of an open place holds approval.
OPEN = re.compile(r"[\[(]\s*COMPANY\s+(?:decides|chooses)\b", re.IGNORECASE)
_PLACE = re.compile(r"\[\s*COMPANY\s+(?:decides|chooses)\b[^\[\]\n]{0,60}?(\d)\s*\]", re.IGNORECASE)
_LINE = r"^[ \t]{0,8}(?:[-*\u2022][ \t]+)?[*_#]{0,3}[ \t]*"
_TITLE = re.compile(_LINE + r"choice\s*(\d)\b[ \t*_:.]*$", re.IGNORECASE)
_FIELD = re.compile(_LINE + r"(question|for a|for b|[ab] evaluation|[ab] instruction)[ \t*_]{0,4}:[ \t*_]{0,4}(.*)$", re.IGNORECASE)
_IN_LETTER = re.compile(r"^(- )?Choice (\d), text ([AB]): (.*)$")
_IN_NOTES = re.compile(r"^- Choice (\d)(?:, (for|evaluation|instruction) ([AB]))?: (.*)$")
_NEEDED = ("question", "for a", "for b", "a evaluation", "b evaluation")
_NOTHING = re.compile(r"\W*(?:none|no instruction|nothing|n/?a)?\W*", re.IGNORECASE)
SETTLED = "- Choice {n} was settled by COMPANY's engineer, text {side}: {question}"
#: A choice the session did not finish: it holds as every point COMPANY settles does, with the words that came.
UNFINISHED = "- Decide first: choice {n} was not written out in full. {words}"
MOST = 2


def read(lines: list[str]) -> tuple[dict[int, dict[str, str]], list[str]]:
    """({n: its fields}, notes for what could not be read as a whole choice)."""
    found: dict[int, dict[str, str]] = {}
    loose: list[str] = []
    now: dict[str, str] | None = None
    field = ""
    for line in lines:
        if title := _TITLE.match(line):
            now, field = found.setdefault(int(title.group(1)), {}), ""
        elif now is not None and (m := _FIELD.match(line)):
            field = m.group(1).lower()
            now[field] = m.group(2).strip().rstrip("*_")
        elif line.strip() and now is not None and field:
            now[field] += " " + re.sub(r"^\s*[-*\u2022]\s+", "", line).strip()
        elif line.strip(" `#*_-"):
            loose.append("- " + line.strip(" -*"))
    for n in list(found):
        choice = found[n]
        for side in "ab":
            if _NOTHING.fullmatch(choice.get(f"{side} instruction", "")):
                choice.pop(f"{side} instruction", None)
        if n < 1 or any(not choice.get(k, "").strip() for k in _NEEDED) or any(OPEN.search(x) for x in choice.values()):
            loose.append(UNFINISHED.format(n=n, words=" ".join(f"{k.capitalize()}: {v}" for k, v in choice.items())))
            del found[n]
    return found, loose


def shown_in_letter(evaluation: list[str], resolution: list[str], choices: dict[int, dict[str, str]]) -> tuple[list[str], list[str]]:
    """Both boxes with the two texts of each choice as lines of their own at its place; a choice without a place opens its box."""
    first, second = list(evaluation), list(resolution)
    for n, choice in choices.items():
        both = [f"Choice {n}, text {side.upper()}: {choice[f'{side} evaluation']}" for side in "ab"]
        do = [f"- Choice {n}, text {side.upper()}: {x}" for side in "ab" if (x := choice.get(f"{side} instruction"))]
        first = _put(first, n, [both[0], "", both[1]], [""])
        second = _put(second, n, do, [])
    return first, second


def _put(lines: list[str], n: int, new: list[str], gap: list[str]) -> list[str]:
    """`new` at the first line that holds place `n`; words beside the place stay, on a line of their own; a second place of the same choice goes."""
    out: list[str] = []
    placed = False
    for line in lines:
        if not any(int(m.group(1)) == n for m in _PLACE.finditer(line)):
            out.append(line)
            continue
        before, after = re.split(_PLACE.pattern, line, maxsplit=1, flags=re.IGNORECASE)[::2]
        out += [before.rstrip(), *gap] if re.search(r"\w", before) else []
        out += [] if placed else new
        out += [*gap, after.lstrip(" .")] if re.search(r"\w", after) else []
        placed = True
    return out if placed or not new else [*new, *gap, *out]


def notes_of(choices: dict[int, dict[str, str]]) -> list[str]:
    return [line for n, c in choices.items() for line in (f"- Choice {n}: {c['question']}", f"- Choice {n}, for A: {c['for a']}", f"- Choice {n}, for B: {c['for b']}")]


def to_notes(answer: str) -> str:
    """The checked reply with the open places in the letter and both texts, with the labels the checks gave them, in the notes."""
    lines = answer.split("\n")
    first, end = notes_span(lines)
    letter, notes, rest = lines[:first], lines[first:end], lines[end:]
    if not any(_IN_LETTER.match(x) for x in letter):
        return answer
    out: list[str] = []
    texts: dict[str, list[str]] = {}
    placed: set[tuple[str, bool]] = set()
    for line in letter:
        if not (m := _IN_LETTER.match(line)):
            out.append(line)
            continue
        bullet, n, side, words = bool(m.group(1)), m.group(2), m.group(3), m.group(4)
        texts.setdefault(n, []).append(f"- Choice {n}, {'instruction' if bullet else 'evaluation'} {side}: {words}")
        if (n, bullet) not in placed:
            placed.add((n, bullet))
            out.append(("- " if bullet else "") + PLACE.format(n=n))
        elif not bullet and out and not out[-1].strip():
            out.pop()  # the blank line between the two texts
    told: list[str] = []
    for line in notes or [NOTES_HEADING]:
        told.append(line)
        if (m := _IN_NOTES.match(line)) and m.group(2) == "for" and m.group(3) == "B":
            told += texts.pop(m.group(1), [])
    return "\n".join([*out, *([] if notes else [""]), *told, *(x for left in texts.values() for x in left), *rest])


def _letter_lines(answer: str) -> tuple[list[str], int, int]:
    lines = answer.replace("\r", "").split("\n")
    first, end = notes_span(lines)
    return lines, first, end


def open_in(letter: str) -> bool:
    return bool(OPEN.search(letter or ""))


def is_line(note: str) -> bool:
    """A stored line of a choice (with or without its bullet): shown as a choice, never once more as a note."""
    return bool(_IN_NOTES.match(note if note.startswith("- ") else f"- {note}"))


def listed(draft: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The choices a person can still make: {"n", "question", "for_a", "for_b", "a": {"evaluation", "instruction"}, "b": ...}. One whose place no
    longer stands in the letter, or whose texts are not whole, is not listed; its place, if any, still holds approval."""
    lines, first, end = _letter_lines(str((draft or {}).get("answer") or ""))
    letter = "\n".join([*lines[:first], *lines[end:]])
    places = {m.group(1) for m in _PLACE.finditer(letter)}
    found: dict[str, dict[str, str]] = {}
    for line in lines[first:end]:
        if (m := _IN_NOTES.match(line)) and m.group(1) in places:
            found.setdefault(m.group(1), {})[f"{m.group(2)} {m.group(3)}" if m.group(2) else "question"] = m.group(4).strip()
    return [{"n": int(n), "question": c["question"], "for_a": c.get("for A", ""), "for_b": c.get("for B", ""),
             **{side.lower(): {"evaluation": c[f"evaluation {side}"], "instruction": c.get(f"instruction {side}")} for side in "AB"}}
            for n, c in sorted(found.items()) if {"question", "evaluation A", "evaluation B"} <= c.keys()]  # fmt: skip


_SOURCE = re.compile(r"\[S(\d{1,3})\b")


def with_pick(answer: str, choice: dict[str, Any], side: str) -> str:
    """The reply with the picked text at its place, word for word as it was written and checked; the other text leaves the notes (the version
    before keeps it) and a source only the other text used leaves the basis."""
    n, text = choice["n"], choice[side.lower()]
    lines, first, end = _letter_lines(answer)
    kept: list[str] = []
    for i, line in enumerate(lines):
        if first <= i < end:
            m = _IN_NOTES.match(line)
            if m is None or int(m.group(1)) != n:
                kept.append(line)
            elif m.group(2) is None:
                kept.append(SETTLED.format(n=n, side=side.upper(), question=choice["question"]))
            continue
        if not any(int(m.group(1)) == n for m in _PLACE.finditer(line)):
            kept.append(line)
            continue
        words = text["instruction"] if line.lstrip().startswith("- ") else text["evaluation"]
        new = _PLACE.sub(lambda m, words=words: (words or "") if int(m.group(1)) == n else m.group(0), line)
        if re.search(r"\w", new):
            kept.append(new)
    lines, first, end = _letter_lines("\n".join(kept))
    basis = next((i for i, line in enumerate(lines[:first]) if line.strip() == HEADINGS["contractor"][2]), first)
    other = choice["b" if side.lower() == "a" else "a"]
    dropped = set(_SOURCE.findall(" ".join(x or "" for x in other.values())))
    # a source another open choice may still bring in stays as well
    used = set(_SOURCE.findall("\n".join([*lines[:basis], *(x for x in lines[first:end] if _IN_NOTES.match(x))])))
    gone = dropped - used
    return "\n".join(line for i, line in enumerate(lines) if not (basis < i < first and (s := set(_SOURCE.findall(line))) and s <= gone))


def pick(query_id: str, draft_id: str, n: int, side: str, question: str, actor: str | None, visible: tuple, *, reviewer: bool) -> dict[str, Any] | None:
    """A reviewer picks text A or B of an open choice of the latest reply: a new version awaiting approval. `question` is what the person read:
    another one there now means the page was old, and nothing is written."""
    from . import technical_queries as TQ
    from .technical_query_checked import _list, _loaded, _stored
    from .technical_query_word_import import is_import

    TQ._require_reviewer(reviewer, visible[2], "choose between the two texts of a reply")
    current = TQ.get(query_id, *visible)
    if current is None:
        return None
    latest = current["drafts"][-1] if current.get("drafts") else None
    if latest is None or latest["id"] != draft_id or current["status"] != "awaiting_review" or is_import(latest):
        raise ValueError("this reply changed or was decided a moment ago; open it again")
    choice = next((c for c in listed(latest) if c["n"] == n), None)
    if choice is None or choice["question"] != question or side not in ("A", "B"):
        raise ValueError("this choice changed a moment ago; open the query again")
    text = with_pick(str(latest["answer"]), choice, side)
    used = {f"S{n}" for n in _SOURCE.findall(text)}  # a source of the text not taken is no source of this reply: nobody has to keep it
    cites = [c for c in _list(latest.get("citations_json")) if not (isinstance(c, dict) and c.get("label")) or c["label"] in used]
    return TQ.add_draft(query_id, text, _list(latest.get("assumptions_json")), _stored(latest), actor, *visible,
                        citations=cites, model=latest.get("model"), prompt_version=latest.get("prompt_version"),
                        question=latest.get("question"), earlier_rulings=_loaded(latest.get("earlier_rulings_json"), dict),
                        direction=_loaded(latest.get("direction_json"), dict) or None, checked_from=draft_id, picked=f"{n}{side}")  # fmt: skip
