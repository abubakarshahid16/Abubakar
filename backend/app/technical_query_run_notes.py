"""WHAT THE APP FOUND ABOUT ITS OWN RUN, SHOWN TO THE ENGINEER (audit of 28 Dec 2026: a value read from a picture stood in an approved
reply, the app had stored "this number stands on no page", and no screen showed it).

`technical_query_direct` stores these lines beside the reply. Here they are read back in plain words, in two kinds:
  * EXACT points, to check before approval: a number found on no page, a page the AI may not have read whole. Counted on 80
    stored replies of 27 Dec 2026: 5 have such a number. A number that left the letter since is not said. A quotation that was not found
    is no line here: its sentence carries its own label and is listed as held (`technical_query_checked`).
  * How the reply was made (a page read as a picture, how many papers could not be read, papers that are no authority, a clause number not seen on its page): true of most
    replies, so it stands in the fold "How this was made" and never among the points.
Nothing here holds an approval or changes a word of the reply.
"""

from __future__ import annotations

import json
import re
from typing import Any

#: The openings of the points as the page and the mail show them.
NUMBER = "Number found on no page: "
CUT = "Page not read whole: "
RUN = "About this run: "
#: The openings of the lines on how the reply was made (`technicalQueryReadable.ts` MADE folds them; the check mail leaves them out).
PICTURE = "Read from a picture: "
TABLE = "Read from a table: "
CONTEXT = "Named, but no authority: "
CLAUSE = "Clause number not seen on its page: "
UNREAD = "Papers not read for this reply: "
MADE = (PICTURE, TABLE, CONTEXT, CLAUSE, UNREAD)
#: The most characters of a sentence that a point repeats.
_LONGEST = 300
#: Between two papers of a stored line: each ends with its page (`technical_query_direct._name`), and a title may hold a semicolon.
_PAPERS = re.compile(r"(?<=\d); ")
#: `technical_query_direct` stores at most so many numbers.
_MOST = 20


def _stored(draft: dict[str, Any] | None) -> list[str]:
    from .technical_query_checked import edited

    if not draft or not (draft.get("model") or edited(draft)):
        return []
    try:
        stored = json.loads(draft.get("unresolved_json") or "[]")
    except (TypeError, ValueError):
        return []
    return [m for m in stored if isinstance(m, str)] if isinstance(stored, list) else []


def _told(stored: list[str], note: str) -> list[str]:
    """What the stored lines of this kind say in their open place (`note` has exactly one)."""
    head, tail = re.split(r"\{\w+\}", note)
    return [m[len(head) : len(m) - len(tail)] for m in stored if m.startswith(head) and m.endswith(tail) and len(m) > len(head) + len(tail)]


def _place(number: str) -> re.Pattern[str]:
    """The number itself, never a part of a longer one ("25.5" is not in "125.5", "25.51" or "25.5.1")."""
    return re.compile(rf"(?<!\d)(?<!\d[.,]){re.escape(number)}(?!\d|[.,]\d)")


def _numbers(stored: list[str]) -> list[str]:
    from .technical_query_direct import NUMBERS_NOTE

    return list(dict.fromkeys(n for told in _told(stored, NUMBERS_NOTE) for n in told.split(", ") if n))


def _basis_at(lines: list[str]) -> int:
    """Where the list of sources begins: its clause and page numbers are no statements of the letter."""
    from .technical_query_reply_format import HEADINGS

    heads = {h[-1].strip("*").lower() for h in HEADINGS.values()}
    return next((i for i, line in enumerate(lines) if line.strip().strip("*:").lower() in heads), len(lines))


def _sentence(letter: str, number: str) -> str | None:
    """The sentence of the letter that holds the number, source marks and bold out; None when it stands there no more."""
    from . import technical_query_unsupported as US
    from .technical_query_letter import letter_words

    for start, end in US.sentences(letter):
        if _place(number).search(re.sub(r"\[S\d{1,3}[^\[\]\n]{0,900}\]", " ", letter[start:end])):
            said = " ".join(letter_words(letter[start:end])[0].replace("*", "").split()).lstrip("-\u2022 ")
            return said if len(said) <= _LONGEST else said[:_LONGEST].rsplit(" ", 1)[0] + " \u2026"
    return None


def points(draft: dict[str, Any] | None) -> list[str]:
    """The exact points of this reply's own run, in plain words; [] when there are none."""
    from .technical_query_direct import KEPT_BACK_NOTE, LOOSE_NOTES
    from .technical_query_reply_format import letter_part
    from .technical_query_sheet import HALF, NOT_MADE

    stored = _stored(draft)
    if not stored:
        return []
    lines = letter_part((draft or {}).get("answer")).split("\n")
    letter = "\n".join(lines[: _basis_at(lines)])
    out = [f"{NUMBER}{n}. It may be worked out, or read from a picture. Compare it with the source before you approve. It stands in: \u201c{said}\u201d"
           for n in _numbers(stored) if (said := _sentence(letter, n))]  # fmt: skip
    if len(_numbers(stored)) >= _MOST:
        out.append(f"{NUMBER}the app names the first {_MOST} only. Check the other numbers of the reply too.")
    out += [f"{CUT}{n} answer(s) of the library were too long for the AI, so a page that it asked for may be missing. Have the reply written again."
            for n in _told(stored, KEPT_BACK_NOTE)]  # fmt: skip
    return [*out, *(f"{RUN}{m[0].lower()}{m[1:]}" for m in stored if m in (LOOSE_NOTES, HALF, NOT_MADE))]


def made(draft: dict[str, Any] | None) -> list[str]:
    """How the reply was made, in plain words, for the fold "How this was made"."""
    from .technical_query_direct import CLAUSE_NOTE, CONTEXT_NOTE, NOT_ALL_READ, PICTURE_NOTE, TABLE_NOTE

    stored = _stored(draft)
    answer = str((draft or {}).get("answer") or "")

    def said(names: str) -> str:
        """The papers by the names the reply itself gives them; any other is counted, never named (a person may see the reply and not that paper)."""
        found = _PAPERS.split(names)
        named = [n for n in found if n in answer]
        more = len(found) - len(named)
        return "; ".join([*named, *([f"{more} paper{'s' if more > 1 else ''} that the reply does not name"] if more else [])])

    # a count, never a name (audit of 28 Dec 2026: it was stored and stood nowhere on the page)
    unread = [f"{UNREAD}{n}. If the subject could stand in one of them, look there." for n in _told(stored, NOT_ALL_READ) if n.isdigit()]
    return [*unread, *(f"{head}{said(names)}." for head, note in ((PICTURE, PICTURE_NOTE), (TABLE, TABLE_NOTE), (CONTEXT, CONTEXT_NOTE), (CLAUSE, CLAUSE_NOTE)) for names in _told(stored, note))]


def _letters(sentence: str) -> str:
    return " ".join(re.findall(r"\w+", re.sub(r"\[S\d{1,3}[^\[\]\n]{0,900}\]", " ", sentence).casefold()))


def beside_numbers(letter: dict[str, Any] | None, draft: dict[str, Any] | None) -> None:
    """Each sentence of the letter's layout that holds such a number gets it by name (`numbers`), and one that rests on
    a picture `picture`, so the page says it right there."""
    from .technical_query_direct import PICTURE_SENTENCE

    stored = _stored(draft)
    numbers = _numbers(stored)
    seen = {_letters(x) for x in _told(stored, PICTURE_SENTENCE)} - {""}
    if not letter or not (numbers or seen):
        return
    lines = letter.get("lines") or []
    for pieces in lines[: _basis_at(["".join(p["t"] for p in pieces) for pieces in lines])]:
        for piece in pieces:
            if held := [n for n in numbers if _place(n).search(piece["t"])]:
                piece["numbers"] = held
            if _letters(piece["t"]) in seen:
                piece["picture"] = True
