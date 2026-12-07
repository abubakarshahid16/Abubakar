"""PAGE TEXT THAT MAY BE MISREAD (independent scorer, 8 Dec 2026: on scanned and picture-only pages the review quoted garbled
recogniser or text-layer output and blamed the contractor for it, although a correct picture reading of the same page was kept).

Code, no model, nothing sent, nothing logged. Three questions:
  * `odd_tokens(text)`: the words of a text that read like a machine's misreading - a letter O, o, I or l standing between
    digits ("5O0"), a number that starts with I, l, O or o ("l00"), a capital I inside a lower-case word ("VaIve"), and
    characters a printed page does not hold (the replacement sign, control and private-use characters);
  * `disagrees(text, reading)`: the words of a text that the picture reading of the same page writes differently - not in the
    reading, but the reading holds it with look-alike letters swapped ("psl" against "psi");
  * `suspect(quote, page_text, reading, source)`: is a quote code found on a page's text only machine-read text that looks
    misread? Then the line keeps its words and label and its code note carries `fail_words.MISREAD_FLAG` (a label, never a block).
A page is `machine_read` (its text shown to the AI reader AFTER its picture reading and marked as machine-read) when it has a
picture reading and its text is the recogniser's, or reads as misread by the two tests above.
"""

from __future__ import annotations

import re
import unicodedata

#: A letter a recogniser takes for a digit, standing between digits ("5O0", "1l5"), or a number that starts with one ("l00").
_DIGIT_LOOKALIKE = re.compile(r"\d[OoIl]+\d|(?<![A-Za-z0-9])[OoIl]\d{2,}(?![A-Za-z])")
#: A capital I inside a lower-case word ("VaIve"): a recogniser's l.
_CAPITAL_I = re.compile(r"[a-z]I[a-z]")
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
#: A page counts as machine-read when at least this many of its words read as misread.
PAGE_ODD = 2


def _words(text: str) -> list[str]:
    return [w.strip(_EDGE) for w in _WORD.findall(str(text or "")) if w.strip(_EDGE)]


def _odd_char(ch: str) -> bool:
    if ch == "�":
        return True
    cat = unicodedata.category(ch)
    return cat in ("Co", "Cn", "Cs") or (cat == "Cc" and ch not in "\n\r\t")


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
    """Is this page's text to be shown as machine-read (after its picture reading)? Only a page WITH a picture reading: its text
    is the recogniser's, or `PAGE_ODD` or more of its words read as misread or are written otherwise by the reading."""
    if not str(reading or "").strip() or not str(text or "").strip():
        return False
    if recognised:
        return True
    return len(set(odd_tokens(text)) | set(disagrees(text, reading))) >= PAGE_ODD


def suspect(quote: str, reading: str = "") -> list[str]:
    """The words of a quote that make it look misread: its odd words, and the words the page's picture reading writes otherwise.
    [] when none does (the quote is then the page's text as it stands)."""
    return list(dict.fromkeys([*odd_tokens(quote), *disagrees(quote, reading)]))
