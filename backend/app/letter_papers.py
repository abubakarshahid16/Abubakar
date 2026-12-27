"""Which papers came with a letter, and which of them the app holds. A letter prints its own list ("Attachment(s): ..."); code reads that list
and sets the held files beside it, for the writer, the second reader and the engineer. Count of 27 Dec 2026: 25 of 76 letters had papers that
the app does not hold, or not all of them, and for eight nobody was told, mostly because one held file switched the warning off."""

from __future__ import annotations

import re
from typing import NamedTuple

from . import letter_reply_checks

_LABEL = re.compile(r"^[ \t]*(?:list\s+of\s+)?(?:attachments?|enclosures?|encl(?:osed)?\.?)[ \t]*(?:\([ \t]*s[ \t]*\))?[ \t]*(?::[ \t]*(?P<same>.*)|(?=\n))$", re.IGNORECASE | re.MULTILINE)
#: The next field of the letter's foot, or the page's end.
_STOP = re.compile(r"^[ \t]*(?:(?:reply|response)\s+(?:required|date|by)|requires?\s+(?:response|reply)|page\s+\d|=====|cc\b|c\.c\.|copy\b|copies\b|distribution\b|yours\b|(?:best|kind)\s+regards|dear\b|subject[ \t]*:|date[ \t]*:|(?:our|your)\s+ref|tables on this page)", re.IGNORECASE)
_ITEM = re.compile(r"^[ \t]*(?:\(?\d{1,2}[.)\-:](?!\d)|(?:attachment|annex|appendix|enclosure)[ \t]*(?:no\.?[ \t]*)?[\divx]+\b|[-\u2022\u25cf*]|\(?[a-z][.)])[ \t]*", re.IGNORECASE)
_NONE = re.compile(r"\W*(?:no|none|nil|not\s+applicable|n\s*[/.]?\s*a)?\W*", re.IGNORECASE)
_SENT = re.compile(r"\b(?:attached|enclosed|herewith)\b", re.IGNORECASE)
_MOST = 60


class Papers(NamedTuple):
    #: What the letter lists; None when it has no such list, empty when it says that there is none.
    listed: list[str] | None
    told: str  # for the writer and the second reader
    fault: str  # for the engineer, empty when nothing is missing


def listed(text: str) -> list[str] | None:
    """The letter's own list, one text for each paper. A list without numbers or dashes is one text: how many papers it names is not guessed."""
    text = text.replace("\r", "")
    fields = list(_LABEL.finditer(text))
    if not fields:
        return None
    m = fields[-1] if fields[-1]["same"] is not None else next((x for x in reversed(fields) if x["same"] is not None), fields[-1])
    lines = [m["same"] or ""]
    for line in text[m.end() :].lstrip("\n").split("\n")[:_MOST]:
        if _STOP.match(line) or (not line.strip() and any(x.strip() for x in lines)):
            break
        lines.append(line)
    if (lines[0].strip() and _NONE.fullmatch(lines[0])) or not any(x.strip() for x in lines):
        return []
    items: list[str] = []
    for line in (x for x in lines if x.strip()):
        if _ITEM.match(line) or not items:
            items.append(line.strip())
        else:
            items[-1] += f" {line.strip()}"
    return items


def names_one(text: str) -> bool:
    """Something came with the letter, by its own list; without a list by its words. A list that says "none" is believed, unless the letter
    itself says that it sends something ("Attachment II" of the contract is no such word)."""
    said = listed(text)
    return bool(said) or (letter_reply_checks.names_attachment(text) if said is None else bool(_SENT.search(text)))


def papers(text: str, held: list[str], unread: list[str]) -> Papers:
    """`text`: the letter's own pages; `held`: one line for each file held with it; `unread`: the names of files held but not readable."""
    said = listed(text)
    short = bool(said) and len(held) < len(said)
    if not (said or held or unread):
        return Papers(said, "", "")
    parts = [f"{head}:\n" + "\n".join(f"- {x}" for x in lines) for head, lines in (("The letter lists", said or []), ("Held with it", held), ("Held, but nobody could read it", unread)) if lines]
    told = "THE PAPERS THAT CAME WITH THIS LETTER\n" + "\n".join(parts)
    if said:
        told += ("\nCompare the two lists one by one. A listed paper that is not among those held may stand in the library under another name or another letter, or behind the letter in its own file: "
                 "look there first. When you do not find it, it is not held: name it under \"not_held\", and an answer that could turn on it is \"open\".")  # fmt: skip
    told += "\nOpen each held paper that an answer turns on."
    faults = [
        f"The letter lists {len(said)} attachment{'' if len(said) == 1 else 's'}, and the app holds {len(held) or 'no'} file{'' if len(held) == 1 else 's'} with it. Look what is missing before you approve. Listed: {' / '.join(said)}" if short else "",
        f"The app holds {'a file' if len(unread) == 1 else 'files'} of this letter that nobody could read: {' / '.join(unread)}" if unread else "",
    ]
    return Papers(said, told, " ".join(x for x in faults if x))
