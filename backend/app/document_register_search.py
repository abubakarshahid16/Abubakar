"""THE FIND BOX OF THE DOCUMENTS PAGE, WITH ORDINARY WORDS (24 Dec 2026: "fire water pump datasheet" found nothing, though the library
holds six such papers: the box looked for the typed text as one piece).

Each word is looked for by itself, in any order, in what the register shows of a paper: its number, title, kind and file name, and its
equipment tags (recorded, or printed on the drawing). Best match first: `rank`.

  * "firewater" and "fire water", "data sheet" and "datasheet", "pump" and "pumps" are the same words; dashes and leading zeros
    in a number do not count ("TQ-46" is TQ-00046).
  * Every word must be found. When no paper has them all, the papers that miss exactly one are given and the answer says so (`partial`);
    a word with a digit in it (a number, a tag) is never the one that may be missing.

Pure over the rows it is given (the papers the reader may open); it only narrows them (CLAUDE.md rule 5). No model, no request.
"""

from __future__ import annotations

import itertools
import json
import re
import sqlite3
from functools import lru_cache
from typing import NamedTuple

_WORD = re.compile(r"[^\W_]+")
_PID = re.compile(r"\bp\s?&\s?id(s?)\b", re.IGNORECASE)
#: Words that say nothing about a paper; left out unless nothing else was typed.
_FILLER = frozenset(
    [
        "a",
        "about",
        "all",
        "an",
        "and",
        "any",
        "at",
        "by",
        "for",
        "from",
        "in",
        "is",
        "of",
        "on",
        "or",
        "the",
        "to",
        "with",
    ]
)
#: How much a place counts. What the paper IS counts most: a query about a datasheet is no datasheet.
_WEIGHT = {"kind": 5, "number": 5, "title": 4, "tags": 4, "name": 2}
_WHOLE, _START, _INSIDE = 3, 2, 1
_PHRASE = 6


class Word(NamedTuple):
    """One typed word: its letters and digits as typed, and in the form words are compared in (`_stem`)."""

    run: str
    stem: str


def _plain(text: str) -> str:
    return _PID.sub(r"pid\1", str(text or "")).casefold()


def _stem(word: str) -> str:
    if word.isdigit():
        return word.lstrip("0") or "0"
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    return (
        word[:-1]
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss")
        else word
    )


@lru_cache(maxsize=20000)
def _read(text: str) -> tuple[frozenset[str], str]:
    """(the words of a text and each two neighbours written as one, the text with nothing but its letters and digits)."""
    words = _WORD.findall(_plain(text))
    stems = [_stem(w) for w in words]
    return frozenset(stems) | {
        a + b for a, b in zip(words, stems[1:], strict=False)
    }, "".join(words)


def _level(word: Word, text: str) -> int:
    """How well a typed word is found in a text: as a whole word (or the whole text), as the start of one, inside one, or not (0).
    Three letters stand inside too many words ("fic" in "specification")."""
    words, run = _read(text)
    if word.stem in words or word.run == run:
        return _WHOLE
    if any(w.startswith(word.run) for w in words):
        return _START
    enough = len(word.run) >= (3 if _has_digit(word.run) else 4)
    return _INSIDE if enough and word.run in run else 0


def words_of(q: str) -> list[Word]:
    """The typed words, dashes left out ("2003-PDS" is one word: "2003pds"), less the filler words. "a" stays beside a number: it may
    be a part of it ("saes a 004")."""
    typed: dict[str, Word] = {}
    for piece in _plain(q).split():
        if parts := _WORD.findall(piece):
            run = "".join(parts)
            typed[run] = Word(run, "".join(parts[:-1]) + _stem(parts[-1]))
    number = any(_has_digit(w) for w in typed)
    kept = [
        w
        for run, w in typed.items()
        if run not in _FILLER or (number and len(run) == 1)
    ]
    return kept or list(typed.values())


def _has_digit(word: str) -> bool:
    return any(c.isdigit() for c in word)


def _tag_hits(conn, units: set[str]) -> dict[str, dict[str, int]]:
    """{unit: {document id: level}} from the tags printed on the drawings, of the file as it is held now."""
    out: dict[str, dict[str, int]] = {}
    for unit in units:
        if not (_has_digit(unit) and re.search(r"[a-z]", unit) and unit.isascii()):
            continue
        norm = unit.upper()
        hits: dict[str, int] = {}
        try:
            for doc, tag in conn.execute(
                "SELECT DISTINCT t.document_id, t.norm FROM drawing_tags t JOIN documents d ON d.id = t.document_id"
                " AND d.sha256 = t.file_sha256 WHERE t.norm = ? OR (? AND t.norm > ? AND t.norm < ?)",
                (norm, len(norm) >= 4, norm, norm + "~"),
            ):
                hits[doc] = max(hits.get(doc, 0), _WHOLE if tag == norm else _START)
        except sqlite3.OperationalError:
            return {}  # drawings were never read here: no table
        out[unit] = hits
    return out


def _recorded_tags(conn) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for doc, tags, kind in conn.execute(
        "SELECT document_id, equipment_tags, equipment_type FROM document_classification"
        " WHERE equipment_tags IS NOT NULL OR equipment_type IS NOT NULL"
    ):
        try:
            listed = json.loads(tags or "[]")
        except ValueError:
            listed = []
        out[doc] = [
            str(t) for t in (*(listed if isinstance(listed, list) else []), kind) if t
        ]
    return out


def rank(
    conn, rows: list[dict], q: str, kind_words: dict[str, str]
) -> tuple[dict[str, float], bool]:
    """({document id: how well it matches} for the papers found, whether they miss one of the words). `kind_words`: the words of each
    type button."""
    words = words_of(q)
    if not words:  # only marks such as "&" were typed: the text itself, as it stands
        raw = str(q or "").strip().casefold()
        return {
            r["document_id"]: 1.0
            for r in rows
            if any(
                raw in str(r.get(c) or "").casefold()
                for c in ("name", "number", "title")
            )
        }, False
    pairs = [Word(a.run + b.run, a.run + b.stem) for a, b in itertools.pairwise(words)]
    tag_hits = _tag_hits(conn, {w.run for w in (*words, *pairs)})
    recorded = _recorded_tags(conn)
    raw, run = str(q).strip().casefold(), "".join(w.run for w in words)
    full: dict[str, float] = {}
    nearly: dict[str, float] = {}
    for row in rows:
        doc = row["document_id"]
        places = [
            (
                _WEIGHT["kind"],
                f"{row.get('type_words') or ''} / {kind_words.get(row.get('button') or '', '')}",
            ),
            *(
                (_WEIGHT[c], str(row[c]))
                for c in ("number", "title", "name")
                if row.get(c)
            ),
            *((_WEIGHT["tags"], tag) for tag in recorded.get(doc, ())),
        ]

        def best(unit: Word, places=places, doc=doc) -> int:
            on_paper = max(weight * _level(unit, text) for weight, text in places)
            return max(
                on_paper, _WEIGHT["tags"] * tag_hits.get(unit.run, {}).get(doc, 0)
            )

        got = [best(w) for w in words]
        for i, pair in enumerate(pairs):  # "data sheet" typed, "datasheet" printed
            together = best(pair)
            if together >= _START * _WEIGHT["name"]:
                got[i], got[i + 1] = max(got[i], together), max(got[i + 1], together)
        missing = [w for w, g in zip(words, got, strict=True) if not g]
        score = float(sum(got))
        if len(words) > 1 and any(
            run in _read(str(row.get(c) or ""))[1] for c in ("title", "number")
        ):
            score += _PHRASE
        if not missing or any(
            raw in str(row.get(c) or "").casefold() for c in ("name", "number", "title")
        ):
            full[doc] = score
        elif len(words) >= 3 and len(missing) == 1 and not _has_digit(missing[0].run):
            nearly[doc] = score
    return (full, False) if full or not nearly else (nearly, True)
