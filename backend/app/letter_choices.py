"""A POINT THAT COMPANY DECIDES, CUT FOR A QUICK READER (owner, 25 Dec 2026: "not easy to read"): the question, one line for yes, one line for no; everything
else the AI wrote on it (reasons, papers to read, exact words) is kept whole for the fold behind it. The letter's page and the check mail show the same cut.
Code only cuts at the AI's own labels and never writes, changes or drops a word: what has no label stays with the question or behind it."""

from __future__ import annotations

import re
from typing import TypedDict

_LABEL = re.compile(r"(?:(?<=[.;?!\"'\u201d\u2019\]])|^)\s*(If yes|If no|(?:Text|Words) (?:for|if) (?:yes|no)|For|Against|Read first|Letter stands|Other (?:words|way|wording)|Words)\s*:\s*", re.IGNORECASE)
#: Longer than this, a question or a line for yes or no is cut with a mark, and stands whole behind the point.
_ASK, _LINE = 45, 34


class Choice(TypedDict):
    question: str
    #: What the letter says or what happens then; null: the AI gave no line of its own for it.
    yes: str | None
    no: str | None
    #: The rest in the AI's own order, each with its label ("" for words without one).
    more: list[list[str]]
    #: The AI says that the letter is right as it stands and a person only has to agree: shown lower down. Never for money, time, a claim or an open place.
    agree: bool


#: Matters of money, time, right or approval, any figure or date, and an open place. Too many words here only leave a point on top.
_NEVER_LOWER = re.compile(
    r"\b(?:claim|cost|pric|pay|paid|money|invoic|budget|expens|compensat|reimburs|damages|penalt|retention|bond|guarantee|insur|usd|dollar|"
    r"time|date|day|week|month|late|later|delay|exten[ds]|postpon|earl|deadline|schedule|complet|milestone|"
    r"notice|waiv|amend|variation|change|liab|entitl|right|contract|clause|terminat|suspen|breach|law|legal|dispute|"
    r"approv|accept|reject|refus|consent|object|agree|allow|permit|grant|deviat|relax|exempt|releas|subcontract|vendor|safety)\w*|\[\s*COMPANY\b|\d",
    re.IGNORECASE)  # fmt: skip


def _quoted(text: str, at: int) -> bool:
    """Inside quotation marks: there a label is a word of the letter, not of the point."""
    before = text[:at]
    return before.count('"') % 2 == 1 or before.count("\u201c") > before.count("\u201d")


def _short(text: str, most: int) -> tuple[str, bool]:
    words = text.split()
    return (text, False) if len(words) <= most else (" ".join(words[:most]) + " \u2026", True)


def cut(text: str) -> Choice:
    text = " ".join(text.replace("**", "").split())
    marks = [m for m in _LABEL.finditer(text) if not _quoted(text, m.start(1))]
    head = text[: marks[0].start()].strip() if marks else text
    parts = [[m[1].capitalize(), text[m.end() : (marks[i + 1].start() if i + 1 < len(marks) else len(text))].strip()] for i, m in enumerate(marks)]
    question, long = _short(head or text, _ASK)  # whole: yes may answer its last question, and a condition may stand behind it
    stands = [p for p in parts if p[0] == "Letter stands"]
    agree = bool(stands) and all(p[0] != "Read first" for p in parts) and all(re.fullmatch(r"yes[.\s]*", p[1], re.IGNORECASE) for p in stands) and not _NEVER_LOWER.search(re.sub(r"\[S\d+\]", "", text))
    more = [["", head]] if long and head else []
    lines: dict[str, str | None] = {"yes": None, "no": None}
    for side in lines:
        own = next((p for want in (f"If {side}", f"Text for {side}", f"Words if {side}") for p in parts if p[0] == want and p[1]), None)
        if own:
            lines[side], long = _short(own[1], _LINE)
            if not long:
                parts.remove(own)
    return {"question": question, "yes": lines["yes"], "no": lines["no"], "more": more + parts, "agree": agree}


def cut_all(decide: list[str]) -> list[Choice]:
    return [cut(x) for x in decide]
