"""THE CRS ON HELD-RULE POINTS (owner order of 7 Dec 2026: judge the system where the rule book IS held; KEEP first, 0 wrong). Two
faults of a live review, each fixed by a general rule of code, at read time, under the card rule `RULE` (`aim_review_card.CARD_RULES`:
an unsigned review takes it while AIM_HELD_QUALITY_ENABLED is on; a sign-off records it, so a review signed before it keeps its
files byte for byte). Goals first: nothing is hidden or dropped, a result is LABELLED. No model, no network, no write.

  U7  A GARBLED READING IS NOT THE PAPER'S ERROR. A finding that questions the paper's WORDS at a number or code of its own quote
      (its comment speaks of a citation, a standard's number, a tag's or a number's format, a spelling; `about_words`) whose OWN
      reading is in doubt (`_in_doubt`: its quote holds a token with a damage sign, `damage_sign`, a letter read between two digits or
      a body run into its series letter; or its page was read by the local recognition with low confidence, `low_pages`; or that
      page's recognition gave a damaged dictionary word in it, `garbled`) gets a team note on the point and, on its comment while no
      engineer has decided it, the shown words `READING_WORDS`; the comment is held (`to_confirm` = `READING`): it is never in a file
      for the contractor or the client until an engineer decides it (`aim_review_contractor._issued`), and it is counted with the
      points waiting (M + K = N stays true). A finding about what the paper STATES whose reading is in doubt gets the team note only,
      never held; another quote on the same page never puts a line in doubt; on the paper's own text layer a word the app does not
      know (`known`: its English and engineering vocabularies) never does, and neither does a known body run into its series letter
      ("ASMEB16.5"): that sign counts only when the reading is in doubt (a page of the recognition), never on the paper's own text
      layer. A spelling finding on a plain word (no number or code of its quote repeated) is never held (`about_words`). A cited standard's name that carries a damage sign, read
      off a page of the local recognition or a garbled quote, is said as "a standard name on page N is not readable (read as ...)"
      (`unreadable_name`; the name as read is kept beside), and its line is held.
  U8  A HELD CLAUSE IS NEVER THE BASIS OF A FINDING THAT IS NOT ABOUT IT. A finding (Not met, Question, AI opinion; nothing code
      compared) on a held clause whose own subject words (field and comment) share no word with its checklist item's words (the
      clause's quote, what to check, topic) is read as ENGINEERING JUDGMENT (`aim_review_card.JUDGMENT_SOURCE`): the card's rule says
      "Engineering judgment, not from the cited clause", it is never classed on the clause (an AI opinion is a Recommendation, a
      Question stays a clarification question; never "Must fix"), and the book and clause stand only in the point's team note. Words are compared WHOLE (one plural ending folded on both sides), never by containment (REVIEW.md); a
      finding with too few words of its own, or an item the run did not store, is not judged (nothing changes).

Every decision is made from the STORED line (the same for every viewer: a hidden book's masked words never change it).
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from functools import lru_cache

from . import aim_review
from .aim_review_card import (
    BY_CODE,
    CLAUSE_SOURCES,
    JUDGMENT_SOURCE,
)
from .aim_review_card import RULE_HELD_QUALITY as RULE

log = logging.getLogger(__name__)

#: The kind a held comment carries in `to_confirm` (a comment, never a confirmation): its reading may be garbled.
READING = "reading"
#: The shown words on such a comment while no engineer has decided it (the page and the team file; never in an issued file).
READING_WORDS = "The page reading may be garbled: check the page before issuing."
#: The team note on the point (the code note of "All points").
READING_NOTE = "page reading may be garbled: check the page before issuing"
#: The team note on a point read as engineering judgment: the book and clause it was hung on.
NOT_ABOUT_NOTE = "not about the cited clause"
#: Said in place of a standard name read off a garbled reading.
UNREADABLE = 'a standard name on page {page} is not readable (read as "{name}")'
UNREADABLE_NO_PAGE = 'a standard name is not readable (read as "{name}")'
#: The team file's first-sheet line (`aim_review_to_confirm.first_sheet`).
TEAM_WORDS = (
    "{n} comments rest on a page reading that may be garbled and are held until an engineer checks the page: {decided} decided, "
    "{waiting} waiting for the engineer."
)

#: A page read by the local recognition is LOW when its mean box confidence is below this (about the lowest 3% of the library's
#: recognised pages; their damaged-word share is three times the rest), or when this share of its boxes is low-confidence.
LOW_MEAN_CONF = 0.85
LOW_BOX_SHARE = 0.25
#: A finding needs at least this many subject words of its own, and its item at least this many, before code says they share none.
FINDING_WORDS_MIN, RULE_WORDS_MIN = 3, 2


# ------------------------------------------------------------------------------------------------ U7: the reading's quality

_WORD = re.compile(r"[A-Za-z]+")
_TOKEN = re.compile(r"[A-Za-z0-9]+")
#: A letter O, I or l read between two digits: the shape of a recognition slip in a number ("4O0"), never of a number as written.
_BROKEN = re.compile(r"\d[OoIl]+\d")
_ALPHABET = "abcdefghijklmnopqrstuvwxyz"


def _counted(text: str) -> list[str]:
    """The words a quality measure counts: four letters or more, and not an abbreviation (capitals only, five letters at most)."""
    return [
        w
        for w in _WORD.findall(str(text or ""))
        if len(w) >= 4 and not (w.isupper() and len(w) <= 5)
    ]


def _edits(word: str):
    """Every spelling one letter away (one dropped, swapped with its neighbour, changed or added)."""
    for i in range(len(word) + 1):
        a, b = word[:i], word[i:]
        if b:
            yield a + b[1:]
        if len(b) > 1:
            yield a + b[1] + b[0] + b[2:]
        for ch in _ALPHABET:
            if b:
                yield a + ch + b[1:]
            yield a + ch + b


#: The app's own engineering vocabularies (reference files read by other modules): their words are plant words, never damage.
_PLANT_FILES = (
    "equipment_vocabulary", "field_synonyms", "crs_comment_vocabulary", "value_synonyms", "service_conditions",
    "equipment_taxonomy", "datasheet_checks", "field_qualifiers",
)  # fmt: skip
#: British spellings the English vocabulary's own list (`market_phrase._BRITISH`) does not fold: fibre, programme, aluminium.
_MORE_BRITISH = (
    ("bres", "bers"),
    ("bre", "ber"),
    ("mmes", "ms"),
    ("mme", "m"),
    ("ium", "um"),
    ("isers", "izers"),
    ("iser", "izer"),
)
#: Endings of a known stem (radiographed, licensor, flanges).
_ENDINGS = ("ings", "ing", "ers", "ors", "ed", "er", "or", "es", "s")


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


@lru_cache(maxsize=1)
def _plant_words() -> frozenset[str]:
    from pathlib import Path

    here = Path(__file__).parent / "reference"
    words: set[str] = set()
    for name in _PLANT_FILES:
        try:
            body = json.loads((here / f"{name}.json").read_text(encoding="utf-8"))
        except (
            OSError,
            ValueError,
        ) as exc:  # a missing vocabulary allows no word; the measure stays the stricter one
            log.info("plant words not read (%s)", type(exc).__name__)
            continue
        words |= {
            w.lower() for s in _strings(body) for w in _WORD.findall(s) if len(w) >= 4
        }
    return frozenset(words)


def _base(w: str) -> bool:
    from .market_phrase import vouched_for

    return vouched_for(w) or w in _plant_words()


@lru_cache(maxsize=8192)
def known(word: str) -> bool:
    """A word the app knows: its English vocabulary (`market_phrase.vouched_for`, British spellings folded) or its own engineering
    vocabularies (`_PLANT_FILES`: barg, blowdown), a further British spelling (fibre, programme, aluminium, economiser), a known stem
    with an ending (radiographed, licensor), or two known words joined (superheater)."""
    w = word.lower()
    if _base(w):
        return True
    if any(w.endswith(b) and _base(w[: -len(b)] + a) for b, a in _MORE_BRITISH):
        return True
    for e in _ENDINGS:
        stem = w[: -len(e)]
        if (
            w.endswith(e)
            and len(stem) >= 4
            and (
                _base(stem)
                or _base(stem + "e")
                or (_base(stem[:-1]) and stem[-1] == stem[-2])
            )
        ):
            return True
    return any(_base(w[:i]) and _base(w[i:]) for i in range(4, len(w) - 3))


@lru_cache(maxsize=4096)
def damaged(word: str) -> bool:
    """A word the app does not know (`known`) but that is one letter away from a word of five letters or more its English
    vocabulary knows: a damaged dictionary word. A name or an abbreviation is not one (it is near no such word)."""
    from .market_phrase import vouched_for

    w = word.lower()
    if known(w):
        return False
    return any(len(e) >= 5 and vouched_for(e) for e in _edits(w))


def damaged_words(text: str) -> list[str]:
    return [w for w in _counted(text) if damaged(w)]


def broken_numbers(text: str) -> list[str]:
    """The tokens of the text that hold a letter read between two digits."""
    return [t for t in _TOKEN.findall(str(text or "")) if _BROKEN.search(t)]


def garbled(quote: str, recognised: bool = False, own_text: bool = False) -> bool:
    """Is the quote's reading garbled? It holds a token with a damage sign (`damage_sign`); or, on a page read by the local
    recognition (`recognised`), a damaged dictionary word (`damaged`). On the paper's own text layer, words the app does not know
    never make a quote garbled: they are the paper's words (a typo, a name, a term)."""
    quote = str(quote or "")
    if not quote.strip():
        return False
    if recognised:
        return bool(damaged_tokens(quote)) or bool(damaged_words(quote))
    if own_text:
        # the paper's own text (`own_text_pages`): a body run into its series letter ("ASMEB16.5") is the paper's words there, never
        # damage; only a letter read between two digits shows a reading slip
        return any(damage_sign(t) != SIGN_RUN for t in damaged_tokens(quote))
    # any other way a page was read (a picture reading, a page not known) is in doubt: every damage sign counts
    return bool(damaged_tokens(quote))


#: The words of a finding that questions the paper's WORDS rather than what they state: a citation, a spelling, a designation, a
#: number's or tag's format. A bare "cites" is not one: "the note cites the standard but ..." says what the paper states.
_ABOUT_WORDS = re.compile(
    r"(?i)\b(?:citations?|spell\w*|misspel\w*|typo\w*|typographical|wording|designation|legible|illegible|corrupt\w*|"
    r"recogni[sz](?:e|ed|able)|(?:standard|reference|document|tag|drawing)\s+(?:number|no\.?)|(?:number|tag)\s+format)\b"
)


def _code_tokens(text: str) -> set[str]:
    """The tokens of a text that hold a digit, three characters or more (a number, a code, a standard's number), lower case."""
    return {
        t.lower()
        for t in _TOKEN.findall(str(text or ""))
        if len(t) >= 3 and any(ch.isdigit() for ch in t)
    }


def about_words(row: dict) -> bool:
    """Does the finding question the paper's WORDS at a token of its own quote? Its COMMENT speaks of a citation, a spelling, a
    designation or a number's or tag's format (`_ABOUT_WORDS`) AND repeats a number or code of its quote (`_code_tokens`), a token
    with a damage sign among them. A word the app does not know is never enough: "49.6 barg is below 51 barg" is about a value."""
    comment = str(row.get("comment") or "")
    if not _ABOUT_WORDS.search(comment):
        return False
    said = {t.lower() for t in _TOKEN.findall(comment)}
    return bool(_code_tokens(row.get("quote")) & said)


def low_pages(conn, paper_id: str, pages) -> tuple[set[int], set[int]]:
    """(the pages read by the local recognition, those of them read with LOW confidence), of the given pages. How a page was read
    is the pages view's own decision (`aim_review_pages._how`); the confidence is the recognition's stored one (`page_ocr`)."""
    from . import aim_review_pages as AP

    want = {int(p) for p in pages if isinstance(p, int)}
    if not want:
        return set(), set()
    try:
        lib = AP._library(conn, paper_id)
        rows = conn.execute(
            "SELECT page_no, mean_conf, low_conf_boxes, box_count FROM page_ocr WHERE document_id = ? AND error IS NULL",
            (paper_id,),
        ).fetchall()
    except (
        sqlite3.Error
    ) as exc:  # an older database: no recognition is known, so no page is called low
        log.info("reading quality not read (%s)", type(exc).__name__)
        return set(), set()
    recognised = {n for n in want if AP._how(n, lib) == AP.RECOGNISED}
    low = set()
    for r in rows:
        n = int(r[0])
        if n not in recognised:
            continue
        mean, few, boxes = r[1], int(r[2] or 0), int(r[3] or 0)
        if (mean is not None and float(mean) < LOW_MEAN_CONF) or (
            boxes and few / boxes >= LOW_BOX_SHARE
        ):
            low.add(n)
    return recognised, low


def own_text_pages(conn, paper_id: str, pages) -> set[int]:
    """The given pages the paper's OWN text gave (its text layer, or a Word file's text): only there is a malformed name the paper's
    words. A page read by the recognition or as a picture (AI picture reading), or not known, is never one."""
    from . import aim_review_pages as AP

    want = {int(p) for p in pages if isinstance(p, int)}
    if not want:
        return set()
    try:
        lib = AP._library(conn, paper_id)
    except sqlite3.Error as exc:
        log.info("reading quality not read (%s)", type(exc).__name__)
        return set()
    return {n for n in want if AP._how(n, lib) in (AP.TEXT_LAYER, AP.TEXT_ONLY)}


#: The source of the placeholder line of a standard the paper cites that we do not hold (`aim_review.book_names.cited_points`).
CITED_SOURCE = "cited by the paper (book not held)"


def _cited_line(row: dict) -> bool:
    note = {
        x.split(":", 1)[0].strip() for x in str(row.get("code_note") or "").split(";")
    }
    return row.get("source") == CITED_SOURCE or aim_review.CITED_NOT_HELD in note


def _finding(row: dict) -> bool:
    return (
        row.get("label") in aim_review.SENDABLE
        and row.get("shown_label") not in BY_CODE
        and bool(str(row.get("quote") or "").strip())
    )


def _in_doubt(
    row: dict, recognised: set[int], low: set[int], own: frozenset | set = frozenset()
) -> bool:
    """The line's OWN reading is in doubt: its quote is garbled, or its page was read by the local recognition with low confidence
    (`low`). Another quote on the same page never puts it in doubt."""
    page = row.get("page")
    return page in low or garbled(row.get("quote"), page in recognised, page in own)


def reading_doubt(
    row: dict, recognised: set[int], low: set[int], own: frozenset | set = frozenset()
) -> bool:
    """U7, HELD: for one STORED line. A cited standard's line (`CITED_SOURCE`) when its name is not readable (`unreadable_name`);
    any other finding when it questions the paper's words (`about_words`) and its own reading is in doubt (`_in_doubt`)."""
    if not _finding(row):
        return False
    if _cited_line(row):
        page = row.get("page")
        return unreadable_name(
            row.get("standard") or row.get("field"),
            row.get("quote"),
            page in low,
            page in recognised,
            page in own,
        )
    return about_words(row) and _in_doubt(row, recognised, low, own)


def reading_noted(
    row: dict, recognised: set[int], low: set[int], own: frozenset | set = frozenset()
) -> bool:
    """U7, NOTED ONLY: a finding about what the paper states (not its words) whose own reading is in doubt. It carries the team
    note and is never held: the reading's doubt does not touch what the finding asks."""
    if not _finding(row) or _cited_line(row):
        return False
    return not about_words(row) and _in_doubt(row, recognised, low, own)


@lru_cache(maxsize=1)
def _bodies() -> frozenset[str]:
    """The issuing bodies a name may open with: the families with a numbering of their own (`standard_ids.SPECIFIC_FAMILIES`, their
    first word) and the vocabulary's citation bodies and aliases (`standard_identifiers.json`)."""
    from . import standard_ids as S

    v = S.vocabulary()
    words = {f.split()[0] for f in S.SPECIFIC_FAMILIES} | {"ANSI"}
    words |= {str(b).upper() for b in v.get("citation_bodies") or []}
    words |= {str(b).split()[0].upper() for b in (v.get("body_aliases") or {})}
    return frozenset(words)


#: An ASME B-series number run into a letter where its dotted part stands ("B31A" for "B31.4"); a real one is dotted (B31.3,
#: B36.10M) and a grade is digits only (B7).
_BROKEN_B = re.compile(r"B\d{1,2}[A-Z]")
#: Letters run straight into a number: the run may be a known body (three letters or more: a two-letter body glued to a letter is
#: as often a tag) with one series letter glued on ("SAESH4002", "ASMEB16").
_RUN_INTO_NUMBER = re.compile(r"([A-Z]{4,})(?=\d)")


#: The damage sign of a known body run into its series letter: it counts only when the reading is in doubt (`garbled`).
SIGN_RUN = "body run into its series"


def damage_sign(token: str, name: bool = False) -> str | None:
    """The damage sign a token carries, or None: a letter read between two digits ("4O0"), a known body run into its series letter
    with no separator ("SAESH4002"), and, in a standard's NAME only (in running text such a token may be a room or a tag), an ASME
    B-series number run into a letter ("B31A"). Only these: a token the app does not know is not damaged by that alone (ASTM
    A105N, B36.10M, ABC-G-007 are read as written)."""
    t = str(token or "").upper()
    if _BROKEN.search(str(token or "")):
        return "letter between digits"
    if name and _BROKEN_B.fullmatch(t):
        return "broken family number"
    m = _RUN_INTO_NUMBER.match(t)
    if (
        m and m.group(1) not in _bodies() and m.group(1)[:-1] in _bodies()
    ):  # the run is four letters or more
        return SIGN_RUN
    return None


def damaged_tokens(text: str, name: bool = False) -> list[str]:
    """The tokens of the text that carry a damage sign (`damage_sign`); a token is split at spaces and dashes, never at a dot."""
    return [
        t
        for t in re.findall(r"[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*", str(text or ""))
        if damage_sign(t, name)
    ]


def unreadable_name(
    name: str, quote: str, page_low: bool, recognised: bool, own_text: bool = False
) -> bool:
    """A cited standard's name that is not readable: it holds a letter read between two digits, or it carries another damage sign
    (`damage_sign`) while its own reading is in doubt (its page was read by the local recognition, `recognised`, the more so with
    low confidence, `page_low`, or its quote is garbled). On the paper's own text layer a malformed name is the paper's words and
    is listed as written. A name the app's families do not know is never unreadable for that alone."""
    name = str(name or "")
    if broken_numbers(name):
        return True
    doubt = recognised or page_low or garbled(quote, recognised, own_text)
    return doubt and bool(damaged_tokens(name, name=True))


def unreadable_words(page, name: str = "") -> str:
    """The words said in place of a name that is not readable, the name as read kept beside them (never lost)."""
    name = " ".join(str(name or "").split())
    return (
        UNREADABLE.format(page=page, name=name)
        if isinstance(page, int)
        else UNREADABLE_NO_PAGE.format(name=name)
    )


# ------------------------------------------------------------------------------------------------ U8: the clause's subject

#: Words of a finding or a clause that name no subject by themselves (both use them freely), beside `scope_books._words`' own.
_GENERIC = frozenset(
    [
        "standard",
        "standards",
        "clause",
        "clauses",
        "section",
        "sections",
        "paper",
        "papers",
        "page",
        "pages",
        "should",
        "please",
        "confirm",
        "provide",
        "provided",
        "state",
        "stated",
        "states",
        "specified",
        "specify",
        "specifies",
        "required",
        "require",
        "requires",
        "ensure",
        "item",
        "items",
        "comply",
        "complies",
        "compliance",
        "value",
        "values",
        "shown",
        "show",
        "shows",
        "indicate",
        "indicated",
        "include",
        "includes",
        "including",
        "included",
        "clarify",
        "note",
        "notes",
        "table",
        "tables",
        "accordance",
        "listed",
        "given",
        "missing",
        "information",
        "whether",
        "where",
        "which",
        "what",
        "their",
        "there",
        "does",
        "following",
        "applicable",
        "apply",
        "applies",
        "applied",
        "used",
        "using",
        "stating",
        "shown",
        "confirmed",
        "check",
        "checked",
        "must",
    ]
)


def _fold(word: str) -> str:
    """One plural ending dropped (the same on both sides, so "seals" and "seal" are one word; nothing else is cut)."""
    if len(word) > 5 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("es") and word[-3] in "sxz":
        return word[:-2]
    if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def subject_words(text: str, drop: set[str] = frozenset()) -> set[str]:
    """The words of four letters or more that name something (`scope_books._words`, then `_GENERIC` and `drop` left out), each
    with one plural ending folded."""
    from .aim_review.scope_books import _words

    return {
        _fold(w) for w in _words(text) if w not in _GENERIC and _fold(w) not in drop
    }


def _drop_of(row: dict) -> set[str]:
    """The words of the line's own book name and clause: shared by both sides through the citation, never through the subject."""
    from .aim_review.scope_books import _words

    return {
        _fold(w)
        for w in _words(f"{row.get('standard') or ''} {row.get('clause') or ''}")
    }


def not_about_clause(row: dict, item: dict | None) -> bool:
    """U8 for one STORED line and its checklist item: a finding on a held clause (or a contract clause) that shares no subject word
    with the item. Not judged (False): no item, nothing code compared, a line that is no finding, too few words on either side."""
    if not item or row.get("source") not in CLAUSE_SOURCES:
        return False
    if row.get("label") not in aim_review.SENDABLE or row.get("shown_label") in BY_CODE:
        return False
    note = str(row.get("code_note") or "")
    if aim_review.NOT_JUDGED in note or _compared(row):
        return False
    drop = _drop_of(row)
    finding = subject_words(
        f"{row.get('field') or ''} {row.get('comment') or ''}", drop
    )
    rule = subject_words(
        " ".join(
            str(item.get(k) or "") for k in ("rule_quote", "what_to_check", "topic")
        ),
        drop,
    )
    if len(finding) < FINDING_WORDS_MIN or len(rule) < RULE_WORDS_MIN:
        return False
    return not (finding & rule)


def _compared(row: dict) -> bool:
    cmp_ = row.get("code_compare")
    if cmp_ is None:
        try:
            cmp_ = json.loads(row.get("code_compare_json") or "null")
        except (TypeError, ValueError):
            cmp_ = None
    return isinstance(cmp_, dict) and bool(cmp_)


def items_of(conn, run: dict) -> dict[str, dict]:
    """{item id: item} of the checklist the run judged, by its stored key AND sha256 (never another version of it); {} when the run
    stored none or it is not held."""
    key, sha = run.get("checklist_key"), run.get("checklist_sha256")
    if not key or not sha:
        return {}
    from .aim_review_store import CHECKLISTS

    try:
        row = conn.execute(
            f"SELECT body_json FROM {CHECKLISTS} WHERE key = ? AND sha256 = ?",
            (key, sha),
        ).fetchone()
        body = json.loads(row[0]) if row else {}
    except (sqlite3.Error, TypeError, ValueError) as exc:
        log.info("checklist not read for the clause check (%s)", type(exc).__name__)
        return {}
    items = body.get("items") if isinstance(body, dict) else body
    return {
        str(it.get("id")): it
        for it in items or []
        if isinstance(it, dict) and it.get("id")
    }


# ------------------------------------------------------------------------------------------------ applied to a view


def on(rules) -> bool:
    return RULE in tuple(rules or ())


def _note(p: dict, part: str) -> None:
    p["code_note"] = "; ".join(x for x in (str(p.get("code_note") or ""), part) if x)


def _cited_of(run: dict) -> list[dict]:
    """The run's stored not-held entries (each standard the paper cites carries its page and quote)."""
    try:
        cited = json.loads(run.get("not_held_json") or "[]")
    except (TypeError, ValueError):
        cited = []
    return [d for d in cited if isinstance(d, dict)] if isinstance(cited, list) else []


def decide(conn, run: dict, rows: list[dict]) -> dict:
    """{"reading": {line numbers held}, "noted": {line numbers noted only}, "judgment": {line numbers}, "recognised": pages, "low":
    pages}: the decisions for the run's STORED lines (line n is rows[n - 1]), the same for every viewer. "low": the pages the local
    recognition read with low confidence (`low_pages`)."""
    cited = _cited_of(run)
    pages = {r.get("page") for r in [*rows, *cited]}
    recognised, low = low_pages(conn, str(run.get("paper_document_id") or ""), pages)
    own = own_text_pages(conn, str(run.get("paper_document_id") or ""), pages)
    items = items_of(conn, run)
    reading, noted, judgment = set(), set(), set()
    for n, r in enumerate(rows, 1):
        if reading_doubt(r, recognised, low, own):
            reading.add(n)
        elif reading_noted(r, recognised, low, own):
            noted.add(n)
        if not_about_clause(r, items.get(str(r.get("item_id") or ""))):
            judgment.add(n)
    return {
        "reading": reading,
        "noted": noted,
        "judgment": judgment,
        "recognised": recognised,
        "low": low,
        "own": own,
    }


def apply_points(points: list[dict], decided: dict) -> None:
    """The points as this rule shows them (in place; nothing without `RULE`): a point held for its reading carries the team note
    and `reading_doubt`; a finding about what the paper states whose reading is in doubt carries the team note only; a point read
    as engineering judgment carries `JUDGMENT_SOURCE`, no book, clause or book id, and the book and clause it was hung on in its
    team note. Called only under `RULE` (`aim_review_to_confirm.split_lines`)."""
    for p in points:
        if p["n"] in decided["reading"]:
            p["reading_doubt"] = True
            _note(p, READING_NOTE)
        elif p["n"] in decided.get("noted", ()):
            _note(p, READING_NOTE)
        if p["n"] in decided["judgment"]:
            where = " ".join(
                x
                for x in (
                    p.get("standard"),
                    p.get("clause") and f"clause {p['clause']}",
                )
                if x
            )
            _note(
                p,
                f"{NOT_ABOUT_NOTE}: {where} (engineering judgment)"
                if where
                else NOT_ABOUT_NOTE,
            )
            p.update(
                source=JUDGMENT_SOURCE,
                standard="",
                clause="",
                book_document_id=None,
                has_clause=False,
            )


def hold(comments: list[dict], points: list[dict], rules) -> None:
    """Each comment with a point whose reading may be garbled is held (`to_confirm` = `READING`; never issued until an engineer
    decides it). While no engineer has decided it, its basis also carries `READING_WORDS`. Call after the decisions are attached."""
    if not on(rules):
        return
    doubt = {p["n"] for p in points if p.get("reading_doubt")}
    for c in comments:
        if doubt & set(c.get("lines") or [c["n"]]):
            c["to_confirm"] = READING
            if not c.get("decision"):
                c["basis"] = (
                    f"{c['basis']}. {READING_WORDS}"
                    if c.get("basis")
                    else READING_WORDS
                )


def held(view: dict) -> list[dict]:
    """The comments held for a reading that may be garbled."""
    return [c for c in view.get("comments") or [] if c.get("to_confirm") == READING]


def team_words(view: dict) -> str | None:
    found = held(view)
    if not found:
        return None
    waiting = sum(1 for c in found if not c.get("decision"))
    return TEAM_WORDS.format(
        n=len(found), decided=len(found) - waiting, waiting=waiting
    )


def rename_not_held(entries: list[dict], decided: dict) -> list[dict]:
    """The stored not-held entries ({name, why, page, quote}) with each name read off a reading that may be garbled said as
    `UNREADABLE` (called only under `RULE`: `aim_review_to_confirm.not_held_of`)."""
    out = []
    for d in entries:
        page = d.get("page") if isinstance(d.get("page"), int) else None
        if page is not None and unreadable_name(
            d.get("name"),
            d.get("quote"),
            page in decided["low"],
            page in decided["recognised"],
            page in decided.get("own", ()),
        ):
            d = {**d, "name": unreadable_words(page, d.get("name"))}
        out.append(d)
    return out


def rename_cited(
    cited: list[dict] | None, rows: list[dict], decided: dict
) -> list[dict] | None:
    """The first sheet's cited books not held (`aim_review_to_confirm.cited_list`) with each name read off a reading that may be
    garbled said as `UNREADABLE` (its own line: every placeholder stays listed). Called only under `RULE`; None (a review signed
    before the cited list) stays None."""
    if cited is None:
        return cited
    from .aim_review.book_names import SOURCE_KEPT_OUT, STANDARD
    from .aim_review_to_confirm import CITED_WORDS, KEPT_OUT_WORDS

    out = []
    for c in cited:
        row = rows[c["n"] - 1] if 0 < c["n"] <= len(rows) else {}
        page = c.get("page")
        if unreadable_name(
            c.get("name"),
            row.get("quote"),
            page in decided["low"],
            page in decided["recognised"],
            page in decided.get("own", ()),
        ):
            name = unreadable_words(page, c.get("name"))
            c = {
                **c,
                "name": name,
                "kind": STANDARD,
                "words": (KEPT_OUT_WORDS if row.get("source") == SOURCE_KEPT_OUT else CITED_WORDS).format(name=name),  # fmt: skip
            }
        out.append(c)
    return out
