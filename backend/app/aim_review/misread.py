"""PAGE TEXT THAT MAY BE MISREAD (independent scorer, 8 Dec 2026: on scanned and picture-only pages the review quoted garbled
recogniser or text-layer output and blamed the contractor for it, although a correct picture reading of the same page was kept).

Code, no model, nothing sent, nothing logged. Three questions:
  * `odd_tokens(text)`: the words of a text that read like a machine's misreading - a letter O, o, I or l standing between
    digits ("5O0"), a number that starts with I, l, O or o ("l00"), a capital I inside a lower-case word ("VaIve"), and
    characters a recogniser emits for what it could not read (the replacement sign, control characters);
  * `disagrees(text, reading)`: the words of a text that the picture reading of the same page writes differently - not in the
    reading, but the reading holds it with look-alike letters swapped ("psl" against "psi");
  * `suspect(quote, reading)`: the words of a quote that make it look misread.
BOTH TESTS ARE USED ONLY ON A MACHINE-READ PAGE (a scan, or recognised text: `machine_read`): on a born-digital page the text is
the author's own typing, and a picture reading asked to "not repeat running text" is a description, not a copy, so a look-alike
match against it ("ISO" and "150") means nothing (reviewer A of #2232). A page is `machine_read` - its picture reading shown to
the AI reader FIRST and its text marked machine-read - only when it has a picture reading and its text is a scan's (the upload's
own mark, or the recogniser's text) or so short that the picture reading was asked as a full copy of the page.
"""

from __future__ import annotations

import re
import unicodedata

#: A letter a recogniser takes for a digit: standing between digits ("5O0", "1l5"); a number that starts with such letters
#: ("l00", "IOO1" after a tag's hyphen); a capital O or a run of them after a number's digits ("10O mm", "1OOO", "10Ohm"), never
#: after a letter (a formula such as "H2O" is the author's).
_DIGIT_LOOKALIKE = re.compile(
    r"\d[OoIl]+\d"
    r"|(?<![A-Za-z0-9])(?=[OIl0-9]{3})[OIl]+\d[OIl0-9]*(?![A-Za-z0-9])"
    r"|(?<![A-Za-z0-9])\d+O+"
)
#: A capital I inside a lower-case word ("VaIve"): a recogniser's l; never a Mc or Mac name ("McIntyre").
_CAPITAL_I = re.compile(r"(?:[abd-z]|(?<!\bM)(?<!\bMa)c)I[a-z]")
_WORD = re.compile(r"[^\s]+")
_EDGE = ".,;:()[]{}\"'"
#: The look-alike letters folded together before two words are compared ("5O0" and "500", "VaIve" and "Valve").
_FOLD = str.maketrans(
    {
        "O": "0",
        "o": "0",
        "I": "l",
        "1": "l",
        "|": "l",
        "i": "l",
        "S": "5",
        "s": "5",
        "B": "8",
        "Z": "2",
    }
)
#: A page's text shorter than this (`figure_pages.MIN_PAGE_CHARS`) had its picture reading asked as a full copy of the page.
COPY_BELOW = 20


def _words(text: str) -> list[str]:
    return [w.strip(_EDGE) for w in _WORD.findall(str(text or "")) if w.strip(_EDGE)]


def _odd_char(ch: str) -> bool:
    # a symbol font's private-use glyphs (check boxes of a Word form) are the author's own: never counted
    return ch == "\ufffd" or (unicodedata.category(ch) == "Cc" and ch not in "\n\r\t")


def odd_token(word: str) -> bool:
    """Does this one word read like a machine's misreading?"""
    return bool(
        _DIGIT_LOOKALIKE.search(word)
        or _CAPITAL_I.search(word)
        or any(_odd_char(c) for c in word)
    )


def odd_tokens(text: str) -> list[str]:
    """The words of `text` that read like a machine's misreading (see the module note), in order."""
    return [w for w in _words(text) if odd_token(w)]


def disagrees(text: str, reading: str) -> list[str]:
    """The words of `text` (3 characters or more) that the reading does not hold but writes with look-alike letters swapped
    ("psl" and "psi", "5O0" and "500"; case ignored). [] when there is no reading."""
    if not str(reading or "").strip():
        return []
    held = {w.lower() for w in _words(reading)}
    folded = {w.translate(_FOLD).lower() for w in _words(reading)}
    out = []
    for w in _words(text):
        if len(w) < 3 or w.lower() in held:
            continue
        if w.translate(_FOLD).lower() in folded:
            out.append(w)
    return out


def machine_read(text: str, reading: str, recognised: bool) -> bool:
    """Is this page's text to be shown as machine-read (after its picture reading)? Only a page WITH a picture reading and some
    text: its text is a scan's (`recognised`), or shorter than `COPY_BELOW` (the reading was asked as a full copy). Never decided
    from the words themselves: a born-digital page with a describing reading is given exactly as before."""
    if not str(reading or "").strip() or not str(text or "").strip():
        return False
    return bool(recognised) or len(str(text).strip()) < COPY_BELOW


def suspect(quote: str, reading: str = "") -> list[str]:
    """The words of a quote that make it look misread: its odd words, and the words the page's picture reading writes otherwise.
    [] when none does (the quote is then the page's text as it stands)."""
    return list(dict.fromkeys([*odd_tokens(quote), *disagrees(quote, reading)]))
