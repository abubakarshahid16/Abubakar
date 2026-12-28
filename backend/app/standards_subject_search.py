"""THE STANDARDS LIBRARY'S SEARCH, BY SUBJECT (walk through the live app, 28 Dec 2026). The word search (`document_register_search`) knows only a
standard's number, title and scope clause, so "painting of steel" missed the coating standards, and a clause that says "fire" here and "pump" far
below stood among the first for "fire pump". Two things are added, for ordinary words only (never beside a number or a tag):

  * EQUAL WORDS: engineers use two words for one thing ("painting", "coating"). The other word is looked for too, counts a little less, and the
    answer names it (`also`).
  * WHAT THE STANDARD SPEAKS OF: the share of its passages that have every word side by side in one passage. It finds standards whose title does not
    say it, and it orders those that only their scope clause found.

A standard whose own name has every word always stands first. Only the papers of the caller's own list are ever counted (CLAUDE.md rule 5). No model.
"""

from __future__ import annotations

import json
import math
import re
from typing import NamedTuple

from . import document_register_search as word_search
from . import fts_index

#: One line, one thing. A line is for words that stand for each other in any project; a part, a brand or a wider subject is no equal word.
_EQUAL = (
    ("painting", "paint", "coating"),
    ("hydrotest", "hydrotesting", "hydrostatic test", "pressure test"),
    ("earthing", "grounding"),
    ("lifting equipment", "lifting appliance", "crane", "hoist"),
    ("noise", "acoustic", "sound"),
    ("lighting", "illumination", "luminaire"),
    ("firefighting", "fire protection"),
    ("hvac", "air conditioning", "ventilation"),
    ("ndt", "nde", "nondestructive"),
    ("h2s", "hydrogen sulfide"),
    ("psv", "relief valve", "safety valve"),
    ("escape", "egress", "evacuation"),
    ("bolting", "bolt", "fastener"),
    ("lubrication", "lube"),
    ("sulphur", "sulfur"),
    ("aluminium", "aluminum"),
    ("colour", "color"),
    ("galvanising", "galvanizing"),
    ("sewer", "sewage", "wastewater"),
    ("scaffolding", "scaffold"),
    ("generator", "genset"),
    ("ups", "uninterruptible power supply"),
    ("cctv", "video surveillance"),
    ("spares", "spare parts"),
)
_LETTERS = re.compile(r"[a-z]+(?: [a-z]+)*")
#: A standard is found by its text alone from so many passages, and from such a share of them: one mention is no subject.
#: Fewer are enough when its own title has one of the words (a coating standard that speaks of steel).
_PASSAGES, _SHARE, _SHARE_NAMED = 3, 0.08, 0.03
#: Short papers (a drawing with five passages) would win every share: so many passages without the word are added to each.
_LEVEL = 25
_BY_TEXT = 40
_OTHER_WORD = 0.9
_NAMED = 1000


class Answer(NamedTuple):
    scores: dict[str, float]
    partial: bool
    read_as: tuple[tuple[str, str], ...]
    also: tuple[tuple[str, str], ...]  #: (word as typed, the equal word looked for too)


def _equal(q: str) -> list[tuple[str, tuple[str, ...]]]:
    """(the words as typed, their equal words) of the lines of `_EQUAL` that this search touches."""
    text = f" {' '.join(re.findall(r'[a-z0-9]+', q.casefold()))} "
    out = []
    for line in _EQUAL:
        typed = next((w for w in sorted(line, key=len, reverse=True) for form in (w, w + "s") if f" {form} " in text), None)
        if typed:
            out.append((typed, tuple(w for w in line if w != typed and typed not in w and w not in typed)))
    return [(typed, others) for typed, others in out if others]


def _in_text(conn, words: list[str], equal: dict[str, tuple[str, ...]], ids: frozenset[str]) -> dict[str, float]:
    """{document id: the share of its passages that have every word}, of the caller's papers only."""
    each = [" OR ".join(f'"{form}"*' for form in (w, *equal.get(w, ()))) for w in words]
    asked = "{text section} : (" + " AND ".join(f"({one})" for one in each) + ")"
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'chunks_fts'").fetchone():
        return {}  # no paper was ever read here
    hits: dict[str, int] = {}
    source, column = fts_index._source(conn)  # with each row's paper beside it the stored text of a match is never opened
    for (doc,) in conn.execute(f"SELECT {column} FROM {source} WHERE chunks_fts MATCH ?", (asked,)):
        if doc in ids:
            hits[doc] = hits.get(doc, 0) + 1
    held = dict(
        conn.execute("SELECT document_id, COUNT(*) FROM chunks WHERE document_id IN (SELECT value FROM json_each(?)) GROUP BY 1", (json.dumps(list(hits)),))
    )
    return {d: n / (held[d] + _LEVEL) for d, n in hits.items() if held.get(d) and n >= _PASSAGES}


def _own_words(rows: list[dict], words: list[str], equal: dict[str, tuple[str, ...]]) -> dict[str, float]:
    """{document id: how telling the asked words in its own title or number are}: "crane" stands in few titles, "equipment" in many."""
    forms = [[word_search._word(form) for form in (w, *equal.get(w, ()))] for w in words]
    has = {
        r["document_id"]: [any(word_search._level(f, str(r.get(c) or "")) >= word_search._START for f in one for c in ("title", "name")) for one in forms]
        for r in rows
    }
    telling = [math.log((len(rows) + 1) / (1 + sum(h[i] for h in has.values()))) / math.log(len(rows) + 2) for i in range(len(words))]
    return {d: sum(t for t, there in zip(telling, h, strict=True) if there) for d, h in has.items() if any(h)}


def search(conn, rows: list[dict], q: str, kind_words: dict[str, str], about: dict[str, str]) -> Answer:
    found = word_search.rank(conn, rows, q, kind_words, about)
    typed = [w.same for w in word_search.words_of(q)]
    if not typed or not all(_LETTERS.fullmatch(w) for w in typed) or any(str(q).strip().casefold() == str(r.get("number") or "").casefold() for r in rows):
        return Answer(found.scores, found.partial, found.read_as, ())
    said = " ".join(re.findall(r"[a-z0-9]+", q.casefold()))
    by_name = word_search.rank(conn, rows, q, kind_words)
    named = {} if by_name.partial else dict(by_name.scores)
    scores, partial, also = dict(found.scores), found.partial, []
    equal = _equal(q)
    for word, others in equal:
        for other in others:
            again = word_search.rank(conn, rows, re.sub(rf"\b{re.escape(word)}s?\b", other, said), kind_words)
            if again.partial or again.read_as or not again.scores:
                continue
            also.append((word, other))
            if partial:
                scores, partial = {}, False
            for d, s in again.scores.items():
                named[d] = max(named.get(d, 0), s * _OTHER_WORD)
                scores[d] = max(scores.get(d, 0), s * _OTHER_WORD)
    share = {} if found.read_as else _in_text(conn, typed, dict(equal), frozenset(r["document_id"] for r in rows))
    own = _own_words(rows, typed, dict(equal)) if share else {}
    drawing = {r["document_id"] for r in rows if r.get("button") == "drawing"}
    speaks = {d: own.get(d, 0) + 4 * s * (0.3 if d in drawing else 1) for d, s in share.items() if s >= (_SHARE_NAMED if d in own else _SHARE)}
    by_text = sorted(speaks, key=lambda d: -speaks[d])[:_BY_TEXT]
    if by_text and partial:
        scores, partial = {}, False
    order = {d: _NAMED + s if d in named else s / 20 + speaks.get(d, 0) for d, s in scores.items()}
    for d in by_text:
        order.setdefault(d, speaks[d])
    return Answer(order, partial, found.read_as, tuple(also))
