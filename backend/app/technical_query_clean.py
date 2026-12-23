"""THE LAST STEP BEFORE A QUERY REPLY IS WRITTEN INTO A FILE OR AN E-MAIL (owner, 23 Dec 2026: a reply that goes to a company must read as
a senior engineer wrote it: no name of an AI program, no Markdown sign, no yellow where no check stands, no white words).

ONE HOME, used by every output (`technical_query_docx`: the letter; `technical_query_return`: the contractor's Word and PDF form and the
e-mail's body; `tq_word_copy`: the Word copy of a PDF form), so replies stored long ago are cleaned too. The stored text never changes.
  * `inline`: a whole LINE of the reply at once, as formatted runs. Bold that opens in one sentence and closes in the next was read sentence
    by sentence before, so both signs stayed on the page. A sign with no partner goes; every word stays. A sign that is data stays:
    "2*3", "2 * 3", "TAG_1", a blank "____" to fill in, a footnote star inside quotation marks.
  * `without_names`: words that only say which AI wrote the reply ("Written by ...", "AI draft:") go. A sentence is never rewritten.
  * `names_left` and `refuse_*`: the check on a finished APPROVED file, every part of it. A name in the contractor's own form, mails or
    papers (a person called Claude) is theirs and never stops a file; a name left in OUR words does, with a plain sentence.
Plain text work on this computer: no network, no AI, nothing logged.
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from collections import Counter
from collections.abc import Iterable
from typing import Any, NamedTuple


class NameLeft(ValueError):
    """An approved file is not made: the reply's own words still name an AI program. The message is shown on screen."""


class Run(NamedTuple):
    text: str
    bold: bool = False
    italic: bool = False
    mono: bool = False
    tag: Any = None  # what the caller gave with the piece of the line (its place, its check mark)


# ------------------------------------------------------------------------------------------------------------ the names

_MODEL = (r"(?:(?:claude|anthropic|chatgpt|qwen|ollama)[\w.:-]{0,40}|gpt-?\d[\w.-]{0,20}|sonnet|opus|haiku)"
          r"(?:[ \t](?:sonnet|opus|haiku|code|ai|app|api|v?\d[\d.]{0,5}(?![\w%]))){0,4}")  # fmt: skip
_BRACKET = r"(?:[ \t]?\([^()\n]{0,80}\))?(?:[ \t]through[ \t]the[ \t]claude[ \t](?:app|api))?"
_WHO = rf"(?:(?:the|an?)[ \t])?(?:{_MODEL}|(?:ai|artificial intelligence|language[ \t]model)(?:[ \t](?:model|assistant|tool))?(?:[ \t]on[ \t]this[ \t]computer)?){_BRACKET}"
#: A whole sentence, a bracket or a line's tail that only says who wrote the reply.
_WRITTEN_BY = re.compile(
    r"(?P<open>^[ \t]{0,8}|(?<=[.!?])[ \t]{1,3}|[ \t]{0,2}[(\[][ \t]{0,2}|[ \t]{1,2}[-\u2013\u2014|][ \t]{1,2})(?:team note:[ \t]{0,3})?"
    r"(?:(?:(?:this|the)[ \t])?(?:reply|draft|answer|response|letter|text)[ \t](?:was|is|has been)[ \t])?"
    r"(?:draft|drafted|written|generated|prepared|produced|created|answered|replied|reply|answer|response)"
    rf"[ \t](?:by|with|using)[ \t]{_WHO}[ \t]{{0,3}}(?:[-\u2013\u2014][ \t]an engineer checks[^.\n]{{0,60}})?(?P<close>[)\]]|[.!]|$)", re.IGNORECASE)  # fmt: skip
#: A label in front of the line: "Claude Sonnet 4.5:", "Claude replied:", "AI draft, to be checked -".
_FRONT = re.compile(
    rf"^[ \t]{{0,8}}(?:{_MODEL}{_BRACKET}(?:[ \t](?:replied|reply|answer|answered|response|draft|wrote))?[ \t]{{0,3}}(?::|$)"
    r"|ai[ \t-](?:draft|generated|written)(?:[ \t](?:reply|answer|response|text))?(?:,?[ \t]to be checked(?:[ \t]by an engineer)?)?[ \t]{0,3}(?:[:.\u2013\u2014-](?!\w)|$))"
    r"[ \t]{0,3}", re.IGNORECASE)  # fmt: skip
_ACCORDING = re.compile(rf"(?:,[ \t])?\b(?:according to|as (?:stated|noted|advised|confirmed) by)[ \t](?:the[ \t])?{_MODEL}{_BRACKET}(?:,[ \t]?|(?=[ \t]{{0,2}}[.;]))", re.IGNORECASE)
#: What may not be in an approved file: a program's name, with the word after it ("Claude Martin" is a person when the mail says so).
_NAME = re.compile(
    r"(?<![A-Za-z])(?:(?:(?i:claude|anthropic|chatgpt|qwen|ollama)[\w.:-]{0,40}|(?i:gpt)-?\d[\w.-]{0,20}|(?:Sonnet|SONNET|Opus|OPUS|Haiku|HAIKU)(?!\w))(?:[ \t][\w.]{1,30})?"
    r"|(?i:ai[ \t-](?:draft|generated|written))(?!\w)|(?i:(?:written|drafted|generated|answered|replied) by (?:an? |the )?ai)(?!\w))")  # fmt: skip


def names_left(text: str) -> list[str]:
    """The names of AI programs, and the words "written by an AI", in a text."""
    return [" ".join(m.group(0).split()).rstrip(".,:;-") for m in _NAME.finditer(text)]


def _name_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    for pattern in (_FRONT, _WRITTEN_BY, _ACCORDING):
        for m in pattern.finditer(text):
            start, end = m.span()
            if pattern is _WRITTEN_BY:
                bracket = m.group("open").strip() in ("(", "[")
                if bracket != (m.group("close") in (")", "]")):
                    continue  # half a bracket: the words are part of something longer
            spans.append((start, end))
    return spans


#: The app's own lines about a reply (a search that stopped, a point to check) name the program that did the step: said without its name.
_OUR_LINES = (
    (re.compile(r"\bThe Claude app stopped looking\b"), "The look"),
    (re.compile(rf"\b(?:the[ \t])?{_MODEL}{_BRACKET}", re.IGNORECASE), "the app"),
)


def our_line(text: str) -> str:
    """A line the APP wrote (never the reply's words, never a quotation) without a program's name."""
    for pattern, words in _OUR_LINES:
        text = pattern.sub(lambda m, w=words: w[0].upper() + w[1:] if not m.string[: m.start()].strip() or m.string[: m.start()].rstrip().endswith(".") else w, text)
    return text


# ------------------------------------------------------------------------------------------------------------ the Markdown signs

_SIGN = re.compile(r"\\(?=[*_`#])[*_`#]|\*+|_+|`+|#{2,}")
#: A source mark no earlier step read ("[S12]", '[S12 "words"]', one left open): the mark goes, the words it quotes stay, in quotation marks.
_SOURCE = re.compile(r"[ \t]?\[[ \t]{0,3}S\d{1,3}(?!\w)([^\[\]\n]{0,600})\]|[ \t]?\[S\d{1,3}(?!\w)([ \t,:]{0,4}[\"\u201c][^\[\]\n]{0,600})$")
_IN_SOURCE = re.compile(r"[\"\u201c](.{3,})", re.DOTALL)
HEADING = re.compile(r"[ \t]{0,3}(?:#{1,6}[ \t]|#{2,6}(?=[^\s#\d]))")


def _source_words(m: re.Match) -> str:
    q = _IN_SOURCE.search(m.group(1) or m.group(2) or "")
    words = q.group(1).strip(" \t\"\u201c\u201d") if q else ""
    return f" \u201c{words}\u201d" if words else ""


def _quoted(text: str) -> bytearray:
    """1 at every character inside a pair of quotation marks."""
    out, curly, straight = bytearray(len(text)), None, None
    for i, c in enumerate(text):
        if c == "\u201c":
            curly = i
        elif c == "\u201d" and curly is not None:
            out[curly : i + 1] = b"\x01" * (i + 1 - curly)
            curly = None
        elif c == '"':
            if straight is None:
                straight = i
            else:
                out[straight : i + 1] = b"\x01" * (i + 1 - straight)
                straight = None
    return out


#: What stands behind "**" when it raises to a power ("r**2", "10**-6", "(D/2)**n").
_EXPONENT = re.compile(r"[-+]?(?:\d{1,4}(?:\.\d{1,4})?|[A-Za-z]|\()(?!\w|\*\*)|\(")


def _times(text: str, a: int, b: int) -> bool:
    """A star that multiplies: what stands on both sides is an operand (a figure, a one-letter or capital symbol, a bracket), or the line has "="."""
    before, after = text[max(0, a - 40) : a].split(), text[b : b + 40].split()
    if not before or not after or not re.search(r"[\w)\]%]$", before[-1]) or not re.match(r"[-+.]?[\w(\[]", after[0]):
        return False
    if text[b].isspace() and not text[a - 1].isspace():
        return False  # "5* applies": a footnote star
    return "=" in text or any(len(w) == 1 or any(c.isdigit() or c in "()[]%" for c in w) or w.isupper() for w in (before[-1], after[0]))


def inline(pieces: Iterable[tuple[str, Any]], *, bold: bool = False, own: bool = True) -> list[Run]:
    """One line of text, given in pieces (text, tag), as runs with the Markdown signs read or taken away. `own` False: the contractor's
    words: a sign with no partner stays as they wrote it (a footnote star), and no name is taken out."""
    given = [(_SOURCE.sub(_source_words, str(t or "")) if own else str(t or ""), tag) for t, tag in pieces]
    text = "".join(t for t, _tag in given)
    n = len(text)
    chars: list[str] = list(text)
    gone, strong, slant, mono = bytearray(n), bytearray(n), bytearray(n), bytearray(n)
    signs = list(_SIGN.finditer(text))

    def drop(a: int, b: int) -> None:
        gone[a:b] = b"\x01" * (b - a)
        if a and text[a - 1].isspace() and (b == n or text[b].isspace()):
            gone[a - 1] = 1

    ticks = [m for m in signs if text[m.start()] == "`"]
    for first, last in zip(ticks[::2], ticks[1::2], strict=False):
        mono[first.end() : last.start()] = b"\x01" * (last.start() - first.end())
        gone[first.start() : first.end()] = b"\x01" * (first.end() - first.start())
        gone[last.start() : last.end()] = b"\x01" * (last.end() - last.start())
    if len(ticks) % 2:
        a, b = ticks[-1].span()
        if b - a == 1 and a > 0 and b < n and text[a - 1].isalnum() and text[b].isalnum():
            chars[a] = "\u2019"  # written for an apostrophe
        else:
            drop(a, b)

    quoted = _quoted(text)

    def lone(a: int, b: int) -> None:
        between = a > 0 and b < n
        if not own or quoted[a] or (between and text[a - 1].isalnum() and text[b].isalnum()) \
                or (between and (_times(text, a, b) or re.fullmatch(r"\w[ \t]\*[ \t]\w", text[max(0, a - 2) : b + 2]))):
            return
        drop(a, b)

    opened: dict[str, tuple[int, int] | None] = {"**": None, "*": None, "__": None, "_": None}

    def close(kind: str, a: int, b: int) -> None:
        start, end = opened[kind]
        (strong if len(kind) == 2 else slant)[end:a] = b"\x01" * (a - end)
        gone[start:end] = b"\x01" * (end - start)
        gone[a:b] = b"\x01" * (b - a)
        opened[kind] = None

    left = sum(m.group(0) == "**" for m in signs)
    for m in signs:
        a, b = m.span()
        left -= m.group(0) == "**"
        sign, before, after = m.group(0), text[a - 1 : a] if a else "", text[b : b + 1]
        if mono[a] or sign[0] == "`":
            continue
        if sign[0] == "\\":
            gone[a] = 1
        elif sign[0] == "#":
            if own and not quoted[a]:
                gone[a:b] = b"\x01" * (b - a)
                if after.isspace():
                    gone[b] = 1
        elif sign[0] == "_":
            if len(sign) > 2:
                continue  # a blank to fill in
            word = after.isalnum() or after == "_"
            if opened[sign] and not before.isspace() and not word:
                close(sign, a, b)
            elif not before.isalnum() and after and not after.isspace():
                if opened[sign] and sign == "__":
                    drop(*opened[sign])
                opened[sign] = (a, b)
            elif sign == "__" and not (before.isalnum() and after.isalnum()):
                drop(a, b)
        elif len(sign) > 3:
            drop(a, b)
        else:
            if len(sign) >= 2:
                power = len(sign) == 2 and re.search(r"[\w)\]]$", before)
                if opened["**"] and power and left % 2 and _EXPONENT.match(text[b : b + 12].replace("**", " ")):
                    continue  # a power inside bold words: a sign that closes them is still to come
                if opened["**"]:
                    close("**", a, b)
                elif len(sign) == 2 and ((power and _EXPONENT.match(text, b)) or (before.isspace() and after.isspace() and _times(text, a, b))):
                    continue
                elif (not after or after.isspace()) and before and not before.isspace():
                    drop(a, b)
                else:
                    opened["**"] = (a, b)
            if len(sign) != 2:
                if opened["*"] and before and not before.isspace() and not after.isalnum():
                    close("*", a, b)
                elif after and not after.isspace() and (not before.isalnum() or len(sign) == 3):
                    if opened["*"]:
                        lone(*opened["*"])
                    opened["*"] = (a, b)
                elif len(sign) == 1:
                    lone(a, b)
    if opened["**"]:
        drop(*opened["**"])
    if opened["__"]:
        drop(*opened["__"])
    if opened["*"] and not gone[opened["*"][0]]:
        lone(*opened["*"])

    out: list[list[Any]] = []
    i = 0
    for piece, tag in given:
        for _c in piece:
            if not gone[i]:
                look = (bold or bool(strong[i]), bool(slant[i]), bool(mono[i]), tag)
                if out and out[-1][1] == look:
                    out[-1][0].append(chars[i])
                else:
                    out.append([[chars[i]], look])
            i += 1
    runs = [Run("".join(c), *look) for c, look in out]
    return without_names(runs) if own else runs


def without_names(runs: list[Run]) -> list[Run]:
    """The runs with the words that only name the AI that wrote them taken away; a sentence they stood in front of starts with a capital."""
    text = "".join(r.text for r in runs)
    spans = _name_spans(text)
    if not spans:
        return runs
    gone = bytearray(len(text))
    for a, b in spans:
        gone[a:b] = b"\x01" * (b - a)
    chars = list(text)
    for a, b in spans:
        if not text[:a].strip() or all(gone[i] for i in range(a)):
            i = next((i for i in range(b, len(text)) if not gone[i] and not text[i].isspace()), None)
            if i is not None:
                chars[i] = chars[i].upper()
    out, i = [], 0
    for r in runs:
        kept = "".join(chars[k] for k in range(i, i + len(r.text)) if not gone[k])
        i += len(r.text)
        if kept:
            out.append(r._replace(text=kept))
    if out and not out[0].text.strip():
        out = out[1:]
    return out if "".join(r.text for r in out).strip() else []


# ------------------------------------------------------------------------------------------------------------ the check on a finished file

def known_words(query: dict[str, Any], *more: Any) -> str:
    """The contractor's own words and the papers' own quotations of a query: a name in them is a person's or a product's, not ours."""
    parts: list[Any] = [query.get(k) for k in ("subject", "title_short", "contractor_name", "extracted_question_main", "confirmed_question",
                                                "edited_question", "proposed_question")]
    for m in query.get("messages") or []:
        parts += [m.get(k) for k in ("subject", "body", "from_address")]
        parts += [a.get("filename") for a in m.get("attachments") or []]
    for a in query.get("attachment_context") or []:
        parts += [a.get("filename"), a.get("text")]
    for e in query.get("evidence") or []:
        parts += [e.get("exact_quote"), e.get("source_name")]
    return "\n".join(str(x) for x in [*parts, *more] if x)


def refuse_words(text: str, known: str = "") -> None:
    """NameLeft when a text of ours names an AI program and the contractor's own words do not hold that name."""
    theirs = " ".join(known.split()).casefold()
    for name in names_left(text):
        if name.casefold() not in theirs:
            raise NameLeft(f"The file was not made: the reply still names an AI program (\u201c{name}\u201d). Take that name out of the reply, approve it again, then make the file.")


_BREAK = re.compile(r"</w:(?:p|tc)>|<w:br\s{0,3}/>|<w:tab\s{0,3}/>")
_TAG = re.compile(r"<[^<>]*>")
_VALUE = re.compile(r"=\"([^\"<>]{3,2000})\"")


def part_text(xml: str) -> str:
    """The words of one part of a Word file: its text (a word cut over several runs read whole) and the values in its tags."""
    values = "\n".join(v for v in _VALUE.findall(xml) if "://" not in v)
    return html.unescape(f"{_TAG.sub('', _BREAK.sub(chr(10), xml))}\n{values}")


def _bare(text: str) -> Counter:
    return Counter(n.split(" ")[0].casefold() for n in names_left(text))


def refuse_docx(data: bytes, known: str = "", *, form: bytes | None = None, ours: str = "") -> None:
    """Every XML part of a finished Word file. `form`: the contractor's file it was made from: only what stands there MORE often than in the
    form is ours, and `ours` (the reply's words, already checked) may hold it."""
    with zipfile.ZipFile(io.BytesIO(data)) as made:
        before: dict[str, bytes] = {}
        if form is not None:
            with zipfile.ZipFile(io.BytesIO(form)) as src:
                before = {n: src.read(n) for n in src.namelist() if n.endswith((".xml", ".rels"))}
        for name in made.namelist():
            if not name.endswith((".xml", ".rels")):
                continue
            raw = made.read(name)
            if raw == before.get(name):
                continue
            text = part_text(raw.decode("utf-8", "replace"))
            if form is None:
                refuse_words(text, known)
            elif more := _bare(text) - _bare(part_text(before.get(name, b"").decode("utf-8", "replace"))) - _bare(ours):
                refuse_words(next(iter(more)))
