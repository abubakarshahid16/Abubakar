"""A POINT THAT COMPANY DECIDES, CUT FOR A QUICK READER (owner, 25 Dec 2026: "not easy to read"): the question, one line for yes, one line for no; everything
else the AI wrote on it (reasons, papers to read, exact words) is kept whole for the fold behind it. The letter's page and the check mail show the same cut.
Code only cuts at the AI's own labels and never writes, changes or drops a word: what has no label stays with the question or behind it."""

from __future__ import annotations

import re
from typing import TypedDict

from .letter_reply_checks import clean

_LABEL = re.compile(r"(?:(?<=[.;?!\"'\u201d\u2019\]])|(?<=\*\*)|^)\s*\*{0,2}(If yes|If no|(?:Text|Words) (?:for|if) (?:yes|no)|For|Against|Read first|Other (?:words|way|wording)|Words)\s*:\s*\*{0,2}\s*", re.IGNORECASE)
#: Longer than this, a line for yes or no is no line: it is cut with a mark, and stands whole behind the point.
_LINE = 34


class Choice(TypedDict):
    question: str
    #: What the letter says or what happens then; null: the AI gave no line of its own for it.
    yes: str | None
    no: str | None
    #: The rest in the AI's own order, each with its label ("" for words without one).
    more: list[list[str]]


def _short(text: str) -> tuple[str, bool]:
    words = clean(text).split()
    return (" ".join(words), False) if len(words) <= _LINE else (" ".join(words[:_LINE]) + " \u2026", True)


def cut(text: str) -> Choice:
    text = " ".join(text.split())
    marks = list(_LABEL.finditer(text))
    head = text[: marks[0].start()].strip() if marks else text
    parts = [[m[1].capitalize(), text[m.end() : (marks[i + 1].start() if i + 1 < len(marks) else len(text))].strip()] for i, m in enumerate(marks)]
    asked = re.match(r"(?s).{0,400}?\?[\"'\u201d*]{0,3}(?:\s*\[S\d{1,3}\])*(?=\s|$)", head)
    first = asked or (re.match(r"(?s).{20,300}?[a-z\d)\]]{4}[.](?=\s+[A-Z\"\u201c])", head) if len(head.split()) > 40 else None)
    question, rest = (first[0], head[first.end() :].strip()) if first else (head, "")
    more = [["", rest]] if rest else []
    lines: dict[str, str | None] = {"yes": None, "no": None}
    for side in lines:
        own = next((p for want in (f"If {side}", f"Text for {side}", f"Words if {side}") for p in parts if p[0] == want and p[1]), None)
        if own:
            lines[side], was_cut = _short(own[1])
            # the exact words, and whatever holds a source, stay behind the point too: the line on top has no marks
            if not was_cut and own[0].startswith("If") and "[S" not in own[1]:
                parts.remove(own)
    return {"question": question or text, "yes": lines["yes"], "no": lines["no"], "more": more + parts}


def cut_all(decide: list[str]) -> list[Choice]:
    return [cut(x) for x in decide]
