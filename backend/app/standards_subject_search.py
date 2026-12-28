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

#: One line, one thing (second reader, 28 Dec 2026): the forms of a line stand for each other in every project. A part, a wider subject or a thing used
#: beside it is no equal word: a hoist is no crane, "sound practice" is no noise, a pneumatic pressure test is no hydrotest.
_EQUAL = (
    ("painting", "paint", "coating"),
    ("hydrotest", "hydrotesting", "hydrostatic test", "hydrostatic testing"),
    ("earthing", "grounding"),
    ("lighting", "illumination"),
    ("firefighting", "fire fighting"),
    ("hvac", "heating ventilation and air conditioning", "heating ventilating and air conditioning"),
    ("ndt", "nde", "nondestructive testing", "non destructive testing", "nondestructive examination", "non destructive examination"),
    ("h2s", "hydrogen sulfide", "hydrogen sulphide"),
    ("psv", "pressure safety valve", "relief valve"),
    ("escape", "egress"),
    ("bolting", "bolt"),
    ("lubrication", "lube"),
    ("sulphur", "sulfur"),
    ("aluminium", "aluminum"),
    ("colour", "color"),
    ("galvanising", "galvanizing"),
    ("sewer", "sewage", "sewerage"),
    ("scaffolding", "scaffold"),
    ("genset", "generator set", "generating set"),
    ("ups", "uninterruptible power supply"),
    ("cctv", "closed circuit television"),
    ("spares", "spare parts"),
)
_WORD = re.compile(r"[a-z0-9]+")
#: A word as short as this is looked for as a whole word only: "ups" is not in "upstream".
_SHORT = 4
#: In the text only a short name is asked for whole; any other short word keeps its endings ("weld" finds "welds" and "welding").
_SHORT_NAMES = frozenset({"ups", "ndt", "nde", "h2s", "psv", "hvac", "cctv"})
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


class Unit(NamedTuple):
    typed: str  #: the word or the known term, as typed
    others: tuple[str, ...] = ()  #: its equal forms


def _units(q: str) -> list[Unit]:
    """The typed words, a term of `_EQUAL` as one ("relief valves", "non-destructive testing"), less the filler words."""
    words, out, at = _WORD.findall(q.casefold()), [], 0
    forms = sorted(((form.split(), line) for line in _EQUAL for form in line), key=lambda f: -len(f[0]))
    while at < len(words):
        for form, line in forms:
            here = words[at : at + len(form)]
            if here == form or here == [*form[:-1], form[-1] + "s"]:
                own = " ".join(form)
                out.append(Unit(own, tuple(o for o in line if o != own)))
                at += len(form)
                break
        else:
            if words[at] not in word_search._FILLER:
                out.append(Unit(word_search._word(words[at]).same))
            at += 1
    return list(dict.fromkeys(out))


def _printed(form: str) -> str:
    """The form as the text index is asked for it: a short name whole, other words with any ending, a term with a space or a hyphen."""
    end = "" if form in _SHORT_NAMES else "*"
    return " OR ".join(f'"{one}"{end}' for one in dict.fromkeys((form, form.replace(" ", "-", 1))))


def _in_name(form: str, row: dict) -> bool:
    least = word_search._WHOLE if len(form) <= _SHORT or " " in form else word_search._START
    return any(word_search._level(word_search._word(form), str(row.get(c) or "")) >= least for c in ("title", "name", "number"))


def _in_text(conn, units: list[tuple[str, ...]], ids: frozenset[str]) -> dict[str, float]:
    """{document id: the share of its passages that have every unit, in any of its forms}, of the caller's papers only."""
    asked = "{text section} : (" + " AND ".join("(" + " OR ".join(_printed(form) for form in forms) + ")" for forms in units) + ")"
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


def _own_words(rows: list[dict], units: list[Unit]) -> dict[str, float]:
    """{document id: how telling the asked words in its own title or number are}: "painting" stands in few titles, "equipment" in many."""
    has = {r["document_id"]: [any(_in_name(form, r) for form in (u.typed, *u.others)) for u in units] for r in rows}
    telling = [math.log((len(rows) + 1) / (1 + sum(h[i] for h in has.values()))) / math.log(len(rows) + 2) for i in range(len(units))]
    return {d: sum(t for t, there in zip(telling, h, strict=True) if there) for d, h in has.items() if any(h)}


def _named_once(pairs: list[tuple[str, str]]) -> tuple[tuple[str, str], ...]:
    """The equal words to show: another spelling of the typed word, or of one named already, is not said."""
    out: list[tuple[str, str]] = []
    for typed, other in pairs:
        letters = other.replace(" ", "")
        if not any(letters.startswith(said) or said.startswith(letters) for said in (typed.replace(" ", ""), *(o.replace(" ", "") for _t, o in out))):
            out.append((typed, other))
    return tuple(out)


def search(conn, rows: list[dict], q: str, kind_words: dict[str, str], about: dict[str, str]) -> Answer:
    found = word_search.rank(conn, rows, q, kind_words, about)
    units = _units(q)
    known = {form for line in _EQUAL for form in line}
    if not units or any(any(c.isdigit() for c in u.typed) and u.typed not in known for u in units):  # a number or a tag
        return Answer(found.scores, found.partial, found.read_as, ())
    by_name = word_search.rank(conn, rows, q, kind_words)
    named = {} if by_name.partial else dict(by_name.scores)
    scores, partial, used = dict(found.scores), found.partial, []
    rows_by = {r["document_id"]: r for r in rows}
    for i, unit in enumerate(units):
        for other in unit.others:
            again = word_search.rank(conn, rows, " ".join(other if n == i else u.typed for n, u in enumerate(units)), kind_words)
            # the word search also gives a paper whose name merely has the letters ("nde" in "ended")
            better = {d: s for d, s in again.scores.items() if s > 0 and (len(other) > _SHORT or _in_name(other, rows_by[d]))}
            if again.partial or again.read_as or not better:
                continue
            used.append((unit.typed, other))
            if partial:
                scores, partial = {}, False
            for d, s in better.items():
                named[d] = max(named.get(d, 0), s * _OTHER_WORD)
                scores[d] = max(scores.get(d, 0), s * _OTHER_WORD)
    ids = frozenset(r["document_id"] for r in rows)
    share = {} if found.read_as else _in_text(conn, [(u.typed, *u.others) for u in units], ids)
    own = _own_words(rows, units) if share else {}
    drawing = {r["document_id"] for r in rows if r.get("button") == "drawing"}
    speaks = {d: own.get(d, 0) + 4 * s * (0.3 if d in drawing else 1) for d, s in share.items() if s >= (_SHARE_NAMED if d in own else _SHARE)}
    by_text = sorted(speaks, key=lambda d: -speaks[d])[:_BY_TEXT]
    if by_text and partial:
        scores, partial = {}, False
    short = [u for u in units if len(u.typed) <= _SHORT and u.others]
    if short:  # "ups" stands at the start of "upstream" for the word search: such a paper is on another subject
        for d in [d for d in scores if d not in speaks and not all(any(_in_name(f, rows_by[d]) for f in (u.typed, *u.others))
                  or word_search._about_has(u.typed, word_search._about_words(about.get(d) or "")) for u in short)]:  # fmt: skip
            del scores[d]
    for i, unit in enumerate(units):
        for other in unit.others:  # named on the page also when only the text has it
            if by_text and (unit.typed, other) not in used and _in_text(conn, [(other,) if n == i else (u.typed, *u.others) for n, u in enumerate(units)], frozenset(by_text)):
                used.append((unit.typed, other))
    order = {d: _NAMED + s if d in named else s / 20 + speaks.get(d, 0) for d, s in scores.items()}
    for d in by_text:
        order.setdefault(d, speaks[d])
    return Answer(order, partial, found.read_as, _named_once(used))
