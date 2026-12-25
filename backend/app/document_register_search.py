"""THE FIND BOX OF THE DOCUMENTS PAGE, WITH ORDINARY WORDS (24 Dec 2026: "fire water pump datasheet" found nothing, though the library
holds six such papers: the box looked for the typed text as one piece).

Each word is looked for by itself, in any order, in what the register shows of a paper: its number, title, kind and file name, and its
equipment tags (recorded, or printed on the drawing). Best match first: `rank`.

  * "firewater" and "fire water", "data sheet" and "datasheet", "pump" and "pumps" are the same words; dashes and leading zeros
    in a number do not count ("TQ-46" is TQ-00046, "SAES-Z-4" is SAES-Z-004).
  * Every word must be found. When no paper has them all, the papers that miss exactly one are given and the answer says so (`partial`);
    a word with a digit in it (a number, a tag) is never the one that may be missing.
  * A word of letters that stands in none of the papers is read as the nearest word that does ("datahseet", "vlave"), and the answer
    says so (`read_as`): one letter wrong, left out, added or changed places; in a long word one such slip more, when letters changed
    places. Never a word with a digit in it.
  * `about` gives a longer text of a paper, such as a standard's scope clause: it counts least, whole words only. When every word is
    found only with its help, a paper whose own name has all of them but one is given too ("fire water pumps": the standard on fire
    water systems, not only one on engines whose scope names such pumps).
  * A word is looked for from the start of a printed word, or inside one printed word; never on into the middle of the next one
    ("heat" is not in "the atrium", "api" not in "area a piping").

Pure over the rows it is given (the papers the reader may open); it only narrows them (CLAUDE.md rule 5). No model, no request.
"""

from __future__ import annotations

import itertools
import json
import re
import unicodedata
from collections import Counter
from functools import lru_cache
from typing import NamedTuple

from . import drawing_tags
from .config import settings

#: The parts of a text: a run of letters or a run of digits ("P-1001" and "P1001" have the same two).
_PART = re.compile(r"[^\W\d_]+|\d+")
_PID = re.compile(r"\bp\s?&\s?id(s?)\b", re.IGNORECASE)
#: "P-1001 A/B" names two pumps: P-1001A and P-1001B.
_TWINS = re.compile(r"((?:[a-z0-9]+-)*[a-z]*\d+)[ -]?([a-z](?:/[a-z])+)\b")
#: What stands between two typed words.
_BETWEEN = re.compile(r"[\s,;/]+")
#: Words that say nothing about a paper; left out unless nothing else was typed.
_FILLER = frozenset(
    ["a", "about", "are", "find", "give", "me", "please", "show", "what", "where", "which", "all", "an", "and", "any", "at", "by", "for", "from", "in", "is", "of", "on", "or", "the", "to", "with"]
)  # fmt: skip
#: A pasted page is no search: the first words decide.
_MOST_WORDS = 12
#: How much a place counts. What the paper IS counts most: a query about a datasheet is no datasheet.
_WEIGHT = {"kind": 5, "number": 5, "title": 4, "tags": 4, "name": 2}
_WHOLE, _START, _INSIDE = 3, 2, 1
_ABOUT = 1
_PHRASE = 6
#: Fewer standards than this with every word: those with all but one, in their own name, follow them.
_FEW = 10


class Text(NamedTuple):
    """A text without its spaces and dashes, and where its parts start and end in it. Two numbers side by side keep a dash between
    them: "12-34" is not "1234"."""

    run: str
    starts: frozenset[int]
    ends: frozenset[int]


class Found(NamedTuple):
    scores: dict[str, float]  #: {document id: how well it matches}
    partial: bool = False  #: they miss one of the words
    read_as: tuple[tuple[str, str], ...] = ()  #: (word as typed, the word it was read as)
    missing: dict[str, str] = {}  # noqa: RUF012 - never written to. When `partial`: {document id: the word it misses}


class Word(NamedTuple):
    typed: str  #: as typed, spaces and dashes left out
    same: str  #: the form words are compared in (`_stem`)
    extra: bool = False  #: a letter beside a number ("saes a 004"): it helps to order the papers and is never missed


def _plain(text: str) -> str:
    marks = unicodedata.normalize("NFKD", _PID.sub(r"pid\1", str(text or "")))
    return "".join(c for c in marks if not unicodedata.combining(c)).casefold()


def _stem(part: str) -> str:
    if part.isdigit():
        return part.lstrip("0") or "0"
    if len(part) > 4 and part.endswith("ies"):
        return part[:-3] + "y"
    if len(part) > 4 and part.endswith(("ches", "shes", "sses", "xes", "zes")):
        return part[:-2]
    plural = len(part) > 3 and part.endswith("s") and not part.endswith("ss")
    return part[:-1] if plural else part


def _joined(parts: list[str]) -> Text:
    run, starts, ends, number = "", [], [], False
    for part in parts:
        if number and part.isdigit():
            run += "-"
        starts.append(len(run))
        run += part
        ends.append(len(run))
        number = part.isdigit()
    return Text(run, frozenset(starts), frozenset(ends))


@lru_cache(maxsize=60000)
def _read(text: str) -> tuple[Text, Text, tuple[str, ...]]:
    """(the text as printed, the text in the form words are compared in, its parts)."""
    plain = _plain(text)
    each = [m[1] + letter for m in _TWINS.finditer(plain) for letter in m[2].split("/")]
    parts = _PART.findall(" ".join([plain, *each]))
    return _joined(parts), _joined([_stem(p) for p in parts]), tuple(parts)


def _has_digit(word: str) -> bool:
    return any(c.isdigit() for c in word)


def _at_a_start(word: str, text: Text, *, whole: bool) -> bool:
    """Does the word stand in the text from the start of a printed part: up to the end of a part (`whole`), or as the beginning of one?
    It may run on into the middle of a later part only when that part is a number still being typed ("saes-z-00"): "api" is not in
    "area a piping", "p-1001b" not in "p-1001 bearing"."""
    at = text.run.find(word)
    while at >= 0:
        end = at + len(word)
        if at in text.starts and end in text.ends:
            return True
        if at in text.starts and not whole:
            last = max(s for s in text.starts if s < end)
            if last == at or text.run[last].isdigit():
                return True
        at = text.run.find(word, at + 1)
    return False


def _level(word: Word, text: str) -> int:
    """How well a typed word is found in a text: as whole words, as the start of one, inside one, or not (0). Three letters stand inside
    too many words ("fic" in "specification")."""
    printed, same, parts = _read(text)
    if _at_a_start(word.same, same, whole=True):
        return _WHOLE
    if _at_a_start(word.typed, printed, whole=False):
        return _START
    enough = len(word.typed) >= (3 if _has_digit(word.typed) else 4)
    return _INSIDE if enough and any(word.typed in p for p in parts) else 0


def _word(text: str, *, extra: bool = False) -> Word:
    printed, same, _parts = _read(text)
    return Word(printed.run, same.run, extra)


def words_of(q: str) -> list[Word]:
    """The typed words, less the filler words. "a" stays before a number: it may be a part of it."""
    pieces = [p for p in _BETWEEN.split(_plain(q)) if _PART.search(p)]
    kept: list[Word] = []
    for piece, after in itertools.zip_longest(pieces, pieces[1:], fillvalue=""):
        extra = piece in _FILLER
        if not extra or (len(piece) == 1 and after[:1].isdigit()):
            kept.append(_word(piece, extra=extra))
    if all(w.extra for w in kept):
        kept = [_word(p) for p in pieces]
    return list(dict.fromkeys(kept))[:_MOST_WORDS]


def _edits(a: str, b: str, most: int) -> int:
    """How many letters are wrong, left out, added or changed places with their neighbour; `most` + 1 when more."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    before: list[int] = []
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            cost = min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, before[j - 2] + 1)
            new.append(cost)
        if min(new) > most:
            return most + 1
        before, row = row, new
    return row[-1]


def _nearly_same_letters(a: str, b: str) -> bool:
    """The same letters but for one: "calcualtoin" is "calculation", but "inspection" is not "injection"."""
    x, y = Counter(a), Counter(b)
    return max((x - y).total(), (y - x).total()) <= 1


def _nearest(word: str, printed: Counter, swapped: bool) -> str | None:
    """The printed word a mistyped one stands for, the one in most papers among the nearest; None when none is near enough. `swapped`:
    only one whose letters changed places. Four letters are too few for more ("pump", "dump")."""
    if not word.isalpha() or len(word) < 4:
        return None
    most = 2 if len(word) >= 8 else 1
    near = []
    for other, papers in printed.items():
        if (swapped or len(word) == 4) and sorted(word) != sorted(other):
            continue
        edits = _edits(word, other, most)
        if edits == 1 or (edits == 2 == most and word[0] == other[0] and _nearly_same_letters(word, other)):
            near.append((edits, -papers, other))
    return min(near)[2] if near else None


def _printed_words(rows: list[dict], kind_words: dict[str, str]) -> Counter:
    """{word of letters: in how many papers} over what the register shows of these rows, "fire water" also as one word."""
    out: Counter = Counter()
    for row in rows:
        seen: set[str] = set()
        for text in (row.get("title"), row.get("name"), row.get("type_words"), kind_words.get(row.get("button") or "")):
            parts = _read(str(text or ""))[2]
            seen.update(p for p in parts if len(p) > 3)
            seen.update(a + b for a, b in itertools.pairwise(parts) if len(a) > 2 and len(b) > 2)
        out.update(w for w in seen if w.isalpha())
    return out


@lru_cache(maxsize=20000)
def _about_words(text: str) -> tuple[str, str]:
    """A long text as its words in the form they are compared in: (one space between them, none)."""
    words = [_stem(p) for p in _PART.findall(_plain(text))]
    return " ".join(words), "".join(words)


def _about_has(same: str, text: tuple[str, str]) -> bool:
    """`_about_pattern` in the text, asked only where its letters stand at all: a plain look costs a hundredth of the pattern."""
    return same.replace("-", "") in text[1] and _about_pattern(same).search(text[0]) is not None


@lru_cache(maxsize=200)
def _about_pattern(same: str) -> re.Pattern:
    """The word as whole words of such a text, printed as one or in parts ("firewater", "fire water")."""
    return re.compile(r"(?<!\S)" + " ?".join(re.escape(c) for c in same if c != "-") + r"(?!\S)")


def _tag_hits(conn, units: set[str]) -> dict[str, set[str]]:
    """{typed tag: document ids} from the tags printed on the drawings, of the file as it is held now: the whole tag, never a longer
    number (`drawing_tags.find`)."""
    asked = [u for u in units if _has_digit(u) and re.search("[a-z]", u)]
    if not asked or not settings.drawing_tags_enabled:
        return {}
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'drawing_tags'"
    ).fetchone():
        return {}  # drawings were never read here
    return {
        unit: {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT t.document_id FROM drawing_tags t JOIN documents d ON d.id = t.document_id"
                " AND d.sha256 = t.file_sha256 WHERE t.norm = ?",
                (drawing_tags.norm(unit),),
            )
        }
        for unit in asked
    }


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
        listed = listed if isinstance(listed, list) else []
        out[doc] = [str(t) for t in (*listed, kind) if t]
    return out


def _as_typed(row: dict, raw: str) -> bool:
    """The text as it was typed stands in the file name, the number or the title: always found."""
    return any(
        raw in str(row.get(c) or "").casefold() for c in ("name", "number", "title")
    )


def rank(
    conn, rows: list[dict], q: str, kind_words: dict[str, str], about: dict[str, str] | None = None, known: list[dict] | None = None
) -> Found:
    """The papers found among `rows` and how well each matches. `kind_words`: the words of each type button; `about`: a longer text of
    a paper by document id (see the module docstring); `known`: every row the person may see, when `rows` are only some of them: a word
    printed there is no slip."""
    words, raw = words_of(q), str(q or "").strip().casefold()
    if not words:  # only marks such as "&" were typed
        return Found({r["document_id"]: 1.0 for r in rows if _as_typed(r, raw)})
    found, unknown = _rank(conn, rows, words, raw, kind_words, about or {})
    if not unknown or (found.scores and not found.partial):
        return found
    printed = _printed_words(rows if known is None else known, kind_words)
    begins = {_stem(p) for p in printed}
    read_as = {w: near for w, inside in unknown.items() if not any(p.startswith(w.same) for p in begins) and (near := _nearest(w.typed, printed, inside))}
    if not read_as:
        return found
    again, _ = _rank(conn, rows, [_word(read_as[w]) if w in read_as else w for w in words], raw, kind_words, about or {})
    if not again.scores:
        return found
    return again._replace(read_as=tuple((w.typed, near) for w, near in read_as.items()))


def _rank(conn, rows: list[dict], words: list[Word], raw: str, kind_words: dict[str, str], about: dict[str, str]) -> tuple[Found, dict[Word, bool]]:
    """(the papers found for these words, the words no printed word begins with: {word: it stands inside one, as "fier" in "rectifier"})."""
    pairs = [_word(f"{a.typed} {b.typed}") for a, b in itertools.pairwise(words)]
    phrase = _word(" ".join(w.typed for w in words)).same
    tag_hits = _tag_hits(conn, {w.typed for w in (*words, *pairs)})
    recorded = _recorded_tags(conn)
    full: dict[str, float] = {}
    nearly: dict[str, float] = {}
    misses: dict[str, str] = {}
    by_name: dict[str, float] = {}  # all words but one, every one of them in the paper's own name
    whole: set[str] = set()  # the papers that have every word without the help of `about`
    begun: dict[int, bool] = {}  # {word found: a printed word begins with it}
    for row in rows:
        doc = row["document_id"]
        kind = f"{row.get('type_words') or ''} / {kind_words.get(row.get('button') or '', '')}"
        places = [(_WEIGHT["kind"], kind)]
        places += [
            (_WEIGHT[c], str(row[c])) for c in ("number", "title", "name") if row.get(c)
        ]
        # found by the file name of its copy too (`document_copies`)
        places += [(_WEIGHT["name"], c["filename"]) for c in row.get("copies") or ()]
        places += [(_WEIGHT["tags"], tag) for tag in recorded.get(doc, ())]

        long = _about_words(about[doc]) if about.get(doc) else None

        def told(unit: Word, long=long) -> int:
            return _ABOUT * _WHOLE if long and _about_has(unit.same, long) else 0

        def best(unit: Word, places=places, doc=doc) -> tuple[int, int]:
            """(how well the paper's own name, number or tags have it, how much of a printed word it is there)"""
            levels = [(weight, _level(unit, text)) for weight, text in places]
            if doc in tag_hits.get(unit.typed, ()):
                levels.append((_WEIGHT["tags"], _WHOLE))
            return max(w * n for w, n in levels), max(n for _w, n in levels)

        own = []
        for i, w in enumerate(words):
            value, level = best(w)
            own.append(value)
            if level or told(w):
                begun[i] = begun.get(i, False) or level != _INSIDE
        got = [max(g, told(w)) for g, w in zip(own, words, strict=True)]
        for i, pair in enumerate(pairs):  # "data sheet" typed, "datasheet" printed
            together = best(pair)[0]
            if together >= _START * _WEIGHT["name"]:
                own[i], own[i + 1] = max(own[i], together), max(own[i + 1], together)
            together = max(together, told(pair))
            if together >= (_ABOUT * _WHOLE if long else _START * _WEIGHT["name"]):
                got[i], got[i + 1] = max(got[i], together), max(got[i + 1], together)

        def left_out(values: list[int]) -> list[Word]:
            return [w for w, g in zip(words, values, strict=True) if not g and not w.extra]

        def all_but_one(missing: list[Word]) -> bool:
            return sum(not w.extra for w in words) >= 3 and len(missing) == 1 and not _has_digit(missing[0].typed)

        missing = left_out(got)
        score = float(sum(got))
        named_as = [_read(str(row.get(c) or ""))[1] for c in ("title", "number")]
        score += sum(any(_at_a_start(p.same, text, whole=False) for text in named_as) for p in pairs)  # "fire water" side by side
        if len(words) > 1 and any(_at_a_start(phrase, text, whole=False) for text in named_as):
            score += _PHRASE
        elif len(words) > 1 and long and _about_has(phrase, long):
            score += _PHRASE / 2
        if not missing or _as_typed(row, raw):
            full[doc] = score
            if not left_out(own):
                whole.add(doc)
        elif all_but_one(missing):
            nearly[doc], misses[doc] = score, missing[0].typed
        if about and all_but_one(left_out(own)):
            by_name[doc] = score
    unknown = {w: i in begun for i, w in enumerate(words) if not begun.get(i) and not w.extra}
    if full and not whole:
        full = {**by_name, **full}
    elif full and about and len(full) < _FEW:  # one form with every word does not hide the standards on the subject: they follow it
        least = min(full[d] for d in whole)
        full = {**{d: min(s, least - 1 + s / 1000) for d, s in by_name.items()}, **full}
    return (Found(full) if full or not nearly else Found(nearly, True, (), misses)), unknown
