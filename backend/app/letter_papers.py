"""Which papers came with a letter, and which of them the app holds. A letter prints its own list ("Attachment(s): ..."); code reads that list
and sets the held files beside it, for the writer, the second reader and the engineer. Count of 27 Dec 2026: 25 of 76 letters had papers that
the app does not hold, or not all of them, and for eight nobody was told, mostly because one held file switched the warning off."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import NamedTuple

from . import letter_reader, letter_reply_checks

_LABEL = re.compile(r"^[ \t]*(?:list\s+of\s+)?(?:attachments?|enclosures?|encl(?:osed)?\.?)[ \t]*(?:\([ \t]*s[ \t]*\))?[ \t]*(?::[ \t]*(?P<same>.*)|(?=\n))$", re.IGNORECASE | re.MULTILINE)
#: The next field of the letter's foot, or the page's end.
_STOP = re.compile(r"^[ \t]*(?:(?:reply|response)\s+(?:required|date|by)|requires?\s+(?:response|reply)|page\s+\d|=====|cc\b|c\.c\.|copy\b|copies\b|distribution\b|yours\b|(?:best|kind)\s+regards|dear\b|subject[ \t]*:|date[ \t]*:|(?:our|your)\s+ref|tables on this page)", re.IGNORECASE)
#: How an entry begins: a number, a name with a number ("Attachment 2", "ATT2"), or a dash.
_COUNTED = re.compile(r"[ \t]*\(?(\d{1,2})[ \t]*[.)\-:](?!\d)[ \t]*")
_NAMED = re.compile(r"[ \t]*(?:att(?:achment)?|annex|appendix|enclosure)\.?[ \t_-]*(?:no\.?[ \t]*)?(?:\d+|[ivx]+)(?![a-z0-9])", re.IGNORECASE)
_DASH = re.compile(r"[ \t]*(?:[\u2022\u25cf\u2013*]|-[ \t]|\(?(?:[a-z]|[ivx]{2,4})[.)][ \t])[ \t]*", re.IGNORECASE)
_ALONE = re.compile(r"[ \t]*\(?(\d{1,2})[ \t]*[.)\-:]?[ \t]*")
_YES = re.compile(r"[ \t]*yes\b[ \t.,;:]*", re.IGNORECASE)
#: "No", "None attached", "Not applicable (N/A)", "No, see our last letter", "No Reply required: Yes"; never "No objection form".
_NONE = re.compile(r"\W{0,5}(?:no|none|nil|not applicable|n ?[/.]? ?a)\b(?:\W*$|\.? ?[,;(].*|\.? (?:attach\w*|enclos\w*)\W*$|\.? (?:reply|response) (?:required|date|by)\b.*)", re.IGNORECASE)
#: "Attachment II of the contract", "Schedule B Attachment IA": a part of the contract, no paper that came with the letter. Only with the contract or
#: its schedule named beside it, and with its number in capitals: "the attachment is" and the contractor's own "Attachment I" are something else.
_CONTRACT = re.compile(r"\b(?:S(?:chedule|CHEDULE) [A-Z],? (?:[Rr]ev\.? ?\d+,? )?A(?:ttachment|TTACHMENT) (?:[IVX]+[A-Z]?|\d+)"
                       r"|(?:[Aa]ttachment|ATTACHMENT) (?:No\.? ?)?(?:[IVX]+[A-Z]?|\d+) (?:of|to|in) (?:the |our )?(?:[Cc]ontract|CONTRACT|[Aa]greement|S(?:chedule|CHEDULE) [A-Z]|[Ss]cope of [Ww]ork)(?! (?i:claim|amend|variation|change)))\b")  # fmt: skip
_CLOSE = re.compile(r"^ ?(?:yours|(?:with )?(?:best|kind) regards|sincerely)\b", re.IGNORECASE | re.MULTILINE)
_PAGE = re.compile(r"^ ?===== page\b", re.MULTILINE | re.IGNORECASE)
_MOST = 120
_WIDE = 2_000  # characters of one line; no list has more
#: The list says "Yes" and no more.
UNNAMED = "a paper that the list does not name"


class Papers(NamedTuple):
    #: What the letter lists; None when it has no such list, empty when it says that there is none.
    listed: list[str] | None
    told: str  # for the writer and the second reader
    fault: str  # for the engineer, empty when nothing is missing


def _plain(text: str) -> str:
    return "\n".join(re.sub(r"[ \t\r]+", " ", line)[:_WIDE] for line in text.split("\n"))


def _values(text: str) -> tuple[list[list[str]], bool]:
    """The lines of each such field, from its label to the next field, the letter's own first; an empty line stands for a gap. The first field
    below the closing words is the letter's own: another firm's paper behind it in the same file can have such a field too. The second value:
    a page ends between the closing words and that field, so it may belong to the paper behind."""
    text = _plain(text)
    fields = list(_LABEL.finditer(text))
    if not fields:
        return [], False
    close = _CLOSE.search(text)
    below = [x for x in fields if close and x.start() > close.start()] or fields
    own = next((x for x in below if x["same"] is not None), below[0])
    ends = len(_PAGE.findall(text[close.start() if close else 0 : own.start()]))
    found = []
    for m in [own, *(x for x in fields if x is not own)]:
        lines: list[str] = []
        for line in [m["same"] or "", *text[m.end() :].removeprefix("\n").split("\n")[:_MOST]]:
            if lines and _STOP.match(line):
                break
            lines.append(line.strip() if any(c.isalnum() for c in line) else "")  # a colon, a dash or an empty box alone says nothing
        found.append(lines)
    return found, ends > (0 if close and close.start() < own.start() else 1)


def _begins(line: str, style: re.Pattern[str] | None, last: int) -> bool:
    """This line begins an entry of a list whose first entry has this style. A list inside an entry has another style or begins at 1 again."""
    if style is None:
        return False
    m = style.match(line)
    if style is _COUNTED:  # "3.10850 Plan" below entry 2 is entry 3, although it looks like a decimal number
        return int(m[1]) > last if m else bool(re.match(rf"\(?{last + 1}\.\d{{2}}", line))
    return bool(m)


def listed(text: str) -> list[str] | None:
    """The letter's own list, one text for each paper; [] when it says that there is none. None when it has no list, or when "none" may be the
    word of another paper in the same file: then the letter's own words decide, so that no paper is lost without a warning."""
    fields, behind = _values(text)
    own = _entries(fields[0]) if fields else None
    return None if own == [] and (behind or any(_entries(x) for x in fields[1:])) else own


def _entries(lines: list[str]) -> list[str] | None:
    """The foot is a table, so "No", "Yes" or the number of an entry can stand on a line of its own, and an empty line can stand between two
    entries. Entries without any sign are told apart by such a gap alone."""
    first = next((k for k, x in enumerate(lines) if x), None)
    if first is None:
        return None  # a label without an answer (some scans print all labels first)
    rest = [x for x in lines[first + 1 :] if x]
    if any({w for w in re.findall(r"\w+", x.lower()) if w != "x"} == {"yes", "no"} for x in (lines[first], " ".join([lines[first], *rest[:1]]))):
        return None  # two boxes, and which one is ticked cannot be read
    if _NONE.match(lines[first]):
        if not any((m := _COUNTED.match(x)) and int(m[1]) == 1 for x in rest):
            return []
        lines = lines[first + 1 :]  # "No." was the head of the column of numbers
        first = next(k for k, x in enumerate(lines) if x)
    if _YES.fullmatch(lines[first]) and not rest:
        return [UNNAMED]
    lines = [_YES.sub("", lines[first], count=1) if _YES.match(lines[first]) else lines[first], *lines[first + 1 :]]
    joined: list[str] = []
    for line in lines:  # a number that stands alone goes with the words below it
        words = next((k for k in range(len(joined) - 1, -1, -1) if joined[k]), None)
        if line and not _ALONE.fullmatch(line) and words is not None and (m := _ALONE.fullmatch(joined[words])):
            joined[words:] = [f"{m[1]}. {line}"]  # also where the name begins with a number of its own
        else:
            joined.append(line)
    signs = [s for x in joined if x for s in (_COUNTED, _NAMED, _DASH) if s.match(x)]
    style = signs[0] if signs else None
    items: list[str] = []
    last, gap = 0, False
    for line in joined:
        if not line:
            gap = True
            continue
        if not items or _begins(line, style, last) or (style is None and gap):
            items.append(line)
            last = int(m[1]) if (m := re.match(r"\(?(\d{1,2}) ?[.)\-:]", line)) else last
        elif not gap:
            items[-1] += f" {line}"
        gap = False
    if len(items) > 1 and style and not style.match(items[0]) and items[0].endswith(":"):
        items = items[1:]  # "as listed below:"
    return items if style is not _COUNTED else [y for x in items for y in _on_one_line(x)]


def _on_one_line(item: str) -> list[str]:
    """Two entries printed on one line: only the very next number in the same writing begins one."""
    m = _COUNTED.match(item)
    if m and (nxt := re.search(rf"\s(?={re.escape(m[0].strip().replace(m[1], str(int(m[1]) + 1), 1))}(?:\s+\S|[A-Z]))", item[m.end() :])):
        at = m.end() + nxt.start()
        return [item[:at].strip(), *_on_one_line(item[at:].strip())]
    return [item]


_COMMON = frozenset(["attachment", "attached", "letter", "document", "copy", "with", "from", "page", "pages", "contractor", "company", "role", "submittal"])


def names_one(text: str) -> bool:
    """Something came with the letter: by its own list, or by the words the app always looked for. The list only adds to those words. One
    that says "none" takes away no more than the parts of the contract that the letter names, so a list read wrongly never silences them."""
    said = listed(text)
    return bool(said) or letter_reply_checks.names_attachment(text if said is None else _CONTRACT.sub(" ", " ".join(text.split())))


def _unmatched(said: list[str], held: list[str]) -> list[str]:
    """The listed papers that no held file fits: neither a number nor two words (or the only one) of the entry stand in a file's line. Two wrong
    files were counted as the two listed ones (audit of 28 Dec 2026). An entry with no word to compare is left out."""
    def signs(x: str) -> tuple[set[str], set[str]]:
        x = letter_reader.LETTER_NO.sub(" ", x)  # the number of the letter itself tells no paper
        bare = re.sub(r"^\W*\d{1,2}\s*[.)\-:]\s*", "", re.sub(r"\.(?:pdf|docx?|xlsx?|pptx?|zip)\b", " ", x.casefold())).replace("_", " ")
        return {re.sub(r"\W", "", n) for n in re.findall(r"[a-z0-9]*\d[\w\-/.]{3,}", bare)}, {w[:6] for w in re.findall(r"[^\W\d_]{4,}", bare) if w not in _COMMON}

    files = [signs(" ".join(x.split(" | ")[1:3])) for x in held]  # its name and title, not the id and the pages
    if not all(n or w for n, w in files):
        return []  # a file called "Attachment 1" fits any entry: nothing is said
    out = []
    for x in said:
        numbers_, words = signs(x)
        if x != UNNAMED and (numbers_ or words) and not any(numbers_ & n or len(words & w) >= min(2, len(words) or 9) for n, w in files):
            out.append(x)
    return out


def papers(text: str, held: list[str], shut: int = 0, copies: Sequence[str] = (), bundle: bool = False) -> Papers:
    """`text`: the letter's own pages; `held`: one line for each file held with it; `shut`: how many more files of it are held that could not be read
    or may not be given: counted, never named, for the warning is stored and others read it;
    `copies`: files that are this letter once more, which are no papers of its list; `bundle`: one of
    these is longer than the letter's own file, or that file is thick itself, so that the papers may stand in it."""
    said = listed(text)
    short = bool(said) and len(held) < len(said)
    if not (said or held or shut or copies):
        return Papers(said, "", "")
    parts = [f"{head}:\n" + "\n".join(f"- {x}" for x in lines) for head, lines in (("The letter lists", said or []), ("Held with it", held), ("The letter itself once more, or another letter with its number", copies)) if lines]
    more = f"{shut} more file{'' if shut == 1 else 's'} of this letter {'is' if shut == 1 else 'are'} held, but not read yet, not readable, or may not be given to the AI."
    told = "THE PAPERS THAT CAME WITH THIS LETTER\n" + "\n".join([*parts, *([more] if shut else [])])
    if said:
        told += ("\nCompare the two lists one by one. A listed paper that is not among those held may stand in the library under another name or another letter, or behind the letter in its own file: "
                 "look there first. When you do not find it, it is not held: name it under \"not_held\", and an answer that could turn on it is \"open\".")  # fmt: skip
    told += "\nOpen each held paper that an answer turns on."
    unlike = [] if short or not said else _unmatched(said, held)
    faults = [
        f"The letter lists {len(said)} attachment{'' if len(said) == 1 else 's'}, and the app holds {len(held) or 'no'} file{'' if len(held) == 1 else 's'} with it. {'They may stand behind the letter in its own file, or in a longer file of this letter.' if bundle else 'Look what is missing before you approve.'} Listed: {' / '.join(said)}" if short else "",
        f"As many files are held as the letter lists, but the app cannot tell that these are among them: {' / '.join(unlike)}. Compare the names." if unlike else "",
        f"{more} Read before you approve." if shut else "",
    ]
    return Papers(said, told, " ".join(x for x in faults if x))
