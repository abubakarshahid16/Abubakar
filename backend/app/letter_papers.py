"""Which papers came with a letter, and which of them the app holds. A letter prints its own list ("Attachment(s): ..."); code reads that list
and sets the held files beside it, for the writer, the second reader and the engineer. Count of 27 Dec 2026: 25 of 76 letters had papers that
the app does not hold, or not all of them, and for eight nobody was told, mostly because one held file switched the warning off."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import NamedTuple

from . import letter_reply_checks

_LABEL = re.compile(r"^[ \t]*(?:list\s+of\s+)?(?:attachments?|enclosures?|encl(?:osed)?\.?)[ \t]*(?:\([ \t]*s[ \t]*\))?[ \t]*(?::[ \t]*(?P<same>.*)|(?=\n))$", re.IGNORECASE | re.MULTILINE)
#: The next field of the letter's foot, or the page's end.
_STOP = re.compile(r"^[ \t]*(?:(?:reply|response)\s+(?:required|date|by)|requires?\s+(?:response|reply)|page\s+\d|=====|cc\b|c\.c\.|copy\b|copies\b|distribution\b|yours\b|(?:best|kind)\s+regards|dear\b|subject[ \t]*:|date[ \t]*:|(?:our|your)\s+ref|tables on this page)", re.IGNORECASE)
#: How an entry begins: a number, a name with a number ("Attachment 2", "ATT2"), or a dash.
_NUMBER = re.compile(r"[ \t]*\(?(\d{1,2})[ \t]*[.)\-:](?!\d)[ \t]*")
_NAMED = re.compile(r"[ \t]*(?:att(?:achment)?|annex|appendix|enclosure)\.?[ \t_-]*(?:no\.?[ \t]*)?(?:\d+|[ivx]+)(?![a-z0-9])", re.IGNORECASE)
_DASH = re.compile(r"[ \t]*(?:[-\u2022\u25cf*]|\(?[a-z][.)])[ \t]+", re.IGNORECASE)
_ALONE = re.compile(r"[ \t]*\(?(\d{1,2})[ \t]*[.)\-:]?[ \t]*")
_YES = re.compile(r"[ \t]*yes\b[ \t.,;:]*", re.IGNORECASE)
_NONE = re.compile(r"\W*(?:no|none|nil|not\s+applicable|n\s*[/.]?\s*a)?\W*", re.IGNORECASE)
_SENT = re.compile(r"\b(?:attach(?:ed|es|ing)?|enclos(?:ed|es|ing)|herewith)\b", re.IGNORECASE)
_MOST = 60
#: The list says "Yes" and no more.
UNNAMED = "a paper that the list does not name"


class Papers(NamedTuple):
    #: What the letter lists; None when it has no such list, empty when it says that there is none.
    listed: list[str] | None
    told: str  # for the writer and the second reader
    fault: str  # for the engineer, empty when nothing is missing


def _value(text: str) -> list[str] | None:
    """The lines of the field, from the label to the next field; an empty line stands for a gap. None without such a field."""
    text = text.replace("\r", "")
    fields = list(_LABEL.finditer(text))
    if not fields:
        return None
    m = next((x for x in reversed(fields) if x["same"] is not None), fields[-1])
    lines: list[str] = []
    for line in [m["same"] or "", *text[m.end() :].removeprefix("\n").split("\n")[:_MOST]]:
        if lines and _STOP.match(line):
            break
        lines.append(line.strip())
    return lines


def _begins(line: str, style: re.Pattern[str] | None, last: int) -> bool:
    """This line begins an entry of a list whose first entry has this style. A list inside an entry has another style or begins at 1 again."""
    if style is None:
        return False
    m = style.match(line)
    return bool(m) and (style is not _NUMBER or int(m[1]) > last)


def listed(text: str) -> list[str] | None:
    """The letter's own list, one text for each paper. The foot is a table, so "No", "Yes" or the number of an entry can stand on a line of its
    own, and an empty line can stand between two entries. Entries without any sign are told apart by such a gap alone."""
    lines = _value(text)
    if lines is None:
        return None
    first = next((k for k, x in enumerate(lines) if x), None)
    if first is None:
        return None  # a label without an answer (some scans print all labels first): the letter's own words decide
    if _NONE.fullmatch(lines[first]):
        return []
    if _YES.fullmatch(lines[first]) and not any(lines[first + 1 :]):
        return [UNNAMED]
    lines = [_YES.sub("", lines[first], count=1) if _YES.match(lines[first]) else lines[first], *lines[first + 1 :]]
    joined: list[str] = []
    for line in lines:  # a number that stands alone goes with the words below it
        words = next((k for k in range(len(joined) - 1, -1, -1) if joined[k]), None)
        if line and not _ALONE.fullmatch(line) and words is not None and (m := _ALONE.fullmatch(joined[words])):
            joined[words:] = [f"{m[1]}. {line}"]  # also where the name begins with a number of its own
        else:
            joined.append(line)
    signs = [s for x in joined if x for s in (_NUMBER, _NAMED, _DASH) if s.match(x)]
    style = signs[0] if signs else None
    items: list[str] = []
    last, gap = 0, False
    for line in joined:
        if not line:
            gap = True
            continue
        if not items or _begins(line, style, last) or (style is None and gap):
            items.append(line)
        elif not gap:
            items[-1] += f" {line}"
        if style is _NUMBER and (m := _NUMBER.match(line)):
            last = max(last, int(m[1]))
        gap = False
    if len(items) > 1 and style and not style.match(items[0]) and items[0].endswith(":"):
        items = items[1:]  # "as listed below:"
    return items if style is not _NUMBER else [y for x in items for y in _on_one_line(x)]


def _on_one_line(item: str) -> list[str]:
    """Two entries printed on one line: only the very next number in the same writing begins one."""
    m = _NUMBER.match(item)
    if m and (nxt := re.search(rf"\s(?={re.escape(m[0].strip().replace(m[1], str(int(m[1]) + 1), 1))}(?:\s+\S|[A-Z]))", item[m.end() :])):
        at = m.end() + nxt.start()
        return [item[:at].strip(), *_on_one_line(item[at:].strip())]
    return [item]


def names_one(text: str) -> bool:
    """Something came with the letter, by its own list; without a list by its words. A list that says "none" is believed, unless the letter
    itself says that it sends something ("Attachment II" of the contract is no such word)."""
    said = listed(text)
    return bool(said) or (letter_reply_checks.names_attachment(text) if said is None else bool(_SENT.search(text)))


def papers(text: str, held: list[str], unread: list[str], copies: Sequence[str] = ()) -> Papers:
    """`text`: the letter's own pages; `held`: one line for each file held with it; `unread`: the names of files held but not readable;
    `copies`: files that are this letter once more, which are no papers of its list."""
    said = listed(text)
    short = bool(said) and len(held) < len(said)
    if not (said or held or unread or copies):
        return Papers(said, "", "")
    parts = [f"{head}:\n" + "\n".join(f"- {x}" for x in lines) for head, lines in (("The letter lists", said or []), ("Held with it", held), ("Held, but nobody could read it", unread), ("The letter itself once more, or another letter with its number", copies)) if lines]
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
