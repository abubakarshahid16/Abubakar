"""A Recommendation's ask as advice (`aim_review_card.card`): "shall" outside every quotation becomes "should". Moved out of
`aim_review_card` (its size bar) unchanged; `aim_review_card` re-exports `as_advice` and `_quoted_spans`."""

from __future__ import annotations

import re

#: The word of an obligation, outside quotation marks (a quote of the paper or a book keeps its own words).
_SHALL = re.compile(r"\b(S|s)hall\b")
#: The typographic quotation marks, by code point: double and single curly, low double, double and single angle, prime marks.
_LDQ, _RDQ, _LSQ, _RSQ, _LOW = (
    chr(0x201C),
    chr(0x201D),
    chr(0x2018),
    chr(0x2019),
    chr(0x201E),
)
_LAQ, _RAQ, _LSAQ, _RSAQ, _PRIMES = (
    chr(0xAB),
    chr(0xBB),
    chr(0x2039),
    chr(0x203A),
    chr(0x2032) + chr(0x2033),
)
#: Every quotation form: its opening mark and the marks that may close it (straight double and single, curly double and single,
#: low double closed by a curly one, double and single angle).
_CLOSES = {
    '"': '"',
    "'": "'",
    _LDQ: _RDQ,
    _LSQ: _RSQ,
    _LOW: _LDQ + _RDQ,
    _LAQ: _RAQ,
    _LSAQ: _RSAQ,
}
_STRAY_CLOSERS = _RDQ + _RSQ + _RAQ + _RSAQ
#: An apostrophe inside a word ("contractor's", the same with a curly one) is no quotation mark.
_APOSTROPHE = re.compile(r"(?<=[A-Za-z])['" + _RSQ + r"](?=[A-Za-z])")
#: An inch or foot mark after a figure (2", 3') makes the pairing of quotation marks unreliable.
_MEASURE_MARK = re.compile(r"\d\s?[\"'" + _PRIMES + "]")


def _quoted_spans(text: str) -> list[tuple[int, int]] | None:
    """The [start, end) of every quoted span, or None when the marks do not pair (then nothing may be rewritten)."""
    if _MEASURE_MARK.search(text):
        return None
    plain = _APOSTROPHE.sub("a", text)  # same length: positions stay
    spans, i = [], 0
    while i < len(plain):
        ch = plain[i]
        if ch in _STRAY_CLOSERS:
            return None  # a closing mark with no opening one
        if ch in _CLOSES:
            end = next(
                (j for j in range(i + 1, len(plain)) if plain[j] in _CLOSES[ch]), None
            )
            if end is None:
                return None  # an opening mark that never closes
            spans.append((i, end + 1))
            i = end + 1
            continue
        i += 1
    return spans


def as_advice(text: str) -> str:
    """A Recommendation's ask is advice: "shall" OUTSIDE every quotation becomes "should" (no held rule book requires it). A quote
    keeps its own words; when the quotation marks do not pair (or an inch or foot mark is present), nothing is rewritten."""
    text = text or ""
    spans = _quoted_spans(text)
    if spans is None:
        return text
    out, at = [], 0
    for start, end in [*spans, (len(text), len(text))]:
        out += [
            _SHALL.sub(lambda m: m.group(1) + "hould", text[at:start]),
            text[start:end],
        ]
        at = end
    return "".join(out)
